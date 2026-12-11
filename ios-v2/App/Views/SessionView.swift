import SwiftUI
import UIKit

/// One session: the person's messages as bubbles, the agent's steps as grey lines,
/// its answer as plain text, changed files, and the composer to reply.
struct SessionView: View {
    @EnvironmentObject private var model: AppModel
    @ObservedObject var settings: AppSettings
    var sessionID: String

    @State private var renaming = false
    @State private var newTitle = ""
    @State private var confirmDelete = false

    var body: some View {
        ZStack(alignment: .bottom) {
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 0) {
                        ForEach(Array(storedMessages.enumerated()), id: \.element.id) { index, message in
                            MessageBlock(
                                message: message,
                                isLastAnswer: index == lastAnswerIndex && turn == nil,
                                onRetry: retryLast,
                                onAnswer: answer
                            )
                        }
                        if let turn {
                            LiveTurnBlock(turn: turn, showPrompt: !promptAlreadyStored(turn), onAnswer: answer)
                        }
                        statusLine
                        Color.clear.frame(height: 1).id("bottom")
                    }
                    .padding(.horizontal, RB.titleEdge)
                    .padding(.top, 16)
                    .padding(.bottom, 170)
                }
                .scrollDismissesKeyboard(.interactively)
                .onChange(of: scrollKey) { _ in
                    withAnimation(.easeOut(duration: 0.2)) { proxy.scrollTo("bottom", anchor: .bottom) }
                }
                .onAppear { proxy.scrollTo("bottom", anchor: .bottom) }
            }

            Composer(
                settings: settings,
                placeholder: placeholder,
                isRunning: turn?.isRunning ?? model.isRunning(sessionID),
                onSend: { text in Task { await model.send(text, in: sessionID) } },
                onStop: { Task { await model.stop(sessionID) } }
            )
        }
        .background(RB.bg.ignoresSafeArea())
        .safeAreaInset(edge: .top) { header }
        .toolbar(.hidden, for: .navigationBar)
        .task(id: sessionID) { await model.loadDetail(sessionID) }
        .alert("Переименовать", isPresented: $renaming) {
            TextField("Название", text: $newTitle)
            Button("Отмена", role: .cancel) {}
            Button("Сохранить") { Task { await model.rename(sessionID, to: newTitle) } }
        }
        .confirmationDialog("Удалить сессию?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Удалить", role: .destructive) { Task { await model.delete(sessionID) } }
        } message: {
            Text("История этой сессии удалится с компьютера.")
        }
    }

    // MARK: data

    private var turn: LiveTurn? { model.turns[sessionID] }
    private var storedMessages: [Message] {
        (model.details[sessionID]?.messages ?? []).filter { $0.role == "user" || $0.role == "assistant" }
    }
    private var lastAnswerIndex: Int? { storedMessages.lastIndex { $0.role == "assistant" } }
    private var lastQuestion: AgentQuestion? {
        if let question = turn?.question, turn?.isRunning == false { return question }
        guard turn == nil, let last = storedMessages.last, last.role == "assistant" else { return nil }
        return last.toolCalls?.compactMap { $0.name == "question" ? AgentQuestion(arguments: $0.arguments ?? [:]) : nil }.last
    }
    private var placeholder: String { lastQuestion != nil ? "Или напиши свой вариант…" : "Ответь агенту…" }

    private var scrollKey: String {
        "\(storedMessages.count)-\(turn?.steps.count ?? 0)-\(turn?.text.count ?? 0)"
    }

    private func promptAlreadyStored(_ turn: LiveTurn) -> Bool {
        guard let last = storedMessages.last else { return false }
        return last.role == "user" && last.content.trimmingCharacters(in: .whitespacesAndNewlines) == turn.prompt
    }

    private func retryLast() {
        guard let prompt = storedMessages.last(where: { $0.role == "user" })?.content else { return }
        Task { await model.send(prompt, in: sessionID) }
    }

    private func answer(_ option: AgentQuestion.Option) {
        Task { await model.send(option.title, in: sessionID) }
    }

    // MARK: header

    private var header: some View {
        HStack(spacing: 8) {
            CircleIconButton(systemName: "chevron.left") {
                if !model.path.isEmpty { model.path.removeLast() }
            }
            VStack(spacing: 2) {
                Text(model.title(of: sessionID))
                    .font(.rbHeadline)
                    .foregroundStyle(RB.text)
                    .lineLimit(1)
                Text([model.workspaceName, model.branch].compactMap { $0 }.joined(separator: " · "))
                    .font(.rbFootnote)
                    .foregroundStyle(RB.text2)
                    .lineLimit(1)
            }
            .frame(maxWidth: .infinity)
            Menu {
                Button {
                    newTitle = model.title(of: sessionID)
                    renaming = true
                } label: {
                    Label("Переименовать", systemImage: "pencil")
                }
                Button {
                    model.path.append(.project)
                } label: {
                    Label("Проект", systemImage: "folder")
                }
                Button(role: .destructive) {
                    confirmDelete = true
                } label: {
                    Label("Удалить", systemImage: "trash")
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
        .padding(.vertical, 4)
        .background(RB.bg)
    }

    // MARK: status line

    @ViewBuilder private var statusLine: some View {
        if let approval = model.approval(for: sessionID) {
            StatusLine(emotion: .surprised, text: "Ждёт разрешения", tint: RB.accent, showBit: settings.showBit) {
                AccentPill(title: "Открыть") { model.presentedApproval = approval }
            }
        } else if let turn, turn.isRunning {
            StatusLine(
                emotion: turn.thinking ? .thinking : .working,
                text: runningText(turn), tint: RB.text2, showBit: settings.showBit
            ) {
                ElapsedText(since: turn.startedAt)
                    .font(.rbMonoSmall)
                    .foregroundStyle(RB.text3)
            }
        } else if turn == nil, model.isRunning(sessionID) {
            StatusLine(emotion: .working, text: "Работает на компьютере", tint: RB.text2, showBit: settings.showBit) {
                EmptyView()
            }
        } else if lastQuestion != nil {
            StatusLine(emotion: .confused, text: "Ждёт твоего ответа", tint: RB.accent, showBit: settings.showBit) {
                EmptyView()
            }
        } else if let turn, case .failed(let message) = turn.phase {
            StatusLine(emotion: .error, text: message, tint: RB.red, showBit: settings.showBit) { EmptyView() }
        }
    }

    private func runningText(_ turn: LiveTurn) -> String {
        if turn.thinking { return "Думаю" }
        if let step = turn.currentStep, step.isRunning { return step.title }
        let progress = turn.progress
        if progress.total > 0 { return "\(turn.status.isEmpty ? "Работаю" : turn.status) · \(progress.done) из \(progress.total)" }
        return turn.status.isEmpty ? "Работаю" : turn.status
    }
}

struct StatusLine<Trailing: View>: View {
    var emotion: BitEmotion
    var text: String
    var tint: Color
    var showBit: Bool
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 12) {
            if showBit {
                BitGlyph(emotion: emotion, size: 28, animated: true)
            } else {
                ProgressView().controlSize(.small)
            }
            Text(text)
                .font(.rbBody)
                .foregroundStyle(tint)
                .lineLimit(2)
            Spacer(minLength: 8)
            trailing()
        }
        .padding(.top, 24)
    }
}

// MARK: message blocks

struct UserBubble: View {
    var text: String

    var body: some View {
        HStack {
            Spacer(minLength: 48)
            Text(text)
                .font(.rbBodyLarge)
                .foregroundStyle(RB.text)
                .padding(.horizontal, 18)
                .padding(.vertical, 12)
                .background(RoundedRectangle(cornerRadius: 22, style: .continuous).fill(RB.fill))
                .textSelection(.enabled)
        }
        .padding(.top, 24)
    }
}

struct MessageBlock: View {
    var message: Message
    var isLastAnswer: Bool
    var onRetry: () -> Void
    var onAnswer: (AgentQuestion.Option) -> Void

    var body: some View {
        if message.role == "user" {
            UserBubble(text: message.content)
        } else {
            let steps = (message.toolCalls ?? []).map(Step.init).filter { !$0.isQuiet }
            let question = isLastAnswer
                ? (message.toolCalls ?? []).compactMap { $0.name == "question" ? AgentQuestion(arguments: $0.arguments ?? [:]) : nil }.last
                : nil
            AnswerBlock(
                steps: steps,
                text: message.content,
                changes: Self.changes(steps),
                question: question,
                showActions: isLastAnswer,
                onRetry: onRetry,
                onAnswer: onAnswer
            )
        }
    }

    static func changes(_ steps: [Step]) -> [ChangedFile] {
        var turn = LiveTurn(sessionID: "", prompt: "")
        turn.steps = steps
        return turn.changes
    }
}

struct LiveTurnBlock: View {
    var turn: LiveTurn
    var showPrompt: Bool
    var onAnswer: (AgentQuestion.Option) -> Void

    var body: some View {
        if showPrompt {
            UserBubble(text: turn.prompt)
        }
        AnswerBlock(
            steps: turn.visibleSteps,
            text: turn.text,
            changes: turn.changes,
            question: turn.isRunning ? nil : turn.question,
            showActions: false,
            onRetry: {},
            onAnswer: onAnswer
        )
    }
}

struct AnswerBlock: View {
    var steps: [Step]
    var text: String
    var changes: [ChangedFile]
    var question: AgentQuestion?
    var showActions: Bool
    var onRetry: () -> Void
    var onAnswer: (AgentQuestion.Option) -> Void

    @State private var expanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            if !steps.isEmpty {
                VStack(alignment: .leading, spacing: 14) {
                    ForEach(shownSteps) { step in
                        StepLine(step: step)
                    }
                    if steps.count > 6 && !expanded {
                        Button("Ещё \(steps.count - 5) шагов") { withAnimation { expanded = true } }
                            .font(.rbCallout)
                            .foregroundStyle(RB.text3)
                            .buttonStyle(.plain)
                    }
                }
                .padding(.top, 24)
            }
            if !text.isEmpty {
                MarkdownText(text: text)
                    .padding(.top, 20)
            }
            if !changes.isEmpty {
                FilesBlock(files: changes).padding(.top, 20)
            }
            if let question, !question.options.isEmpty {
                QuestionOptions(question: question, onPick: onAnswer).padding(.top, 20)
            }
            if showActions && !text.isEmpty {
                HStack(spacing: 24) {
                    Button(action: onRetry) { Image(systemName: "arrow.counterclockwise") }
                        .accessibilityLabel("Повторить")
                    Button {
                        UIPasteboard.general.string = text
                    } label: {
                        Image(systemName: "doc.on.doc")
                    }
                    .accessibilityLabel("Скопировать")
                    ShareLink(item: text) { Image(systemName: "square.and.arrow.up") }
                }
                .font(.system(size: 17, weight: .regular))
                .foregroundStyle(RB.text2)
                .buttonStyle(.plain)
                .padding(.top, 18)
            }
        }
    }

    private var shownSteps: [Step] {
        steps.count > 6 && !expanded ? Array(steps.suffix(5)) : steps
    }
}

struct FilesBlock: View {
    var files: [ChangedFile]

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(files.enumerated()), id: \.element.id) { index, file in
                HStack(spacing: 14) {
                    Image(systemName: "doc")
                        .font(.system(size: 16))
                        .foregroundStyle(RB.text2)
                    Text(file.path)
                        .font(.rbMono)
                        .foregroundStyle(RB.text)
                        .lineLimit(1)
                        .truncationMode(.head)
                    Spacer(minLength: 8)
                    DiffCount(added: file.added, removed: file.removed, font: .rbMono)
                }
                .padding(.horizontal, 18)
                .frame(height: 52)
                if index < files.count - 1 {
                    Rectangle().fill(RB.hairline).frame(height: 1).padding(.leading, 48)
                }
            }
        }
        .background(
            RoundedRectangle(cornerRadius: 20, style: .continuous)
                .strokeBorder(RB.hairlineStrong, lineWidth: 1)
        )
    }
}

/// "Агент спрашивает": numbered options; a tap sends the option as the reply.
struct QuestionOptions: View {
    var question: AgentQuestion
    var onPick: (AgentQuestion.Option) -> Void

    var body: some View {
        VStack(spacing: 0) {
            ForEach(Array(question.options.enumerated()), id: \.element.id) { index, option in
                Button {
                    onPick(option)
                } label: {
                    HStack(alignment: .top, spacing: 16) {
                        Text("\(option.id)")
                            .font(.rbSubhead)
                            .foregroundStyle(RB.text2)
                            .frame(width: 32, height: 32)
                            .background(Circle().fill(RB.fill))
                        VStack(alignment: .leading, spacing: 4) {
                            HStack(spacing: 8) {
                                Text(option.title)
                                    .font(.system(size: 18, weight: .medium))
                                    .foregroundStyle(RB.text)
                                if option.recommended {
                                    Text("Советую").font(.rbSubhead).foregroundStyle(RB.accent)
                                }
                            }
                            if let note = option.note {
                                Text(note).font(.rbCallout).foregroundStyle(RB.text2)
                            }
                        }
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, 18)
                    .padding(.vertical, 16)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                if index < question.options.count - 1 {
                    Rectangle().fill(RB.hairline).frame(height: 1).padding(.leading, 66)
                }
            }
        }
        .background(
            RoundedRectangle(cornerRadius: 24, style: .continuous)
                .strokeBorder(RB.hairlineStrong, lineWidth: 1)
        )
    }
}

/// Plain answer text with inline Markdown and fenced code blocks.
struct MarkdownText: View {
    var text: String

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(Array(MarkdownText.blocks(text).enumerated()), id: \.offset) { _, block in
                switch block {
                case .prose(let value):
                    Text(MarkdownText.inline(value))
                        .font(.system(size: 18))
                        .lineSpacing(5)
                        .foregroundStyle(RB.text)
                        .textSelection(.enabled)
                case .code(let value):
                    ScrollView(.horizontal, showsIndicators: false) {
                        Text(value)
                            .font(.rbMono)
                            .foregroundStyle(RB.text)
                            .padding(14)
                            .textSelection(.enabled)
                    }
                    .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(RB.fill))
                }
            }
        }
    }

    enum Block {
        case prose(String)
        case code(String)
    }

    static func blocks(_ text: String) -> [Block] {
        var result: [Block] = []
        var buffer: [String] = []
        var inCode = false
        for line in text.components(separatedBy: "\n") {
            if line.trimmingCharacters(in: .whitespaces).hasPrefix("```") {
                let chunk = buffer.joined(separator: "\n")
                if inCode {
                    result.append(.code(chunk))
                } else if !chunk.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    result.append(.prose(chunk.trimmingCharacters(in: .newlines)))
                }
                buffer = []
                inCode.toggle()
            } else {
                buffer.append(line)
            }
        }
        let rest = buffer.joined(separator: "\n")
        if !rest.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            result.append(inCode ? .code(rest) : .prose(rest.trimmingCharacters(in: .newlines)))
        }
        return result
    }

    static func inline(_ value: String) -> AttributedString {
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace)
        return (try? AttributedString(markdown: value, options: options)) ?? AttributedString(value)
    }
}
