import SwiftUI

/// Pairing first; after that the session list with everything pushed on top of it.
struct RootView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    @Environment(\.scenePhase) private var scenePhase

    var body: some View {
        Group {
            if model.isPaired {
                NavigationStack(path: $model.path) {
                    HomeView(settings: settings)
                        .navigationDestination(for: Route.self) { route in
                            switch route {
                            case .session(let id): SessionView(settings: settings, sessionID: id)
                            case .project: ProjectView(settings: settings)
                            case .settings: SettingsView(settings: settings)
                            case .computer(let id): ComputerView(serverID: id)
                            }
                        }
                }
            } else {
                OnboardingView(settings: settings)
            }
        }
        .overlay(alignment: .top) {
            if let notice = model.notice {
                NoticeBanner(text: notice) { model.notice = nil }
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .task(id: notice) {
                        try? await Task.sleep(nanoseconds: 6_000_000_000)
                        if model.notice == notice { model.notice = nil }
                    }
            }
        }
        .animation(.snappy, value: model.notice)
        .sheet(item: $model.presentedApproval) { approval in
            ApprovalSheet(approval: approval, showBit: settings.showBit)
        }
        .tint(RB.text)
        .preferredColorScheme(settings.theme.scheme)
        .onOpenURL { model.open($0) }
        .onChange(of: scenePhase) { _, phase in model.scenePhaseChanged(phase) }
    }
}
