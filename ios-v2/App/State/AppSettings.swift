import SwiftUI

/// Local preferences. Model, mode and effort are sent with every turn; the computer
/// keeps its own defaults when they're left empty.
final class AppSettings: ObservableObject {
    enum Theme: String, CaseIterable, Identifiable {
        case system, dark, light
        var id: String { rawValue }
        var label: String {
            switch self {
            case .system: return "Как в системе"
            case .dark: return "Тёмная"
            case .light: return "Светлая"
            }
        }
        var scheme: ColorScheme? {
            switch self {
            case .system: return nil
            case .dark: return .dark
            case .light: return .light
            }
        }
    }

    private let store = UserDefaults.standard

    @Published var theme: Theme { didSet { store.set(theme.rawValue, forKey: "theme") } }
    @Published var showBit: Bool { didSet { store.set(showBit, forKey: "showBit") } }
    @Published var notifyWhenWaiting: Bool { didSet { store.set(notifyWhenWaiting, forKey: "notifyWhenWaiting") } }
    @Published var liveActivities: Bool { didSet { store.set(liveActivities, forKey: "liveActivities") } }
    @Published var agent: String { didSet { store.set(agent, forKey: "agent") } }
    @Published var model: String { didSet { store.set(model, forKey: "model") } }
    @Published var effort: String { didSet { store.set(effort, forKey: "effort") } }

    init() {
        theme = Theme(rawValue: store.string(forKey: "theme") ?? "") ?? .system
        showBit = store.object(forKey: "showBit") as? Bool ?? true
        notifyWhenWaiting = store.object(forKey: "notifyWhenWaiting") as? Bool ?? true
        liveActivities = store.object(forKey: "liveActivities") as? Bool ?? true
        agent = store.string(forKey: "agent") ?? "build"
        model = store.string(forKey: "model") ?? ""
        effort = store.string(forKey: "effort") ?? ""
    }
}

enum Plural {
    /// Russian plural: 1 сессия, 2 сессии, 5 сессий.
    static func ru(_ n: Int, _ one: String, _ few: String, _ many: String) -> String {
        let mod10 = n % 10, mod100 = n % 100
        if mod10 == 1 && mod100 != 11 { return "\(n) \(one)" }
        if (2...4).contains(mod10) && !(12...14).contains(mod100) { return "\(n) \(few)" }
        return "\(n) \(many)"
    }
}

enum Clock {
    static func elapsed(from start: Date, to end: Date = Date()) -> String {
        let seconds = max(0, Int(end.timeIntervalSince(start)))
        if seconds >= 3600 {
            return String(format: "%d:%02d:%02d", seconds / 3600, (seconds % 3600) / 60, seconds % 60)
        }
        return String(format: "%d:%02d", seconds / 60, seconds % 60)
    }

    static func short(_ date: Date?) -> String {
        guard let date else { return "" }
        let calendar = Calendar.current
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "ru_RU")
        if calendar.isDateInToday(date) || calendar.isDateInYesterday(date) {
            formatter.dateFormat = "HH:mm"
        } else {
            formatter.dateFormat = "d MMM"
        }
        return formatter.string(from: date)
    }
}
