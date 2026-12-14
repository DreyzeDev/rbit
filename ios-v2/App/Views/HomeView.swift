import SwiftUI

/// "Сессии": all agent sessions on the active computer, grouped by time,
/// with the composer for a new task at the bottom.
struct HomeView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    @State private var searching = false
    @State private var query = ""
    @State private var showAddComputer = false

    var body: some View {
        ZStack(alignment: .bottom) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text("Сессии")
                        .font(.rbLargeTitle)
                        .foregroundStyle(RB.text)
                        .padding(.top, 12)
                        .padding(.bottom, 4)

                    if searching {
                        searchField.padding(.top, 12)
                    }

                    if case .offline(let message) = model.connection {
                        OfflineBlock(message: message) { Task { await model.refresh(full: true) } }
                            .padding(.top, 24)
                    } else if model.sessions.isEmpty && model.connection == .online {
                        EmptySessions(showBit: settings.showBit)
                            .padding(.top, 48)
                    }

                    ForEach(groups, id: \.title) { group in
                        SectionHeader(title: group.title)
                        ForEach(group.items) { session in
                            SessionRow(session: session, showBit: settings.showBit)
                        }
                    }
                }
                .padding(.horizontal, RB.titleEdge)
                .padding(.bottom, 160)
            }
            .scrollDismissesKeyboard(.interactively)
            .refreshable { await model.refresh(full: true) }

            Composer(settings: settings, placeholder: "Опиши задачу для агента…") { text in
                Task {
                    if let id = await model.send(text, in: nil) {
                        model.path.append(.session(id))
                    }
                }
            }
        }
        .background(RB.bg.ignoresSafeArea())
        .safeAreaInset(edge: .top) { topBar }
        .toolbar(.hidden, for: .navigationBar)
        .sheet(isPresented: $showAddComputer) {
            ConnectSheet()
        }
    }

    // MARK: top bar

    private var topBar: some View {
        HStack(spacing: 8) {
            Menu {
                ForEach(model.servers) { server in
                    Button {
                        model.select(server)
                    } label: {
                        if server.id == model.activeServer?.id {
                            Label(server.name, systemImage: "checkmark")
                        } else {
                            Text(server.name)
                        }
                    }
                }
                Divider()
                Button {
                    showAddComputer = true
                } label: {
                    Label("Добавить компьютер", systemImage: "qrcode.viewfinder")
                }
            } label: {
                HStack(spacing: 8) {
                    StatusDot(color: connectionColor)
                    Text(model.activeServer?.name ?? "Компьютер")
                        .font(.system(size: 17, weight: .medium))
                        .foregroundStyle(RB.text)
                        .lineLimit(1)
                    Image(systemName: "chevron.down")
                        .font(.system(size: 12, weight: .semibold))
                        .foregroundStyle(RB.text2)
                }
                .padding(.horizontal, 16)
                .frame(height: 40)
                .background(Capsule().fill(RB.fill))
            }
            Spacer()
            CircleIconButton(systemName: searching ? "xmark" : "magnifyingglass") {
                withAnimation(.snappy) {
                    searching.toggle()
                    if !searching { query = "" }
                }
            }
            Menu {
                Button {
                    model.path.append(.project)
                } label: {
                    Label("Проект \(model.workspaceName)", systemImage: "folder")
                }
                Button {
                    model.path.append(.settings)
                } label: {
                    Label("Настройки", systemImage: "gearshape")
                }
                Button {
                    Task { await model.refresh(full: true) }
                } label: {
                    Label("Обновить", systemImage: "arrow.clockwise")
                }
            } label: {
                Image(systemName: "ellipsis")
                    .font(.system(size: 17, weight: .medium))
                    .foregroundStyle(RB.text)
                    .frame(width: 40, height: 40)
                    .background(Circle().fill(RB.fill))
            }
        }
        .padding(.horizontal, 16)
        .padding(.top, 4)
        .padding(.bottom, 4)
        .background(RB.bg)
    }

    private var connectionColor: Color {
        switch model.connection {
        case .online: return RB.green
        case .offline: return RB.red
        default: return RB.text3
        }
    }

    private var searchField: some View {
        HStack(spacing: 8) {
            Image(systemName: "magnifyingglass").foregroundStyle(RB.text3)
            TextField("Найти сессию", text: $query)
                .font(.rbBody)
                .foregroundStyle(RB.text)
        }
        .padding(.horizontal, 14)
        .frame(height: 44)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(RB.fill))
    }

    // MARK: grouping

    private struct SessionGroup {
        var title: String
        var items: [SessionSummary]
    }

    private var groups: [SessionGroup] {
        let needle = query.trimmingCharacters(in: .whitespaces).lowercased()
        let list = model.sessions.filter { session in
            needle.isEmpty
                || session.displayTitle.lowercased().contains(needle)
                || (session.preview ?? "").lowercased().contains(needle)
        }
        var now: [SessionSummary] = [], today: [SessionSummary] = []
        var yesterday: [SessionSummary] = [], earlier: [SessionSummary] = []
        let calendar = Calendar.current
        for session in list {
            if model.isRunning(session.id) || model.approval(for: session.id) != nil
                || model.outcomes[session.id] == .asked {
                now.append(session)
            } else if let date = session.date, calendar.isDateInToday(date) {
                today.append(session)
            } else if let date = session.date, calendar.isDateInYesterday(date) {
                yesterday.append(session)
            } else {
                earlier.append(session)
            }
        }
        return [
            SessionGroup(title: "Сейчас", items: now), SessionGroup(title: "Сегодня", items: today),
            SessionGroup(title: "Вчера", items: yesterday), SessionGroup(title: "Раньше", items: earlier),
        ].filter { !$0.items.isEmpty }
    }
}

// MARK: row

struct SessionRow: View {
    @EnvironmentObject private var model: AppModel
    var session: SessionSummary
    var showBit: Bool
    var showSteps: Bool = true

    var body: some View {
        Button {
            model.path.append(.session(session.id))
        } label: {
            HStack(alignment: .top, spacing: 14) {
                leading
                    .frame(width: 24, height: 24)
                    .padding(.top, 2)
                VStack(alignment: .leading, spacing: 4) {
                    HStack(alignment: .firstTextBaseline) {
                        Text(session.displayTitle)
                            .font(isActive ? .system(size: 19, weight: .semibold) : .system(size: 19))
                            .foregroundStyle(RB.text)
                            .lineLimit(1)
                        Spacer(minLength: 12)
                        if approval == nil { trailingTime }
                    }
                    subtitle
                    if showSteps, let turn, turn.isRunning, approval == nil {
                        VStack(alignment: .leading, spacing: 10) {
                            ForEach(turn.visibleSteps.suffix(3)) { step in
                                StepLine(step: step, compact: true)
                            }
                        }
                        .padding(.top, 10)
                    }
                }
                if approval != nil {
                    AccentPill(title: "Открыть") {
                        model.path.append(.session(session.id))
                        if let approval { model.presentedApproval = approval }
                    }
                    .padding(.top, 4)
                }
            }
            .padding(.vertical, 12)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu {
            Button(role: .destructive) {
                Task { await model.delete(session.id) }
            } label: {
                Label("Удалить", systemImage: "trash")
            }
        }
    }

    private var turn: LiveTurn? { model.turns[session.id] }
    private var approval: PendingApproval? { model.approval(for: session.id) }
    private var running: Bool { model.isRunning(session.id) }
    private var isActive: Bool { running || approval != nil }
    private var agentLabel: String {
        let name = session.agent ?? "build"
        return model.agents.first { $0.name == name }?.label ?? name.capitalized
    }

    @ViewBuilder private var leading: some View {
        if approval != nil {
            StatusDot(color: RB.accent)
        } else if running {
            if showBit {
                BitGlyph(emotion: .working, size: 24, animated: true)
            } else {
                ProgressView().controlSize(.small).tint(RB.accent)
            }
        } else {
            switch model.outcomes[session.id] {
            case .some(.failed): StatusDot(color: RB.red)
            case .some(.asked): StatusDot(color: RB.accent)
            default:
                StatusDot(color: isToday ? RB.green : RB.text3)
            }
        }
    }

    private var isToday: Bool { session.date.map(Calendar.current.isDateInToday) ?? false }

    @ViewBuilder private var trailingTime: some View {
        if running, let turn {
            ElapsedText(since: turn.startedAt)
                .font(.rbCallout)
                .foregroundStyle(RB.accent)
        } else {
            Text(Clock.short(session.date))
                .font(.rbCallout)
                .foregroundStyle(RB.text3)
                .monospacedDigit()
        }
    }

    @ViewBuilder private var subtitle: some View {
        let base = Text("\(model.workspaceName) · ").foregroundColor(RB.text2)
        Group {
            if let approval {
                base + Text("Ждёт разрешения").foregroundColor(RB.accent)
                    + Text(" · \(StepText.shortCommand(approval.input))").foregroundColor(RB.text2)
            } else if running {
                let changes = turn?.changes ?? []
                let added = changes.reduce(0) { $0 + $1.added }
                let removed = changes.reduce(0) { $0 + $1.removed }
                base + Text(agentLabel).foregroundColor(RB.text2)
                    + (added > 0 ? Text(" · +\(added)").foregroundColor(RB.green) : Text(""))
                    + (removed > 0 ? Text(" −\(removed)").foregroundColor(RB.red) : Text(""))
            } else {
                switch model.outcomes[session.id] {
                case .some(.failed(let message)):
                    base + Text(message).foregroundColor(RB.red)
                case .some(.asked):
                    base + Text("Ждёт ответа").foregroundColor(RB.accent)
                case .some(.aborted):
                    base + Text("остановлено").foregroundColor(RB.text2)
                default:
                    if isToday {
                        base + Text("✓ готово").foregroundColor(RB.green)
                            + Text(previewSuffix).foregroundColor(RB.text2)
                    } else {
                        base + Text(agentLabel + previewSuffix).foregroundColor(RB.text2)
                    }
                }
            }
        }
        .font(.rbCallout)
        .lineLimit(1)
    }

    private var previewSuffix: String {
        let preview = (session.preview ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        return preview.isEmpty ? "" : " · " + preview
    }
}

// MARK: empty and offline

struct EmptySessions: View {
    var showBit: Bool

    var body: some View {
        VStack(spacing: 16) {
            if showBit {
                BitView(emotion: .sleepy).frame(height: 110)
            }
            Text("Пока пусто")
                .font(.rbHeadline)
                .foregroundStyle(RB.text)
            Text("Опиши задачу внизу, и агент начнёт работать на компьютере.")
                .font(.rbCallout)
                .foregroundStyle(RB.text2)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
    }
}

struct OfflineBlock: View {
    var message: String
    var retry: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 8) {
                StatusDot(color: RB.red)
                Text("Нет связи с компьютером").font(.rbHeadline).foregroundStyle(RB.text)
            }
            Text(message).font(.rbCallout).foregroundStyle(RB.text2)
            Button("Повторить", action: retry)
                .font(.rbSubhead)
                .foregroundStyle(RB.text)
                .padding(.horizontal, 16)
                .frame(height: 36)
                .background(Capsule().fill(RB.fill))
                .buttonStyle(.plain)
        }
        .padding(.vertical, 8)
    }
}
