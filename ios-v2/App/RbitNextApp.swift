import SwiftUI
import UserNotifications

@main
struct RbitNextApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var delegate

    var body: some Scene {
        WindowGroup {
            RootView(settings: delegate.model.settings)
                .environmentObject(delegate.model)
        }
    }
}

/// Owns the model so notification actions (Разрешить / Отклонить) reach it even
/// when the app was woken in the background.
@MainActor
final class AppDelegate: NSObject, UIApplicationDelegate, UNUserNotificationCenterDelegate {
    let model = AppModel()

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        UNUserNotificationCenter.current().delegate = self
        Notifier.register()
        if model.settings.notifyWhenWaiting {
            Task { _ = await Notifier.requestPermission() }
        }
        return true
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification,
        withCompletionHandler completionHandler: @escaping (UNNotificationPresentationOptions) -> Void
    ) {
        // In the foreground the approval sheet and the session screen already show it.
        completionHandler([])
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse,
        withCompletionHandler completionHandler: @escaping () -> Void
    ) {
        let info = response.notification.request.content.userInfo
        let approvalID = info["approvalID"] as? String
        let sessionID = info["sessionID"] as? String
        let action = response.actionIdentifier
        Task { @MainActor in
            switch action {
            case Notifier.approveAction, Notifier.denyAction:
                if let approvalID {
                    await ApprovalBridge.send(id: approvalID, approved: action == Notifier.approveAction)
                }
            default:
                if let sessionID { self.model.path = [.session(sessionID)] }
            }
            completionHandler()
        }
    }
}
