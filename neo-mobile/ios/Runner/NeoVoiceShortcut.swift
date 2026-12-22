import AppIntents

@available(iOS 18.0, *)
struct TalkToNeoIntent: AudioRecordingIntent, LiveActivityIntent {
  static let title: LocalizedStringResource = "Falar com o Neo"
  static let description = IntentDescription("Escuta sua fala e mostra uma resposta de demonstração na Dynamic Island.")
  static let openAppWhenRun = false

  @available(iOS 26.0, *)
  static let supportedModes: IntentModes = .background

  @MainActor
  func perform() async throws -> some IntentResult {
    do {
      _ = try await NeoVoiceSession.run(requestPermissions: false)
    } catch is CancellationError {
      return .result()
    }
    return .result()
  }
}

@available(iOS 18.0, *)
struct NeoAppShortcuts: AppShortcutsProvider {
  static var appShortcuts: [AppShortcut] {
    AppShortcut(
      intent: TalkToNeoIntent(),
      phrases: ["Falar com o \(.applicationName)"],
      shortTitle: "Falar com o Neo",
      systemImageName: "waveform"
    )
  }
}
