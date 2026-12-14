import SwiftUI

/// The project the computer serves: its sessions, the current branch with its
/// uncommitted changes, and the agent's rules file.
struct ProjectView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    @State private var rules: (name: String, lines: Int)?
    @State private var rulesText: String?
    @State private var showRules = false
    @State private var showAllSessions = false

    private static let rulesFiles = ["AGENTS.md", "CLAUDE.md", "RBIT.md", ".rbit/rules.md"]

    var body: some View {
        ZStack(alignment: .bottom) {
            ScrollView {
                VStack(alignment: .leading, spacing: 0) {
                    Text(model.workspaceName)
                        .font(.rbLargeTitle)
                        .foregroundStyle(RB.text)
                        .padding(.top, 12)
                    HStack(spacing: 6) {
                        Image(systemName: "folder")
                        Text(shortPath).lineLimit(1).truncationMode(.head)
                        if let branch = model.branch {
                            Text("·")
                            Image(systemName: "arrow.triangle.branch")
                            Text(branch).lineLimit(1)
                        }
                    }
                    .font(.rbCallout)
                    .foregroundStyle(RB.text2)
                    .padding(.top, 6)

                    SectionHeader(title: "Сессии")
                    ForEach(shownSessions) { session in
                        SessionRow(session: session, showBit: settings.showBit, showSteps: false)
                    }
                    if model.sessions.count > shownSessions.count {
                        Button("Показать все \(model.sessions.count)") { showAllSessions = true }
                            .font(.rbCallout)
                            .foregroundStyle(RB.text2)
                            .buttonStyle(.plain)
                            .padding(.vertical, 8)
                    }

                    if let vcs = model.vcs, vcs.isGit == true {
                        SectionHeader(title: "Ветка")
                        BranchRow(vcs: vcs)
                    }

                    SectionHeader(title: "Правила агента")
                    if let rules {
                        Button {
                            showRules = true
                        } label: {
                            HStack(alignment: .top, spacing: 14) {
                                Image(systemName: "doc").font(.system(size: 17)).foregroundStyle(RB.text2)
                                    .frame(width: 24)
                                VStack(alignment: .leading, spacing: 4) {
                                    Text(rules.name).font(.system(size: 19)).foregroundStyle(RB.text)
                                    Text(Plural.ru(rules.lines, "строка", "строки", "строк"))
                                        .font(.rbCallout).foregroundStyle(RB.text2)
                                }
                                Spacer()
                            }
                            .padding(.vertical, 12)
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                    } else {
                        Text("Файла с правилами нет. Агент возьмёт их из AGENTS.md в корне проекта, если он появится.")
                            .font(.rbCallout)
                            .foregroundStyle(RB.text2)
                            .padding(.vertical, 8)
                    }
                }
                .padding(.horizontal, RB.titleEdge)
                .padding(.bottom, 160)
            }
            .refreshable { await model.refresh(full: true) }

            Composer(settings: settings, placeholder: "Новая задача в \(model.workspaceName)…") { text in
                Task {
                    if let id = await model.send(text, in: nil) { model.path.append(.session(id)) }
                }
            }
        }
        .background(RB.bg.ignoresSafeArea())
        .safeAreaInset(edge: .top) {
            HStack {
                CircleIconButton(systemName: "chevron.left") {
                    if !model.path.isEmpty { model.path.removeLast() }
                }
                Spacer()
            }
            .padding(.horizontal, 16)
            .padding(.vertical, 4)
            .background(RB.bg)
        }
        .toolbar(.hidden, for: .navigationBar)
        .task { await loadRules() }
        .sheet(isPresented: $showRules) {
            ScrollView {
                Text(rulesText ?? "")
                    .font(.rbMonoSmall)
                    .foregroundStyle(RB.text)
                    .textSelection(.enabled)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(24)
            }
            .presentationBackground(RB.raised)
        }
    }

    private var shownSessions: [SessionSummary] {
        showAllSessions ? model.sessions : Array(model.sessions.prefix(5))
    }

    private var shortPath: String {
        let path = model.workspacePath
        let home = ["/Users/", "/home/"]
        for prefix in home where path.hasPrefix(prefix) {
            let rest = path.dropFirst(prefix.count)
            if let slash = rest.firstIndex(of: "/") { return "~" + rest[slash...] }
        }
        return path
    }

    private func loadRules() async {
        for name in Self.rulesFiles {
            if let text = await model.fileText(name) {
                rulesText = text
                rules = (name, text.components(separatedBy: "\n").count)
                return
            }
        }
    }
}

struct BranchRow: View {
    var vcs: VCSStatus

    var body: some View {
        let files = DiffStats.files(vcs.diff ?? "")
        let added = files.reduce(0) { $0 + $1.added }
        let removed = files.reduce(0) { $0 + $1.removed }
        let changed = (vcs.status ?? "").split(separator: "\n").filter { !$0.isEmpty }.count
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: "arrow.triangle.branch")
                .font(.system(size: 16))
                .foregroundStyle(RB.text2)
                .frame(width: 24)
            VStack(alignment: .leading, spacing: 4) {
                Text(vcs.branch ?? "—").font(.system(size: 19)).foregroundStyle(RB.text)
                HStack(spacing: 6) {
                    if changed == 0 {
                        Text("без изменений").foregroundStyle(RB.text2)
                    } else {
                        DiffCount(added: added, removed: removed)
                        Text("· " + Plural.ru(changed, "файл изменён", "файла изменено", "файлов изменено"))
                            .foregroundStyle(RB.text2)
                    }
                }
                .font(.rbCallout)
            }
        }
        .padding(.vertical, 12)
    }
}
