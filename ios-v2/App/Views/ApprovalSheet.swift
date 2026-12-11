import SwiftUI

/// "Нужно разрешение": the agent wants to run a command that changes things.
struct ApprovalSheet: View {
    @EnvironmentObject private var model: AppModel
    var approval: PendingApproval
    var showBit: Bool

    @State private var always = false
    @State private var sending = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 14) {
                if showBit {
                    BitGlyph(emotion: .surprised, size: 52, animated: true)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text("Нужно разрешение")
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundStyle(RB.text)
                    Text("\(model.title(of: approval.sessionID)) · \(model.activeServer?.name ?? "")")
                        .font(.rbCallout)
                        .foregroundStyle(RB.text2)
                        .lineLimit(1)
                }
            }
            .padding(.top, 28)

            ScrollView {
                HStack(alignment: .firstTextBaseline, spacing: 10) {
                    Text("$").foregroundStyle(RB.text3)
                    Text(approval.input)
                        .foregroundStyle(RB.text)
                        .textSelection(.enabled)
                    Spacer(minLength: 0)
                }
                .font(.system(size: 16, design: .monospaced))
                .padding(18)
            }
            .frame(maxHeight: 160)
            .fixedSize(horizontal: false, vertical: true)
            .background(RoundedRectangle(cornerRadius: 18, style: .continuous).fill(RB.fill))
            .padding(.top, 24)

            Text(explanation)
                .font(.rbBodyLarge)
                .foregroundStyle(approval.destructive ? RB.red : RB.text2)
                .padding(.top, 20)

            Rectangle().fill(RB.hairline).frame(height: 1).padding(.top, 20)
            Toggle(isOn: $always) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Разрешать такие команды").font(.rbBodyLarge).foregroundStyle(RB.text)
                    Text("до конца этой задачи").font(.rbFootnote).foregroundStyle(RB.text2)
                }
            }
            .tint(RB.text)
            .padding(.vertical, 14)
            Rectangle().fill(RB.hairline).frame(height: 1)

            HStack(spacing: 12) {
                Button("Отклонить") { send(false) }
                    .buttonStyle(SecondaryButtonStyle())
                Button("Разрешить") { send(true) }
                    .buttonStyle(PrimaryButtonStyle())
            }
            .disabled(sending)
            .padding(.top, 24)
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 12)
        .presentationDetents([.medium, .large])
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(40)
        .presentationBackground(RB.raised)
    }

    private var explanation: String {
        if approval.destructive {
            return "Команда удаляет или перезаписывает данные. Проверь её, прежде чем разрешать."
        }
        return "Агент хочет выполнить эту команду в проекте \(model.workspaceName). Без ответа через 3 минуты она будет отклонена."
    }

    private func send(_ approved: Bool) {
        sending = true
        Task {
            await model.answer(approval, approved: approved, always: approved && always)
            sending = false
        }
    }
}
