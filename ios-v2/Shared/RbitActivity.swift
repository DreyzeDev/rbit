import ActivityKit
import AppIntents
import Foundation

/// Live Activity for one agent turn (lock screen + Dynamic Island, Figma section v8).
struct RbitActivityAttributes: ActivityAttributes {
    enum Phase: String, Codable, Hashable {
        case running
        case waiting
        case done
        case failed
    }

    struct ContentState: Codable, Hashable {
        var phase: Phase
        /// Current step, e.g. "Запускаю тесты".
        var step: String
        /// A file or command next to the step, monospaced.
        var detail: String
        /// Steps (or todo items) done and their total; total 0 means unknown.
        var done: Int
        var total: Int
        var stepNumber: Int
        /// Pending approval, when phase == .waiting.
        var approvalID: String?
        var command: String?
        var added: Int
        var removed: Int
        var startedAt: Date
        var finishedAt: Date?
    }

    var sessionID: String
    var title: String
    var computer: String
}

/// "Разрешить" / "Отклонить" on the Live Activity. A LiveActivityIntent runs in the
/// app's process, so it can reach the computer with the stored address and token.
struct AnswerApprovalIntent: LiveActivityIntent {
    static var title: LocalizedStringResource = "Ответить на запрос rbit"
    static var openAppWhenRun: Bool = false

    @Parameter(title: "Запрос")
    var approvalID: String

    @Parameter(title: "Разрешить")
    var approved: Bool

    init() {}

    init(approvalID: String, approved: Bool) {
        self.approvalID = approvalID
        self.approved = approved
    }

    func perform() async throws -> some IntentResult {
        let ok = await ApprovalBridge.send(id: approvalID, approved: approved)
        if ok {
            for activity in Activity<RbitActivityAttributes>.activities
            where activity.content.state.approvalID == approvalID {
                var state = activity.content.state
                state.phase = .running
                state.approvalID = nil
                state.command = nil
                state.step = approved ? "Разрешено, продолжаю" : "Отклонено, продолжаю"
                await activity.update(ActivityContent(state: state, staleDate: nil))
            }
        }
        return .result()
    }
}
