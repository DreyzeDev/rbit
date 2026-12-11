import SwiftUI

// MARK: buttons

/// Round 40 pt button on a fill, used in top bars.
struct CircleIconButton: View {
    var systemName: String
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Image(systemName: systemName)
                .font(.system(size: 17, weight: .medium))
                .foregroundStyle(RB.text)
                .frame(width: 40, height: 40)
                .background(Circle().fill(RB.fill))
        }
        .buttonStyle(.plain)
    }
}

/// Primary action: a pill in the text colour (white on dark).
struct PrimaryButtonStyle: ButtonStyle {
    var tint: Color = RB.primary
    var foreground: Color = RB.onPrimary

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.rbHeadline)
            .foregroundStyle(foreground)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(Capsule().fill(tint))
            .opacity(configuration.isPressed ? 0.85 : 1)
            .scaleEffect(configuration.isPressed ? 0.98 : 1)
    }
}

struct SecondaryButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.rbHeadline)
            .foregroundStyle(RB.text)
            .frame(maxWidth: .infinity, minHeight: 56)
            .background(Capsule().fill(RB.fill))
            .opacity(configuration.isPressed ? 0.8 : 1)
    }
}

/// Small accent pill, e.g. "Открыть" next to a waiting session.
struct AccentPill: View {
    var title: String
    var action: () -> Void

    var body: some View {
        Button(action: action) {
            Text(title)
                .font(.rbSubhead)
                .foregroundStyle(RB.accent)
                .padding(.horizontal, 14)
                .frame(height: 34)
                .background(Capsule().fill(RB.accentSoft))
        }
        .buttonStyle(.plain)
    }
}

// MARK: text bits

struct SectionHeader: View {
    var title: String

    var body: some View {
        Text(title)
            .font(.rbFootnoteMedium)
            .foregroundStyle(RB.text2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.top, 24)
            .padding(.bottom, 8)
    }
}

struct DiffCount: View {
    var added: Int
    var removed: Int
    var font: Font = .rbCallout

    var body: some View {
        HStack(spacing: 6) {
            if added > 0 { Text("+\(added)").foregroundStyle(RB.green) }
            if removed > 0 { Text("−\(removed)").foregroundStyle(RB.red) }
        }
        .font(font)
        .monospacedDigit()
    }
}

/// A coloured status dot.
struct StatusDot: View {
    var color: Color
    var body: some View {
        Circle().fill(color).frame(width: 8, height: 8)
    }
}

/// Elapsed time that ticks every second.
struct ElapsedText: View {
    var since: Date
    var until: Date?

    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { context in
            Text(Clock.elapsed(from: since, to: until ?? context.date))
                .monospacedDigit()
        }
    }
}

// MARK: steps

/// One agent step as a quiet grey line: ✓ done, clock while running, ✕ on failure.
struct StepLine: View {
    var step: Step
    var compact: Bool = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            icon
                .font(.system(size: compact ? 13 : 14, weight: .medium))
                .frame(width: 18)
            Text(step.title)
                .font(compact ? .rbCallout : .rbBody)
                .foregroundStyle(step.isRunning ? RB.text : RB.text2)
                .lineLimit(1)
                .truncationMode(.middle)
        }
    }

    @ViewBuilder private var icon: some View {
        if step.isRunning {
            Image(systemName: "clock").foregroundStyle(RB.accent)
        } else if step.isFailed {
            Image(systemName: "xmark").foregroundStyle(RB.red)
        } else {
            Image(systemName: "checkmark").foregroundStyle(RB.text3)
        }
    }
}

// MARK: composer

/// The main action of every screen: one input pinned to the bottom with mode and branch chips.
struct Composer: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    var placeholder: String
    var isRunning: Bool = false
    var onSend: (String) -> Void
    var onStop: () -> Void = {}
    var onNewSession: (() -> Void)?

    @State private var text = ""
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            TextField(placeholder, text: $text, axis: .vertical)
                .font(.rbBodyLarge)
                .foregroundStyle(RB.text)
                .lineLimit(1...6)
                .focused($focused)
                .padding(.horizontal, 4)
                .submitLabel(.send)

            HStack(spacing: 8) {
                plusMenu
                agentMenu
                if let branch = model.branch {
                    Chip(icon: "arrow.triangle.branch", title: branch)
                }
                Spacer(minLength: 0)
                Button {
                    focused = true
                } label: {
                    Image(systemName: "mic")
                        .font(.system(size: 18))
                        .foregroundStyle(RB.text2)
                        .frame(width: 36, height: 36)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Диктовка: нажми микрофон на клавиатуре")
                sendButton
            }
        }
        .padding(.horizontal, 14)
        .padding(.top, 14)
        .padding(.bottom, 10)
        .background(
            RoundedRectangle(cornerRadius: 28, style: .continuous)
                .fill(RB.raised)
                .overlay(
                    RoundedRectangle(cornerRadius: 28, style: .continuous)
                        .strokeBorder(RB.hairlineStrong, lineWidth: 1)
                )
        )
        .padding(.horizontal, 12)
        .padding(.bottom, 6)
        .background(alignment: .top) {
            // Content fades out under the composer instead of being cut.
            LinearGradient(colors: [RB.bg.opacity(0), RB.bg], startPoint: .top, endPoint: .center)
                .padding(.top, -28)
                .allowsHitTesting(false)
        }
    }

    private var canSend: Bool { !text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }

    @ViewBuilder private var sendButton: some View {
        if isRunning && !canSend {
            Button(action: onStop) {
                Image(systemName: "stop.fill")
                    .font(.system(size: 14, weight: .bold))
                    .foregroundStyle(RB.onPrimary)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(RB.primary))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Остановить")
        } else {
            Button {
                let value = text
                text = ""
                onSend(value)
            } label: {
                Image(systemName: "arrow.up")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(RB.onPrimary)
                    .frame(width: 44, height: 44)
                    .background(Circle().fill(canSend ? RB.primary : RB.text3))
            }
            .buttonStyle(.plain)
            .disabled(!canSend || isRunning)
            .accessibilityLabel("Отправить")
        }
    }

    private var plusMenu: some View {
        Menu {
            if let onNewSession {
                Button {
                    onNewSession()
                } label: {
                    Label("Новая сессия", systemImage: "square.and.pencil")
                }
            }
            Picker("Модель", selection: $settings.model) {
                Text("Как на компьютере").tag("")
                ForEach(model.models) { entry in
                    Text(entry.label).tag(entry.id)
                }
            }
            Picker("Усилие", selection: $settings.effort) {
                Text("Как на компьютере").tag("")
                ForEach(model.status?.efforts ?? ["auto", "low", "medium", "high"], id: \.self) { value in
                    Text(EffortLabel.text(value)).tag(value)
                }
            }
        } label: {
            Image(systemName: "plus")
                .font(.system(size: 16, weight: .medium))
                .foregroundStyle(RB.text)
                .frame(width: 36, height: 36)
                .background(Circle().fill(RB.fill))
        }
    }

    private var agentMenu: some View {
        Menu {
            Picker("Режим", selection: $settings.agent) {
                ForEach(model.agents) { agent in
                    Text(agent.label).tag(agent.name)
                }
            }
        } label: {
            Chip(icon: nil, title: model.currentAgent.label, chevron: true)
        }
    }
}

struct Chip: View {
    var icon: String?
    var title: String
    var chevron: Bool = false

    var body: some View {
        HStack(spacing: 5) {
            if let icon {
                Image(systemName: icon).font(.system(size: 12, weight: .medium))
            }
            Text(title).font(.rbSubhead).lineLimit(1)
            if chevron {
                Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold))
            }
        }
        .foregroundStyle(RB.text)
        .padding(.horizontal, 12)
        .frame(height: 36)
        .background(Capsule().fill(RB.fill))
    }
}

enum EffortLabel {
    static func text(_ value: String) -> String {
        switch value {
        case "auto": return "Авто"
        case "low": return "Низкое"
        case "medium": return "Среднее"
        case "high": return "Высокое"
        default: return value
        }
    }
}

// MARK: misc

/// A banner for a short error, shown over the content.
struct NoticeBanner: View {
    var text: String
    var onClose: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.circle").foregroundStyle(RB.red)
            Text(text).font(.rbCallout).foregroundStyle(RB.text)
            Spacer(minLength: 0)
            Button(action: onClose) {
                Image(systemName: "xmark").font(.system(size: 13, weight: .semibold)).foregroundStyle(RB.text2)
            }
            .buttonStyle(.plain)
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(RB.fill))
        .padding(.horizontal, 12)
    }
}
