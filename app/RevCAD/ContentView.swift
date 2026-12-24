import AppKit
import SwiftUI

// MARK: - Root

struct ContentView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        @Bindable var model = model
        VStack(spacing: 0) {
            if let message = model.errorBanner {
                ErrorBanner(
                    text: message,
                    onDismiss: { model.errorBanner = nil },
                    onCheckEnvironment: { model.openEnvironmentCheck() }
                )
            }
            HStack(spacing: 0) {
                ChatPanelView()
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                Divider()
                InspectorView()
                    .frame(width: 360)
                    .frame(maxHeight: .infinity)
            }
        }
        .frame(minWidth: 860, minHeight: 560)
        .sheet(isPresented: $model.isSettingsPresented) {
            SettingsSheet()
        }
        .toolbar {
            ToolbarItem(placement: .navigation) {
                Button {
                    model.newSession()
                } label: {
                    Label("Новый диалог", systemImage: "square.and.pencil")
                }
                .help("Новый диалог (⌘N)")
                .disabled(model.isBusy || model.photoBusy || model.drawingBusy)
            }
            ToolbarItemGroup(placement: .primaryAction) {
                Button {
                    model.importScan()
                } label: {
                    Label("Импорт скана…", systemImage: "cube.transparent")
                }
                .help("Импортировать скан (STL, OBJ, PLY, GLB, GLTF, USDZ). Скан приложится к первому сообщению нового диалога")
                .disabled(model.isBusy || model.photoBusy || model.drawingBusy)

                Button {
                    model.importPhoto()
                } label: {
                    Label("Импорт фото…", systemImage: "photo.on.rectangle")
                }
                .help(photoImportHelp)
                .disabled(model.isBusy || model.photoBusy || model.drawingBusy || model.hasSession)

                Button {
                    model.importDrawing()
                } label: {
                    Label("Импорт чертежа…", systemImage: "doc.text.image")
                }
                .help("Импортировать чертёж (PNG/JPG/PDF): ИИ прочитает размеры и соберёт модель. Чертёж приложится к первому сообщению нового диалога")
                .disabled(model.isBusy || model.photoBusy || model.drawingBusy || model.hasSession)

                Button {
                    model.refreshTemplates()
                } label: {
                    Label("Обновить шаблоны", systemImage: "arrow.clockwise")
                }
                .help("Обновить список шаблонов")
                .disabled(model.isBusy || model.photoBusy || model.drawingBusy)

                Button {
                    model.isSettingsPresented = true
                } label: {
                    Label("Настройки", systemImage: "gearshape")
                }
                .help("Настройки (⌘,)")
            }
        }
        .task {
            model.start()
        }
    }

    private var photoImportHelp: String {
        if model.hasSession {
            return "Импорт фото доступен до начала диалога — нажмите «Новый диалог»"
        }
        return "Импортировать фото детали с эталоном масштаба (текущий эталон: \(model.settings.photoRef)). Фото приложится к первому сообщению нового диалога"
    }
}

// MARK: - Error banner

private struct ErrorBanner: View {
    let text: String
    let onDismiss: () -> Void
    let onCheckEnvironment: () -> Void

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .symbolRenderingMode(.hierarchical)
                .foregroundStyle(.red)
                .padding(.top, 1)
            Text(text)
                .font(.callout)
                .textSelection(.enabled)
                .lineLimit(6)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
                .help(text)
            Button {
                onCheckEnvironment()
            } label: {
                Label("Проверить окружение", systemImage: "wrench.and.screwdriver")
            }
            .controlSize(.small)
            .fixedSize()
            .help("Открыть настройки и проверить окружение")
            Button(action: onDismiss) {
                Image(systemName: "xmark")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(.secondary)
                    .frame(width: 22, height: 22)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help("Скрыть сообщение")
            .accessibilityLabel("Скрыть ошибку")
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(Color.red.opacity(0.11))
        .overlay(alignment: .bottom) {
            Divider()
        }
    }
}

// MARK: - Chat panel

private struct ChatPanelView: View {
    @Environment(AppModel.self) private var model

    private var state: EngineState { model.engineState }

    private var scrollAnchor: String {
        let question = state.question ?? ""
        return "\(state.messages.count)|\(question)|\(model.isBusy)|\(model.photoBusy)|\(model.drawingBusy)"
    }

    var body: some View {
        VStack(spacing: 0) {
            chatStatusBar
            if model.backendsLoaded && !model.isAiConnected {
                offlineBanner
            }
            Divider()
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVStack(alignment: .leading, spacing: 12) {
                        if state.messages.isEmpty && !model.hasSession && !model.isBusy && !model.photoBusy && !model.drawingBusy {
                            WelcomeView()
                                .frame(maxWidth: .infinity)
                                .padding(.top, 28)
                        } else if model.hasSession && state.messages.isEmpty
                                    && (state.question ?? "").isEmpty
                                    && !model.isBusy && !model.photoBusy && !model.drawingBusy {
                            ClearedChatHint()
                        }
                        ForEach(Array(state.messages.enumerated()), id: \.offset) { _, message in
                            MessageBubble(message: message)
                        }
                        if let question = state.question, !question.isEmpty {
                            QuestionCard(text: question)
                        }
                        if model.isBusy {
                            BusyRow()
                        }
                        if model.photoBusy {
                            BusyRow(text: "Анализирую фото…")
                        }
                        if model.drawingBusy {
                            BusyRow(text: "Анализирую чертёж…")
                        }
                        Color.clear
                            .frame(height: 1)
                            .id("chat-bottom")
                    }
                    .padding(16)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
                .onChange(of: scrollAnchor) { _, _ in
                    withAnimation(.easeOut(duration: 0.18)) {
                        proxy.scrollTo("chat-bottom", anchor: .bottom)
                    }
                }
                .onAppear {
                    proxy.scrollTo("chat-bottom", anchor: .bottom)
                }
            }
            Divider()
            ComposerView()
        }
    }

    // MARK: AI status

    private var aiBadgeText: String {
        model.backendsLoaded ? model.activeBackendTitle : "ИИ: …"
    }

    private var aiBadgeColor: Color {
        (model.backendsLoaded && model.isAiConnected) ? .green : .gray
    }

    private var chatStatusBar: some View {
        HStack(spacing: 8) {
            Button {
                model.isSettingsPresented = true
            } label: {
                HStack(spacing: 6) {
                    Circle()
                        .fill(aiBadgeColor)
                        .frame(width: 8, height: 8)
                    Text(aiBadgeText)
                        .font(.caption.weight(.medium))
                        .foregroundStyle(.primary)
                }
                .padding(.horizontal, 9)
                .padding(.vertical, 5)
                .background(Color.primary.opacity(0.055), in: Capsule())
                .overlay(Capsule().stroke(Color.primary.opacity(0.09), lineWidth: 1))
                .contentShape(Capsule())
            }
            .buttonStyle(.plain)
            .help("Активный ИИ-бэкенд. Нажмите, чтобы открыть настройки")
            .accessibilityLabel(aiBadgeText)
            Spacer(minLength: 0)
            Button {
                model.clearChat()
            } label: {
                Label("Очистить чат", systemImage: "eraser")
                    .font(.caption)
            }
            .controlSize(.small)
            .buttonStyle(.bordered)
            .help("Очистить переписку, сохранив деталь (параметры и модель)")
            .disabled(!canClearChat)
            Button {
                model.newSession()
            } label: {
                Label("Новый диалог", systemImage: "square.and.pencil")
                    .font(.caption)
            }
            .controlSize(.small)
            .buttonStyle(.bordered)
            .help("Новый диалог — полностью сбросить (⌘N)")
            .disabled(model.isBusy || model.photoBusy || model.drawingBusy)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
    }

    private var canClearChat: Bool {
        guard model.hasSession, !model.isBusy, !model.photoBusy, !model.drawingBusy else { return false }
        let question = state.question ?? ""
        return !(state.messages.isEmpty && question.isEmpty)
    }

    private var offlineBanner: some View {
        HStack(alignment: .center, spacing: 8) {
            Image(systemName: "sparkles")
                .foregroundStyle(.orange)
            Text("ИИ не подключён — работает офлайн-интервьюер по шаблонам. Подключите бэкенд (opencode / Claude Code / Codex / DeepSeek API) в настройках.")
                .font(.caption)
                .foregroundStyle(.primary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 4)
            Button("Настройки") {
                model.isSettingsPresented = true
            }
            .controlSize(.small)
            .fixedSize()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.orange.opacity(0.11))
    }
}

private struct ClearedChatHint: View {
    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "eraser")
                .foregroundStyle(.secondary)
                .padding(.top, 1)
            Text("История чата очищена. Деталь сохранена — напишите уточнение или изменение, либо начните новый диалог.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(12)
        .frame(maxWidth: 560, alignment: .leading)
        .background(Color.primary.opacity(0.04), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(Color.primary.opacity(0.07), lineWidth: 1)
        )
    }
}

private struct WelcomeView: View {
    @Environment(AppModel.self) private var model

    private let example = "Опишите деталь: уголок 60×25×4 мм, отверстия под M3"

    var body: some View {
        VStack(spacing: 14) {
            Image(systemName: "cube.transparent")
                .font(.system(size: 46, weight: .light))
                .foregroundStyle(.tint)
                .padding(.bottom, 2)
            Text("RevCAD")
                .font(.system(size: 30, weight: .semibold, design: .rounded))
            Text("Опишите деталь словами — движок уточнит размеры, проверит параметры и соберёт параметрическую модель для 3D-печати.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .frame(maxWidth: 440)
                .fixedSize(horizontal: false, vertical: true)
            VStack(spacing: 8) {
                Text("Например:")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text("«\(example)»")
                    .font(.callout)
                    .multilineTextAlignment(.center)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
                Button("Вставить пример") {
                    model.inputText = example
                }
                .buttonStyle(.bordered)
                .controlSize(.small)
                .disabled(model.isBusy)
            }
            .padding(14)
            .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .stroke(Color.primary.opacity(0.08), lineWidth: 1)
            )
        }
        .padding(.horizontal, 24)
    }
}

private struct MessageBubble: View {
    let message: ChatMessage

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            if message.isUser {
                Spacer(minLength: 48)
                bubble
            } else {
                bubble
                Spacer(minLength: 48)
            }
        }
    }

    private var bubble: some View {
        Text(message.text.isEmpty ? " " : message.text)
            .font(.body)
            .textSelection(.enabled)
            .multilineTextAlignment(.leading)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 12)
            .padding(.vertical, 8)
            .foregroundStyle(message.isUser ? Color.white : Color.primary)
            .background(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(
                        message.isUser
                            ? AnyShapeStyle(Color.accentColor)
                            : AnyShapeStyle(Color.primary.opacity(0.065))
                    )
            )
            .overlay(
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .stroke(message.isUser ? Color.clear : Color.primary.opacity(0.08), lineWidth: 1)
            )
    }
}

private struct QuestionCard: View {
    let text: String

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            Image(systemName: "questionmark.bubble.fill")
                .font(.title3)
                .foregroundStyle(.tint)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 3) {
                Text("Текущий вопрос")
                    .font(.caption.weight(.semibold))
                    .foregroundStyle(.secondary)
                Text(text)
                    .font(.body.weight(.medium))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(12)
        .background(Color.accentColor.opacity(0.09), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 12, style: .continuous)
                .stroke(Color.accentColor.opacity(0.28), lineWidth: 1)
        )
        .frame(maxWidth: 560, alignment: .leading)
    }
}

private struct BusyRow: View {
    var text: String = "Думаю… ИИ может искать размеры в справочнике или интернете — это может занять до минуты"

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            ProgressView()
                .controlSize(.small)
                .padding(.top, 1)
            Text(text)
                .font(.callout)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.vertical, 2)
    }
}

private struct ComposerView: View {
    @Environment(AppModel.self) private var model
    @FocusState private var isFocused: Bool

    var body: some View {
        @Bindable var model = model
        VStack(alignment: .leading, spacing: 6) {
            if let pending = model.pendingScan {
                HStack(alignment: .center, spacing: 6) {
                    Image(systemName: "cube.transparent")
                        .foregroundStyle(.tint)
                    Text(pendingHint(pending))
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(2)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Button {
                        model.clearPendingScan()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("Убрать скан")
                    .disabled(model.isBusy)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
            if let pending = model.pendingPhoto {
                HStack(alignment: .center, spacing: 6) {
                    Image(systemName: "photo")
                        .foregroundStyle(.tint)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(photoSummary(pending))
                            .font(.caption.weight(.medium))
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                        Text(model.photoBusy ? "Пересчитываю по новому эталону…" : "Фото приложится к первому сообщению нового диалога.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 0)
                    if model.photoBusy {
                        ProgressView()
                            .controlSize(.small)
                    }
                    Button {
                        model.clearPendingPhoto()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("Убрать фото")
                    .disabled(model.photoBusy)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            } else if model.photoBusy {
                HStack(spacing: 6) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Анализирую фото…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
            if let pending = model.pendingDrawing {
                HStack(alignment: .center, spacing: 6) {
                    Image(systemName: "doc.text.image")
                        .foregroundStyle(.tint)
                    VStack(alignment: .leading, spacing: 1) {
                        Text(drawingPlateSummary(pending.report))
                            .font(.caption.weight(.medium))
                            .lineLimit(2)
                            .fixedSize(horizontal: false, vertical: true)
                        Text("Чертёж приложится к первому сообщению нового диалога.")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 0)
                    if model.drawingBusy {
                        ProgressView()
                            .controlSize(.small)
                    }
                    Button {
                        model.clearPendingDrawing()
                    } label: {
                        Image(systemName: "xmark.circle.fill")
                            .foregroundStyle(.secondary)
                    }
                    .buttonStyle(.plain)
                    .help("Убрать чертёж")
                    .disabled(model.drawingBusy || model.isBusy)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            } else if model.drawingBusy {
                HStack(spacing: 6) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Анализирую чертёж…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Spacer(minLength: 0)
                }
                .padding(.horizontal, 8)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
            }
            HStack(alignment: .bottom, spacing: 8) {
                TextField("Опишите деталь или ответьте на вопрос…", text: $model.inputText, axis: .vertical)
                    .textFieldStyle(.plain)
                    .lineLimit(1...5)
                    .font(.body)
                    .padding(.horizontal, 10)
                    .padding(.vertical, 8)
                    .background(
                        Color(nsColor: .textBackgroundColor),
                        in: RoundedRectangle(cornerRadius: 10, style: .continuous)
                    )
                    .overlay(
                        RoundedRectangle(cornerRadius: 10, style: .continuous)
                            .stroke(Color.primary.opacity(0.14), lineWidth: 1)
                    )
                    .focused($isFocused)
                    .onSubmit {
                        model.send()
                    }
                Button {
                    model.send()
                } label: {
                    Label("Отправить", systemImage: "paperplane.fill")
                }
                .buttonStyle(.borderedProminent)
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(!model.canSend)
                .help("Отправить (⌘↩)")
            }
            HStack(spacing: 4) {
                if model.isBusy {
                    Text("Думаю…")
                } else if model.photoBusy {
                    Text("Идёт анализ фото…")
                } else if model.drawingBusy {
                    Text("Идёт анализ чертежа…")
                } else {
                    Text("⌘↩ — отправить")
                }
                Spacer()
                if let sessionID = model.sessionID, !sessionID.isEmpty {
                    Text("Сессия \(sessionID.prefix(8))")
                        .textSelection(.enabled)
                }
            }
            .font(.caption)
            .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 10)
        .background(.bar)
        .onAppear {
            isFocused = true
        }
    }

    private func pendingHint(_ pending: PendingScan) -> String {
        if model.hasSession {
            return "Скан: \(pending.fileName) — приложится к первому сообщению нового диалога (нажмите «Новый диалог»)."
        }
        return "Скан: \(pending.fileName) — приложится к первому сообщению нового диалога."
    }

    private func photoSummary(_ pending: PendingPhoto) -> String {
        guard let dims = pending.report.object?.dimsMm, !dims.isEmpty else {
            return "Фото: эталон не найден — размеры в мм не посчитаны"
        }
        let ref = (pending.report.reference?.type.isEmpty == false ? pending.report.reference!.type : pending.ref)
        let dimsText = dims.map(formatScanNumber).joined(separator: " × ")
        return "Фото: \(dimsText) мм (эталон \(ref))"
    }
}

// MARK: - Inspector

private struct InspectorView: View {
    @Environment(AppModel.self) private var model
    @State private var previewWireframe = false
    @State private var previewResetToken = 0

    private var state: EngineState { model.engineState }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 18) {
                header
                previewSection
                templateSection
                if !state.missing.isEmpty {
                    missingBox
                }
                if state.scan != nil || model.pendingScan != nil {
                    scanSection
                }
                if state.photo != nil || model.pendingPhoto != nil {
                    photoSection
                }
                if state.drawing != nil || model.pendingDrawing != nil {
                    drawingSection
                }
                paramsSection
                if !state.assumptions.isEmpty {
                    assumptionsSection
                }
                if !state.checks.isEmpty {
                    checksSection
                }
                if state.volumeCm3 != nil || state.massG != nil {
                    metricsSection
                }
                artifactsSection
            }
            .padding(16)
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .background(Color.primary.opacity(0.018))
    }

    // MARK: Preview

    /// Путь к STL из state.artifacts (только если файл реально существует).
    private var previewSTLPath: String? {
        guard let rawPath = state.artifacts?.stl, !rawPath.isEmpty else { return nil }
        let expanded = (rawPath as NSString).expandingTildeInPath
        var isDirectory: ObjCBool = false
        guard FileManager.default.fileExists(atPath: expanded, isDirectory: &isDirectory),
              !isDirectory.boolValue else {
            return nil
        }
        return expanded
    }

    private var previewSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                SectionHeader("Предпросмотр")
                Spacer(minLength: 4)
                Toggle(isOn: $previewWireframe) {
                    Label("Каркас", systemImage: "square.grid.3x3")
                }
                .toggleStyle(.button)
                .controlSize(.small)
                .help("Показать каркас модели")
                Button {
                    previewResetToken += 1
                } label: {
                    Label("Сброс вида", systemImage: "arrow.counterclockwise")
                }
                .controlSize(.small)
                .disabled(previewSTLPath == nil)
                .help("Сбросить камеру к модели")
            }

            ZStack {
                ModelPreviewView(
                    stlPath: previewSTLPath,
                    wireframe: previewWireframe,
                    resetToken: previewResetToken
                )
                if previewSTLPath == nil {
                    VStack(spacing: 8) {
                        Image(systemName: "cube")
                            .font(.system(size: 34, weight: .light))
                            .foregroundStyle(.secondary)
                        Text("Модель появится здесь")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .allowsHitTesting(false)
                }
            }
            .frame(maxWidth: .infinity)
            .frame(height: 280)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
            .clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .stroke(Color.primary.opacity(0.08), lineWidth: 1)
            )
        }
    }

    // MARK: Header & template

    private var header: some View {
        HStack(alignment: .center, spacing: 8) {
            Text("Деталь")
                .font(.title2.weight(.semibold))
            Spacer()
            StatusBadge(status: state.status, hasSession: model.hasSession)
        }
    }

    private var templateSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader("Шаблон")
            if let info = model.templateInfo {
                Text(info.title.isEmpty ? info.id : info.title)
                    .font(.headline)
                Text(info.id)
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
                if !info.description.isEmpty {
                    Text(info.description)
                        .font(.callout)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            } else if let id = state.template, !id.isEmpty {
                Text(id)
                    .font(.headline.monospaced())
                Text("Описание шаблона недоступно — нажмите «Обновить шаблоны» на панели инструментов.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                Text(model.hasSession ? "Шаблон ещё не выбран — ответьте на вопросы движка." : "Опишите деталь в чате, чтобы начать.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private var missingBox: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: "exclamationmark.circle.fill")
                .foregroundStyle(.orange)
                .padding(.top, 1)
            Text("Не хватает: \(state.missing.joined(separator: ", "))")
                .font(.callout)
                .textSelection(.enabled)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.orange.opacity(0.11), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
    }

    // MARK: Scan

    private var scanSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader("Скан")
            if let scan = state.scan {
                ScanReportCard(report: scan, caption: nil, onRemove: nil)
            }
            if let pending = model.pendingScan {
                let caption: String = model.hasSession
                    ? "Ожидает отправки. Сейчас идёт диалог — нажмите «Новый диалог», и скан приложится к первому сообщению."
                    : "Ожидает отправки. Скан приложится к первому сообщению нового диалога."
                ScanReportCard(report: pending.report, caption: caption, onRemove: {
                    model.clearPendingScan()
                })
            }
        }
    }

    // MARK: Photo

    private var photoSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader("Фото")
            if let photo = state.photo {
                PhotoReportCard(report: photo, caption: nil, onRemove: nil, isRemoveDisabled: false)
            }
            if let pending = model.pendingPhoto {
                VStack(alignment: .leading, spacing: 8) {
                    HStack(spacing: 8) {
                        Text("Эталон масштаба")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                        Spacer(minLength: 0)
                        if model.photoBusy {
                            ProgressView()
                                .controlSize(.small)
                        }
                        Picker("Эталон масштаба", selection: Binding(
                            get: { model.settings.photoRef },
                            set: { model.changePhotoRef($0) }
                        )) {
                            ForEach(EngineSettings.photoRefOptions, id: \.self) { option in
                                Text(photoRefLabel(option)).tag(option)
                            }
                        }
                        .labelsHidden()
                        .pickerStyle(.menu)
                        .frame(maxWidth: 205)
                        .disabled(model.photoBusy)
                        .help("Смена эталона пересчитает фото по новому масштабу")
                    }
                    let caption: String = model.photoBusy
                        ? "Пересчитываю по новому эталону…"
                        : "Ожидает отправки. Фото приложится к первому сообщению нового диалога."
                    PhotoReportCard(
                        report: pending.report,
                        caption: caption,
                        onRemove: { model.clearPendingPhoto() },
                        isRemoveDisabled: model.photoBusy
                    )
                }
            }
        }
    }

    // MARK: Drawing

    private var drawingSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader("Чертёж")
            if let drawing = state.drawing {
                DrawingReportCard(report: drawing, caption: nil, onRemove: nil, isRemoveDisabled: false)
            }
            if let pending = model.pendingDrawing {
                let caption: String = model.drawingBusy
                    ? "Анализирую чертёж…"
                    : "Ожидает отправки. Чертёж приложится к первому сообщению нового диалога."
                DrawingReportCard(
                    report: pending.report,
                    caption: caption,
                    onRemove: { model.clearPendingDrawing() },
                    isRemoveDisabled: model.drawingBusy || model.isBusy
                )
            }
        }
    }

    // MARK: Params

    private var paramRows: [EditableParam] {
        let info = model.templateInfo
        let activeTemplate = (info?.id == state.template) ? info : nil
        var rows: [EditableParam] = []
        var seen = Set<String>()
        if let activeTemplate {
            for param in activeTemplate.params {
                seen.insert(param.name)
                rows.append(makeRow(name: param.name, info: param, value: state.params[param.name]))
            }
        }
        for name in state.params.keys.sorted() where !seen.contains(name) {
            rows.append(makeRow(name: name, info: activeTemplate?.param(named: name), value: state.params[name]))
        }
        return rows
    }

    private func makeRow(name: String, info: TemplateParam?, value: JSONValue?) -> EditableParam {
        let kind = info?.kind ?? ""
        let label = (info?.label.isEmpty == false) ? info!.label : name
        var defaultText: String?
        if let defaultValue = info?.defaultValue, defaultValue != .null {
            let text = defaultValue.displayString
            defaultText = text.isEmpty ? nil : text
        }
        var hintParts: [String] = []
        if let question = info?.question, !question.isEmpty { hintParts.append(question) }
        if let hint = info?.hint, !hint.isEmpty { hintParts.append(hint) }
        if let defaultText { hintParts.append("По умолчанию: \(defaultText)") }
        return EditableParam(
            name: name,
            label: label,
            kind: kind,
            unit: unitLabel(kind: kind, name: name),
            defaultText: defaultText,
            hint: hintParts.joined(separator: " "),
            initialText: value?.displayString ?? "",
            initialBool: boolValue(value ?? info?.defaultValue)
        )
    }

    private var editorKey: String {
        let params = state.params.keys.sorted()
            .map { "\($0)=\(state.params[$0]?.displayString ?? "")" }
            .joined(separator: ",")
        let names = model.templateInfo?.params.map(\.name).joined(separator: ",") ?? ""
        return "\(model.sessionID ?? "none")|\(state.template ?? "")|\(names)|\(params)"
    }

    private var paramsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader("Параметры")
            if paramRows.isEmpty {
                Text("Параметры появятся, когда движок определит шаблон.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                ParamsEditorView(
                    rows: paramRows,
                    isBusy: model.isBusy,
                    canApply: model.hasSession,
                    onApply: { values in
                        model.setParams(values)
                    }
                )
                .id(editorKey)
            }
        }
    }

    // MARK: Assumptions & checks

    private var assumptionsSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader("Допущения")
            VStack(alignment: .leading, spacing: 5) {
                ForEach(Array(state.assumptions.enumerated()), id: \.offset) { _, assumption in
                    HStack(alignment: .top, spacing: 6) {
                        Text("•")
                            .foregroundStyle(.secondary)
                        Text(assumption)
                            .font(.callout)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    private var checksSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader("Проверки")
            VStack(alignment: .leading, spacing: 6) {
                ForEach(Array(state.checks.enumerated()), id: \.offset) { _, issue in
                    CheckRow(issue: issue)
                }
            }
        }
    }

    // MARK: Metrics

    private var metricsSection: some View {
        VStack(alignment: .leading, spacing: 6) {
            SectionHeader("Расчёт")
            HStack(spacing: 10) {
                if let volume = state.volumeCm3 {
                    MetricCard(title: "Объём", value: "\(formatNumber(volume)) см³")
                }
                if let mass = state.massG {
                    MetricCard(title: "Масса", value: "\(formatNumber(mass)) г")
                }
            }
        }
    }

    // MARK: Artifacts

    private var artifactsSection: some View {
        VStack(alignment: .leading, spacing: 8) {
            SectionHeader("Артефакты и экспорт")
            HStack(spacing: 8) {
                Button {
                    model.export(format: "step")
                } label: {
                    Label("Экспорт STEP", systemImage: "square.and.arrow.up")
                }
                .disabled(!model.hasArtifacts || model.isBusy)
                .help(model.hasArtifacts ? "Сохранить STEP-файл" : "Станет доступно после сборки модели")

                Button {
                    model.export(format: "stl")
                } label: {
                    Label("Экспорт STL", systemImage: "square.and.arrow.up")
                }
                .disabled(!model.hasArtifacts || model.isBusy)
                .help(model.hasArtifacts ? "Сохранить STL-файл" : "Станет доступно после сборки модели")
            }

            if let artifacts = state.artifacts {
                VStack(alignment: .leading, spacing: 7) {
                    if let step = artifacts.step, !step.isEmpty {
                        ArtifactPathRow(label: "STEP", path: step)
                    }
                    if let stl = artifacts.stl, !stl.isEmpty {
                        ArtifactPathRow(label: "STL", path: stl)
                    }
                    if artifacts.preferredPath != nil {
                        Button {
                            if let path = artifacts.preferredPath {
                                model.revealInFinder(path)
                            }
                        } label: {
                            Label("Показать в Finder", systemImage: "folder")
                        }
                        .controlSize(.small)
                    }
                }
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
            } else {
                Text(model.hasSession ? "Файлы STEP/STL появятся здесь после сборки модели." : "Опишите деталь, чтобы собрать модель.")
                    .font(.callout)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let exportMessage = model.exportMessage {
                VStack(alignment: .leading, spacing: 4) {
                    Label(exportMessage, systemImage: "checkmark.circle.fill")
                        .font(.caption)
                        .foregroundStyle(.green)
                        .textSelection(.enabled)
                        .fixedSize(horizontal: false, vertical: true)
                    if let path = model.lastExportPath, !path.isEmpty {
                        Button("Показать экспорт в Finder") {
                            model.revealInFinder(path)
                        }
                        .controlSize(.small)
                    }
                }
            }
        }
    }

    private func formatNumber(_ value: Double) -> String {
        value.formatted(.number.precision(.fractionLength(0...2)))
    }
}

// MARK: - Param editor

private struct EditableParam: Identifiable {
    let name: String
    let label: String
    let kind: String
    let unit: String
    let defaultText: String?
    let hint: String
    let initialText: String
    let initialBool: Bool

    var id: String { name }
}

private struct ParamsEditorView: View {
    let rows: [EditableParam]
    let isBusy: Bool
    let canApply: Bool
    let onApply: ([String: JSONValue]) -> Void

    @State private var drafts: [String: String]
    @State private var boolDrafts: [String: Bool]
    @State private var validationError: String?

    init(
        rows: [EditableParam],
        isBusy: Bool,
        canApply: Bool,
        onApply: @escaping ([String: JSONValue]) -> Void
    ) {
        self.rows = rows
        self.isBusy = isBusy
        self.canApply = canApply
        self.onApply = onApply
        var textDrafts: [String: String] = [:]
        var toggleDrafts: [String: Bool] = [:]
        for row in rows {
            if row.kind == "bool" {
                toggleDrafts[row.name] = row.initialBool
            } else {
                textDrafts[row.name] = row.initialText
            }
        }
        _drafts = State(initialValue: textDrafts)
        _boolDrafts = State(initialValue: toggleDrafts)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Grid(alignment: .leading, horizontalSpacing: 8, verticalSpacing: 8) {
                GridRow {
                    Text("Параметр")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text("Значение")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                ForEach(rows) { row in
                    GridRow(alignment: .firstTextBaseline) {
                        labelCell(row)
                        valueCell(row)
                    }
                }
            }
            if let validationError {
                Label(validationError, systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(.red)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Button("Применить") {
                apply()
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.small)
            .disabled(isBusy || !canApply || rows.isEmpty)
            .help(canApply ? "Передать изменённые параметры движку" : "Сначала опишите деталь в чате")
        }
    }

    @ViewBuilder
    private func labelCell(_ row: EditableParam) -> some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(row.label)
                .font(.callout)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
            Text(row.name)
                .font(.caption2.monospaced())
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .minimumScaleFactor(0.75)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .help(row.hint)
    }

    @ViewBuilder
    private func valueCell(_ row: EditableParam) -> some View {
        if row.kind == "bool" {
            HStack(spacing: 6) {
                Toggle(isOn: Binding(
                    get: { boolDrafts[row.name] ?? row.initialBool },
                    set: { newValue in
                        boolDrafts[row.name] = newValue
                        validationError = nil
                    }
                )) {
                    EmptyView()
                }
                .labelsHidden()
                .toggleStyle(.switch)
                .controlSize(.mini)
                .disabled(isBusy)
                Text((boolDrafts[row.name] ?? row.initialBool) ? "да" : "нет")
                    .font(.caption)
                    .foregroundStyle(.secondary)
            }
        } else {
            HStack(spacing: 6) {
                TextField(row.defaultText ?? "—", text: Binding(
                    get: { drafts[row.name] ?? "" },
                    set: { newValue in
                        drafts[row.name] = newValue
                        validationError = nil
                    }
                ))
                .textFieldStyle(.roundedBorder)
                .font(.callout.monospacedDigit())
                .frame(width: 92)
                .disabled(isBusy)
                .help(row.hint)
                if !row.unit.isEmpty {
                    Text(row.unit)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .frame(width: 22, alignment: .leading)
                }
            }
        }
    }

    private func apply() {
        validationError = nil
        var values: [String: JSONValue] = [:]
        var problems: [String] = []
        for row in rows {
            if row.kind == "bool" {
                if let flag = boolDrafts[row.name] {
                    values[row.name] = .bool(flag)
                }
                continue
            }
            let raw = (drafts[row.name] ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
            if raw.isEmpty { continue }
            switch Self.parseValue(raw, kind: row.kind) {
            case .success(let value):
                values[row.name] = value
            case .failure:
                problems.append("\(row.name) — «\(raw)»")
            }
        }
        if !problems.isEmpty {
            validationError = "Некорректное значение: " + problems.joined(separator: ", ")
            return
        }
        guard !values.isEmpty else {
            validationError = "Введите хотя бы одно значение."
            return
        }
        onApply(values)
    }

    private enum ParseResult {
        case success(JSONValue)
        case failure
    }

    private static func parseValue(_ raw: String, kind: String) -> ParseResult {
        let lowered = raw.lowercased()
        if kind == "bool" {
            if let flag = parseBool(lowered) { return .success(.bool(flag)) }
            return .failure
        }
        let normalized = raw.replacingOccurrences(of: ",", with: ".")
        if let number = Double(normalized), number.isFinite {
            return .success(.number(number))
        }
        if let flag = parseBool(lowered) { return .success(.bool(flag)) }
        return .failure
    }

    private static func parseBool(_ lowered: String) -> Bool? {
        switch lowered {
        case "true", "1", "да", "yes", "вкл", "on": return true
        case "false", "0", "нет", "no", "выкл", "off": return false
        default: return nil
        }
    }
}

// MARK: - Inspector pieces

private struct StatusBadge: View {
    let status: String
    let hasSession: Bool

    var body: some View {
        let look = appearance()
        HStack(spacing: 5) {
            Circle()
                .fill(look.color)
                .frame(width: 7, height: 7)
            Text(look.label)
                .font(.caption.weight(.medium))
        }
        .padding(.horizontal, 9)
        .padding(.vertical, 4)
        .background(Capsule().fill(look.color.opacity(0.14)))
        .overlay(Capsule().stroke(look.color.opacity(0.32), lineWidth: 1))
        .help("Статус: \(status.isEmpty ? "—" : status)")
    }

    private func appearance() -> (label: String, color: Color) {
        guard hasSession else { return ("Нет сессии", .gray) }
        switch status.lowercased() {
        case "asking":
            return ("Уточнение", .orange)
        case "model_ready":
            return ("Модель готова", .green)
        case "error":
            return ("Ошибка", .red)
        default:
            return (status.isEmpty ? "Неизвестно" : status, .gray)
        }
    }
}

private struct SectionHeader: View {
    let title: String

    init(_ title: String) {
        self.title = title
    }

    var body: some View {
        Text(title.uppercased())
            .font(.caption.weight(.semibold))
            .kerning(0.5)
            .foregroundStyle(.secondary)
    }
}

private struct CheckRow: View {
    let issue: CheckIssue

    private var isProblem: Bool { issue.isError || issue.isWarning }
    private var color: Color {
        if issue.isError { return .red }
        if issue.isWarning { return .orange }
        return .gray
    }
    private var icon: String {
        if issue.isError { return "xmark.octagon.fill" }
        if issue.isWarning { return "exclamationmark.triangle.fill" }
        return "info.circle.fill"
    }

    var body: some View {
        HStack(alignment: .top, spacing: 8) {
            Image(systemName: icon)
                .foregroundStyle(color)
                .padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(issue.text)
                    .font(.callout)
                    .foregroundStyle(isProblem ? color : Color.primary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
                HStack(spacing: 6) {
                    if !issue.code.isEmpty {
                        Text(issue.code)
                            .font(.caption2.monospaced())
                    }
                    if let param = issue.param, !param.isEmpty {
                        Text(param)
                            .font(.caption2.monospaced())
                    }
                }
                .foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
        }
        .padding(9)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            color.opacity(isProblem ? 0.10 : 0.05),
            in: RoundedRectangle(cornerRadius: 9, style: .continuous)
        )
    }
}

private struct MetricCard: View {
    let title: String
    let value: String

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(title)
                .font(.caption)
                .foregroundStyle(.secondary)
            Text(value)
                .font(.title3.weight(.semibold))
                .monospacedDigit()
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(10)
        .background(Color.primary.opacity(0.05), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
    }
}

private struct ArtifactPathRow: View {
    let label: String
    let path: String

    var body: some View {
        VStack(alignment: .leading, spacing: 1) {
            Text(label)
                .font(.caption2.weight(.semibold))
                .foregroundStyle(.secondary)
            Text(path)
                .font(.caption.monospaced())
                .textSelection(.enabled)
                .lineLimit(3)
                .truncationMode(.middle)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

// MARK: - Scan report card

private struct ScanReportCard: View {
    let report: ScanReport
    let caption: String?
    let onRemove: (() -> Void)?

    private var fileName: String {
        if report.file.isEmpty { return "Скан" }
        let name = URL(fileURLWithPath: report.file).lastPathComponent
        return name.isEmpty ? report.file : name
    }

    private var dimsText: String {
        report.dimsSortedMm.map(formatScanNumber).joined(separator: " × ") + " мм"
    }

    private var volumeText: String {
        if let volume = report.volumeCm3 {
            return "Объём: \(formatScanNumber(volume)) см³"
        }
        return "Объём: —"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "cube.transparent")
                    .foregroundStyle(.tint)
                    .padding(.top, 1)
                VStack(alignment: .leading, spacing: 1) {
                    Text(fileName)
                        .font(.callout.weight(.semibold))
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .help(report.file)
                    if !report.file.isEmpty {
                        Text(report.file)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                    }
                }
                Spacer(minLength: 0)
                if !report.format.isEmpty {
                    Text(report.format.uppercased())
                        .font(.caption2.weight(.semibold))
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.primary.opacity(0.08), in: Capsule())
                }
            }

            if !report.dimsSortedMm.isEmpty {
                VStack(alignment: .leading, spacing: 1) {
                    Text("Габариты")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                    Text(dimsText)
                        .font(.title3.weight(.semibold))
                        .monospacedDigit()
                        .textSelection(.enabled)
                }
            }

            HStack(alignment: .center, spacing: 10) {
                Label(volumeText, systemImage: "cube")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Spacer(minLength: 0)
                Label(
                    report.watertight ? "Герметичная сетка" : "Не замкнута",
                    systemImage: report.watertight ? "checkmark.seal.fill" : "exclamationmark.triangle.fill"
                )
                .font(.caption)
                .foregroundStyle(report.watertight ? Color.green : Color.orange)
            }

            HStack(spacing: 8) {
                Text("Единицы: \(report.unitAssumed)")
                if report.scaleApplied != 1.0 {
                    Text("масштаб ×\(formatScanNumber(report.scaleApplied))")
                }
                if report.vertices > 0 || report.faces > 0 {
                    Text("\(report.vertices) вершин · \(report.faces) граней")
                }
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            .lineLimit(1)
            .minimumScaleFactor(0.8)

            if !report.notes.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(report.notes.enumerated()), id: \.offset) { _, note in
                        HStack(alignment: .top, spacing: 5) {
                            Text("•")
                                .foregroundStyle(.secondary)
                            Text(note)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }

            if let caption {
                Text(caption)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let onRemove {
                Button("Убрать скан", action: onRemove)
                    .controlSize(.small)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(Color.primary.opacity(0.07), lineWidth: 1)
        )
    }
}

// MARK: - Photo report card

private struct PhotoReportCard: View {
    let report: PhotoReport
    let caption: String?
    let onRemove: (() -> Void)?
    let isRemoveDisabled: Bool

    private var fileName: String {
        if report.file.isEmpty { return "Фото" }
        let name = URL(fileURLWithPath: report.file).lastPathComponent
        return name.isEmpty ? report.file : name
    }

    private var dims: [Double] {
        report.object?.dimsMm ?? []
    }

    private var dimsText: String {
        guard !dims.isEmpty else { return "—" }
        return dims.map(formatScanNumber).joined(separator: " × ") + " мм"
    }

    private var referenceOK: Bool {
        guard let reference = report.reference else { return false }
        return reference.found && reference.knownMm != nil
    }

    private var referenceText: String {
        guard let reference = report.reference else { return "—" }
        let type = reference.type.isEmpty ? "—" : reference.type
        if reference.found {
            if let knownMm = reference.knownMm {
                return "\(type) · \(formatScanNumber(knownMm)) мм"
            }
            return "\(type) · номинал не указан"
        }
        return "\(type) · не найден"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "photo")
                    .foregroundStyle(.tint)
                    .padding(.top, 1)
                VStack(alignment: .leading, spacing: 1) {
                    Text(fileName)
                        .font(.callout.weight(.semibold))
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .help(report.file)
                    if !report.file.isEmpty {
                        Text(report.file)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                    }
                }
                Spacer(minLength: 0)
                if report.widthPx > 0, report.heightPx > 0 {
                    Text("\(report.widthPx) × \(report.heightPx) px")
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.primary.opacity(0.08), in: Capsule())
                }
            }

            VStack(alignment: .leading, spacing: 1) {
                Text("Габариты (оценка)")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text(dimsText)
                    .font(.title3.weight(.semibold))
                    .monospacedDigit()
                    .foregroundStyle(dims.isEmpty ? Color.secondary : Color.primary)
                    .textSelection(.enabled)
            }

            if let object = report.object, !object.found {
                Label("Деталь на фото не распознана", systemImage: "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(.orange)
            }

            VStack(alignment: .leading, spacing: 2) {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    Image(systemName: referenceOK ? "checkmark.circle.fill" : "exclamationmark.triangle.fill")
                        .font(.caption)
                        .foregroundStyle(referenceOK ? Color.green : Color.orange)
                    Text("Эталон: \(referenceText)")
                        .font(.caption)
                        .textSelection(.enabled)
                    if let sizePx = report.reference?.sizePx {
                        Text("(\(formatScanNumber(sizePx)) px)")
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                }
                Text(report.mmPerPx.map { "Масштаб: \(formatMmPerPx($0)) мм/px" } ?? "Масштаб: — (мм/px не посчитан)")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }

            if !report.notes.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(report.notes.enumerated()), id: \.offset) { _, note in
                        HStack(alignment: .top, spacing: 5) {
                            Text("•")
                                .foregroundStyle(.secondary)
                            Text(note)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }

            if let caption {
                Text(caption)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let onRemove {
                Button("Убрать фото", action: onRemove)
                    .controlSize(.small)
                    .disabled(isRemoveDisabled)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(Color.primary.opacity(0.07), lineWidth: 1)
        )
    }
}

// MARK: - Drawing report card

private struct DrawingReportCard: View {
    let report: DrawingReport
    let caption: String?
    let onRemove: (() -> Void)?
    let isRemoveDisabled: Bool

    private var fileName: String {
        if report.file.isEmpty { return "Чертёж" }
        let name = URL(fileURLWithPath: report.file).lastPathComponent
        return name.isEmpty ? report.file : name
    }

    private var pixelText: String? {
        guard let width = report.widthPx, let height = report.heightPx, width > 0, height > 0 else { return nil }
        return "\(width) × \(height) px"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: "doc.text.image")
                    .foregroundStyle(.tint)
                    .padding(.top, 1)
                VStack(alignment: .leading, spacing: 1) {
                    Text(fileName)
                        .font(.callout.weight(.semibold))
                        .lineLimit(1)
                        .truncationMode(.middle)
                        .help(report.file)
                    if !report.file.isEmpty {
                        Text(report.file)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                    }
                }
                Spacer(minLength: 0)
                if let pixelText {
                    Text(pixelText)
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Color.primary.opacity(0.08), in: Capsule())
                }
            }

            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Image(systemName: report.analyzed ? "checkmark.seal.fill" : "exclamationmark.triangle.fill")
                    .font(.caption)
                    .foregroundStyle(report.analyzed ? Color.green : Color.orange)
                Text(report.analyzed ? "Чертёж прочитан" : "Чертёж не прочитан")
                    .font(.callout.weight(.medium))
                    .foregroundStyle(report.analyzed ? Color.primary : Color.orange)
                if let backend = report.backend, !backend.isEmpty {
                    Text(backend)
                        .font(.caption2.monospaced())
                        .foregroundStyle(.secondary)
                }
            }
            if let model = report.model, !model.isEmpty {
                Text("Модель: \(model)")
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }

            if !report.summary.isEmpty {
                Text(report.summary)
                    .font(.callout)
                    .foregroundStyle(.primary)
                    .fixedSize(horizontal: false, vertical: true)
                    .textSelection(.enabled)
            }

            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Text("Шаблон:")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                Text(report.template?.isEmpty == false ? report.template! : "—")
                    .font(.caption.monospaced())
                    .foregroundStyle(report.template?.isEmpty == false ? Color.primary : Color.secondary)
                    .textSelection(.enabled)
            }

            if !report.foundDimensions.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Найденные размеры")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    ForEach(Array(report.foundDimensions.enumerated()), id: \.offset) { _, item in
                        HStack(alignment: .top, spacing: 5) {
                            Text("•")
                                .foregroundStyle(.secondary)
                            Text(item)
                                .font(.caption.monospaced())
                                .textSelection(.enabled)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }

            if !report.unclear.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Неясно")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.orange)
                    ForEach(Array(report.unclear.enumerated()), id: \.offset) { _, item in
                        HStack(alignment: .top, spacing: 5) {
                            Text("•")
                                .foregroundStyle(.orange)
                            Text(item)
                                .font(.caption)
                                .foregroundStyle(.orange)
                                .fixedSize(horizontal: false, vertical: true)
                                .textSelection(.enabled)
                        }
                    }
                }
            }

            if !report.notes.isEmpty {
                VStack(alignment: .leading, spacing: 3) {
                    Text("Примечания")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.secondary)
                    ForEach(Array(report.notes.enumerated()), id: \.offset) { _, note in
                        HStack(alignment: .top, spacing: 5) {
                            Text("•")
                                .foregroundStyle(.secondary)
                            Text(note)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                                .fixedSize(horizontal: false, vertical: true)
                        }
                    }
                }
            }

            if let caption {
                Text(caption)
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }

            if let onRemove {
                Button("Убрать чертёж", action: onRemove)
                    .controlSize(.small)
                    .disabled(isRemoveDisabled)
            }
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.045), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(Color.primary.opacity(0.07), lineWidth: 1)
        )
    }
}

// MARK: - Helpers

private func formatScanNumber(_ value: Double) -> String {
    value.formatted(.number.precision(.fractionLength(0...2)))
}

/// Габариты из found_dimensions (например, "80x60x6" → "80 × 60 × 6 мм").
private func drawingDimensionsText(_ report: DrawingReport) -> String? {
    let pattern = #"(\d+(?:[.,]\d+)?)\s*[x×х*]\s*(\d+(?:[.,]\d+)?)(?:\s*[x×х*]\s*(\d+(?:[.,]\d+)?))?"#
    guard let regex = try? NSRegularExpression(pattern: pattern, options: [.caseInsensitive]) else { return nil }
    for item in report.foundDimensions {
        let ns = item as NSString
        let fullRange = NSRange(location: 0, length: ns.length)
        guard let match = regex.firstMatch(in: item, options: [], range: fullRange) else { continue }
        var parts: [String] = []
        for index in 1...3 {
            let range = match.range(at: index)
            if range.location != NSNotFound {
                parts.append(ns.substring(with: range).replacingOccurrences(of: ",", with: "."))
            }
        }
        if parts.count >= 2 {
            return parts.joined(separator: " × ") + " мм"
        }
    }
    return nil
}

/// Короткая плашка ожидающего чертежа (и текстовый итог для unanalyzed).
private func drawingPlateSummary(_ report: DrawingReport) -> String {
    if !report.analyzed {
        if let note = report.notes.first(where: { !$0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }) {
            return "Чертёж не прочитан — \(note)"
        }
        return "Чертёж не прочитан — причина не указана"
    }
    var parts: [String] = []
    if let template = report.template, !template.isEmpty {
        parts.append(template)
    }
    if let dims = drawingDimensionsText(report) {
        parts.append(dims)
    }
    if parts.isEmpty {
        if !report.summary.isEmpty {
            return "Чертёж: \(report.summary)"
        }
        return "Чертёж прочитан"
    }
    return "Чертёж: " + parts.joined(separator: " ")
}

private func formatMmPerPx(_ value: Double) -> String {
    value.formatted(.number.precision(.fractionLength(2...4)))
}

private func photoRefLabel(_ ref: String) -> String {
    switch ref {
    case "coin10": return "coin10 — 10₽ (22 мм)"
    case "coin5": return "coin5 — 5₽ (25 мм)"
    case "coin2": return "coin2 — 2₽ (23 мм)"
    case "coin1": return "coin1 — 1₽ (20.5 мм)"
    case "card": return "card — банковская карта (85.6 мм)"
    case "a4": return "a4 — лист A4 (297 мм)"
    default: return "auto — авто"
    }
}

private func unitLabel(kind: String, name: String) -> String {
    switch kind {
    case "length_mm": return "мм"
    case "angle_deg": return "°"
    case "count": return "шт"
    case "bool": return ""
    default:
        if name.hasSuffix("_mm") { return "мм" }
        if name.hasSuffix("_deg") { return "°" }
        if name.hasSuffix("_count") { return "шт" }
        return ""
    }
}

private func boolValue(_ value: JSONValue?) -> Bool {
    if case .bool(let flag) = value ?? .null {
        return flag
    }
    return false
}

// MARK: - Settings sheet

struct SettingsSheet: View {
    @Environment(AppModel.self) private var model
    @Environment(\.dismiss) private var dismiss

    @State private var pythonPath = ""
    @State private var engineDir = ""
    @State private var sessionsDir = ""
    @State private var apiKey = ""
    @State private var llmBackend = EngineSettings.defaultLlmBackend
    @State private var photoRef = EngineSettings.defaultPhotoRef
    @State private var searchProvider = EngineSettings.defaultSearchProvider
    @State private var searchApiKey = ""
    @State private var visionModel = EngineSettings.defaultVisionModel
    @State private var didLoad = false

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 8) {
                Image(systemName: "gearshape.fill")
                    .foregroundStyle(.tint)
                Text("Настройки")
                    .font(.title3.weight(.semibold))
                Spacer()
            }
            .padding(.horizontal, 20)
            .padding(.top, 18)
            .padding(.bottom, 10)

            Divider()

            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    EnvironmentSection()
                    fieldBlock(
                        title: "Python path",
                        description: "Интерпретатор, из которого запускается «python -m revcad_engine.cli». Поддерживается ~."
                    ) {
                        TextField("~/revcad/.venv/bin/python", text: $pythonPath)
                            .textFieldStyle(.roundedBorder)
                            .font(.callout.monospaced())
                    }
                    fieldBlock(
                        title: "Engine dir",
                        description: "Рабочий каталог движка (здесь лежит пакет revcad_engine)."
                    ) {
                        TextField("~/revcad/engine", text: $engineDir)
                            .textFieldStyle(.roundedBorder)
                            .font(.callout.monospaced())
                    }
                    fieldBlock(
                        title: "Sessions dir",
                        description: "Каталог сессий; передаётся движку в REVCAD_SESSIONS_DIR."
                    ) {
                        TextField("~/Library/Application Support/RevCAD/sessions", text: $sessionsDir)
                            .textFieldStyle(.roundedBorder)
                            .font(.callout.monospaced())
                    }
                    fieldBlock(
                        title: "DeepSeek API key",
                        description: "Необязательно. Ключ хранится в UserDefaults приложения в открытом виде и передаётся только движку — через переменную окружения DEEPSEEK_API_KEY. Пустое поле — офлайн-режим интервьюера без LLM."
                    ) {
                        SecureField("sk-… (не задан)", text: $apiKey)
                            .textFieldStyle(.roundedBorder)
                            .font(.callout.monospaced())
                    }
                    fieldBlock(
                        title: "LLM-бэкенд",
                        description: "Передаётся движку в REVCAD_LLM_BACKEND. auto: ключ DeepSeek → DeepSeek, иначе установленный CLI-агент, иначе офлайн-интервьюер."
                    ) {
                        Picker("LLM-бэкенд", selection: $llmBackend) {
                            ForEach(EngineSettings.llmBackendOptions, id: \.self) { option in
                                Text(Self.backendOptionLabel(option)).tag(option)
                            }
                        }
                        .labelsHidden()
                        .pickerStyle(.menu)
                        .frame(maxWidth: 240, alignment: .leading)
                    }
                    fieldBlock(
                        title: "Эталон масштаба (фото)",
                        description: "Используется при импорте фото и передаётся движку в --photo-ref. auto ищет карту/A4 по пропорциям, иначе монету (без номинала мм не считаются). Габариты по фото — оценка ±5–10%."
                    ) {
                        Picker("Эталон масштаба", selection: $photoRef) {
                            ForEach(EngineSettings.photoRefOptions, id: \.self) { option in
                                Text(photoRefLabel(option)).tag(option)
                            }
                        }
                        .labelsHidden()
                        .pickerStyle(.menu)
                        .frame(maxWidth: 260, alignment: .leading)
                    }
                    webSearchBlock
                    fieldBlock(
                        title: "Vision-модель для чертежей",
                        description: "Модель OpenCode/CLI с поддержкой изображений (env REVCAD_VISION_MODEL); нужна для чтения чертежей."
                    ) {
                        TextField("opencode-go/gemini-4-argon", text: $visionModel)
                            .textFieldStyle(.roundedBorder)
                            .font(.callout.monospaced())
                    }
                    backendsBlock
                }
                .padding(20)
            }

            Divider()

            HStack(spacing: 10) {
                Button("По умолчанию") {
                    pythonPath = EngineSettings.defaultPythonPath
                    engineDir = EngineSettings.defaultEngineDir
                    sessionsDir = EngineSettings.defaultSessionsDir
                    apiKey = ""
                    llmBackend = EngineSettings.defaultLlmBackend
                    photoRef = EngineSettings.defaultPhotoRef
                    searchProvider = EngineSettings.defaultSearchProvider
                    searchApiKey = ""
                    visionModel = EngineSettings.defaultVisionModel
                }
                .help("Подставить пути, бэкенд, эталон, веб-поиск и vision-модель по умолчанию (ключи будут очищены)")
                Spacer()
                Button("Отмена") {
                    dismiss()
                }
                .keyboardShortcut(.cancelAction)
                Button("Сохранить") {
                    model.saveSettings(
                        EngineSettings(
                            pythonPath: pythonPath,
                            engineDir: engineDir,
                            apiKey: apiKey,
                            sessionsDir: sessionsDir,
                            llmBackend: llmBackend,
                            photoRef: photoRef,
                            searchProvider: searchProvider,
                            searchApiKey: searchApiKey,
                            visionModel: visionModel
                        )
                    )
                    dismiss()
                }
                .keyboardShortcut(.defaultAction)
                .buttonStyle(.borderedProminent)
                .disabled(
                    pythonPath.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                        || engineDir.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                )
            }
            .padding(.horizontal, 20)
            .padding(.vertical, 12)
        }
        .frame(width: 560, height: 660)
        .onAppear {
            model.loadBackends()
            model.checkEnvironment()
            guard !didLoad else { return }
            didLoad = true
            pythonPath = model.settings.pythonPath
            engineDir = model.settings.engineDir
            sessionsDir = model.settings.sessionsDir
            apiKey = model.settings.apiKey
            llmBackend = model.settings.llmBackend
            photoRef = model.settings.photoRef
            searchProvider = model.settings.searchProvider
            searchApiKey = model.settings.searchApiKey
            visionModel = model.settings.visionModel
        }
    }

    private static func searchProviderLabel(_ id: String) -> String {
        switch id {
        case "brave": return "brave — Brave Search API"
        case "tavily": return "tavily — Tavily"
        default: return "auto — авто"
        }
    }

    @ViewBuilder
    private var webSearchBlock: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Веб-поиск (research)")
                .font(.callout.weight(.semibold))
            HStack(spacing: 10) {
                Text("Провайдер")
                    .font(.callout)
                    .frame(width: 110, alignment: .leading)
                Picker("Провайдер", selection: $searchProvider) {
                    ForEach(EngineSettings.searchProviderOptions, id: \.self) { option in
                        Text(Self.searchProviderLabel(option)).tag(option)
                    }
                }
                .labelsHidden()
                .pickerStyle(.menu)
                .frame(maxWidth: 260, alignment: .leading)
            }
            HStack(spacing: 10) {
                Text("API-ключ")
                    .font(.callout)
                    .frame(width: 110, alignment: .leading)
                SecureField("Brave Search API или Tavily", text: $searchApiKey)
                    .textFieldStyle(.roundedBorder)
                    .font(.callout.monospaced())
            }
            Text("Нужен для поиска размеров в интернете (действие research). Если ключ пуст — ИИ пользуется встроенным справочником стандартов и своими знаниями, источники указывает в допущениях.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
            Text("Ключ хранится в UserDefaults приложения в открытом виде и передаётся только движку — через REVCAD_SEARCH_API_KEY; провайдер (brave/tavily) — через REVCAD_SEARCH_PROVIDER. При auto движок сам определит провайдера по ключу.")
                .font(.caption2)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(10)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.03), in: RoundedRectangle(cornerRadius: 9, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 9, style: .continuous)
                .stroke(Color.primary.opacity(0.08), lineWidth: 1)
        )
    }

    private static func backendOptionLabel(_ id: String) -> String {
        id == "auto" ? "auto (авто)" : id
    }

    @ViewBuilder
    private var backendsBlock: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text("Доступные бэкенды")
                    .font(.callout.weight(.semibold))
                Spacer()
                if model.isLoadingBackends {
                    ProgressView()
                        .controlSize(.small)
                }
                Button("Проверить") {
                    model.loadBackends()
                }
                .controlSize(.small)
                .disabled(model.isLoadingBackends)
                .help("Запросить список бэкендов у движка (команда backends)")
            }
            if model.backends.isEmpty {
                if model.isLoadingBackends {
                    Text("Проверяю доступные бэкенды…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else if let error = model.backendsError {
                    Text("Список бэкендов недоступен: \(error)")
                        .font(.caption)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                        .textSelection(.enabled)
                } else if model.backendsLoaded {
                    Text("Движок не вернул список бэкендов.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else {
                    Text("Откройте настройки, чтобы запросить статусы у движка.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            } else {
                VStack(alignment: .leading, spacing: 4) {
                    ForEach(model.backends) { backend in
                        BackendStatusRow(backend: backend, isActive: backend.id == model.backendsActive)
                    }
                }
                if let error = model.backendsError {
                    Text("Статусы могли устареть: \(error)")
                        .font(.caption)
                        .foregroundStyle(.orange)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if model.backendsLoaded && (!model.backends.isEmpty || model.backendsError == nil) {
                if let active = model.backendsActive, !active.isEmpty {
                    Text("Активный бэкенд: \(active)")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                } else if !model.backends.isEmpty {
                    Text("Активный бэкенд: не выбран — офлайн-интервьюер")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            }
            Text("✓ — бинарник/ключ найден, — — недоступен. Статусы запрашиваются у движка; смена бэкенда применяется к следующим запросам.")
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder
    private func fieldBlock<Content: View>(
        title: String,
        description: String,
        @ViewBuilder content: () -> Content
    ) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(title)
                .font(.callout.weight(.semibold))
            content()
            Text(description)
                .font(.caption)
                .foregroundStyle(.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
    }
}

private struct BackendStatusRow: View {
    let backend: BackendInfo
    let isActive: Bool

    private var helpText: String {
        var parts: [String] = []
        if !backend.description.isEmpty { parts.append(backend.description) }
        if !backend.binary.isEmpty { parts.append("Команда: \(backend.binary)") }
        parts.append("Доступен: \(backend.available ? "да" : "нет")")
        parts.append("Проверен: \(backend.verified ? "да" : "нет")")
        return parts.joined(separator: "\n")
    }

    var body: some View {
        HStack(spacing: 6) {
            Text(backend.available ? "✓" : "—")
                .font(.callout.weight(.semibold))
                .foregroundStyle(backend.available ? Color.green : Color.gray)
                .frame(width: 14, alignment: .center)
            Text(backend.id)
                .font(.callout.monospaced())
                .lineLimit(1)
            if isActive {
                Text("активен")
                    .font(.caption2.weight(.medium))
                    .padding(.horizontal, 5)
                    .padding(.vertical, 1)
                    .background(Color.accentColor.opacity(0.16), in: Capsule())
                    .foregroundStyle(.primary)
            }
            if backend.available && backend.verified {
                Image(systemName: "checkmark.seal.fill")
                    .font(.caption2)
                    .foregroundStyle(.green.opacity(0.85))
                    .help("Проверен")
            }
            Spacer(minLength: 4)
            Text(backend.title.isEmpty ? backend.binary : backend.title)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
                .truncationMode(.tail)
        }
        .help(helpText)
    }
}

// MARK: - Environment section (settings)

private struct EnvironmentSection: View {
    @Environment(AppModel.self) private var model

    private var reportErrorText: String? {
        model.envReport?.error?.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 9) {
            HStack(spacing: 8) {
                Image(systemName: "wrench.and.screwdriver.fill")
                    .foregroundStyle(.tint)
                Text("Окружение")
                    .font(.callout.weight(.semibold))
                Spacer()
                Button("Проверить окружение") {
                    model.checkEnvironment()
                }
                .controlSize(.small)
                .disabled(model.envBusy || model.envInstalling)
                .help("Запустить scripts/bootstrap.py check для Python, пакетов и инструментов")
            }

            if model.envInstalling {
                installingView
            } else if model.envBusy {
                HStack(spacing: 8) {
                    ProgressView()
                        .controlSize(.small)
                    Text("Проверяю окружение…")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            } else {
                if let error = model.envError, !error.isEmpty, error != reportErrorText {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "exclamationmark.triangle.fill")
                            .foregroundStyle(.orange)
                            .padding(.top, 1)
                        Text(error)
                            .font(.caption)
                            .foregroundStyle(.orange)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if let report = model.envReport {
                    reportView(report)
                } else if model.envError == nil {
                    Text("Нажмите «Проверить окружение», чтобы проверить Python, пакеты, движок и инструменты.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.primary.opacity(0.035), in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: 10, style: .continuous)
                .stroke(Color.primary.opacity(0.08), lineWidth: 1)
        )
    }

    private var installingView: some View {
        HStack(alignment: .center, spacing: 9) {
            ProgressView()
                .controlSize(.small)
            VStack(alignment: .leading, spacing: 2) {
                Text("Устанавливаю… это может занять несколько минут")
                    .font(.callout.weight(.medium))
                Text("Движок создаёт venv и ставит пакеты. Окно настроек лучше не закрывать.")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(9)
        .background(Color.accentColor.opacity(0.08), in: RoundedRectangle(cornerRadius: 8, style: .continuous))
    }

    @ViewBuilder
    private func reportView(_ report: DoctorReport) -> some View {
        if report.ok {
            HStack(spacing: 6) {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(.green)
                Text("Окружение готово")
                    .font(.callout.weight(.semibold))
                Spacer(minLength: 0)
            }
            .padding(.horizontal, 9)
            .padding(.vertical, 6)
            .background(Color.green.opacity(0.13), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
        }

        pythonRow(report)
        engineRow(report)

        if !report.packages.isEmpty {
            Text("Пакеты")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 150), spacing: 6, alignment: .leading)],
                alignment: .leading,
                spacing: 4
            ) {
                ForEach(report.packages) { package in
                    DoctorPackageChip(package: package)
                }
            }
        }

        if !report.tools.isEmpty {
            Text("Инструменты")
                .font(.caption.weight(.semibold))
                .foregroundStyle(.secondary)
            LazyVGrid(
                columns: [GridItem(.adaptive(minimum: 136), spacing: 6, alignment: .leading)],
                alignment: .leading,
                spacing: 3
            ) {
                ForEach(report.tools) { tool in
                    DoctorToolChip(tool: tool)
                }
            }
        }

        if !report.installed.isEmpty {
            HStack(alignment: .top, spacing: 6) {
                Image(systemName: "checkmark.circle.fill")
                    .foregroundStyle(.green)
                    .padding(.top, 1)
                Text("Установлено: \(report.installed.joined(separator: ", "))")
                    .font(.caption.weight(.medium))
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.green.opacity(0.10), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
        }

        if let error = report.error?.trimmingCharacters(in: .whitespacesAndNewlines), !error.isEmpty {
            HStack(alignment: .top, spacing: 6) {
                Image(systemName: "xmark.octagon.fill")
                    .foregroundStyle(.red)
                    .padding(.top, 1)
                Text(error)
                    .font(.caption)
                    .foregroundStyle(.red)
                    .textSelection(.enabled)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.red.opacity(0.10), in: RoundedRectangle(cornerRadius: 7, style: .continuous))
        }

        if !report.hints.isEmpty {
            VStack(alignment: .leading, spacing: 4) {
                ForEach(Array(report.hints.enumerated()), id: \.offset) { _, hint in
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "lightbulb")
                            .font(.caption2)
                            .foregroundStyle(.orange)
                            .padding(.top, 1)
                        Text(hint)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }

        if !report.actions.isEmpty {
            DisclosureGroup("Действия установщика (\(report.actions.count))") {
                VStack(alignment: .leading, spacing: 3) {
                    ForEach(Array(report.actions.enumerated()), id: \.offset) { _, action in
                        Text(action)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .textSelection(.enabled)
                            .fixedSize(horizontal: false, vertical: true)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    }
                }
                .padding(.top, 4)
            }
            .font(.caption)
        }

        if !report.ok && report.canInstall {
            Button {
                model.installEnvironment()
            } label: {
                Label("Установить недостающее", systemImage: "arrow.down.circle.fill")
                    .frame(maxWidth: .infinity)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
            .disabled(model.envBusy || model.envInstalling)
            .help("Запустить scripts/bootstrap.py install: создать venv и установить недостающие пакеты")
        }
    }

    @ViewBuilder
    private func pythonRow(_ report: DoctorReport) -> some View {
        if let python = report.python {
            let good = python.usable && python.supported && python.missing.isEmpty
            HStack(alignment: .top, spacing: 6) {
                Text(good ? "✓" : "✗")
                    .font(.callout.weight(.bold))
                    .foregroundStyle(good ? Color.green : Color.red)
                    .frame(width: 14, alignment: .center)
                VStack(alignment: .leading, spacing: 1) {
                    Text("Python \(python.version ?? "?")\(python.isVenv ? " · venv" : "")")
                        .font(.callout.weight(.medium))
                        .textSelection(.enabled)
                    if let path = python.path, !path.isEmpty {
                        Text(path)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(1)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                            .help(path)
                    }
                    if !python.usable {
                        Text("Интерпретатор не запускается")
                            .font(.caption)
                            .foregroundStyle(.red)
                    } else if !python.supported {
                        Text("Версия не поддерживается (нужен Python 3.10–3.13)")
                            .font(.caption)
                            .foregroundStyle(.red)
                    }
                    if !python.missing.isEmpty {
                        Text("Не хватает модулей: \(python.missing.joined(separator: ", "))")
                            .font(.caption)
                            .foregroundStyle(.orange)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                Spacer(minLength: 0)
            }
        } else {
            HStack(spacing: 6) {
                Text("✗")
                    .font(.callout.weight(.bold))
                    .foregroundStyle(.red)
                    .frame(width: 14, alignment: .center)
                Text("Python не найден")
                    .font(.callout.weight(.medium))
                Spacer(minLength: 0)
            }
        }
    }

    @ViewBuilder
    private func engineRow(_ report: DoctorReport) -> some View {
        if let engine = report.engine {
            let good = engine.ok && engine.package
            HStack(alignment: .top, spacing: 6) {
                Text(good ? "✓" : "✗")
                    .font(.callout.weight(.bold))
                    .foregroundStyle(good ? Color.green : Color.red)
                    .frame(width: 14, alignment: .center)
                VStack(alignment: .leading, spacing: 1) {
                    Text(good ? "Движок на месте" : "Движок не найден или неполный")
                        .font(.callout.weight(.medium))
                    if !engine.dir.isEmpty {
                        Text(engine.dir)
                            .font(.caption2.monospaced())
                            .foregroundStyle(.secondary)
                            .lineLimit(2)
                            .truncationMode(.middle)
                            .textSelection(.enabled)
                            .help(engine.dir)
                    }
                }
                Spacer(minLength: 0)
            }
        }
    }
}

private struct DoctorPackageChip: View {
    let package: DoctorPackage

    var body: some View {
        HStack(spacing: 4) {
            Text(package.ok ? "✓" : "—")
                .font(.caption.weight(.bold))
                .foregroundStyle(package.ok ? Color.green : Color.orange)
            Text(package.name)
                .font(.caption.monospaced())
                .lineLimit(1)
            if package.ok, let version = package.version, !version.isEmpty {
                Text(version)
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            Spacer(minLength: 0)
        }
        .help(package.ok ? "\(package.name) \(package.version ?? "")" : "\(package.name): не установлен")
    }
}

private struct DoctorToolChip: View {
    let tool: DoctorTool

    var body: some View {
        HStack(spacing: 4) {
            Text(tool.available ? "✓" : "—")
                .font(.caption.weight(.bold))
                .foregroundStyle(tool.available ? Color.green : Color.gray)
            Text(tool.id)
                .font(.caption.monospaced())
                .lineLimit(1)
            Spacer(minLength: 0)
        }
        .help(tool.available ? "\(tool.id): \(tool.path ?? "найден")" : "\(tool.id): не найден")
    }
}
