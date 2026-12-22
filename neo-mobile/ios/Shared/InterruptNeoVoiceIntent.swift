import AppIntents

@available(iOS 18.0, *)
struct InterruptNeoVoiceIntent: LiveActivityIntent {
  static let title: LocalizedStringResource = "Interromper voz do Neo"
  static let openAppWhenRun = false
  static let isDiscoverable = false

  @available(iOS 26.0, *)
  static let supportedModes: IntentModes = .background

  @Parameter(title: "Atividade")
  var activityID: String

  init() {}

  init(activityID: String) {
    self.activityID = activityID
  }

  @MainActor
  func perform() async throws -> some IntentResult {
    // LiveActivityIntent runs this action in the app process.
    #if !NEO_VOICE_WIDGET
    await NeoVoiceSession.interrupt(activityID: activityID)
    #endif
    return .result()
  }
}
