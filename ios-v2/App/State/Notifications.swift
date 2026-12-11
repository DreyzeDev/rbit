import Foundation
import UserNotifications

/// Local notifications while a turn streams with the app in the background:
/// "Нужно разрешение" with Разрешить / Отклонить actions, and "Готово".
enum Notifier {
    static let approvalCategory = "RBIT_APPROVAL"
    static let approveAction = "RBIT_APPROVE"
    static let denyAction = "RBIT_DENY"

    static func register() {
        let approve = UNNotificationAction(identifier: approveAction, title: "Разрешить", options: [.authenticationRequired])
        let deny = UNNotificationAction(identifier: denyAction, title: "Отклонить", options: [.destructive])
        let category = UNNotificationCategory(
            identifier: approvalCategory, actions: [deny, approve], intentIdentifiers: [], options: []
        )
        UNUserNotificationCenter.current().setNotificationCategories([category])
    }

    static func requestPermission() async -> Bool {
        (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge])) ?? false
    }

    static func approvalNeeded(_ approval: PendingApproval, sessionTitle: String) {
        let content = UNMutableNotificationContent()
        content.title = "Нужно разрешение"
        content.subtitle = sessionTitle
        content.body = approval.input
        content.sound = .default
        content.categoryIdentifier = approvalCategory
        content.interruptionLevel = .timeSensitive
        content.userInfo = ["approvalID": approval.id, "sessionID": approval.sessionID]
        post(id: "approval-\(approval.id)", content)
    }

    static func finished(sessionID: String, title: String, body: String) {
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        content.sound = .default
        content.userInfo = ["sessionID": sessionID]
        post(id: "done-\(sessionID)", content)
    }

    static func clearApproval(_ id: String) {
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["approval-\(id)"])
    }

    private static func post(id: String, _ content: UNMutableNotificationContent) {
        let request = UNNotificationRequest(identifier: id, content: content, trigger: nil)
        UNUserNotificationCenter.current().add(request)
    }
}
