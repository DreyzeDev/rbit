import SwiftUI
import UIKit
import WidgetKit

enum Route: Hashable {
    case session(String)
    case project
    case settings
    case computer(String)
}

/// What happened to a session's last turn while this app was watching.
enum Outcome: Equatable {
    case done(Date)
    case failed(String)
    case aborted
    case asked
}

@MainActor
final class AppModel: ObservableObject {
    enum Connection: Equatable {
        case none
        case connecting
        case online
        case offline(String)
    }

    // Computers
    @Published private(set) var servers: [ServerProfile] = SharedStore.servers
    @Published private(set) var activeServer: ServerProfile? = SharedStore.activeServer
    @Published private(set) var connection: Connection = .none

    // Server state
    @Published private(set) var status: ServerStatus?
    @Published private(set) var vcs: VCSStatus?
    @Published private(set) var models: [ModelEntry] = []
    @Published private(set) var sessions: [SessionSummary] = []
    @Published private(set) var details: [String: SessionDetail] = [:]

    // Live work
    @Published private(set) var turns: [String: LiveTurn] = [:]
    @Published private(set) var approvals: [PendingApproval] = []
    @Published private(set) var outcomes: [String: Outcome] = [:]
    @Published var presentedApproval: PendingApproval?

    // UI
    @Published var path: [Route] = []
    @Published var notice: String?

    let settings = AppSettings()
    private let activities = LiveActivityController()
    private var streamTasks: [String: Task<Void, Never>] = [:]
    private var pollTask: Task<Void, Never>?
    private var backgroundTask: UIBackgroundTaskIdentifier = .invalid
    private var isForeground = true
    private var lastSnapshot: WidgetSnapshot?

    init() {
        NotificationCenter.default.addObserver(
            forName: ApprovalBridge.answeredNotification, object: nil, queue: .main
        ) { [weak self] note in
            guard let id = note.userInfo?["id"] as? String else { return }
            Task { @MainActor in self?.approvalAnswered(id) }
        }
    }

    // MARK: derived

    var client: RbitClient? {
        guard let server = activeServer, let url = URL(string: server.url) else { return nil }
        return RbitClient(baseURL: url, token: SharedStore.token(for: server.id))
    }

    var isPaired: Bool { activeServer != nil }
    var workspaceName: String { status?.workspace?.name ?? "rbit" }
    var workspacePath: String { status?.workspace?.path ?? "" }
    var branch: String? {
        guard let value = vcs?.branch, !value.isEmpty else { return nil }
        return value
    }
    var agents: [AgentMode] { status?.agents ?? AgentMode.fallback }
    var currentAgent: AgentMode {
        agents.first { $0.name == settings.agent } ?? agents.first ?? AgentMode.fallback[0]
    }

    func summary(_ id: String) -> SessionSummary? { sessions.first { $0.id == id } }

    func title(of sessionID: String) -> String {
        if let title = details[sessionID]?.title, !title.isEmpty { return title }
        return summary(sessionID)?.displayTitle ?? "Сессия"
    }

    func approval(for sessionID: String) -> PendingApproval? {
        approvals.first { $0.sessionID == sessionID }
    }

    /// Running on the computer: streamed by us, or busy according to the server.
    func isRunning(_ sessionID: String) -> Bool {
        if let turn = turns[sessionID] { return turn.isRunning }
        return status?.busy?.contains(sessionID) ?? false
    }

    // MARK: pairing

    func connect(address: String, token: String?) async throws {
        var address = address
        var token = token?.trimmingCharacters(in: .whitespacesAndNewlines)
        if let link = PairingLink(address) {
            address = link.url
            if token?.isEmpty ?? true { token = link.token }
        }
        guard let url = RbitClient.normalize(address) else { throw ClientError.badAddress }
        let probe = RbitClient(baseURL: url, token: token)
        _ = try await probe.health()
        _ = try await probe.status()   // 401 here means the token is wrong

        var list = servers
        let profile: ServerProfile
        if let existing = list.first(where: { $0.url == url.absoluteString }) {
            profile = existing
        } else {
            let name = list.isEmpty ? "Мой компьютер" : "Компьютер \(list.count + 1)"
            profile = ServerProfile(id: UUID().uuidString, name: name, url: url.absoluteString)
            list.append(profile)
        }
        SharedStore.setToken(token, for: profile.id)
        SharedStore.servers = list
        servers = list
        select(profile)
    }

    func select(_ server: ServerProfile) {
        guard server.id != activeServer?.id || connection != .online else { return }
        for task in streamTasks.values { task.cancel() }
        streamTasks.removeAll()
        activities.endAll()
        SharedStore.activeServerID = server.id
        activeServer = server
        status = nil
        vcs = nil
        models = []
        sessions = []
        details = [:]
        turns = [:]
        approvals = []
        outcomes = [:]
        path = []
        Task { await refresh(full: true) }
    }

    func rename(server: ServerProfile, to name: String) {
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, let index = servers.firstIndex(where: { $0.id == server.id }) else { return }
        servers[index].name = clean
        SharedStore.servers = servers
        if activeServer?.id == server.id { activeServer = servers[index] }
    }

    func forget(server: ServerProfile) {
        SharedStore.setToken(nil, for: server.id)
        servers.removeAll { $0.id == server.id }
        SharedStore.servers = servers
        if activeServer?.id == server.id {
            activeServer = nil
            SharedStore.activeServerID = nil
            connection = .none
            if let next = servers.first { select(next) } else { path = [] }
        }
    }

    // MARK: refresh

    func refresh(full: Bool = false) async {
        guard let client else { return }
        if connection != .online { connection = .connecting }
        do {
            let status = try await client.status()
            self.status = status
            sessions = try await client.sessions()
                .filter { !($0.archived ?? false) }
                .sorted { ($0.date ?? .distantPast) > ($1.date ?? .distantPast) }
            connection = .online
            if full || vcs == nil { vcs = try? await client.vcs() }
            if full || models.isEmpty { models = (try? await client.models().models) ?? models }
            publishWidgetSnapshot()
        } catch {
            connection = .offline((error as? LocalizedError)?.errorDescription ?? error.localizedDescription)
        }
    }

    func loadDetail(_ sessionID: String) async {
        guard let client else { return }
        if let detail = try? await client.session(sessionID) {
            details[sessionID] = detail
            // The stream is finished and its messages are stored: show the stored version.
            if let turn = turns[sessionID], !turn.isRunning { turns[sessionID] = nil }
        }
    }

    func fileText(_ path: String) async -> String? {
        try? await client?.file(path).content
    }

    func scenePhaseChanged(_ phase: ScenePhase) {
        switch phase {
        case .active:
            isForeground = true
            endBackgroundTask()
            startPolling()
            Task { await refresh(full: true) }
        case .background:
            isForeground = false
            pollTask?.cancel()
            pollTask = nil
            if turns.values.contains(where: \.isRunning) { beginBackgroundTask() }
            publishWidgetSnapshot()
        default:
            break
        }
    }

    private func startPolling() {
        pollTask?.cancel()
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(nanoseconds: 8_000_000_000)
                guard let self, !Task.isCancelled else { return }
                await self.refresh()
            }
        }
    }

    // MARK: turns

    /// Sends a task. Without a session it creates one first, so the screen can open right away.
    @discardableResult
    func send(_ prompt: String, in sessionID: String?) async -> String? {
        let text = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, let client else { return nil }
        var target = sessionID
        if target == nil {
            do {
                let created = try await client.createSession(title: String(text.prefix(44)))
                target = created.id
                let summary = SessionSummary(
                    id: created.id, title: created.title, createdAt: nil,
                    updatedAt: ISO8601DateFormatter().string(from: Date()), messages: 0,
                    finished: false, archived: false, tokens: 0, preview: text, model: nil, agent: settings.agent
                )
                sessions.insert(summary, at: 0)
            } catch {
                notice = (error as? LocalizedError)?.errorDescription
                return nil
            }
        }
        guard let target else { return nil }
        startTurn(text, sessionID: target, client: client)
        return target
    }

    private func startTurn(_ prompt: String, sessionID: String, client: RbitClient) {
        var turn = LiveTurn(sessionID: sessionID, prompt: prompt)
        turn.status = "Начинаю"
        turns[sessionID] = turn
        outcomes[sessionID] = nil
        if settings.liveActivities {
            activities.start(
                sessionID: sessionID, title: title(of: sessionID),
                computer: activeServer?.name ?? "", state: activityState(sessionID)
            )
        }
        publishWidgetSnapshot()

        let stream = client.turn(
            prompt: prompt, sessionID: sessionID,
            model: settings.model.isEmpty ? nil : settings.model,
            agent: settings.agent,
            effort: settings.effort.isEmpty ? nil : settings.effort
        )
        streamTasks[sessionID]?.cancel()
        streamTasks[sessionID] = Task { [weak self] in
            do {
                for try await event in stream {
                    self?.handle(event, sessionID: sessionID)
                }
                self?.finish(sessionID, error: nil)
            } catch {
                self?.finish(sessionID, error: error)
            }
        }
    }

    private func handle(_ event: StreamEvent, sessionID: String) {
        if event.type == "tool_approval", let id = event.id {
            let approval = PendingApproval(
                id: id, sessionID: sessionID, tool: event.tool ?? "bash",
                input: event.input ?? "", destructive: event.destructive ?? false
            )
            approvals.append(approval)
            if isForeground {
                presentedApproval = presentedApproval ?? approval
                UINotificationFeedbackGenerator().notificationOccurred(.warning)
            } else if settings.notifyWhenWaiting {
                Notifier.approvalNeeded(approval, sessionTitle: title(of: sessionID))
            }
        } else if event.type == "session" {
            if let title = event.title, let index = sessions.firstIndex(where: { $0.id == sessionID }) {
                sessions[index].title = title
            }
        } else {
            turns[sessionID]?.apply(event)
        }
        activities.update(sessionID: sessionID, state: activityState(sessionID))
        publishWidgetSnapshot()
    }

    private func finish(_ sessionID: String, error: Error?) {
        streamTasks[sessionID] = nil
        guard var turn = turns[sessionID] else { return }
        if turn.isRunning {
            if let error = error as? ClientError, case .cancelled = error {
                turn.phase = .aborted
            } else if let error {
                // The connection dropped; the computer may still be working on it.
                turn.phase = .failed((error as? LocalizedError)?.errorDescription ?? error.localizedDescription)
            } else {
                turn.phase = .done
            }
            turn.finishedAt = Date()
        }
        turns[sessionID] = turn
        approvals.removeAll { $0.sessionID == sessionID }
        if presentedApproval?.sessionID == sessionID { presentedApproval = nil }

        switch turn.phase {
        case .failed(let message): outcomes[sessionID] = .failed(message)
        case .aborted: outcomes[sessionID] = .aborted
        default: outcomes[sessionID] = turn.question != nil ? .asked : .done(Date())
        }
        activities.end(sessionID: sessionID, state: activityState(sessionID))

        if !isForeground, settings.notifyWhenWaiting {
            let title = self.title(of: sessionID)
            switch turn.phase {
            case .failed(let message): Notifier.finished(sessionID: sessionID, title: "Не получилось", body: "\(title): \(message)")
            case .aborted: break
            default:
                Notifier.finished(sessionID: sessionID, title: turn.question != nil ? "Агент спрашивает" : "Готово",
                                  body: turn.question?.text ?? title)
            }
        }
        if case .done = turn.phase { UINotificationFeedbackGenerator().notificationOccurred(.success) }
        if !turns.values.contains(where: \.isRunning) { endBackgroundTask() }

        Task {
            await loadDetail(sessionID)
            await refresh()
        }
    }

    func stop(_ sessionID: String) async {
        guard let client else { return }
        let result = try? await client.abort(sessionID)
        if result?.aborted != true {
            // The server didn't find a running turn: drop our side of it.
            streamTasks[sessionID]?.cancel()
        }
    }

    // MARK: approvals

    func answer(_ approval: PendingApproval, approved: Bool, always: Bool) async {
        guard let client else { return }
        do {
            _ = try await client.approve(approval.id, approved: approved, always: always)
            approvalAnswered(approval.id)
            UIImpactFeedbackGenerator(style: .medium).impactOccurred()
        } catch {
            notice = (error as? LocalizedError)?.errorDescription
        }
    }

    private func approvalAnswered(_ id: String) {
        guard let approval = approvals.first(where: { $0.id == id }) else { return }
        approvals.removeAll { $0.id == id }
        Notifier.clearApproval(id)
        if presentedApproval?.id == id {
            presentedApproval = approvals.first { $0.sessionID == approval.sessionID }
        }
        activities.update(sessionID: approval.sessionID, state: activityState(approval.sessionID))
        publishWidgetSnapshot()
    }

    // MARK: sessions

    func rename(_ sessionID: String, to title: String) async {
        let clean = title.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, let client else { return }
        if (try? await client.rename(sessionID, title: clean)) != nil {
            if let index = sessions.firstIndex(where: { $0.id == sessionID }) { sessions[index].title = clean }
            details[sessionID]?.title = clean
        }
    }

    func delete(_ sessionID: String) async {
        guard let client else { return }
        if (try? await client.delete(sessionID)) != nil {
            sessions.removeAll { $0.id == sessionID }
            details[sessionID] = nil
            path.removeAll { $0 == .session(sessionID) }
        }
    }

    // MARK: deep links

    func open(_ url: URL) {
        guard url.scheme?.lowercased() == "rbit" else { return }
        switch url.host?.lowercased() {
        case "connect":
            Task {
                do {
                    try await connect(address: url.absoluteString, token: nil)
                } catch {
                    notice = (error as? LocalizedError)?.errorDescription
                }
            }
        case "session":
            let id = url.lastPathComponent
            if !id.isEmpty, id != "/" { path = [.session(id)] }
        default:
            break
        }
    }

    // MARK: Live Activity + widgets

    func activityState(_ sessionID: String) -> RbitActivityAttributes.ContentState {
        let turn = turns[sessionID]
        let approval = approval(for: sessionID)
        let progress = turn?.progress ?? (done: 0, total: 0)
        let changes = turn?.changes ?? []
        let phase: RbitActivityAttributes.Phase
        switch turn?.phase {
        case .some(.failed), .some(.aborted): phase = .failed
        case .some(.done): phase = .done
        default: phase = approval != nil ? .waiting : .running
        }
        let current = turn?.currentStep
        var step = current?.title ?? turn?.status ?? "Начинаю"
        if let status = turn?.status, !status.isEmpty, current == nil { step = status }
        if phase == .done {
            step = turn?.question != nil ? "Ждёт ответа" : Plural.ru(turn?.visibleSteps.count ?? 0, "шаг", "шага", "шагов")
        }
        if case .some(.failed(let message)) = turn?.phase { step = message }
        if turn?.phase == .aborted { step = "Остановлено" }
        return RbitActivityAttributes.ContentState(
            phase: phase,
            step: step,
            detail: current?.detail ?? "",
            done: progress.done,
            total: progress.total,
            stepNumber: turn?.visibleSteps.count ?? 0,
            approvalID: approval?.id,
            command: approval?.input,
            added: changes.reduce(0) { $0 + $1.added },
            removed: changes.reduce(0) { $0 + $1.removed },
            startedAt: turn?.startedAt ?? Date(),
            finishedAt: turn?.finishedAt
        )
    }

    private func publishWidgetSnapshot() {
        let runningIDs = Set(turns.values.filter(\.isRunning).map(\.sessionID)).union(status?.busy ?? [])
        let waiting = Set(approvals.map(\.sessionID)).count
        let doneToday = sessions.filter {
            ($0.finished ?? true) && ($0.date.map(Calendar.current.isDateInToday) ?? false)
        }.count
        let lead = turns.values.filter(\.isRunning).sorted { $0.startedAt < $1.startedAt }.first
        let progress = lead?.progress ?? (done: 0, total: 0)

        let headline: String
        let detail: String
        if waiting > 0 {
            headline = "\(waiting) ждёт тебя"
            detail = runningIDs.isEmpty ? "Открой rbit" : Plural.ru(runningIDs.count, "сессия идёт", "сессии идут", "сессий идут")
        } else if !runningIDs.isEmpty {
            headline = Plural.ru(runningIDs.count, "сессия идёт", "сессии идут", "сессий идут")
            detail = lead?.currentStep?.title ?? lead?.status ?? ""
        } else if doneToday > 0 {
            headline = "Всё готово"
            detail = Plural.ru(doneToday, "сессия сегодня", "сессии сегодня", "сессий сегодня")
        } else {
            headline = "Нет задач"
            detail = "Поставь задачу в rbit"
        }
        var snapshot = WidgetSnapshot(
            running: runningIDs.count, waiting: waiting, doneToday: doneToday,
            headline: headline, detail: detail,
            progressDone: progress.done, progressTotal: progress.total, updatedAt: Date()
        )
        var compare = lastSnapshot
        compare?.updatedAt = snapshot.updatedAt
        guard compare != snapshot else { return }
        snapshot.updatedAt = Date()
        lastSnapshot = snapshot
        SharedStore.widgetSnapshot = snapshot
        WidgetCenter.shared.reloadAllTimelines()
    }

    // MARK: background time

    private func beginBackgroundTask() {
        guard backgroundTask == .invalid else { return }
        backgroundTask = UIApplication.shared.beginBackgroundTask(withName: "rbit-turn") { [weak self] in
            Task { @MainActor in self?.endBackgroundTask() }
        }
    }

    private func endBackgroundTask() {
        guard backgroundTask != .invalid else { return }
        UIApplication.shared.endBackgroundTask(backgroundTask)
        backgroundTask = .invalid
    }
}
