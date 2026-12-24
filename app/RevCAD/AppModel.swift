import AppKit
import Observation
import PDFKit
import SwiftUI
import UniformTypeIdentifiers

/// Скан, выбранный пользователем и ожидающий отправки в `new --scan`.
struct PendingScan: Equatable, Sendable {
    var path: String
    var report: ScanReport
    var unit: String = "auto"

    var fileName: String {
        let name = URL(fileURLWithPath: path).lastPathComponent
        return name.isEmpty ? path : name
    }
}

/// Фото, выбранное пользователем и ожидающее отправки в `new --photo`.
struct PendingPhoto: Equatable, Sendable {
    var path: String
    var report: PhotoReport
    var ref: String = "auto"

    var fileName: String {
        let name = URL(fileURLWithPath: path).lastPathComponent
        return name.isEmpty ? path : name
    }
}

/// Чертёж (или сконвертированная из PDF первая страница), ожидающий отправки в `new --drawing`.
struct PendingDrawing: Equatable, Sendable {
    var path: String
    var report: DrawingReport
    var isTemporary: Bool = false
    var sourceName: String?

    var fileName: String {
        if let sourceName, !sourceName.isEmpty { return sourceName }
        let name = URL(fileURLWithPath: path).lastPathComponent
        return name.isEmpty ? path : name
    }
}

enum DrawingImportError: LocalizedError {
    case pdfUnreadable
    case pdfRenderFailed

    var errorDescription: String? {
        switch self {
        case .pdfUnreadable:
            return "Не удалось открыть PDF с чертежом."
        case .pdfRenderFailed:
            return "Не удалось отрендерить первую страницу PDF в PNG."
        }
    }
}

@MainActor
@Observable
final class AppModel {
    // MARK: State

    var engineState = EngineState()
    var templates: [TemplateInfo] = []
    var isBusy = false
    var errorBanner: String?
    var inputText = ""
    var settings: EngineSettings
    var sessionID: String?
    var isSettingsPresented = false
    var exportMessage: String?
    var lastExportPath: String?

    // Скан, фото, чертёж и LLM-бэкенды
    var pendingScan: PendingScan?
    var pendingPhoto: PendingPhoto?
    var photoBusy = false
    var pendingDrawing: PendingDrawing?
    var drawingBusy = false
    var backends: [BackendInfo] = []
    var backendsActive: String?
    var backendsError: String?
    var backendsLoaded = false
    var isLoadingBackends = false

    // Окружение (scripts/bootstrap.py)
    var envReport: DoctorReport?
    var envBusy = false
    var envInstalling = false
    var envError: String?

    @ObservationIgnored private var didStart = false
    @ObservationIgnored private var backendsRequestID = 0

    init(settings: EngineSettings? = nil) {
        self.settings = settings ?? EngineSettings.load()
    }

    // MARK: Derived

    var templateInfo: TemplateInfo? {
        guard let id = engineState.template, !id.isEmpty else { return nil }
        return templates.first { $0.id == id }
    }

    var hasSession: Bool {
        !(sessionID ?? "").isEmpty
    }

    var hasArtifacts: Bool {
        engineState.artifacts != nil
    }

    var canSend: Bool {
        !inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
            && !isBusy && !photoBusy && !drawingBusy
    }

    /// Подключён ли активный ИИ-бэкенд (иначе движок работает офлайн-интервьюером).
    var isAiConnected: Bool {
        guard let active = backendsActive?.trimmingCharacters(in: .whitespacesAndNewlines) else { return false }
        return !active.isEmpty
    }

    /// Подпись статуса ИИ для бейджа в чате: «ИИ: opencode», «ИИ: DeepSeek API», «ИИ: офлайн».
    var activeBackendTitle: String {
        guard let raw = backendsActive?.trimmingCharacters(in: .whitespacesAndNewlines), !raw.isEmpty else {
            return "ИИ: офлайн"
        }
        let id = raw.lowercased()
        switch id {
        case "opencode":
            return "ИИ: opencode"
        case "deepseek":
            return "ИИ: DeepSeek API"
        case "claude":
            return "ИИ: Claude Code"
        case "codex":
            return "ИИ: Codex CLI"
        case "gemini":
            return "ИИ: Gemini CLI"
        case "copilot":
            return "ИИ: GitHub Copilot CLI"
        case "cursor", "cursor-agent":
            return "ИИ: Cursor CLI"
        default:
            if let title = backends.first(where: { $0.id.lowercased() == id })?.title,
               !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                return "ИИ: \(title)"
            }
            return "ИИ: \(raw)"
        }
    }

    private var client: EngineClient {
        EngineClient(settings: settings)
    }

    // MARK: Lifecycle

    /// Вызывается один раз при появлении окна.
    func start() {
        guard !didStart else { return }
        didStart = true
        refreshTemplates()
        loadBackends()
        // Тихая фоновая проверка окружения: ошибки идут только в envError, не в баннер.
        checkEnvironment()
    }

    // MARK: Environment

    /// Проверка окружения через `scripts/bootstrap.py check` (ошибки — в envError, не в баннер).
    func checkEnvironment() {
        guard !envBusy, !envInstalling else { return }
        envBusy = true
        envError = nil
        let client = self.client
        Task { [weak self] in
            guard let self else { return }
            defer { self.envBusy = false }
            do {
                self.envReport = try await client.doctor()
            } catch {
                self.envError = Self.describe(error)
            }
        }
    }

    /// Автоустановка недостающего через `scripts/bootstrap.py install`.
    func installEnvironment() {
        guard !envInstalling, !envBusy else { return }
        envInstalling = true
        envError = nil
        let client = self.client
        Task { [weak self] in
            guard let self else { return }
            defer { self.envInstalling = false }
            do {
                let report = try await client.installDeps()
                self.envReport = report
                if let reportError = report.error?.trimmingCharacters(in: .whitespacesAndNewlines), !reportError.isEmpty {
                    self.envError = reportError
                } else {
                    self.envError = nil
                }
                if report.ok {
                    self.errorBanner = nil
                    self.refreshTemplates()
                }
            } catch {
                self.envInstalling = false
                self.envError = Self.describe(error)
            }
        }
    }

    /// Кнопка «Проверить окружение» из баннера ошибки: открывает настройки и запускает проверку.
    func openEnvironmentCheck() {
        isSettingsPresented = true
        checkEnvironment()
    }

    // MARK: Actions

    /// Отправляет текст из поля ввода: без сессии — `new`, с сессией — `reply`.
    func send() {
        let text = inputText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty, !isBusy, !photoBusy, !drawingBusy else { return }

        inputText = ""
        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        let currentSession = sessionID
        let hasActiveSession = !(currentSession ?? "").isEmpty
        let scanForNew = hasActiveSession ? nil : pendingScan
        let photoForNew = hasActiveSession ? nil : pendingPhoto
        let drawingForNew = hasActiveSession ? nil : pendingDrawing
        isBusy = true

        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let state: EngineState
                if hasActiveSession, let currentSession {
                    state = try await client.reply(sessionID: currentSession, text: text)
                } else if scanForNew != nil || photoForNew != nil || drawingForNew != nil {
                    state = try await client.newSession(
                        text: text,
                        scanPath: scanForNew?.path,
                        scanUnit: scanForNew?.unit ?? "auto",
                        photoPath: photoForNew?.path,
                        photoRef: photoForNew?.ref ?? "auto",
                        drawingPath: drawingForNew?.path
                    )
                } else {
                    state = try await client.newSession(text: text)
                }
                self.apply(state)
                if scanForNew != nil {
                    self.pendingScan = nil
                }
                if photoForNew != nil {
                    self.pendingPhoto = nil
                }
                if let drawingForNew {
                    if drawingForNew.isTemporary {
                        try? FileManager.default.removeItem(atPath: drawingForNew.path)
                    }
                    self.pendingDrawing = nil
                }
            } catch {
                if self.inputText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                    self.inputText = text
                }
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func refreshTemplates() {
        guard !isBusy else { return }
        let client = self.client
        isBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let response = try await client.templates()
                self.templates = response.templates
                self.errorBanner = nil
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func setParams(_ params: [String: JSONValue]) {
        guard let sessionID, !sessionID.isEmpty else {
            errorBanner = "Сессия ещё не создана — сначала опишите деталь в чате."
            return
        }
        guard !isBusy else { return }
        guard !params.isEmpty else {
            errorBanner = "Нет значений для применения."
            return
        }

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        isBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let state = try await client.setParams(sessionID: sessionID, params: params)
                self.apply(state)
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    /// Экспорт STEP/STL через `export`; путь выбирается в NSSavePanel.
    func export(format: String) {
        guard let sessionID, !sessionID.isEmpty else {
            errorBanner = "Сессия ещё не создана — экспортировать нечего."
            return
        }
        guard !isBusy else { return }
        guard hasArtifacts else {
            errorBanner = "Модель ещё не собрана — экспорт станет доступен после сборки."
            return
        }

        let ext = format.lowercased()
        let panel = NSSavePanel()
        panel.title = "Экспорт \(ext.uppercased())"
        panel.message = "Куда сохранить файл \(ext.uppercased())?"
        panel.prompt = "Экспортировать"
        panel.nameFieldStringValue = "part.\(ext)"
        panel.canCreateDirectories = true
        panel.isExtensionHidden = false
        panel.allowsOtherFileTypes = false

        guard panel.runModal() == .OK, var url = panel.url else { return }
        if url.pathExtension.lowercased() != ext {
            url.appendPathExtension(ext)
        }

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        isBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let response = try await client.export(sessionID: sessionID, format: ext, out: url.path)
                let savedPath = response.path.isEmpty ? url.path : response.path
                self.lastExportPath = savedPath
                if let bytes = response.bytes {
                    self.exportMessage = "Сохранено: \(savedPath) (\(bytes) байт)"
                } else {
                    self.exportMessage = "Сохранено: \(savedPath)"
                }
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func newSession() {
        guard !isBusy, !photoBusy, !drawingBusy else { return }
        engineState = EngineState()
        sessionID = nil
        inputText = ""
        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil
        pendingPhoto = nil
        // pendingScan и pendingDrawing сохраняем до первого сообщения нового диалога (как scan).
    }

    /// «Очистить чат»: `clear --session-id` — переписка очищается, деталь (params/модель) сохраняется.
    /// sessionID не меняем, pendingScan/pendingPhoto/pendingDrawing не трогаем.
    func clearChat() {
        guard !isBusy, !photoBusy, !drawingBusy else { return }
        guard let sid = sessionID, !sid.isEmpty else { return }

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        isBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let state = try await client.clearSession(sessionID: sid)
                self.engineState = state
                if let stateError = state.error?.trimmingCharacters(in: .whitespacesAndNewlines), !stateError.isEmpty {
                    self.errorBanner = stateError
                }
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    /// Импорт скана (STL, OBJ, PLY, GLB, GLTF, USDZ): `scan`, результат — в pendingScan.
    func importScan() {
        guard !isBusy, !drawingBusy else { return }

        let panel = NSOpenPanel()
        panel.title = "Импорт скана"
        panel.message = "Выберите файл скана (STL, OBJ, PLY, GLB, GLTF, USDZ). Скан приложится к первому сообщению нового диалога."
        panel.prompt = "Импортировать"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowsOtherFileTypes = false
        let extensions = ["stl", "obj", "ply", "glb", "gltf", "usdz"]
        let types = extensions.compactMap { UTType(filenameExtension: $0) }
        if !types.isEmpty {
            panel.allowedContentTypes = types
        }
        if let lastDirectory = UserDefaults.standard.string(forKey: "lastScanDirectory"), !lastDirectory.isEmpty {
            panel.directoryURL = URL(fileURLWithPath: (lastDirectory as NSString).expandingTildeInPath, isDirectory: true)
        }

        guard panel.runModal() == .OK, let url = panel.url else { return }
        UserDefaults.standard.set(url.deletingLastPathComponent().path, forKey: "lastScanDirectory")

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        isBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.isBusy = false }
            do {
                let report = try await client.scan(file: url.path, unit: "auto")
                self.pendingScan = PendingScan(path: url.path, report: report, unit: "auto")
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func clearPendingScan() {
        pendingScan = nil
    }

    /// Импорт фото детали с эталоном масштаба: `photo`, результат — в pendingPhoto.
    func importPhoto() {
        guard !photoBusy, !drawingBusy else { return }
        guard !hasSession else {
            errorBanner = "Фото прикладывается только к первому сообщению нового диалога — нажмите «Новый диалог»."
            return
        }

        let panel = NSOpenPanel()
        panel.title = "Импорт фото"
        let ref = EngineSettings.normalizedPhotoRef(settings.photoRef)
        panel.message = "Выберите фото детали с эталоном масштаба (эталон: \(photoRefLabelForMessage(ref))). Фото приложится к первому сообщению нового диалога."
        panel.prompt = "Импортировать"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowsOtherFileTypes = false
        var types: [UTType] = [.image]
        for ext in ["jpg", "jpeg", "png", "heic", "webp", "tiff"] {
            if let type = UTType(filenameExtension: ext), !types.contains(type) {
                types.append(type)
            }
        }
        panel.allowedContentTypes = types
        if let lastDirectory = UserDefaults.standard.string(forKey: "lastPhotoDirectory"), !lastDirectory.isEmpty {
            panel.directoryURL = URL(fileURLWithPath: (lastDirectory as NSString).expandingTildeInPath, isDirectory: true)
        }

        guard panel.runModal() == .OK, let url = panel.url else { return }
        UserDefaults.standard.set(url.deletingLastPathComponent().path, forKey: "lastPhotoDirectory")

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        photoBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.photoBusy = false }
            do {
                let report = try await client.photo(file: url.path, ref: ref)
                self.pendingPhoto = PendingPhoto(path: url.path, report: report, ref: ref)
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func clearPendingPhoto() {
        pendingPhoto = nil
    }

    /// Импорт чертежа (PNG/JPG/HEIC/WEBP/TIFF/BMP/PDF): PDF рендерится в PNG (первая страница),
    /// затем `drawing --file [--model]`; результат — в pendingDrawing (даже если analyzed=false).
    func importDrawing() {
        guard !drawingBusy else { return }
        guard !hasSession else {
            errorBanner = "Чертёж прикладывается только к первому сообщению нового диалога — нажмите «Новый диалог»."
            return
        }
        guard !isBusy, !photoBusy else { return }

        let panel = NSOpenPanel()
        panel.title = "Импорт чертежа"
        panel.message = "Выберите чертёж (PNG, JPG, HEIC, WEBP, TIFF, BMP, PDF). ИИ прочитает размеры; чертёж приложится к первому сообщению нового диалога."
        panel.prompt = "Импортировать"
        panel.canChooseFiles = true
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        panel.allowsOtherFileTypes = false
        var types: [UTType] = [.image, .pdf]
        for ext in ["png", "jpg", "jpeg", "heic", "webp", "tiff", "tif", "bmp", "pdf"] {
            if let type = UTType(filenameExtension: ext), !types.contains(type) {
                types.append(type)
            }
        }
        panel.allowedContentTypes = types
        if let lastDirectory = UserDefaults.standard.string(forKey: "lastDrawingDirectory"), !lastDirectory.isEmpty {
            panel.directoryURL = URL(fileURLWithPath: (lastDirectory as NSString).expandingTildeInPath, isDirectory: true)
        }

        guard panel.runModal() == .OK, let url = panel.url else { return }
        UserDefaults.standard.set(url.deletingLastPathComponent().path, forKey: "lastDrawingDirectory")

        errorBanner = nil
        exportMessage = nil
        lastExportPath = nil

        let client = self.client
        let sourceName = url.lastPathComponent
        drawingBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.drawingBusy = false }
            var workingURL = url
            var createdTemporary = false
            do {
                if url.pathExtension.lowercased() == "pdf" {
                    workingURL = try Self.renderPDFFirstPageToPNG(url)
                    createdTemporary = true
                }
                do {
                    let report = try await client.drawing(file: workingURL.path)
                    if let old = self.pendingDrawing, old.isTemporary {
                        try? FileManager.default.removeItem(atPath: old.path)
                    }
                    self.pendingDrawing = PendingDrawing(
                        path: workingURL.path,
                        report: report,
                        isTemporary: createdTemporary,
                        sourceName: sourceName
                    )
                } catch {
                    if createdTemporary {
                        try? FileManager.default.removeItem(at: workingURL)
                    }
                    throw error
                }
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    func clearPendingDrawing() {
        if let pending = pendingDrawing, pending.isTemporary {
            try? FileManager.default.removeItem(atPath: pending.path)
        }
        pendingDrawing = nil
    }

    /// PDFKit: первая страница PDF → PNG во временном каталоге (для vision-анализа и `--drawing`).
    private static func renderPDFFirstPageToPNG(_ url: URL) throws -> URL {
        guard let document = PDFDocument(url: url), let page = document.page(at: 0) else {
            throw DrawingImportError.pdfUnreadable
        }
        let bounds = page.bounds(for: .mediaBox)
        let scale: CGFloat = 2.5
        let width = bounds.width > 1 ? bounds.width * scale : 1654
        let height = bounds.height > 1 ? bounds.height * scale : 2339
        let targetSize = NSSize(width: max(width, 1), height: max(height, 1))
        let image = page.thumbnail(of: targetSize, for: .mediaBox)
        guard let tiff = image.tiffRepresentation,
              let bitmap = NSBitmapImageRep(data: tiff),
              let png = bitmap.representation(using: .png, properties: [:]) else {
            throw DrawingImportError.pdfRenderFailed
        }
        let outURL = FileManager.default.temporaryDirectory
            .appendingPathComponent("revcad-drawing-\(UUID().uuidString).png")
        try png.write(to: outURL, options: .atomic)
        return outURL
    }

    /// Смена эталона масштаба: сохраняет настройку и пересчитывает pendingPhoto, если он есть.
    func changePhotoRef(_ ref: String) {
        let normalized = EngineSettings.normalizedPhotoRef(ref)
        guard normalized != settings.photoRef else { return }
        settings.photoRef = normalized
        settings.save()
        if pendingPhoto != nil {
            recheckPendingPhoto()
        }
    }

    /// Повторный `photo` для pendingPhoto с актуальным эталоном из настроек.
    func recheckPendingPhoto() {
        guard let pending = pendingPhoto, !photoBusy else { return }
        let ref = EngineSettings.normalizedPhotoRef(settings.photoRef)
        let client = self.client
        errorBanner = nil
        photoBusy = true
        Task { [weak self] in
            guard let self else { return }
            defer { self.photoBusy = false }
            do {
                let report = try await client.photo(file: pending.path, ref: ref)
                guard self.pendingPhoto?.path == pending.path else { return }
                self.pendingPhoto = PendingPhoto(path: pending.path, report: report, ref: ref)
            } catch {
                self.errorBanner = Self.describe(error)
            }
        }
    }

    private func photoRefLabelForMessage(_ ref: String) -> String {
        switch ref {
        case "coin10": return "coin10 — 10₽ (22 мм)"
        case "coin5": return "coin5 — 5₽ (25 мм)"
        case "coin2": return "coin2 — 2₽ (23 мм)"
        case "coin1": return "coin1 — 1₽ (20.5 мм)"
        case "card": return "card — банковская карта (85.6 мм)"
        case "a4": return "a4 — лист A4 (297 мм)"
        default: return "auto — автоматически"
        }
    }

    /// Загружает список LLM-бэкендов (при старте, открытии/сохранении настроек).
    /// Ошибки — в backendsError, без общего баннера; устаревшие ответы игнорируются.
    func loadBackends() {
        backendsRequestID += 1
        let requestID = backendsRequestID
        isLoadingBackends = true
        backendsError = nil
        let client = self.client
        Task { [weak self] in
            guard let self else { return }
            defer {
                if self.backendsRequestID == requestID {
                    self.isLoadingBackends = false
                }
            }
            do {
                let response = try await client.backends()
                guard self.backendsRequestID == requestID else { return }
                self.backends = response.backends
                self.backendsActive = response.active
                self.backendsLoaded = true
                self.backendsError = nil
            } catch {
                guard self.backendsRequestID == requestID else { return }
                self.backendsLoaded = true
                self.backendsError = Self.describe(error)
            }
        }
    }

    func saveSettings(_ newSettings: EngineSettings) {
        func normalized(_ value: String, fallback: String) -> String {
            let trimmed = value.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? fallback : trimmed
        }
        let oldPhotoRef = settings.photoRef
        let normalizedSettings = EngineSettings(
            pythonPath: normalized(newSettings.pythonPath, fallback: EngineSettings.defaultPythonPath),
            engineDir: normalized(newSettings.engineDir, fallback: EngineSettings.defaultEngineDir),
            apiKey: newSettings.apiKey.trimmingCharacters(in: .whitespacesAndNewlines),
            sessionsDir: normalized(newSettings.sessionsDir, fallback: EngineSettings.defaultSessionsDir),
            llmBackend: EngineSettings.normalizedLlmBackend(newSettings.llmBackend),
            photoRef: EngineSettings.normalizedPhotoRef(newSettings.photoRef),
            searchProvider: EngineSettings.normalizedSearchProvider(newSettings.searchProvider),
            searchApiKey: newSettings.searchApiKey.trimmingCharacters(in: .whitespacesAndNewlines),
            visionModel: newSettings.visionModel.trimmingCharacters(in: .whitespacesAndNewlines)
        )
        settings = normalizedSettings
        normalizedSettings.save()
        errorBanner = nil
        refreshTemplates()
        backendsLoaded = false
        loadBackends()
        checkEnvironment()
        if normalizedSettings.photoRef != oldPhotoRef, pendingPhoto != nil {
            recheckPendingPhoto()
        }
    }

    func revealInFinder(_ path: String) {
        let expanded = EngineSettings.expand(path)
        guard !expanded.isEmpty else { return }
        let fileManager = FileManager.default
        let url = URL(fileURLWithPath: expanded)
        if fileManager.fileExists(atPath: expanded) {
            NSWorkspace.shared.activateFileViewerSelecting([url])
            return
        }
        let parent = url.deletingLastPathComponent()
        var isDirectory: ObjCBool = false
        if fileManager.fileExists(atPath: parent.path, isDirectory: &isDirectory), isDirectory.boolValue {
            NSWorkspace.shared.open(parent)
        } else {
            errorBanner = "Путь не найден: \(expanded)"
        }
    }

    // MARK: Private

    private func apply(_ state: EngineState) {
        engineState = state
        if !state.sessionID.isEmpty {
            sessionID = state.sessionID
        }
        if let stateError = state.error?.trimmingCharacters(in: .whitespacesAndNewlines), !stateError.isEmpty {
            errorBanner = stateError
        }
    }

    private static func describe(_ error: Error) -> String {
        if let localized = error as? LocalizedError,
           let description = localized.errorDescription,
           !description.isEmpty {
            return description
        }
        return error.localizedDescription
    }
}
