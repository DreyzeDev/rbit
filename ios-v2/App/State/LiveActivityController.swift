import ActivityKit
import Foundation

/// Starts, updates and ends one Live Activity per running turn.
/// Updates come from the app while it streams the turn; there is no push server,
/// so once iOS suspends the app the activity keeps its last state until the app runs again.
@MainActor
final class LiveActivityController {
    private var activities: [String: Activity<RbitActivityAttributes>] = [:]
    private var lastState: [String: RbitActivityAttributes.ContentState] = [:]
    private var lastPush: [String: Date] = [:]

    var available: Bool { ActivityAuthorizationInfo().areActivitiesEnabled }

    func start(sessionID: String, title: String, computer: String, state: RbitActivityAttributes.ContentState) {
        guard available, activities[sessionID] == nil else { return }
        // A finished activity for the same session may still be on screen: replace it.
        for old in Activity<RbitActivityAttributes>.activities where old.attributes.sessionID == sessionID {
            Task { await old.end(nil, dismissalPolicy: .immediate) }
        }
        let attributes = RbitActivityAttributes(sessionID: sessionID, title: title, computer: computer)
        do {
            let activity = try Activity.request(
                attributes: attributes,
                content: ActivityContent(state: state, staleDate: nil),
                pushType: nil
            )
            activities[sessionID] = activity
            lastState[sessionID] = state
            lastPush[sessionID] = Date()
        } catch {
            // Live Activities turned off in Settings, or too many running: the app works without it.
        }
    }

    /// Pushes a new state; routine progress is throttled, phase changes go out at once.
    func update(sessionID: String, state: RbitActivityAttributes.ContentState) {
        guard let activity = activities[sessionID], lastState[sessionID] != state else { return }
        let phaseChanged = lastState[sessionID]?.phase != state.phase
        if !phaseChanged, let last = lastPush[sessionID], Date().timeIntervalSince(last) < 1.5 { return }
        lastState[sessionID] = state
        lastPush[sessionID] = Date()
        Task { await activity.update(ActivityContent(state: state, staleDate: nil)) }
    }

    func end(sessionID: String, state: RbitActivityAttributes.ContentState) {
        guard let activity = activities.removeValue(forKey: sessionID) else { return }
        lastState[sessionID] = nil
        lastPush[sessionID] = nil
        Task {
            await activity.end(
                ActivityContent(state: state, staleDate: nil),
                dismissalPolicy: .after(Date().addingTimeInterval(20 * 60))
            )
        }
    }

    func endAll() {
        for (sessionID, activity) in activities {
            let state = lastState[sessionID]
            Task { await activity.end(state.map { ActivityContent(state: $0, staleDate: nil) }, dismissalPolicy: .immediate) }
        }
        activities.removeAll()
        lastState.removeAll()
        lastPush.removeAll()
    }
}
