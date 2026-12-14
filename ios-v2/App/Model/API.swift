import Foundation

// Wire types of `rbit mobile` (rbit/cli.py: serve handler, api 2).
// Every field is optional where the server may leave it out.

struct HealthInfo: Decodable {
    var ok: Bool?
    var app: String?
    var version: String?
    var api: Int?
    var workspace: String?
    var name: String?
}

struct AgentMode: Decodable, Identifiable, Hashable {
    var name: String
    var title: String?
    var description: String?

    var id: String { name }
    var label: String { title ?? name.capitalized }

    static let fallback: [AgentMode] = [
        AgentMode(name: "build", title: "Build", description: "Пишет код и запускает инструменты"),
        AgentMode(name: "plan", title: "Plan", description: "Только читает и планирует"),
        AgentMode(name: "ask", title: "Ask", description: "Отвечает, ничего не меняет"),
    ]
}

struct WorkspaceRef: Decodable, Hashable {
    var path: String?
    var name: String?
}

struct ServerStatus: Decodable {
    var ok: Bool?
    var version: String?
    var api: Int?
    var workspace: WorkspaceRef?
    var model: String?
    var effort: String?
    var efforts: [String]?
    var agents: [AgentMode]?
    var approvals: Bool?
    var auth: Bool?
    var busy: [String]?
}

struct ModelEntry: Decodable, Identifiable, Hashable {
    var id: String
    var name: String?
    var provider: String?
    var contextWindow: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, provider
        case contextWindow = "context_window"
    }

    var label: String {
        let value = name ?? ""
        return value.isEmpty ? id : value
    }
}

struct ModelsList: Decodable {
    var models: [ModelEntry]
    var current: String?
    var effort: String?
    var efforts: [String]?
}

struct SessionSummary: Decodable, Identifiable, Hashable {
    var id: String
    var title: String?
    var createdAt: String?
    var updatedAt: String?
    var messages: Int?
    var finished: Bool?
    var archived: Bool?
    var tokens: Int?
    var preview: String?
    var model: String?
    var agent: String?

    enum CodingKeys: String, CodingKey {
        case id, title, messages, finished, archived, tokens, preview, model, agent
        case createdAt = "created_at"
        case updatedAt = "updated_at"
    }

    var displayTitle: String {
        let value = (title ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return value.isEmpty ? "Новая сессия" : value
    }

    var date: Date? { RBDate.parse(updatedAt) ?? RBDate.parse(createdAt) }
}

struct SessionsList: Decodable {
    var sessions: [SessionSummary]
}

struct FileStat: Decodable, Hashable {
    var path: String?
    var added: Int?
    var removed: Int?
}

struct TodoEntry: Decodable, Hashable, Identifiable {
    var id: String
    var content: String
    var status: String
    var priority: String?
}

struct ToolCall: Decodable, Identifiable, Hashable {
    var id: String
    var name: String
    var arguments: [String: JSONValue]?
    var status: String?
    var summary: String?
    var output: String?
    var diff: String?
    var durationMS: Int?

    enum CodingKeys: String, CodingKey {
        case id, name, arguments, status, summary, output, diff
        case durationMS = "duration_ms"
    }
}

struct Message: Decodable, Identifiable, Hashable {
    var id: String
    var role: String
    var content: String
    var agent: String?
    var model: String?
    var timestamp: String?
    var durationS: Double?
    var interrupted: Bool?
    var toolCalls: [ToolCall]?

    enum CodingKeys: String, CodingKey {
        case id, role, content, agent, model, timestamp, interrupted
        case durationS = "duration_s"
        case toolCalls = "tool_calls"
    }
}

struct SessionDetail: Decodable {
    var id: String
    var title: String?
    var finished: Bool?
    var agent: String?
    var model: String?
    var messages: [Message]?
    var todos: [TodoEntry]?
    var modifiedFiles: [String: FileStat]?

    enum CodingKeys: String, CodingKey {
        case id, title, finished, agent, model, messages, todos
        case modifiedFiles = "modified_files"
    }
}

struct VCSStatus: Decodable {
    var ok: Bool?
    var isGit: Bool?
    var branch: String?
    var status: String?
    var diff: String?

    enum CodingKeys: String, CodingKey {
        case ok, branch, status, diff
        case isGit = "is_git"
    }
}

struct FileContent: Decodable {
    var path: String?
    var content: String?
}

struct Ack: Decodable {
    var ok: Bool?
    var id: String?
    var aborted: Bool?
    var title: String?
}

/// One NDJSON line of `POST /v1/turns`.
struct StreamEvent: Decodable {
    var type: String
    var text: String?
    var content: String?
    var sessionID: String?
    var title: String?
    var id: String?
    var name: String?
    var arguments: [String: JSONValue]?
    var status: String?
    var summary: String?
    var output: String?
    var diff: String?
    var durationMS: Int?
    var active: Bool?
    var tool: String?
    var input: String?
    var destructive: Bool?
    var message: Message?

    enum CodingKeys: String, CodingKey {
        case type, text, content, title, id, name, arguments, status, summary, output, diff
        case active, tool, input, destructive, message
        case sessionID = "session_id"
        case durationMS = "duration_ms"
    }
}

indirect enum JSONValue: Decodable, Hashable {
    case string(String)
    case number(Double)
    case bool(Bool)
    case object([String: JSONValue])
    case array([JSONValue])
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null; return }
        if let value = try? container.decode(Bool.self) { self = .bool(value); return }
        if let value = try? container.decode(Double.self) { self = .number(value); return }
        if let value = try? container.decode(String.self) { self = .string(value); return }
        if let value = try? container.decode([String: JSONValue].self) { self = .object(value); return }
        if let value = try? container.decode([JSONValue].self) { self = .array(value); return }
        throw DecodingError.dataCorruptedError(in: container, debugDescription: "Unsupported JSON value")
    }

    var string: String? {
        if case .string(let value) = self { return value }
        return nil
    }

    var array: [JSONValue]? {
        if case .array(let value) = self { return value }
        return nil
    }

    var object: [String: JSONValue]? {
        if case .object(let value) = self { return value }
        return nil
    }
}

enum RBDate {
    private static let fractional: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return f
    }()

    private static let plain: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        return f
    }()

    /// rbit writes local times without a zone ("2026-12-11T14:02:11"); read those as local.
    private static let local: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss"
        return f
    }()

    private static let localFractional: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm:ss.SSSSSS"
        return f
    }()

    /// Session `created_at` is "yyyy-MM-dd HH:mm".
    private static let minutes: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm"
        return f
    }()

    static func parse(_ raw: String?) -> Date? {
        guard let raw, !raw.isEmpty else { return nil }
        return fractional.date(from: raw) ?? plain.date(from: raw)
            ?? localFractional.date(from: raw) ?? local.date(from: raw) ?? minutes.date(from: raw)
    }
}
