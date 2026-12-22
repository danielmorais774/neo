import AppKit
import AVFoundation
import CoreGraphics
import CoreAudio
import QuartzCore

private let neoBrandImage: NSImage? = {
    guard let encoded = ProcessInfo.processInfo.environment["NEO_BRAND_ICON"],
          let data = Data(base64Encoded: encoded) else { return nil }
    return NSImage(data: data)
}()

private func drawNeoBrand(in rect: NSRect) {
    neoBrandImage?.draw(in: rect, from: .zero, operation: .sourceOver,
                        fraction: 1, respectFlipped: true, hints: nil)
}

// MARK: - IPC

/// Single JSON line to Rust over stdout.
func emitEvent(_ event: [String: Any]) {
    guard let data = try? JSONSerialization.data(withJSONObject: event),
          let line = String(data: data, encoding: .utf8)
    else { return }
    fputs(line + "\n", stdout)
    fflush(stdout)
}

/// Diagnostic logging to stderr (visible in the `tauri dev` console).
func logErr(_ message: String) {
    FileHandle.standardError.write((message + "\n").data(using: .utf8) ?? Data())
}

struct VoiceConfig {
    // Fallback ate o Rust mandar o config por IPC (get_voice_config). neo-voice
    // roda no neo-host (LXC) da LAN; o Rust sobrescreve com NEO_VOICE_WS_URL.
    var wsBaseUrl: String = "ws://192.168.4.210:5002"
    var apiKey: String?
    var voice: String?
    var backend: String = "coqui"
    var language: String?
    var benchTiming = false
    /// Segundos de ociosidade ate o chip do Modo Live se fechar sozinho. Vem do
    /// Rust (NEO_NOTCH_IDLE_TIMEOUT_S); 0 = nunca fecha por inatividade.
    var idleTimeoutS: Double = 15
    /// Microfone escolhido pelo usuario no painel, por NOME (o mesmo string no
    /// CoreAudio, no AVCaptureDevice e no enumerateDevices do webview). nil/vazio
    /// = padrao do sistema. Toda captura TENTA este device e cai no padrao se ele
    /// sumiu ou nao entregar audio.
    var inputDeviceName: String?
}

// MARK: - Audio route

/// Por onde o som esta SAINDO agora, e o que isso implica para a captura.
///
/// Duas coisas que o macOS faz nas nossas costas e que degradavam o audio do
/// sistema inteiro enquanto o Neo escutava:
///
///  1. O Voice Processing I/O (o AEC da Apple, `setVoiceProcessingEnabled`) e
///     DUPLEX: para cancelar o eco ele abre tambem o dispositivo de SAIDA padrao
///     e o poe em modo "voice chat" -- taxa forcada e ducking do audio dos outros
///     apps. So vale a pena quando a saida e um ALTO-FALANTE, porque ai a musica
///     volta pelo ar e vaza no mic. Em FONE (Bluetooth ou P2) nao ha vazamento --
///     o som toca no seu ouvido -- e ligar o VPIO e so prejuizo.
///
///  2. Abrir o microfone de um fone Bluetooth derruba o dispositivo de A2DP
///     (estereo, alta fidelidade) para HFP/SCO (mono, ~16 kHz, som de telefone),
///     nos dois sentidos. Entao, quando o mic padrao e Bluetooth, capturamos pelo
///     mic INTERNO: o fone continua em A2DP e a musica nao vaza.
///
/// `NEO_AUDIO_AEC` = `auto` (default) | `on` | `off` forca a decisao quando o
/// transporte engana (ex.: caixa de som Bluetooth, onde a musica VAZA mas o
/// transporte parece fone).
///
/// O Rust tem a mesma leitura em `services/audio_route.rs` (para o sidecar da
/// wake word e para o webview). Sao processos diferentes: cada um resolve a rota
/// no instante em que abre o mic, que e a unica forma de nunca usar uma leitura
/// velha -- fone entra e sai a qualquer momento.
struct AudioRoute {
    /// Ligar o cancelamento de eco da Apple? Hoje so informativo no notch: a
    /// captura migrou p/ AVCaptureSession, que nao tem VPIO. Ver beginCapture.
    let aec: Bool
    /// `true` se o mic padrao do sistema e um fone Bluetooth -- nesse caso
    /// preferimos o mic INTERNO (abrir o mic do fone o derruba p/ HFP).
    let defaultInputIsBluetooth: Bool
    /// Nome do mic embutido, para casar com o `localizedName` do AVCaptureDevice.
    let builtinInputName: String
    /// Para o log: "builtin-speaker", "headphones", "bluetooth", "usb", ...
    let outputTransport: String

    static func resolve() -> AudioRoute {
        // AEC (VPIO) DESLIGADO por padrao. Motivo empirico (diag 2026-07-19): com
        // o sidecar da wake word capturando o mic o tempo todo, o VPIO ou entrega
        // 0 frames (perde a disputa) ou, quando entrega, manda audio MUDO (o AEC
        // cancela a propria voz do usuario) -> o VAD do neo-voice nunca ve fala.
        var aec = false
        switch ProcessInfo.processInfo.environment["NEO_AUDIO_AEC"]?.lowercased() {
        case "on", "1", "true": aec = true
        case "off", "0", "false": aec = false
        default: break
        }
        let builtin = Self.builtinInputID()
        return AudioRoute(
            aec: aec,
            defaultInputIsBluetooth: Self.defaultInputIsBluetooth(),
            builtinInputName: builtin != 0 ? (Self.deviceName(builtin) ?? "") : "",
            outputTransport: Self.outputTransport()
        )
    }

    /// Transporte da saida padrao agora (para diagnostico do playback do TTS).
    static func currentOutputTransport() -> String { Self.outputTransport() }

    // ---------------------------------------------------------------- CoreAudio

    /// `kAudioObjectSystemObject` chega como Int32 no Swift; a API quer AudioObjectID.
    private static let systemObject = AudioObjectID(kAudioObjectSystemObject)

    private static func address(
        _ selector: AudioObjectPropertySelector,
        _ scope: AudioObjectPropertyScope
    ) -> AudioObjectPropertyAddress {
        AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: scope,
            mElement: kAudioObjectPropertyElementMain
        )
    }

    private static func u32(
        _ object: AudioObjectID,
        _ selector: AudioObjectPropertySelector,
        _ scope: AudioObjectPropertyScope = kAudioObjectPropertyScopeGlobal
    ) -> UInt32? {
        var addr = address(selector, scope)
        var value: UInt32 = 0
        var size = UInt32(MemoryLayout<UInt32>.size)
        let status = AudioObjectGetPropertyData(object, &addr, 0, nil, &size, &value)
        return status == noErr ? value : nil
    }

    private static func isBluetooth(_ device: AudioDeviceID) -> Bool {
        guard let transport = u32(device, kAudioDevicePropertyTransportType) else { return false }
        return transport == kAudioDeviceTransportTypeBluetooth
            || transport == kAudioDeviceTransportTypeBluetoothLE
    }

    private static func outputTransport() -> String {
        guard let output = u32(systemObject, kAudioHardwarePropertyDefaultOutputDevice),
              let transport = u32(output, kAudioDevicePropertyTransportType)
        else { return "unknown" }

        switch transport {
        case kAudioDeviceTransportTypeBuiltIn:
            // A saida embutida e duas coisas: o alto-falante ou o fone no P2. O
            // data source diferencia ('hdpn' = headphones).
            let source = u32(output, kAudioDevicePropertyDataSource, kAudioObjectPropertyScopeOutput)
            let headphones: UInt32 = 0x6864_706E // 'hdpn'
            return source == headphones ? "headphones" : "builtin-speaker"
        case kAudioDeviceTransportTypeBluetooth, kAudioDeviceTransportTypeBluetoothLE:
            return "bluetooth"
        case kAudioDeviceTransportTypeUSB:
            return "usb"
        case kAudioDeviceTransportTypeHDMI, kAudioDeviceTransportTypeDisplayPort:
            return "hdmi"
        case kAudioDeviceTransportTypeAirPlay:
            return "airplay"
        default:
            return "other"
        }
    }

    private static func defaultInputIsBluetooth() -> Bool {
        guard let input = u32(systemObject, kAudioHardwarePropertyDefaultInputDevice)
        else { return false }
        return isBluetooth(input)
    }

    /// Nome CoreAudio do device -- casa com o `localizedName` do AVCaptureDevice,
    /// que e como escolhemos o microfone (ver VoiceController.pickCaptureDevice).
    private static func deviceName(_ device: AudioDeviceID) -> String? {
        var addr = address(kAudioObjectPropertyName, kAudioObjectPropertyScopeGlobal)
        var cf: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        guard AudioObjectGetPropertyData(device, &addr, 0, nil, &size, &cf) == noErr,
              let value = cf?.takeRetainedValue() as String?
        else { return nil }
        return value
    }

    /// O mic embutido do Mac: transporte 'bltn' e com canais de entrada.
    private static func builtinInputID() -> AudioDeviceID {
        var addr = address(kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(systemObject, &addr, 0, nil, &size) == noErr,
              size > 0
        else { return 0 }

        let count = Int(size) / MemoryLayout<AudioDeviceID>.size
        var devices = [AudioDeviceID](repeating: 0, count: count)
        guard AudioObjectGetPropertyData(systemObject, &addr, 0, nil, &size, &devices) == noErr
        else { return 0 }

        for device in devices {
            guard u32(device, kAudioDevicePropertyTransportType) == kAudioDeviceTransportTypeBuiltIn,
                  hasInput(device)
            else { continue }
            return device
        }
        return 0
    }

    private static func hasInput(_ device: AudioDeviceID) -> Bool {
        var addr = address(kAudioDevicePropertyStreamConfiguration, kAudioObjectPropertyScopeInput)
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(device, &addr, 0, nil, &size) == noErr, size > 0
        else { return false }

        let raw = UnsafeMutableRawPointer.allocate(byteCount: Int(size), alignment: 16)
        defer { raw.deallocate() }
        guard AudioObjectGetPropertyData(device, &addr, 0, nil, &size, raw) == noErr else { return false }

        let list = raw.assumingMemoryBound(to: AudioBufferList.self)
        let buffers = UnsafeMutableAudioBufferListPointer(list)
        return buffers.contains { $0.mNumberChannels > 0 }
    }
}

// MARK: - Cyberpunk Design Tokens
//
// Shared palette/type recipe for the notch island + Live chip, ported from
// the "Cyberpunk" (glassdark) theme applied to the main window (see
// src/styles/themes.css, `[data-theme='glassdark']`) so all three surfaces
// read as one system: near-black red-tinted glass, angular 4px corners,
// monospace uppercase chrome labels, solid neon red on primary actions.
enum CP {
    static let red = NSColor(calibratedRed: 1.0, green: 0.176, blue: 0.239, alpha: 1.0)          // #ff2d3d
    static let redBright = NSColor(calibratedRed: 1.0, green: 0.271, blue: 0.325, alpha: 1.0)     // #ff4553 hover
    static let redInk = NSColor(calibratedRed: 0.039, green: 0.027, blue: 0.031, alpha: 1.0)      // #0a0708
    static let glassTint = NSColor(calibratedRed: 0.035, green: 0.027, blue: 0.035, alpha: 0.62)  // app-bg
    static let surface1 = NSColor(calibratedWhite: 1.0, alpha: 0.05)
    static let surfaceBorder = NSColor(calibratedRed: 1.0, green: 0.118, blue: 0.176, alpha: 0.16)
    static let accentBg = NSColor(calibratedRed: 1.0, green: 0.078, blue: 0.157, alpha: 0.12)     // gd-accent-bg
    static let accentBorder = NSColor(calibratedRed: 1.0, green: 0.118, blue: 0.176, alpha: 0.5)  // gd-accent-border
    static let hairline = NSColor(calibratedRed: 1.0, green: 0.118, blue: 0.176, alpha: 0.35)     // app-border
    static let textMuted = NSColor.white.withAlphaComponent(0.38)
    static let cardRadius: CGFloat = 4
    /// Preto do recorte da notch. A pilula do Modo Live precisa da MESMA cor
    /// da camera housing: com o vidro translucido dos outros estados, a "asa"
    /// aparece como um retangulo claro colado num buraco preto.
    static let notchBlack = NSColor(calibratedRed: 0.016, green: 0.012, blue: 0.016, alpha: 1.0)

    static func mono(_ size: CGFloat, _ weight: NSFont.Weight = .semibold) -> NSFont {
        NSFont.monospacedSystemFont(ofSize: size, weight: weight)
    }
}

/// Relogio e resposta de nivel COMPARTILHADOS pelas superficies do Modo Live:
/// a ilha (asas em volta do recorte), o chip logo abaixo da notch e o HUD que o
/// webview desenha dentro da janela (`LiveOverlayCyberpunk.css`).
///
/// Existe porque as tres rodavam ISOLADAS: cada uma com o proprio periodo de
/// animacao e -- pior -- com uma curva de VU diferente, entao a mesma voz mexia
/// as barras de cada superficie numa altura e num ritmo diferentes. Aqui os
/// numeros sao os keyframes do CSS, e o relogio e o de PAREDE (o mesmo do CSS):
/// contar quadros faz o nativo atrasar em relacao ao webview no primeiro frame
/// que cair.
///
/// Mexeu aqui? A curva de nivel tem um espelho em `src/lib/liveMotion.ts`.
enum LiveMotion {
    /// Periodos das barras do equalizador, em segundos (cyberBar1..5 no CSS).
    static let barPeriods: [Double] = [1.1, 0.9, 1.3, 1.0, 1.2]
    /// Piscada dos pontos de "processando" (cyberDotBlink1..3): mesmo periodo,
    /// cada ponto acendendo num instante diferente do ciclo.
    static let dotPeriod: Double = 1.2
    static let dotOffsets: [CGFloat] = [0.1, 0.5, 0.8]
    /// Constante de tempo do VU = `transition: transform 0.09s` do equalizador.
    static let levelSmoothing: Double = 0.09
    /// Entrada/saida do Modo Live = `cyberLiveIn 0.28s` do HUD do webview. As
    /// duas superficies tem de acabar de abrir no MESMO instante.
    static let enterDuration: Double = 0.28
    static let exitDuration: Double = 0.18

    /// 0...1 dentro de um ciclo de `period` segundos, ancorado no relogio.
    static func phase(_ period: Double, at time: Double = CACurrentMediaTime()) -> CGFloat {
        CGFloat(time.truncatingRemainder(dividingBy: period) / period)
    }

    /// Onda 0...1 equivalente a um keyframe `0%,100% -> 50%` com ease-in-out
    /// (que e exatamente meia cossenoide).
    static func wave(_ period: Double, at time: Double = CACurrentMediaTime()) -> CGFloat {
        0.5 - 0.5 * cos(phase(period, at: time) * 2 * .pi)
    }

    /// Alpha 0.2...1 de um ponto de "processando", com o pico curto do keyframe.
    static func blink(index: Int, at time: Double = CACurrentMediaTime()) -> CGFloat {
        let t = phase(dotPeriod, at: time)
        let offset = dotOffsets[index % dotOffsets.count]
        return 0.2 + 0.8 * pow(max(0, cos((t - offset) * 2 * .pi)), 6)
    }

    /// RMS do microfone -> nivel 0...1. Ganho 8, gama 0.65 e piso de ruido 0.18
    /// (fala normal tem RMS ~0.02-0.15, entao sem ganho a barra nao sai do lugar
    /// e sem piso o ruido de sala deixa o equalizador inflado parado).
    /// ESPELHO EXATO de `levelFromRms` em src/lib/liveMotion.ts.
    static func level(rms: Float) -> CGFloat {
        let curved = powf(min(1, max(0, rms) * 8), 0.65)
        let floorNoise: Float = 0.18
        return CGFloat(min(1, max(0, (curved - floorNoise) / (1 - floorNoise))))
    }
}

/// Faint red HUD grid, matching `.app::after` in the web theme — drawn crisp
/// directly over the glass rather than behind it.
func cpDrawGrid(in rect: NSRect, cell: CGFloat = 22) {
    CP.red.withAlphaComponent(0.05).setStroke()
    let path = NSBezierPath()
    path.lineWidth = 1
    var x = rect.minX
    while x <= rect.maxX {
        path.move(to: NSPoint(x: x.rounded(), y: rect.minY))
        path.line(to: NSPoint(x: x.rounded(), y: rect.maxY))
        x += cell
    }
    var y = rect.minY
    while y <= rect.maxY {
        path.move(to: NSPoint(x: rect.minX, y: y.rounded()))
        path.line(to: NSPoint(x: rect.maxX, y: y.rounded()))
        y += cell
    }
    path.stroke()
}

/// CRT scanline band sweeping top-to-bottom, matching `.app::before`
/// (`gdScan`) in the web theme. `phase` is 0...1, looped by the caller.
func cpDrawScanline(in rect: NSRect, phase: CGFloat, bandHeight: CGFloat = 64) {
    let travel = rect.height + bandHeight * 2
    let y = rect.minY - bandHeight + phase * travel
    let band = NSRect(x: rect.minX, y: y, width: rect.width, height: bandHeight)
    guard band.intersects(rect) else { return }
    NSGraphicsContext.saveGraphicsState()
    NSBezierPath(rect: rect).addClip()
    let gradient = NSGradient(colorsAndLocations:
        (CP.red.withAlphaComponent(0), CGFloat(0.0)),
        (CP.red.withAlphaComponent(0.09), CGFloat(0.5)),
        (CP.red.withAlphaComponent(0), CGFloat(1.0))
    )
    gradient?.draw(in: band, angle: 90)
    NSGraphicsContext.restoreGraphicsState()
}

/// Thin red accent hairline along the top edge, matching
/// `.window-titlebar::before`. Assumes an `isFlipped` view (y grows down).
func cpDrawTopHairline(in rect: NSRect) {
    let gradient = NSGradient(colorsAndLocations:
        (CP.red.withAlphaComponent(0), CGFloat(0.0)),
        (CP.red.withAlphaComponent(0.7), CGFloat(0.5)),
        (CP.red.withAlphaComponent(0), CGFloat(1.0))
    )
    gradient?.draw(in: NSRect(x: rect.minX, y: rect.minY, width: rect.width, height: 1), angle: 0)
}

/// Uppercase monospace chrome label — status readouts, tabs, keycaps — matching
/// the web theme's `text-transform: uppercase; font-family: var(--gd-mono)`.
func cpDrawLabel(_ text: String, in rect: NSRect, size: CGFloat, weight: NSFont.Weight = .bold, color: NSColor, alignment: NSTextAlignment = .left, tracking: CGFloat = 0.06) {
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = alignment
    paragraph.lineBreakMode = .byTruncatingTail
    let attrs: [NSAttributedString.Key: Any] = [
        .font: CP.mono(size, weight),
        .foregroundColor: color,
        .paragraphStyle: paragraph,
        .kern: tracking * size
    ]
    text.uppercased().draw(in: rect, withAttributes: attrs)
}

// MARK: - Temas da ilha (cyberpunk | zen | minimal)
//
// Cyberpunk e a ilha que ja existia: o desenho dela continua sendo o do `CP` e
// das funcoes `cp*`, sem passar por aqui. Zen e Minimal seguem o "modelo A" do
// prototipo de musica (neo-notch-music-layouts.html, "Docked Mini-Bar"): o que
// toca no navegador fica numa barra ACOPLADA na base da ilha expandida, a
// pilula mostra capa + onda e o peek ganha capa, titulo, controles e progresso.
// A escolha vem do Rust (`island_theme`), gravada no painel de Configuracoes.

enum IslandThemeId: String {
    case cyberpunk, zen, minimal
}

/// Cor por hex (0xRRGGBB), na mesma conta do CSS do prototipo.
func ilhaCor(_ hex: UInt32, _ alpha: CGFloat = 1) -> NSColor {
    NSColor(calibratedRed: CGFloat((hex >> 16) & 0xff) / 255,
            green: CGFloat((hex >> 8) & 0xff) / 255,
            blue: CGFloat(hex & 0xff) / 255,
            alpha: alpha)
}

struct IslandTheme {
    let id: IslandThemeId
    /// Acento principal (botao cheio, contador, faixa atual).
    let accent: NSColor
    /// Segundo tom do acento (o ciano do Zen; no Minimal e o proprio branco).
    let accent2: NSColor
    let accentSoft: NSColor
    /// Ponto de status da faixa ("Ativo" no Minimal, "online" no Zen).
    let online: NSColor
    let onlineLabel: String
    /// Tinta do glifo sobre o acento cheio.
    let ink: NSColor
    /// Fundo da ilha (o preto da notch, levemente tingido).
    let shell: NSColor
    let cardBg: NSColor
    let cardBorder: NSColor
    let cardRadius: CGFloat
    /// Quinas de baixo por estado: a ilha e a notch crescendo, o raio cresce junto.
    let pillRadius: CGFloat
    let peekRadius: CGFloat
    let expandedRadius: CGFloat
    /// Abertura da moldura: Minimal sem quique (Liquid Morph), Zen com um
    /// quique curto (Organic Ripple).
    let growDuration: Double
    let growCurve: CAMediaTimingFunction
    let liveCurve: CAMediaTimingFunction
    /// Segunda linha do cabecalho da expandida.
    let subline: String
    let subColor: NSColor
    /// Entrada dos blocos da expandida (cabecalho, prompt, palco, barra de
    /// musica): atraso de cada um, duracao, quanto sobem e de que escala saem.
    /// Zen entra em cascata; Minimal entra junto.
    let stagger: [Double]
    let entryDuration: Double
    let entryLift: CGFloat
    let entryScale: CGFloat

    /// Zen e Minimal: layout do modelo A (barra de musica acoplada).
    var modeloA: Bool { id != .cyberpunk }
    var isZen: Bool { id == .zen }
    /// Quanto dura a entrada inteira (do primeiro bloco ao ultimo).
    var entryTotal: Double { (stagger.max() ?? 0) + entryDuration }

    static let cyberpunk = IslandTheme(
        id: .cyberpunk,
        accent: CP.red, accent2: CP.red, accentSoft: CP.accentBg,
        online: CP.red, onlineLabel: "online", ink: CP.redInk,
        shell: CP.notchBlack, cardBg: CP.surface1, cardBorder: CP.surfaceBorder,
        cardRadius: CP.cardRadius, pillRadius: 11, peekRadius: 16, expandedRadius: 22,
        growDuration: 0.34, growCurve: CAMediaTimingFunction(controlPoints: 0.34, 1.32, 0.64, 1),
        liveCurve: CAMediaTimingFunction(controlPoints: 0.18, 1.5, 0.32, 1),
        subline: "", subColor: CP.textMuted,
        stagger: [0], entryDuration: 0.22, entryLift: 0, entryScale: 1)

    static let minimal = IslandTheme(
        id: .minimal,
        accent: ilhaCor(0xf4f4f5), accent2: .white, accentSoft: NSColor.white.withAlphaComponent(0.10),
        online: ilhaCor(0x34d399), onlineLabel: "Ativo", ink: ilhaCor(0x09090b),
        shell: ilhaCor(0x08080a),
        cardBg: NSColor.white.withAlphaComponent(0.06), cardBorder: NSColor.white.withAlphaComponent(0.09),
        cardRadius: 14, pillRadius: 14, peekRadius: 20, expandedRadius: 26,
        growDuration: 0.42, growCurve: CAMediaTimingFunction(controlPoints: 0.22, 1, 0.36, 1),
        liveCurve: CAMediaTimingFunction(controlPoints: 0.22, 1, 0.36, 1),
        subline: "Pronto para comandos ou voz", subColor: NSColor.white.withAlphaComponent(0.45),
        stagger: [0, 0, 0, 0], entryDuration: 0.34, entryLift: 5, entryScale: 0.985)

    static let zen = IslandTheme(
        id: .zen,
        accent: ilhaCor(0x10f5a0), accent2: ilhaCor(0x06b6d4), accentSoft: ilhaCor(0x10f5a0, 0.13),
        online: ilhaCor(0x10f5a0), onlineLabel: "online", ink: ilhaCor(0x022c22),
        shell: ilhaCor(0x03090a),
        cardBg: ilhaCor(0x10f5a0, 0.055), cardBorder: ilhaCor(0x10f5a0, 0.18),
        cardRadius: 16, pillRadius: 15, peekRadius: 22, expandedRadius: 28,
        growDuration: 0.40, growCurve: CAMediaTimingFunction(controlPoints: 0.25, 1.15, 0.5, 1),
        liveCurve: CAMediaTimingFunction(controlPoints: 0.25, 1.15, 0.5, 1),
        subline: "Sintonia ativa · voz & contexto", subColor: ilhaCor(0x10f5a0, 0.75),
        stagger: [0.015, 0.065, 0.115, 0.16], entryDuration: 0.36, entryLift: 9, entryScale: 0.975)

    static func forId(_ id: IslandThemeId) -> IslandTheme {
        switch id {
        case .cyberpunk: return .cyberpunk
        case .zen: return .zen
        case .minimal: return .minimal
        }
    }
}

/// O tema em uso. Muda pelo IPC (`island_theme`); a ilha e o chip leem daqui a
/// cada desenho.
var islandTheme = IslandTheme.cyberpunk

/// ease-out ~ cubic-bezier(0.22, 1, 0.36, 1) do prototipo (quinta potencia).
func ilhaEaseOut(_ p: CGFloat) -> CGFloat {
    let x = max(0, min(1, p))
    return 1 - pow(1 - x, 5)
}

/// Texto em fonte do sistema (o modelo A e sentence-case, sem mono maiusculo).
func ilhaTexto(_ text: String, in rect: NSRect, size: CGFloat, weight: NSFont.Weight = .regular,
               color: NSColor, alignment: NSTextAlignment = .left, mono: Bool = false) {
    let paragraph = NSMutableParagraphStyle()
    paragraph.alignment = alignment
    paragraph.lineBreakMode = .byTruncatingTail
    let font = mono ? NSFont.monospacedDigitSystemFont(ofSize: size, weight: weight)
                    : NSFont.systemFont(ofSize: size, weight: weight)
    (text as NSString).draw(in: rect, withAttributes: [
        .font: font, .foregroundColor: color, .paragraphStyle: paragraph
    ])
}

/// Largura que um texto ocupa (para encostar o chip da fonte no titulo).
func ilhaLargura(_ text: String, size: CGFloat, weight: NSFont.Weight) -> CGFloat {
    ceil((text as NSString).size(withAttributes: [.font: NSFont.systemFont(ofSize: size, weight: weight)]).width)
}

/// A onda viva do modelo A: Minimal = uma senoide monocromatica; Zen = duas
/// ondas liquidas sobrepostas (menta + ciano), o "osciloscopio bioluminescente".
/// `nivel` (0...1) escala a amplitude: a voz no Live, o envelope na musica.
/// Parada, a onda deita numa linha quase reta.
func ilhaDesenharOnda(in r: NSRect, tema: IslandTheme, ativo: Bool, nivel: CGFloat = 1,
                      now: CFTimeInterval = CACurrentMediaTime()) {
    guard r.width > 2, let ctx = NSGraphicsContext.current?.cgContext else { return }
    typealias Camada = (cor: NSColor, largura: CGFloat, amp: CGFloat, freq: CGFloat, vel: CGFloat, fase: CGFloat)
    let camadas: [Camada]
    if tema.isZen {
        camadas = [
            (ativo ? tema.accent : tema.accent.withAlphaComponent(0.35), 1.6, 0.38, 10, 5.6, 0),
            (ativo ? tema.accent2.withAlphaComponent(0.82) : tema.accent2.withAlphaComponent(0.25), 1.1, 0.24, 14, 8.1, 1),
        ]
    } else {
        camadas = [(NSColor.white.withAlphaComponent(ativo ? 0.92 : 0.28), 1.6, 0.36, 10, 6.2, 0)]
    }
    let t = CGFloat(now)
    for c in camadas {
        let path = CGMutablePath()
        var x: CGFloat = 0
        while x <= r.width {
            let norm = x / r.width
            let env = sin(norm * .pi)
            let amp = ativo ? r.height * c.amp * env * max(0, min(1.2, nivel)) : 0.8
            let y = r.midY + sin(norm * c.freq - t * c.vel + c.fase) * amp
            if x == 0 { path.move(to: CGPoint(x: r.minX + x, y: y)) } else { path.addLine(to: CGPoint(x: r.minX + x, y: y)) }
            x += 1
        }
        ctx.saveGState()
        ctx.addPath(path)
        ctx.setStrokeColor(c.cor.cgColor)
        ctx.setLineWidth(c.largura)
        ctx.setLineCap(.round)
        ctx.setLineJoin(.round)
        ctx.strokePath()
        ctx.restoreGState()
    }
}

/// Avatar do Neo com o anel de sonar do tema Zen.
func ilhaDesenharAvatar(in r: NSRect, tema: IslandTheme, now: CFTimeInterval = CACurrentMediaTime()) {
    if tema.isZen {
        let p = CGFloat(now.truncatingRemainder(dividingBy: 2.4) / 2.4)
        let s = 0.85 + 0.9 * (1 - pow(1 - p, 2.2))
        let anel = NSRect(x: r.midX - r.width * s / 2, y: r.midY - r.height * s / 2,
                          width: r.width * s, height: r.height * s)
        tema.accent.withAlphaComponent(0.55 * (1 - p)).setStroke()
        let sonar = NSBezierPath(ovalIn: anel)
        sonar.lineWidth = 1
        sonar.stroke()
    }
    drawNeoBrand(in: r)
}

/// Microfone (mesmo traco do `drawMicGlyph` da ilha; a view e flipped).
func ilhaDesenharMic(in rect: NSRect, scale: CGFloat = 1.0, color: NSColor) {
    let w = rect.width * scale
    let h = rect.height * scale
    let r = NSRect(x: rect.midX - w / 2, y: rect.midY - h / 2, width: w, height: h)
    let s = min(w, h) / 20
    color.setStroke()
    let capsule = NSBezierPath(roundedRect: NSRect(x: r.midX - 3.4 * s, y: r.midY - 8.9 * s, width: 6.8 * s, height: 13 * s),
                               xRadius: 3.4 * s, yRadius: 3.4 * s)
    capsule.lineWidth = 1.5 * s
    capsule.stroke()
    let arc = NSBezierPath()
    arc.appendArc(withCenter: NSPoint(x: r.midX, y: r.midY - 1.4 * s), radius: 8.8 * s, startAngle: 205, endAngle: 335, clockwise: true)
    arc.lineWidth = 1.5 * s
    arc.lineCapStyle = .round
    arc.stroke()
    let stem = NSBezierPath()
    stem.move(to: NSPoint(x: r.midX, y: r.midY + 9.2 * s))
    stem.line(to: NSPoint(x: r.midX, y: r.midY + 11.6 * s))
    stem.move(to: NSPoint(x: r.midX - 4.2 * s, y: r.midY + 11.6 * s))
    stem.line(to: NSPoint(x: r.midX + 4.2 * s, y: r.midY + 11.6 * s))
    stem.lineWidth = 1.5 * s
    stem.lineCapStyle = .round
    stem.stroke()
}

/// Glifos de transporte: anterior | alternar (play/pause) | proxima.
func ilhaDesenharTransporte(_ acao: String, tocando: Bool, in r: NSRect, ink: NSColor, escala: CGFloat = 1) {
    ink.setFill()
    let c = NSPoint(x: r.midX, y: r.midY)
    let w: CGFloat = 6 * escala
    let h: CGFloat = 8 * escala
    func tri(_ x: CGFloat, direita: Bool) {
        let t = NSBezierPath()
        if direita {
            t.move(to: NSPoint(x: x - w / 2, y: c.y - h / 2))
            t.line(to: NSPoint(x: x + w / 2, y: c.y))
            t.line(to: NSPoint(x: x - w / 2, y: c.y + h / 2))
        } else {
            t.move(to: NSPoint(x: x + w / 2, y: c.y - h / 2))
            t.line(to: NSPoint(x: x - w / 2, y: c.y))
            t.line(to: NSPoint(x: x + w / 2, y: c.y + h / 2))
        }
        t.close()
        t.fill()
    }
    switch acao {
    case "anterior": tri(c.x - 3 * escala, direita: false); tri(c.x + 3 * escala, direita: false)
    case "proxima": tri(c.x - 3 * escala, direita: true); tri(c.x + 3 * escala, direita: true)
    default:
        if tocando {
            let bw = 2.8 * escala, bh = 9.5 * escala
            NSBezierPath(roundedRect: NSRect(x: c.x - bw - 1.2 * escala, y: c.y - bh / 2, width: bw, height: bh), xRadius: 0.8, yRadius: 0.8).fill()
            NSBezierPath(roundedRect: NSRect(x: c.x + 1.2 * escala, y: c.y - bh / 2, width: bw, height: bh), xRadius: 0.8, yRadius: 0.8).fill()
        } else {
            tri(c.x + 1 * escala, direita: true)
        }
    }
}

/// Capa da faixa: a miniatura do YouTube recortada em quadrado (aspect-fill);
/// sem ela, um degrade com a cor tirada do titulo e uma nota. Pausada, a capa
/// encolhe e escurece um pouco (o "respiro" do Dynamic Island).
func ilhaDesenharCapa(_ m: MusicaAgora, in r0: NSRect, raio: CGFloat, tema: IslandTheme, anel: Bool = false) {
    let r = m.tocando ? r0 : r0.insetBy(dx: r0.width * 0.045, dy: r0.height * 0.045)
    let forma = NSBezierPath(roundedRect: r, xRadius: raio, yRadius: raio)
    if anel && tema.isZen {
        tema.accent.withAlphaComponent(0.18).setFill()
        NSBezierPath(roundedRect: r.insetBy(dx: -2.5, dy: -2.5), xRadius: raio + 2.5, yRadius: raio + 2.5).fill()
    }
    NSGraphicsContext.saveGraphicsState()
    forma.addClip()
    if let img = musica.capa(m), img.size.width > 0, img.size.height > 0 {
        let k = max(r.width / img.size.width, r.height / img.size.height)
        let w = img.size.width * k, h = img.size.height * k
        img.draw(in: NSRect(x: r.midX - w / 2, y: r.midY - h / 2, width: w, height: h),
                 from: .zero, operation: .sourceOver, fraction: 1, respectFlipped: true, hints: nil)
    } else {
        let semente = m.titulo.unicodeScalars.reduce(UInt32(7)) { ($0 &* 31 &+ $1.value) & 0xffff }
        let h1 = CGFloat(semente % 360) / 360
        let a = NSColor(calibratedHue: h1, saturation: 0.62, brightness: 0.42, alpha: 1)
        let b = NSColor(calibratedHue: (h1 + 0.12).truncatingRemainder(dividingBy: 1), saturation: 0.7, brightness: 0.78, alpha: 1)
        NSGradient(starting: a, ending: b)?.draw(in: r, angle: -45)
        ilhaTexto("♪", in: NSRect(x: r.minX, y: r.midY - r.height * 0.33, width: r.width, height: r.height * 0.7),
                  size: r.height * 0.5, weight: .semibold, color: NSColor.white.withAlphaComponent(0.78), alignment: .center)
    }
    if !m.tocando {
        NSColor.black.withAlphaComponent(0.24).setFill()
        r.fill()
    }
    NSGraphicsContext.restoreGraphicsState()
    let borda = NSBezierPath(roundedRect: r.insetBy(dx: 0.5, dy: 0.5), xRadius: raio, yRadius: raio)
    borda.lineWidth = 1
    ((anel && tema.isZen) ? tema.accent.withAlphaComponent(0.45) : NSColor.white.withAlphaComponent(anel ? 0.16 : 0.15)).setStroke()
    borda.stroke()
}

/// Barra de progresso: trilho branco 12% e o trecho tocado no acento (Zen em
/// degrade menta -> ciano com brilho; Minimal branco).
func ilhaDesenharProgresso(in r: NSRect, progresso: CGFloat, tema: IslandTheme) {
    let raio = r.height / 2
    NSColor.white.withAlphaComponent(0.12).setFill()
    NSBezierPath(roundedRect: r, xRadius: raio, yRadius: raio).fill()
    let p = max(0, min(1, progresso))
    guard p > 0.001 else { return }
    let feito = NSRect(x: r.minX, y: r.minY, width: max(r.height, r.width * p), height: r.height)
    let caminho = NSBezierPath(roundedRect: feito, xRadius: raio, yRadius: raio)
    if tema.isZen {
        tema.accent.withAlphaComponent(0.22).setFill()
        NSBezierPath(roundedRect: feito.insetBy(dx: -1.5, dy: -1.5), xRadius: raio + 1.5, yRadius: raio + 1.5).fill()
        NSGradient(starting: tema.accent, ending: tema.accent2)?.draw(in: caminho, angle: 0)
    } else {
        tema.accent.setFill()
        caminho.fill()
    }
}

/// "3:07" (ou "1:02:03").
func ilhaTempo(_ s: Double) -> String {
    let t = max(0, Int(s.rounded(.down)))
    if t >= 3600 { return String(format: "%d:%02d:%02d", t / 3600, (t / 60) % 60, t % 60) }
    return String(format: "%d:%02d", t / 60, t % 60)
}

// MARK: - Models

enum IslandState {
    case idle
    /// Modo Live ligado: a ilha vira uma pilula que ABRACA o recorte da notch,
    /// microfone numa asa e stop na outra. E o unico estado que aparece sozinho,
    /// sem ninguem passar o mouse -- por isso so tem dois alvos e nada mais.
    case live
    /// Notícia tocando (NoticiasPlayer): a mesma pilula do Live, abracando o
    /// recorte, com o equalizador numa asa e play/pause + proxima na outra.
    /// Aparece sozinha enquanto toca -- e o "esta tocando" do iPhone/Mac.
    case player
    case peek
    case expanded
}

/// What the expanded stage area is currently showing.
/// O que a area central da ilha EXPANDIDA esta mostrando. Nao ha estado de
/// escuta: a ilha nao captura audio -- o microfone dela liga o Modo Live, que
/// tem as proprias superficies (asas + chip).
enum Activity {
    case none        // notifications list
    case thinking    // agent turn in flight
    case answering   // agent answered
}

struct NotchNotification {
    let id: String
    let kind: String          // "chat" | "spark"
    let title: String
    let subtitle: String
    let createdAt: TimeInterval
    let primaryAction: String? // action_type of the first action, if any
    /// Ações que DECIDEM algo (liberar dado, aprovar missão): nunca saem de um clique
    /// no corpo do card. O card mostra os botões e só o botão decide.
    let botoesDecisao: [String]
    /// Card de decisão: segunda linha do corpo (destino) e o aviso de origem (⚠️), se houver.
    let detalhe: String
    let aviso: String
    /// Pedido de liberação: instante (epoch) em que vence. Vencido, o card sai da lista.
    let expiraEm: TimeInterval?
}

/// Tipos de ação que consentem ou negam. Mesma lista no Rust (process_notification_action).
private let acoesDeDecisao: Set<String> = ["liberar", "recusar", "approve", "cancel", "retry", "crew_allow", "crew_deny", "crew_approve"]
private let rotuloDaDecisao: [String: String] = [
    "crew_allow": "Permitir", "crew_deny": "Recusar", "crew_approve": "Aprovar",
    "liberar": "Liberar", "recusar": "Recusar", "approve": "Aprovar", "cancel": "Cancelar", "retry": "Tentar",
]

/// Recorte fisico da notch (a camera housing) de uma tela.
///
/// O macOS nao expoe a notch: expoe as duas areas UTILIZAVEIS da barra de menu,
/// uma de cada lado dela. O que sobra entre as duas E a notch. Tela sem notch
/// (monitor externo, Mac mais velho) devolve nil, e a pilula do Modo Live vira
/// uma barrinha comum, sem miolo cego.
enum NotchGeometry {
    static func size(on screen: NSScreen) -> NSSize? {
        guard #available(macOS 12.0, *),
              let left = screen.auxiliaryTopLeftArea,
              let right = screen.auxiliaryTopRightArea
        else { return nil }
        let width = screen.frame.width - left.width - right.width
        guard width > 1 else { return nil }
        return NSSize(width: width, height: max(left.height, right.height))
    }
}

// MARK: - Fullscreen detection

/// "Tem alguem em tela cheia nesta tela?" — a ilha flutua em `.statusBar` com
/// `.fullScreenAuxiliary`, entao por padrao ela fica POR CIMA de video em tela
/// cheia (YouTube, Netflix, player). Aqui decidimos quando sumir.
///
/// O sinal e a janela em si, nao "tem video tocando": procuramos uma janela de
/// OUTRO app, na camada normal (layer 0), cobrindo a tela inteira INCLUSIVE a
/// faixa do menu bar. Essa ultima condicao e o que separa tela cheia de janela
/// so maximizada — o macOS nao deixa uma janela normal invadir o menu bar, entao
/// a maximizada sempre para na altura dele.
enum FullscreenProbe {
    /// Retangulo da tela em coordenadas do CoreGraphics (origem no topo-esquerdo
    /// da tela zero, y crescendo pra BAIXO) — `CGWindowListCopyWindowInfo`
    /// devolve bounds nesse sistema, e o AppKit usa o oposto.
    private static func cgRect(of screen: NSScreen) -> CGRect {
        let frame = screen.frame
        guard let zero = NSScreen.screens.first else { return frame }
        return CGRect(
            x: frame.origin.x,
            y: zero.frame.maxY - frame.maxY,
            width: frame.width,
            height: frame.height
        )
    }

    static func isCovering(_ screen: NSScreen) -> Bool {
        let target = cgRect(of: screen)

        // Num espaco de tela cheia o menu bar nao fica reservado, entao
        // visibleFrame encosta no topo do frame. Isso libera a variante "ajustar
        // abaixo da camera" dos MacBooks com notch, em que a janela comeca
        // ABAIXO do notch e, so pelos bounds, seria identica a uma maximizada.
        let menuBarFree = screen.visibleFrame.maxY >= screen.frame.maxY - 1
        var topSlack: CGFloat = 1
        if menuBarFree {
            if #available(macOS 12.0, *) {
                topSlack = max(topSlack, screen.safeAreaInsets.top)
            }
        }

        // `.optionOnScreenOnly` ja limpa janelas minimizadas/de outro espaco.
        // Nada aqui depende de kCGWindowName, que e o unico campo que exigiria
        // permissao de Gravacao de Tela.
        guard let windows = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
        ) as? [[String: Any]] else { return false }

        let selfPID = Int(ProcessInfo.processInfo.processIdentifier)

        for window in windows {
            guard (window[kCGWindowLayer as String] as? Int) == 0 else { continue }
            guard (window[kCGWindowOwnerPID as String] as? Int) != selfPID else { continue }
            if let alpha = window[kCGWindowAlpha as String] as? Double, alpha <= 0.01 { continue }
            guard let raw = window[kCGWindowBounds as String] as? [String: Any],
                  let bounds = CGRect(dictionaryRepresentation: raw as CFDictionary)
            else { continue }

            let slack: CGFloat = 2
            let coversWidth = bounds.minX <= target.minX + slack && bounds.maxX >= target.maxX - slack
            let reachesBottom = bounds.maxY >= target.maxY - slack
            let coversTopStrip = bounds.minY <= target.minY + topSlack
            if coversWidth && reachesBottom && coversTopStrip { return true }
        }
        return false
    }
}

// MARK: - Voice (native STT + TTS)

/// Captures the microphone, streams PCM int16 16k to neo-voice `/ws/panel`
/// (STT), and plays back TTS PCM from `/ws/tts`. Half-duplex: the mic is muted
/// while Neo speaks. Mirrors the protocol in liveVoiceService.ts.
// NSObject: o delegate da AVCaptureSession (AVCaptureAudioDataOutputSampleBufferDelegate)
// exige NSObjectProtocol, que o Swift so da por heranca.
final class VoiceController: NSObject {
    var cfg = VoiceConfig()

    var onPartial: ((String) -> Void)?
    /// (texto corrigido, transcricao crua). O `raw` vem do neo-voice quando o
    /// corretor de ASR mexeu no texto (stt_text.py) — segue p/ o metadata do turno.
    var onFinal: ((String, String?) -> Void)?
    var onError: ((String) -> Void)?
    var onListeningChanged: ((Bool) -> Void)?
    var onSpeakingChanged: ((Bool) -> Void)?
    var onLevel: ((CGFloat) -> Void)?

    private let session = URLSession(configuration: .default)

    // STT
    private var sttTask: URLSessionWebSocketTask?
    // Captura por AVCaptureSession, nao por AVAudioEngine: o inputNode do
    // AVAudioEngine NAO troca de dispositivo. `setDeviceID` e aceito (o device
    // realmente muda) mas o no continua reportando o formato do device antigo e
    // nunca converge, entao o tap nasce com formato errado e entrega ZERO frames
    // -- era o "Sem audio do microfone" com fone Bluetooth. A AVCaptureSession
    // abre o device escolhido de verdade, sem mexer no padrao do sistema.
    private let captureSession = AVCaptureSession()
    private let captureQueue = DispatchQueue(label: "com.neo.notch.capture")
    private var captureOutput: AVCaptureAudioDataOutput?
    private var converter: AVAudioConverter?
    private var outFormat: AVAudioFormat?
    /// Formato real entregue pelo device, descoberto no PRIMEIRO buffer. O
    /// conversor p/ 16k e criado ai -- nunca a partir de um formato "declarado",
    /// que foi exatamente a armadilha do AVAudioEngine.
    private var inFormat: AVAudioFormat?
    private var micMuted = false
    private(set) var listening = false
    private var framesReceived = 0
    // Diagnóstico do porquê "capta mas nao transcreve": quantos frames o tap
    // entregou (framesReceived) vs quantos foram DE FATO enviados ao WS
    // (framesSent). Divergência = audio capturado mas nao transmitido.
    private var framesSent = 0
    private var diagAec = false
    private var diagInSR: Double = 0
    private var diagPeakRms: Float = 0 // maior RMS visto -> distingue sinal real de audio mudo
    private var diagDevice = ""        // microfone realmente aberto
    /// Segunda tentativa: o device preferido nao entregou audio, entao esta
    /// captura ignora a preferencia e usa o padrao do sistema. Resetado a cada
    /// nova sessao de escuta.
    private var deviceFallback = false

    // TTS
    private var ttsTask: URLSessionWebSocketTask?
    private let playEngine = AVAudioEngine()
    private let player = AVAudioPlayerNode()
    private var playerFormat: AVAudioFormat?
    private var pendingBuffers = 0
    private var ttsDone = false
    private(set) var speaking = false
    // Diagnóstico do playback do TTS: chunks de PCM recebidos, se o playEngine
    // chegou a tocar, e o erro do start() (hoje engolido por um catch silencioso).
    private var diagTtsChunks = 0
    private var diagPlayStarted = false
    private var diagTtsErr = ""
    private var pendingBenchTrace: String?
    private var speakingBenchTrace: String?
    private var benchRenderTapInstalled = false

    #if NEO_NOTCH_PLAYBACK_BENCH
    private(set) var playbackBenchRendered = false
    #endif

    private func recordBench(_ stage: String, trace: String, fields: [String: Any] = [:]) {
        var event = fields
        event["type"] = "notch_live_bench"
        event["surface"] = "notch"
        event["stage"] = stage
        event["trace_id"] = trace
        event["mac_uptime_ms"] = AVAudioTime.seconds(forHostTime: mach_absolute_time()) * 1000
        emitEvent(event)
    }

    private func monitorBenchRender(trace: String) {
        guard !benchRenderTapInstalled else { return }
        playEngine.mainMixerNode.installTap(onBus: 0, bufferSize: 512, format: nil) { [weak self] buffer, time in
            guard time.isHostTimeValid, let samples = buffer.floatChannelData,
                  let firstFrame = (0..<Int(buffer.frameLength)).first(where: { abs(samples[0][$0]) >= 0.002 })
            else { return }
            let renderTime = AVAudioTime.seconds(forHostTime: time.hostTime)
                + Double(firstFrame) / buffer.format.sampleRate
            DispatchQueue.main.async { [weak self] in
                guard let self, self.speakingBenchTrace == trace, self.benchRenderTapInstalled else { return }
                self.stopBenchRenderTap()
                #if NEO_NOTCH_PLAYBACK_BENCH
                self.playbackBenchRendered = true
                #endif
                self.recordBench("tts_first_render", trace: trace, fields: ["render_uptime_ms": renderTime * 1000])
            }
        }
        benchRenderTapInstalled = true
    }

    private func stopBenchRenderTap() {
        guard benchRenderTapInstalled else { return }
        playEngine.mainMixerNode.removeTap(onBus: 0)
        benchRenderTapInstalled = false
    }

    // ------------------------------------------------------------------ STT
    func toggleListening() {
        if listening { stopListening() } else { requestAndStart() }
    }

    private func requestAndStart() {
        deviceFallback = false // sessao nova sempre tenta o device preferido
        AVCaptureDevice.requestAccess(for: .audio) { [weak self] granted in
            DispatchQueue.main.async {
                guard let self else { return }
                if !granted {
                    self.onError?("Permissão de microfone negada.")
                    return
                }
                self.beginCapture()
            }
        }
    }

    private func sttURL() -> URL? {
        var base = cfg.wsBaseUrl
        if base.hasSuffix("/") { base.removeLast() }
        var url = URLComponents(string: base + "/ws/panel")
        var query = [URLQueryItem(name: "transcribe_only", value: "1")]
        if let key = cfg.apiKey, !key.isEmpty {
            query.append(URLQueryItem(name: "api_key", value: key))
        }
        url?.queryItems = query
        return url?.url
    }

    private func beginCapture() {
        guard let url = sttURL() else {
            onError?("URL de STT inválida.")
            return
        }

        let task = session.webSocketTask(with: url)
        sttTask = task
        task.resume()
        logErr("[NeoNotch] STT WS conectando: \(url.host ?? "?")\(url.path)")
        receiveSTT()

        // Device a usar, resolvido AGORA (o fone entra e sai o tempo todo):
        // 1) o que o usuario escolheu no painel (cfg.inputDeviceName);
        // 2) sumiu/nao achou -> mic INTERNO quando o padrao e Bluetooth (abrir o
        //    mic do fone o derruba de A2DP p/ HFP e a musica vira som de telefone);
        // 3) senao -> padrao do sistema.
        let route = AudioRoute.resolve()
        diagAec = false // AVCaptureSession nao tem Voice Processing (ver AudioRoute)
        let device = pickCaptureDevice(route: route)
        guard let device else {
            onError?("Nenhum microfone disponível.")
            cleanupCapture()
            return
        }
        diagDevice = device.localizedName
        logErr("[NeoNotch] mic: '\(device.localizedName)' (escolhido='\(cfg.inputDeviceName ?? "")' "
               + "saida=\(route.outputTransport) padraoEhBT=\(route.defaultInputIsBluetooth) "
               + "fallback=\(deviceFallback))")

        captureSession.beginConfiguration()
        for existing in captureSession.inputs { captureSession.removeInput(existing) }
        for existing in captureSession.outputs { captureSession.removeOutput(existing) }
        do {
            let deviceInput = try AVCaptureDeviceInput(device: device)
            guard captureSession.canAddInput(deviceInput) else {
                captureSession.commitConfiguration()
                onError?("Microfone '\(device.localizedName)' indisponível.")
                cleanupCapture()
                return
            }
            captureSession.addInput(deviceInput)
        } catch {
            captureSession.commitConfiguration()
            onError?("Falha ao abrir o microfone: \(error.localizedDescription)")
            cleanupCapture()
            return
        }

        let output = AVCaptureAudioDataOutput()
        output.setSampleBufferDelegate(self, queue: captureQueue)
        guard captureSession.canAddOutput(output) else {
            captureSession.commitConfiguration()
            onError?("Não foi possível ler o microfone.")
            cleanupCapture()
            return
        }
        captureSession.addOutput(output)
        captureOutput = output
        captureSession.commitConfiguration()

        // NOTA: nao ha mais Voice Processing I/O (AEC) aqui. Ele so existe no
        // inputNode do AVAudioEngine, que tivemos de abandonar porque nao troca de
        // dispositivo (ver `captureSession`). Na pratica nao se perdeu nada: o AEC
        // ja vinha DESLIGADO por padrao -- com o sidecar da wake word segurando o
        // mic, o VPIO entregava 0 frames ou audio mudo. `NEO_AUDIO_AEC=on` agora
        // so afeta o webview, que continua no getUserMedia.

        guard let target = AVAudioFormat(
            commonFormat: .pcmFormatInt16,
            sampleRate: 16000,
            channels: 1,
            interleaved: true
        ) else {
            onError?("Formato de áudio inválido.")
            cleanupCapture()
            return
        }
        outFormat = target
        // `converter`/`inFormat` ficam nil de proposito: sao criados no primeiro
        // sample buffer, com o formato REAL do device (ver makeConverter).
        converter = nil
        inFormat = nil
        diagInSR = 0

        do {
            framesReceived = 0
            framesSent = 0
            diagPeakRms = 0
            captureSession.startRunning()
            listening = true
            // A captura sobe de forma assincrona (pedido de permissao): se o Neo
            // ja comecou a falar -- a saudacao do Live aberto pela fila de
            // atencao fala ANTES do mic abrir --, o mic nasce mudo e o fim da fala
            // (resumeMic) o libera. Sem isto o Neo transcreveria a propria voz.
            micMuted = speaking
            onListeningChanged?(true)
            // Diagnostic: if the tap never fires, the mic isn't actually feeding
            // us audio (almost always the TCC permission for this bare binary).
            // Emitimos um `notch_diag` (o Rust loga no Neo Desktop.log) em dois
            // instantes: 1.6s (saude inicial) e 5s (depois do usuario ja ter
            // falado) — para distinguir 0-frames vs capta-mas-nao-envia.
            for delay in [1.6, 5.0] {
                DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                    guard let self, self.listening else { return }
                    emitEvent([
                        "type": "notch_diag",
                        "at": delay,
                        "framesReceived": self.framesReceived,
                        "framesSent": self.framesSent,
                        "micMuted": self.micMuted,
                        "converterNil": self.converter == nil,
                        "taskNil": self.sttTask == nil,
                        "aec": self.diagAec,
                        "inSampleRate": self.diagInSR,
                        "peakRms": self.diagPeakRms,
                        "device": self.diagDevice,
                    ])
                }
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.6) { [weak self] in
                guard let self, self.listening else { return }
                guard self.framesReceived == 0 else { return }
                if !self.deviceFallback {
                    // O device escolhido abriu mas nao entrega audio (fone BT em
                    // A2DP nao tem mic, device ocupado, ...). Ultima tentativa no
                    // PADRAO DO SISTEMA -- ter audio vale mais que ter o device
                    // preferido. Isto e o que faltava antes: o retry so mexia no
                    // AEC (ja desligado), entao a falha era permanente.
                    logErr("[NeoNotch] 0 frames em '\(self.diagDevice)' — tentando o padrao do sistema")
                    self.deviceFallback = true
                    self.cleanupCapture()
                    self.beginCapture()
                } else {
                    logErr("[NeoNotch] 0 frames tambem no padrao do sistema")
                    self.onError?("Sem áudio do microfone — nenhuma entrada está capturando.")
                }
            }
        }
    }

    /// Microfone a abrir nesta captura. A escolha do usuario ganha; se ela sumiu
    /// (ou ja falhou uma vez, `deviceFallback`), cai na heuristica antiga e por
    /// fim no padrao do sistema.
    private func pickCaptureDevice(route: AudioRoute) -> AVCaptureDevice? {
        let available = AVCaptureDevice.DiscoverySession(
            deviceTypes: [.microphone, .external],
            mediaType: .audio,
            position: .unspecified
        ).devices

        if !deviceFallback, let wanted = cfg.inputDeviceName, !wanted.isEmpty {
            if let match = available.first(where: { $0.localizedName == wanted }) {
                return match
            }
            logErr("[NeoNotch] microfone escolhido '\(wanted)' nao esta disponivel — usando outro")
        }

        // Sem escolha (ou escolha ausente): so evitamos o caso nocivo -- mic de
        // fone Bluetooth, que derruba o aparelho de A2DP p/ HFP.
        if !deviceFallback, route.defaultInputIsBluetooth,
           let builtin = available.first(where: { $0.localizedName == route.builtinInputName }) {
            return builtin
        }

        return AVCaptureDevice.default(for: .audio) ?? available.first
    }

    /// Conversor p/ 16 kHz int16 criado com o formato REAL do primeiro buffer.
    private func makeConverter(from format: AVAudioFormat) {
        guard let target = outFormat else { return }
        inFormat = format
        diagInSR = format.sampleRate
        let conv = AVAudioConverter(from: format, to: target)
        // Reamostragem HW(48k)->16k com qualidade maxima (menos aliasing).
        conv?.sampleRateConverterQuality = AVAudioQuality.max.rawValue
        converter = conv
        logErr("[NeoNotch] captura ativa: \(format.sampleRate) Hz, \(format.channelCount) ch")
    }

    /// Converte o CMSampleBuffer da AVCaptureSession no AVAudioPCMBuffer que o
    /// resto do pipeline (VU, conversor 16k, envio ao WS) ja consumia do
    /// AVAudioEngine -- assim so a FONTE mudou, o processamento continua igual.
    fileprivate func handle(sampleBuffer: CMSampleBuffer) {
        guard let desc = CMSampleBufferGetFormatDescription(sampleBuffer),
              let asbd = CMAudioFormatDescriptionGetStreamBasicDescription(desc)
        else { return }

        // O formato real so e conhecido agora; o conversor nasce aqui.
        if converter == nil || inFormat?.sampleRate != asbd.pointee.mSampleRate {
            guard let fmt = AVAudioFormat(streamDescription: asbd) else { return }
            makeConverter(from: fmt)
        }
        guard let fmt = inFormat else { return }

        let frames = AVAudioFrameCount(CMSampleBufferGetNumSamples(sampleBuffer))
        guard frames > 0,
              let pcm = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: frames)
        else { return }
        pcm.frameLength = frames

        // Copia as amostras para dentro do AVAudioPCMBuffer.
        var blockBuffer: CMBlockBuffer?
        var abl = AudioBufferList()
        let status = CMSampleBufferGetAudioBufferListWithRetainedBlockBuffer(
            sampleBuffer,
            bufferListSizeNeededOut: nil,
            bufferListOut: &abl,
            bufferListSize: MemoryLayout<AudioBufferList>.size,
            blockBufferAllocator: nil,
            blockBufferMemoryAllocator: nil,
            flags: kCMSampleBufferFlag_AudioBufferList_Assure16ByteAlignment,
            blockBufferOut: &blockBuffer
        )
        guard status == noErr else { return }
        _ = blockBuffer // mantido vivo enquanto copiamos

        let src = UnsafeMutableAudioBufferListPointer(&abl)
        let dst = UnsafeMutableAudioBufferListPointer(pcm.mutableAudioBufferList)
        for i in 0..<min(src.count, dst.count) {
            guard let from = src[i].mData, let to = dst[i].mData else { continue }
            memcpy(to, from, Int(min(src[i].mDataByteSize, dst[i].mDataByteSize)))
        }

        processCaptured(pcm)
    }

    private func processCaptured(_ buffer: AVAudioPCMBuffer) {
        framesReceived += 1
        // VU meter from the raw float input. A curva mora em LiveMotion, nao aqui:
        // ela e a MESMA do webview, senao a mesma voz mexe as barras da ilha e as
        // do HUD do app em alturas diferentes.
        if let ch = buffer.floatChannelData, buffer.frameLength > 0 {
            let n = Int(buffer.frameLength)
            var sum: Float = 0
            let p = ch[0]
            for i in 0..<n { sum += p[i] * p[i] }
            let rms = sqrtf(sum / Float(n))
            if rms > diagPeakRms { diagPeakRms = rms }
            let level = LiveMotion.level(rms: rms)
            DispatchQueue.main.async { [weak self] in
                self?.onLevel?(level)
            }
        }

        if micMuted { return }
        guard let converter, let outFormat,
              let task = sttTask else { return }

        let ratio = outFormat.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio) + 64
        guard let outBuffer = AVAudioPCMBuffer(pcmFormat: outFormat, frameCapacity: capacity) else { return }

        var consumed = false
        let inputBlock: AVAudioConverterInputBlock = { _, status in
            if consumed { status.pointee = .noDataNow; return nil }
            consumed = true
            status.pointee = .haveData
            return buffer
        }
        var err: NSError?
        converter.convert(to: outBuffer, error: &err, withInputFrom: inputBlock)
        guard err == nil, outBuffer.frameLength > 0, let ch = outBuffer.int16ChannelData else { return }

        let byteCount = Int(outBuffer.frameLength) * 2
        let data = Data(bytes: ch[0], count: byteCount)
        task.send(.data(data)) { _ in }
        framesSent += 1
    }

    private func receiveSTT() {
        sttTask?.receive { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let message):
                switch message {
                case .string(let s): self.handleSttJSON(s)
                case .data(let d):
                    if let s = String(data: d, encoding: .utf8) { self.handleSttJSON(s) }
                @unknown default: break
                }
                self.receiveSTT()
            case .failure(let error):
                // Antes: `break` silencioso -> "capta mas nao transcreve" sem
                // pista nenhuma. Agora logamos o motivo (recusa/queda do WS).
                logErr("[NeoNotch] STT WS caiu: \(error.localizedDescription)")
            }
        }
    }

    private func handleSttJSON(_ s: String) {
        guard let data = s.data(using: .utf8),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = root["type"] as? String else { return }
        let text = (root["text"] as? String) ?? ""
        let raw = root["raw_text"] as? String
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if type == "stt_error" {
                self.onPartial?("")
                self.onError?(root["message"] as? String ?? "A transcrição falhou.")
            } else if type == "partial" {
                self.onPartial?(text)
            } else if type == "final" {
                // Final VAZIO e proposital: o neo-voice descartou o enunciado (eco
                // do wake word). Nao abre turno — o guard de vazio ja cobre.
                let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
                if trimmed.isEmpty {
                    self.onPartial?("")
                } else {
                    if self.cfg.benchTiming {
                        let trace = root["utterance_id"] as? String ?? UUID().uuidString
                        let keys = ["asr_engine", "asr_model", "asr_provider", "end_reason", "stt_ms", "correction_ms"]
                        let fields = root.filter { keys.contains($0.key) }
                        self.pendingBenchTrace = trace
                        self.recordBench("stt_final", trace: trace, fields: fields)
                    }
                    self.onFinal?(trimmed, raw)
                }
            }
        }
    }

    func rememberReply(_ text: String) {
        let reply = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(320))
        guard !reply.isEmpty, let task = sttTask,
              let data = try? JSONSerialization.data(withJSONObject: ["type": "context_reply", "text": reply]),
              let json = String(data: data, encoding: .utf8) else { return }
        task.send(.string(json)) { _ in }
    }

    func stopListening() {
        cleanupCapture()
        listening = false
        onListeningChanged?(false)
    }

    private func cleanupCapture() {
        if captureSession.isRunning { captureSession.stopRunning() }
        captureOutput?.setSampleBufferDelegate(nil, queue: nil)
        captureOutput = nil
        captureSession.beginConfiguration()
        for input in captureSession.inputs { captureSession.removeInput(input) }
        for output in captureSession.outputs { captureSession.removeOutput(output) }
        captureSession.commitConfiguration()
        sttTask?.cancel(with: .goingAway, reason: nil)
        sttTask = nil
        converter = nil
        inFormat = nil
    }

    // ------------------------------------------------------------------ TTS
    func speak(text: String, voice: String?, language: String?, backend: String?) {
        let clean = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty else { return }

        var base = cfg.wsBaseUrl
        if base.hasSuffix("/") { base.removeLast() }
        guard let url = URL(string: base + "/ws/tts") else { return }

        pauseMic()
        speaking = true
        ttsDone = false
        pendingBuffers = 0
        diagTtsChunks = 0
        diagPlayStarted = false
        diagTtsErr = ""
        onSpeakingChanged?(true)

        speakingBenchTrace = pendingBenchTrace
        pendingBenchTrace = nil
        if let trace = speakingBenchTrace {
            recordBench("tts_requested", trace: trace, fields: [
                "backend": backend ?? cfg.backend, "out_transport": AudioRoute.currentOutputTransport(),
            ])
        }

        let task = session.webSocketTask(with: url)
        ttsTask = task
        task.resume()

        var payload: [String: Any] = ["text": clean, "backend": backend ?? cfg.backend]
        if let v = voice ?? cfg.voice { payload["voice"] = v }
        if let l = language ?? cfg.language { payload["language"] = l }
        if let data = try? JSONSerialization.data(withJSONObject: payload),
           let json = String(data: data, encoding: .utf8) {
            task.send(.string(json)) { _ in }
        }
        receiveTTS()
    }

    private func receiveTTS() {
        ttsTask?.receive { [weak self] result in
            guard let self else { return }
            switch result {
            case .success(let message):
                switch message {
                case .string(let s): self.handleTtsJSON(s)
                case .data(let d): self.handleTtsChunk(d)
                @unknown default: break
                }
                self.receiveTTS()
            case .failure:
                // O servidor FECHA o /ws/tts logo apos o `done` -> isso cai aqui.
                // NAO parar o player agora: os buffers ja agendados ainda estao
                // tocando. Marca fim de stream e deixa drenar (o callback
                // .dataPlayedBack chama maybeFinishSpeaking quando o ultimo acaba).
                DispatchQueue.main.async { [weak self] in
                    guard let self else { return }
                    self.ttsDone = true
                    self.maybeFinishSpeaking()
                }
            }
        }
    }

    private func handleTtsJSON(_ s: String) {
        guard let data = s.data(using: .utf8),
              let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let type = root["type"] as? String else { return }
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            switch type {
            case "start":
                let sr = (root["sr"] as? Int) ?? 24000
                self.setupPlayer(sampleRate: Double(sr))
            case "chunk":
                if let trace = self.speakingBenchTrace, (root["idx"] as? Int) == 0 {
                    let fields = root.filter { ["source", "infer_ms", "first_ms"].contains($0.key) }
                    self.recordBench("tts_first_chunk_metadata", trace: trace, fields: fields)
                }
                if let sr = root["sr"] as? Int { self.setupPlayer(sampleRate: Double(sr)) }
            case "done":
                self.ttsDone = true
                self.maybeFinishSpeaking()
            case "error":
                self.finishSpeaking()
            default:
                break
            }
        }
    }

    private func setupPlayer(sampleRate: Double) {
        if let f = playerFormat, abs(f.sampleRate - sampleRate) < 1 { return }
        guard let format = AVAudioFormat(
            commonFormat: .pcmFormatFloat32,
            sampleRate: sampleRate,
            channels: 1,
            interleaved: false
        ) else { return }
        playerFormat = format

        if playEngine.isRunning { playEngine.stop() }
        if player.engine == nil { playEngine.attach(player) }
        playEngine.connect(player, to: playEngine.mainMixerNode, format: format)
        if let trace = speakingBenchTrace { monitorBenchRender(trace: trace) }
        do {
            playEngine.prepare()
            try playEngine.start()
            player.play()
            diagPlayStarted = true
        } catch {
            diagTtsErr = error.localizedDescription
            logErr("[NeoNotch] TTS playEngine.start() FALHOU: \(error.localizedDescription)")
        }
    }

    private func handleTtsChunk(_ data: Data) {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if self.playerFormat == nil { self.setupPlayer(sampleRate: 24000) }
            guard let format = self.playerFormat else { return }

            let count = data.count / 2
            guard count > 0,
                  let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(count)),
                  let out = buffer.floatChannelData else { return }
            buffer.frameLength = AVAudioFrameCount(count)
            data.withUnsafeBytes { (raw: UnsafeRawBufferPointer) in
                let src = raw.bindMemory(to: Int16.self)
                let dst = out[0]
                for i in 0..<count { dst[i] = Float(src[i]) / 32768.0 }
            }
            let firstTrace = self.diagTtsChunks == 0 ? self.speakingBenchTrace : nil
            if let firstTrace {
                self.recordBench("tts_first_pcm_queued", trace: firstTrace, fields: ["frames": count])
            }
            self.pendingBuffers += 1
            self.diagTtsChunks += 1
            self.player.scheduleBuffer(buffer, completionCallbackType: .dataPlayedBack) { [weak self] _ in
                DispatchQueue.main.async {
                    guard let self else { return }
                    if let firstTrace, self.speakingBenchTrace == firstTrace {
                        self.recordBench("tts_first_buffer_completed", trace: firstTrace)
                    }
                    self.pendingBuffers -= 1
                    self.maybeFinishSpeaking()
                }
            }
        }
    }

    private func maybeFinishSpeaking() {
        if ttsDone && pendingBuffers <= 0 { finishSpeaking() }
    }

    private func finishSpeaking() {
        guard speaking else { return }
        speaking = false
        speakingBenchTrace = nil
        emitEvent([
            "type": "notch_tts_diag",
            "chunks": diagTtsChunks,
            "playStarted": diagPlayStarted,
            "engineRunning": playEngine.isRunning,
            "playerPlaying": player.isPlaying,
            "err": diagTtsErr,
            "outTransport": AudioRoute.currentOutputTransport(),
        ])
        ttsTask?.cancel(with: .goingAway, reason: nil)
        ttsTask = nil
        if player.isPlaying { player.stop() }
        if playEngine.isRunning { playEngine.stop() }
        stopBenchRenderTap()
        // Zera o formato: paramos o engine acima, entao a proxima fala precisa
        // passar pelo caminho completo do setupPlayer (reconecta + start + play).
        // Sem isso, o setupPlayer faz early-return por "formato ja existe" e os
        // buffers da 2a fala vao para um engine parado = silencio (Bug B).
        playerFormat = nil
        onSpeakingChanged?(false)
        resumeMic()
    }

    /// Interrupt any in-flight speech (e.g. user starts talking again).
    func cancelSpeak() {
        discardPendingBenchTrace()
        if speaking { finishSpeaking() }
    }

    func discardPendingBenchTrace() { pendingBenchTrace = nil }

    #if NEO_NOTCH_PLAYBACK_BENCH
    func startPlaybackBench(text: String, gain: Float) {
        let trace = UUID().uuidString
        pendingBenchTrace = trace
        player.volume = gain
        recordBench("playback_fixture", trace: trace)
        speak(text: text, voice: nil, language: "pt", backend: nil)
    }
    #endif

    private func pauseMic() { micMuted = true; onLevel?(0) }
    private func resumeMic() { if listening { micMuted = false } }

    func dispose() {
        cancelSpeak()
        stopListening()
    }
}

// Recebe o audio da AVCaptureSession (fila `captureQueue`) e entrega ao mesmo
// pipeline de sempre. Ver VoiceController.handle(sampleBuffer:).
extension VoiceController: AVCaptureAudioDataOutputSampleBufferDelegate {
    func captureOutput(
        _ output: AVCaptureOutput,
        didOutput sampleBuffer: CMSampleBuffer,
        from connection: AVCaptureConnection
    ) {
        handle(sampleBuffer: sampleBuffer)
    }
}

// MARK: - Island view

final class NeoIslandView: NSView, NSTextFieldDelegate {
    var islandState: IslandState = .idle {
        didSet { applyState() }
    }

    /// Called when the user submits the prompt field (Enter).
    var onSubmitPrompt: ((String) -> Void)?
    /// Called when the mic button is tapped.
    var onMicTapped: (() -> Void)?
    /// Called when a notification card is tapped (id, primaryAction?).
    var onNotificationTapped: ((String, String?) -> Void)?

    // Dynamic state
    private(set) var notifications: [NotchNotification] = []
    var activity: Activity = .none { didSet { needsDisplay = true } }
    var caption: String = "" { didSet { needsDisplay = true } }   // live transcript / answer
    var errorText: String? { didSet { needsDisplay = true } }

    // ------------------------------------------------------------ Modo Live
    /// Sub-estado da sessao Live (listening | thinking | speaking). Mexe so no
    /// medidor da asa esquerda: o mic e o stop ficam onde estao, sempre.
    var liveVoiceState: String = "listening" { didSet { needsDisplay = true } }
    /// Nivel do microfone (0...1), a ~30 Hz. NAO pede redesenho: o proprio timer
    /// de animacao ja redesenha enquanto a pilula esta aberta.
    var liveLevel: CGFloat = 0
    /// Largura do recorte = o miolo CEGO da pilula, onde nada e desenhado porque
    /// fica atras da camera. Ver NotchGeometry.
    var notchCoreWidth: CGFloat = 0
    /// Ponteiro sobre o stop. Vem do `tick` do controller (que ja le o mouse a
    /// 40 Hz) em vez de uma tracking area, que teria de ser refeita a cada quadro
    /// da animacao de abertura.
    var liveHover = false { didSet { if oldValue != liveHover { needsDisplay = true } } }
    /// Botao de stop das asas.
    var onLiveStop: (() -> Void)?

    /// 0...1 de quanto o CONTEUDO das asas ja apareceu. A moldura (o painel) tem
    /// a mola dela; isto e o segundo tempo -- os icones saem de tras da notch
    /// depois que ela ja comecou a abrir.
    private var liveReveal: CGFloat = 0
    private var liveRevealTarget: CGFloat = 0
    /// Nivel suavizado, so para o medidor nao tremer.
    private var liveLevelSmooth: CGFloat = 0
    private var stopHitRect: NSRect = .zero

    private let promptField = NSTextField(frame: .zero)
    private let horizontalPadding: CGFloat = 24

    private var pulsePhase: CGFloat = 0
    /// 0...1 sweep position of the CRT scanline (expanded state only).
    private var scanPhase: CGFloat = 0
    private var pulseTimer: Timer?

    // Hit-test rects (refreshed every draw, expanded state only)
    private var micHitRect: NSRect = .zero
    /// "x" do cartao de resposta: fecha e devolve o player (ou as notificacoes).
    private var fecharRespostaRect: NSRect = .zero
    private var notifHitRects: [(NSRect, String, String?)] = []
    /// Player de notícias (expandida): botões e linhas da lista.
    private var playerButtonRects: [(NSRect, String)] = []
    private var playerRowRects: [(NSRect, Int)] = []
    /// Pilula do player: play/pause e proxima nas asas (refeitos a cada desenho,
    /// em coordenadas da `area`).
    private var pillButtonRects: [(NSRect, String)] = []

    // ------------------------------------------------ uma peca so (a notch)
    // Pilula, peek e expandida sao o MESMO objeto crescendo a partir da notch:
    // mesmo preto, topo colado na tela, a linha da notch (`faixa`) parada no
    // mesmo lugar em todos. O conteudo de cada estado e desenhado num quadro do
    // tamanho FINAL dele, ancorado no topo-centro (`area`); a moldura da janela,
    // que o controller anima, e so a mascara que revela ou esconde esse quadro.
    /// Tamanho final do estado desenhado (o controller passa em `configurar`).
    private var alvo: NSSize = .zero
    /// Altura da linha da notch (o recorte) e largura de cada asa dela.
    private var faixaAltura: CGFloat = 32
    private var asaLargura: CGFloat = 66
    /// 0...1 do CORPO (tudo abaixo da faixa): aparece depois que a moldura abriu
    /// e apaga antes de ela fechar. A faixa tem a revelacao dela (`liveReveal`).
    private var corpoReveal: CGFloat = 1
    private var corpoRevealTarget: CGFloat = 1
    private static let corpoEntrada: Double = 0.22
    private static let corpoSaida: Double = 0.12

    /// O quadro do estado, em coordenadas proprias (origem no canto dele).
    private var area: NSRect {
        NSRect(origin: .zero, size: alvo == .zero ? bounds.size : alvo)
    }

    /// Quanto a `area` esta deslocada dentro da view (ela fica centrada).
    private var deslocX: CGFloat { (bounds.width - area.width) / 2 }

    /// Ponto da view -> coordenadas da `area` (onde ficam os alvos de clique).
    private func paraArea(_ p: NSPoint) -> NSPoint { NSPoint(x: p.x - deslocX, y: p.y) }
    /// Botao da pilula sob o ponteiro. Vem do `tick` do controller, como o
    /// `liveHover`: nada de tracking area numa moldura que esta animando.
    var pillHover: String? { didSet { if oldValue != pillHover { needsDisplay = true } } }
    /// Modelo A (Zen/Minimal): inicio da entrada dos blocos (nil = parada) e o
    /// alpha do corpo no quadro atual (cada bloco multiplica o dele por este).
    var entradaInicio: CFTimeInterval?
    var alphaCorpoA: CGFloat = 1

    override init(frame frameRect: NSRect) {
        super.init(frame: frameRect)
        wantsLayer = true

        let placeholderAttrs: [NSAttributedString.Key: Any] = [
            .font: CP.mono(13, .regular),
            .foregroundColor: NSColor.white.withAlphaComponent(0.38)
        ]
        promptField.placeholderAttributedString = NSAttributedString(
            string: "Pergunte ou peça algo ao Neo...",
            attributes: placeholderAttrs
        )
        promptField.font = CP.mono(13, .regular)
        promptField.focusRingType = .none
        promptField.isBordered = false
        promptField.drawsBackground = false
        promptField.textColor = .white
        promptField.delegate = self
        promptField.isHidden = true
        addSubview(promptField)

        aplicarTema()
        applyState()
    }

    /// Troca de tema: a fonte do prompt (Cyberpunk mono; modelo A a do sistema)
    /// e o layout, que no modelo A tem outras medidas.
    func aplicarTema() {
        let fonte = islandTheme.modeloA ? NSFont.systemFont(ofSize: 13.5, weight: .regular) : CP.mono(13, .regular)
        promptField.font = fonte
        promptField.placeholderAttributedString = NSAttributedString(
            string: "Pergunte ou peça algo ao Neo...",
            attributes: [.font: fonte, .foregroundColor: NSColor.white.withAlphaComponent(0.38)]
        )
        entradaInicio = nil
        needsLayout = true
        needsDisplay = true
    }

    required init?(coder: NSCoder) {
        fatalError("init(coder:) has not been implemented")
    }

    override var isFlipped: Bool { true }

    // ---------------------------------------------------------------- data
    func setNotifications(_ list: [NotchNotification]) {
        notifications = list
        needsDisplay = true
    }

    func addNotification(_ n: NotchNotification) {
        notifications.removeAll { $0.id == n.id }
        notifications.insert(n, at: 0)
        if notifications.count > 6 { notifications = Array(notifications.prefix(6)) }
        needsDisplay = true
    }

    func setCrewNotifications(_ list: [NotchNotification]) {
        let others = notifications.filter { !$0.id.hasPrefix("crew:") }
        setNotifications(Array((list + others).prefix(6)))
    }

    func removeNotification(id: String) {
        notifications.removeAll { $0.id == id }
        needsDisplay = true
    }

    // --------------------------------------------------------------- layout
    override func layout() {
        super.layout()
        if islandTheme.modeloA {
            let card = metricasA().prompt
            promptField.frame = NSRect(x: deslocX + card.minX + 36, y: card.minY + (card.height - 20) / 2,
                                       width: max(120, card.width - 36 - 70), height: 20)
            return
        }
        let promptCardY: CGFloat = 136
        let promptCardHeight: CGFloat = 46
        let leftInset: CGFloat = 44
        let rightInset: CGFloat = 92
        let cardX = deslocX + horizontalPadding
        let cardWidth = area.width - horizontalPadding * 2
        promptField.frame = NSRect(
            x: cardX + leftInset,
            y: promptCardY + (promptCardHeight - 24) / 2,
            width: max(120, cardWidth - (leftInset + rightInset)),
            height: 24
        )
    }

    /// Estado desenhado + o quadro dele. `crescendo`: o corpo novo entra por fade
    /// (a moldura ja esta abrindo por fora); vindo de um estado SEM faixa (ociosa,
    /// Live), a faixa tambem sai de tras da camera.
    func configurar(_ estado: IslandState, alvo: NSSize, core: CGFloat, faixa: CGFloat,
                    asa: CGFloat, animado: Bool) {
        let tinhaFaixa = islandState == .player || islandState == .peek || islandState == .expanded
        self.alvo = alvo
        notchCoreWidth = core
        faixaAltura = faixa
        asaLargura = asa
        islandState = estado
        let temFaixa = estado == .player || estado == .peek || estado == .expanded
        if temFaixa && !tinhaFaixa && animado {
            beginLiveReveal()
        } else if temFaixa {
            liveReveal = 1
            liveRevealTarget = 1
        }
        corpoReveal = animado ? 0 : 1
        corpoRevealTarget = 1
        promptField.alphaValue = corpoReveal
        if islandTheme.modeloA {
            // A entrada dos blocos (fade + subida + escala; em cascata no Zen) faz
            // o papel do fade do corpo.
            corpoReveal = 1
            entradaInicio = animado ? CACurrentMediaTime() : nil
            promptField.alphaValue = animado ? 0 : 1
        }
        needsLayout = true
        needsDisplay = true
    }

    /// Encolhendo: o corpo apaga (e, indo para a ociosa, a faixa volta para tras
    /// da camera) enquanto a moldura fecha. O estado desenhado so troca no fim.
    func recolher(faixaTambem: Bool) {
        corpoRevealTarget = 0
        if faixaTambem { endLiveReveal() }
        if promptField.currentEditor() != nil { window?.makeFirstResponder(nil) }
        promptField.isHidden = true
        pillHover = nil
        // O corpo esta sumindo: nada dele aceita clique ate o estado trocar.
        micHitRect = .zero
        fecharRespostaRect = .zero
        notifHitRects.removeAll()
        playerButtonRects.removeAll()
        playerRowRects.removeAll()
        // Botoes da musica moram no corpo (peek/barra): somem com ele.
        pillButtonRects.removeAll { $0.1.hasPrefix("musica:") }
        entradaInicio = nil
        needsDisplay = true
    }

    private func applyState() {
        promptField.isHidden = islandState != .expanded
        needsDisplay = true
        if islandState == .expanded {
            DispatchQueue.main.async { [weak self] in
                guard let self else { return }
                self.window?.makeFirstResponder(self.promptField)
            }
        }
    }

    // ---------------------------------------------------------- animation
    private var needsPulse: Bool {
        islandState == .live || islandState == .expanded
            || liveReveal != liveRevealTarget || corpoReveal != corpoRevealTarget
            || noticiasPlayer.tocando || modeloAAnimando(now: CACurrentMediaTime())
    }

    func startPulseIfNeeded() {
        guard pulseTimer == nil, needsPulse else { return }
        let timer = Timer(timeInterval: 1.0 / 30.0, repeats: true) { [weak self] _ in
            guard let self else { return }
            guard self.needsPulse else {
                self.stopPulse()
                return
            }
            self.pulsePhase += 0.12
            self.scanPhase += 0.0037   // ~9s per sweep, matching gdScan
            if self.scanPhase > 1 { self.scanPhase -= 1 }
            let dt = 1.0 / 30.0
            self.avancarRevelacao(dt: dt)
            self.avancarCorpo(dt: dt)
            if self.islandState == .live {
                // Suavizacao do VU pela CONSTANTE DE TEMPO do CSS, nao por um fator
                // por quadro: assim ela nao muda se a taxa de redesenho mudar.
                let alpha = CGFloat(1 - exp(-dt / LiveMotion.levelSmoothing))
                self.liveLevelSmooth += (self.liveLevel - self.liveLevelSmooth) * alpha
            }
            self.needsDisplay = true
        }
        RunLoop.main.add(timer, forMode: .common)
        pulseTimer = timer
    }

    func stopPulse() {
        pulseTimer?.invalidate()
        pulseTimer = nil
    }

    /// Um quadro da revelacao das asas (Live e player). Mola criticamente
    /// amortecida: converge em ~0.3 s sem passar do ponto. O overshoot fica todo
    /// na moldura, que e quem "estica". Rampa linear aqui + o ease cubico no
    /// desenho = exatamente a duracao do `cyberLiveIn` do HUD do webview.
    private func avancarRevelacao(dt: Double) {
        guard liveReveal != liveRevealTarget else { return }
        let opening = liveRevealTarget > liveReveal
        let step = CGFloat(dt / (opening ? LiveMotion.enterDuration : LiveMotion.exitDuration))
        liveReveal = opening
            ? min(liveRevealTarget, liveReveal + step)
            : max(liveRevealTarget, liveReveal - step)
    }

    /// Um quadro do fade do corpo.
    private func avancarCorpo(dt: Double) {
        guard corpoReveal != corpoRevealTarget else { return }
        let abrindo = corpoRevealTarget > corpoReveal
        let step = CGFloat(dt / (abrindo ? Self.corpoEntrada : Self.corpoSaida))
        corpoReveal = abrindo
            ? min(corpoRevealTarget, corpoReveal + step)
            : max(corpoRevealTarget, corpoReveal - step)
        promptField.alphaValue = corpoReveal
    }

    /// Reinicia a revelacao do conteudo das asas (ao ABRIR o Modo Live ou a
    /// pilula do player).
    func beginLiveReveal() {
        liveReveal = 0
        liveRevealTarget = 1
        liveLevelSmooth = 0
        needsDisplay = true
    }

    /// Apaga o conteudo das asas antes de a moldura encolher.
    func endLiveReveal() {
        liveRevealTarget = 0
        needsDisplay = true
    }

    /// O stop e o UNICO alvo clicavel da pilula (o mic e indicador). Ponto em
    /// coordenadas da view.
    func isOverLiveStop(_ point: NSPoint) -> Bool {
        stopHitRect != .zero && stopHitRect.insetBy(dx: -6, dy: -6).contains(point)
    }

    /// Botao da faixa (play/pause, proxima) sob o ponto (coordenadas da view).
    func pillAction(at point: NSPoint) -> String? {
        let q = paraArea(point)
        return pillButtonRects.first(where: { $0.0.insetBy(dx: -3, dy: -4).contains(q) })?.1
    }

    // -------------------------------------------------------------- drawing
    override func draw(_ dirtyRect: NSRect) {
        // Zen e Minimal: outro desenho, mesma maquina de estados.
        if islandTheme.modeloA {
            drawModeloA()
            return
        }
        // O preto do recorte em TODOS os estados: a ilha e a propria notch
        // crescendo, nao um painel de vidro encostado nela (com o vidro, a parte
        // de fora lia como um retangulo claro colado num buraco preto, e a troca
        // pilula -> peek parecia duas pecas diferentes). As quinas vem da mascara
        // do container.
        CP.notchBlack.setFill()
        bounds.fill()

        switch islandState {
        case .idle: drawIdle()
        case .live: drawLive()
        case .player, .peek, .expanded:
            NSGraphicsContext.saveGraphicsState()
            let t = NSAffineTransform()
            t.translateX(by: deslocX, yBy: 0)
            t.concat()
            drawFaixa()
            let alpha = corpoReveal * corpoReveal * (3 - 2 * corpoReveal)   // smoothstep
            if alpha > 0.001 && islandState != .player {
                NSGraphicsContext.saveGraphicsState()
                NSGraphicsContext.current?.cgContext.setAlpha(alpha)
                if islandState == .peek { drawPeekCorpo() } else { drawExpanded() }
                NSGraphicsContext.restoreGraphicsState()
            }
            NSGraphicsContext.restoreGraphicsState()
        }
        // Sem a linha vermelha no topo (`cpDrawTopHairline`): a ilha encosta na
        // borda da tela como a notch, e o risco lia como emenda.
    }

    private func drawIdle() {
        // Slim HUD strip — a tiny presence indicator inside the bar.
        let bar = NSBezierPath(roundedRect: bounds.insetBy(dx: 14, dy: 11), xRadius: CP.cardRadius, yRadius: CP.cardRadius)
        CP.surface1.setFill()
        bar.fill()
        if noticiasPlayer.tocando {
            // Notícia tocando: o ponto vira o medidor de 3 barras (mesmo ritmo do Live).
            drawPlayerMeter(center: NSPoint(x: bounds.midX, y: bounds.midY), width: 15, height: 11)
        } else {
            drawGlowDot(center: NSPoint(x: bounds.midX, y: bounds.midY), radius: 2.4)
        }
    }

    private func drawPlayerMeter(center: NSPoint, width: CGFloat, height: CGFloat) {
        let bars = 3
        let gap: CGFloat = 3
        let barWidth = (width - CGFloat(bars - 1) * gap) / CGFloat(bars)
        let now = CACurrentMediaTime()
        for index in 0..<bars {
            let amount = 0.3 + 0.7 * LiveMotion.wave(LiveMotion.barPeriods[index], at: now)
            let barHeight = max(2, height * amount)
            let rect = NSRect(x: center.x - width / 2 + CGFloat(index) * (barWidth + gap),
                              y: center.y - barHeight / 2, width: barWidth, height: barHeight)
            CP.red.withAlphaComponent(0.55 + 0.45 * amount).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 1, yRadius: 1).fill()
        }
    }

    /// Pilula do Modo Live: miolo cego (atras da camera), microfone + medidor na
    /// asa esquerda, stop na direita. Tudo entra deslizando de tras do recorte --
    /// `liveReveal` e o segundo tempo da animacao, depois da moldura.
    private func drawLive() {
        // Mesma cor do recorte: as asas tem de parecer a PROPRIA notch esticando.
        CP.notchBlack.setFill()
        bounds.fill()

        let wing = (bounds.width - notchCoreWidth) / 2
        guard wing > 10 else { stopHitRect = .zero; return }

        let reveal = max(0, min(1, liveReveal))
        let eased = 1 - pow(1 - reveal, 3)      // ease-out cubico
        let slide = (1 - eased) * 22            // sai de tras da notch
        let centerY = bounds.midY

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current?.cgContext.setAlpha(eased)

        // ---- asa esquerda: microfone + medidor (grupo centrado na asa)
        let groupWidth: CGFloat = 42
        let groupX = wing / 2 - groupWidth / 2 - slide
        // -10.2 e nao -9: o glifo tem haste e base embaixo, entao o centro optico
        // dele fica ~1.2 pt abaixo do centro da caixa.
        let mic = NSRect(x: groupX, y: centerY - 10.2, width: 18, height: 18)
        if liveVoiceState == "listening" {
            // O halo respira com a voz: e o feedback de "estou te ouvindo" que
            // se le de longe, sem texto nenhum.
            let glow = 3 + liveLevelSmooth * 6
            CP.red.withAlphaComponent(0.10 + 0.24 * min(1, liveLevelSmooth)).setFill()
            NSBezierPath(ovalIn: mic.insetBy(dx: -glow, dy: -glow)).fill()
        }
        drawMicGlyph(in: mic, scale: 1.0, color: liveVoiceState == "thinking"
            ? CP.red.withAlphaComponent(0.55) : CP.red)
        drawLiveMeter(x: groupX + 24, centerY: centerY, width: 15, height: 16)

        // ---- asa direita: stop
        let side: CGFloat = 20
        let stop = NSRect(x: bounds.maxX - wing / 2 - side / 2 + slide,
                          y: centerY - side / 2, width: side, height: side)
        stopHitRect = stop
        if liveHover {
            CP.red.withAlphaComponent(0.26).setFill()
            NSBezierPath(roundedRect: stop.insetBy(dx: -5, dy: -5),
                         xRadius: CP.cardRadius + 3, yRadius: CP.cardRadius + 3).fill()
        }
        let stopPath = NSBezierPath(roundedRect: stop, xRadius: CP.cardRadius, yRadius: CP.cardRadius)
        (liveHover ? CP.redBright : CP.red).setFill()
        stopPath.fill()
        CP.redInk.setFill()
        NSBezierPath(roundedRect: stop.insetBy(dx: 6.5, dy: 6.5), xRadius: 1, yRadius: 1).fill()

        NSGraphicsContext.restoreGraphicsState()
    }

    /// Tres barrinhas ao lado do mic: seguem a voz enquanto escuta e pulsam
    /// sozinhas enquanto o Neo pensa/fala. E o que deixa a pilula viva sem
    /// gastar largura com texto.
    private func drawLiveMeter(x: CGFloat, centerY: CGFloat, width: CGFloat, height: CGFloat) {
        let bars = 3
        let gap: CGFloat = 4
        let barWidth = (width - CGFloat(bars - 1) * gap) / CGFloat(bars)
        let now = CACurrentMediaTime()
        for index in 0..<bars {
            // Mesmo periodo por barra que o equalizador do HUD (cyberBar1..3).
            let wave = LiveMotion.wave(LiveMotion.barPeriods[index], at: now)
            let amount: CGFloat
            switch liveVoiceState {
            case "thinking": amount = 0.24 + 0.34 * wave
            case "speaking": amount = 0.28 + 0.72 * wave
            default:
                // O jitter por barra e o que faz o medidor parecer audio, e nao
                // tres retangulos subindo juntos.
                amount = max(0.38, min(1, liveLevelSmooth * (1.3 + 0.6 * wave)))
            }
            let barHeight = max(3, height * amount)
            let rect = NSRect(x: x + CGFloat(index) * (barWidth + gap),
                              y: centerY - barHeight / 2, width: barWidth, height: barHeight)
            CP.red.withAlphaComponent(0.5 + 0.5 * amount).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 1, yRadius: 1).fill()
        }
    }

    /// A linha da notch: o recorte no meio (cego, atras da camera) e uma asa de
    /// cada lado. E a parte que NAO muda entre pilula, peek e expandida -- ela
    /// parada no lugar e que faz as tres lerem como o mesmo objeto crescendo. Com
    /// notícia carregada: jornal + equalizador | play/pause + proxima (os alvos de
    /// clique). Sem: NEO | online. Desenhada na `area` (ver `draw`).
    private func drawFaixa() {
        pillButtonRects.removeAll()
        let reveal = max(0, min(1, liveReveal))
        let eased = 1 - pow(1 - reveal, 3)      // ease-out cubico
        let slide = (1 - eased) * 22            // sai de tras da notch
        let centerY = faixaAltura / 2
        // Centro de cada asa, medido do RECORTE (nao da borda): e isso que segura
        // os icones no mesmo ponto da tela enquanto a moldura cresce.
        let esquerda = area.midX - notchCoreWidth / 2 - asaLargura / 2 - slide
        let direita = area.midX + notchCoreWidth / 2 + asaLargura / 2 + slide

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current?.cgContext.setAlpha(eased)

        if noticiasPlayer.carregado {
            let tocando = noticiasPlayer.tocando
            // ---- asa esquerda: jornal + equalizador
            let glyph: CGFloat = 15
            let meterWidth: CGFloat = 20
            let gap: CGFloat = 8
            let groupX = esquerda - (glyph + gap + meterWidth) / 2
            drawNewsGlyph(in: NSRect(x: groupX, y: centerY - glyph / 2, width: glyph, height: glyph),
                          color: tocando ? CP.red : CP.red.withAlphaComponent(0.6))
            drawPillMeter(x: groupX + glyph + gap, centerY: centerY, width: meterWidth, height: 14, ativo: tocando)

            // ---- asa direita: play/pause + proxima
            let side: CGFloat = 22
            let spacing: CGFloat = 4
            let startX = direita - (side * 2 + spacing) / 2
            for (k, acao) in ["alternar", "proxima"].enumerated() {
                let r = NSRect(x: startX + CGFloat(k) * (side + spacing), y: centerY - side / 2,
                               width: side, height: side)
                pillButtonRects.append((r, acao))
                let hover = pillHover == acao
                if hover {
                    CP.red.withAlphaComponent(0.24).setFill()
                    NSBezierPath(roundedRect: r, xRadius: 6, yRadius: 6).fill()
                }
                let ink: NSColor = acao == "alternar"
                    ? (hover ? CP.redBright : CP.red)
                    : NSColor.white.withAlphaComponent(hover ? 0.95 : 0.72)
                drawPlayerGlyph(acao, in: r, ink: ink)
            }
        } else {
            cpDrawLabel("Neo", in: NSRect(x: esquerda - 26, y: centerY - 7.5, width: 52, height: 16),
                        size: 12, weight: .bold, color: .white, alignment: .center, tracking: 0.1)
            let dot = NSPoint(x: direita - 21, y: centerY)
            drawStatusDot(center: dot)
            cpDrawLabel("online", in: NSRect(x: dot.x + 9, y: centerY - 6, width: 44, height: 13),
                        size: 9.5, weight: .bold, color: CP.red, tracking: 0.06)
        }

        NSGraphicsContext.restoreGraphicsState()
    }

    /// Corpo do peek: so com notícia carregada -- uma linha logo abaixo da camera
    /// com o titulo da faixa e a posicao na lista. Sem notícia o peek e so a faixa
    /// (a notch esticada para os lados), e a expandida cresce dali para baixo.
    private func drawPeekCorpo() {
        let p = noticiasPlayer
        guard p.carregado else { return }
        let y = faixaAltura + 3
        drawText(p.atual?.titulo ?? "Resumo de notícias",
                 in: NSRect(x: 18, y: y, width: area.width - 18 - 66, height: 18),
                 size: 12.5, weight: .semibold, color: NSColor.white.withAlphaComponent(0.92), alignment: .left)
        cpDrawLabel("\(p.indice + 1)/\(p.faixas.count)", in: NSRect(x: area.width - 62, y: y + 1, width: 44, height: 16),
                    size: 10.5, weight: .bold, color: CP.red, alignment: .right, tracking: 0.04)
    }

    /// Equalizador da pilula: 5 barras no ritmo do HUD (LiveMotion) enquanto
    /// toca; pausado, elas deitam baixas e apagadas, sem animar.
    private func drawPillMeter(x: CGFloat, centerY: CGFloat, width: CGFloat, height: CGFloat, ativo: Bool) {
        let bars = 5
        let gap: CGFloat = 2
        let barWidth = (width - CGFloat(bars - 1) * gap) / CGFloat(bars)
        let now = CACurrentMediaTime()
        for index in 0..<bars {
            let amount: CGFloat = ativo
                ? 0.25 + 0.75 * LiveMotion.wave(LiveMotion.barPeriods[index], at: now)
                : 0.22
            let barHeight = max(2.5, height * amount)
            let rect = NSRect(x: x + CGFloat(index) * (barWidth + gap),
                              y: centerY - barHeight / 2, width: barWidth, height: barHeight)
            (ativo ? CP.red.withAlphaComponent(0.55 + 0.45 * amount)
                   : NSColor.white.withAlphaComponent(0.3)).setFill()
            NSBezierPath(roundedRect: rect, xRadius: barWidth / 2, yRadius: barWidth / 2).fill()
        }
    }

    /// Jornal dobrado: folha com contorno, uma "foto" no canto e linhas de texto.
    /// A view e flipped (y cresce para baixo).
    private func drawNewsGlyph(in r: NSRect, color: NSColor) {
        color.setStroke()
        color.setFill()
        let folha = NSBezierPath(roundedRect: r.insetBy(dx: 0.75, dy: 1.5), xRadius: 2.2, yRadius: 2.2)
        folha.lineWidth = 1.4
        folha.stroke()
        let miolo = r.insetBy(dx: 3.6, dy: 4.4)
        NSBezierPath(roundedRect: NSRect(x: miolo.minX, y: miolo.minY, width: 4, height: 3.6),
                     xRadius: 0.6, yRadius: 0.6).fill()
        let linhas = NSBezierPath()
        linhas.lineWidth = 1.2
        linhas.lineCapStyle = .round
        for (x0, y) in [(miolo.minX + 5.6, miolo.minY + 0.6), (miolo.minX + 5.6, miolo.minY + 3),
                        (miolo.minX, miolo.maxY - 0.4)] {
            linhas.move(to: NSPoint(x: x0, y: y))
            linhas.line(to: NSPoint(x: miolo.maxX, y: y))
        }
        linhas.stroke()
    }

    private func drawExpanded() {
        notifHitRects.removeAll()
        playerButtonRects.removeAll()
        playerRowRects.removeAll()

        // Ambient HUD grid + CRT scanline, matching the main window's glassdark
        // shell (.app::after / .app::before) — the expanded island is the only
        // surface big enough to read it.
        let corpo = NSRect(x: 0, y: faixaAltura, width: area.width, height: area.height - faixaAltura)
        cpDrawGrid(in: corpo)
        cpDrawScanline(in: corpo, phase: scanPhase)

        drawHeaderCard()
        drawPromptCard()

        let stageTop: CGFloat = 202
        let stageBottom = area.height - 44
        let stage = NSRect(x: horizontalPadding, y: stageTop, width: area.width - horizontalPadding * 2, height: stageBottom - stageTop)

        fecharRespostaRect = .zero
        switch activity {
        case .thinking, .answering:
            let titulo = activity == .thinking ? "Pensando…" : "Neo respondeu"
            if noticiasPlayer.carregado {
                // Com notícia carregada a resposta e um cartao compacto EM CIMA do
                // player, que nao sai de cena: e por aqui que se pede "pula" ou
                // "repete essa", e o player sumindo tirava o caminho de volta.
                let alto = alturaResposta(caption, largura: stage.width - 36)
                let card = NSRect(x: stage.minX, y: stage.minY, width: stage.width, height: alto)
                drawVoiceStage(in: card, title: titulo, body: caption)
                let topo = card.maxY + 14
                drawPlayer(in: NSRect(x: stage.minX, y: topo, width: stage.width, height: stage.maxY - topo))
            } else {
                drawVoiceStage(in: stage, title: titulo, body: caption)
            }
        case .none:
            if noticiasPlayer.carregado {
                drawPlayer(in: stage)
            } else {
                drawNotifications(in: stage)
            }
        }

        if let err = errorText {
            cpDrawLabel("⚠ \(err)", in: NSRect(x: horizontalPadding, y: area.height - 60, width: area.width - horizontalPadding * 2, height: 18), size: 11, weight: .bold, color: CP.red, tracking: 0)
        }

        drawText("⌘ Espaço · abrir Neo", in: NSRect(x: 24, y: area.height - 30, width: 160, height: 16), size: 11, weight: .medium, color: NSColor.white.withAlphaComponent(0.42), alignment: .left)
        drawKeycap("fn", in: NSRect(x: area.width - 78, y: area.height - 32, width: 25, height: 20))
        cpDrawLabel("ditar", in: NSRect(x: area.width - 49, y: area.height - 28, width: 40, height: 14), size: 10, weight: .bold, color: NSColor.white.withAlphaComponent(0.48), tracking: 0.05)
    }

    private func drawHeaderCard() {
        let card = NSRect(x: horizontalPadding, y: 44, width: area.width - horizontalPadding * 2, height: 72)
        fillRoundedCard(card)
        // 26 pt (era 34): com halo e antena, o robo de 34 enchia o cartao e
        // pesava contra o resto da ilha. Um pouco abaixo do meio, porque a antena
        // sobe acima do quadro.
        let avatarRect = NSRect(x: card.minX + 20, y: card.minY + 25, width: 26, height: 26)
        drawNeoBrand(in: avatarRect)

        // Botao de microfone = LIGAR O MODO LIVE (btn-send: vermelho neon solido).
        // Nao tem estado ligado/desligado: assim que o Live sobe, a ilha vira as
        // asas em volta do recorte e este cartao sai de cena.
        // 36 pt (era 46), na proporcao dos botoes da ilha; o glifo fica do mesmo
        // tamanho de antes (~15 pt), so o botao em volta encolhe.
        let micSize: CGFloat = 36
        let mic = NSRect(x: card.maxX - micSize - 18, y: card.minY + (card.height - micSize) / 2, width: micSize, height: micSize)
        micHitRect = mic
        let micPath = NSBezierPath(roundedRect: mic, xRadius: CP.cardRadius, yRadius: CP.cardRadius)
        CP.red.setFill()
        micPath.fill()
        drawMicGlyph(in: mic, scale: 0.42, color: CP.redInk)

        let textX = avatarRect.maxX + 22
        let textMaxWidth = max(120, mic.minX - textX - 14)
        let greeting: String
        switch activity {
        case .thinking: greeting = "Só um instante…"
        case .answering: greeting = "Pronto!"
        case .none: greeting = "Olá, em que posso ajudar?"
        }
        drawText(greeting, in: NSRect(x: textX, y: card.minY + 18, width: textMaxWidth, height: 20), size: 14, weight: .semibold, color: .white, alignment: .left)

        drawDottedLine(x: textX, y: card.minY + 43, dots: max(8, Int(min(14, (textMaxWidth / 12)))))
    }

    private func drawPromptCard() {
        let card = NSRect(x: horizontalPadding, y: 136, width: area.width - horizontalPadding * 2, height: 46)
        fillRoundedCard(card)
        let searchRect = NSRect(x: card.minX + 16, y: card.minY + 14, width: 18, height: 18)
        drawSearchGlyph(in: searchRect)

        let keySize: CGFloat = 26
        let keysY = card.minY + (card.height - keySize) / 2
        let rightKeyRect = NSRect(x: card.maxX - keySize - 10, y: keysY, width: keySize, height: keySize)
        let leftKeyRect = NSRect(x: rightKeyRect.minX - keySize - 6, y: keysY, width: keySize, height: keySize)
        drawKeyIcon("↵", in: leftKeyRect)
        drawKeyIcon("↑", in: rightKeyRect)
    }

    private func drawNotifications(in stage: NSRect) {
        cpDrawLabel("Notificações", in: NSRect(x: stage.minX + 6, y: stage.minY, width: 250, height: 18), size: 11, weight: .bold, color: NSColor.white.withAlphaComponent(0.56), tracking: 0.08)
        cpDrawLabel("\(notificacoesVisiveis.count)", in: NSRect(x: stage.maxX - 64, y: stage.minY, width: 58, height: 18), size: 11, weight: .bold, color: CP.red, alignment: .right, tracking: 0.04)

        if notificacoesVisiveis.isEmpty {
            let empty = NSRect(x: stage.minX, y: stage.minY + 30, width: stage.width, height: 64)
            fillRoundedCard(empty)
            drawText("Tudo limpo por aqui ✨", in: empty.offsetBy(dx: 0, dy: 24), size: 13, weight: .medium, color: NSColor.white.withAlphaComponent(0.5), alignment: .center)
            return
        }

        var y = stage.minY + 28
        let cardHeight: CGFloat = 52
        let pitch: CGFloat = 60
        let maxCards = max(1, Int((stage.maxY - y) / pitch))
        for n in notificacoesVisiveis.prefix(maxCards) {
            if !n.botoesDecisao.isEmpty {
                let card = NSRect(x: stage.minX, y: y, width: stage.width, height: altoDecisao(n))
                fillRoundedCard(card)
                desenharCardDeDecisao(n, em: card)
                registrarCardDeNotificacao(card, n)
                y += card.height + (pitch - cardHeight)
                continue
            }
            let card = NSRect(x: stage.minX, y: y, width: stage.width, height: cardHeight)
            drawNotificationCard(card, n: n)
            registrarCardDeNotificacao(card, n)
            y += pitch
        }
    }

    /// Player de notícias: controles + lista. Toma o lugar das notificações
    /// enquanto houver lista carregada ("parar" devolve a lista de notificações).
    private func drawPlayer(in stage: NSRect) {
        let p = noticiasPlayer
        cpDrawLabel("Notícias", in: NSRect(x: stage.minX + 6, y: stage.minY, width: 250, height: 18), size: 11, weight: .bold, color: NSColor.white.withAlphaComponent(0.56), tracking: 0.08)
        cpDrawLabel("\(p.indice + 1)/\(p.faixas.count)", in: NSRect(x: stage.maxX - 64, y: stage.minY, width: 58, height: 18), size: 11, weight: .bold, color: CP.red, alignment: .right, tracking: 0.04)

        let card = NSRect(x: stage.minX, y: stage.minY + 26, width: stage.width, height: 58)
        fillRoundedCard(card)
        let side: CGFloat = 30
        let y = card.minY + (card.height - side) / 2
        let botoes: [(String, CGFloat)] = [("anterior", card.minX + 14), ("alternar", card.minX + 14 + side + 8),
                                          ("proxima", card.minX + 14 + (side + 8) * 2)]
        for (acao, x) in botoes {
            let r = NSRect(x: x, y: y, width: side, height: side)
            playerButtonRects.append((r, acao))
            let path = NSBezierPath(roundedRect: r, xRadius: CP.cardRadius, yRadius: CP.cardRadius)
            (acao == "alternar" ? CP.red : CP.surface1).setFill()
            path.fill()
            CP.accentBorder.setStroke()
            path.lineWidth = 1
            path.stroke()
            drawPlayerGlyph(acao, in: r)
        }
        let textX = card.minX + 14 + (side + 8) * 3 + 6
        let textWidth = max(80, card.maxX - textX - 14)
        if let f = p.atual {
            drawText(f.titulo, in: NSRect(x: textX, y: card.minY + 11, width: textWidth, height: 18), size: 13, weight: .semibold, color: .white, alignment: .left)
            cpDrawLabel(f.categoria.uppercased(), in: NSRect(x: textX, y: card.minY + 32, width: textWidth, height: 14), size: 10, weight: .bold, color: CP.red.withAlphaComponent(0.85), tracking: 0.08)
        }

        let rowH: CGFloat = 24
        let listTop = card.maxY + 10
        let maxRows = max(1, Int((stage.maxY - listTop) / rowH))
        // Com pouco espaco (resposta em cima), a atual e a proxima; com folga,
        // duas antes dela para dar contexto.
        let antes = maxRows >= 5 ? 2 : (maxRows - 1) / 2
        let inicio = max(0, min(p.indice - antes, p.faixas.count - maxRows))
        for (k, f) in p.faixas.enumerated().dropFirst(inicio).prefix(maxRows) {
            let row = NSRect(x: stage.minX, y: listTop + CGFloat(k - inicio) * rowH, width: stage.width, height: rowH - 2)
            playerRowRects.append((row, k + 1))
            let atual = k == p.indice
            if atual {
                CP.red.withAlphaComponent(0.14).setFill()
                NSBezierPath(roundedRect: row, xRadius: CP.cardRadius, yRadius: CP.cardRadius).fill()
            }
            drawText("\(k + 1). \(f.titulo)", in: NSRect(x: row.minX + 10, y: row.minY + 3, width: row.width - 20, height: 16),
                     size: 12, weight: atual ? .semibold : .regular,
                     color: atual ? CP.red : NSColor.white.withAlphaComponent(
                         p.ouvidas.contains(f.caminho) ? 0.38 : 0.72), alignment: .left)
        }
    }

    /// `ink` troca a cor do glifo (a pilula desenha sem o botao de fundo).
    private func drawPlayerGlyph(_ acao: String, in r: NSRect, ink: NSColor? = nil) {
        let ink = ink ?? (acao == "alternar" ? CP.redInk : NSColor.white.withAlphaComponent(0.85))
        ink.setFill()
        let c = NSPoint(x: r.midX, y: r.midY)
        func tri(_ x: CGFloat, apontaDireita: Bool) {
            let t = NSBezierPath()
            let w: CGFloat = 6, h: CGFloat = 8
            if apontaDireita {
                t.move(to: NSPoint(x: x - w / 2, y: c.y - h / 2))
                t.line(to: NSPoint(x: x + w / 2, y: c.y))
                t.line(to: NSPoint(x: x - w / 2, y: c.y + h / 2))
            } else {
                t.move(to: NSPoint(x: x + w / 2, y: c.y - h / 2))
                t.line(to: NSPoint(x: x - w / 2, y: c.y))
                t.line(to: NSPoint(x: x + w / 2, y: c.y + h / 2))
            }
            t.close()
            t.fill()
        }
        switch acao {
        case "anterior": tri(c.x - 3, apontaDireita: false); tri(c.x + 3, apontaDireita: false)
        case "proxima": tri(c.x - 3, apontaDireita: true); tri(c.x + 3, apontaDireita: true)
        default:
            if noticiasPlayer.tocando {
                NSBezierPath(rect: NSRect(x: c.x - 4.5, y: c.y - 5, width: 3, height: 10)).fill()
                NSBezierPath(rect: NSRect(x: c.x + 1.5, y: c.y - 5, width: 3, height: 10)).fill()
            } else {
                tri(c.x + 1, apontaDireita: true)
            }
        }
    }


    /// Notificações ainda válidas: pedido de liberação vencido não é mais decidível
    /// (o core responde 409), então o card sai sozinho.
    private var notificacoesVisiveis: [NotchNotification] {
        let agora = Date().timeIntervalSince1970
        return notifications.filter { ($0.expiraEm ?? .infinity) > agora }
    }

    private func restanteDoPedido(_ n: NotchNotification) -> String {
        guard let fim = n.expiraEm else { return "" }
        let seg = Int(fim - Date().timeIntervalSince1970)
        if seg <= 0 { return "expirou" }
        if seg < 60 { return "\(seg) s" }
        return "\((seg + 59) / 60) min"
    }

    /// Altura do card de decisão: texto (título, destino, aviso) + linha de botões.
    private func altoDecisao(_ n: NotchNotification) -> CGFloat {
        return 78 + (n.aviso.isEmpty ? 0 : 16)
    }

    /// Card de decisão (liberar/recusar...): destino, aviso de origem e os botões numa
    /// linha própria, à direita. Os botões registram a área de clique ANTES da do card
    /// (o primeiro acerto vale); o corpo do card fica inerte.
    private func desenharCardDeDecisao(_ n: NotchNotification, em card: NSRect) {
        let tema = islandTheme
        let icone = NSRect(x: card.minX + 12, y: card.minY + 11, width: 28, height: 28)
        let forma = NSBezierPath(roundedRect: icone, xRadius: 9, yRadius: 9)
        NSColor.white.withAlphaComponent(0.06).setFill()
        forma.fill()
        tema.cardBorder.setStroke()
        forma.lineWidth = 1
        forma.stroke()
        desenharEstrelaA(in: icone.insetBy(dx: 8, dy: 8), cor: tema.accent)
        let tx = icone.maxX + 12
        let tw = card.maxX - tx - 14
        ilhaTexto(n.title, in: NSRect(x: tx, y: card.minY + 9, width: tw - 56, height: 17), size: 13, weight: .semibold, color: .white)
        let resta = restanteDoPedido(n)
        if !resta.isEmpty {
            ilhaTexto(resta, in: NSRect(x: card.maxX - 12 - 56, y: card.minY + 10, width: 56, height: 14), size: 10, weight: .medium,
                      color: NSColor.white.withAlphaComponent(0.5), alignment: .right, mono: true)
        }
        var ly = card.minY + 28
        let destino = n.detalhe.isEmpty ? n.subtitle.split(separator: "\n").first.map(String.init) ?? "" : n.detalhe
        ilhaTexto(destino, in: NSRect(x: tx, y: ly, width: tw, height: 15), size: 11,
                  color: NSColor.white.withAlphaComponent(0.6))
        ly += 16
        if !n.aviso.isEmpty {
            ilhaTexto(n.aviso, in: NSRect(x: tx, y: ly, width: tw, height: 15), size: 10.5, weight: .medium,
                      color: NSColor(calibratedRed: 1.0, green: 0.72, blue: 0.30, alpha: 1))
            ly += 16
        }
        let w: CGFloat = 86, h: CGFloat = 24, gap: CGFloat = 8
        var bx = card.maxX - 12 - w
        let by = card.maxY - 10 - h
        for (i, acao) in n.botoesDecisao.enumerated().reversed() {
            let r = NSRect(x: bx, y: by, width: w, height: h)
            let b = NSBezierPath(roundedRect: r, xRadius: 8, yRadius: 8)
            if i == 0 {
                tema.accent.setFill()
                b.fill()
            } else {
                NSColor.white.withAlphaComponent(0.06).setFill()
                b.fill()
                NSColor.white.withAlphaComponent(0.22).setStroke()
                b.lineWidth = 1
                b.stroke()
            }
            ilhaTexto(rotuloDaDecisao[acao] ?? acao, in: r.offsetBy(dx: 0, dy: 4), size: 11.5, weight: .semibold,
                      color: i == 0 ? tema.ink : .white, alignment: .center)
            notifHitRects.append((r.insetBy(dx: -2, dy: -2), n.id, acao))
            bx -= w + gap
        }
    }

    private func registrarCardDeNotificacao(_ card: NSRect, _ n: NotchNotification) {
        notifHitRects.append((card, n.id, n.botoesDecisao.isEmpty ? n.primaryAction : "__inerte__"))
    }

    private func drawNotificationCard(_ card: NSRect, n: NotchNotification) {
        fillRoundedCard(card)
        let iconRect = NSRect(x: card.minX + 14, y: card.minY + 11, width: 30, height: 30)
        drawNeoBrand(in: iconRect)

        let textX = iconRect.maxX + 12
        let rightMetaWidth: CGFloat = 58
        let textWidth = max(110, card.maxX - textX - rightMetaWidth - 12)
        drawText(n.title, in: NSRect(x: textX, y: card.minY + 10, width: textWidth, height: 17), size: 13, weight: .semibold, color: .white, alignment: .left)
        drawText(n.subtitle, in: NSRect(x: textX, y: card.minY + 27, width: textWidth, height: 16), size: 11, weight: .medium, color: NSColor.white.withAlphaComponent(0.62), alignment: .left)
        if n.botoesDecisao.isEmpty { cpDrawLabel(relativeTime(n.createdAt), in: NSRect(x: card.maxX - rightMetaWidth, y: card.minY + 12, width: rightMetaWidth - 10, height: 16), size: 10, weight: .semibold, color: NSColor.white.withAlphaComponent(0.55), alignment: .right, tracking: 0.03) }
    }

    private func drawVoiceStage(in stage: NSRect, title: String, body: String) {
        let card = NSRect(x: stage.minX, y: stage.minY, width: stage.width, height: min(stage.height, 220))
        fillRoundedCard(card)

        // animated accent dot — a single neon red across all activity states.
        let dotAlpha = activity == .answering ? 1.0 : (0.55 + 0.45 * (0.5 + 0.5 * sin(pulsePhase)))
        CP.red.withAlphaComponent(dotAlpha).setFill()
        NSBezierPath(ovalIn: NSRect(x: card.minX + 18, y: card.minY + 20, width: 10, height: 10)).fill()
        cpDrawLabel(title, in: NSRect(x: card.minX + 36, y: card.minY + 15, width: card.width - 52, height: 20), size: 12, weight: .bold, color: NSColor.white.withAlphaComponent(0.85), tracking: 0.06)

        if activity == .answering {
            // Fechar: volta ao player (ou as notificacoes). Sem isto a resposta so
            // saia quando a ilha recolhia.
            let x = NSRect(x: card.maxX - 32, y: card.minY + 13, width: 16, height: 16)
            fecharRespostaRect = x.insetBy(dx: -6, dy: -6)
            let traco = NSBezierPath()
            traco.lineWidth = 1.6
            traco.lineCapStyle = .round
            traco.move(to: NSPoint(x: x.minX + 3.5, y: x.minY + 3.5))
            traco.line(to: NSPoint(x: x.maxX - 3.5, y: x.maxY - 3.5))
            traco.move(to: NSPoint(x: x.maxX - 3.5, y: x.minY + 3.5))
            traco.line(to: NSPoint(x: x.minX + 3.5, y: x.maxY - 3.5))
            NSColor.white.withAlphaComponent(0.55).setStroke()
            traco.stroke()
        }

        let bodyRect = NSRect(x: card.minX + 18, y: card.minY + 44, width: card.width - 36, height: card.height - 58)
        if body.isEmpty && activity == .thinking {
            drawThinkingDots(at: NSPoint(x: card.minX + 22, y: card.minY + 58))
        } else {
            drawWrapped(body, in: bodyRect, size: 15, weight: .regular, color: NSColor.white.withAlphaComponent(0.9))
        }
    }

    // ----------------------------------------------------------- hit-test
    override func mouseDown(with event: NSEvent) {
        if islandState == .live {
            // A pilula fica POR CIMA da barra de menu: fora do stop ela nao pode
            // fazer nada, so engolir o clique.
            if isOverLiveStop(convert(event.locationInWindow, from: nil)) { onLiveStop?() }
            return
        }
        let ponto = convert(event.locationInWindow, from: nil)
        // Os botoes da faixa valem na pilula, no peek e na expandida: estao no
        // mesmo lugar nos tres. O `player_state` que o NoticiasPlayer emite
        // mantem o Rust a par.
        if islandState == .player || islandState == .peek || islandState == .expanded,
           let acao = pillAction(at: ponto) {
            // "musica:*" = barra/peek da musica do navegador (modelo A).
            if acao.hasPrefix("musica:") {
                musica.comando(String(acao.dropFirst("musica:".count)))
            } else if acao == "alternar" { noticiasPlayer.alternar() } else { noticiasPlayer.comando(acao) }
            needsDisplay = true
            return
        }
        // Pilula: mesma regra do Live, fora dos botoes o clique e engolido.
        if islandState == .player { return }
        guard islandState == .expanded else {
            super.mouseDown(with: event)
            return
        }
        let p = paraArea(ponto)

        if fecharRespostaRect.contains(p) {
            activity = .none
            caption = ""
            errorText = nil
            return
        }
        if micHitRect.contains(p) {
            onMicTapped?()
            return
        }
        // Clique no player vai direto ao NoticiasPlayer (sem passar pelo chat);
        // o `player_state` que ele emite mantém o Rust a par.
        for (rect, acao) in playerButtonRects where rect.contains(p) {
            if acao == "alternar" { noticiasPlayer.alternar() } else { noticiasPlayer.comando(acao) }
            needsDisplay = true
            return
        }
        for (rect, n) in playerRowRects where rect.contains(p) {
            noticiasPlayer.comando("faixa", faixa: n)
            needsDisplay = true
            return
        }
        for (rect, id, action) in notifHitRects where rect.contains(p) {
            // Corpo de um card de decisão: não faz nada (nem some). Só o botão decide.
            if action == "__inerte__" { return }
            onNotificationTapped?(id, action)
            removeNotification(id: id)
            return
        }
        // Click anywhere else focuses the prompt.
        window?.makeFirstResponder(promptField)
    }

    // --------------------------------------------------------- prompt submit
    func controlTextDidEndEditing(_ obj: Notification) {
        let movement = (obj.userInfo?["NSTextMovement"] as? Int) ?? 0
        guard movement == NSReturnTextMovement else { return }
        let text = promptField.stringValue.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return }
        promptField.stringValue = ""
        onSubmitPrompt?(text)
    }

    // ------------------------------------------------------------- helpers
    private func relativeTime(_ ts: TimeInterval) -> String {
        if ts <= 0 { return "agora" }
        let delta = Date().timeIntervalSince1970 - ts
        if delta < 60 { return "agora" }
        if delta < 3600 { return "\(Int(delta / 60))m" }
        if delta < 86400 { return "\(Int(delta / 3600))h" }
        return "\(Int(delta / 86400))d"
    }

    /// Angular frosted card, matching the web theme's flat surface recipe
    /// (surface-1 fill + surface-border hairline, radius 4).
    private func fillRoundedCard(_ rect: NSRect) {
        let path = NSBezierPath(roundedRect: rect, xRadius: CP.cardRadius, yRadius: CP.cardRadius)
        CP.surface1.setFill()
        path.fill()
        CP.surfaceBorder.setStroke()
        path.lineWidth = 1
        path.stroke()
    }

    /// Altura do cartao de resposta compacto (em cima do player): cabecalho +
    /// o texto em ate 4 linhas, na mesma fonte do `drawVoiceStage`.
    private func alturaResposta(_ texto: String, largura: CGFloat) -> CGFloat {
        let corpo: CGFloat
        if texto.isEmpty {
            corpo = 26   // os pontinhos do "pensando"
        } else {
            let p = NSMutableParagraphStyle()
            p.lineBreakMode = .byWordWrapping
            p.lineSpacing = 3
            let medida = (texto as NSString).boundingRect(
                with: NSSize(width: largura, height: 10_000),
                options: [.usesLineFragmentOrigin, .usesFontLeading],
                attributes: [.font: NSFont.systemFont(ofSize: 15, weight: .regular), .paragraphStyle: p])
            // +6: o `draw(in:)` corta a ultima linha se o retangulo vier justo.
            corpo = min(ceil(medida.height), 84) + 6
        }
        return 44 + corpo + 16
    }

    private func drawWrapped(_ text: String, in rect: NSRect, size: CGFloat, weight: NSFont.Weight, color: NSColor) {
        let p = NSMutableParagraphStyle()
        p.lineBreakMode = .byWordWrapping
        p.lineSpacing = 3
        let attrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: size, weight: weight),
            .foregroundColor: color,
            .paragraphStyle: p
        ]
        (text as NSString).draw(in: rect, withAttributes: attrs)
    }

    private func drawThinkingDots(at origin: NSPoint) {
        let now = CACurrentMediaTime()
        for i in 0..<3 {
            CP.red.withAlphaComponent(LiveMotion.blink(index: i, at: now)).setFill()
            NSBezierPath(ovalIn: NSRect(x: origin.x + CGFloat(i) * 14, y: origin.y, width: 7, height: 7)).fill()
        }
    }

    private func drawMicGlyph(in rect: NSRect, scale: CGFloat = 1.0, color: NSColor = .white) {
        let scaledWidth = rect.width * scale
        let scaledHeight = rect.height * scale
        let r = NSRect(x: rect.midX - scaledWidth / 2, y: rect.midY - scaledHeight / 2, width: scaledWidth, height: scaledHeight)
        let s = min(scaledWidth, scaledHeight) / 20
        color.setStroke()
        let capsule = NSBezierPath(roundedRect: NSRect(x: r.midX - 3.4 * s, y: r.midY - 8.9 * s, width: 6.8 * s, height: 13 * s), xRadius: 3.4 * s, yRadius: 3.4 * s)
        capsule.lineWidth = 1.4 * s
        capsule.stroke()
        let arc = NSBezierPath()
        arc.appendArc(withCenter: NSPoint(x: r.midX, y: r.midY - 1.4 * s), radius: 8.8 * s, startAngle: 205, endAngle: 335, clockwise: true)
        arc.lineWidth = 1.4 * s
        arc.stroke()
        let stem = NSBezierPath()
        stem.move(to: NSPoint(x: r.midX, y: r.midY + 9.2 * s))
        stem.line(to: NSPoint(x: r.midX, y: r.midY + 11.6 * s))
        stem.move(to: NSPoint(x: r.midX - 4.2 * s, y: r.midY + 11.6 * s))
        stem.line(to: NSPoint(x: r.midX + 4.2 * s, y: r.midY + 11.6 * s))
        stem.lineWidth = 1.4 * s
        stem.stroke()
    }

    private func drawSearchGlyph(in rect: NSRect) {
        NSColor.white.withAlphaComponent(0.48).setStroke()
        let circle = NSBezierPath(ovalIn: NSRect(x: rect.minX + 2, y: rect.minY + 2, width: 13, height: 13))
        circle.lineWidth = 1.7
        circle.stroke()
        let handle = NSBezierPath()
        handle.move(to: NSPoint(x: rect.minX + 14, y: rect.minY + 15))
        handle.line(to: NSPoint(x: rect.maxX - 2, y: rect.maxY - 2))
        handle.lineWidth = 1.7
        handle.stroke()
    }

    private func drawKeyIcon(_ text: String, in rect: NSRect) {
        let path = NSBezierPath(roundedRect: rect, xRadius: 3, yRadius: 3)
        CP.surface1.setFill()
        path.fill()
        CP.surfaceBorder.setStroke()
        path.lineWidth = 1
        path.stroke()
        drawText(text, in: rect.offsetBy(dx: 0, dy: 5), size: 14, weight: .bold, color: .white, alignment: .center)
    }

    private func drawKeycap(_ text: String, in rect: NSRect) {
        let path = NSBezierPath(roundedRect: rect, xRadius: 3, yRadius: 3)
        CP.surface1.setFill()
        path.fill()
        CP.surfaceBorder.setStroke()
        path.lineWidth = 1
        path.stroke()
        cpDrawLabel(text, in: rect.offsetBy(dx: 0, dy: 4), size: 11, weight: .bold, color: NSColor.white.withAlphaComponent(0.80), alignment: .center, tracking: 0.04)
    }

    private func drawDottedLine(x: CGFloat, y: CGFloat, dots: Int) {
        CP.red.withAlphaComponent(0.6).setFill()
        for index in 0..<dots {
            let dotX = x + CGFloat(index) * 6
            NSBezierPath(ovalIn: NSRect(x: dotX, y: y, width: 2.5, height: 2.5)).fill()
        }
    }

    private func drawGlowDot(center: NSPoint, radius: CGFloat, halo: CGFloat = 5) {
        CP.red.withAlphaComponent(0.34).setFill()
        NSBezierPath(ovalIn: NSRect(x: center.x - radius - halo, y: center.y - radius - halo,
                                    width: radius * 2 + halo * 2, height: radius * 2 + halo * 2)).fill()
        CP.red.setFill()
        NSBezierPath(ovalIn: NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)).fill()
    }

    /// Solid red status LED with a soft glow, matching `.header-status.connected`.
    private func drawStatusDot(center: NSPoint) {
        let radius: CGFloat = 4
        let rect = NSRect(x: center.x - radius, y: center.y - radius, width: radius * 2, height: radius * 2)
        CP.red.withAlphaComponent(0.35).setFill()
        NSBezierPath(ovalIn: rect.insetBy(dx: -3, dy: -3)).fill()
        CP.red.setFill()
        NSBezierPath(ovalIn: rect).fill()
    }

    private func drawText(_ text: String, in rect: NSRect, size: CGFloat, weight: NSFont.Weight, color: NSColor, alignment: NSTextAlignment) {
        let paragraph = NSMutableParagraphStyle()
        paragraph.alignment = alignment
        paragraph.lineBreakMode = .byTruncatingTail
        let attrs: [NSAttributedString.Key: Any] = [
            .font: NSFont.systemFont(ofSize: size, weight: weight),
            .foregroundColor: color,
            .paragraphStyle: paragraph
        ]
        text.draw(in: rect, withAttributes: attrs)
    }
}


// MARK: - Ilha no modelo A (Zen / Minimal)
//
// Mesma maquina de estados e as mesmas medidas da notch do Cyberpunk (faixa da
// notch, asas, moldura que revela o quadro final); muda o desenho. A diferenca
// de layout e a barra de musica ACOPLADA na base da expandida, a capa + onda na
// pilula e o peek de musica (capa, titulo, controles e progresso).
extension NeoIslandView {
    /// Retangulos da expandida no modelo A, em coordenadas da `area`.
    struct MetricasA {
        let header: NSRect
        let prompt: NSRect
        let stage: NSRect
        /// Barra de musica (nil quando nao ha musica ou as notícias tomaram a vez).
        let dock: NSRect?
        let rodapeY: CGFloat
    }

    static let paddingA: CGFloat = 20

    func metricasA() -> MetricasA {
        let pad = Self.paddingA
        let largura = area.width - pad * 2
        let header = NSRect(x: pad, y: faixaAltura + 10, width: largura, height: 62)
        let prompt = NSRect(x: pad, y: header.maxY + 10, width: largura, height: 44)
        let rodapeY = area.height - 30
        let dock: NSRect? = (midiaDaIlha() == .musica && musica.atual != nil)
            ? NSRect(x: pad, y: rodapeY - 10 - 84, width: largura, height: 84) : nil
        let topo = prompt.maxY + 16
        let base = (dock?.minY ?? rodapeY - 4) - 12
        return MetricasA(header: header, prompt: prompt,
                         stage: NSRect(x: pad, y: topo, width: largura, height: max(40, base - topo)),
                         dock: dock, rodapeY: rodapeY)
    }

    /// Precisa redesenhar a 30 Hz sem ser a expandida? (onda da musica viva,
    /// entrada em cascata andando.)
    func modeloAAnimando(now: CFTimeInterval) -> Bool {
        guard islandTheme.modeloA else { return false }
        if let t0 = entradaInicio {
            if now - t0 <= islandTheme.entryTotal + 0.05 { return true }
            entradaInicio = nil
            needsDisplay = true
        }
        switch islandState {
        case .player, .peek: return midiaDaIlha() == .musica && musica.tocando
        case .idle: return musica.tocando
        default: return false
        }
    }

    /// Alpha, deslocamento vertical e escala de um bloco da expandida durante a
    /// entrada (0 = cabecalho, 1 = prompt, 2 = palco, 3 = barra de musica).
    func entradaA(_ bloco: Int, now: CFTimeInterval = CACurrentMediaTime()) -> (alpha: CGFloat, dy: CGFloat, escala: CGFloat) {
        guard let t0 = entradaInicio else { return (1, 0, 1) }
        let tema = islandTheme
        let atraso = tema.stagger[min(bloco, tema.stagger.count - 1)]
        let p = CGFloat((now - t0 - atraso) / tema.entryDuration)
        let e = ilhaEaseOut(p)
        return (e, -(1 - e) * tema.entryLift, tema.entryScale + (1 - tema.entryScale) * e)
    }

    /// Desenha um bloco com a entrada dele (sobe e cresce a partir do topo).
    func blocoA(_ i: Int, _ rect: NSRect, _ desenho: () -> Void) {
        let e = entradaA(i)
        guard e.alpha > 0.001 else { return }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current?.cgContext.setAlpha(alphaCorpoA * e.alpha)
        if e.dy != 0 || e.escala != 1 {
            let t = NSAffineTransform()
            t.translateX(by: rect.midX, yBy: rect.minY + e.dy)
            t.scale(by: e.escala)
            t.translateX(by: -rect.midX, yBy: -rect.minY)
            t.concat()
        }
        desenho()
        NSGraphicsContext.restoreGraphicsState()
    }

    // ------------------------------------------------------------- entrada
    func drawModeloA() {
        pillButtonRects.removeAll()
        drawFundoA()
        switch islandState {
        case .idle: drawIdleA()
        case .live: drawLiveA()
        case .player, .peek, .expanded:
            NSGraphicsContext.saveGraphicsState()
            let t = NSAffineTransform()
            t.translateX(by: deslocX, yBy: 0)
            t.concat()
            drawFaixaA()
            let alpha = corpoReveal * corpoReveal * (3 - 2 * corpoReveal)   // smoothstep
            alphaCorpoA = alpha
            if alpha > 0.001 && islandState != .player {
                if islandState == .peek {
                    blocoA(0, NSRect(x: 0, y: faixaAltura, width: area.width, height: 40)) { drawPeekA() }
                } else {
                    drawExpandedA()
                }
            }
            if islandState == .expanded {
                promptField.alphaValue = alpha * entradaA(1).alpha
            }
            NSGraphicsContext.restoreGraphicsState()
        }
        drawBordaA()
    }

    /// Fundo: o preto da notch do tema. No Zen, peek e expandida ganham o
    /// nucleo bioluminescente (menta 12% no topo, apagando para baixo).
    private func drawFundoA() {
        let tema = islandTheme
        tema.shell.setFill()
        bounds.fill()
        guard tema.isZen, islandState == .peek || islandState == .expanded else { return }
        let centro = NSPoint(x: bounds.midX, y: 0)
        let raio = 0.58 * hypot(bounds.width / 2, bounds.height)
        NSGradient(starting: tema.accent.withAlphaComponent(0.12), ending: tema.accent.withAlphaComponent(0))?
            .draw(fromCenter: centro, radius: 0, toCenter: centro, radius: raio, options: [])
    }

    /// Contorno: Zen tem um aro menta de 1 px nos lados e na base; Minimal so um
    /// fio claro na base. O topo fica sem nada -- e onde a ilha encosta na tela.
    private func drawBordaA() {
        guard islandState != .idle else { return }
        let camada = superview?.layer
        let raio = min(camada?.presentation()?.cornerRadius ?? camada?.cornerRadius ?? 12, bounds.height / 2)
        let b = bounds.insetBy(dx: 0.5, dy: 0)
        let base = b.maxY - 0.5
        let caminho = NSBezierPath()
        caminho.lineWidth = 1
        if islandTheme.isZen {
            caminho.move(to: NSPoint(x: b.minX, y: b.minY))
            caminho.appendArc(from: NSPoint(x: b.minX, y: base), to: NSPoint(x: b.midX, y: base), radius: raio)
            caminho.appendArc(from: NSPoint(x: b.maxX, y: base), to: NSPoint(x: b.maxX, y: b.minY), radius: raio)
            caminho.line(to: NSPoint(x: b.maxX, y: b.minY))
            islandTheme.accent.withAlphaComponent(0.22).setStroke()
        } else {
            caminho.move(to: NSPoint(x: b.minX, y: max(b.minY, base - raio)))
            caminho.appendArc(from: NSPoint(x: b.minX, y: base), to: NSPoint(x: b.midX, y: base), radius: raio)
            caminho.appendArc(from: NSPoint(x: b.maxX, y: base), to: NSPoint(x: b.maxX, y: b.minY), radius: raio)
            NSColor.white.withAlphaComponent(0.08).setStroke()
        }
        caminho.stroke()
    }

    // ------------------------------------------------------------- ociosa
    private func drawIdleA() {
        let tema = islandTheme
        let barra = bounds.insetBy(dx: 14, dy: 11)
        NSColor.white.withAlphaComponent(0.06).setFill()
        NSBezierPath(roundedRect: barra, xRadius: barra.height / 2, yRadius: barra.height / 2).fill()
        if noticiasPlayer.tocando || musica.tocando {
            ilhaDesenharOnda(in: NSRect(x: bounds.midX - 11, y: bounds.midY - 4, width: 22, height: 8),
                             tema: tema, ativo: true)
        } else {
            let c = NSPoint(x: bounds.midX, y: bounds.midY)
            tema.online.withAlphaComponent(0.3).setFill()
            NSBezierPath(ovalIn: NSRect(x: c.x - 5.5, y: c.y - 5.5, width: 11, height: 11)).fill()
            tema.online.setFill()
            NSBezierPath(ovalIn: NSRect(x: c.x - 2.5, y: c.y - 2.5, width: 5, height: 5)).fill()
        }
    }

    // ------------------------------------------------------------- Modo Live
    /// Asas do Live: mic + onda que segue a voz numa asa, stop redondo na outra.
    private func drawLiveA() {
        let tema = islandTheme
        let wing = (bounds.width - notchCoreWidth) / 2
        guard wing > 10 else { stopHitRect = .zero; return }
        let reveal = max(0, min(1, liveReveal))
        let eased = 1 - pow(1 - reveal, 3)
        let slide = (1 - eased) * 22
        let centerY = bounds.midY

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current?.cgContext.setAlpha(eased)

        let corMic = tema.isZen ? tema.accent : NSColor.white
        // Grupo da largura do do Cyberpunk (~45 pt numa asa de 62): mais largo, o
        // halo do mic encostava na quina da pilula e era cortado.
        let grupo: CGFloat = 18 + 5 + 22
        let gx = wing / 2 - grupo / 2 - slide
        let mic = NSRect(x: gx, y: centerY - 10.2, width: 18, height: 18)
        if liveVoiceState == "listening" {
            let glow = 2 + liveLevelSmooth * 4
            corMic.withAlphaComponent(0.10 + 0.22 * min(1, liveLevelSmooth)).setFill()
            NSBezierPath(ovalIn: mic.insetBy(dx: -glow, dy: -glow)).fill()
        }
        ilhaDesenharMic(in: mic, color: liveVoiceState == "thinking" ? corMic.withAlphaComponent(0.55) : corMic)
        let nivel: CGFloat
        switch liveVoiceState {
        case "thinking": nivel = 0.3
        case "speaking": nivel = 0.55 + 0.45 * LiveMotion.wave(1.1)
        default: nivel = max(0.22, min(1, liveLevelSmooth * 1.3))
        }
        ilhaDesenharOnda(in: NSRect(x: gx + 23, y: centerY - 8, width: 22, height: 16), tema: tema, ativo: true, nivel: nivel)

        let lado: CGFloat = 20
        let stop = NSRect(x: bounds.maxX - wing / 2 - lado / 2 + slide, y: centerY - lado / 2, width: lado, height: lado)
        stopHitRect = stop
        let bola = NSBezierPath(ovalIn: stop)
        if tema.isZen {
            tema.accent.withAlphaComponent(liveHover ? 0.32 : 0.2).setFill()
            bola.fill()
            tema.accent.setStroke()
            bola.lineWidth = 1
            bola.stroke()
        } else {
            NSColor.white.withAlphaComponent(liveHover ? 0.26 : 0.15).setFill()
            bola.fill()
        }
        NSColor.white.setFill()
        NSBezierPath(roundedRect: stop.insetBy(dx: 6.5, dy: 6.5), xRadius: 1.5, yRadius: 1.5).fill()

        NSGraphicsContext.restoreGraphicsState()
    }

    // ------------------------------------------------------------- faixa
    /// A linha da notch (parada no lugar entre pilula, peek e expandida):
    /// notícias = jornal + onda | play/pause + proxima; musica (fora da
    /// expandida) = capa | onda; senao "Neo" | status.
    private func drawFaixaA() {
        let tema = islandTheme
        let reveal = max(0, min(1, liveReveal))
        let eased = 1 - pow(1 - reveal, 3)
        let slide = (1 - eased) * 22
        let centerY = faixaAltura / 2
        let esquerda = area.midX - notchCoreWidth / 2 - asaLargura / 2 - slide
        let direita = area.midX + notchCoreWidth / 2 + asaLargura / 2 + slide

        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current?.cgContext.setAlpha(eased)

        let midia = midiaDaIlha()
        if midia == .noticias {
            let tocando = noticiasPlayer.tocando
            let glyph: CGFloat = 14
            let onda: CGFloat = 26
            let gx = esquerda - (glyph + 7 + onda) / 2
            let corJornal = tema.isZen ? tema.accent : NSColor.white
            drawNewsGlyphA(in: NSRect(x: gx, y: centerY - glyph / 2, width: glyph, height: glyph),
                           color: tocando ? corJornal : corJornal.withAlphaComponent(0.6))
            ilhaDesenharOnda(in: NSRect(x: gx + glyph + 7, y: centerY - 7, width: onda, height: 14), tema: tema, ativo: tocando)
            let lado: CGFloat = 22
            let inicio = direita - (lado * 2 + 4) / 2
            for (k, acao) in ["alternar", "proxima"].enumerated() {
                let r = NSRect(x: inicio + CGFloat(k) * (lado + 4), y: centerY - lado / 2, width: lado, height: lado)
                pillButtonRects.append((r, acao))
                let hover = pillHover == acao
                if hover {
                    NSColor.white.withAlphaComponent(0.1).setFill()
                    NSBezierPath(ovalIn: r).fill()
                }
                let ink: NSColor = acao == "alternar"
                    ? (tema.isZen ? tema.accent : .white)
                    : NSColor.white.withAlphaComponent(hover ? 0.95 : 0.72)
                ilhaDesenharTransporte(acao, tocando: tocando, in: r, ink: ink)
            }
        } else if midia == .musica, islandState != .expanded, let m = musica.atual {
            let lado: CGFloat = 20
            ilhaDesenharCapa(m, in: NSRect(x: esquerda - lado / 2, y: centerY - lado / 2, width: lado, height: lado),
                             raio: 5, tema: tema, anel: true)
            ilhaDesenharOnda(in: NSRect(x: direita - 18, y: centerY - 8, width: 36, height: 16), tema: tema, ativo: m.tocando)
        } else {
            ilhaTexto("Neo", in: NSRect(x: esquerda - 28, y: centerY - 8.5, width: 56, height: 17),
                      size: 12.5, weight: .semibold, color: .white, alignment: .center)
            let label = tema.onlineLabel
            let larguraLabel = ilhaLargura(label, size: 11, weight: .medium)
            let grupo = 6 + 6 + larguraLabel
            let x0 = direita - grupo / 2
            let ponto = NSRect(x: x0, y: centerY - 3, width: 6, height: 6)
            tema.online.withAlphaComponent(0.35).setFill()
            NSBezierPath(ovalIn: ponto.insetBy(dx: -3, dy: -3)).fill()
            tema.online.setFill()
            NSBezierPath(ovalIn: ponto).fill()
            ilhaTexto(label, in: NSRect(x: ponto.maxX + 6, y: centerY - 7.5, width: larguraLabel + 4, height: 15),
                      size: 11, weight: .medium, color: tema.online)
        }
        NSGraphicsContext.restoreGraphicsState()
    }

    private func drawNewsGlyphA(in r: NSRect, color: NSColor) {
        color.setStroke()
        color.setFill()
        let folha = NSBezierPath(roundedRect: r.insetBy(dx: 0.75, dy: 1.5), xRadius: 2.4, yRadius: 2.4)
        folha.lineWidth = 1.3
        folha.stroke()
        let miolo = r.insetBy(dx: 3.4, dy: 4.2)
        NSBezierPath(roundedRect: NSRect(x: miolo.minX, y: miolo.minY, width: 3.6, height: 3.4), xRadius: 0.6, yRadius: 0.6).fill()
        let linhas = NSBezierPath()
        linhas.lineWidth = 1.1
        linhas.lineCapStyle = .round
        for (x0, y) in [(miolo.minX + 5.2, miolo.minY + 0.6), (miolo.minX + 5.2, miolo.minY + 2.9), (miolo.minX, miolo.maxY - 0.4)] {
            linhas.move(to: NSPoint(x: x0, y: y))
            linhas.line(to: NSPoint(x: miolo.maxX, y: y))
        }
        linhas.stroke()
    }

    // ------------------------------------------------------------- peek
    private func drawPeekA() {
        let tema = islandTheme
        switch midiaDaIlha() {
        case .noticias:
            let p = noticiasPlayer
            guard p.carregado else { return }
            let y = faixaAltura + 4
            ilhaTexto(p.atual?.titulo ?? "Resumo de notícias",
                      in: NSRect(x: 18, y: y, width: area.width - 18 - 66, height: 18),
                      size: 12.5, weight: .semibold, color: NSColor.white.withAlphaComponent(0.92))
            ilhaTexto("\(p.indice + 1)/\(p.faixas.count)", in: NSRect(x: area.width - 62, y: y + 1, width: 44, height: 16),
                      size: 10.5, weight: .semibold, color: tema.accent, alignment: .right, mono: true)
        case .musica:
            guard let m = musica.atual else { return }
            drawPeekMusicaA(m)
        case .nenhuma:
            return
        }
    }

    private func drawPeekMusicaA(_ m: MusicaAgora) {
        let tema = islandTheme
        let x0: CGFloat = 18
        let f = faixaAltura
        let capa = NSRect(x: x0, y: f + 4, width: 38, height: 38)
        ilhaDesenharCapa(m, in: capa, raio: 8, tema: tema)

        var textoFim = area.width - x0
        if m.controlavel {
            let lado: CGFloat = 28
            let gap: CGFloat = 4
            var x = area.width - x0 - lado * 3 - gap * 2
            textoFim = x - 10
            for acao in ["anterior", "alternar", "proxima"] {
                let r = NSRect(x: x, y: capa.midY - lado / 2, width: lado, height: lado)
                desenharBotaoMusicaA(acao, em: r, cheio: false, tocando: m.tocando)
                x += lado + gap
            }
        }
        let tx = capa.maxX + 12
        ilhaTexto(m.titulo, in: NSRect(x: tx, y: capa.minY + 2, width: max(40, textoFim - tx), height: 18),
                  size: 13, weight: .semibold, color: .white)
        ilhaTexto(m.subtitulo, in: NSRect(x: tx, y: capa.minY + 21, width: max(40, textoFim - tx), height: 15),
                  size: 11, color: NSColor.white.withAlphaComponent(0.5))
        ilhaDesenharProgresso(in: NSRect(x: x0, y: f + 52, width: area.width - x0 * 2, height: 3),
                              progresso: m.progresso(), tema: tema)
    }

    /// Botao redondo da musica (peek e barra). `cheio` = o play/pause grande da
    /// barra (acento cheio); fora isso, o play/pause e um circulo suave no peek
    /// e anterior/proxima sao so o glifo, com fundo no hover.
    private func desenharBotaoMusicaA(_ acao: String, em r: NSRect, cheio: Bool, tocando: Bool) {
        let tema = islandTheme
        let chave = "musica:" + acao
        pillButtonRects.append((r, chave))
        let hover = pillHover == chave
        let bola = NSBezierPath(ovalIn: r)
        let ink: NSColor
        if acao == "alternar" {
            if cheio {
                if tema.isZen {
                    tema.accent.withAlphaComponent(0.3).setFill()
                    NSBezierPath(ovalIn: r.insetBy(dx: -3, dy: -3)).fill()
                }
                (hover ? tema.accent.blended(withFraction: 0.15, of: .white) ?? tema.accent : tema.accent).setFill()
                bola.fill()
                ink = tema.ink
            } else if tema.isZen {
                tema.accent.withAlphaComponent(hover ? 0.26 : 0.16).setFill()
                bola.fill()
                tema.accent.withAlphaComponent(0.35).setStroke()
                bola.lineWidth = 1
                bola.stroke()
                ink = tema.accent
            } else {
                NSColor.white.withAlphaComponent(hover ? 0.22 : 0.14).setFill()
                bola.fill()
                ink = .white
            }
        } else {
            if hover {
                NSColor.white.withAlphaComponent(0.1).setFill()
                bola.fill()
            }
            ink = NSColor.white.withAlphaComponent(hover ? 0.95 : 0.7)
        }
        ilhaDesenharTransporte(acao, tocando: tocando, in: r, ink: ink, escala: cheio ? 1.1 : 0.95)
    }

    // ------------------------------------------------------------- expandida
    private func drawExpandedA() {
        notifHitRects.removeAll()
        playerButtonRects.removeAll()
        playerRowRects.removeAll()
        fecharRespostaRect = .zero
        let tema = islandTheme
        let m = metricasA()

        blocoA(0, m.header) { drawHeaderA(m.header) }
        blocoA(1, m.prompt) { drawPromptA(m.prompt) }
        blocoA(2, m.stage) {
            let stage = m.stage
            switch activity {
            case .thinking, .answering:
                let titulo = activity == .thinking ? "Pensando…" : "Neo respondeu"
                if noticiasPlayer.carregado {
                    let alto = alturaResposta(caption, largura: stage.width - 36)
                    let card = NSRect(x: stage.minX, y: stage.minY, width: stage.width, height: min(alto, stage.height - 60))
                    drawVoiceStageA(in: card, title: titulo, body: caption)
                    let topo = card.maxY + 14
                    drawPlayerA(in: NSRect(x: stage.minX, y: topo, width: stage.width, height: stage.maxY - topo))
                } else {
                    drawVoiceStageA(in: stage, title: titulo, body: caption)
                }
            case .none:
                if noticiasPlayer.carregado {
                    drawPlayerA(in: stage)
                } else {
                    drawNotificationsA(in: stage)
                }
            }
        }
        let rodape = NSRect(x: Self.paddingA, y: m.rodapeY, width: area.width - Self.paddingA * 2, height: 16)
        if let dock = m.dock, let mus = musica.atual {
            blocoA(3, dock) { drawDockA(dock, mus) }
        }
        blocoA(3, rodape) {
            if let err = errorText {
                ilhaTexto("⚠ \(err)", in: NSRect(x: rodape.minX, y: rodape.minY - 22, width: rodape.width, height: 16),
                          size: 11.5, weight: .medium, color: ilhaCor(0xf87171))
            }
            ilhaTexto("⌘ Espaço · abrir Neo", in: NSRect(x: rodape.minX + 2, y: rodape.minY, width: 180, height: 16),
                      size: 11, color: NSColor.white.withAlphaComponent(0.4))
            ilhaTexto("fn · ditar", in: NSRect(x: rodape.maxX - 120, y: rodape.minY, width: 118, height: 16),
                      size: 10.5, color: NSColor.white.withAlphaComponent(0.4), alignment: .right, mono: true)
        }
        _ = tema
    }

    private func fillCardA(_ r: NSRect, raio: CGFloat? = nil) {
        let tema = islandTheme
        let rr = raio ?? tema.cardRadius
        let path = NSBezierPath(roundedRect: r.insetBy(dx: 0.5, dy: 0.5), xRadius: rr, yRadius: rr)
        tema.cardBg.setFill()
        path.fill()
        tema.cardBorder.setStroke()
        path.lineWidth = 1
        path.stroke()
    }

    private func drawHeaderA(_ card: NSRect) {
        let tema = islandTheme
        fillCardA(card)
        let av = NSRect(x: card.minX + 16, y: card.midY - 15, width: 30, height: 30)
        ilhaDesenharAvatar(in: av, tema: tema)

        // Mic = LIGAR O MODO LIVE (igual ao Cyberpunk): Minimal branco cheio,
        // Zen em degrade menta -> ciano com brilho.
        let lado: CGFloat = 34
        let mic = NSRect(x: card.maxX - 16 - lado, y: card.midY - lado / 2, width: lado, height: lado)
        micHitRect = mic
        let bola = NSBezierPath(ovalIn: mic)
        if tema.isZen {
            tema.accent.withAlphaComponent(0.22).setFill()
            NSBezierPath(ovalIn: mic.insetBy(dx: -4, dy: -4)).fill()
            NSGradient(starting: tema.accent, ending: tema.accent2)?.draw(in: bola, angle: -45)
        } else {
            NSColor.white.setFill()
            bola.fill()
        }
        ilhaDesenharMic(in: mic, scale: 0.44, color: tema.ink)

        let tx = av.maxX + 14
        let tw = max(80, mic.minX - 12 - tx)
        let saudacao: String
        switch activity {
        case .thinking: saudacao = "Só um instante…"
        case .answering: saudacao = "Pronto!"
        case .none: saudacao = "Olá, em que posso ajudar?"
        }
        ilhaTexto(saudacao, in: NSRect(x: tx, y: card.minY + 13, width: tw, height: 19), size: 14, weight: .semibold, color: .white)
        ilhaTexto(tema.subline, in: NSRect(x: tx, y: card.minY + 33, width: tw, height: 15), size: 11, color: tema.subColor)
    }

    private func drawPromptA(_ card: NSRect) {
        fillCardA(card)
        // lupa
        let c = NSPoint(x: card.minX + 20, y: card.midY - 1)
        NSColor.white.withAlphaComponent(0.45).setStroke()
        let lente = NSBezierPath(ovalIn: NSRect(x: c.x - 5.5, y: c.y - 5.5, width: 11, height: 11))
        lente.lineWidth = 1.6
        lente.stroke()
        let cabo = NSBezierPath()
        cabo.move(to: NSPoint(x: c.x + 4, y: c.y + 4))
        cabo.line(to: NSPoint(x: c.x + 8, y: c.y + 8))
        cabo.lineWidth = 1.6
        cabo.lineCapStyle = .round
        cabo.stroke()
        // teclas
        let lado: CGFloat = 22
        let y = card.midY - lado / 2
        let direita = NSRect(x: card.maxX - 12 - lado, y: y, width: lado, height: lado)
        let esquerda = NSRect(x: direita.minX - 6 - lado, y: y, width: lado, height: lado)
        for (texto, r) in [("↵", esquerda), ("↑", direita)] {
            let tecla = NSBezierPath(roundedRect: r.insetBy(dx: 0.5, dy: 0.5), xRadius: 6, yRadius: 6)
            NSColor.white.withAlphaComponent(0.05).setFill()
            tecla.fill()
            NSColor.white.withAlphaComponent(0.1).setStroke()
            tecla.lineWidth = 1
            tecla.stroke()
            ilhaTexto(texto, in: r.offsetBy(dx: 0, dy: 3), size: 11.5, weight: .semibold,
                      color: NSColor.white.withAlphaComponent(0.65), alignment: .center)
        }
    }

    private func rotuloSecaoA(_ texto: String, contagem: String, em stage: NSRect) {
        ilhaTexto(texto, in: NSRect(x: stage.minX + 4, y: stage.minY, width: 240, height: 17),
                  size: 11.5, weight: .semibold, color: NSColor.white.withAlphaComponent(0.58))
        ilhaTexto(contagem, in: NSRect(x: stage.maxX - 64, y: stage.minY + 1, width: 60, height: 16),
                  size: 11, weight: .semibold, color: islandTheme.accent, alignment: .right, mono: true)
    }

    private func drawNotificationsA(in stage: NSRect) {
        let tema = islandTheme
        rotuloSecaoA("Notificações", contagem: "\(notificacoesVisiveis.count)", em: stage)
        if notificacoesVisiveis.isEmpty {
            let vazio = NSRect(x: stage.minX, y: stage.minY + 28, width: stage.width, height: 58)
            fillCardA(vazio, raio: 12)
            ilhaTexto("Tudo limpo por aqui", in: NSRect(x: vazio.minX, y: vazio.midY - 9, width: vazio.width, height: 18),
                      size: 13, weight: .medium, color: NSColor.white.withAlphaComponent(0.5), alignment: .center)
            return
        }
        var y = stage.minY + 26
        let alto: CGFloat = 50
        let passo: CGFloat = 56
        let cabem = max(1, Int((stage.maxY - y + (passo - alto)) / passo))
        for n in notificacoesVisiveis.prefix(cabem) {
            if !n.botoesDecisao.isEmpty {
                let card = NSRect(x: stage.minX, y: y, width: stage.width, height: altoDecisao(n))
                fillCardA(card, raio: 12)
                desenharCardDeDecisao(n, em: card)
                registrarCardDeNotificacao(card, n)
                y += card.height + (passo - alto)
                continue
            }
            let card = NSRect(x: stage.minX, y: y, width: stage.width, height: alto)
            fillCardA(card, raio: 12)
            let icone = NSRect(x: card.minX + 12, y: card.midY - 14, width: 28, height: 28)
            let forma = NSBezierPath(roundedRect: icone, xRadius: 9, yRadius: 9)
            if n.kind == "chat" {
                tema.accent.setFill()
                forma.fill()
                tema.ink.setFill()
                NSBezierPath(roundedRect: icone.insetBy(dx: 8, dy: 9.5), xRadius: 2.5, yRadius: 2.5).fill()
            } else {
                NSColor.white.withAlphaComponent(0.06).setFill()
                forma.fill()
                tema.cardBorder.setStroke()
                forma.lineWidth = 1
                forma.stroke()
                desenharEstrelaA(in: icone.insetBy(dx: 8, dy: 8), cor: tema.accent)
            }
            let tx = icone.maxX + 12
            let meta: CGFloat = 50
            let tw = max(100, card.maxX - tx - meta - 8)
            ilhaTexto(n.title, in: NSRect(x: tx, y: card.minY + 9, width: tw, height: 17), size: 13, weight: .semibold, color: .white)
            ilhaTexto(n.subtitle, in: NSRect(x: tx, y: card.minY + 27, width: tw, height: 15), size: 11,
                      color: NSColor.white.withAlphaComponent(0.55))
            if n.botoesDecisao.isEmpty { ilhaTexto(relativeTime(n.createdAt), in: NSRect(x: card.maxX - meta - 10, y: card.minY + 10, width: meta, height: 14),
                      size: 10, weight: .medium, color: NSColor.white.withAlphaComponent(0.45), alignment: .right, mono: true) }
            registrarCardDeNotificacao(card, n)
            y += passo
        }
    }

    private func desenharEstrelaA(in r: NSRect, cor: NSColor) {
        let c = NSPoint(x: r.midX, y: r.midY)
        let a = r.width / 2, b = a * 0.3
        let p = NSBezierPath()
        p.move(to: NSPoint(x: c.x, y: c.y - a))
        p.line(to: NSPoint(x: c.x + b, y: c.y - b))
        p.line(to: NSPoint(x: c.x + a, y: c.y))
        p.line(to: NSPoint(x: c.x + b, y: c.y + b))
        p.line(to: NSPoint(x: c.x, y: c.y + a))
        p.line(to: NSPoint(x: c.x - b, y: c.y + b))
        p.line(to: NSPoint(x: c.x - a, y: c.y))
        p.line(to: NSPoint(x: c.x - b, y: c.y - b))
        p.close()
        cor.setFill()
        p.fill()
    }

    /// Player de notícias no modelo A: mesma lógica do Cyberpunk (os cliques
    /// usam os mesmos retangulos), botoes redondos e o acento do tema.
    private func drawPlayerA(in stage: NSRect) {
        let tema = islandTheme
        let p = noticiasPlayer
        rotuloSecaoA("Notícias", contagem: "\(p.indice + 1)/\(p.faixas.count)", em: stage)
        let card = NSRect(x: stage.minX, y: stage.minY + 26, width: stage.width, height: 58)
        fillCardA(card)
        var x = card.minX + 14
        for acao in ["anterior", "alternar", "proxima"] {
            let lado: CGFloat = acao == "alternar" ? 32 : 28
            let r = NSRect(x: x, y: card.midY - lado / 2, width: lado, height: lado)
            playerButtonRects.append((r, acao))
            let bola = NSBezierPath(ovalIn: r)
            let ink: NSColor
            if acao == "alternar" {
                tema.accent.setFill()
                bola.fill()
                ink = tema.ink
            } else {
                NSColor.white.withAlphaComponent(0.05).setFill()
                bola.fill()
                NSColor.white.withAlphaComponent(0.1).setStroke()
                bola.lineWidth = 1
                bola.stroke()
                ink = NSColor.white.withAlphaComponent(0.85)
            }
            ilhaDesenharTransporte(acao, tocando: p.tocando, in: r, ink: ink)
            x += lado + 8
        }
        let tx = x + 4
        let tw = max(80, card.maxX - tx - 14)
        if let f = p.atual {
            ilhaTexto(f.titulo, in: NSRect(x: tx, y: card.minY + 11, width: tw, height: 18), size: 13, weight: .semibold, color: .white)
            ilhaTexto(f.categoria.uppercased(), in: NSRect(x: tx, y: card.minY + 31, width: tw, height: 14),
                      size: 9.5, weight: .semibold, color: tema.accent, mono: true)
        }
        let alturaLinha: CGFloat = 24
        let topo = card.maxY + 10
        let linhas = max(1, Int((stage.maxY - topo) / alturaLinha))
        let antes = linhas >= 5 ? 2 : (linhas - 1) / 2
        let inicio = max(0, min(p.indice - antes, p.faixas.count - linhas))
        for (k, f) in p.faixas.enumerated().dropFirst(inicio).prefix(linhas) {
            let row = NSRect(x: stage.minX, y: topo + CGFloat(k - inicio) * alturaLinha, width: stage.width, height: alturaLinha - 2)
            playerRowRects.append((row, k + 1))
            let atual = k == p.indice
            if atual {
                tema.accentSoft.setFill()
                NSBezierPath(roundedRect: row, xRadius: 8, yRadius: 8).fill()
            }
            ilhaTexto("\(k + 1). \(f.titulo)", in: NSRect(x: row.minX + 10, y: row.minY + 3, width: row.width - 20, height: 16),
                      size: 12, weight: atual ? .semibold : .regular,
                      color: atual ? tema.accent : NSColor.white.withAlphaComponent(p.ouvidas.contains(f.caminho) ? 0.38 : 0.72))
        }
    }

    /// Resposta (ou "pensando") de um prompt digitado.
    private func drawVoiceStageA(in stage: NSRect, title: String, body: String) {
        let tema = islandTheme
        let card = NSRect(x: stage.minX, y: stage.minY, width: stage.width, height: min(stage.height, 220))
        fillCardA(card)
        let pulso: CGFloat = activity == .answering ? 1 : 0.55 + 0.45 * LiveMotion.wave(1.2)
        let ponto = NSRect(x: card.minX + 18, y: card.minY + 20, width: 8, height: 8)
        tema.accent.withAlphaComponent(0.3 * pulso).setFill()
        NSBezierPath(ovalIn: ponto.insetBy(dx: -3, dy: -3)).fill()
        tema.accent.withAlphaComponent(pulso).setFill()
        NSBezierPath(ovalIn: ponto).fill()
        ilhaTexto(title, in: NSRect(x: card.minX + 34, y: card.minY + 15, width: card.width - 70, height: 18),
                  size: 12.5, weight: .semibold, color: NSColor.white.withAlphaComponent(0.88))
        if activity == .answering {
            let x = NSRect(x: card.maxX - 32, y: card.minY + 14, width: 16, height: 16)
            fecharRespostaRect = x.insetBy(dx: -6, dy: -6)
            let traco = NSBezierPath()
            traco.lineWidth = 1.6
            traco.lineCapStyle = .round
            traco.move(to: NSPoint(x: x.minX + 3.5, y: x.minY + 3.5))
            traco.line(to: NSPoint(x: x.maxX - 3.5, y: x.maxY - 3.5))
            traco.move(to: NSPoint(x: x.maxX - 3.5, y: x.minY + 3.5))
            traco.line(to: NSPoint(x: x.minX + 3.5, y: x.maxY - 3.5))
            NSColor.white.withAlphaComponent(0.5).setStroke()
            traco.stroke()
        }
        let corpo = NSRect(x: card.minX + 18, y: card.minY + 44, width: card.width - 36, height: card.height - 56)
        if body.isEmpty && activity == .thinking {
            drawPensandoA(em: NSRect(x: corpo.minX, y: corpo.minY + 4, width: corpo.width, height: 30))
        } else {
            drawWrapped(body, in: corpo, size: 14.5, weight: .regular, color: NSColor.white.withAlphaComponent(0.9))
        }
    }

    /// "Pensando": Minimal = duas barras com brilho correndo (shimmer, sem
    /// piscar); Zen = sonar + osciloscopio.
    private func drawPensandoA(em r: NSRect) {
        let tema = islandTheme
        let now = CACurrentMediaTime()
        if tema.isZen {
            let centro = NSRect(x: r.minX + 2, y: r.minY + 1, width: 26, height: 26)
            let p = CGFloat(now.truncatingRemainder(dividingBy: 2.2) / 2.2)
            let s = 0.85 + 0.9 * (1 - pow(1 - p, 2.2))
            let anel = NSRect(x: centro.midX - 13 * s, y: centro.midY - 13 * s, width: 26 * s, height: 26 * s)
            tema.accent.withAlphaComponent(0.7 * (1 - p)).setStroke()
            let sonar = NSBezierPath(ovalIn: anel)
            sonar.lineWidth = 1
            sonar.stroke()
            let nucleo = NSRect(x: centro.midX - 6, y: centro.midY - 6, width: 12, height: 12)
            tema.accent.withAlphaComponent(0.35).setFill()
            NSBezierPath(ovalIn: nucleo.insetBy(dx: -4, dy: -4)).fill()
            tema.accent.setFill()
            NSBezierPath(ovalIn: nucleo).fill()
            ilhaDesenharOnda(in: NSRect(x: centro.maxX + 14, y: centro.midY - 11, width: min(160, r.width - 50), height: 22),
                             tema: tema, ativo: true, now: now)
        } else {
            for (k, fracao) in [(0, 0.75), (1, 0.5)] as [(Int, CGFloat)] {
                let barra = NSRect(x: r.minX, y: r.minY + CGFloat(k) * 18, width: r.width * fracao, height: 10)
                let forma = NSBezierPath(roundedRect: barra, xRadius: 5, yRadius: 5)
                NSColor.white.withAlphaComponent(0.06).setFill()
                forma.fill()
                let fase = CGFloat(((now + Double(k) * 0.25).truncatingRemainder(dividingBy: 1.4)) / 1.4)
                let cx = barra.minX + barra.width * (1.8 - 2.6 * fase)
                let banda = barra.width * 0.6
                NSGraphicsContext.saveGraphicsState()
                forma.addClip()
                NSGradient(colorsAndLocations:
                    (NSColor.white.withAlphaComponent(0), 0),
                    (NSColor.white.withAlphaComponent(0.32), 0.5),
                    (NSColor.white.withAlphaComponent(0), 1))?
                    .draw(in: NSRect(x: cx - banda / 2, y: barra.minY, width: banda, height: barra.height), angle: 0)
                NSGraphicsContext.restoreGraphicsState()
            }
        }
    }

    /// A barra de musica acoplada (o "modelo A"): capa, faixa + fonte, artista,
    /// anterior | play/pause | proxima e o progresso com os tempos.
    private func drawDockA(_ card: NSRect, _ m: MusicaAgora) {
        let tema = islandTheme
        let forma = NSBezierPath(roundedRect: card.insetBy(dx: 0.5, dy: 0.5), xRadius: tema.cardRadius, yRadius: tema.cardRadius)
        if tema.isZen {
            NSGradient(starting: tema.accent.withAlphaComponent(0.09), ending: tema.accent2.withAlphaComponent(0.06))?
                .draw(in: forma, angle: -35)
            tema.accent.withAlphaComponent(0.28).setStroke()
        } else {
            NSColor.white.withAlphaComponent(0.08).setFill()
            forma.fill()
            NSColor.white.withAlphaComponent(0.12).setStroke()
        }
        forma.lineWidth = 1
        forma.stroke()

        let capa = NSRect(x: card.minX + 12, y: card.minY + 12, width: 42, height: 42)
        ilhaDesenharCapa(m, in: capa, raio: 9, tema: tema)

        var textoFim = card.maxX - 12
        if m.controlavel {
            let grande: CGFloat = 32
            let pequeno: CGFloat = 28
            var x = card.maxX - 12 - pequeno * 2 - grande - 8
            textoFim = x - 10
            for acao in ["anterior", "alternar", "proxima"] {
                let lado = acao == "alternar" ? grande : pequeno
                let r = NSRect(x: x, y: capa.midY - lado / 2, width: lado, height: lado)
                desenharBotaoMusicaA(acao, em: r, cheio: acao == "alternar", tocando: m.tocando)
                x += lado + 4
            }
        }
        let tx = capa.maxX + 12
        let tw = max(60, textoFim - tx)
        // Titulo + a fonte num chip logo depois dele (o chip cede se nao couber).
        let chipTexto = m.fonte
        let chipW = chipTexto.isEmpty ? 0 : ilhaLargura(chipTexto, size: 9.5, weight: .medium) + 12
        let tituloW = min(ilhaLargura(m.titulo, size: 13, weight: .semibold) + 2, tw - (chipW > 0 ? chipW + 6 : 0))
        ilhaTexto(m.titulo, in: NSRect(x: tx, y: capa.minY + 3, width: max(40, tituloW), height: 18),
                  size: 13, weight: .semibold, color: .white)
        if chipW > 0 && tituloW >= 40 {
            let chip = NSRect(x: tx + max(40, tituloW) + 6, y: capa.minY + 5, width: chipW, height: 15)
            NSColor.white.withAlphaComponent(0.08).setFill()
            NSBezierPath(roundedRect: chip, xRadius: 7.5, yRadius: 7.5).fill()
            ilhaTexto(chipTexto, in: chip.offsetBy(dx: 0, dy: 1), size: 9.5, weight: .medium,
                      color: NSColor.white.withAlphaComponent(0.55), alignment: .center)
        }
        ilhaTexto(m.subtitulo, in: NSRect(x: tx, y: capa.minY + 23, width: tw, height: 15), size: 11,
                  color: NSColor.white.withAlphaComponent(0.5))

        // progresso
        let y = card.minY + 66
        if m.duracao > 0 && !m.aoVivo {
            let pos = m.posicaoAgora()
            ilhaTexto(ilhaTempo(pos), in: NSRect(x: card.minX + 12, y: y - 1, width: 40, height: 13),
                      size: 9.5, color: NSColor.white.withAlphaComponent(0.45), mono: true)
            ilhaTexto(ilhaTempo(m.duracao), in: NSRect(x: card.maxX - 52, y: y - 1, width: 40, height: 13),
                      size: 9.5, color: NSColor.white.withAlphaComponent(0.4), alignment: .right, mono: true)
            ilhaDesenharProgresso(in: NSRect(x: card.minX + 54, y: y + 4, width: card.width - 108, height: 4),
                                  progresso: m.progresso(), tema: tema)
        } else {
            ilhaTexto("ao vivo", in: NSRect(x: card.minX + 12, y: y - 1, width: 50, height: 13),
                      size: 9.5, weight: .medium, color: tema.accent, mono: true)
            ilhaDesenharProgresso(in: NSRect(x: card.minX + 62, y: y + 4, width: card.width - 74, height: 4),
                                  progresso: 0, tema: tema)
        }
    }
}

// MARK: - Controller

final class NotchController {
    private let panel: NSPanel
    private let container: NSView
    private let islandView: NeoIslandView

    /// Prompt DIGITADO na ilha, para o agente completo. A ilha nao captura mais
    /// audio: o microfone dela virou o botao de ligar o Modo Live, que e quem tem
    /// a sessao de voz (e a tolerancia a erro de ASR no neo-core).
    var onPrompt: ((String) -> Void)?
    /// Stop das asas do Modo Live (encerra a sessao, venha ela do chip nativo
    /// ou do overlay dentro da janela).
    var onLiveStop: (() -> Void)?

    private var state: IslandState = .idle
    private var hoverTimer: Timer?

    /// A saudacao (GreetController) esta por cima da ilha: o hover dela fica
    /// suspenso, senao a ilha abriria o peek por baixo do texto.
    var saudacaoNaTela: () -> Bool = { false }
    private var saudacaoAntes = false
    /// A saudacao fechou com o ponteiro em cima (clique no x ou no Ouvir): a ilha
    /// so volta a abrir pelo hover depois que ele sair (27/11: ela expandia sozinha).
    private var esperaSair = false

    /// A faixa do topo onde a saudacao estava (a mais larga tem ~440 pt).
    private func zonaDaSaudacao(on screen: NSScreen) -> NSRect {
        NSRect(x: screen.frame.midX - 250, y: screen.frame.maxY - 70, width: 500, height: 70)
    }
    /// De onde a saudacao nasce e para onde ela volta.
    var quadro: NSRect { panel.frame }
    var escondidaPorTelaCheia: Bool { hiddenForFullscreen }
    /// Live ligado, ilha aberta pelo mouse ou turno digitado em voo: a saudacao espera.
    var ocupadaParaSaudacao: Bool {
        !liveSources.isEmpty || state == .peek || state == .expanded || islandView.activity == .thinking
    }
    private var hoverBeganAt: TimeInterval?
    private var stableBeganAt: TimeInterval?
    private var lastPointer: NSPoint?

    /// Ilha recolhida porque tem alguem em tela cheia (ver FullscreenProbe).
    private var hiddenForFullscreen = false
    private var lastFullscreenPoll: TimeInterval = 0

    /// Quem esta pedindo a pilula de Modo Live: "native" (sessao do chip) e/ou
    /// "app" (overlay dentro da janela). Ela so se recolhe quando os DOIS soltam,
    /// senao fechar uma sessao apagaria os controles da outra.
    private var liveSources: Set<String> = []

    private let idleSize = NSSize(width: 138, height: 30)
    private let expandedSize = NSSize(width: 560, height: 538)
    /// Peek com notícia: a faixa da notch + uma linha (titulo e "3/13") logo
    /// abaixo da camera, um pouco mais larga que a pilula de cada lado.
    private let peekMargem: CGFloat = 22
    private let peekLinha: CGFloat = 30
    private let movementTolerance: CGFloat = 8
    private let peekIntentDelay: TimeInterval = 0.14
    private let expandIntentDelay: TimeInterval = 0.72
    /// Varrer a lista de janelas custa caro pros 40 Hz do `tick`, e entrar/sair
    /// de tela cheia nao e algo que precise de resposta em milissegundos.
    private let fullscreenPollInterval: TimeInterval = 0.4
    /// Quanto cada asa avanca para fora do recorte. 62 pt cabem icone + medidor
    /// sem invadir a area onde a barra de menu costuma ter conteudo.
    private let liveWingWidth: CGFloat = 62
    /// Asa da pilula do player: a direita leva DOIS alvos de clique (22 pt cada),
    /// entao ela e um pouco mais larga que a do Live.
    private let playerWingWidth: CGFloat = 66
    /// Pausado, a pilula do player fica este tempo com o play a mao; depois
    /// recolhe para tras da camera (o hover continua mostrando o player).
    private let playerPausaVisivel: TimeInterval = 60
    /// Quinas de baixo (o topo encosta na tela): as pilulas copiam a curva do
    /// recorte, e o raio cresce com a ilha -- a mesma peca, so maior.
    private let liveCornerRadius: CGFloat = 11
    private let peekCornerRadius: CGFloat = 16
    private let expandedCornerRadius: CGFloat = 22
    /// Crescer: mola (passa um pouco do ponto e volta). Encolher: sem mola.
    private let cresceDuracao: Double = 0.34
    private let encolheDuracao: Double = 0.24
    private let cresceCurva = CAMediaTimingFunction(controlPoints: 0.34, 1.32, 0.64, 1)
    private let encolheCurva = CAMediaTimingFunction(controlPoints: 0.4, 0, 0.2, 1)
    /// Ultimo instante em que o player estava tocando (conta a pausa acima).
    private var playerTocouEm: TimeInterval = 0
    /// Idem para a musica do navegador (modelo A).
    private var musicaTocouEm: TimeInterval = 0
    /// Peek de musica (modelo A): capa, titulo, controles e progresso abaixo da
    /// camera. Um pouco mais largo que a pilula, com largura minima para o texto.
    private let musicaPeekMargem: CGFloat = 56
    private let musicaPeekLargura: CGFloat = 440
    private let musicaPeekLinha: CGFloat = 62

    /// Abertura da moldura: a do tema (Cyberpunk = a mola de sempre).
    private var duracaoCrescer: Double { islandTheme.modeloA ? islandTheme.growDuration : cresceDuracao }
    private var curvaCrescer: CAMediaTimingFunction { islandTheme.modeloA ? islandTheme.growCurve : cresceCurva }

    init(screen: NSScreen) {
        let startFrame = Self.frame(for: idleSize, on: screen)
        panel = NeoInputPanel(
            contentRect: startFrame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )

        // Sem vidro e sem contorno: a ilha e o preto do recorte crescendo, e um
        // contorno vermelho desenhava a "emenda" entre ela e a notch de verdade.
        container = NSView(frame: NSRect(origin: .zero, size: idleSize))
        container.wantsLayer = true
        container.layer?.masksToBounds = true
        container.layer?.cornerRadius = liveCornerRadius
        container.layer?.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]

        islandView = NeoIslandView(frame: container.bounds)
        islandView.autoresizingMask = [.width, .height]
        container.addSubview(islandView)

        panel.contentView = container
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.ignoresMouseEvents = false
        panel.setFrame(startFrame, display: true)
        panel.orderFrontRegardless()

        wireIsland()
        noticiasPlayer.onChange = { [weak self] in
            self?.islandView.needsDisplay = true
        }
        musica.onChange = { [weak self] in
            self?.islandView.needsDisplay = true
        }
    }

    /// Tema novo (IPC `island_theme`): fonte e layout da ilha, quinas e o
    /// tamanho do estado atual (peek e pilula dependem do tema: a musica so
    /// existe no modelo A).
    func aplicarTema() {
        islandView.aplicarTema()
        guard let screen = activeScreen() else { return }
        if state == .live {
            applyCorners(for: .live)
            return
        }
        var alvo = state
        if alvo == .player && !playerPillWanted(now: CACurrentMediaTime()) { alvo = .idle }
        apply(alvo, on: screen, animated: false)
    }

    private func wireIsland() {
        islandView.onSubmitPrompt = { [weak self] text in
            guard let self else { return }
            self.islandView.errorText = nil
            self.islandView.caption = ""
            self.islandView.activity = .thinking
            self.onPrompt?(text)
        }
        islandView.onMicTapped = {
            // O mic da ilha LIGA o Modo Live -- nao dita mais um prompt avulso.
            // Quem decide ONDE o Live abre (modal na janela ou chip nativo) e o
            // Rust, pela mesma regra da wake word; ver `live_request` no
            // notch_host.rs. A ilha nao se recolhe aqui: quem a substitui pelas
            // asas e o `setLive` que volta pelo IPC.
            emitEvent(["type": "live_request"])
        }
        islandView.onLiveStop = { [weak self] in
            self?.onLiveStop?()
        }
        islandView.onNotificationTapped = { id, action in
            if let action {
                emitEvent(["type": "notification_action", "notification_id": id, "action_type": action])
            } else {
                emitEvent(["type": "notification_dismiss", "notification_id": id])
            }
        }
    }

    /// Interrupcao por voz ("pare") na superficie da ILHA: cancela o turno que
    /// um prompt DIGITADO deixou em voo. Devolve false quando nao havia nada a
    /// parar (ai quem trata e a sessao Live).
    func interruptTurn() -> Bool {
        var acted = false
        if islandView.activity == .thinking {
            emitEvent(["type": "live_abort"]) // cancels the in-flight agent turn
            islandView.activity = .none
            acted = true
        }
        return acted
    }

    // ------------------------------------------------------------- Modo Live
    /// Liga/desliga a pilula de Modo Live. Duas fontes acendem a MESMA pilula --
    /// a sessao nativa do chip e o Modo Live aberto dentro da janela -- porque o
    /// usuario ve uma notch so.
    func setLive(_ on: Bool, source: String, state liveState: String? = nil) {
        if let liveState, !liveState.isEmpty, liveState != "idle" {
            islandView.liveVoiceState = liveState
        }
        let wasLive = !liveSources.isEmpty
        if on { liveSources.insert(source) } else { liveSources.remove(source) }
        let isLive = !liveSources.isEmpty
        guard wasLive != isLive, let screen = activeScreen() else { return }
        if isLive {
            enterLive(on: screen)
        } else {
            exitLive(on: screen)
        }
    }

    /// Alguma fonte de Modo Live acesa (chip nativo ou overlay do app)?
    var isLive: Bool { !liveSources.isEmpty }

    /// Nivel do microfone da sessao Live, para o medidor da asa esquerda.
    func setLiveLevel(_ level: CGFloat) {
        islandView.liveLevel = level
    }

    /// A pilula NASCE do tamanho do recorte -- invisivel, escondida atras da
    /// camera -- e so entao estica para os lados. E isso que da a leitura de "a
    /// notch cresceu", em vez de "uma janelinha apareceu no topo da tela".
    private func enterLive(on screen: NSScreen) {
        resetIntent()
        let geometry = liveGeometry(on: screen)
        // So a ociosa (escondida atras da camera) nasce do miolo. Vindo da pilula
        // do player, do peek ou da expandida, a moldura vai direto para a do Live:
        // voltar ao miolo antes daria um tranco visivel.
        let doMiolo = state == .idle
        state = .live
        islandView.pillHover = nil
        islandView.islandState = .live
        islandView.activity = .none
        islandView.caption = ""
        islandView.errorText = nil
        islandView.notchCoreWidth = geometry.core.width
        islandView.liveHover = false
        islandView.beginLiveReveal()
        applyCorners(for: .live, duracao: doMiolo ? nil : LiveMotion.enterDuration)
        if doMiolo {
            panel.setFrame(Self.frame(for: geometry.core, on: screen), display: true)
        }
        panel.orderFrontRegardless()
        NSAnimationContext.runAnimationGroup { context in
            context.duration = LiveMotion.enterDuration
            // Passa um pouco do ponto e volta: e a mola que faz a abertura
            // parecer material, e nao um corte de tamanho. (Minimal: sem quique.)
            context.timingFunction = islandTheme.liveCurve
            panel.animator().setFrame(Self.frame(for: geometry.full, on: screen), display: true)
        }
    }

    /// Recolhe pela mesma porta: o conteudo apaga primeiro, a moldura encolhe ate
    /// o recorte e so entao a ilha volta a ser a pilula ociosa.
    private func exitLive(on screen: NSScreen) {
        islandView.endLiveReveal()
        islandView.liveHover = false
        let core = liveGeometry(on: screen).core
        NSAnimationContext.runAnimationGroup({ context in
            context.duration = LiveMotion.exitDuration
            context.timingFunction = CAMediaTimingFunction(controlPoints: 0.4, 0, 0.9, 0.4)
            panel.animator().setFrame(Self.frame(for: core, on: screen), display: true)
        }, completionHandler: { [weak self] in
            guard let self, self.liveSources.isEmpty else { return }  // reabriu no meio
            let tela = self.activeScreen() ?? screen
            // A moldura ja esta no miolo: se a notícia segue tocando, a pilula do
            // player nasce dali; senao, volta a pilula ociosa.
            if self.playerPillWanted(now: CACurrentMediaTime()) {
                self.apply(.player, on: tela, animated: true)
            } else {
                self.apply(.idle, on: tela, animated: false)
            }
        })
    }

    /// (miolo, pilula inteira) do Modo Live nesta tela. O miolo tem a largura
    /// EXATA do recorte, e por isso e o quadro zero da animacao.
    private func liveGeometry(on screen: NSScreen) -> (core: NSSize, full: NSSize) {
        pillGeometry(on: screen, wing: liveWingWidth)
    }

    private func pillGeometry(on screen: NSScreen, wing: CGFloat) -> (core: NSSize, full: NSSize) {
        if let notch = NotchGeometry.size(on: screen) {
            let height = max(idleSize.height, notch.height)
            return (NSSize(width: notch.width, height: height),
                    NSSize(width: notch.width + wing * 2, height: height))
        }
        // Sem notch nao ha o que abracar: a pilula nasce de um ponto no centro e
        // as duas asas ficam lado a lado, com uma folga no meio.
        let height = idleSize.height + 2
        let gap: CGFloat = 26
        return (NSSize(width: gap, height: height),
                NSSize(width: gap + wing * 2, height: height))
    }

    // ------------------------------------------------------ player de notícias
    /// A pilula do player deve estar aberta? Tocando, sim; pausado, so por
    /// `playerPausaVisivel` depois da ultima vez que tocou. Fim da fila (nada em
    /// andamento) ou "parar" recolhem na hora.
    private func playerPillWanted(now: TimeInterval) -> Bool {
        let p = noticiasPlayer
        if p.carregado, p.emAndamento {
            if p.tocando {
                playerTocouEm = now
                return true
            }
            if now - playerTocouEm < playerPausaVisivel { return true }
        }
        // Modelo A: a musica do navegador tambem acende a pilula (capa + onda),
        // com a mesma regra da pausa.
        guard islandTheme.modeloA, let m = musica.atual else { return false }
        if m.tocando {
            musicaTocouEm = now
            return true
        }
        return now - musicaTocouEm < playerPausaVisivel
    }

    /// Hover dos botoes da faixa (pilula, peek e expandida), do mesmo jeito que o
    /// do stop do Live.
    private func updatePlayerHover(pointer: NSPoint) {
        let frame = panel.frame
        let local = NSPoint(x: pointer.x - frame.minX, y: frame.maxY - pointer.y)
        islandView.pillHover = islandView.pillAction(at: local)
    }

    /// O recorte da camera nesta tela, em coordenadas de tela. Na pilula do
    /// player e SO ali que o hover abre o player inteiro: nas asas o ponteiro
    /// esta indo para um botao, e expandir derrubaria o botao debaixo dele.
    private func playerCoreZone(on screen: NSScreen) -> NSRect {
        let core = pillGeometry(on: screen, wing: playerWingWidth).core
        let frame = screen.frame
        return NSRect(x: frame.midX - core.width / 2, y: frame.maxY - core.height,
                      width: core.width, height: core.height)
    }

    /// Para onde a ilha volta quando o ponteiro sai: a pilula do player, se a
    /// notícia segue tocando, ou a ociosa.
    private func restore(on screen: NSScreen) {
        apply(playerPillWanted(now: CACurrentMediaTime()) ? .player : .idle, on: screen, animated: true)
    }

    /// Hover do stop sem tracking area: a view e flipped, entao o y local conta do
    /// topo do painel para baixo.
    private func updateLiveHover(pointer: NSPoint) {
        let frame = panel.frame
        let local = NSPoint(x: pointer.x - frame.minX, y: frame.maxY - pointer.y)
        islandView.liveHover = islandView.isOverLiveStop(local)
    }

    // ----------------------------------------------------------------- IPC
    func addNotification(_ n: NotchNotification) {
        islandView.addNotification(n)
    }

    func setCrewNotifications(_ list: [NotchNotification]) {
        islandView.setCrewNotifications(list)
    }

    /// Resposta de um prompt digitado: a ilha MOSTRA, quem fala e o Modo Live.
    func agentComplete(text: String) {
        islandView.caption = text
        islandView.activity = .answering
    }

    func agentError(_ message: String) {
        islandView.errorText = message
        islandView.activity = .none
    }

    func start() {
        apply(.idle, on: activeScreen() ?? NSScreen.main, animated: false)
        hoverTimer = Timer.scheduledTimer(withTimeInterval: 0.025, repeats: true) { [weak self] _ in
            self?.tick()
        }
        RunLoop.main.add(hoverTimer!, forMode: .common)
    }

    private func tick() {
        let pointer = NSEvent.mouseLocation
        guard let screen = activeScreen(at: pointer) else { return }
        let now = CACurrentMediaTime()

        // Keep the island open while a voice/agent turn is alive even if the
        // pointer drifts away.
        // O Modo Live segura a ilha aberta: as asas sao o unico jeito de ver que o
        // mic esta ligado e de desliga-lo. O turno digitado tambem segura, senao a
        // resposta some do meio da tela.
        let busy = islandView.activity == .thinking || !liveSources.isEmpty
        // Antes das saídas cedo: e aqui que `playerTocouEm` anda, inclusive com a
        // ilha recolhida (tela cheia) ou no Live.
        let querPlayer = playerPillWanted(now: now)

        if now - lastFullscreenPoll >= fullscreenPollInterval {
            lastFullscreenPoll = now
            updateFullscreenHiding(on: screen, busy: busy)
        }
        // Recolhida: nada de hover/expandir. O turno em voo continua vivo (o
        // audio nao para), so a apresentacao e que sai da frente.
        if hiddenForFullscreen { return }
        // O mesmo tick observa o início de reprodução e as transições que
        // precisam reativar o timer de desenho da ilha.
        defer { islandView.startPulseIfNeeded() }
        if saudacaoNaTela() {
            saudacaoAntes = true
            resetIntent()
            return
        }
        if saudacaoAntes {
            saudacaoAntes = false
            esperaSair = zonaDaSaudacao(on: screen).contains(pointer)
        }

        // Modo Live: a pilula E o controle. Se ela expandisse por hover, o caminho
        // do mouse ate o stop derrubaria o proprio botao debaixo do cursor.
        if state == .live {
            updateLiveHover(pointer: pointer)
            return
        }

        if esperaSair {
            if zonaDaSaudacao(on: screen).contains(pointer) {
                resetIntent()
                // Sem hover, mas a pilula do player (o Ouvir acabou de tocar) ainda entra e sai.
                if state == .idle && querPlayer {
                    apply(.player, on: screen, animated: true)
                } else if state == .player && !querPlayer {
                    apply(.idle, on: screen, animated: true)
                } else if state == .player {
                    updatePlayerHover(pointer: pointer)
                }
                return
            }
            esperaSair = false
        }

        // Pilula do player: os botoes nas asas, o hover no recorte abre o player
        // inteiro (peek -> expandida), e ela recolhe quando a notícia para.
        if state == .player {
            if !querPlayer {
                apply(.idle, on: screen, animated: true)
                return
            }
            updatePlayerHover(pointer: pointer)
            if playerCoreZone(on: screen).contains(pointer) {
                updateIntent(pointer: pointer, now: now, on: screen)
            } else {
                resetIntent()
            }
            return
        }
        if state == .idle && querPlayer {
            apply(.player, on: screen, animated: true)
            return
        }
        // Peek e expandida tambem tem a faixa (com os botoes do player).
        if state == .peek || state == .expanded {
            updatePlayerHover(pointer: pointer)
        }

        let interactiveFrame = panel.frame.insetBy(dx: state == .idle ? 8 : 14, dy: state == .idle ? 8 : 12)
        let isOverIsland = interactiveFrame.contains(pointer)
        let isOverNotch = notchZone(on: screen).contains(pointer)

        if isOverIsland || isOverNotch {
            updateIntent(pointer: pointer, now: now, on: screen)
        } else if state != .idle && !busy {
            resetIntent()
            restore(on: screen)
        } else {
            resetIntent()
        }
    }

    private func updateIntent(pointer: NSPoint, now: TimeInterval, on screen: NSScreen) {
        if hoverBeganAt == nil {
            hoverBeganAt = now
            stableBeganAt = now
            lastPointer = pointer
            return
        }
        let moved = distance(from: lastPointer ?? pointer, to: pointer)
        if moved > movementTolerance { stableBeganAt = now }
        lastPointer = pointer

        let stableFor = now - (stableBeganAt ?? now)
        if (state == .idle || state == .player) && stableFor >= peekIntentDelay {
            apply(.peek, on: screen, animated: true)
        }
        if state != .expanded && stableFor >= expandIntentDelay {
            apply(.expanded, on: screen, animated: true)
        }
    }

    /// Some/volta conforme alguem entra ou sai de tela cheia NA TELA DA ILHA
    /// (`activeScreen` segue o ponteiro: video em tela cheia no monitor de fora
    /// nao esconde a ilha no monitor onde voce esta).
    private func updateFullscreenHiding(on screen: NSScreen, busy: Bool) {
        // `busy` segura o recolhimento: se o usuario mandou um prompt e so
        // depois foi pra tela cheia, engolir a ilha sumiria com a resposta.
        // Assim que o turno assenta, o proximo poll recolhe.
        let shouldHide = !busy && FullscreenProbe.isCovering(screen)
        guard shouldHide != hiddenForFullscreen else { return }
        hiddenForFullscreen = shouldHide

        if shouldHide {
            resetIntent()
            // Volta pra pilula ANTES de sair de cena: reaparecer expandida, com
            // o texto de um turno velho, nao faz sentido.
            apply(.idle, on: screen, animated: false)
            islandView.stopPulse()
            panel.orderOut(nil)
        } else {
            // Reposiciona antes de mostrar: enquanto recolhida o `tick` sai
            // cedo, entao o painel ficou parado na tela de onde ela sumiu.
            if liveSources.isEmpty {
                apply(.idle, on: screen, animated: false)
            } else {
                // Voltar como pilula ociosa apagaria o mic e o stop de uma sessao
                // Live que continua correndo: reabre pela mesma animacao.
                enterLive(on: screen)
            }
            panel.orderFrontRegardless()
        }
    }

    private func resetIntent() {
        hoverBeganAt = nil
        stableBeganAt = nil
        lastPointer = nil
    }

    private func distance(from a: NSPoint, to b: NSPoint) -> CGFloat {
        let dx = a.x - b.x
        let dy = a.y - b.y
        return sqrt(dx * dx + dy * dy)
    }

    /// Ordem de tamanho dos estados. Subir = crescer (o conteudo novo e revelado
    /// pela moldura e entra por fade); descer = encolher (o conteudo atual apaga e
    /// e cortado pela moldura, e o estado desenhado so troca no fim).
    private static func nivel(_ s: IslandState) -> Int {
        switch s {
        case .idle: return 0
        case .live, .player: return 1
        case .peek: return 2
        case .expanded: return 3
        }
    }

    /// Tamanho final de cada estado nesta tela. Todos encostam no topo e ficam
    /// centrados no recorte: a ilha so cresce para os lados e para baixo.
    private func tamanho(_ s: IslandState, on screen: NSScreen) -> NSSize {
        let faixa = pillGeometry(on: screen, wing: playerWingWidth).full
        switch s {
        case .idle: return idleSize
        case .live: return liveGeometry(on: screen).full
        case .player: return faixa
        case .peek:
            if islandTheme.modeloA {
                switch midiaDaIlha() {
                case .musica:
                    return NSSize(width: max(faixa.width + musicaPeekMargem * 2, musicaPeekLargura),
                                  height: faixa.height + musicaPeekLinha)
                case .noticias:
                    return NSSize(width: faixa.width + peekMargem * 2, height: faixa.height + peekLinha)
                case .nenhuma:
                    return faixa
                }
            }
            // Sem notícia o peek e so a faixa (a notch esticada para os lados).
            return noticiasPlayer.carregado
                ? NSSize(width: faixa.width + peekMargem * 2, height: faixa.height + peekLinha)
                : faixa
        case .expanded:
            return NSSize(width: max(expandedSize.width, faixa.width), height: expandedSize.height)
        }
    }

    private func raio(_ s: IslandState) -> CGFloat {
        if islandTheme.modeloA {
            switch s {
            case .idle, .live, .player: return islandTheme.pillRadius
            case .peek: return islandTheme.peekRadius
            case .expanded: return islandTheme.expandedRadius
            }
        }
        switch s {
        case .idle, .live, .player: return liveCornerRadius
        case .peek: return peekCornerRadius
        case .expanded: return expandedCornerRadius
        }
    }

    private func apply(_ next: IslandState, on screen: NSScreen?, animated: Bool) {
        guard let screen else { return }
        let desenhado = islandView.islandState
        state = next

        // Voltar para a pilula (ociosa OU a do player) encerra a conversa visivel:
        // a proxima abertura comeca no player/notificacoes, nao na resposta velha.
        // (So a ociosa limpava; com notícia tocando a ilha volta para a do player,
        // e a resposta ficava presa no lugar do player.)
        if next == .idle || next == .player {
            islandView.activity = .none
            islandView.caption = ""
            islandView.errorText = nil
        }

        let size = tamanho(next, on: screen)
        let nextFrame = Self.frame(for: size, on: screen)
        let faixa = pillGeometry(on: screen, wing: playerWingWidth).core
        let configurar: (Bool) -> Void = { [weak self] animado in
            guard let self else { return }
            self.islandView.configurar(next, alvo: size, core: faixa.width, faixa: faixa.height,
                                       asa: self.playerWingWidth, animado: animado)
        }

        if !animated {
            configurar(false)
            applyCorners(for: next)
            panel.setFrame(nextFrame, display: true)
        } else if Self.nivel(next) < Self.nivel(desenhado) {
            // Encolher: o conteudo de agora apaga e a moldura fecha por cima dele;
            // a faixa fica (ou volta para tras da camera, indo para a ociosa).
            islandView.recolher(faixaTambem: next == .idle)
            applyCorners(for: next, duracao: encolheDuracao, curva: encolheCurva)
            NSAnimationContext.runAnimationGroup({ context in
                context.duration = encolheDuracao
                context.timingFunction = encolheCurva
                panel.animator().setFrame(nextFrame, display: true)
            }, completionHandler: { [weak self] in
                // Outra transicao assumiu no meio: ela ja configurou a ilha.
                guard let self, self.state == next else { return }
                configurar(true)
            })
        } else {
            // Crescer: o estado novo ja e desenhado no tamanho FINAL, ancorado no
            // topo-centro; a moldura abrindo e que o revela.
            configurar(true)
            applyCorners(for: next, duracao: duracaoCrescer, curva: curvaCrescer)
            NSAnimationContext.runAnimationGroup { context in
                context.duration = duracaoCrescer
                context.timingFunction = curvaCrescer
                panel.animator().setFrame(nextFrame, display: true)
            }
        }

        if next == .expanded {
            panel.makeKeyAndOrderFront(nil)
        }
    }

    /// Quinas: topo reto (encosta na borda da tela) e as duas de baixo
    /// arredondadas em TODOS os estados -- a ilha e a notch crescendo. O raio
    /// acompanha o tamanho, animado junto com a moldura.
    private func applyCorners(for state: IslandState, duracao: Double? = nil,
                              curva: CAMediaTimingFunction? = nil) {
        guard let layer = container.layer else { return }
        let radius = raio(state)
        if let duracao, layer.cornerRadius != radius {
            let anim = CABasicAnimation(keyPath: "cornerRadius")
            anim.fromValue = layer.presentation()?.cornerRadius ?? layer.cornerRadius
            anim.toValue = radius
            anim.duration = duracao
            anim.timingFunction = curva
            layer.add(anim, forKey: "cornerRadius")
        }
        layer.cornerRadius = radius
        layer.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]
    }

    private func activeScreen(at point: NSPoint = NSEvent.mouseLocation) -> NSScreen? {
        return NSScreen.screens.first(where: { $0.frame.contains(point) }) ?? NSScreen.main
    }

    private func notchZone(on screen: NSScreen) -> NSRect {
        let frame = screen.frame
        return NSRect(x: frame.midX - 150, y: frame.maxY - 34, width: 300, height: 34)
    }

    private static func frame(for size: NSSize, on screen: NSScreen) -> NSRect {
        let screenFrame = screen.frame
        let x = screenFrame.midX - size.width / 2
        let y = screenFrame.maxY - size.height
        return NSRect(x: x, y: y, width: size.width, height: size.height)
    }
}

final class NeoInputPanel: NSPanel {
    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

// MARK: - Live Mode chip

/// The hands-free "Live Mode" chip that drops in just below the macOS notch
/// when the wake word fires. Driven by the webview's Live pipeline (forwarded
/// over IPC) — this is purely the native presentation. Three states:
///   listening → a compact pill with a live waveform + close dot
///   thinking  → "Deixa comigo…" with an indeterminate progress bar
///   speaking  → a card with Neo's spoken answer
final class LiveChipView: NSView {
    var liveState: String = "idle" { didSet { needsDisplay = true } }
    var spoken: String = "" { didSet { needsDisplay = true } }
    var partial: String = "" { didSet { needsDisplay = true } }
    var level: CGFloat = 0 {
        didSet {
            levelHistory.removeFirst()
            levelHistory.append(level)
            needsDisplay = true
        }
    }
    var onClose: (() -> Void)?
    var onAbort: (() -> Void)?

    fileprivate(set) var levelHistory = [CGFloat](repeating: 0, count: 22)
    fileprivate(set) var progressPhase: CGFloat = 0
    /// 0...1 sweep position of the CRT scanline (speaking card only — the
    /// only state tall enough to read it).
    private var scanPhase: CGFloat = 0
    private var timer: Timer?
    fileprivate var closeHitRect: NSRect = .zero
    fileprivate var abortHitRect: NSRect = .zero

    override var isFlipped: Bool { true }

    func startAnimating() {
        if timer != nil { return }
        let t = Timer(timeInterval: 1.0 / 30.0, repeats: true) { [weak self] _ in
            guard let self else { return }
            self.progressPhase += 0.018
            if self.progressPhase > 1 { self.progressPhase -= 1 }
            self.scanPhase += 0.0037
            if self.scanPhase > 1 { self.scanPhase -= 1 }
            self.needsDisplay = true
        }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    func stopAnimating() {
        timer?.invalidate()
        timer = nil
    }

    override func draw(_ dirtyRect: NSRect) {
        if islandTheme.modeloA {
            drawA()
            return
        }
        // Near-black red-tinted glass over the blur, matching --app-bg.
        CP.glassTint.setFill()
        bounds.fill()
        abortHitRect = .zero
        closeHitRect = .zero
        switch liveState {
        case "listening": drawListening()
        case "thinking": drawThinking()
        case "speaking": drawSpeaking()
        default: break
        }
        cpDrawTopHairline(in: bounds)
    }

    // listening pill
    private func drawListening() {
        let avatar = NSRect(x: 13, y: bounds.midY - 15, width: 30, height: 30)
        drawLiveBrand(in: avatar)

        let leftmost = drawControls(centerY: bounds.midY, rightEdge: bounds.maxX - 15, showAbort: false)

        let waveX = avatar.maxX + 13
        let waveW = leftmost - 11 - waveX
        drawWaveform(x: waveX, y: bounds.midY - 8, width: waveW, height: 16)
    }

    // thinking / transition card
    private func drawThinking() {
        let avatar = NSRect(x: 14, y: bounds.midY - 16, width: 32, height: 32)
        drawLiveBrand(in: avatar)

        _ = drawControls(centerY: 19, rightEdge: bounds.maxX - 15, showAbort: true)

        let textX = avatar.maxX + 12
        cpDrawLabel("Deixa comigo", in: NSRect(x: textX, y: bounds.minY + 14, width: 200, height: 18), size: 12, weight: .bold, color: .white, tracking: 0.05)
        drawThinkingDots(at: NSPoint(x: textX + 104, y: bounds.minY + 21))

        // indeterminate progress bar, matching `.progress-bar`'s red gradient.
        let track = NSRect(x: textX, y: bounds.maxY - 20, width: bounds.maxX - 18 - textX, height: 3)
        CP.surface1.setFill()
        NSBezierPath(roundedRect: track, xRadius: 1.5, yRadius: 1.5).fill()
        let segW = track.width * 0.32
        let travel = track.width + segW
        let x = track.minX - segW + travel * progressPhase
        let clampedX = max(track.minX, x)
        let clampedMax = min(track.maxX, x + segW)
        if clampedMax > clampedX {
            let seg = NSRect(x: clampedX, y: track.minY, width: clampedMax - clampedX, height: 3)
            CP.red.setFill()
            NSBezierPath(roundedRect: seg, xRadius: 1.5, yRadius: 1.5).fill()
        }
    }

    // speaking / response card
    private func drawSpeaking() {
        // Ambient HUD grid + scanline — this is the tallest, most card-like
        // state, the same threshold used by the expanded island.
        cpDrawGrid(in: bounds)
        cpDrawScanline(in: bounds, phase: scanPhase)

        let avatar = NSRect(x: 15, y: 13, width: 26, height: 26)
        drawNeoBrand(in: avatar)
        cpDrawLabel("Neo", in: NSRect(x: avatar.maxX + 9, y: 15, width: 48, height: 18), size: 12, weight: .bold, color: .white, tracking: 0.08)
        drawMiniBars(x: avatar.maxX + 44, y: 20, active: true)

        let leftmost = drawControls(centerY: 24, rightEdge: bounds.maxX - 15, showAbort: true)
        // "⌥ falar" hint, left of the controls
        cpDrawLabel("⌥ falar", in: NSRect(x: leftmost - 66, y: 17, width: 56, height: 16), size: 10, weight: .bold, color: NSColor.white.withAlphaComponent(0.5), alignment: .right, tracking: 0.04)

        let body = NSRect(x: 18, y: 48, width: bounds.width - 36, height: bounds.height - 58)
        let p = NSMutableParagraphStyle()
        p.lineBreakMode = .byWordWrapping
        p.lineSpacing = 3
        (spoken as NSString).draw(in: body, withAttributes: [
            .font: NSFont.systemFont(ofSize: 13.5, weight: .regular),
            .foregroundColor: NSColor.white.withAlphaComponent(0.92),
            .paragraphStyle: p
        ])
    }

    // ------------------------------------------------------------- hit-test
    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        if abortHitRect != .zero, abortHitRect.insetBy(dx: -8, dy: -8).contains(p) {
            onAbort?()
            return
        }
        if closeHitRect.insetBy(dx: -8, dy: -8).contains(p) {
            onClose?()
        }
    }

    // ------------------------------------------------------------- helpers
    /// Draws the abort (stop) + close controls at the right edge. Returns the
    /// x of the leftmost control so callers can lay out content beside them.
    /// Squared, matching `.window-control` / `.window-control-close`.
    @discardableResult
    private func drawControls(centerY: CGFloat, rightEdge: CGFloat, showAbort: Bool) -> CGFloat {
        let closeR: CGFloat = 7
        let close = NSRect(x: rightEdge - closeR * 2, y: centerY - closeR, width: closeR * 2, height: closeR * 2)
        closeHitRect = close
        CP.red.setFill()
        NSBezierPath(roundedRect: close, xRadius: 2, yRadius: 2).fill()

        guard showAbort else { return close.minX }

        let aR: CGFloat = 9
        let abort = NSRect(x: close.minX - 12 - aR * 2, y: centerY - aR, width: aR * 2, height: aR * 2)
        abortHitRect = abort
        CP.surface1.setFill()
        let abortPath = NSBezierPath(roundedRect: abort, xRadius: 3, yRadius: 3)
        abortPath.fill()
        CP.surfaceBorder.setStroke()
        abortPath.lineWidth = 1
        abortPath.stroke()
        // stop square
        let sq = abort.insetBy(dx: aR * 0.62, dy: aR * 0.62)
        NSColor.white.withAlphaComponent(0.85).setFill()
        NSBezierPath(roundedRect: sq, xRadius: 1, yRadius: 1).fill()
        return abort.minX
    }

    /// Squared HUD face — red rim + red glowing "eyes", matching the notch
    /// island's bot icon / `.message.assistant .message-avatar`.
    private func drawLiveBrand(in rect: NSRect) {
        CP.red.withAlphaComponent(0.20).setFill()
        NSBezierPath(ovalIn: rect.insetBy(dx: -7, dy: -7)).fill()
        drawNeoBrand(in: rect)
    }

    private func drawWaveform(x: CGFloat, y: CGFloat, width: CGFloat, height: CGFloat) {
        let bars = levelHistory.count
        guard bars > 0, width > 0 else { return }
        let gap: CGFloat = 3
        let barW = max(2, (width - CGFloat(bars - 1) * gap) / CGFloat(bars))
        for i in 0..<bars {
            let v = levelHistory[i]
            let h = max(3, v * height)
            let rect = NSRect(x: x + CGFloat(i) * (barW + gap), y: y + (height - h) / 2, width: barW, height: h)
            CP.red.withAlphaComponent(0.55 + 0.45 * v).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 1, yRadius: 1).fill()
        }
    }

    private func drawMiniBars(x: CGFloat, y: CGFloat, active: Bool) {
        let now = CACurrentMediaTime()
        for i in 0..<4 {
            // Mesmo relogio e mesmos periodos do medidor da ilha logo acima: o
            // chip fica colado nela, e fora de fase os dois brigavam na tela.
            let h = active ? 4 + LiveMotion.wave(LiveMotion.barPeriods[i], at: now) * 9 : 5
            let rect = NSRect(x: x + CGFloat(i) * 5, y: y + (12 - h) / 2, width: 3, height: h)
            CP.red.withAlphaComponent(0.9).setFill()
            NSBezierPath(roundedRect: rect, xRadius: 1, yRadius: 1).fill()
        }
    }

    private func drawThinkingDots(at origin: NSPoint) {
        let now = CACurrentMediaTime()
        for i in 0..<3 {
            CP.red.withAlphaComponent(LiveMotion.blink(index: i, at: now)).setFill()
            NSBezierPath(ovalIn: NSRect(x: origin.x + CGFloat(i) * 13, y: origin.y, width: 7, height: 7)).fill()
        }
    }

    private func drawText(_ text: String, in rect: NSRect, size: CGFloat, weight: NSFont.Weight, color: NSColor, alignment: NSTextAlignment) {
        let paragraph = NSMutableParagraphStyle()
        paragraph.alignment = alignment
        paragraph.lineBreakMode = .byTruncatingTail
        text.draw(in: rect, withAttributes: [
            .font: NSFont.systemFont(ofSize: size, weight: weight),
            .foregroundColor: color,
            .paragraphStyle: paragraph
        ])
    }
}


// MARK: - Chip do Modo Live no modelo A
//
// O chip fica colado logo abaixo da ilha: com ela verde (Zen) ou monocromatica
// (Minimal), o chip vermelho do Cyberpunk brigava com ela. Mesmos estados e os
// mesmos alvos de clique; muda o desenho.
extension LiveChipView {
    func drawA() {
        let tema = islandTheme
        (tema.isZen ? NSColor(calibratedRed: 4 / 255, green: 16 / 255, blue: 16 / 255, alpha: 0.92)
                    : NSColor(calibratedRed: 16 / 255, green: 16 / 255, blue: 20 / 255, alpha: 0.9)).setFill()
        bounds.fill()
        abortHitRect = .zero
        closeHitRect = .zero
        switch liveState {
        case "listening":
            let av = NSRect(x: 14, y: bounds.midY - 13, width: 26, height: 26)
            ilhaDesenharAvatar(in: av, tema: tema)
            let esquerda = drawControlsA(centerY: bounds.midY, rightEdge: bounds.maxX - 15, showAbort: false)
            let recentes = levelHistory.suffix(5)
            let media = recentes.reduce(0, +) / CGFloat(max(1, recentes.count))
            ilhaDesenharOnda(in: NSRect(x: av.maxX + 12, y: bounds.midY - 11, width: esquerda - 12 - av.maxX - 12, height: 22),
                             tema: tema, ativo: true, nivel: 0.25 + 0.75 * min(1, media * 1.4))
        case "thinking":
            let av = NSRect(x: 14, y: bounds.midY - 14, width: 28, height: 28)
            ilhaDesenharAvatar(in: av, tema: tema)
            _ = drawControlsA(centerY: 20, rightEdge: bounds.maxX - 15, showAbort: true)
            let tx = av.maxX + 12
            ilhaTexto("Deixa comigo…", in: NSRect(x: tx, y: 12, width: 200, height: 18), size: 12.5, weight: .semibold, color: .white)
            let trilho = NSRect(x: tx, y: bounds.maxY - 19, width: bounds.maxX - 18 - tx, height: 4)
            NSColor.white.withAlphaComponent(0.1).setFill()
            NSBezierPath(roundedRect: trilho, xRadius: 2, yRadius: 2).fill()
            let seg = trilho.width * 0.32
            let x = trilho.minX - seg + (trilho.width + seg) * progressPhase
            let ini = max(trilho.minX, x), fim = min(trilho.maxX, x + seg)
            if fim > ini {
                let r = NSRect(x: ini, y: trilho.minY, width: fim - ini, height: trilho.height)
                let forma = NSBezierPath(roundedRect: r, xRadius: 2, yRadius: 2)
                if tema.isZen {
                    NSGradient(starting: tema.accent, ending: tema.accent2)?.draw(in: forma, angle: 0)
                } else {
                    tema.accent.setFill()
                    forma.fill()
                }
            }
        case "speaking":
            let av = NSRect(x: 15, y: 13, width: 22, height: 22)
            ilhaDesenharAvatar(in: av, tema: tema)
            ilhaTexto("Neo", in: NSRect(x: av.maxX + 9, y: 15, width: 40, height: 18), size: 12.5, weight: .semibold, color: .white)
            ilhaDesenharOnda(in: NSRect(x: av.maxX + 40, y: 17, width: 30, height: 14), tema: tema, ativo: true)
            let esquerda = drawControlsA(centerY: 24, rightEdge: bounds.maxX - 15, showAbort: true)
            ilhaTexto("⌥ falar", in: NSRect(x: esquerda - 66, y: 17, width: 56, height: 15), size: 9.5,
                      color: NSColor.white.withAlphaComponent(0.45), alignment: .right, mono: true)
            let corpo = NSRect(x: 18, y: 48, width: bounds.width - 36, height: bounds.height - 58)
            let p = NSMutableParagraphStyle()
            p.lineBreakMode = .byWordWrapping
            p.lineSpacing = 3
            (spoken as NSString).draw(in: corpo, withAttributes: [
                .font: NSFont.systemFont(ofSize: 13.5, weight: .regular),
                .foregroundColor: NSColor.white.withAlphaComponent(0.92),
                .paragraphStyle: p
            ])
        default:
            break
        }
    }

    /// Fechar = quadradinho no acento (como no protótipo); parar o turno =
    /// circulo suave com um quadrado branco. Devolve o x do controle mais a
    /// esquerda.
    private func drawControlsA(centerY: CGFloat, rightEdge: CGFloat, showAbort: Bool) -> CGFloat {
        let tema = islandTheme
        let lado: CGFloat = 14
        let close = NSRect(x: rightEdge - lado, y: centerY - lado / 2, width: lado, height: lado)
        closeHitRect = close
        tema.accent.setFill()
        NSBezierPath(roundedRect: close, xRadius: 3, yRadius: 3).fill()
        guard showAbort else { return close.minX }
        let r: CGFloat = 9
        let abort = NSRect(x: close.minX - 12 - r * 2, y: centerY - r, width: r * 2, height: r * 2)
        abortHitRect = abort
        let bola = NSBezierPath(ovalIn: abort)
        NSColor.white.withAlphaComponent(0.08).setFill()
        bola.fill()
        tema.cardBorder.setStroke()
        bola.lineWidth = 1
        bola.stroke()
        NSColor.white.withAlphaComponent(0.85).setFill()
        NSBezierPath(roundedRect: abort.insetBy(dx: r * 0.62, dy: r * 0.62), xRadius: 1, yRadius: 1).fill()
        return abort.minX
    }
}

final class LiveChipController {
    private let panel: NSPanel
    private let container: NSView
    private let blur: NSVisualEffectView
    private let chip: LiveChipView
    private var visible = false
    private var currentState = "idle"

    var onClose: (() -> Void)?
    var onAbort: (() -> Void)?

    init() {
        panel = NeoInputPanel(
            contentRect: NSRect(x: 0, y: 0, width: 320, height: 64),
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        container = NSView(frame: panel.contentView?.bounds ?? .zero)
        container.wantsLayer = true
        container.layer?.masksToBounds = true
        container.layer?.cornerRadius = CP.cardRadius
        container.layer?.borderWidth = 1
        container.layer?.borderColor = CP.hairline.cgColor

        blur = NSVisualEffectView(frame: container.bounds)
        blur.autoresizingMask = [.width, .height]
        blur.material = .hudWindow
        blur.blendingMode = .behindWindow
        blur.state = .active
        blur.wantsLayer = true
        container.addSubview(blur)

        chip = LiveChipView(frame: container.bounds)
        chip.autoresizingMask = [.width, .height]
        container.addSubview(chip)

        panel.contentView = container
        panel.isFloatingPanel = true
        panel.level = .statusBar
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        panel.ignoresMouseEvents = false

        chip.onClose = { [weak self] in self?.onClose?() }
        chip.onAbort = { [weak self] in self?.onAbort?() }
        aplicarTema()
    }

    /// Contorno e quinas do tema (Cyberpunk: fio vermelho e 4 px; modelo A:
    /// fio suave e 16 px).
    func aplicarTema() {
        let tema = islandTheme
        container.layer?.borderColor = (tema.modeloA
            ? (tema.isZen ? tema.accent.withAlphaComponent(0.26) : NSColor.white.withAlphaComponent(0.12))
            : CP.hairline).cgColor
        let raio = tema.modeloA ? 16 : CP.cardRadius
        container.layer?.cornerRadius = raio
        blur.layer?.cornerRadius = raio
        chip.needsDisplay = true
    }

    func update(active: Bool, state: String, partial: String, spoken: String, level: CGFloat) {
        if !active {
            hide()
            return
        }
        chip.liveState = state
        chip.partial = partial
        chip.spoken = spoken
        chip.level = level

        if currentState != state {
            currentState = state
            resize(for: state, spoken: spoken)
        } else if state == "speaking" {
            // answer text may have grown — keep the card sized to it
            resize(for: state, spoken: spoken)
        }
        show()
    }

    /// Frequent mic-level updates without re-sizing the panel.
    func setLevel(_ level: CGFloat) {
        chip.level = level
    }

    func hideChip() {
        currentState = "idle"
        hide()
    }

    private func show() {
        if !visible {
            visible = true
            chip.startAnimating()
            panel.orderFrontRegardless()
        }
    }

    private func hide() {
        if visible {
            visible = false
            chip.stopAnimating()
            panel.orderOut(nil)
        }
    }

    private func resize(for state: String, spoken: String) {
        guard let screen = NSScreen.main else { return }
        let size = Self.size(for: state, spoken: spoken)
        let radius: CGFloat = islandTheme.modeloA ? 16 : CP.cardRadius   // Cyberpunk: cantos de HUD
        container.layer?.cornerRadius = radius
        blur.layer?.cornerRadius = radius

        let visibleTop = screen.visibleFrame.maxY - 2   // just under the notch/menu bar
        let frame = NSRect(
            x: screen.frame.midX - size.width / 2,
            y: visibleTop - size.height,
            width: size.width,
            height: size.height
        )
        if visible {
            NSAnimationContext.runAnimationGroup { context in
                // Mesma duracao da abertura da ilha e do HUD do webview.
                context.duration = LiveMotion.enterDuration
                context.timingFunction = CAMediaTimingFunction(controlPoints: 0.34, 1.4, 0.64, 1)
                panel.animator().setFrame(frame, display: true)
            }
        } else {
            panel.setFrame(frame, display: true)
        }
    }

    private static func size(for state: String, spoken: String) -> NSSize {
        switch state {
        case "listening":
            return NSSize(width: 268, height: 52)
        case "thinking":
            return NSSize(width: 360, height: 64)
        case "speaking":
            let width: CGFloat = 440
            let bodyWidth = width - 36
            let attr = NSAttributedString(string: spoken.isEmpty ? " " : spoken, attributes: [
                .font: NSFont.systemFont(ofSize: 13.5, weight: .regular)
            ])
            let bounding = attr.boundingRect(with: NSSize(width: bodyWidth, height: 600), options: [.usesLineFragmentOrigin, .usesFontLeading])
            let textHeight = min(180, max(20, ceil(bounding.height)))
            return NSSize(width: width, height: 48 + textHeight + 16)
        default:
            return NSSize(width: 268, height: 52)
        }
    }
}

/// Orchestrates hands-free Live Mode natively: owns its own VoiceController so
/// it keeps capturing even when the main app window is minimized. Drives the
/// LiveChip and routes the conversation (STT → agent prompt → answer + TTS).
final class LiveSession {
    private let chip: LiveChipController
    private let voice = VoiceController()
    /// (texto, transcricao crua) — a sessao Live SEMPRE vem do microfone.
    var onPrompt: ((String, String?) -> Void)?
    /// Espelha a sessao na ILHA (as asas em volta do recorte): (ativa, estado).
    /// O chip mostra a CONVERSA; a ilha mostra os CONTROLES.
    var onStateChanged: ((Bool, String) -> Void)?
    /// Nivel do microfone para o medidor das asas.
    var onLevel: ((CGFloat) -> Void)?

    private var active = false
    /// The answer card lingers after TTS ends; it only collapses back to
    /// "listening" once the user actually speaks again (a partial arrives).
    private var showingAnswer = false
    /// True between sending a prompt and the agent answering — used by the
    /// "pare" interrupt to know there's an in-flight turn worth cancelling.
    private var thinking = false
    /// Auto-encerramento por inatividade: se acionar o Modo Live e NAO falar
    /// nada, o chip se fecha sozinho depois de `idleTimeout`. So corre no estado
    /// de escuta ocioso; e pausado enquanto o Neo pensa/fala. Ver armIdleTimer.
    private var idleTimer: DispatchWorkItem?
    /// Vem do VoiceConfig (Rust, NEO_NOTCH_IDLE_TIMEOUT_S). O default aqui so
    /// vale ate o primeiro `config` chegar pelo IPC. 0 = nunca fecha sozinho.
    private var idleTimeout: TimeInterval = 15
    /// Teto de seguranca p/ os estados OCUPADOS (pensando/falando), onde o timer
    /// de ociosidade nao corre. Sem ele, um turno que trava — engine de TTS que
    /// para de mandar audio no meio, agente que nunca responde — deixava o chip
    /// aberto e o mic pausado P/ SEMPRE, porque `onSpeakingChanged(false)` nunca
    /// chegava para rearmar o timer. Generoso de proposito: uma resposta longa de
    /// verdade passa de 2 minutos de fala (ja medimos 166s), entao isto e um
    /// backstop contra travamento, nao um limite de duracao de resposta.
    private let stuckTimeout: TimeInterval = 300

    init(chip: LiveChipController) {
        self.chip = chip
        wire()
    }

    func applyVoiceConfig(_ cfg: VoiceConfig) {
        voice.cfg = cfg
        idleTimeout = cfg.idleTimeoutS
        // config pode chegar com uma sessao ja aberta: re-arma no novo prazo em
        // vez de esperar o proximo evento (senao a sessao atual fica no antigo).
        if active && idleTimer != nil { armIdleTimer() }
    }
    var isActive: Bool { active }

    func start() {
        if active { return }
        active = true
        showingAnswer = false
        thinking = false
        present("listening")
        voice.toggleListening()
        armIdleTimer()
    }

    func stop() {
        if !active { return }
        active = false
        showingAnswer = false
        thinking = false
        cancelIdleTimer()
        voice.dispose()
        chip.hideChip()
        onStateChanged?(false, "idle")
    }

    /// Toda transicao de estado passa por aqui: o chip conta a conversa, a ilha
    /// acende os controles. Um lugar so para os dois nunca divergirem.
    private func present(_ state: String, partial: String = "", spoken: String = "") {
        chip.update(active: true, state: state, partial: partial, spoken: spoken, level: 0)
        onStateChanged?(true, state)
    }

    /// (Re)arma o fecha-sozinho: dispara em `idleTimeout` se nada o rearmar.
    /// Chamado ao entrar/permanecer em escuta ociosa (start, cada parcial, fim
    /// da fala do Neo). A saida e a MESMA do X do chip (emit live_close + stop).
    private func armIdleTimer() {
        guard idleTimeout > 0 else { cancelIdleTimer(); return } // 0 = desligado
        armClose(after: idleTimeout, reason: "inatividade (%.0fs sem fala)")
    }

    /// Enquanto o Neo pensa ou fala nao e "sem ouvir nada", entao o timer de
    /// ociosidade nao vale — mas alguma coisa tem de correr, senao um turno
    /// travado prende a sessao para sempre. Ver `stuckTimeout`.
    private func armStuckTimer() {
        armClose(after: stuckTimeout, reason: "turno travado (%.0fs no mesmo estado)")
    }

    private func armClose(after seconds: TimeInterval, reason: String) {
        cancelIdleTimer()
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.active else { return }
            NSLog("[NeoNotch] Live fechado por " + reason, seconds)
            emitEvent(["type": "live_close"])
            self.stop()
        }
        idleTimer = work
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: work)
    }

    private func cancelIdleTimer() {
        idleTimer?.cancel()
        idleTimer = nil
    }

    /// Abort just the current turn (stop speaking/agent) and keep listening.
    func abort() {
        guard active else { return }
        voice.cancelSpeak()
        showingAnswer = false
        thinking = false
        present("listening")
        armIdleTimer() // voltou a escutar ocioso -> conta o tempo de novo
        emitEvent(["type": "live_abort"])
    }

    /// Voice-triggered interrupt ("pare"): only act when there's something to
    /// stop (Neo is speaking or still thinking), otherwise leave listening
    /// as-is. Returns false when it didn't act (so the caller can offer the
    /// interrupt to the island surface instead).
    @discardableResult
    func interrupt() -> Bool {
        guard active, voice.speaking || thinking else { return false }
        abort()
        return true
    }

    /// O Neo abre o Live FALANDO (fila de atencao em modo voice): a saudacao sai
    /// como se fosse a resposta de um turno, e quando a fala acaba o mic ja esta
    /// escutando. Ja aberto (ele estava falando com o Neo), nao interrompe: o core
    /// rebaixa o contato para texto nesse caso, isto e so a rede de seguranca.
    func greet(_ text: String) {
        if active && (thinking || voice.speaking) { return }
        start()
        agentComplete(text: text, voice: nil)
    }

    func agentComplete(text: String, voice voiceOverride: [String: Any]?) {
        guard active else { return }
        if thinking { voice.rememberReply(text) }
        showingAnswer = true
        thinking = false
        armStuckTimer() // vai falar: ociosidade nao vale, mas o teto de travamento sim
        present("speaking", spoken: text)
        let v = voiceOverride?["voice"] as? String
        let lang = voiceOverride?["language"] as? String
        let eng = voiceOverride?["engine"] as? String
        voice.speak(text: text, voice: v, language: lang, backend: eng)
    }

    func agentError(_ message: String) {
        guard active else { return }
        voice.discardPendingBenchTrace()
        showingAnswer = true
        thinking = false
        armIdleTimer() // erro mostrado, sem fala a caminho -> fecha se ficar ocioso
        present("speaking", spoken: "⚠ " + message)
    }

    private func wire() {
        chip.onClose = { [weak self] in
            emitEvent(["type": "live_close"])
            self?.stop()
        }
        chip.onAbort = { [weak self] in self?.abort() }

        voice.onListeningChanged = { [weak self] on in
            guard let self, self.active else { return }
            if on && !self.showingAnswer {
                self.present("listening")
            }
        }
        voice.onPartial = { [weak self] text in
            guard let self, self.active else { return }
            // User is speaking again → dismiss the lingering answer.
            self.showingAnswer = false
            // So rearma ESCUTANDO: um parcial atrasado (audio ja em transito no
            // neo-voice) chegando durante a fala trocaria o teto de travamento
            // pelo prazo curto de ociosidade e cortaria uma resposta longa.
            if !self.thinking && !self.voice.speaking { self.armIdleTimer() }
            self.present("listening", partial: text)
        }
        voice.onFinal = { [weak self] text, raw in
            guard let self, self.active else { return }
            self.showingAnswer = false
            self.thinking = true
            self.armStuckTimer() // vai pensar: idem — agente mudo nao prende a sessao
            self.present("thinking")
            self.onPrompt?(text, raw)
        }
        voice.onSpeakingChanged = { [weak self] on in
            // The answer card is KEPT when playback ends (no UI change here);
            // we only feed the wake-word anti-echo gate.
            emitEvent(["type": "tts_state", "source": "live", "speaking": on])
            // O Neo vai falar: o player de notícias sai da frente (§15.7 item 4).
            if on { DispatchQueue.main.async { noticiasPlayer.pausarPorFala() } }
            // Falando -> so o teto de travamento; parou -> volta a contar ociosidade.
            if on { self?.armStuckTimer() } else { self?.armIdleTimer() }
        }
        voice.onLevel = { [weak self] level in
            guard let self, self.active, !self.showingAnswer else { return }
            self.chip.setLevel(level)
            self.onLevel?(level)
        }
        voice.onError = { [weak self] msg in
            guard let self, self.active else { return }
            self.showingAnswer = true
            self.present("speaking", spoken: "⚠ " + msg)
        }
    }
}

// MARK: - Presence sensors

/// Quem esta com o MICROFONE aberto agora (docs/presence-attention-plan.md §3.1).
///
/// Por processo, e nao pelo `kAudioDevicePropertyDeviceIsRunningSomewhere` do
/// plano: aquele so diz "alguem", e o "alguem" quase sempre somos nos (o sidecar
/// da wake word fica com o mic aberto o tempo todo) ou o `corespeechd` (o "E ai,
/// Siri"). A lista de processos do CoreAudio (macOS 14.2+) da o pid e o bundle id
/// de cada um, sem pedir permissao nenhuma (medido em 24/11).
///
/// O que e do Neo (este processo, o app que nos subiu e os filhos dele) sai da
/// lista e vira `neo_mic`. O resto vai cru: quem decide que `corespeechd` nao e
/// reuniao e o core (F1), nao o sensor.
enum MicUsage {
    static func current() -> (users: [String], neo: Bool) {
        guard #available(macOS 14.2, *) else { return ([], false) }
        let system = AudioObjectID(kAudioObjectSystemObject)
        var addr = AudioObjectPropertyAddress(
            mSelector: kAudioHardwarePropertyProcessObjectList,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var size: UInt32 = 0
        guard AudioObjectGetPropertyDataSize(system, &addr, 0, nil, &size) == noErr, size > 0
        else { return ([], false) }
        var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
        guard AudioObjectGetPropertyData(system, &addr, 0, nil, &size, &ids) == noErr
        else { return ([], false) }

        var users: [String] = []
        var neo = false
        for id in ids {
            var running: UInt32 = 0
            guard readScalar(id, kAudioProcessPropertyIsRunningInput, &running), running != 0
            else { continue }
            var pid: pid_t = 0
            _ = readScalar(id, kAudioProcessPropertyPID, &pid)
            if pid > 0 && isNeo(pid) {
                neo = true
                continue
            }
            let name = bundleID(id) ?? processName(pid)
            if !users.contains(name) { users.append(name) }
        }
        return (users.sorted(), neo)
    }

    private static func readScalar<T>(_ object: AudioObjectID,
                                      _ selector: AudioObjectPropertySelector,
                                      _ value: inout T) -> Bool {
        var addr = AudioObjectPropertyAddress(
            mSelector: selector,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var size = UInt32(MemoryLayout<T>.size)
        return withUnsafeMutablePointer(to: &value) {
            AudioObjectGetPropertyData(object, &addr, 0, nil, &size, $0) == noErr
        }
    }

    private static func bundleID(_ object: AudioObjectID) -> String? {
        var addr = AudioObjectPropertyAddress(
            mSelector: kAudioProcessPropertyBundleID,
            mScope: kAudioObjectPropertyScopeGlobal,
            mElement: kAudioObjectPropertyElementMain
        )
        var value: Unmanaged<CFString>?
        var size = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        let status = withUnsafeMutablePointer(to: &value) {
            AudioObjectGetPropertyData(object, &addr, 0, nil, &size, $0)
        }
        guard status == noErr, let id = value?.takeRetainedValue() as String?, !id.isEmpty
        else { return nil }
        return id
    }

    private static func processName(_ pid: pid_t) -> String {
        var buffer = [CChar](repeating: 0, count: 256)
        let n = proc_name(pid, &buffer, UInt32(buffer.count))
        return n > 0 ? String(cString: buffer) : "pid:\(pid)"
    }

    private static func parentPID(_ pid: pid_t) -> pid_t? {
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        guard sysctl(&mib, u_int(mib.count), &info, &size, nil, 0) == 0, size > 0 else { return nil }
        return info.kp_eproc.e_ppid
    }

    /// Este processo, o app que nos subiu (Tauri) ou um descendente dele.
    private static func isNeo(_ pid: pid_t) -> Bool {
        let me = getpid()
        let app = getppid()
        var current = pid
        for _ in 0..<8 {
            if current == me || (app > 1 && current == app) { return true }
            guard current > 1, let parent = parentPID(current) else { return false }
            current = parent
        }
        return false
    }
}

/// Sensores de presenca do Mac (docs/presence-attention-plan.md §3.1). F0: so
/// MEDE. Cada observacao vira uma linha `{"type":"presence","event":…}` no
/// stdout; o Rust (services/presence.rs) leva ao core, que grava em
/// `presence_signal`. Nada aqui decide se o Daniel esta ou nao na frente do Mac.
///
/// - eventos do sistema: unlock/lock, tela, sono, troca de usuario, protetor;
/// - ociosidade: `idle` ao passar de `idle_emit_s` sem input de HARDWARE
///   (`.hidSystemState`), `resumed` na volta com a duracao da pausa inteira;
/// - contexto (mic por processo, tela cheia), olhado a cada `sample_s`: uma
///   mudanca vira `context`;
/// - `heartbeat` depois de `heartbeat_s` sem nenhum outro sinal: separa "ativo e
///   quieto" de "app fechado".
///
/// Nunca coleta titulo de janela, URL ou conteudo de tela: do app em frente vai
/// so o bundle id.
final class PresenceMonitor {
    /// Os padroes sao os do `[presence]` no neo.toml; os de verdade chegam por
    /// `presence_config` depois da primeira resposta do core.
    private var sampleS: TimeInterval = 30
    private var idleSampleS: TimeInterval = 2
    private var idleEmitS: TimeInterval = 60
    private var heartbeatS: TimeInterval = 600

    /// O Modo Live esta aberto (chip nativo ou overlay do app)? Vem do delegate.
    var neoLive: () -> Bool = { false }

    private var timer: Timer?
    private var tokens: [(NotificationCenter, NSObjectProtocol)] = []
    private var frontmostApp: String?
    /// Inicio da pausa em curso (ultimo input antes dela). nil = ativo.
    private var idleSince: Date?
    private var lastEmit = Date.distantPast
    private var lastContextSample = Date.distantPast
    private var micUsers: [String] = []
    private var neoMic = false
    private var fullscreen = false

    // Uso de apps (docs/presence-attention-plan.md §20.8, V2): segundos de uso de
    // verdade por app em frente (desbloqueado e com input recente, ou ocupado:
    // video em tela cheia, reuniao). Sai num `app_usage` a cada `usageFlushS` e em
    // toda saida. So bundle id e nome do app: nunca titulo de janela.
    private var usageIdleS: TimeInterval = 120
    /// 0 = desligado (padrao ate o core mandar o passo).
    private var usageFlushS: TimeInterval = 0
    private var usage: [String: TimeInterval] = [:]
    private var usageNames: [String: String] = [:]
    private var usageMark = Date()
    private var usageWindowStart = Date()
    private var locked = false

    func start() {
        frontmostApp = Self.appId(NSWorkspace.shared.frontmostApplication)
        rememberName(NSWorkspace.shared.frontmostApplication)
        sampleContext()

        let distributed = DistributedNotificationCenter.default()
        let systemEvents: [(String, String)] = [
            ("com.apple.screenIsUnlocked", "unlocked"),
            ("com.apple.screenIsLocked", "locked"),
            ("com.apple.screensaver.didstart", "screensaver_start"),
            ("com.apple.screensaver.didstop", "screensaver_stop"),
        ]
        for (name, event) in systemEvents {
            let token = distributed.addObserver(forName: Notification.Name(name), object: nil,
                                                queue: .main) { [weak self] _ in
                self?.systemEvent(event)
            }
            tokens.append((distributed, token))
        }

        let workspace = NSWorkspace.shared.notificationCenter
        let workspaceEvents: [(Notification.Name, String)] = [
            (NSWorkspace.screensDidWakeNotification, "screen_wake"),
            (NSWorkspace.screensDidSleepNotification, "screen_sleep"),
            (NSWorkspace.didWakeNotification, "system_wake"),
            (NSWorkspace.willSleepNotification, "system_sleep"),
            (NSWorkspace.sessionDidBecomeActiveNotification, "session_active"),
            (NSWorkspace.sessionDidResignActiveNotification, "session_inactive"),
        ]
        for (name, event) in workspaceEvents {
            let token = workspace.addObserver(forName: name, object: nil, queue: .main) { [weak self] _ in
                self?.systemEvent(event)
            }
            tokens.append((workspace, token))
        }
        let activate = workspace.addObserver(forName: NSWorkspace.didActivateApplicationNotification,
                                             object: nil, queue: .main) { [weak self] note in
            let app = note.userInfo?[NSWorkspace.applicationUserInfoKey] as? NSRunningApplication
            // O tempo ate aqui e do app que estava em frente; dai em diante, do novo.
            self?.creditUsage()
            self?.frontmostApp = Self.appId(app)
            self?.rememberName(app)
        }
        tokens.append((workspace, activate))

        // Marca que os sensores subiram, com o contexto inicial.
        emit("heartbeat")
        schedule()
    }

    /// `{"type":"presence_config",…}` vindo do Rust.
    func apply(_ root: [String: Any]) {
        func value(_ key: String, _ current: TimeInterval, min floor: TimeInterval) -> TimeInterval {
            guard let v = root[key] as? Double, v.isFinite else { return current }
            return max(floor, v)
        }
        sampleS = value("sample_s", sampleS, min: 1)
        idleSampleS = value("idle_sample_s", idleSampleS, min: 0.5)
        idleEmitS = value("idle_emit_s", idleEmitS, min: 5)
        heartbeatS = value("heartbeat_s", heartbeatS, min: 30)
        usageIdleS = value("usage_idle_s", usageIdleS, min: 10)
        if let v = root["usage_flush_s"] as? Double, v.isFinite {
            let novo = v <= 0 ? 0 : max(30, v)
            if usageFlushS == 0 && novo > 0 {
                // Ligou agora: comeca a contar daqui, sem herdar tempo de antes.
                usage = [:]
                usageMark = Date()
                usageWindowStart = Date()
            }
            usageFlushS = novo
        }
        schedule()
    }

    /// Evento do sistema: o uso acumulado sai ANTES da saida (lock, sono), e a
    /// volta zera a marca (o tempo dormindo nunca conta).
    private func systemEvent(_ event: String) {
        switch event {
        case "locked", "session_inactive":
            creditUsage()
            flushUsage()
            locked = true
        case "screen_sleep", "system_sleep", "screensaver_start":
            creditUsage()
            flushUsage()
        case "unlocked", "session_active":
            locked = false
            usageMark = Date()
        case "screen_wake", "system_wake", "screensaver_stop":
            usageMark = Date()
        default:
            break
        }
        emit(event)
    }

    private func rememberName(_ app: NSRunningApplication?) {
        guard let app, let id = Self.appId(app), let name = app.localizedName, !name.isEmpty else { return }
        usageNames[id] = name
    }

    /// Credita ao app em frente o tempo desde a ultima marca, so a parte com uso
    /// de verdade: bloqueado nao conta; ocioso conta ate `usageIdleS`; ocupado
    /// (tela cheia, mic de outro app) conta inteiro.
    private func creditUsage(now: Date = Date(), idle: TimeInterval? = nil) {
        let elapsed = now.timeIntervalSince(usageMark)
        usageMark = now
        guard usageFlushS > 0, !locked, elapsed > 0, elapsed < 3600, let app = frontmostApp else { return }
        let busy = fullscreen || !micUsers.isEmpty
        let idleNow = idle ?? Self.secondsIdle()
        let used = busy ? elapsed : max(0, elapsed - max(0, idleNow - usageIdleS))
        if used > 0 {
            usage[app, default: 0] += used
        }
    }

    /// Manda o `app_usage` do balde atual. Direto pelo `emitEvent`, sem mexer no
    /// `lastEmit`: o core tira o uso da maquina de estados, entao ele nao pode
    /// atrasar o `heartbeat` (senao o tracker acharia o app fechado).
    private func flushUsage(now: Date = Date()) {
        guard usageFlushS > 0 else { return }
        let span = now.timeIntervalSince(usageWindowStart)
        usageWindowStart = now
        let items = usage.filter { $0.value >= 1 }.sorted { $0.value > $1.value }
        usage = [:]
        guard !items.isEmpty, span > 0 else { return }
        let list: [[String: Any]] = items.prefix(20).map { app, secs in
            ["app": app, "name": usageNames[app] ?? "", "s": (min(secs, span) * 10).rounded() / 10]
        }
        emitEvent([
            "type": "presence",
            "event": "app_usage",
            "ts": now.timeIntervalSince1970,
            "context": ["usage": list, "span_s": (span * 10).rounded() / 10],
        ])
    }

    private func schedule() {
        timer?.invalidate()
        let interval = idleSince == nil ? sampleS : idleSampleS
        let t = Timer(timeInterval: interval, repeats: false) { [weak self] _ in self?.tick() }
        t.tolerance = interval * 0.1
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    /// Dono da janela da frente (camada 0), pelo CGWindowList: responde mesmo
    /// antes do NSWorkspace saber quem está em frente. Nunca lê título.
    private static func frontWindowOwnerBundle() -> String? {
        guard let windows = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID
        ) as? [[String: Any]] else { return nil }
        let me = Int(ProcessInfo.processInfo.processIdentifier)
        for w in windows where (w[kCGWindowLayer as String] as? Int) == 0 {
            guard let pid = w[kCGWindowOwnerPID as String] as? Int, pid != me else { continue }
            return appId(NSRunningApplication(processIdentifier: pid_t(pid)))
        }
        return nil
    }

    /// Bundle id; sem ele, o nome do processo. O próprio Neo em `tauri dev` é um
    /// binário solto, sem bundle id (24/11: `frontmost_app` vazio = o Neo em frente).
    private static func appId(_ app: NSRunningApplication?) -> String? {
        guard let app else { return nil }
        return app.bundleIdentifier ?? app.localizedName ?? app.executableURL?.lastPathComponent
    }

    /// Tipos de entrada de HARDWARE nos últimos `window` segundos. Vazio vira
    /// "other" (gesto do trackpad, tecla de mídia, toque no Touch ID…).
    private static func inputKinds(within window: TimeInterval) -> [String] {
        func since(_ t: CGEventType) -> TimeInterval {
            CGEventSource.secondsSinceLastEventType(.hidSystemState, eventType: t)
        }
        let kinds: [(String, TimeInterval)] = [
            ("move", min(since(.mouseMoved), since(.leftMouseDragged))),
            ("key", min(since(.keyDown), since(.flagsChanged))),
            ("click", min(since(.leftMouseDown), since(.rightMouseDown), since(.otherMouseDown))),
            ("scroll", since(.scrollWheel)),
        ]
        let found = kinds.filter { $0.1 <= window }.map { $0.0 }
        return found.isEmpty ? ["other"] : found
    }

    private static func secondsIdle() -> TimeInterval {
        CGEventSource.secondsSinceLastEventType(.hidSystemState,
                                                eventType: CGEventType(rawValue: ~0)!)
    }

    private func tick() {
        let now = Date()
        let idle = Self.secondsIdle()
        if let since = idleSince {
            if idle < idleEmitS {
                // A pausa vai do ultimo input antes dela ao primeiro depois:
                // exata, qualquer que seja o passo da amostragem.
                idleSince = nil
                let endedAt = now.addingTimeInterval(-idle)
                // Que entrada acabou com a pausa: separa gente (tecla, clique,
                // rolagem) de cursor fantasma (keep-awake mexendo o mouse).
                emit("resumed", idleS: max(0, endedAt.timeIntervalSince(since)),
                     extra: ["resumed_by": Self.inputKinds(within: idle + 2)])
            }
        } else if idle >= idleEmitS {
            idleSince = now.addingTimeInterval(-idle)
            emit("idle", idleS: idle)
        }
        if now.timeIntervalSince(lastContextSample) >= sampleS - 0.5, sampleContext() {
            emit("context", idleS: idle)
        }
        creditUsage(now: now, idle: idle)
        if usageFlushS > 0, now.timeIntervalSince(usageWindowStart) >= usageFlushS {
            flushUsage(now: now)
        }
        if now.timeIntervalSince(lastEmit) >= heartbeatS {
            emit("heartbeat", idleS: idle)
        }
        schedule()
    }

    /// Olha mic e tela cheia. Devolve se algo mudou desde a ultima olhada.
    @discardableResult
    private func sampleContext() -> Bool {
        lastContextSample = Date()
        let mic = MicUsage.current()
        let full = NSScreen.main.map { FullscreenProbe.isCovering($0) } ?? false
        let changed = mic.users != micUsers || mic.neo != neoMic || full != fullscreen
        micUsers = mic.users
        neoMic = mic.neo
        fullscreen = full
        return changed
    }

    private func emit(_ event: String, idleS: TimeInterval? = nil, extra: [String: Any] = [:]) {
        lastEmit = Date()
        if frontmostApp == nil {
            frontmostApp = Self.appId(NSWorkspace.shared.frontmostApplication)
                ?? Self.frontWindowOwnerBundle()
        }
        var context: [String: Any] = [
            "mic_users": micUsers,
            "neo_mic": neoMic,
            "neo_live": neoLive(),
            "fullscreen": fullscreen,
        ]
        if let app = frontmostApp { context["frontmost_app"] = app }
        for (key, value) in extra { context[key] = value }
        emitEvent([
            "type": "presence",
            "event": event,
            "ts": Date().timeIntervalSince1970,
            "idle_s": idleS ?? Self.secondsIdle(),
            "context": context,
        ])
    }
}

// MARK: - App delegate + IPC read loop

// MARK: - Player de notícias

/// Toca o resumo de notícias, uma faixa por notícia (docs/noticias-plan.md §15.7).
///
/// Quem escolhe O QUE toca é o servidor: o Rust baixa as faixas para o cache e
/// manda `player_load` com os caminhos locais. Aqui só se toca arquivo (sem rede
/// no meio da faixa). Depois de CADA comando e a cada troca de faixa sai um
/// `player_state` -- é ele que vira o resultado da tool `player_noticias` e o
/// "o que está tocando" que o Rust manda ao core no metadata do turno.
final class NoticiasPlayer: NSObject {
    struct Faixa {
        let caminho: String
        let titulo: String
        let categoria: String
        let segundos: Double
    }

    // ------------------------------------------------------------------ modelo
    // CATÁLOGO numerado e estável (o "faixa N" do chat) + FILA do que vem a seguir.
    // Tocar uma faixa fora da ordem é uma INTERRUPÇÃO: a interrompida volta para a
    // frente da fila (e retoma de onde parou), a não ser que já tenha passado da
    // metade -- aí conta como ouvida e a fila segue na próxima.

    /// O catálogo carregado (faixa N = `faixas[N-1]`).
    private(set) var faixas: [Faixa] = []
    /// Índice (no catálogo) da faixa atual.
    private var atualIdx: Int?
    /// Índices do catálogo que vêm a seguir, em ordem.
    private(set) var fila: [Int] = []
    /// Já tocadas nesta lista (para o "anterior").
    private var historico: [Int] = []
    /// Onde retomar uma faixa interrompida (segundos), por índice.
    private var retomarEm: [Int: Double] = [:]
    /// Há uma faixa carregada que ainda não terminou (a pílula da ilha depende dela).
    private(set) var emAndamento = false
    private var player: AVPlayer?
    /// Avisado a cada mudança (a ilha redesenha).
    var onChange: (() -> Void)?
    /// A última carga não tinha nada novo e abriu uma passada nova pela lista.
    private(set) var repetindo = false

    /// Faixas já ouvidas (pelo caminho no cache, que carrega o file_id). Sobrevive a
    /// reinício do notch; edição nova = arquivos novos = nada marcado.
    private(set) var ouvidas: Set<String> = []
    private var ordemOuvidas: [String] = []
    private static let chaveOuvidas = "noticias.ouvidas"
    private static let maxOuvidas = 400
    /// Sair de uma faixa depois desta fração dela conta como ouvida.
    private static let fracaoOuvida = 0.5
    /// Faixas que emolduram a edição e não contam como notícia nova.
    private static let enquadramento: Set<String> = ["abertura", "fechamento"]

    override init() {
        super.init()
        ordemOuvidas = UserDefaults.standard.stringArray(forKey: Self.chaveOuvidas) ?? []
        ouvidas = Set(ordemOuvidas)
    }

    var carregado: Bool { !faixas.isEmpty }
    var tocando: Bool { (player?.rate ?? 0) > 0 }
    /// Índice 0-based da atual (0 sem atual) -- a ilha mostra `indice + 1`.
    var indice: Int { atualIdx ?? 0 }
    var atual: Faixa? { atualIdx.flatMap { faixas.indices.contains($0) ? faixas[$0] : nil } }

    // ------------------------------------------------------------------ carga
    /// Lista nova (o "tocar" e o "só política" do chat).
    ///
    /// Fila = o que ainda não foi ouvido, na ordem do catálogo. A faixa EM ANDAMENTO
    /// que for desta lista continua tocando (mesmo que já tivesse sido ouvida numa
    /// passada anterior) e a fila segue dela para a frente. Sem notícia nova (sobrar
    /// só abertura/fechamento não conta), ou com `incluirOuvidas`, abre uma passada
    /// nova: as marcas desta lista são zeradas.
    func load(_ lista: [Faixa], inicio: Int = 0, incluirOuvidas: Bool = false) {
        let atualCaminho = emAndamento ? atual?.caminho : nil
        repetindo = false
        let continuaAtual = !incluirOuvidas && atualCaminho != nil
            && lista.contains(where: { $0.caminho == atualCaminho })
        // A que sai de cena é avaliada ANTES de uma passada nova zerar as marcas.
        if !continuaAtual { marcarSeOuviu() }
        let novas = lista.filter { !ouvidas.contains($0.caminho) && !Self.enquadramento.contains($0.categoria) }
        if incluirOuvidas || (novas.isEmpty && !continuaAtual) {
            repetindo = !incluirOuvidas
            desmarcar(lista.map(\.caminho))
        }
        faixas = lista
        historico = []
        retomarEm = [:]
        let pendentes = lista.indices.filter { !ouvidas.contains(lista[$0].caminho) }

        if continuaAtual, let k = lista.firstIndex(where: { $0.caminho == atualCaminho }) {
            // Segue na atual, sem trocar o item; a fila anda dela para a frente e o
            // que ficou para trás (não ouvido) vai para o fim.
            atualIdx = k
            fila = pendentes.filter { $0 > k } + pendentes.filter { $0 < k }
            changed()
            return
        }
        pararPlayer()
        atualIdx = nil
        let comeco = max(0, min(inicio, lista.count - 1))
        fila = pendentes.filter { $0 >= comeco } + pendentes.filter { $0 < comeco }
        tocarProxima()
        changed()
    }

    // --------------------------------------------------------------- comandos
    /// Comando vindo do chat (via Rust) ou de um clique na ilha. `faixa`/`faixas`
    /// são números do catálogo (1-based).
    func comando(_ acao: String, faixa: Int? = nil, faixas nums: [Int] = [], onde: String? = nil) {
        switch acao {
        case "pausar": player?.pause()
        case "continuar":
            if emAndamento { player?.play() } else if carregado { tocarProxima() }
        case "proxima":
            // Pular é dispensar: a faixa não volta numa lista nova.
            if let f = atual { marcarOuvida(f) }
            tocarProxima()
        case "anterior":
            if let p = player, emAndamento, p.currentTime().seconds > 3 {
                // Passou de 3 s: volta ao começo DESTA faixa ("repete essa").
                p.seek(to: .zero)
                p.play()
            } else if let prev = historico.popLast() {
                if let a = atualIdx, emAndamento { interromper(a) }
                tocar(prev, registrar: false)
            }
        case "faixa":
            // Tocar AGORA, mesmo já ouvida; depois dela, a fila de onde parou.
            if let n = faixa, faixas.indices.contains(n - 1) {
                let alvo = n - 1
                if alvo == atualIdx, emAndamento {
                    player?.seek(to: .zero)
                    player?.play()
                } else {
                    if let a = atualIdx, emAndamento { interromper(a) }
                    fila.removeAll { $0 == alvo }
                    tocar(alvo)
                }
            }
        case "enfileirar":
            let alvos = nums.map { $0 - 1 }.filter { faixas.indices.contains($0) && $0 != atualIdx }
            fila.removeAll { alvos.contains($0) }
            if onde == "fim" { fila += alvos } else { fila.insert(contentsOf: alvos, at: 0) }
            if !emAndamento, carregado, !alvos.isEmpty { tocarProxima() }
        case "tirar":
            let alvos = Set(nums.map { $0 - 1 })
            fila.removeAll { alvos.contains($0) }
        case "parar":
            marcarSeOuviu()
            pararPlayer()
            faixas = []
            fila = []
            historico = []
            retomarEm = [:]
            atualIdx = nil
        default: break  // "estado": só devolve o estado
        }
        changed()
    }

    func alternar() { comando(tocando ? "pausar" : "continuar") }

    /// A fala do Neo começou: por enquanto o player só pausa (abaixar o volume
    /// fica para a etapa de voz, §15.10).
    func pausarPorFala() {
        guard tocando else { return }
        player?.pause()
        changed()
    }

    // ------------------------------------------------------------ mecânica
    /// A faixa `idx` foi interrompida: passou da metade = ouvida (a fila segue);
    /// senão volta para a frente da fila e retoma de onde parou.
    private func interromper(_ idx: Int) {
        guard faixas.indices.contains(idx), let p = player else { return }
        let pos = p.currentTime().seconds
        marcarSeOuviu()
        if !ouvidas.contains(faixas[idx].caminho) {
            fila.removeAll { $0 == idx }
            fila.insert(idx, at: 0)
            if pos.isFinite, pos > 2 { retomarEm[idx] = max(0, pos - 1.5) }
        }
    }

    private func tocarProxima() {
        guard !fila.isEmpty else {
            // Fim da fila: para na última, sem nada em andamento.
            player?.pause()
            player?.seek(to: .zero)
            emAndamento = false
            return
        }
        tocar(fila.removeFirst())
    }

    private func tocar(_ idx: Int, registrar: Bool = true) {
        guard faixas.indices.contains(idx) else { return }
        if registrar, let a = atualIdx, a != idx { historico.append(a) }
        atualIdx = idx
        emAndamento = true
        let item = AVPlayerItem(url: URL(fileURLWithPath: faixas[idx].caminho))
        NotificationCenter.default.removeObserver(self, name: AVPlayerItem.didPlayToEndTimeNotification, object: nil)
        NotificationCenter.default.addObserver(self, selector: #selector(fimDaFaixa(_:)),
                                               name: AVPlayerItem.didPlayToEndTimeNotification, object: item)
        if player == nil { player = AVPlayer() }
        player?.replaceCurrentItem(with: item)
        if let t = retomarEm.removeValue(forKey: idx) {
            player?.seek(to: CMTime(seconds: t, preferredTimescale: 600))
        }
        player?.play()
    }

    @objc private func fimDaFaixa(_ note: Notification) {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            if let f = self.atual { self.marcarOuvida(f) }
            self.tocarProxima()
            self.changed()
        }
    }

    private func marcarOuvida(_ f: Faixa) {
        guard !ouvidas.contains(f.caminho) else { return }
        ouvidas.insert(f.caminho)
        ordemOuvidas.append(f.caminho)
        if ordemOuvidas.count > Self.maxOuvidas {
            let sobra = ordemOuvidas.count - Self.maxOuvidas
            ordemOuvidas.prefix(sobra).forEach { ouvidas.remove($0) }
            ordemOuvidas.removeFirst(sobra)
        }
        salvarOuvidas()
    }

    private func desmarcar(_ caminhos: [String]) {
        let tirar = Set(caminhos)
        guard !tirar.isDisjoint(with: ouvidas) else { return }
        ouvidas.subtract(tirar)
        ordemOuvidas.removeAll { tirar.contains($0) }
        salvarOuvidas()
    }

    private func salvarOuvidas() {
        UserDefaults.standard.set(ordemOuvidas, forKey: Self.chaveOuvidas)
    }

    /// Saindo da faixa atual: conta como ouvida se passou da metade.
    private func marcarSeOuviu() {
        guard emAndamento, let f = atual, let p = player else { return }
        let pos = p.currentTime().seconds
        var total = p.currentItem?.duration.seconds ?? 0
        if !total.isFinite || total <= 0 { total = f.segundos }
        if pos.isFinite, total > 0, pos / total >= Self.fracaoOuvida { marcarOuvida(f) }
    }

    private func pararPlayer() {
        NotificationCenter.default.removeObserver(self, name: AVPlayerItem.didPlayToEndTimeNotification, object: nil)
        player?.pause()
        player?.replaceCurrentItem(with: nil)
        player = nil
        emAndamento = false
    }

    private func changed() {
        emitEvent(estado())
        onChange?()
    }

    func estado() -> [String: Any] {
        let posFila = Dictionary(uniqueKeysWithValues: fila.enumerated().map { ($1, $0 + 1) })
        var e: [String: Any] = [
            "type": "player_state",
            "carregado": carregado,
            "tocando": tocando,
            "em_andamento": emAndamento,
            "repetindo": repetindo,
            "faixa": (carregado && atualIdx != nil) ? (atualIdx! + 1) : 0,
            "posicao_s": max(0, player?.currentTime().seconds.isFinite == true
                             ? (player?.currentTime().seconds ?? 0) : 0),
            "a_seguir": fila.map { $0 + 1 },
            "faixas": faixas.enumerated().map { i, f in
                var d: [String: Any] = ["n": i + 1, "titulo": f.titulo, "categoria": f.categoria,
                                        "ouvida": ouvidas.contains(f.caminho)]
                if let k = posFila[i] { d["fila"] = k }
                return d
            },
        ]
        if let f = atual {
            e["titulo"] = f.titulo
            e["categoria"] = f.categoria
        }
        return e
    }
}

/// Um player só no processo: a ilha, o IPC e a sessão Live falam com ele.
let noticiasPlayer = NoticiasPlayer()

// MARK: - Musica do navegador (modelo A)

/// O "tocando agora" que o Rust escolhe do snapshot da extensao
/// (`ext_bridge::now_playing`) e manda em `music_state`. A extensao reporta a
/// cada ~24 s e a cada mudanca de aba: entre um snapshot e outro a posicao e
/// interpolada pelo relogio daqui.
struct MusicaAgora {
    let site: String
    let tabId: Int
    let fonte: String
    let titulo: String
    let artista: String
    let album: String
    var tocando: Bool
    var posicao: Double
    let duracao: Double
    let aoVivo: Bool
    let anuncio: Bool
    let videoId: String
    /// So o YouTube aceita comando da extensao.
    let controlavel: Bool
    var recebidoEm: CFTimeInterval

    func posicaoAgora(_ now: CFTimeInterval = CACurrentMediaTime()) -> Double {
        let p = tocando ? posicao + (now - recebidoEm) : posicao
        return duracao > 0 ? min(duracao, max(0, p)) : max(0, p)
    }

    func progresso(_ now: CFTimeInterval = CACurrentMediaTime()) -> CGFloat {
        guard duracao > 0, !aoVivo else { return 0 }
        return CGFloat(posicaoAgora(now) / duracao)
    }

    /// Segunda linha: artista · album (ou "Anuncio" enquanto o comercial passa).
    var subtitulo: String {
        if anuncio { return "Anúncio" }
        let partes = [artista, album].filter { !$0.isEmpty }
        return partes.isEmpty ? fonte : partes.joined(separator: " · ")
    }
}

final class MusicaDoNavegador {
    private(set) var atual: MusicaAgora?
    /// Avisado a cada mudanca (a ilha redesenha).
    var onChange: (() -> Void)?
    private var capas: [String: NSImage] = [:]
    private var baixando: Set<String> = []
    /// Miniatura que nao veio: nao tenta de novo a cada quadro.
    private var semCapa: Set<String> = []
    private static let maxCapas = 32

    var tocando: Bool { atual?.tocando ?? false }

    /// `music_state` do Rust (`nil` = nada tocando ou extensao desconectada).
    func aplicar(_ d: [String: Any]?) {
        guard let d else {
            atual = nil
            onChange?()
            return
        }
        func num(_ k: String) -> Double {
            (d[k] as? Double) ?? (d[k] as? Int).map(Double.init) ?? 0
        }
        func txt(_ k: String) -> String { ((d[k] as? String) ?? "").trimmingCharacters(in: .whitespacesAndNewlines) }
        atual = MusicaAgora(
            site: txt("site"),
            tabId: Int(num("tab_id")),
            fonte: txt("fonte"),
            titulo: txt("titulo"),
            artista: txt("artista"),
            album: txt("album"),
            tocando: (d["tocando"] as? Bool) ?? false,
            posicao: num("posicao"),
            duracao: num("duracao"),
            aoVivo: (d["ao_vivo"] as? Bool) ?? false,
            anuncio: (d["anuncio"] as? Bool) ?? false,
            videoId: txt("video_id"),
            controlavel: (d["controlavel"] as? Bool) ?? false,
            recebidoEm: CACurrentMediaTime()
        )
        onChange?()
    }

    /// Botao da ilha: alternar | proxima | anterior. Vai direto a extensao (o
    /// Rust repassa `music_cmd`), sem passar pelo chat. O play/pause muda AQUI na
    /// hora; o snapshot seguinte da extensao confirma (ou desfaz).
    func comando(_ acao: String) {
        guard var m = atual, m.controlavel else { return }
        let ext: String
        switch acao {
        case "alternar":
            ext = m.tocando ? "pause" : "resume"
            m.posicao = m.posicaoAgora()
            m.recebidoEm = CACurrentMediaTime()
            m.tocando.toggle()
            atual = m
        case "proxima": ext = "next"
        case "anterior": ext = "previous"
        default: return
        }
        emitEvent(["type": "music_cmd", "acao": ext, "tab_id": m.tabId, "video_id": m.videoId])
        onChange?()
    }

    /// Miniatura do YouTube (`mqdefault`, 16:9). Pede na primeira vez e devolve
    /// nil ate chegar; a ilha redesenha quando ela chega.
    func capa(_ m: MusicaAgora) -> NSImage? {
        let id = m.videoId
        guard !id.isEmpty, id.count <= 32,
              id.allSatisfy({ $0.isLetter || $0.isNumber || $0 == "-" || $0 == "_" })
        else { return nil }
        if let img = capas[id] { return img }
        baixar(id)
        return nil
    }

    /// Guarda os pixels da capa no tamanho original para os quadros da animação
    /// reutilizarem a imagem sem passar pelo decodificador JPEG.
    private static func capaDecodificada(_ data: Data) -> NSImage? {
        guard let original = NSImage(data: data) else { return nil }
        guard let image = original.cgImage(forProposedRect: nil, context: nil, hints: nil)
        else { return original }
        let colorSpace = image.colorSpace
        let rgbSpace = colorSpace?.model == .rgb ? colorSpace : CGColorSpace(name: CGColorSpace.sRGB)
        guard let rgbSpace,
              let context = CGContext(data: nil, width: image.width, height: image.height,
                                      bitsPerComponent: 8, bytesPerRow: 0,
                                      space: rgbSpace,
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
        else { return original }
        context.draw(image, in: CGRect(x: 0, y: 0, width: image.width, height: image.height))
        guard let decoded = context.makeImage() else { return original }
        return NSImage(cgImage: decoded, size: original.size)
    }

    private func baixar(_ id: String) {
        guard !baixando.contains(id), !semCapa.contains(id),
              let url = URL(string: "https://i.ytimg.com/vi/\(id)/mqdefault.jpg")
        else { return }
        baixando.insert(id)
        URLSession.shared.dataTask(with: url) { [weak self] data, resposta, _ in
            let ok = ((resposta as? HTTPURLResponse)?.statusCode ?? 0) == 200
            let img = ok ? data.flatMap(Self.capaDecodificada) : nil
            DispatchQueue.main.async {
                guard let self else { return }
                self.baixando.remove(id)
                guard let img else {
                    self.semCapa.insert(id)
                    return
                }
                if self.capas.count >= Self.maxCapas { self.capas.removeAll() }
                self.capas[id] = img
                self.onChange?()
            }
        }.resume()
    }
}

/// Uma fonte so no processo, como o `noticiasPlayer`.
let musica = MusicaDoNavegador()

/// O que a ilha mostra como midia: notícias, música do navegador ou nada.
enum MidiaDaIlha {
    case noticias, musica, nenhuma
}

/// Quem esta tocando ganha; as duas tocando, ganham as notícias (foi o Neo que
/// abriu, e a barra de musica "recolhe sozinha", como no protótipo). Nenhuma
/// tocando: notícias em andamento > musica > lista de notícias carregada. A
/// musica so existe no modelo A (Zen/Minimal) -- no Cyberpunk o resultado e o
/// de antes (`noticiasPlayer.carregado`).
func midiaDaIlha() -> MidiaDaIlha {
    let p = noticiasPlayer
    let m = islandTheme.modeloA ? musica.atual : nil
    if p.tocando { return .noticias }
    if let m, m.tocando { return .musica }
    if p.carregado && p.emAndamento { return .noticias }
    if m != nil { return .musica }
    return p.carregado ? .noticias : .nenhuma
}

// MARK: - Saudacao na ilha (neo-core presence-attention-plan.md §22)

/// Um pedido de saudacao do core (`payload.attention_island`), repassado pelo Rust.
struct IslandGreet {
    let id: String
    let text: String
    let holdS: Double
    let icon: String
    /// O nome no cabecalho: "Bom dia", o nome da rotina, "De volta".
    let title: String
    /// Botao do cabecalho: "news" = Ouvir (toca as noticias do dia). Vazio = a hora.
    let action: String
    let contactId: String
    let busyWaitS: Double
    let sessionId: String

    init?(_ root: [String: Any]) {
        guard let id = root["id"] as? String, !id.isEmpty,
              let text = (root["text"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines),
              !text.isEmpty else { return nil }
        self.id = id
        self.text = text
        holdS = max(1, (root["hold_s"] as? Double) ?? Double((root["hold_s"] as? Int) ?? 6))
        icon = (root["icon"] as? String) ?? "return"
        title = (root["title"] as? String) ?? "Neo"
        action = (root["action"] as? String) ?? ""
        contactId = (root["contact_id"] as? String) ?? ""
        busyWaitS = max(0, (root["busy_wait_s"] as? Double) ?? Double((root["busy_wait_s"] as? Int) ?? 60))
        sessionId = (root["session_id"] as? String) ?? ""
    }

    init(id: String, text: String, holdS: Double, icon: String, title: String = "Neo", action: String = "",
         contactId: String = "", busyWaitS: Double = 60, sessionId: String = "") {
        self.id = id; self.text = text; self.holdS = holdS; self.icon = icon; self.title = title
        self.action = action; self.contactId = contactId; self.busyWaitS = busyWaitS; self.sessionId = sessionId
    }
}

/// Onde fica cada peca, em coordenadas da view (flipped: y desce do topo).
/// Cabecalho = a faixa da camera: icone + nome na ponta esquerda; o botao (ou a
/// hora) e o x na ponta direita; o recorte no meio. O texto vai embaixo.
struct GreetLayout {
    static let icone: CGFloat = 20
    static let fechar: CGFloat = 20
    /// Distancia da borda da ilha ate o icone e ate o x.
    static let ponta: CGFloat = 14
    static let margem: CGFloat = 20
    static let textoMax: CGFloat = 380
    static let larguraMin: CGFloat = 250
    static let acimaDoTexto: CGFloat = 8
    static let abaixoDoTexto: CGFloat = 14
    /// Folga minima entre o conteudo de cada asa e o recorte.
    static let folgaCamera: CGFloat = 12

    let size: NSSize
    let faixa: CGFloat
    let core: CGFloat
    let iconRect: NSRect
    let titleRect: NSRect
    let closeRect: NSRect
    /// O "Ouvir" (com acao) ou a hora (sem).
    let actionRect: NSRect
    let textRect: NSRect

    static func fonte(_ tema: IslandTheme) -> NSFont {
        tema.modeloA ? NSFont.systemFont(ofSize: 13.5, weight: .regular) : CP.mono(13, .regular)
    }

    static func fonteTitulo(_ tema: IslandTheme) -> NSFont {
        tema.modeloA ? NSFont.systemFont(ofSize: 12, weight: .semibold) : CP.mono(11.5, .semibold)
    }

    static func fonteAcao(_ tema: IslandTheme) -> NSFont {
        tema.modeloA ? NSFont.systemFont(ofSize: 11.5, weight: .semibold) : CP.mono(11, .semibold)
    }

    static func fonteHora() -> NSFont { NSFont.monospacedDigitSystemFont(ofSize: 11.5, weight: .medium) }

    static func atributos(_ tema: IslandTheme) -> [NSAttributedString.Key: Any] {
        let p = NSMutableParagraphStyle()
        p.lineBreakMode = .byWordWrapping
        p.minimumLineHeight = 19
        p.maximumLineHeight = 19
        let cor = tema.id == .minimal ? ilhaCor(0xf4f4f5, 0.95) : NSColor.white.withAlphaComponent(0.93)
        return [.font: fonte(tema), .foregroundColor: cor, .paragraphStyle: p]
    }

    static func largura(_ s: String, _ f: NSFont) -> CGFloat {
        ceil((s as NSString).size(withAttributes: [.font: f]).width)
    }

    /// Largura do "Ouvir": play + texto, com respiro dos lados.
    static func larguraAcao(_ tema: IslandTheme) -> CGFloat { 9 + 7 + 5 + largura("Ouvir", fonteAcao(tema)) + 10 }

    /// `notch` nil (tela sem recorte): as duas asas ficam lado a lado, com uma folga no meio.
    init(greet: IslandGreet, hora: String, notch: NSSize?, tema: IslandTheme, telaLargura: CGFloat) {
        faixa = max(30, notch?.height ?? 32)
        core = notch?.width ?? 26
        let maxW = min(Self.textoMax, max(120, telaLargura - 80 - 2 * Self.margem))
        let caixa = (greet.text as NSString).boundingRect(
            with: NSSize(width: maxW, height: 10_000),
            options: [.usesLineFragmentOrigin, .usesFontLeading],
            attributes: Self.atributos(tema), context: nil)
        let textW = ceil(caixa.width), textH = ceil(caixa.height)
        let tituloW = min(120, Self.largura(greet.title, Self.fonteTitulo(tema)))
        let acaoW = greet.action.isEmpty ? Self.largura(hora, Self.fonteHora()) : Self.larguraAcao(tema)
        let asaEsq = Self.ponta + Self.icone + 7 + tituloW
        let asaDir = Self.ponta + Self.fechar + 8 + acaoW
        let asas = core + 2 * (max(asaEsq, asaDir) + Self.folgaCamera)
        let w = max(Self.larguraMin, asas, textW + 2 * Self.margem)
        size = NSSize(width: w, height: faixa + Self.acimaDoTexto + textH + Self.abaixoDoTexto)
        let meioY = faixa / 2
        iconRect = NSRect(x: Self.ponta, y: meioY - Self.icone / 2, width: Self.icone, height: Self.icone)
        titleRect = NSRect(x: iconRect.maxX + 7, y: meioY - 8, width: tituloW, height: 16)
        closeRect = NSRect(x: w - Self.ponta - Self.fechar, y: meioY - Self.fechar / 2,
                           width: Self.fechar, height: Self.fechar)
        let acaoH: CGFloat = greet.action.isEmpty ? 16 : 20
        actionRect = NSRect(x: closeRect.minX - 8 - acaoW, y: meioY - acaoH / 2, width: acaoW, height: acaoH)
        textRect = NSRect(x: Self.margem, y: faixa + Self.acimaDoTexto, width: w - 2 * Self.margem, height: textH)
    }
}

/// O desenho da saudacao, sempre no tamanho FINAL; quem a revela e a moldura
/// crescendo (como na ilha). As duas asas e o texto entram por tempo, na cascata do tema.
final class GreetView: NSView {
    var greet: IslandGreet?
    var layout: GreetLayout?
    var hora = ""
    var tema = islandTheme
    var revelarEm: CFTimeInterval?
    var esconderEm: CFTimeInterval?
    var hoverFechar = false
    var hoverAcao = false
    /// Quanto do tempo na tela ainda resta (1 = cheio): o anel em volta do x.
    var restante: CGFloat = 1
    /// Depois do "Ouvir": o botao vira um indicador girando ate o player responder.
    var preparando = false
    var preparandoDesde: CFTimeInterval = 0
    var onFechar: (() -> Void)?
    var onAbrir: (() -> Void)?
    var onAcao: (() -> Void)?

    override var isFlipped: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    static func simbolo(_ icon: String) -> String {
        switch icon {
        case "morning": return "sun.max.fill"
        case "routine": return "clock.arrow.circlepath"
        // Chamado de suporte (neo-core core/suporte/painel.py: ICONE_DA_ILHA).
        case "suporte": return "envelope.badge.fill"
        default: return "figure.walk.arrival"
        }
    }

    /// Quanto cada parte ja entrou (0...1): 0 = asa esquerda, 1 = texto, 2 = asa direita.
    private func entrada(_ i: Int, _ now: CFTimeInterval) -> CGFloat {
        guard let t0 = revelarEm else { return 0 }
        let atraso = tema.stagger.indices.contains(i) ? tema.stagger[i] : (tema.stagger.last ?? 0)
        let dur = max(0.01, tema.entryDuration)
        return ilhaEaseOut(CGFloat((now - t0 - atraso) / dur))
    }

    private func saida(_ now: CFTimeInterval) -> CGFloat {
        guard let t0 = esconderEm else { return 1 }
        return 1 - ilhaEaseOut(CGFloat((now - t0) / 0.16))
    }

    private var corTitulo: NSColor {
        tema.id == .minimal ? ilhaCor(0xf4f4f5, 0.9) : NSColor.white.withAlphaComponent(0.88)
    }

    override func draw(_ dirtyRect: NSRect) {
        guard let greet, let layout else { return }
        let now = CACurrentMediaTime()
        let fora = saida(now)

        // Asa esquerda: icone + nome, chegando da camera para a ponta.
        let pe = entrada(0, now)
        if pe > 0 {
            let a = pe * fora
            let dx = (1 - pe) * 10
            let r = layout.iconRect.offsetBy(dx: dx, dy: 0)
            tema.accentSoft.withAlphaComponent(tema.accentSoft.alphaComponent * a).setFill()
            NSBezierPath(ovalIn: r).fill()
            if let img = Self.imagem(greet.icon, tema: tema, tamanho: 10.5) {
                let sz = img.size
                img.draw(in: NSRect(x: r.midX - sz.width / 2, y: r.midY - sz.height / 2, width: sz.width, height: sz.height),
                         from: .zero, operation: .sourceOver, fraction: a, respectFlipped: true, hints: nil)
            } else {
                tema.accent.withAlphaComponent(a).setFill()
                NSBezierPath(ovalIn: r.insetBy(dx: 6, dy: 6)).fill()
            }
            let p = NSMutableParagraphStyle()
            p.lineBreakMode = .byTruncatingTail
            (greet.title as NSString).draw(in: layout.titleRect.offsetBy(dx: dx, dy: 0), withAttributes: [
                .font: GreetLayout.fonteTitulo(tema), .foregroundColor: corTitulo.withAlphaComponent(0.88 * a),
                .paragraphStyle: p,
            ])
        }

        // Texto: embaixo da faixa, descendo um pouco ao entrar.
        let pt = entrada(1, now)
        if pt > 0 {
            var attrs = GreetLayout.atributos(tema)
            if let cor = attrs[.foregroundColor] as? NSColor {
                attrs[.foregroundColor] = cor.withAlphaComponent(cor.alphaComponent * pt * fora)
            }
            let r = layout.textRect.offsetBy(dx: 0, dy: -(1 - pt) * tema.entryLift)
            (greet.text as NSString).draw(with: r, options: [.usesLineFragmentOrigin, .usesFontLeading],
                                          attributes: attrs, context: nil)
        }

        // Asa direita: o "Ouvir" (ou a hora) e o x com o anel do tempo.
        let pd = entrada(2, now)
        if pd > 0 {
            let a = pd * fora
            let dx = -(1 - pd) * 10
            desenharAcao(greet, layout.actionRect.offsetBy(dx: dx, dy: 0), alpha: a)
            desenharFechar(layout.closeRect.offsetBy(dx: dx, dy: 0), alpha: a)
        }
    }

    private func desenharAcao(_ greet: IslandGreet, _ r: NSRect, alpha a: CGFloat) {
        if preparando {
            // Indicador girando no lugar do "Ouvir", encostado no x.
            let c = NSPoint(x: r.maxX - 9, y: r.midY)
            let giro = CGFloat((CACurrentMediaTime() - preparandoDesde) * 300).truncatingRemainder(dividingBy: 360)
            let arco = NSBezierPath()
            arco.appendArc(withCenter: c, radius: 6.5, startAngle: giro, endAngle: giro + 270, clockwise: false)
            arco.lineWidth = 1.8
            arco.lineCapStyle = .round
            tema.accent.withAlphaComponent(0.9 * a).setStroke()
            arco.stroke()
            return
        }
        if greet.action.isEmpty {
            let p = NSMutableParagraphStyle()
            p.alignment = .right
            (hora as NSString).draw(in: r, withAttributes: [
                .font: GreetLayout.fonteHora(), .foregroundColor: NSColor.white.withAlphaComponent(0.42 * a),
                .paragraphStyle: p,
            ])
            return
        }
        let fundo = hoverAcao ? tema.accent : tema.accent.withAlphaComponent(0.88)
        fundo.withAlphaComponent(fundo.alphaComponent * a).setFill()
        NSBezierPath(roundedRect: r, xRadius: r.height / 2, yRadius: r.height / 2).fill()
        // play
        let tx = r.minX + 9, ty = r.midY
        let tri = NSBezierPath()
        tri.move(to: NSPoint(x: tx, y: ty - 4))
        tri.line(to: NSPoint(x: tx + 7, y: ty))
        tri.line(to: NSPoint(x: tx, y: ty + 4))
        tri.close()
        tema.ink.withAlphaComponent(a).setFill()
        tri.fill()
        let f = GreetLayout.fonteAcao(tema)
        let alturaTexto = ceil(f.ascender - f.descender)
        ("Ouvir" as NSString).draw(at: NSPoint(x: tx + 7 + 5, y: r.midY - alturaTexto / 2), withAttributes: [
            .font: f, .foregroundColor: tema.ink.withAlphaComponent(a),
        ])
    }

    private func desenharFechar(_ r: NSRect, alpha a: CGFloat) {
        NSColor.white.withAlphaComponent((hoverFechar ? 0.16 : 0.08) * a).setFill()
        NSBezierPath(ovalIn: r).fill()
        // Anel: o tempo que falta (parado enquanto o mouse esta em cima).
        if restante > 0.001 {
            let anel = NSBezierPath()
            let c = NSPoint(x: r.midX, y: r.midY)
            // flipped: -90 e o topo; o anel some no sentido horario.
            anel.appendArc(withCenter: c, radius: r.width / 2 - 0.75, startAngle: -90,
                           endAngle: -90 + 360 * restante, clockwise: false)
            anel.lineWidth = 1.5
            anel.lineCapStyle = .round
            tema.accent.withAlphaComponent(0.85 * a).setStroke()
            anel.stroke()
        }
        let x = NSBezierPath()
        let d = r.width * 0.18
        x.move(to: NSPoint(x: r.midX - d, y: r.midY - d)); x.line(to: NSPoint(x: r.midX + d, y: r.midY + d))
        x.move(to: NSPoint(x: r.midX + d, y: r.midY - d)); x.line(to: NSPoint(x: r.midX - d, y: r.midY + d))
        x.lineWidth = 1.5
        x.lineCapStyle = .round
        NSColor.white.withAlphaComponent((hoverFechar ? 1.0 : 0.62) * a).setStroke()
        x.stroke()
    }

    static func imagem(_ icon: String, tema: IslandTheme, tamanho: CGFloat) -> NSImage? {
        guard #available(macOS 12.0, *),
              let base = NSImage(systemSymbolName: simbolo(icon), accessibilityDescription: nil) else { return nil }
        let cfg = NSImage.SymbolConfiguration(pointSize: tamanho, weight: .semibold)
            .applying(NSImage.SymbolConfiguration(paletteColors: [tema.accent]))
        return base.withSymbolConfiguration(cfg)
    }

    /// O x e o "Ouvir" tem area de clique um pouco maior que o desenho.
    func sobreFechar(_ p: NSPoint) -> Bool {
        guard let layout else { return false }
        return layout.closeRect.insetBy(dx: -6, dy: -5).contains(p)
    }

    func sobreAcao(_ p: NSPoint) -> Bool {
        guard let layout, let greet, !greet.action.isEmpty, !preparando else { return false }
        return layout.actionRect.insetBy(dx: -4, dy: -5).contains(p)
    }

    override func mouseDown(with event: NSEvent) {
        let p = convert(event.locationInWindow, from: nil)
        if sobreFechar(p) {
            onFechar?()
        } else if sobreAcao(p) {
            onAcao?()
        } else {
            onAbrir?()
        }
    }
}

/// Mantem a saudacao centrada e encostada no topo enquanto a moldura cresce ou
/// encolhe (a view nao estica: e a moldura que a revela).
final class GreetContainer: NSView {
    weak var greetView: NSView?

    override func resizeSubviews(withOldSize oldSize: NSSize) {
        guard let v = greetView else { return super.resizeSubviews(withOldSize: oldSize) }
        let s = v.frame.size
        v.setFrameOrigin(NSPoint(x: (bounds.width - s.width) / 2, y: bounds.height - s.height))
    }
}

/// A saudacao curta: um painel proprio por cima da ilha. Nasce do tamanho ATUAL
/// da ilha (preto sobre preto: parece a ilha crescendo), mostra o cabecalho nas
/// asas do recorte e o texto embaixo, espera o tempo de leitura (o mouse em cima
/// pausa) e volta ao tamanho da ilha antes de sumir. A maquina de estados da ilha
/// nao muda: enquanto a saudacao esta na tela, so o hover dela fica suspenso.
///
/// Live aberto ou ilha em uso: espera ate `busyWaitS`; passou, devolve
/// `declined` e o Rust mostra o popup. Responde `shown`/`queued`/`declined` pelo
/// IPC para o Rust nunca deixar a saudacao sumir.
final class GreetController {
    private enum Fase { case oculta, abrindo, mostrando, fechando }

    private let panel: NSPanel
    private let container: GreetContainer
    private let view: GreetView
    private var fase: Fase = .oculta
    private var atual: IslandGreet?
    private var fila: [(IslandGreet, TimeInterval)] = []
    private var timer: Timer?
    private var fimEm: TimeInterval = 0
    private var restante: TimeInterval = 0
    private var pausada = false
    /// "Ouvir" clicado: a saudacao fica em "Preparando…" ate o `greet_done` (ou o prazo).
    private var aguardandoAcao = false
    private var prazoAcao: TimeInterval = 0
    /// Sem resposta do player neste tempo, a saudacao fecha sozinha.
    private let esperaAcaoMax: TimeInterval = 60

    /// Live ligado, ilha aberta pelo mouse ou turno digitado em voo.
    var ilhaOcupada: () -> Bool = { false }
    /// Ilha recolhida por tela cheia.
    var ilhaEscondida: () -> Bool = { false }
    /// O quadro atual da ilha (de onde a saudacao nasce e para onde volta).
    var quadroDaIlha: () -> NSRect? = { nil }

    var visivel: Bool { fase != .oculta }

    init() {
        panel = NeoInputPanel(contentRect: NSRect(x: 0, y: 0, width: 138, height: 30),
                              styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        container = GreetContainer(frame: NSRect(x: 0, y: 0, width: 138, height: 30))
        container.wantsLayer = true
        container.layer?.masksToBounds = true
        container.layer?.maskedCorners = [.layerMinXMinYCorner, .layerMaxXMinYCorner]
        view = GreetView(frame: container.bounds)
        container.addSubview(view)
        container.greetView = view
        panel.contentView = container
        panel.isFloatingPanel = true
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.statusBar.rawValue + 1)
        panel.backgroundColor = .clear
        panel.isOpaque = false
        panel.hasShadow = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary]
        view.onFechar = { [weak self] in self?.fechar() }
        view.onAbrir = { [weak self] in
            guard let self, let g = self.atual else { return }
            emitEvent(["type": "greet_open", "id": g.id, "session_id": g.sessionId])
            self.fechar()
        }
        view.onAcao = { [weak self] in
            guard let self, let g = self.atual, !g.action.isEmpty, !self.aguardandoAcao else { return }
            emitEvent(["type": "greet_action", "id": g.id, "action": g.action, "contact_id": g.contactId])
            // O player baixa as faixas que faltarem antes de tocar: a saudacao avisa
            // em vez de sumir, e fecha quando o audio comecar (27/11: ~20 s mudos).
            self.aguardandoAcao = true
            self.prazoAcao = CACurrentMediaTime() + self.esperaAcaoMax
            self.trocarTexto("Preparando as notícias, só um momento…", preparando: true)
        }
    }

    private func status(_ g: IslandGreet, _ s: String) {
        emitEvent(["type": "greet_status", "id": g.id, "status": s])
    }

    func mostrar(_ g: IslandGreet) {
        if ilhaEscondida() { status(g, "declined"); return }
        if visivel || ilhaOcupada() {
            fila.append((g, CACurrentMediaTime()))
            status(g, "queued")
            ligarTimer()
            return
        }
        abrir(g)
    }

    private func tela() -> NSScreen? {
        if let q = quadroDaIlha(), let s = NSScreen.screens.first(where: { $0.frame.intersects(q) }) { return s }
        return NSScreen.main
    }

    static func horaAgora() -> String {
        let f = DateFormatter()
        f.dateFormat = "HH:mm"
        return f.string(from: Date())
    }

    private func abrir(_ g: IslandGreet) {
        guard let screen = tela() else { status(g, "declined"); return }
        let tema = islandTheme
        let hora = Self.horaAgora()
        let layout = GreetLayout(greet: g, hora: hora, notch: NotchGeometry.size(on: screen), tema: tema,
                                 telaLargura: screen.frame.width)
        atual = g
        fase = .abrindo
        pausada = false
        aguardandoAcao = false
        view.preparando = false
        view.tema = tema
        view.greet = g
        view.hora = hora
        view.layout = layout
        view.revelarEm = nil
        view.esconderEm = nil
        view.hoverFechar = false
        view.hoverAcao = false
        view.restante = 1
        view.setFrameSize(layout.size)
        container.layer?.backgroundColor = tema.shell.cgColor

        let inicio = quadroDaIlha() ?? Self.quadro(NSSize(width: 138, height: 30), on: screen)
        let alvo = Self.quadro(layout.size, on: screen)
        panel.setFrame(inicio, display: false)
        container.resizeSubviews(withOldSize: inicio.size)
        raio(tema.modeloA ? tema.pillRadius : 11, duracao: nil, curva: nil)
        panel.orderFrontRegardless()
        status(g, "shown")

        let cresce = tema.modeloA ? tema.growDuration : 0.34
        let curva = tema.modeloA ? tema.growCurve : CAMediaTimingFunction(controlPoints: 0.34, 1.32, 0.64, 1)
        raio(tema.modeloA ? tema.peekRadius : 16, duracao: cresce, curva: curva)
        NSAnimationContext.runAnimationGroup { ctx in
            ctx.duration = cresce
            ctx.timingFunction = curva
            panel.animator().setFrame(alvo, display: true)
        }
        let agora = CACurrentMediaTime()
        view.revelarEm = agora + cresce * 0.55
        fimEm = agora + cresce * 0.55 + tema.entryTotal + g.holdS
        ligarTimer()
    }

    /// Resposta do "Ouvir" (`greet_done`): ok = o player comecou (a pilula dele
    /// assume a ilha); erro = o motivo na propria saudacao por alguns segundos.
    func concluir(id: String, ok: Bool, message: String) {
        guard let g = atual, g.id == id, aguardandoAcao else { return }
        aguardandoAcao = false
        if ok {
            fechar()
            return
        }
        let motivo = message.trimmingCharacters(in: .whitespacesAndNewlines)
        trocarTexto(motivo.isEmpty ? "Não consegui tocar as notícias agora." : "Não consegui tocar as notícias: \(motivo)",
                    preparando: false, semAcao: true)
        pausada = false
        fimEm = CACurrentMediaTime() + 5
    }

    /// Troca o texto da saudacao aberta (mesmo cabecalho) e ajusta a moldura ao novo tamanho.
    private func trocarTexto(_ texto: String, preparando: Bool, semAcao: Bool = false) {
        guard let g = view.greet, let screen = tela() else { return }
        let novo = IslandGreet(id: g.id, text: texto, holdS: g.holdS, icon: g.icon, title: g.title,
                               action: semAcao ? "" : g.action, contactId: g.contactId,
                               busyWaitS: g.busyWaitS, sessionId: g.sessionId)
        let layout = GreetLayout(greet: novo, hora: view.hora, notch: NotchGeometry.size(on: screen),
                                 tema: view.tema, telaLargura: screen.frame.width)
        view.greet = novo
        view.layout = layout
        view.preparando = preparando
        view.preparandoDesde = CACurrentMediaTime()
        view.hoverAcao = false
        view.setFrameSize(layout.size)
        container.resizeSubviews(withOldSize: container.bounds.size)
        let alvo = Self.quadro(layout.size, on: screen)
        NSAnimationContext.runAnimationGroup { ctx in
            ctx.duration = 0.28
            ctx.timingFunction = CAMediaTimingFunction(controlPoints: 0.22, 1, 0.36, 1)
            panel.animator().setFrame(alvo, display: true)
        }
    }

    func fechar() {
        guard fase == .abrindo || fase == .mostrando else { return }
        aguardandoAcao = false
        fase = .fechando
        view.esconderEm = CACurrentMediaTime()
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.17) { [weak self] in
            guard let self, self.fase == .fechando, let screen = self.tela() else { return }
            let tema = islandTheme
            let destino = self.quadroDaIlha() ?? Self.quadro(NSSize(width: 138, height: 30), on: screen)
            let curva = CAMediaTimingFunction(controlPoints: 0.4, 0, 0.2, 1)
            self.raio(tema.modeloA ? tema.pillRadius : 11, duracao: 0.3, curva: curva)
            NSAnimationContext.runAnimationGroup({ ctx in
                ctx.duration = 0.3
                ctx.timingFunction = curva
                self.panel.animator().setFrame(destino, display: true)
            }, completionHandler: { [weak self] in
                guard let self, self.fase == .fechando else { return }
                self.panel.orderOut(nil)
                self.fase = .oculta
                self.atual = nil
                self.proxima()
            })
        }
    }

    /// A proxima da fila, se a ilha estiver livre; a que esperou demais vai para o popup.
    private func proxima() {
        let agora = CACurrentMediaTime()
        fila.removeAll { item in
            let venceu = agora - item.1 > item.0.busyWaitS
            if venceu { status(item.0, "declined") }
            return venceu
        }
        guard !visivel, !fila.isEmpty else { return }
        if ilhaEscondida() {
            for (g, _) in fila { status(g, "declined") }
            fila.removeAll()
            return
        }
        guard !ilhaOcupada() else { return }
        abrir(fila.removeFirst().0)
    }

    private func ligarTimer() {
        guard timer == nil else { return }
        let t = Timer(timeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in self?.tick() }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    private func tick() {
        let agora = CACurrentMediaTime()
        switch fase {
        case .oculta:
            proxima()
            if fase == .oculta && fila.isEmpty {
                timer?.invalidate()
                timer = nil
            }
            return
        case .abrindo:
            if let t0 = view.revelarEm, agora >= t0 + islandTheme.entryTotal { fase = .mostrando }
        case .mostrando:
            let p = NSEvent.mouseLocation
            let sobre = panel.frame.contains(p)
            if aguardandoAcao {
                // "Preparando…": nao fecha pelo tempo, so pela resposta (ou pelo prazo).
                let local = NSPoint(x: p.x - panel.frame.minX - view.frame.minX, y: panel.frame.maxY - p.y)
                let hf = sobre && view.sobreFechar(local)
                if hf != view.hoverFechar { view.hoverFechar = hf }
                view.restante = 0
                if agora >= prazoAcao { fechar() }
                break
            }
            if sobre && !pausada {
                pausada = true
                restante = max(0, fimEm - agora)
            } else if !sobre && pausada {
                pausada = false
                fimEm = agora + max(1.2, restante)
            }
            let local = NSPoint(x: p.x - panel.frame.minX - view.frame.minX, y: panel.frame.maxY - p.y)
            let hf = sobre && view.sobreFechar(local)
            let ha = sobre && view.sobreAcao(local)
            if hf != view.hoverFechar { view.hoverFechar = hf }
            if ha != view.hoverAcao { view.hoverAcao = ha }
            if let g = atual, g.holdS > 0 {
                let falta = pausada ? restante : max(0, fimEm - agora)
                view.restante = CGFloat(min(1, falta / max(g.holdS, falta)))
            }
            if !pausada && agora >= fimEm { fechar() }
        case .fechando:
            break
        }
        view.needsDisplay = true
    }

    private func raio(_ r: CGFloat, duracao: Double?, curva: CAMediaTimingFunction?) {
        guard let layer = container.layer else { return }
        if let duracao {
            let anim = CABasicAnimation(keyPath: "cornerRadius")
            anim.fromValue = layer.presentation()?.cornerRadius ?? layer.cornerRadius
            anim.toValue = r
            anim.duration = duracao
            anim.timingFunction = curva
            layer.add(anim, forKey: "cornerRadius")
        }
        layer.cornerRadius = r
    }

    private static func quadro(_ size: NSSize, on screen: NSScreen) -> NSRect {
        NSRect(x: screen.frame.midX - size.width / 2, y: screen.frame.maxY - size.height,
               width: size.width, height: size.height)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var controller: NotchController?
    private var greet: GreetController?
    private var liveChip: LiveChipController?
    private var liveSession: LiveSession?
    /// Sensores de presenca (F0 do presence-attention-plan: so mede).
    private var presence: PresenceMonitor?
    /// Tracks whether the in-flight agent turn came from the Live chip or the
    /// notch island, so the answer is routed back to the right surface.
    private var pendingFromLive = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.accessory)
        guard let screen = NSScreen.main else { return }
        let controller = NotchController(screen: screen)
        self.controller = controller
        controller.start()
        let greet = GreetController()
        greet.ilhaOcupada = { [weak controller] in controller?.ocupadaParaSaudacao ?? false }
        greet.ilhaEscondida = { [weak controller] in controller?.escondidaPorTelaCheia ?? false }
        greet.quadroDaIlha = { [weak controller] in controller?.quadro }
        controller.saudacaoNaTela = { [weak greet] in greet?.visivel ?? false }
        self.greet = greet
        controller.onPrompt = { [weak self] text in
            // Prompt digitado na ilha: nunca e transcricao, entao nao leva `source`.
            self?.submitPrompt(text, fromLive: false, fromVoice: false)
        }
        controller.onLiveStop = { [weak self] in
            // Mesma saida do X do chip: encerra a sessao NATIVA e avisa o webview
            // (o Rust reemite `live-close-requested`), porque o Modo Live pode ter
            // sido aberto la dentro -- e ai a ilha e o unico controle na tela.
            emitEvent(["type": "live_close"])
            self?.liveSession?.stop()
            self?.controller?.setLive(false, source: "app")
        }

        let chip = LiveChipController()
        liveChip = chip
        let session = LiveSession(chip: chip)
        session.onPrompt = { [weak self] text, raw in
            // sessao Live: sempre microfone
            self?.submitPrompt(text, fromLive: true, fromVoice: true, asrRaw: raw)
        }
        session.onStateChanged = { [weak self] active, state in
            self?.controller?.setLive(active, source: "native", state: state)
        }
        session.onLevel = { [weak self] level in
            self?.controller?.setLiveLevel(level)
        }
        liveSession = session

        let presence = PresenceMonitor()
        presence.neoLive = { [weak self] in
            (self?.liveSession?.isActive ?? false) || (self?.controller?.isLive ?? false)
        }
        self.presence = presence

        emitEvent(["type": "ready"])
        presence.start()
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            self?.readLoop()
        }
    }

    private func submitPrompt(_ text: String, fromLive: Bool, fromVoice: Bool,
                              asrRaw: String? = nil) {
        pendingFromLive = fromLive
        // `source` marca a ENTRADA como transcricao de audio: o notch tambem tem
        // campo de texto, e so o turno que saiu do microfone ganha a tolerancia a
        // erro de ASR no neo-core (voice-input-normalization-plan.md §3).
        var event: [String: Any] = ["type": "prompt", "text": text]
        if fromVoice {
            event["source"] = "voice"
            if let raw = asrRaw, !raw.isEmpty { event["raw_text"] = raw }
        }
        emitEvent(event)
    }

    private func readLoop() {
        while let line = readLine(strippingNewline: true) {
            guard let data = line.data(using: .utf8),
                  let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
                  let type = root["type"] as? String else { continue }
            DispatchQueue.main.async { [weak self] in
                self?.handle(type: type, root: root)
            }
        }
    }

    private func handle(type: String, root: [String: Any]) {
        guard let controller else { return }
        switch type {
        case "config":
            if let v = root["voice"] as? [String: Any] {
                var cfg = VoiceConfig()
                if let s = v["wsBaseUrl"] as? String, !s.isEmpty { cfg.wsBaseUrl = s }
                cfg.apiKey = v["apiKey"] as? String
                cfg.voice = v["voice"] as? String
                if let b = v["backend"] as? String, !b.isEmpty { cfg.backend = b }
                cfg.language = v["language"] as? String
                cfg.benchTiming = v["benchTiming"] as? Bool ?? false
                if let t = v["idleTimeoutS"] as? Double { cfg.idleTimeoutS = max(0, t) }
                cfg.inputDeviceName = (v["inputDeviceName"] as? String)
                    .flatMap { $0.isEmpty ? nil : $0 }
                liveSession?.applyVoiceConfig(cfg)
            }
        case "crew_inbox":
            let items = (root["notifications"] as? [[String: Any]]) ?? []
            controller.setCrewNotifications(items.map(Self.parseNotification))
        case "notification":
            if let n = root["notification"] as? [String: Any] {
                controller.addNotification(Self.parseNotification(n))
            }
        case "agent_complete":
            let text = (root["text"] as? String) ?? ""
            let voice = root["voice"] as? [String: Any]
            if pendingFromLive {
                liveSession?.agentComplete(text: text, voice: voice)
            } else {
                controller.agentComplete(text: text)
            }
        case "agent_error":
            let message = (root["message"] as? String) ?? "Falha ao processar."
            if pendingFromLive {
                liveSession?.agentError(message)
            } else {
                controller.agentError(message)
            }
        case "live_start":
            // Com `greeting` (fila de atencao em modo voice, presence-attention
            // §18): o Neo puxa o papo -- fala a saudacao e ja fica escutando.
            if let g = root["greeting"] as? [String: Any],
               let text = g["text"] as? String,
               !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                liveSession?.greet(text)
            } else {
                liveSession?.start()
            }
        case "live_stop":
            liveSession?.stop()
        case "live_ui":
            // Modo Live aberto DENTRO do app (overlay do webview). A sessao nao e
            // nossa, mas a notch e a mesma: acende as asas para o mic e o stop
            // existirem tambem quando a janela e que esta ouvindo.
            controller.setLive((root["active"] as? Bool) ?? false,
                               source: "app",
                               state: root["state"] as? String)
            // O nivel vem do MICROFONE DO WEBVIEW (a captura e dele nessa
            // sessao). Sem isto o medidor da ilha ficava parado no piso
            // enquanto o equalizador do app dancava com a voz.
            if let level = root["level"] as? Double {
                controller.setLiveLevel(CGFloat(max(0, min(1, level))))
            }
        case "player_load":
            // Faixas já no cache local (o Rust baixou). Lista vazia não apaga o
            // que está tocando: só devolve o estado, para o pedido não ficar mudo.
            let lista = ((root["faixas"] as? [[String: Any]]) ?? []).compactMap { d -> NoticiasPlayer.Faixa? in
                guard let caminho = d["caminho"] as? String, !caminho.isEmpty else { return nil }
                return NoticiasPlayer.Faixa(
                    caminho: caminho,
                    titulo: (d["titulo"] as? String) ?? "",
                    categoria: (d["categoria"] as? String) ?? "",
                    segundos: (d["segundos"] as? Double) ?? 0
                )
            }
            if lista.isEmpty {
                emitEvent(noticiasPlayer.estado())
            } else {
                noticiasPlayer.load(lista, inicio: (root["inicio"] as? Int) ?? 0,
                                    incluirOuvidas: (root["incluir_ouvidas"] as? Bool) ?? false)
            }
        case "player_cmd":
            noticiasPlayer.comando((root["acao"] as? String) ?? "estado",
                                   faixa: root["faixa"] as? Int,
                                   faixas: (root["faixas"] as? [Int]) ?? [],
                                   onde: root["onde"] as? String)
        case "presence_config":
            presence?.apply(root)
        case "island_theme":
            // Tema da ilha (painel de Configuracoes): redesenha na hora.
            let id = IslandThemeId(rawValue: (root["theme"] as? String) ?? "") ?? .cyberpunk
            guard id != islandTheme.id else { break }
            islandTheme = IslandTheme.forId(id)
            controller.aplicarTema()
            liveChip?.aplicarTema()
        case "greet":
            // Saudacao curta do core (presence-attention §22): na ilha, ou
            // `declined` de volta para o Rust mostrar o popup.
            if let g = IslandGreet(root) {
                greet?.mostrar(g)
            }
        case "greet_done":
            // O "Ouvir" da saudacao terminou: o player comecou (fecha) ou falhou (mostra).
            greet?.concluir(id: (root["id"] as? String) ?? "", ok: (root["ok"] as? Bool) ?? false,
                            message: (root["message"] as? String) ?? "")
        case "music_state":
            // "Tocando agora" da extensao do navegador (barra do modelo A).
            musica.aplicar(root["musica"] as? [String: Any])
        case "live_interrupt":
            // "pare": the Live chip has priority; when it has nothing to stop,
            // the island surface (typed/mic prompt being spoken or thought)
            // takes the interrupt instead.
            if liveSession?.interrupt() != true {
                _ = controller.interruptTurn()
            }
        default:
            break
        }
    }

    private static func parseNotification(_ n: [String: Any]) -> NotchNotification {
        let id = (n["id"] as? String) ?? UUID().uuidString
        let title = (n["title"] as? String) ?? "Notificação"
        let subtitle = (n["description"] as? String) ?? (n["body"] as? String) ?? ""
        let kindRaw = ((n["kind"] as? String) ?? "").lowercased()
        let chatLike = kindRaw.contains("message") || kindRaw.contains("chat")
            || kindRaw.contains("whatsapp") || kindRaw.contains("dm")
        let kind = chatLike ? "chat" : "spark"
        let createdAt: TimeInterval = (n["created_at_unix"] as? Double)
            ?? (n["created_at_unix"] as? Int).map(Double.init)
            ?? Date().timeIntervalSince1970
        var primaryAction: String?
        var botoes: [String] = []
        if let actions = n["actions"] as? [[String: Any]], let first = actions.first {
            primaryAction = first["action_type"] as? String
            botoes = actions.compactMap { $0["action_type"] as? String }.filter { acoesDeDecisao.contains($0) }
        }
        if !botoes.isEmpty { primaryAction = nil }
        let linhas = subtitle.split(separator: "\n").map { String($0).trimmingCharacters(in: .whitespaces) }.filter { !$0.isEmpty }
        return NotchNotification(
            id: id,
            kind: kind,
            title: title,
            subtitle: subtitle,
            createdAt: createdAt,
            primaryAction: primaryAction,
            botoesDecisao: Array(botoes.prefix(2)),
            detalhe: linhas.count > 1 && !linhas[1].hasPrefix("⚠️") ? linhas[1] : "",
            aviso: linhas.first(where: { $0.hasPrefix("⚠️") }) ?? "",
            expiraEm: instanteDeExpiracao(n)
        )
    }
}

/// `payload.expira_em` do card de liberação ("2026-12-07T02:09:38.762187", UTC sem sufixo).
private func instanteDeExpiracao(_ n: [String: Any]) -> TimeInterval? {
    guard let payload = n["payload"] as? [String: Any], var texto = payload["expira_em"] as? String,
          !texto.isEmpty else { return nil }
    if let ponto = texto.firstIndex(of: ".") {
        let resto = texto[texto.index(after: ponto)...]
        let digitos = resto.prefix(while: { $0.isNumber })
        let sufixo = resto.dropFirst(digitos.count)
        texto = String(texto[..<ponto]) + "." + String(digitos.prefix(3)).padding(toLength: 3, withPad: "0", startingAt: 0) + sufixo
    }
    let temFuso = texto.hasSuffix("Z") || texto.dropFirst(10).contains("+") || texto.dropFirst(10).contains("-")
    if !temFuso { texto += "Z" }
    let f = ISO8601DateFormatter()
    f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
    if let d = f.date(from: texto) { return d.timeIntervalSince1970 }
    f.formatOptions = [.withInternetDateTime]
    return f.date(from: texto)?.timeIntervalSince1970
}

#if NEO_NOTCH_PLAYBACK_BENCH
let arguments = CommandLine.arguments
if arguments.dropFirst().first == "--bench-playback" {
    guard arguments.count == 6, let gain = Float(arguments[5]), (0...1).contains(gain) else {
        logErr("Uso: --bench-playback URL BACKEND TEXTO GANHO (0 a 1)")
        exit(2)
    }
    let voice = VoiceController()
    voice.cfg.wsBaseUrl = arguments[2]
    voice.cfg.backend = arguments[3]
    voice.cfg.benchTiming = true
    voice.onSpeakingChanged = { [weak voice] speaking in
        if !speaking { exit(voice?.playbackBenchRendered == true ? 0 : 1) }
    }
    DispatchQueue.main.asyncAfter(deadline: .now() + 30) { exit(1) }
    voice.startPlaybackBench(text: arguments[4], gain: gain)
    withExtendedLifetime(voice) { RunLoop.main.run() }
    exit(1)
}
#endif

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
app.run()
