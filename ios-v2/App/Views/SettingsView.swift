import SwiftUI
import UserNotifications

/// Settings: computers, defaults for new turns, notifications and look.
struct SettingsView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    @State private var showConnect = false

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                Text("Настройки")
                    .font(.rbLargeTitle)
                    .foregroundStyle(RB.text)
                    .padding(.top, 12)

                SectionHeader(title: "Компьютер")
                ForEach(model.servers) { server in
                    Button {
                        model.path.append(.computer(server.id))
                    } label: {
                        SettingsRow(title: server.name, value: serverState(server), chevron: true) {
                            Image(systemName: "laptopcomputer")
                        }
                    }
                    .buttonStyle(.plain)
                }
                Button {
                    showConnect = true
                } label: {
                    SettingsRow(title: "Добавить компьютер", value: nil, chevron: false) {
                        Image(systemName: "plus")
                    }
                }
                .buttonStyle(.plain)

                SectionHeader(title: "Агент")
                SettingsPicker(title: "Модель", selection: $settings.model,
                               options: [("", "Как на компьютере")] + model.models.map { ($0.id, $0.label) })
                SettingsPicker(title: "Режим", selection: $settings.agent,
                               options: model.agents.map { ($0.name, $0.label) })
                SettingsPicker(title: "Усилие", selection: $settings.effort,
                               options: [("", "Как на компьютере")]
                                   + (model.status?.efforts ?? []).map { ($0, EffortLabel.text($0)) })
                SettingsRow(title: "Разрешения", value: approvalsLabel, chevron: false) { EmptyView() }
                Text("Как агент спрашивает разрешения, задаётся на компьютере в настройках rbit.")
                    .font(.rbFootnote)
                    .foregroundStyle(RB.text3)
                    .padding(.bottom, 4)

                SectionHeader(title: "Уведомления")
                SettingsToggle(title: "Когда агент ждёт ответа", isOn: $settings.notifyWhenWaiting)
                    .onChange(of: settings.notifyWhenWaiting) { _, on in
                        if on { Task { _ = await Notifier.requestPermission() } }
                    }
                SettingsToggle(title: "Экран блокировки и Dynamic Island", isOn: $settings.liveActivities)

                SectionHeader(title: "Вид")
                SettingsPicker(title: "Тема", selection: Binding(
                    get: { settings.theme.rawValue },
                    set: { settings.theme = AppSettings.Theme(rawValue: $0) ?? .system }
                ), options: AppSettings.Theme.allCases.map { ($0.rawValue, $0.label) })
                SettingsToggle(title: "Показывать Бита", isOn: $settings.showBit)

                HStack(spacing: 8) {
                    if settings.showBit { BitGlyph(emotion: .hello, size: 22) }
                    Text("rbit \(model.status?.version ?? appVersion) · Бит передаёт привет")
                }
                .font(.rbFootnote)
                .foregroundStyle(RB.text3)
                .frame(maxWidth: .infinity)
                .padding(.top, 36)
            }
            .padding(.horizontal, RB.titleEdge)
            .padding(.bottom, 48)
        }
        .background(RB.bg.ignoresSafeArea())
        .safeAreaInset(edge: .top) { BackBar() }
        .toolbar(.hidden, for: .navigationBar)
        .sheet(isPresented: $showConnect) {
            ConnectSheet(startWithScanner: false)
        }
    }

    private var approvalsLabel: String {
        guard let value = model.status?.approvals else { return "—" }
        return value ? "Спрашивать" : "Без вопросов"
    }

    private var appVersion: String {
        Bundle.main.infoDictionary?["CFBundleShortVersionString"] as? String ?? ""
    }

    private func serverState(_ server: ServerProfile) -> String {
        guard server.id == model.activeServer?.id else { return "" }
        switch model.connection {
        case .online: return "На связи"
        case .connecting: return "Подключаюсь…"
        case .offline: return "Не отвечает"
        case .none: return ""
        }
    }
}

/// One computer: rename, switch to it, or forget it.
struct ComputerView: View {
    @EnvironmentObject private var model: AppModel
    var serverID: String
    @State private var name = ""
    @State private var confirmForget = false

    private var server: ServerProfile? { model.servers.first { $0.id == serverID } }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 0) {
                if let server {
                    Text(server.name)
                        .font(.rbLargeTitle)
                        .foregroundStyle(RB.text)
                        .padding(.top, 12)
                    Text(server.url)
                        .font(.rbMonoSmall)
                        .foregroundStyle(RB.text2)
                        .padding(.top, 6)

                    SectionHeader(title: "Название")
                    TextField("Название", text: $name)
                        .font(.rbBodyLarge)
                        .foregroundStyle(RB.text)
                        .submitLabel(.done)
                        .onSubmit { model.rename(server: server, to: name) }
                        .padding(.vertical, 12)
                    Divider().overlay(RB.hairline)

                    if server.id == model.activeServer?.id {
                        if let path = model.status?.workspace?.path {
                            SectionHeader(title: "Проект")
                            Text(path).font(.rbMonoSmall).foregroundStyle(RB.text2)
                        }
                    } else {
                        Button("Переключиться на этот компьютер") {
                            model.select(server)
                            model.path = []
                        }
                        .buttonStyle(PrimaryButtonStyle())
                        .padding(.top, 28)
                    }

                    Button("Забыть компьютер", role: .destructive) { confirmForget = true }
                        .font(.rbBody)
                        .foregroundStyle(RB.red)
                        .padding(.top, 28)
                }
            }
            .padding(.horizontal, RB.titleEdge)
            .padding(.bottom, 48)
        }
        .background(RB.bg.ignoresSafeArea())
        .safeAreaInset(edge: .top) { BackBar() }
        .toolbar(.hidden, for: .navigationBar)
        .onAppear { name = server?.name ?? "" }
        .onDisappear { if let server { model.rename(server: server, to: name) } }
        .confirmationDialog("Забыть этот компьютер?", isPresented: $confirmForget, titleVisibility: .visible) {
            Button("Забыть", role: .destructive) {
                if let server {
                    model.forget(server: server)
                    if !model.path.isEmpty { model.path.removeLast() }
                }
            }
        } message: {
            Text("Чтобы снова подключиться, понадобится QR-код или токен с компьютера.")
        }
    }
}

struct BackBar: View {
    @EnvironmentObject private var model: AppModel

    var body: some View {
        HStack {
            CircleIconButton(systemName: "chevron.left") {
                if !model.path.isEmpty { model.path.removeLast() }
            }
            Spacer()
        }
        .padding(.horizontal, 16)
        .padding(.vertical, 4)
        .background(RB.bg)
    }
}

struct SettingsRow<Icon: View>: View {
    var title: String
    var value: String?
    var chevron: Bool
    @ViewBuilder var icon: () -> Icon

    var body: some View {
        HStack(spacing: 14) {
            icon()
                .font(.system(size: 17))
                .foregroundStyle(RB.text2)
            Text(title)
                .font(.rbBodyLarge)
                .foregroundStyle(RB.text)
            Spacer(minLength: 8)
            if let value, !value.isEmpty {
                Text(value).font(.rbCallout).foregroundStyle(RB.text2).lineLimit(1)
            }
            if chevron {
                Image(systemName: "chevron.right").font(.system(size: 13, weight: .semibold)).foregroundStyle(RB.text3)
            }
        }
        .padding(.vertical, 13)
        .contentShape(Rectangle())
    }
}

struct SettingsToggle: View {
    var title: String
    @Binding var isOn: Bool

    var body: some View {
        Toggle(isOn: $isOn) {
            Text(title).font(.rbBodyLarge).foregroundStyle(RB.text)
        }
        .tint(RB.green)
        .padding(.vertical, 8)
    }
}

struct SettingsPicker: View {
    var title: String
    @Binding var selection: String
    var options: [(String, String)]

    var body: some View {
        Menu {
            Picker(title, selection: $selection) {
                ForEach(options, id: \.0) { option in
                    Text(option.1).tag(option.0)
                }
            }
        } label: {
            SettingsRow(title: title, value: current, chevron: false) { EmptyView() }
                .overlay(alignment: .trailing) {
                    Image(systemName: "chevron.up.chevron.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(RB.text3)
                        .offset(x: 18)
                }
        }
        .buttonStyle(.plain)
    }

    private var current: String {
        options.first { $0.0 == selection }?.1 ?? (selection.isEmpty ? "—" : selection)
    }
}
