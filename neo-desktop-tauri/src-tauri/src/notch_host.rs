//! Native macOS notch island host (`NeoNotchHost`).
//!
//! The host is a separate Swift process that draws the Dynamic-Island-style
//! pill/peek/expanded surface. This module owns its lifecycle and the
//! bidirectional JSON-line IPC bridge over the child's stdin/stdout, mirroring
//! the pattern used by `notifications` for `NeoNotificationHost`.
//!
//! Rust -> notch (stdin):
//!   {"type":"config","voice":{...}}            voice ws config for STT/TTS
//!   {"type":"notification","notification":{…}} a real notification to list
//!   {"type":"agent_complete","text":…,"voice":…} final agent answer (+TTS voice)
//!   {"type":"agent_error","message":…}         agent turn failed
//!   {"type":"live_ui","active":…,"state":…,"level":…}
//!                                             Modo Live aberto DENTRO do app: acende
//!                                             as asas (mic + stop) da ilha e alimenta
//!                                             o medidor com o VU do webview
//!   {"type":"player_load","faixas":[{caminho,titulo,categoria,segundos}],"inicio":0}
//!                                             player de notícias: toca estas faixas
//!                                             (já no cache local; services/noticias_player.rs)
//!   {"type":"player_cmd","acao":…,"faixa":N}  pausar | continuar | proxima | anterior |
//!                                             faixa | parar | estado
//!   {"type":"presence_config","sample_s","idle_sample_s","idle_emit_s","heartbeat_s"}
//!                                             amostragem dos sensores de presença; vem
//!                                             do `[presence]` do neo.toml, pela resposta
//!                                             do core (services/presence.rs)
//!   {"type":"island_theme","theme":"cyberpunk"|"zen"|"minimal"}
//!                                             tema da ilha (services/island_theme.rs):
//!                                             na subida e a cada troca no painel
//!   {"type":"greet","id","text","hold_s","icon","title","action","contact_id","busy_wait_s","session_id"}
//!                                              saudação curta na ilha (neo-core
//!                                              presence-attention §22)
//!   {"type":"greet_done","id","ok","message"} o "Ouvir" da saudação terminou
//!                                              (ok = o player começou)
//!   {"type":"music_state","musica":{…}|null}  o "tocando agora" da extensão de
//!                                             navegador (ext_bridge::now_playing),
//!                                             a barra de música do modelo A
//!
//! notch -> Rust (stdout):
//!   {"type":"ready"}                            host booted; reply with config
//!   {"type":"prompt","text":…,"source":"voice","raw_text":…,"asr_engine":…}
//!                                               run the full agent for this text
//!                                               (`source` só vem quando o texto
//!                                                saiu do microfone/STT)
//!   {"type":"live_request"}                     o mic da ilha pediu Modo Live:
//!                                               abre o modal na janela se ela estiver
//!                                               na tela, senao sobe o chip nativo
//!   {"type":"notification_action","notification_id":…,"action_type":…,"payload":…}
//!   {"type":"notification_dismiss","notification_id":…}
//!   {"type":"greet_status","id":…,"status":"shown"|"queued"|"declined"}
//!   {"type":"greet_open","id":…,"session_id":…}  clique na saudação: abre o bloco
//!   {"type":"greet_action","id":…,"action":"news","contact_id":…}  o "Ouvir" da saudação
//!   {"type":"player_state","carregado","tocando","faixa","titulo","categoria","posicao_s","faixas":[…]}
//!                                               depois de cada comando, troca de faixa ou
//!                                               clique na ilha; responde o pedido pendente
//!                                               da tool `player_noticias`, se houver
//!   {"type":"presence","event":…,"ts":…,"idle_s":…,"context":{…}}
//!                                               sensor de presença (unlock, lock, tela,
//!                                               sono, ociosidade, mic, tela cheia):
//!                                               vai ao core por services/presence.rs
//!   {"type":"music_cmd","acao":"pause"|"resume"|"next"|"previous","tab_id":N,"video_id":…}
//!                                               botões da barra de música da ilha:
//!                                               vão direto à extensão (sem LLM)

#[cfg(target_os = "macos")]
use std::sync::Mutex;

#[cfg(target_os = "macos")]
pub struct NotchHostState {
    pub child: Mutex<Option<std::process::Child>>,
}

#[cfg(target_os = "macos")]
impl Default for NotchHostState {
    fn default() -> Self {
        Self {
            child: Mutex::new(None),
        }
    }
}

/// A mensagem `greet` para a ilha, a partir de `payload.attention_island` do
/// contato (neo-core core/attention/island.py). `None` = não é saudação de ilha.
pub(crate) fn greet_message(
    notification: &crate::notifications::types::NeoNotification,
) -> Option<serde_json::Value> {
    let id = notification.id.as_deref().map(str::trim).filter(|s| !s.is_empty())?;
    let payload = notification.payload.as_ref()?;
    let island = payload.get("attention_island")?;
    let text = island.get("text")?.as_str().map(str::trim).filter(|s| !s.is_empty())?;
    let session_id = payload.get("session_id").and_then(|v| v.as_str()).unwrap_or_default();
    Some(serde_json::json!({
        "type": "greet",
        "id": id,
        "text": text,
        "hold_s": island.get("hold_s").and_then(|v| v.as_f64()).unwrap_or(6.0),
        "icon": island.get("icon").and_then(|v| v.as_str()).unwrap_or("return"),
        "busy_wait_s": island.get("busy_wait_s").and_then(|v| v.as_f64()).unwrap_or(60.0),
        "title": island.get("title").and_then(|v| v.as_str()).unwrap_or("Neo"),
        "action": island.get("action").and_then(|v| v.as_str()).unwrap_or_default(),
        "contact_id": island.get("contact_id").and_then(|v| v.as_str()).unwrap_or_default(),
        "session_id": session_id,
    }))
}

#[cfg(test)]
mod greet_message_tests {
    use super::greet_message;
    use crate::notifications::types::NeoNotification;

    fn notif(payload: serde_json::Value) -> NeoNotification {
        serde_json::from_value(serde_json::json!({
            "id": "a8dac1b0", "kind": "chat_message", "title": "Neo", "body": "Bom dia, Daniel.",
            "payload": payload,
        }))
        .unwrap()
    }

    #[test]
    fn saudacao_do_core_vira_mensagem_da_ilha() {
        let n = notif(serde_json::json!({
            "session_id": "306d6a51",
            "attention_island": {"text": " Bom dia, Daniel. ", "hold_s": 8.4, "icon": "morning", "busy_wait_s": 60.0,
                                 "title": "Bom dia", "action": "news", "contact_id": "c1"},
        }));
        let m = greet_message(&n).unwrap();
        assert_eq!(m["type"], "greet");
        assert_eq!(m["id"], "a8dac1b0");
        assert_eq!(m["text"], "Bom dia, Daniel.");
        assert_eq!(m["hold_s"], 8.4);
        assert_eq!(m["icon"], "morning");
        assert_eq!(m["session_id"], "306d6a51");
        assert_eq!(m["title"], "Bom dia");
        assert_eq!(m["action"], "news");
        assert_eq!(m["contact_id"], "c1");
    }

    #[test]
    fn sem_attention_island_nao_e_saudacao() {
        assert!(greet_message(&notif(serde_json::json!({"session_id": "s"}))).is_none());
        assert!(greet_message(&notif(serde_json::json!({"attention_island": {"text": "  "}}))).is_none());
        assert!(greet_message(&notif(serde_json::Value::Null)).is_none());
    }
}

#[cfg(target_os = "macos")]
mod imp {
    use crate::commands;
    use crate::notifications::types::NeoNotification;
    use crate::services::ai_agent::VoiceInput;
    use log::{info, warn};
    use std::io::{BufRead, BufReader, Write};
    use std::process::{ChildStdin, ChildStdout, Command, Stdio};
    use std::sync::atomic::{AtomicBool, Ordering};
    use std::sync::{Arc, Mutex, OnceLock};
    use tauri::{AppHandle, Emitter, Manager};

    use super::{greet_message, NotchHostState};

    struct NotchBridge {
        stdin: Arc<Mutex<ChildStdin>>,
        /// True while a notch-initiated agent turn is in flight, so we only
        /// forward `agent-event`s to the notch for prompts it actually sent
        /// (main-window turns must not leak into the notch).
        turn_active: AtomicBool,
    }

    static BRIDGE: OnceLock<NotchBridge> = OnceLock::new();

    /// O processo do notch está de pé (cai quando o stdout dele fecha).
    static HOST_ALIVE: AtomicBool = AtomicBool::new(false);
    /// Pedido da tool `player_noticias` esperando o próximo `player_state`.
    static PLAYER_WAITER: Mutex<Option<tokio::sync::oneshot::Sender<serde_json::Value>>> =
        Mutex::new(None);
    /// Último `player_state` (vai resumido no metadata de cada turno).
    static PLAYER_LAST: Mutex<Option<serde_json::Value>> = Mutex::new(None);
    /// Último "tocando agora" mandado à ilha: reenviado quando o notch (re)sobe
    /// e usado para não repetir a mesma linha a cada snapshot igual.
    static MUSIC_LAST: Mutex<Option<serde_json::Value>> = Mutex::new(None);

    /// Payload de cada ação das notificações que foram para a ilha. O botão da
    /// ilha devolve só (id, action_type): sem isto o "Liberar" chegava sem o
    /// `release_id` e não decidia nada (log de 05/12 e 07/12).
    static ACOES_DA_ILHA: Mutex<Vec<(String, String, serde_json::Value)>> = Mutex::new(Vec::new());

    fn lembrar_acoes(n: &NeoNotification) {
        let Some(id) = n.id.clone() else { return };
        let Ok(mut v) = ACOES_DA_ILHA.lock() else { return };
        v.retain(|(i, _, _)| *i != id);
        for a in &n.actions {
            // As ações do card não trazem payload próprio: o `release_id` fica no
            // payload da notificação (é o que o card nativo repassa).
            if let Some(p) = a.payload.as_ref().or(n.payload.as_ref()) {
                v.push((id.clone(), a.action_type.clone(), p.clone()));
            }
        }
        let excesso = v.len().saturating_sub(200);
        v.drain(0..excesso);
    }

    fn payload_da_acao(id: &str, action_type: &str) -> Option<serde_json::Value> {
        let v = ACOES_DA_ILHA.lock().ok()?;
        v.iter().find(|(i, a, _)| i == id && a == action_type).map(|(_, _, p)| p.clone())
    }

    /// A saudação em voz que o notch acabou de falar (presence-attention §18 F3c,
    /// canais-plan §7): a PRIMEIRA resposta depois dela vai direto para o bloco da
    /// saudação no #geral (R1), em vez de depender da R2 achar a pergunta.
    static GREETING_PICK: Mutex<Option<(String, std::time::Instant)>> = Mutex::new(None);
    /// Passou disto sem resposta, a fala seguinte é outro assunto: vale o roteador.
    const GREETING_PICK_TTL: std::time::Duration = std::time::Duration::from_secs(300);

    fn take_greeting_pick() -> Option<String> {
        let mut slot = GREETING_PICK.lock().ok()?;
        let (sid, at) = slot.take()?;
        (at.elapsed() <= GREETING_PICK_TTL).then_some(sid)
    }

    /// Saudações mandadas à ilha esperando resposta (`greet_status`): (id, a
    /// notificação para o popup de reserva, a ilha já respondeu?).
    static GREETS: Mutex<Vec<(String, NeoNotification, bool)>> = Mutex::new(Vec::new());
    /// A ilha responde na hora (`shown`/`queued`/`declined`). Sem resposta neste
    /// prazo (processo travado), a saudação vira popup: nunca some.
    const GREET_ANSWER_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(4);

    /// Tira a saudação da espera. `so_sem_resposta`: só se a ilha ainda não respondeu.
    fn take_greet(id: &str, so_sem_resposta: bool) -> Option<NeoNotification> {
        let mut greets = GREETS.lock().ok()?;
        let i = greets.iter().position(|(gid, _, answered)| gid == id && !(so_sem_resposta && *answered))?;
        Some(greets.remove(i).1)
    }

    /// Saudação curta na ilha (neo-core presence-attention §22): o contato traz
    /// `payload.attention_island` (texto, tempo na tela, ícone). `false` = sem
    /// ilha viva ou sem o campo: quem chamou mostra o popup. Se a ilha recusar
    /// depois (Live aberto além do prazo), o popup sai pelo `greet_status`.
    pub fn island_greet(notification: &NeoNotification) -> bool {
        if !(BRIDGE.get().is_some() && HOST_ALIVE.load(Ordering::Relaxed)) {
            return false;
        }
        let Some(msg) = greet_message(notification) else {
            return false;
        };
        let id = msg["id"].as_str().unwrap_or_default().to_string();
        if let Ok(mut greets) = GREETS.lock() {
            greets.retain(|(gid, _, _)| gid != &id);
            greets.push((id.clone(), notification.clone(), false));
        }
        // A lista da ilha expandida continua tendo a notificação (o popup faria isso).
        forward_notification(notification);
        send_to_notch(&msg);
        std::thread::spawn(move || {
            std::thread::sleep(GREET_ANSWER_TIMEOUT);
            if let Some(n) = take_greet(&id, true) {
                warn!("[NeoNotch] saudação {} sem resposta da ilha: vai para o popup", id);
                crate::notifications::show_notification(&n);
            }
        });
        true
    }

    /// O canal do Live do notch (D4 do canais-plan: wake word/notch → #geral).
    const NOTCH_CHANNEL: &str = "geral";

    #[cfg(test)]
    mod greeting_pick_tests {
        use super::{take_greeting_pick, GREETING_PICK, GREETING_PICK_TTL};

        /// A resposta à saudação vai para o bloco dela UMA vez; vencida, não vale.
        #[test]
        fn vale_uma_vez_e_vence() {
            *GREETING_PICK.lock().unwrap() = Some(("bloco-1".to_string(), std::time::Instant::now()));
            assert_eq!(take_greeting_pick().as_deref(), Some("bloco-1"));
            assert_eq!(take_greeting_pick(), None);
            let velho = std::time::Instant::now() - GREETING_PICK_TTL - std::time::Duration::from_secs(1);
            *GREETING_PICK.lock().unwrap() = Some(("bloco-2".to_string(), velho));
            assert_eq!(take_greeting_pick(), None);
        }
    }

    /// Há um player de notícias para comandar (notch rodando)?
    pub fn player_disponivel() -> bool {
        BRIDGE.get().is_some() && HOST_ALIVE.load(Ordering::Relaxed)
    }

    /// Manda uma mensagem ao player e espera o `player_state` seguinte.
    /// `None` = sem notch, ou ele não respondeu no prazo.
    pub async fn player_enviar(
        msg: serde_json::Value,
        prazo: std::time::Duration,
    ) -> Option<serde_json::Value> {
        if !player_disponivel() {
            return None;
        }
        let (tx, rx) = tokio::sync::oneshot::channel();
        if let Ok(mut slot) = PLAYER_WAITER.lock() {
            *slot = Some(tx); // um pedido por vez: o anterior, se havia, já expirou
        }
        send_to_notch(&msg);
        tokio::time::timeout(prazo, rx).await.ok().and_then(|r| r.ok())
    }

    /// Último estado conhecido do player (None antes do primeiro).
    pub fn player_snapshot() -> Option<serde_json::Value> {
        if !player_disponivel() {
            return None;
        }
        PLAYER_LAST.lock().ok().and_then(|g| g.clone())
    }

    /// Write a single JSON line to the notch host's stdin.
    pub fn send_to_notch(value: &serde_json::Value) {
        let Some(bridge) = BRIDGE.get() else {
            return;
        };
        let Ok(line) = serde_json::to_string(value) else {
            return;
        };
        if let Ok(mut stdin) = bridge.stdin.lock() {
            if stdin.write_all(line.as_bytes()).is_err()
                || stdin.write_all(b"\n").is_err()
                || stdin.flush().is_err()
            {
                warn!("[NeoNotch] pipe write failed");
            }
        }
    }

    /// O "tocando agora" da extensão (ext_bridge::now_playing) para a barra de
    /// música da ilha. Repete só quando muda.
    pub fn send_music_state(musica: Option<serde_json::Value>) {
        if let Ok(mut last) = MUSIC_LAST.lock() {
            if *last == musica {
                return;
            }
            *last = musica.clone();
        }
        send_to_notch(&serde_json::json!({ "type": "music_state", "musica": musica }));
    }

    fn resend_music_state() {
        let musica = MUSIC_LAST.lock().ok().and_then(|g| g.clone());
        send_to_notch(&serde_json::json!({ "type": "music_state", "musica": musica }));
    }

    /// Tema da ilha (cyberpunk | zen | minimal), lido da preferência em disco.
    pub fn send_island_theme() {
        send_to_notch(&serde_json::json!({
            "type": "island_theme",
            "theme": crate::services::island_theme::current(),
        }));
    }

    /// Push a real notification into the notch's expanded list.
    pub fn forward_notification(notification: &NeoNotification) {
        if BRIDGE.get().is_none() {
            return;
        }
        lembrar_acoes(notification);
        send_to_notch(&serde_json::json!({
            "type": "notification",
            "notification": notification,
        }));
    }

    pub async fn poll_crew_inbox() {
        let mut previous = serde_json::Value::Null;
        loop {
            let data = commands::crew::notch_inbox().await.unwrap_or_default();
            let enabled = data["enabled"] == true;
            let notifications: Vec<NeoNotification> = data["items"].as_array().into_iter().flatten()
                .take(6).filter_map(|item| {
                    let id = item["id"].as_str()?;
                    let kinds: &[(&str, &str)] = match item["kind"].as_str()? {
                        "permission" => &[("crew_allow", "Permitir"), ("crew_deny", "Recusar")],
                        "plan_approval" => &[("crew_approve", "Aprovar")],
                        "question" => &[("open_channel", "Responder")],
                        _ => return None,
                    };
                    let actions: Vec<_> = kinds.iter().map(|(kind, label)| serde_json::json!({
                        "action_type":kind, "label":label,
                        "payload":if *kind == "open_channel" {
                            serde_json::json!({"channel":"geral"})
                        } else {
                            item.clone()
                        }
                    })).collect();
                    serde_json::from_value(serde_json::json!({
                        "id":format!("crew:{id}"), "kind":"crew", "title":item["title"],
                        "description":item["message"], "actions":actions,
                        "payload":{"expira_em":item["deadline"]},
                    })).ok()
                }).collect();
            let current = serde_json::json!(notifications);
            // Reenvia ao subir a ilha, mesmo que o estado do Core seja igual.
            if BRIDGE.get().is_none() || !HOST_ALIVE.load(Ordering::Relaxed) {
                previous = serde_json::Value::Null;
            } else if current != previous {
                for item in &notifications {
                    lembrar_acoes(item);
                }
                send_to_notch(&serde_json::json!({"type":"crew_inbox","notifications":current}));
                previous = current;
            }
            tokio::time::sleep(std::time::Duration::from_secs(if enabled { 3 } else { 15 })).await;
        }
    }

    /// Forward terminal `agent-event`s to the notch, but only while a
    /// notch-initiated turn is active.
    pub fn forward_agent_event(event_type: &str, data: &serde_json::Value) {
        let Some(bridge) = BRIDGE.get() else {
            return;
        };
        if !bridge.turn_active.load(Ordering::Relaxed) {
            return;
        }
        match event_type {
            "complete" => {
                let raw = data.get("message").and_then(|v| v.as_str()).unwrap_or_default();
                // O marcador `[[IMAGE:…]]` é para a bolha do chat desenhar a imagem;
                // aqui a resposta é FALADA — sem isto o notch leria o caminho inteiro
                // em voz alta ("colchete colchete image dois pontos barra Users…").
                let text = commands::strip_image_markers(raw);
                let voice = data.get("voice").cloned().unwrap_or(serde_json::Value::Null);
                send_to_notch(&serde_json::json!({
                    "type": "agent_complete",
                    "text": text,
                    "voice": voice,
                }));
                bridge.turn_active.store(false, Ordering::Relaxed);
            }
            "error" => {
                let message = data
                    .get("message")
                    .and_then(|v| v.as_str())
                    .unwrap_or("Falha ao processar.");
                send_to_notch(&serde_json::json!({
                    "type": "agent_error",
                    "message": message,
                }));
                bridge.turn_active.store(false, Ordering::Relaxed);
            }
            _ => {}
        }
    }

    /// Amostragem dos sensores de presença (`[presence]` do neo.toml, pela
    /// resposta do core). No-op se o host não estiver rodando: ele pede de novo
    /// quando sobe (`ready` → `presence::on_notch_ready`).
    pub fn send_presence_config(msg: &serde_json::Value) {
        send_to_notch(msg);
    }

    /// Tell the native host to enter hands-free Live Mode (shows the chip and
    /// starts native mic capture). Triggered by the wake word.
    ///
    /// A politica de captura (AEC ligado? qual mic?) NAO vai no payload: o host
    /// nativo resolve a rota de audio ele mesmo, no instante em que abre o mic
    /// (`AudioRoute` no NeoNotchHost.swift). Fone entra e sai a qualquer momento,
    /// e uma rota mandada daqui chegaria velha para a captura do proprio host --
    /// que tambem e disparada pela UI dele, sem passar pelo Rust.
    pub fn live_start() {
        send_to_notch(&serde_json::json!({ "type": "live_start" }));
    }

    /// Modo `voice` da fila de atenção (neo-core/docs/presence-attention-plan.md
    /// §18, F3c): o Neo puxa o papo. O notch abre o Live, FALA a saudação do
    /// contato e já fica escutando — a resposta vira um turno do #geral, e a
    /// primeira vai direto para o bloco da saudação (`session_id`, canais-plan §7).
    /// Sem notch vivo, nada acontece: o popup do contato continua sendo o texto.
    pub fn live_greet(text: &str, session_id: Option<&str>) {
        if let (Some(sid), Ok(mut slot)) = (session_id.filter(|s| !s.trim().is_empty()), GREETING_PICK.lock()) {
            *slot = Some((sid.trim().to_string(), std::time::Instant::now()));
        }
        send_to_notch(&serde_json::json!({
            "type": "live_start",
            "greeting": { "text": text },
        }));
    }

    /// Tell the native host to interrupt the current Live turn (stop the TTS
    /// playback / cancel the in-flight agent turn) and go back to listening.
    /// Triggered by the "stop" word ("pare").
    pub fn live_interrupt() {
        send_to_notch(&serde_json::json!({ "type": "live_interrupt" }));
    }

    /// Espelha na ILHA do notch um Modo Live aberto DENTRO do app (overlay do
    /// webview). A sessao NATIVA do chip nao passa por aqui -- ela acende as
    /// asas do lado do Swift. Isto existe para o caso oposto: a wake word com a
    /// janela em foco abre o Live no webview, e sem este aviso o mic e o stop
    /// nao apareceriam na notch.
    /// `level` e o VU do microfone DO WEBVIEW (0..1, ja normalizado pela mesma
    /// curva das superficies nativas -- ver src/lib/liveMotion.ts): sem ele o
    /// medidor da ilha ficaria parado enquanto o equalizador da janela dança.
    pub fn live_ui(active: bool, state: Option<String>, level: Option<f64>) {
        send_to_notch(&serde_json::json!({
            "type": "live_ui",
            "active": active,
            "state": state.unwrap_or_else(|| "listening".to_string()),
            "level": level.unwrap_or(0.0).clamp(0.0, 1.0),
        }));
    }

    /// Reenvia o config ao notch (ex.: o usuario trocou o microfone no painel).
    /// No-op se o host nao estiver rodando.
    pub fn resend_config() {
        send_config();
    }

    fn send_config() {
        let Ok(cfg) = commands::get_voice_config() else {
            return;
        };
        send_to_notch(&serde_json::json!({
            "type": "config",
            "voice": {
                "wsBaseUrl": cfg.ws_base_url,
                "apiKey": cfg.api_key,
                "voice": cfg.voice,
                "backend": cfg.backend,
                "language": cfg.language,
                // o chip usa o timeout do NOTCH, nao o da janela principal
                "idleTimeoutS": cfg.notch_idle_timeout_s,
                "inputDeviceName": cfg.input_device_name,
                "benchTiming": std::env::var("NEO_NOTCH_BENCH_TIMING").is_ok_and(|value| value == "1"),
            }
        }));
    }

    fn spawn_reader(app: AppHandle, stdout: ChildStdout) {
        std::thread::spawn(move || {
            let reader = BufReader::new(stdout);
            for line in reader.lines().map_while(Result::ok) {
                if line.trim().is_empty() {
                    continue;
                }
                let Ok(event) = serde_json::from_str::<serde_json::Value>(&line) else {
                    continue;
                };
                let etype = event.get("type").and_then(|v| v.as_str()).unwrap_or_default();
                match etype {
                    "ready" => {
                        info!("[NeoNotch] host ready");
                        send_config();
                        send_island_theme();
                        resend_music_state();
                        // O notch (re)subiu com a amostragem padrão: devolve a
                        // que o core mandou por último, se já houve resposta.
                        crate::services::presence::on_notch_ready();
                    }
                    "prompt" => {
                        let text = event
                            .get("text")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .trim()
                            .to_string();
                        if text.is_empty() {
                            continue;
                        }
                        if let Some(bridge) = BRIDGE.get() {
                            bridge.turn_active.store(true, Ordering::Relaxed);
                        }
                        // Full agent, "live" mode -> neo-core replies with compact
                        // spoken text (no markdown), ideal for the notch + TTS.
                        // `source` says the INPUT came from the mic: the notch has
                        // a text field too, and only the mic turns get the ASR
                        // tolerance (voice-input-normalization-plan.md §3).
                        let voice = event
                            .get("source")
                            .and_then(|v| v.as_str())
                            .filter(|s| !s.is_empty())
                            .map(|s| VoiceInput::from_parts(
                                Some(s.to_string()),
                                event.get("raw_text").and_then(|v| v.as_str()).map(str::to_string),
                                event.get("asr_engine").and_then(|v| v.as_str()).map(str::to_string),
                            ))
                            .flatten();
                        // D4 (canais-plan §7): o Live do notch fala no #geral, não
                        // na conversa aberta. O roteador do core escolhe o bloco;
                        // logo depois de uma saudação, o bloco dela (R1).
                        let channel = commands::ChannelTurn {
                            channel: NOTCH_CHANNEL.to_string(),
                            pick: take_greeting_pick(),
                        };
                        commands::run_agent_message(
                            app.clone(),
                            text,
                            None,
                            Some("live".to_string()),
                            None,
                            None,
                            voice,
                            // O campo do notch é nativo: não há evento de paste
                            // para contar. Ausência nunca inventa proteção.
                            None,
                            Some(channel),
                        );
                    }
                    "notification_action" => {
                        let id = event
                            .get("notification_id")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .to_string();
                        let action_type = event
                            .get("action_type")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .to_string();
                        let payload = event
                            .get("payload")
                            .filter(|p| !p.is_null())
                            .cloned()
                            .or_else(|| payload_da_acao(&id, &action_type));
                        let app2 = app.clone();
                        tauri::async_runtime::spawn(async move {
                            if matches!(action_type.as_str(), "crew_allow" | "crew_deny" | "crew_approve") {
                                let Some(payload) = payload else { return };
                                if let Err(err) = commands::crew::notch_decide(&action_type, &payload).await {
                                    warn!("[NeoNotch] decisão da Oficina: {}", err);
                                }
                                return;
                            }
                            if let Err(err) = commands::process_notification_action(
                                app2, id, action_type, payload,
                            )
                            .await
                            {
                                warn!("[NeoNotch] notification action failed: {}", err);
                            }
                        });
                    }
                    "notification_dismiss" => {
                        let id = event
                            .get("notification_id")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .to_string();
                        if !id.is_empty() {
                            tauri::async_runtime::spawn(async move {
                                let _ = commands::ack_notification(id).await;
                            });
                        }
                    }
                    "live_request" => {
                        // O microfone da ilha pede o Modo Live. Roteia como a wake
                        // word (lib.rs, "wake-detected"), com UMA diferenca no
                        // criterio: la a pergunta e "a janela esta FOCADA?", aqui
                        // isso seria sempre "nao" -- clicar na ilha torna o painel
                        // dela a janela chave e tira o foco da principal. Entao o
                        // criterio e "esta NA TELA?", e se estiver, trazemos ela
                        // pra frente: quem clicou no notch quer ver o modal.
                        let window = app.get_webview_window("main");
                        let on_screen = window
                            .as_ref()
                            .map(|w| {
                                w.is_visible().unwrap_or(false)
                                    && !w.is_minimized().unwrap_or(false)
                            })
                            .unwrap_or(false);
                        if on_screen {
                            if let Some(w) = window {
                                let _ = w.set_focus();
                            }
                            let _ = app.emit("wake-live-inapp", ());
                        } else {
                            live_start();
                        }
                    }
                    "live_close" => {
                        // The chip's close dot was tapped. The host already
                        // stopped the native session; notify the webview too so
                        // any manual Live session there also winds down.
                        let _ = app.emit("live-close-requested", ());
                    }
                    "live_abort" => {
                        // The chip's abort button was tapped — cancel the
                        // in-flight agent turn (mirrors stop_execution).
                        app.state::<crate::AppState>()
                            .cancel_notify
                            .notify_waiters();
                    }
                    "tts_state" => {
                        // Native TTS started/stopped speaking (live chip or
                        // notch island). Feeds the wake-word anti-echo gate so
                        // Neo's own voice can't trigger "Ei Neo".
                        let source = event
                            .get("source")
                            .and_then(|v| v.as_str())
                            .unwrap_or("notch");
                        let speaking = event
                            .get("speaking")
                            .and_then(|v| v.as_bool())
                            .unwrap_or(false);
                        crate::services::wake::set_tts_speaking(source, speaking);
                    }
                    "player_state" => {
                        if let Ok(mut last) = PLAYER_LAST.lock() {
                            *last = Some(event.clone());
                        }
                        let pendente = PLAYER_WAITER.lock().ok().and_then(|mut s| s.take());
                        if let Some(tx) = pendente {
                            let _ = tx.send(event);
                        }
                    }
                    "music_cmd" => {
                        // Botões da barra de música da ilha (modelo A): direto à
                        // extensão, como o clique no player de notícias vai direto
                        // ao NoticiasPlayer. Só o YouTube aceita comando.
                        let acao = event
                            .get("acao")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .to_string();
                        if !matches!(acao.as_str(), "pause" | "resume" | "next" | "previous") {
                            continue;
                        }
                        let tab_id = event.get("tab_id").and_then(|v| v.as_i64()).filter(|id| *id > 0);
                        // O vídeo da aba vai junto: com fila do Neo tocando, é ele que
                        // impede o comando de "ensinar" à vigia uma aba que não é a dela.
                        let video_id = event
                            .get("video_id")
                            .and_then(|v| v.as_str())
                            .unwrap_or_default()
                            .to_string();
                        let bridge = app.state::<crate::AppState>().ext_bridge.clone();
                        tauri::async_runtime::spawn(async move {
                            if let Err(err) = bridge
                                .send_command(&acao, "youtube", &video_id, tab_id, false)
                                .await
                            {
                                warn!("[NeoNotch] música: {} falhou: {}", acao, err);
                            }
                        });
                    }
                    "greet_status" => {
                        let id = event.get("id").and_then(|v| v.as_str()).unwrap_or_default();
                        let status = event.get("status").and_then(|v| v.as_str()).unwrap_or_default();
                        match status {
                            "shown" => {
                                take_greet(id, false);
                                info!("[NeoNotch] saudação {} na ilha", id);
                            }
                            "queued" => {
                                if let Ok(mut greets) = GREETS.lock() {
                                    for g in greets.iter_mut().filter(|g| g.0 == id) {
                                        g.2 = true;
                                    }
                                }
                                info!("[NeoNotch] saudação {} esperando a ilha ficar livre", id);
                            }
                            _ => {
                                if let Some(n) = take_greet(id, false) {
                                    info!("[NeoNotch] saudação {} recusada pela ilha ({}): popup", id, status);
                                    crate::notifications::show_notification(&n);
                                }
                            }
                        }
                    }
                    "greet_action" => {
                        // O "Ouvir" do cabeçalho da saudação: a mesma ação do
                        // "Ouvir resumo" do popup (toca as notícias e registra a reação).
                        let id = event.get("id").and_then(|v| v.as_str()).unwrap_or_default().to_string();
                        let action = event.get("action").and_then(|v| v.as_str()).unwrap_or_default();
                        let contact = event.get("contact_id").and_then(|v| v.as_str()).unwrap_or_default().to_string();
                        if action == "news" {
                            let app2 = app.clone();
                            tauri::async_runtime::spawn(async move {
                                // A saudação fica em "Preparando…" até o player responder;
                                // `greet_done` fecha (ok) ou mostra o erro.
                                let estado = commands::play_attention_news(&app2, &contact).await;
                                let _ = commands::ack_notification(id.clone()).await;
                                let ok = estado.get("status").and_then(|v| v.as_str()) == Some("ok");
                                let message = estado
                                    .get("message")
                                    .and_then(|v| v.as_str())
                                    .unwrap_or_default()
                                    .to_string();
                                if !ok {
                                    warn!("[NeoNotch] Ouvir da saudação: {} {}", estado, message);
                                }
                                send_to_notch(&serde_json::json!({
                                    "type": "greet_done", "id": id, "ok": ok, "message": message,
                                }));
                            });
                        }
                    }
                    "greet_open" => {
                        // Clique na saudação: abre o bloco dela no #geral, como o
                        // "Abrir no canal" do popup.
                        let id = event.get("id").and_then(|v| v.as_str()).unwrap_or_default().to_string();
                        let sid = event.get("session_id").and_then(|v| v.as_str()).unwrap_or_default().to_string();
                        let app2 = app.clone();
                        tauri::async_runtime::spawn(async move {
                            let payload = serde_json::json!({ "channel": NOTCH_CHANNEL, "session_id": sid });
                            if let Err(err) = commands::process_notification_action(
                                app2, id, "open_channel".to_string(), Some(payload),
                            )
                            .await
                            {
                                warn!("[NeoNotch] abrir a saudação no canal falhou: {}", err);
                            }
                        });
                    }
                    "presence" => {
                        // Sensor de presença do macOS: o Rust só junta, descarta a
                        // repetição imediata e manda ao core (F0: nada fala).
                        crate::services::presence::submit(event);
                    }
                    "notch_diag" | "notch_tts_diag" | "notch_live_bench" => {
                        // Diagnostico da captura (STT) ou do playback (TTS) do
                        // Modo Live nativo. Logado no Neo Desktop.log para depurar
                        // "capta mas nao transcreve" / "nao fala a resposta".
                        info!("[NeoNotch][diag] {}", event);
                    }
                    _ => {}
                }
            }
            HOST_ALIVE.store(false, Ordering::Relaxed);
            if let Ok(mut last) = PLAYER_LAST.lock() {
                *last = None;
            }
            info!("[NeoNotch] host stdout closed");
        });
    }

    pub fn start_notch_host(app: AppHandle, state: &NotchHostState) {
        let mut guard = match state.child.lock() {
            Ok(guard) => guard,
            Err(_) => return,
        };
        if guard.is_some() {
            return;
        }

        let current_exe = match std::env::current_exe() {
            Ok(path) => path,
            Err(err) => {
                warn!("[NeoNotch] Failed to resolve current executable: {}", err);
                return;
            }
        };
        let Some(exe_dir) = current_exe.parent() else {
            warn!("[NeoNotch] Failed to resolve executable directory");
            return;
        };
        let host_path = exe_dir.join("NeoNotchHost");
        if !host_path.exists() {
            warn!("[NeoNotch] Native notch host not found at {}", host_path.display());
            return;
        }

        stop_existing_notch_hosts(&host_path);

        let mut child = match Command::new(&host_path)
            .env("NEO_BRAND_ICON", crate::native_host_brand_icon())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            // Inherit so the host's diagnostic logging (mic/voice) shows up in
            // the `tauri dev` console.
            .stderr(Stdio::inherit())
            .spawn()
        {
            Ok(child) => child,
            Err(err) => {
                warn!("[NeoNotch] Failed to start native notch host: {}", err);
                return;
            }
        };

        let Some(stdin) = child.stdin.take() else {
            warn!("[NeoNotch] host stdin unavailable");
            let _ = child.kill();
            return;
        };
        if let Some(stdout) = child.stdout.take() {
            spawn_reader(app, stdout);
        }

        let _ = BRIDGE.set(NotchBridge {
            stdin: Arc::new(Mutex::new(stdin)),
            turn_active: AtomicBool::new(false),
        });

        HOST_ALIVE.store(true, Ordering::Relaxed);
        info!("[NeoNotch] Native notch host started");
        *guard = Some(child);
    }

    fn stop_existing_notch_hosts(host_path: &std::path::Path) {
        let pattern = host_path.to_string_lossy().to_string();
        if pattern.is_empty() {
            return;
        }
        let _ = Command::new("pkill")
            .arg("-f")
            .arg(&pattern)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null())
            .status();
    }

    pub fn stop_notch_host(state: &NotchHostState) {
        let mut guard = match state.child.lock() {
            Ok(guard) => guard,
            Err(_) => return,
        };
        if let Some(mut child) = guard.take() {
            let _ = child.kill();
        }
    }
}

#[cfg(target_os = "macos")]
pub use imp::{
    forward_agent_event, forward_notification, island_greet, live_greet, live_interrupt, live_start, live_ui,
    player_disponivel, player_enviar, player_snapshot, poll_crew_inbox, resend_config, send_island_theme,
    send_music_state, send_presence_config, start_notch_host, stop_notch_host,
};

/// Fora do macOS não há notch: nem player de notícias.
#[cfg(not(target_os = "macos"))]
pub fn player_disponivel() -> bool {
    false
}

#[cfg(not(target_os = "macos"))]
pub async fn player_enviar(
    _msg: serde_json::Value,
    _prazo: std::time::Duration,
) -> Option<serde_json::Value> {
    None
}

#[cfg(not(target_os = "macos"))]
pub fn player_snapshot() -> Option<serde_json::Value> {
    None
}

/// Fora do macOS nao ha notch nativo: trocar o microfone no painel nao precisa
/// avisar ninguem.
#[cfg(not(target_os = "macos"))]
pub fn resend_config() {}

/// Idem para o Modo Live: sem notch nativa nao ha asas para acender.
#[cfg(not(target_os = "macos"))]
pub fn live_ui(_active: bool, _state: Option<String>, _level: Option<f64>) {}

/// Sem notch, a saudação curta fica no popup.
#[cfg(not(target_os = "macos"))]
pub fn island_greet(_notification: &crate::notifications::types::NeoNotification) -> bool {
    false
}

/// Sem notch, o contato em `voice` fica só no texto (o popup).
#[cfg(not(target_os = "macos"))]
pub fn live_greet(_text: &str, _session_id: Option<&str>) {}

/// Fora do macOS não há notch, nem sensores de presença para configurar.
#[cfg(not(target_os = "macos"))]
pub fn send_presence_config(_msg: &serde_json::Value) {}

/// Fora do macOS não há ilha: nem tema, nem barra de música.
#[cfg(not(target_os = "macos"))]
pub fn send_island_theme() {}

#[cfg(not(target_os = "macos"))]
pub fn send_music_state(_musica: Option<serde_json::Value>) {}
