import ActivityKit

@available(iOS 18.0, *)
struct NeoVoiceActivity: ActivityAttributes {
  struct ContentState: Codable, Hashable {
    enum Phase: String, Codable {
      case listening
      case reply
      case unavailable
    }

    let phase: Phase
    let message: String
    var barHeights: [Int]? = nil
  }

  static let restingBarHeights = [5, 16, 9, 22, 12]
}
