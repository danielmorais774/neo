import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

@main
struct NeoVoiceWidget: Widget {
  var body: some WidgetConfiguration {
    ActivityConfiguration(for: NeoVoiceActivity.self) { context in
      VoiceActivityCard(context: context)
        .padding(16)
        .activityBackgroundTint(Color(red: 0.08, green: 0.08, blue: 0.09))
    } dynamicIsland: { context in
      let phase = VoicePhase(context: context)
      return DynamicIsland {
        DynamicIslandExpandedRegion(.bottom) {
          VoiceActivityCard(context: context)
            .padding(.horizontal, 10)
            .padding(.bottom, 8)
        }
      } compactLeading: {
        Text("Neo")
          .font(.system(.caption2, weight: .bold))
          .foregroundStyle(.white)
          .padding(.leading, 3)
      } compactTrailing: {
        phase.symbol
          .padding(.trailing, 3)
          .accessibilityLabel(phase.title)
      } minimal: {
        phase.symbol
          .accessibilityLabel("Neo. \(phase.title)")
      }
      .keylineTint(phase.tint)
    }
  }
}

private struct VoiceActivityCard: View {
  let context: ActivityViewContext<NeoVoiceActivity>

  var body: some View {
    let phase = VoicePhase(context: context)
    HStack(alignment: .center, spacing: 12) {
      phase.symbol
        .frame(width: 34, height: 34)
        .background(phase.tint.opacity(0.16), in: Circle())
        .accessibilityHidden(true)
      VStack(alignment: .leading, spacing: 4) {
        Text("Neo · \(phase.title)")
          .font(.subheadline.weight(.semibold))
        if !context.isStale {
          Text(context.state.message)
            .font(.subheadline)
            .foregroundStyle(.white.opacity(0.78))
            .lineLimit(3)
        }
      }
      .frame(maxWidth: .infinity, alignment: .leading)
      .foregroundStyle(.white)
      .accessibilityElement(children: .combine)

      if phase.canInterrupt {
        Button(intent: InterruptNeoVoiceIntent(activityID: context.activityID)) {
          Image(systemName: "stop.fill")
            .font(.system(size: 14, weight: .semibold))
            .frame(width: 44, height: 44)
            .foregroundStyle(.white)
            .background(.white.opacity(0.14), in: Circle())
            .contentShape(Circle())
        }
        .buttonStyle(.plain)
        .accessibilityLabel("Interromper")
      }
    }
  }
}

private struct VoicePhase {
  let context: ActivityViewContext<NeoVoiceActivity>

  var title: String {
    if context.isStale { return "Sessão encerrada" }
    switch context.state.phase {
    case .listening: return "Ouvindo"
    case .reply: return "Resposta de teste"
    case .unavailable: return "Escuta encerrada"
    }
  }

  var tint: Color {
    switch context.isStale ? .unavailable : context.state.phase {
    case .listening: return Color(red: 0.35, green: 0.72, blue: 1)
    case .reply: return Color(red: 0.62, green: 0.90, blue: 0.80)
    case .unavailable: return .gray
    }
  }

  var canInterrupt: Bool {
    !context.isStale && context.state.phase != .unavailable
  }

  var symbol: some View {
    Group {
      if !context.isStale && context.state.phase == .listening {
        VoiceWaveform(heights: context.state.barHeights ?? NeoVoiceActivity.restingBarHeights)
      } else {
        Image(systemName: icon)
          .font(.system(size: 14, weight: .semibold))
      }
    }
    .foregroundStyle(tint)
  }

  private var icon: String {
    if context.isStale { return "waveform.slash" }
    switch context.state.phase {
    case .listening: return "waveform"
    case .reply: return "speaker.wave.2.fill"
    case .unavailable: return "waveform.slash"
    }
  }
}

private struct VoiceWaveform: View {
  let heights: [Int]

  var body: some View {
    HStack(alignment: .center, spacing: 1.5) {
      ForEach(heights.indices, id: \.self) { index in
        Capsule()
          .frame(width: 3, height: CGFloat(heights[index]))
      }
    }
    .frame(width: 21, height: 24)
    .animation(.easeInOut(duration: 0.32), value: heights)
  }
}
