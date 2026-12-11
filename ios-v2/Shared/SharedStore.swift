import Foundation
import Security

/// One computer running `rbit mobile`.
struct ServerProfile: Codable, Identifiable, Hashable {
    var id: String
    var name: String
    var url: String
}

/// Storage shared by the app and the widget extension.
/// The App Group must be enabled for both targets (see ios-v2/README.md); without it
/// everything still works inside the app, only the lock-screen widgets stay empty.
enum SharedStore {
    static let appGroup = "group.dev.dreyze.rbit.next"
    static let keychainService = "dev.dreyze.rbit.next.token"

    static var defaults: UserDefaults {
        UserDefaults(suiteName: appGroup) ?? .standard
    }

    // MARK: servers

    private static let serversKey = "servers.v1"
    private static let activeKey = "servers.active"

    static var servers: [ServerProfile] {
        get {
            guard let data = defaults.data(forKey: serversKey),
                  let list = try? JSONDecoder().decode([ServerProfile].self, from: data) else { return [] }
            return list
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: serversKey)
        }
    }

    static var activeServerID: String? {
        get { defaults.string(forKey: activeKey) }
        set { defaults.set(newValue, forKey: activeKey) }
    }

    static var activeServer: ServerProfile? {
        let list = servers
        if let id = activeServerID, let match = list.first(where: { $0.id == id }) { return match }
        return list.first
    }

    // MARK: token (Keychain, this device only)

    static func token(for serverID: String) -> String? {
        let query: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: serverID,
            kSecReturnData as String: true,
            kSecMatchLimit as String: kSecMatchLimitOne,
        ]
        var item: CFTypeRef?
        guard SecItemCopyMatching(query as CFDictionary, &item) == errSecSuccess,
              let data = item as? Data else { return nil }
        return String(data: data, encoding: .utf8)
    }

    static func setToken(_ token: String?, for serverID: String) {
        let base: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: serverID,
        ]
        SecItemDelete(base as CFDictionary)
        guard let token, !token.isEmpty else { return }
        var add = base
        add[kSecValueData as String] = Data(token.utf8)
        add[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        SecItemAdd(add as CFDictionary, nil)
    }

    // MARK: lock-screen widgets

    private static let snapshotKey = "widget.snapshot.v1"

    static var widgetSnapshot: WidgetSnapshot {
        get {
            guard let data = defaults.data(forKey: snapshotKey),
                  let value = try? JSONDecoder().decode(WidgetSnapshot.self, from: data) else { return .empty }
            return value
        }
        set {
            defaults.set(try? JSONEncoder().encode(newValue), forKey: snapshotKey)
        }
    }
}

/// What the lock-screen widgets show; written by the app whenever sessions change.
struct WidgetSnapshot: Codable, Hashable {
    var running: Int
    var waiting: Int
    var doneToday: Int
    var headline: String
    var detail: String
    var progressDone: Int
    var progressTotal: Int
    var updatedAt: Date

    static let empty = WidgetSnapshot(
        running: 0, waiting: 0, doneToday: 0,
        headline: "Нет задач", detail: "Открой rbit",
        progressDone: 0, progressTotal: 0, updatedAt: .distantPast
    )
}

/// Answers a tool approval with only what's in shared storage, so the Live Activity
/// buttons work without the rest of the app.
enum ApprovalBridge {
    static let answeredNotification = Notification.Name("rbit.approval.answered")

    @discardableResult
    static func send(id: String, approved: Bool, always: Bool = false) async -> Bool {
        guard let server = SharedStore.activeServer,
              let url = URL(string: server.url.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/v1/approvals")
        else { return false }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = 15
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if let token = SharedStore.token(for: server.id), !token.isEmpty {
            request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        let body: [String: Any] = ["id": id, "approved": approved, "always": always]
        request.httpBody = try? JSONSerialization.data(withJSONObject: body)
        do {
            let (_, response) = try await URLSession.shared.data(for: request)
            let ok = (response as? HTTPURLResponse).map { (200..<300).contains($0.statusCode) } ?? false
            if ok {
                await MainActor.run {
                    NotificationCenter.default.post(
                        name: answeredNotification, object: nil,
                        userInfo: ["id": id, "approved": approved]
                    )
                }
            }
            return ok
        } catch {
            return false
        }
    }
}
