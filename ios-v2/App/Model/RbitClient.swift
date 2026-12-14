import Foundation

enum ClientError: LocalizedError {
    case badAddress
    case unauthorized
    case http(Int, String)
    case network(String)
    case cancelled

    var errorDescription: String? {
        switch self {
        case .badAddress: return "Не получилось разобрать адрес компьютера."
        case .unauthorized: return "Компьютер не принял токен. Подключись заново по QR-коду."
        case .http(_, let message): return message
        case .network(let message): return message
        case .cancelled: return "Остановлено."
        }
    }
}

/// HTTP + NDJSON client for `rbit mobile` (default port 8333).
struct RbitClient {
    let baseURL: URL
    let token: String?
    private let session: URLSession

    init(baseURL: URL, token: String?) {
        self.baseURL = baseURL
        self.token = token
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = 3600
        config.waitsForConnectivity = false
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        session = URLSession(configuration: config)
    }

    /// Accepts "192.168.1.5", "192.168.1.5:8333", "http://…" or a full rbit://connect link.
    static func normalize(_ raw: String) -> URL? {
        var text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if text.lowercased().hasPrefix("rbit://"), let link = PairingLink(text) { text = link.url }
        guard !text.isEmpty else { return nil }
        if !text.contains("://") { text = "http://" + text }
        guard var parts = URLComponents(string: text),
              let scheme = parts.scheme?.lowercased(), scheme == "http" || scheme == "https",
              let host = parts.host, !host.isEmpty else { return nil }
        if parts.port == nil, scheme == "http" { parts.port = 8333 }
        while parts.path.hasSuffix("/") { parts.path.removeLast() }
        parts.query = nil
        parts.fragment = nil
        return parts.url
    }

    // MARK: endpoints

    func health() async throws -> HealthInfo { try await get("/health") }
    func status() async throws -> ServerStatus { try await get("/v1/status") }
    func models() async throws -> ModelsList { try await get("/v1/models") }
    func vcs() async throws -> VCSStatus { try await get("/v1/vcs/status") }

    func sessions() async throws -> [SessionSummary] {
        let list: SessionsList = try await get("/v1/sessions")
        return list.sessions
    }

    func session(_ id: String) async throws -> SessionDetail {
        try await get("/v1/sessions/\(escape(id))")
    }

    func createSession(title: String) async throws -> SessionDetail {
        try await send("POST", "/v1/sessions", ["title": title])
    }

    func rename(_ id: String, title: String) async throws -> Ack {
        try await send("POST", "/v1/sessions/\(escape(id))/rename", ["title": title])
    }

    func delete(_ id: String) async throws -> Ack {
        try await send("DELETE", "/v1/sessions/\(escape(id))", nil)
    }

    func abort(_ id: String) async throws -> Ack {
        try await send("POST", "/v1/sessions/\(escape(id))/abort", [:])
    }

    func approve(_ id: String, approved: Bool, always: Bool) async throws -> Ack {
        try await send("POST", "/v1/approvals", ["id": id, "approved": approved, "always": always])
    }

    func file(_ path: String) async throws -> FileContent {
        var parts = URLComponents(url: baseURL.appendingPathComponent("v1/fs"), resolvingAgainstBaseURL: false)
        parts?.queryItems = [URLQueryItem(name: "path", value: path)]
        guard let url = parts?.url else { throw ClientError.badAddress }
        return try await perform(request(url: url, method: "GET", body: nil))
    }

    /// `POST /v1/turns`: one agent turn, streamed as NDJSON events until `done`.
    func turn(prompt: String, sessionID: String?, model: String?, agent: String?, effort: String?)
        -> AsyncThrowingStream<StreamEvent, Error>
    {
        AsyncThrowingStream { continuation in
            let task = Task {
                do {
                    var body: [String: Any] = ["prompt": prompt]
                    if let sessionID { body["session_id"] = sessionID }
                    if let model, !model.isEmpty { body["model"] = model }
                    if let agent, !agent.isEmpty { body["agent"] = agent }
                    if let effort, !effort.isEmpty { body["effort"] = effort }
                    var req = try request(path: "/v1/turns", method: "POST", body: body)
                    req.timeoutInterval = 3600
                    let (bytes, response) = try await session.bytes(for: req)
                    guard let http = response as? HTTPURLResponse else {
                        throw ClientError.network("Компьютер ответил непонятно.")
                    }
                    guard (200..<300).contains(http.statusCode) else {
                        var data = Data()
                        for try await byte in bytes { data.append(byte) }
                        throw Self.httpError(http.statusCode, data)
                    }
                    let decoder = JSONDecoder()
                    for try await line in bytes.lines {
                        try Task.checkCancellation()
                        guard let data = line.data(using: .utf8), !data.isEmpty,
                              let event = try? decoder.decode(StreamEvent.self, from: data),
                              event.type != "ping" else { continue }
                        continuation.yield(event)
                    }
                    continuation.finish()
                } catch is CancellationError {
                    continuation.finish(throwing: ClientError.cancelled)
                } catch let error as URLError where error.code == .cancelled {
                    continuation.finish(throwing: ClientError.cancelled)
                } catch let error as ClientError {
                    continuation.finish(throwing: error)
                } catch {
                    continuation.finish(throwing: ClientError.network(Self.humanMessage(error)))
                }
            }
            continuation.onTermination = { _ in task.cancel() }
        }
    }

    // MARK: plumbing

    private func escape(_ value: String) -> String {
        value.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? value
    }

    private func get<T: Decodable>(_ path: String) async throws -> T {
        try await perform(try request(path: path, method: "GET", body: nil))
    }

    private func send<T: Decodable>(_ method: String, _ path: String, _ body: [String: Any]?) async throws -> T {
        try await perform(try request(path: path, method: method, body: body))
    }

    private func request(path: String, method: String, body: [String: Any]?) throws -> URLRequest {
        guard let url = URL(string: baseURL.absoluteString + path) else { throw ClientError.badAddress }
        return request(url: url, method: method, body: body)
    }

    private func request(url: URL, method: String, body: [String: Any]?) -> URLRequest {
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("application/json", forHTTPHeaderField: "Accept")
        req.setValue("rbit-ios/2.0", forHTTPHeaderField: "User-Agent")
        if let token, !token.isEmpty {
            req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        }
        if let body {
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        }
        return req
    }

    private func perform<T: Decodable>(_ request: URLRequest) async throws -> T {
        let result: (Data, URLResponse)
        do {
            result = try await session.data(for: request)
        } catch let error as URLError where error.code == .cancelled {
            throw ClientError.cancelled
        } catch {
            throw ClientError.network(Self.humanMessage(error))
        }
        let data = result.0
        guard let http = result.1 as? HTTPURLResponse else {
            throw ClientError.network("Компьютер ответил непонятно.")
        }
        guard (200..<300).contains(http.statusCode) else { throw Self.httpError(http.statusCode, data) }
        do {
            return try JSONDecoder().decode(T.self, from: data)
        } catch {
            throw ClientError.network("Не получилось разобрать ответ rbit. Обнови rbit на компьютере.")
        }
    }

    static func httpError(_ status: Int, _ data: Data) -> ClientError {
        if status == 401 { return .unauthorized }
        var message = ""
        if let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] {
            message = (object["error"] as? String) ?? ""
            if let hint = object["hint"] as? String, !hint.isEmpty {
                message = message.isEmpty ? hint : "\(message): \(hint)"
            }
        }
        if message.isEmpty {
            switch status {
            case 404: message = "Не найдено. Возможно, rbit на компьютере устарел."
            case 409: message = "Агент уже работает в этой сессии."
            default: message = "Компьютер ответил ошибкой \(status)."
            }
        }
        return .http(status, message)
    }

    static func humanMessage(_ error: Error) -> String {
        if let error = error as? URLError {
            switch error.code {
            case .cannotConnectToHost, .cannotFindHost, .networkConnectionLost, .timedOut:
                return "Компьютер не отвечает. Проверь, что там запущен `rbit mobile` и телефон в той же сети."
            case .notConnectedToInternet:
                return "Телефон не в сети."
            default:
                return error.localizedDescription
            }
        }
        return error.localizedDescription
    }
}

/// `rbit://connect?url=…&token=…`, printed by `rbit mobile` and encoded in its QR code.
struct PairingLink: Equatable {
    var url: String
    var token: String?

    init?(_ raw: String) {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let parts = URLComponents(string: text) else { return nil }
        let items = parts.queryItems ?? []
        func value(_ name: String) -> String? {
            items.first { $0.name.lowercased() == name }?.value
        }
        guard let url = value("url"), !url.isEmpty else { return nil }
        self.url = url
        self.token = value("token") ?? value("pair")
    }
}
