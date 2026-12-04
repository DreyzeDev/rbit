import SwiftUI
import UIKit

struct AddServerView: View {
    @EnvironmentObject private var app: AppState
    @Environment(\.dismiss) private var dismiss

    @State private var apiKey = ""
    @State private var errorMessage: String?
    @State private var isConnecting = false

    var body: some View {
        ZStack {
            RbitScreenBackground()

            ScrollView {
                VStack(alignment: .leading, spacing: 20) {
                    header
                    intro
                    formCard
                    if let errorMessage {
                        errorCard(errorMessage)
                    }
                    connectButton
                    hintCard
                }
                .padding(.horizontal, 20)
                .padding(.top, 16)
                .padding(.bottom, 28)
            }
            .scrollIndicators(.hidden)
            .scrollDismissesKeyboard(.interactively)
        }
        .presentationDragIndicator(.visible)
        .presentationCornerRadius(24)
    }

    private var header: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 6) {
                BrandMark(size: 24)
                Text("API-ключ rbit")
                    .font(RbitFont.ui(24, weight: .bold))
                    .foregroundStyle(Color.rbitText)
            }
            Spacer()
            IconButton(icon: "xmark", size: 32) {
                dismiss()
            }
        }
    }

    private var intro: some View {
        Text("Для каждого пользователя автоматически создаётся личный облачный компьютер. Вставьте свой API-ключ rbit, чтобы запускать задачи.")
            .font(RbitFont.ui(13))
            .foregroundStyle(Color.rbitDim)
            .fixedSize(horizontal: false, vertical: true)
    }

    private var formCard: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("API-ключ")
                    .font(RbitFont.mono(10, weight: .semibold))
                    .foregroundStyle(Color.rbitDim)
                Spacer()
                Button {
                    if let pasted = UIPasteboard.general.string {
                        apiKey = pasted.trimmingCharacters(in: .whitespacesAndNewlines)
                        errorMessage = nil
                        Haptics.tap()
                    }
                } label: {
                    HStack(spacing: 6) {
                        Image(systemName: "doc.on.clipboard")
                        Text("Вставить")
                    }
                }
                .buttonStyle(RbitGhostButtonStyle())
            }

            SecureField("rbit_gift_...", text: $apiKey)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .font(RbitFont.mono(13))
                .foregroundStyle(Color.rbitText)
                .tint(Color.rbitAccent)
                .padding(.horizontal, 12)
                .frame(height: 44)
                .background(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .fill(Color.rbitCodeBackground)
                )
                .overlay(
                    RoundedRectangle(cornerRadius: 12, style: .continuous)
                        .strokeBorder(Color.rbitBorder, lineWidth: 1)
                )

            Text("Ключ хранится локально в Keychain на вашем iPhone.")
                .font(RbitFont.ui(11))
                .foregroundStyle(Color.rbitFaint)
        }
        .rbitCard(padding: 16, radius: 18)
    }

    private var connectButton: some View {
        Button {
            connect()
        } label: {
            HStack(spacing: 8) {
                if isConnecting {
                    ProgressView()
                        .tint(Color(hex: 0x141414))
                        .scaleEffect(0.85)
                }
                Text(isConnecting ? "Подключаем облако..." : "Подключить облако")
            }
        }
        .buttonStyle(RbitPrimaryButtonStyle())
        .disabled(isConnecting || apiKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
        .opacity(apiKey.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? 0.5 : 1)
    }

    private var hintCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Где взять ключ")
                .font(RbitFont.mono(10, weight: .semibold))
                .foregroundStyle(Color.rbitDim)
            Text("Получите бесплатный ключ на rbit.moonfacet.com или в Telegram-боте @apiforrbitbot.")
                .font(RbitFont.ui(12))
                .foregroundStyle(Color.rbitDim)
                .fixedSize(horizontal: false, vertical: true)
            if let url = URL(string: CloudBetaDefaults.keyPortalURL) {
                Link("Открыть rbit.moonfacet.com", destination: url)
                    .font(RbitFont.mono(11, weight: .medium))
                    .foregroundStyle(Color.rbitAccent)
                    .padding(.top, 2)
            }
        }
        .rbitCard(padding: 16, radius: 18)
    }

    private func errorCard(_ message: String) -> some View {
        HStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(Color.rbitRed)
            Text(message)
                .font(RbitFont.ui(12))
                .foregroundStyle(Color.rbitText)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .fill(Color.rbitRed.opacity(0.10))
        )
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .strokeBorder(Color.rbitRed.opacity(0.30), lineWidth: 1)
        )
    }

    private func connect() {
        isConnecting = true
        errorMessage = nil
        Task {
            let err = await app.saveApiKey(apiKey)
            isConnecting = false
            if let err {
                errorMessage = err
                Haptics.error()
            } else {
                dismiss()
            }
        }
    }
}
