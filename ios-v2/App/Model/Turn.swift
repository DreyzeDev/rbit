import Foundation

/// A step the agent took: one tool call, shown as a quiet grey line.
struct Step: Identifiable, Hashable {
    var id: String
    var name: String
    var arguments: [String: JSONValue]
    var status: String       // running | success | error | denied
    var summary: String
    var output: String
    var diff: String
    var durationMS: Int

    init(id: String, name: String, arguments: [String: JSONValue]?, status: String = "running",
         summary: String = "", output: String = "", diff: String = "", durationMS: Int = 0) {
        self.id = id
        self.name = name
        self.arguments = arguments ?? [:]
        self.status = status
        self.summary = summary
        self.output = output
        self.diff = diff
        self.durationMS = durationMS
    }

    init(_ call: ToolCall) {
        self.init(id: call.id, name: call.name, arguments: call.arguments, status: call.status ?? "success",
                  summary: call.summary ?? "", output: call.output ?? "", diff: call.diff ?? "",
                  durationMS: call.durationMS ?? 0)
    }

    var isRunning: Bool { status == "running" || status == "pending" }
    var isFailed: Bool { status == "error" || status == "denied" }

    /// Steps that are bookkeeping, not work the person would care to see.
    var isQuiet: Bool { ["todowrite", "question", "list_changes", "plan"].contains(name) }

    var title: String { StepText.title(name: name, arguments: arguments, running: isRunning, failed: isFailed) }

    /// File or command shown next to the step, if there is one.
    var detail: String? { StepText.detail(arguments) }
}

enum StepText {
    static func arg(_ arguments: [String: JSONValue], _ keys: String...) -> String? {
        for key in keys {
            if let value = arguments[key]?.string?.trimmingCharacters(in: .whitespacesAndNewlines), !value.isEmpty {
                return value
            }
        }
        return nil
    }

    static func shortPath(_ path: String) -> String {
        let parts = path.split(separator: "/")
        return parts.count > 2 ? parts.suffix(2).joined(separator: "/") : path
    }

    static func shortCommand(_ command: String) -> String {
        let line = command.split(separator: "\n").first.map(String.init) ?? command
        return line.count > 48 ? String(line.prefix(47)) + "…" : line
    }

    static func detail(_ a: [String: JSONValue]) -> String? {
        if let path = arg(a, "filePath", "file_path", "path") { return shortPath(path) }
        if let command = arg(a, "command") { return shortCommand(command) }
        if let pattern = arg(a, "pattern", "query") { return pattern }
        return nil
    }

    static func title(name: String, arguments a: [String: JSONValue], running: Bool, failed: Bool) -> String {
        let file = arg(a, "filePath", "file_path", "path").map(shortPath)
        let command = arg(a, "command").map(shortCommand)
        let pattern = arg(a, "pattern", "query")
        func pick(_ now: String, _ done: String) -> String { running ? now : done }
        let text: String
        switch name {
        case "read":
            text = pick("Читаю", "Прочитал") + (file.map { " \($0)" } ?? " файл")
        case "read_many_files":
            text = pick("Читаю файлы", "Прочитал файлы")
        case "write":
            text = pick("Создаю", "Создал") + (file.map { " \($0)" } ?? " файл")
        case "edit", "multi_edit", "apply_patch", "codemod":
            text = pick("Правлю", "Поправил") + (file.map { " \($0)" } ?? " код")
        case "glob", "grep", "search", "symbols", "repo_map", "lsp":
            text = pick("Ищу", "Искал") + (pattern.map { " «\($0)»" } ?? " по проекту")
        case "bash", "terminal":
            text = pick("Выполняю", "Выполнил") + (command.map { " \($0)" } ?? " команду")
        case "run_tests":
            text = pick("Запускаю тесты", "Запустил тесты")
        case "git":
            text = pick("Работаю с git", "Поработал с git")
        case "diagnostics", "lint":
            text = pick("Проверяю код", "Проверил код")
        case "websearch":
            text = pick("Ищу в интернете", "Поискал в интернете")
        case "webfetch", "browser":
            text = pick("Открываю страницу", "Открыл страницу")
        case "subagent":
            text = pick("Помощник работает", "Помощник закончил")
        case "todowrite", "plan":
            text = pick("Обновляю план", "Обновил план")
        case "question":
            text = "Задал вопрос"
        default:
            text = pick("Работаю: \(name)", name)
        }
        return failed ? "Не вышло: " + text.lowercasedFirst : text
    }
}

extension String {
    var lowercasedFirst: String { prefix(1).lowercased() + dropFirst() }
}

/// A question the agent asked through its `question` tool. In `rbit mobile` the tool
/// can't block for an answer, so the agent repeats it in its reply; the app shows the
/// options and sends the picked one as the next message.
struct AgentQuestion: Hashable {
    var text: String
    var options: [Option]

    struct Option: Hashable, Identifiable {
        var id: Int
        var title: String
        var note: String?
        var recommended: Bool
    }

    init?(arguments: [String: JSONValue]) {
        guard let text = arguments["question"]?.string?.trimmingCharacters(in: .whitespacesAndNewlines),
              !text.isEmpty else { return nil }
        self.text = text
        var raw: [String] = []
        if let list = arguments["options"]?.array {
            raw = list.compactMap { $0.string }
        } else if let joined = arguments["options"]?.string {
            raw = joined.split(separator: "|").map { String($0) }
        }
        options = raw.enumerated().compactMap { index, value in
            AgentQuestion.option(index + 1, value)
        }
    }

    static func option(_ number: Int, _ raw: String) -> Option? {
        var title = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !title.isEmpty else { return nil }
        var recommended = false
        for marker in ["(рекомендую)", "(советую)", "(recommended)", "(рекомендуется)"] {
            if let range = title.range(of: marker, options: .caseInsensitive) {
                title.removeSubrange(range)
                recommended = true
            }
        }
        title = title.trimmingCharacters(in: .whitespaces)
        var note: String?
        for separator in [" — ", " - ", ": "] {
            if let range = title.range(of: separator) {
                note = String(title[range.upperBound...]).trimmingCharacters(in: .whitespaces)
                title = String(title[..<range.lowerBound])
                break
            }
        }
        return Option(id: number, title: title, note: note, recommended: recommended)
    }
}

/// Lines with +/- counts per file, read from unified diffs.
enum DiffStats {
    static func count(_ diff: String) -> (added: Int, removed: Int) {
        var added = 0, removed = 0
        for line in diff.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.hasPrefix("+++") || line.hasPrefix("---") { continue }
            if line.hasPrefix("+") { added += 1 } else if line.hasPrefix("-") { removed += 1 }
        }
        return (added, removed)
    }

    /// Changed files across a whole `git diff`.
    static func files(_ diff: String) -> [ChangedFile] {
        var result: [ChangedFile] = []
        var current: ChangedFile?
        for line in diff.split(separator: "\n", omittingEmptySubsequences: false) {
            if line.hasPrefix("diff --git ") {
                if let current { result.append(current) }
                let path = line.split(separator: " ").last.map { String($0.dropFirst(2)) } ?? ""
                current = ChangedFile(path: path, added: 0, removed: 0)
            } else if line.hasPrefix("+++") || line.hasPrefix("---") {
                continue
            } else if line.hasPrefix("+") {
                current?.added += 1
            } else if line.hasPrefix("-") {
                current?.removed += 1
            }
        }
        if let current { result.append(current) }
        return result
    }
}

struct ChangedFile: Hashable, Identifiable {
    var path: String
    var added: Int
    var removed: Int
    var id: String { path }
}

/// The live state of one agent turn, built from the NDJSON stream.
struct LiveTurn: Identifiable {
    enum Phase: Equatable {
        case running
        case done
        case failed(String)
        case aborted
    }

    var id: String { sessionID }
    var sessionID: String
    var prompt: String
    var text: String = ""
    var reasoning: String = ""
    var status: String = ""
    var thinking: Bool = false
    var steps: [Step] = []
    var todos: [TodoEntry] = []
    var question: AgentQuestion?
    var phase: Phase = .running
    var startedAt: Date = Date()
    var finishedAt: Date?

    var isRunning: Bool { phase == .running }
    var visibleSteps: [Step] { steps.filter { !$0.isQuiet } }

    /// Progress for the Live Activity and the widget: the agent's own todo list when it
    /// keeps one, otherwise just the number of steps.
    var progress: (done: Int, total: Int) {
        let real = todos.filter { $0.status != "cancelled" }
        if !real.isEmpty {
            return (real.filter { $0.status == "completed" }.count, real.count)
        }
        return (visibleSteps.filter { !$0.isRunning }.count, 0)
    }

    var currentStep: Step? { visibleSteps.last }

    var changes: [ChangedFile] {
        var byPath: [String: ChangedFile] = [:]
        var order: [String] = []
        for step in steps where !step.diff.isEmpty {
            let path = StepText.arg(step.arguments, "filePath", "file_path", "path") ?? step.name
            let counts = DiffStats.count(step.diff)
            if byPath[path] == nil { order.append(path) }
            var entry = byPath[path] ?? ChangedFile(path: path, added: 0, removed: 0)
            entry.added += counts.added
            entry.removed += counts.removed
            byPath[path] = entry
        }
        return order.compactMap { byPath[$0] }
    }

    mutating func apply(_ event: StreamEvent) {
        switch event.type {
        case "status":
            status = event.text ?? status
        case "thinking":
            thinking = event.active ?? false
        case "reasoning":
            reasoning += event.text ?? ""
        case "delta":
            // `delta` carries the whole reply so far (rbit/agent.py), not just the new piece.
            if let full = event.text { text = full }
        case "tool_call":
            let step = Step(id: event.id ?? UUID().uuidString, name: event.name ?? "tool", arguments: event.arguments)
            if step.name == "question", let asked = AgentQuestion(arguments: step.arguments) {
                question = asked
            }
            if step.name == "todowrite", let list = event.arguments?["todos"]?.array {
                todos = list.enumerated().compactMap { index, item in
                    guard let object = item.object else { return nil }
                    let content = object["content"]?.string ?? ""
                    return TodoEntry(id: object["id"]?.string ?? "\(index)", content: content,
                                     status: object["status"]?.string ?? "pending",
                                     priority: object["priority"]?.string)
                }
            }
            if let index = steps.firstIndex(where: { $0.id == step.id }) {
                steps[index] = step
            } else {
                steps.append(step)
            }
        case "tool_result":
            guard let id = event.id else { return }
            if let index = steps.firstIndex(where: { $0.id == id }) {
                steps[index].status = event.status ?? "success"
                steps[index].summary = event.summary ?? ""
                steps[index].output = event.output ?? ""
                steps[index].diff = event.diff ?? ""
                steps[index].durationMS = event.durationMS ?? 0
            }
        case "message":
            if let content = event.message?.content ?? event.content, !content.isEmpty {
                text = content
            }
        case "aborted":
            phase = .aborted
            finishedAt = Date()
        case "error":
            phase = .failed(event.text ?? "Ошибка")
            finishedAt = Date()
        case "done":
            if phase == .running { phase = .done }
            finishedAt = finishedAt ?? Date()
        default:
            break
        }
    }
}

struct PendingApproval: Identifiable, Equatable {
    var id: String
    var sessionID: String
    var tool: String
    var input: String
    var destructive: Bool
    var receivedAt: Date = Date()
}
