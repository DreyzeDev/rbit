import ActivityKit
import AppIntents
import SwiftUI
import WidgetKit

/// Lock screen and Dynamic Island for one agent turn (Figma section v8).
struct RbitLiveActivityWidget: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: RbitActivityAttributes.self) { context in
            LockScreenActivityView(attributes: context.attributes, state: context.state)
                .activityBackgroundTint(Color.black.opacity(0.46))
                .activitySystemActionForegroundColor(.white)
                .widgetURL(LA.url(context.attributes))
        } dynamicIsland: { context in
            let state = context.state
            let attributes = context.attributes
            return DynamicIsland {
                DynamicIslandExpandedRegion(.leading) {
                    BitGlyph(emotion: LA.emotion(state.phase), size: 34, tile: Color.white.opacity(0.08))
                        .padding(.leading, 4)
                }
                DynamicIslandExpandedRegion(.trailing) {
                    LA.counter(state, size: 22)
                        .padding(.trailing, 4)
                }
                DynamicIslandExpandedRegion(.center) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(LA.caption(state.phase))
                            .font(.system(size: 11, weight: .semibold))
                            .tracking(0.6)
                            .foregroundStyle(LA.tint(state.phase))
                        Text(attributes.title)
                            .font(.system(size: 15, weight: .semibold))
                            .foregroundStyle(.white)
                            .lineLimit(1)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                DynamicIslandExpandedRegion(.bottom) {
                    VStack(alignment: .leading, spacing: 10) {
                        SegmentedProgress(done: state.done, total: state.total, tint: LA.tint(state.phase))
                        ActivityFooter(attributes: attributes, state: state, compact: true)
                    }
                    .padding(.top, 6)
                }
            } compactLeading: {
                BitGlyph(emotion: LA.emotion(state.phase), size: 22, tile: .clear)
            } compactTrailing: {
                switch state.phase {
                case .waiting:
                    Image(systemName: "hand.raised.fill").foregroundStyle(LA.waiting)
                case .done:
                    Image(systemName: "checkmark").font(.system(size: 13, weight: .bold)).foregroundStyle(LA.done)
                case .failed:
                    Image(systemName: "xmark").font(.system(size: 13, weight: .bold)).foregroundStyle(LA.failed)
                case .running:
                    if state.total > 0 {
                        Text("\(state.done)/\(state.total)")
                            .font(.system(size: 14, weight: .semibold).monospacedDigit())
                            .foregroundStyle(LA.running)
                    } else {
                        Text(state.startedAt, style: .timer)
                            .font(.system(size: 14, weight: .semibold).monospacedDigit())
                            .foregroundStyle(LA.running)
                            .frame(maxWidth: 44)
                    }
                }
            } minimal: {
                BitGlyph(emotion: LA.emotion(state.phase), size: 20, tile: .clear)
            }
            .keylineTint(LA.tint(state.phase))
            .widgetURL(LA.url(attributes))
        }
    }
}

// MARK: lock screen

struct LockScreenActivityView: View {
    var attributes: RbitActivityAttributes
    var state: RbitActivityAttributes.ContentState

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .top, spacing: 12) {
                BitGlyph(emotion: LA.emotion(state.phase), size: 40, tile: Color.white.opacity(0.08))
                VStack(alignment: .leading, spacing: 3) {
                    Text("RBIT · " + LA.caption(state.phase))
                        .font(.system(size: 11, weight: .semibold))
                        .tracking(0.6)
                        .foregroundStyle(LA.tint(state.phase))
                    Text(attributes.title)
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    Text(attributes.computer)
                        .font(.system(size: 12))
                        .foregroundStyle(.white.opacity(0.55))
                        .lineLimit(1)
                }
                Spacer(minLength: 8)
                LA.counter(state, size: 28)
            }
            SegmentedProgress(done: state.done, total: state.total, tint: LA.tint(state.phase))
            ActivityFooter(attributes: attributes, state: state, compact: false)
        }
        .padding(16)
    }
}

/// The phase-specific bottom: approval buttons, the current step, or the result.
struct ActivityFooter: View {
    var attributes: RbitActivityAttributes
    var state: RbitActivityAttributes.ContentState
    var compact: Bool

    var body: some View {
        switch state.phase {
        case .waiting:
            VStack(alignment: .leading, spacing: 10) {
                if let command = state.command, !command.isEmpty {
                    Text("$ " + command)
                        .font(.system(size: 13, design: .monospaced))
                        .foregroundStyle(.white)
                        .lineLimit(compact ? 1 : 2)
                        .padding(.horizontal, 10)
                        .padding(.vertical, 7)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.white.opacity(0.1)))
                }
                if let id = state.approvalID {
                    HStack(spacing: 10) {
                        Button(intent: AnswerApprovalIntent(approvalID: id, approved: false)) {
                            Text("Отклонить")
                                .font(.system(size: 15, weight: .semibold))
                                .frame(maxWidth: .infinity)
                                .frame(height: 38)
                        }
                        .tint(Color.white.opacity(0.16))
                        .foregroundStyle(.white)
                        Button(intent: AnswerApprovalIntent(approvalID: id, approved: true)) {
                            Text("Разрешить")
                                .font(.system(size: 15, weight: .semibold))
                                .frame(maxWidth: .infinity)
                                .frame(height: 38)
                        }
                        .tint(.white)
                        .foregroundStyle(.black)
                    }
                    .buttonStyle(.borderedProminent)
                    .buttonBorderShape(.capsule)
                }
            }
        case .running:
            VStack(alignment: .leading, spacing: 4) {
                HStack(spacing: 6) {
                    Circle().fill(LA.running).frame(width: 6, height: 6)
                    Text(state.stepNumber > 0 ? "Шаг \(state.stepNumber) · \(state.step)" : state.step)
                        .font(.system(size: 14, weight: .medium))
                        .foregroundStyle(.white)
                        .lineLimit(1)
                    Spacer(minLength: 4)
                    Text(state.startedAt, style: .timer)
                        .font(.system(size: 13).monospacedDigit())
                        .foregroundStyle(.white.opacity(0.55))
                        .multilineTextAlignment(.trailing)
                        .frame(maxWidth: 56, alignment: .trailing)
                }
                if !state.detail.isEmpty {
                    Text(state.detail)
                        .font(.system(size: 12, design: .monospaced))
                        .foregroundStyle(.white.opacity(0.55))
                        .lineLimit(1)
                        .padding(.leading, 12)
                }
            }
        case .done, .failed:
            HStack(spacing: 8) {
                Image(systemName: state.phase == .done ? "checkmark" : "xmark")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(LA.tint(state.phase))
                Text(state.step)
                    .font(.system(size: 14, weight: .medium))
                    .foregroundStyle(.white)
                    .lineLimit(1)
                Spacer(minLength: 4)
                if state.added + state.removed > 0 {
                    Text("+\(state.added)").foregroundColor(LA.done)
                        + Text(" −\(state.removed)").foregroundColor(LA.failed)
                }
                if !compact {
                    Link(destination: LA.url(attributes)) {
                        Text("Открыть")
                            .font(.system(size: 14, weight: .semibold))
                            .foregroundStyle(.black)
                            .padding(.horizontal, 14)
                            .frame(height: 30)
                            .background(Capsule().fill(.white))
                    }
                }
            }
            .font(.system(size: 13, weight: .medium).monospacedDigit())
        }
    }
}

/// Thin segments, one per step when the total is known and small; a plain bar otherwise.
struct SegmentedProgress: View {
    var done: Int
    var total: Int
    var tint: Color

    var body: some View {
        if total > 0 && total <= 12 {
            HStack(spacing: 4) {
                ForEach(0..<total, id: \.self) { index in
                    Capsule()
                        .fill(index < done ? tint : Color.white.opacity(0.16))
                        .frame(height: 4)
                }
            }
        } else {
            GeometryReader { proxy in
                ZStack(alignment: .leading) {
                    Capsule().fill(Color.white.opacity(0.16))
                    Capsule()
                        .fill(tint)
                        .frame(width: proxy.size.width * fraction)
                }
            }
            .frame(height: 4)
        }
    }

    private var fraction: CGFloat {
        guard total > 0 else { return 0.35 }
        return min(1, CGFloat(done) / CGFloat(total))
    }
}

enum LA {
    static let waiting = RB.laWaiting
    static let running = RB.laRunning
    static let done = RB.laDone
    static let failed = RB.laFailed

    static func tint(_ phase: RbitActivityAttributes.Phase) -> Color {
        switch phase {
        case .waiting: return waiting
        case .running: return running
        case .done: return done
        case .failed: return failed
        }
    }

    static func caption(_ phase: RbitActivityAttributes.Phase) -> String {
        switch phase {
        case .waiting: return "НУЖНО РАЗРЕШЕНИЕ"
        case .running: return "РАБОТАЕТ"
        case .done: return "ГОТОВО"
        case .failed: return "НЕ ВЫШЛО"
        }
    }

    static func emotion(_ phase: RbitActivityAttributes.Phase) -> BitEmotion {
        switch phase {
        case .waiting: return .surprised
        case .running: return .working
        case .done: return .success
        case .failed: return .error
        }
    }

    static func url(_ attributes: RbitActivityAttributes) -> URL {
        URL(string: "rbit://session/\(attributes.sessionID)") ?? URL(string: "rbit://")!
    }

    @ViewBuilder
    static func counter(_ state: RbitActivityAttributes.ContentState, size: CGFloat) -> some View {
        if state.total > 0 {
            HStack(alignment: .firstTextBaseline, spacing: 1) {
                Text("\(state.done)")
                    .font(.system(size: size, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.white)
                Text("/\(state.total)")
                    .font(.system(size: size * 0.6, weight: .semibold).monospacedDigit())
                    .foregroundStyle(.white.opacity(0.5))
            }
        }
    }
}
