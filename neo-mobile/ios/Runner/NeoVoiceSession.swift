import ActivityKit
import AVFoundation
import OSLog
import Speech

@available(iOS 18.0, *)
@MainActor
final class NeoVoiceSession {
  private static var isRunning = false
  private static var activeSession: (activityID: String, task: Task<String, Error>)?
  private static let locale = Locale(identifier: "pt-BR")
  private static let logger = Logger(subsystem: Bundle.main.bundleIdentifier ?? "Neo", category: "VoiceActivity")

  private let clock = ContinuousClock()
  private var transcript = ""
  private var lastWordAt: ContinuousClock.Instant?
  private var recognitionEnded = false

  static func run(requestPermissions: Bool) async throws -> String {
    guard !isRunning else { throw VoiceError.busy }
    isRunning = true
    defer {
      activeSession = nil
      isRunning = false
    }

    guard ActivityAuthorizationInfo().areActivitiesEnabled else {
      throw VoiceError.activitiesDisabled
    }
    try await authorize(requestPermissions: requestPermissions)
    guard let recognizer = SFSpeechRecognizer(locale: locale),
          recognizer.isAvailable, recognizer.supportsOnDeviceRecognition else {
      throw VoiceError.recognitionUnavailable
    }

    // Clear a session left behind if the app was terminated mid-turn.
    for activity in Activity<NeoVoiceActivity>.activities {
      await activity.end(nil, dismissalPolicy: .immediate)
    }
    let activity: Activity<NeoVoiceActivity>
    do {
      activity = try Activity.request(
        attributes: NeoVoiceActivity(),
        content: content(.listening, "Pode falar.", expiresIn: 20),
        pushType: nil
      )
    } catch {
      logger.error("Live Activity request failed: \(error.localizedDescription, privacy: .public)")
      throw VoiceError.activityFailed
    }

    let task = Task {
      try await NeoVoiceSession().complete(activity, using: recognizer)
    }
    activeSession = (activity.id, task)
    return try await withTaskCancellationHandler {
      try await task.value
    } onCancel: {
      task.cancel()
    }
  }

  static func interrupt(activityID: String) async {
    if let session = activeSession, session.activityID == activityID {
      session.task.cancel()
      _ = await session.task.result
    } else if let activity = Activity<NeoVoiceActivity>.activities.first(where: { $0.id == activityID }) {
      await activity.end(nil, dismissalPolicy: .immediate)
    }
  }

  private func complete(
    _ activity: Activity<NeoVoiceActivity>,
    using recognizer: SFSpeechRecognizer
  ) async throws -> String {
    do {
      try checkActive(activity)
      let reply = try await reply(to: activity, using: recognizer)
      try Task.checkCancellation()
      await activity.end(nil, dismissalPolicy: .immediate)
      return reply
    } catch is CancellationError {
      await activity.end(nil, dismissalPolicy: .immediate)
      throw CancellationError()
    } catch {
      Self.logger.error("Voice session failed: \(String(describing: error), privacy: .public)")
      let failure = error as? VoiceError ?? .audioFailed
      if !Task.isCancelled {
        await activity.update(Self.content(.unavailable, failure.localizedDescription, expiresIn: 6))
        try? await Task.sleep(for: .seconds(6))
      }
      await activity.end(nil, dismissalPolicy: .immediate)
      try Task.checkCancellation()
      throw failure
    }
  }

  private static func authorize(requestPermissions: Bool) async throws {
    let audio = AVAudioApplication.shared
    if requestPermissions && audio.recordPermission == .undetermined {
      _ = await AVAudioApplication.requestRecordPermission()
    }
    guard audio.recordPermission == .granted else { throw VoiceError.microphonePermission }

    if requestPermissions && SFSpeechRecognizer.authorizationStatus() == .notDetermined {
      _ = await withCheckedContinuation { continuation in
        SFSpeechRecognizer.requestAuthorization { continuation.resume(returning: $0) }
      }
    }
    guard SFSpeechRecognizer.authorizationStatus() == .authorized else { throw VoiceError.speechPermission }
  }

  private func reply(
    to activity: Activity<NeoVoiceActivity>,
    using recognizer: SFSpeechRecognizer
  ) async throws -> String {
    let audio = AVAudioSession.sharedInstance()
    let previousCategory = audio.category
    let previousMode = audio.mode
    let previousOptions = audio.categoryOptions
    try audio.setCategory(
      .playAndRecord,
      mode: .default,
      options: [.defaultToSpeaker, .allowBluetoothHFP, .mixWithOthers]
    )
    defer { try? audio.setCategory(previousCategory, mode: previousMode, options: previousOptions) }
    try audio.setActive(true)
    defer { try? audio.setActive(false, options: .notifyOthersOnDeactivation) }
    try await listen(to: activity, using: recognizer)
    guard !transcript.isEmpty else { throw VoiceError.noSpeech }

    let reply = Self.demoReply(for: transcript)
    try checkActive(activity)
    await activity.update(
      Self.content(.reply, reply, expiresIn: 12),
      alertConfiguration: .init(title: "Neo", body: "Resposta de demonstração", sound: .default)
    )
    try checkActive(activity)

    let synthesizer = AVSpeechSynthesizer()
    let utterance = AVSpeechUtterance(string: reply)
    utterance.voice = AVSpeechSynthesisVoice(language: Self.locale.identifier)
    synthesizer.speak(utterance)
    defer { synthesizer.stopSpeaking(at: .immediate) }

    let started = clock.now
    while clock.now < started + .seconds(6)
          || (synthesizer.isSpeaking && clock.now < started + .seconds(12)) {
      try checkActive(activity)
      try await Task.sleep(for: .milliseconds(150))
    }
    return reply
  }

  private func listen(
    to activity: Activity<NeoVoiceActivity>,
    using recognizer: SFSpeechRecognizer
  ) async throws {
    let engine = AVAudioEngine()
    let input = engine.inputNode
    let format = input.outputFormat(forBus: 0)
    guard format.sampleRate > 0, format.channelCount > 0 else { throw VoiceError.audioFailed }

    let request = SFSpeechAudioBufferRecognitionRequest()
    request.requiresOnDeviceRecognition = true
    request.shouldReportPartialResults = true
    request.taskHint = .dictation
    let recognition = recognizer.recognitionTask(with: request) { result, error in
      let text = result?.bestTranscription.formattedString.trimmingCharacters(in: .whitespacesAndNewlines)
      let ended = result?.isFinal == true || error != nil
      Task { @MainActor in
        guard !self.recognitionEnded else { return }
        if let text, !text.isEmpty, text != self.transcript {
          self.transcript = text
          self.lastWordAt = self.clock.now
        }
        self.recognitionEnded = ended
      }
    }
    input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
      request.append(buffer)
    }
    defer {
      engine.stop()
      input.removeTap(onBus: 0)
      request.endAudio()
      recognition.cancel()
    }
    try engine.start()
    Self.logger.info("Microphone started for voice demo")

    try checkActive(activity)
    let listeningContent = activity.content
    var state = listeningContent.state
    state.barHeights = NeoVoiceActivity.restingBarHeights.shuffled()
    await activity.update(
      ActivityContent(state: state, staleDate: listeningContent.staleDate),
      alertConfiguration: .init(title: "Neo ouvindo", body: "Pode falar.", sound: .default)
    )

    let deadline = clock.now + .seconds(15)
    let firstWordDeadline = clock.now + .seconds(8)
    var nextFrame = clock.now + .milliseconds(450)
    while !recognitionEnded && clock.now < deadline {
      try checkActive(activity)
      guard engine.isRunning else { throw VoiceError.audioFailed }
      if clock.now >= (lastWordAt.map { $0 + .seconds(2) } ?? firstWordDeadline) { break }
      if clock.now >= nextFrame {
        let heights = NeoVoiceActivity.restingBarHeights.shuffled()
        if heights != state.barHeights {
          state.barHeights = heights
          await activity.update(ActivityContent(state: state, staleDate: listeningContent.staleDate))
        }
        nextFrame = clock.now + .milliseconds(450)
      }
      try await Task.sleep(for: .milliseconds(150))
    }
  }

  private func checkActive(_ activity: Activity<NeoVoiceActivity>) throws {
    try Task.checkCancellation()
    guard activity.activityState == .active else { throw CancellationError() }
  }

  private static func content(
    _ phase: NeoVoiceActivity.ContentState.Phase,
    _ message: String,
    expiresIn seconds: TimeInterval
  ) -> ActivityContent<NeoVoiceActivity.ContentState> {
    ActivityContent(state: .init(phase: phase, message: message), staleDate: .now.addingTimeInterval(seconds))
  }

  static func demoReply(for transcript: String) -> String {
    let words = transcript
      .folding(options: [.caseInsensitive, .diacriticInsensitive], locale: locale)
      .split { !$0.isLetter }
    if words == ["oi"] || words == ["ola"] || words == ["oi", "neo"] || words == ["ola", "neo"] {
      return "Oi! Aqui é o Neo. Você está ouvindo a voz de demonstração."
    }
    return "Ouvi sua mensagem. Esta é uma resposta de demonstração do Neo."
  }
}

private enum VoiceError: LocalizedError {
  case busy, activitiesDisabled, microphonePermission, speechPermission
  case recognitionUnavailable, activityFailed, audioFailed, noSpeech

  var errorDescription: String? {
    switch self {
    case .busy: return "O Neo já está em uma sessão de voz."
    case .activitiesDisabled: return "Ative Atividades ao Vivo nos Ajustes do Neo Mobile."
    case .microphonePermission: return "Permita o microfone em Configurações → Dynamic Island no Neo Mobile."
    case .speechPermission: return "Permita o reconhecimento de fala em Configurações → Dynamic Island no Neo Mobile."
    case .recognitionUnavailable: return "O reconhecimento de fala local em português está indisponível."
    case .activityFailed: return "O iPhone não conseguiu iniciar a Atividade ao Vivo."
    case .audioFailed: return "Não foi possível usar o áudio. Tente novamente."
    case .noSpeech: return "Não ouvi sua fala. Segure o Botão de Ação para tentar novamente."
    }
  }
}
