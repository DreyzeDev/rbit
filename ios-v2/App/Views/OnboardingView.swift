import AVFoundation
import SwiftUI
import UIKit

/// First screen: Bit says hello, three steps, and the QR button.
struct OnboardingView: View {
    @ObservedObject var settings: AppSettings
    @State private var showScanner = false
    @State private var showManual = false
    @State private var showHow = false
    @State private var copied = false

    private let command = "rbit mobile"

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Spacer(minLength: 24)
            HStack {
                Spacer()
                BitView(emotion: .hello, bodyOnly: false)
                    .frame(width: 220, height: 160)
                Spacer()
            }
            Spacer(minLength: 24)

            Text("Агент на твоём компьютере.\nПульт в кармане.")
                .font(.system(size: 34, weight: .semibold))
                .foregroundStyle(RB.text)
                .fixedSize(horizontal: false, vertical: true)
            Text("Ставь задачи с телефона, смотри шаги агента и отвечай, когда он спрашивает.")
                .font(.rbBodyLarge)
                .foregroundStyle(RB.text2)
                .padding(.top, 12)

            VStack(alignment: .leading, spacing: 16) {
                stepRow("01", "Установи rbit на компьютер")
                stepRow("02", "Запусти команду в папке проекта")
                stepRow("03", "Отсканируй QR-код телефоном")
            }
            .padding(.top, 28)

            HStack {
                Text("$ ").foregroundColor(RB.text3) + Text(command).foregroundColor(RB.text)
                Spacer()
                Button(copied ? "Скопировано" : "Скопировать") {
                    UIPasteboard.general.string = command
                    copied = true
                }
                .font(.rbSubhead)
                .foregroundStyle(RB.text2)
                .buttonStyle(.plain)
            }
            .font(.rbMono)
            .padding(.horizontal, 18)
            .frame(height: 52)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(RB.fill))
            .padding(.top, 24)

            Spacer(minLength: 24)

            HStack(spacing: 24) {
                Button("Как это устроено") { showHow = true }
                Button("Ввести вручную") { showManual = true }
            }
            .font(.rbSubhead)
            .foregroundStyle(RB.text2)
            .buttonStyle(.plain)
            .frame(maxWidth: .infinity)
            .padding(.bottom, 16)

            Button {
                showScanner = true
            } label: {
                Label("Отсканировать QR-код", systemImage: "qrcode.viewfinder")
            }
            .buttonStyle(PrimaryButtonStyle())
        }
        .padding(.horizontal, 24)
        .padding(.bottom, 8)
        .background(RB.bg.ignoresSafeArea())
        .sheet(isPresented: $showScanner) { ConnectSheet(startWithScanner: true) }
        .sheet(isPresented: $showManual) { ConnectSheet(startWithScanner: false) }
        .sheet(isPresented: $showHow) { HowItWorks() }
    }

    private func stepRow(_ number: String, _ text: String) -> some View {
        HStack(spacing: 16) {
            Text(number).font(.rbMonoSmall).foregroundStyle(RB.text3)
            Text(text).font(.rbBodyLarge).foregroundStyle(RB.text)
        }
    }
}

struct HowItWorks: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            Text("Как это устроено").font(.rbTitle).foregroundStyle(RB.text)
            Text("Агент работает на твоём компьютере, в папке проекта. Команда `rbit mobile` открывает к нему вход в домашней сети и печатает QR-код с адресом и ключом.")
            Text("Телефон подключается напрямую к компьютеру по Wi-Fi. Ключ хранится в Keychain. Опасные команды агент сначала присылает на телефон, и ты решаешь, разрешить их или нет.")
            Text("Компьютер и телефон должны быть в одной сети.")
            Spacer()
        }
        .font(.rbBodyLarge)
        .foregroundStyle(RB.text2)
        .padding(24)
        .padding(.top, 12)
        .presentationDetents([.medium])
        .presentationBackground(RB.raised)
    }
}

/// Adds a computer: scan the QR code from `rbit mobile`, or paste the link, or type address and token.
struct ConnectSheet: View {
    @EnvironmentObject private var model: AppModel
    @Environment(\.dismiss) private var dismiss
    var startWithScanner = true

    @State private var scanning = true
    @State private var address = ""
    @State private var token = ""
    @State private var busy = false
    @State private var error: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("Добавить компьютер").font(.rbTitle).foregroundStyle(RB.text)
                Spacer()
                CircleIconButton(systemName: "xmark") { dismiss() }
            }

            if scanning {
                QRScanner { value in
                    guard !busy else { return }
                    address = value
                    connect()
                }
                .frame(height: 320)
                .clipShape(RoundedRectangle(cornerRadius: 24, style: .continuous))
                .overlay(
                    RoundedRectangle(cornerRadius: 24, style: .continuous).strokeBorder(RB.hairlineStrong)
                )
                Text("Наведи камеру на QR-код, который напечатал `rbit mobile`.")
                    .font(.rbCallout)
                    .foregroundStyle(RB.text2)
                Button("Ввести адрес вручную") { scanning = false }
                    .font(.rbSubhead)
                    .foregroundStyle(RB.text)
                    .buttonStyle(.plain)
            } else {
                field("Адрес или ссылка rbit://connect…", text: $address, mono: true)
                field("Токен (если не в ссылке)", text: $token, mono: true)
                Button {
                    if let pasted = UIPasteboard.general.string { address = pasted }
                } label: {
                    Label("Вставить ссылку", systemImage: "doc.on.clipboard")
                }
                .font(.rbSubhead)
                .foregroundStyle(RB.text)
                .buttonStyle(.plain)
                Button("Сканировать QR-код") { scanning = true }
                    .font(.rbSubhead)
                    .foregroundStyle(RB.text2)
                    .buttonStyle(.plain)
            }

            if let error {
                Text(error).font(.rbCallout).foregroundStyle(RB.red)
            }

            Spacer(minLength: 0)

            if !scanning {
                Button {
                    connect()
                } label: {
                    if busy { ProgressView().tint(RB.onPrimary) } else { Text("Подключить") }
                }
                .buttonStyle(PrimaryButtonStyle())
                .disabled(busy || address.trimmingCharacters(in: .whitespaces).isEmpty)
            }
        }
        .padding(24)
        .background(RB.raised.ignoresSafeArea())
        .presentationDetents([.large])
        .onAppear { scanning = startWithScanner }
    }

    private func field(_ title: String, text: Binding<String>, mono: Bool) -> some View {
        TextField(title, text: text)
            .font(mono ? .rbMono : .rbBody)
            .textInputAutocapitalization(.never)
            .autocorrectionDisabled()
            .keyboardType(.URL)
            .padding(.horizontal, 16)
            .frame(height: 52)
            .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(RB.fill))
    }

    private func connect() {
        busy = true
        error = nil
        Task {
            do {
                try await model.connect(address: address, token: token.isEmpty ? nil : token)
                UINotificationFeedbackGenerator().notificationOccurred(.success)
                dismiss()
            } catch {
                self.error = (error as? LocalizedError)?.errorDescription ?? error.localizedDescription
                scanning = false
            }
            busy = false
        }
    }
}

/// Camera QR reader built on AVFoundation.
struct QRScanner: UIViewControllerRepresentable {
    var onCode: (String) -> Void

    func makeUIViewController(context: Context) -> ScannerController {
        let controller = ScannerController()
        controller.onCode = onCode
        return controller
    }

    func updateUIViewController(_ controller: ScannerController, context: Context) {
        controller.onCode = onCode
    }

    final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
        var onCode: ((String) -> Void)?
        private let session = AVCaptureSession()
        private var preview: AVCaptureVideoPreviewLayer?
        private var delivered = false

        override func viewDidLoad() {
            super.viewDidLoad()
            view.backgroundColor = .black
            AVCaptureDevice.requestAccess(for: .video) { granted in
                DispatchQueue.main.async {
                    if granted { self.configure() } else { self.showDenied() }
                }
            }
        }

        override func viewDidLayoutSubviews() {
            super.viewDidLayoutSubviews()
            preview?.frame = view.bounds
        }

        override func viewWillDisappear(_ animated: Bool) {
            super.viewWillDisappear(animated)
            let session = self.session
            DispatchQueue.global(qos: .userInitiated).async { session.stopRunning() }
        }

        private func configure() {
            guard let device = AVCaptureDevice.default(for: .video),
                  let input = try? AVCaptureDeviceInput(device: device),
                  session.canAddInput(input) else { showDenied(); return }
            session.addInput(input)
            let output = AVCaptureMetadataOutput()
            guard session.canAddOutput(output) else { return }
            session.addOutput(output)
            output.setMetadataObjectsDelegate(self, queue: .main)
            output.metadataObjectTypes = [.qr]
            let layer = AVCaptureVideoPreviewLayer(session: session)
            layer.videoGravity = .resizeAspectFill
            layer.frame = view.bounds
            view.layer.addSublayer(layer)
            preview = layer
            let session = self.session
            DispatchQueue.global(qos: .userInitiated).async { session.startRunning() }
        }

        private func showDenied() {
            let label = UILabel()
            label.text = "Нет доступа к камере. Разреши его в Настройках или введи адрес вручную."
            label.textColor = .white
            label.numberOfLines = 0
            label.textAlignment = .center
            label.translatesAutoresizingMaskIntoConstraints = false
            view.addSubview(label)
            NSLayoutConstraint.activate([
                label.centerYAnchor.constraint(equalTo: view.centerYAnchor),
                label.leadingAnchor.constraint(equalTo: view.leadingAnchor, constant: 24),
                label.trailingAnchor.constraint(equalTo: view.trailingAnchor, constant: -24),
            ])
        }

        func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput metadataObjects: [AVMetadataObject],
                            from connection: AVCaptureConnection) {
            guard !delivered,
                  let code = metadataObjects.compactMap({ $0 as? AVMetadataMachineReadableCodeObject }).first?.stringValue
            else { return }
            delivered = true
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
            onCode?(code)
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in self?.delivered = false }
        }
    }
}
