import Darwin
import Foundation

// MARK: - Settings (UserDefaults)

struct EngineSettings: Sendable, Equatable {
    var pythonPath: String
    var engineDir: String
    var apiKey: String
    var sessionsDir: String
    var llmBackend: String
    var photoRef: String
    var searchProvider: String
    var searchApiKey: String
    var visionModel: String

    static let defaultPythonPath = "~/revcad/.venv/bin/python"
    static let defaultEngineDir = "~/revcad/engine"
    static let defaultSessionsDir = "~/Library/Application Support/RevCAD/sessions"
    static let defaultLlmBackend = "auto"
    static let defaultPhotoRef = "auto"
    static let defaultSearchProvider = "auto"
    static let defaultVisionModel = "opencode-go/gemini-4-argon"

    static let llmBackendOptions = [
        "auto", "opencode", "claude", "codex", "gemini",
        "copilot", "cursor", "deepseek", "none",
    ]

    static let photoRefOptions = ["auto", "coin10", "coin5", "coin2", "coin1", "card", "a4"]
    static let searchProviderOptions = ["auto", "brave", "tavily"]

    static let pythonKey = "enginePython"
    static let engineDirKey = "engineDir"
    static let apiKeyKey = "apiKey"
    static let sessionsDirKey = "sessionsDir"
    static let llmBackendKey = "llmBackend"
    static let photoRefKey = "photoRef"
    static let searchProviderKey = "searchProvider"
    static let searchApiKeyKey = "searchApiKey"
    static let visionModelKey = "visionModel"

    static func normalizedLlmBackend(_ raw: String) -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return llmBackendOptions.contains(value) ? value : defaultLlmBackend
    }

    static func normalizedPhotoRef(_ raw: String) -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return photoRefOptions.contains(value) ? value : defaultPhotoRef
    }

    static func normalizedSearchProvider(_ raw: String) -> String {
        let value = raw.trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
        return searchProviderOptions.contains(value) ? value : defaultSearchProvider
    }

    static func load(from defaults: UserDefaults = .standard) -> EngineSettings {
        func stored(_ key: String, fallback: String) -> String {
            guard let raw = defaults.string(forKey: key) else { return fallback }
            let trimmed = raw.trimmingCharacters(in: .whitespacesAndNewlines)
            return trimmed.isEmpty ? fallback : raw
        }
        let backend = defaults.string(forKey: llmBackendKey) ?? defaultLlmBackend
        let photoRef = defaults.string(forKey: photoRefKey) ?? defaultPhotoRef
        let searchProvider = defaults.string(forKey: searchProviderKey) ?? defaultSearchProvider
        let visionModel = defaults.string(forKey: visionModelKey) ?? defaultVisionModel
        return EngineSettings(
            pythonPath: stored(pythonKey, fallback: defaultPythonPath),
            engineDir: stored(engineDirKey, fallback: defaultEngineDir),
            apiKey: defaults.string(forKey: apiKeyKey) ?? "",
            sessionsDir: stored(sessionsDirKey, fallback: defaultSessionsDir),
            llmBackend: normalizedLlmBackend(backend),
            photoRef: normalizedPhotoRef(photoRef),
            searchProvider: normalizedSearchProvider(searchProvider),
            searchApiKey: defaults.string(forKey: searchApiKeyKey) ?? "",
            visionModel: visionModel
        )
    }

    func save(to defaults: UserDefaults = .standard) {
        defaults.set(pythonPath, forKey: Self.pythonKey)
        defaults.set(engineDir, forKey: Self.engineDirKey)
        defaults.set(apiKey, forKey: Self.apiKeyKey)
        defaults.set(sessionsDir, forKey: Self.sessionsDirKey)
        defaults.set(EngineSettings.normalizedLlmBackend(llmBackend), forKey: Self.llmBackendKey)
        defaults.set(EngineSettings.normalizedPhotoRef(photoRef), forKey: Self.photoRefKey)
        defaults.set(EngineSettings.normalizedSearchProvider(searchProvider), forKey: Self.searchProviderKey)
        defaults.set(searchApiKey, forKey: Self.searchApiKeyKey)
        defaults.set(visionModel, forKey: Self.visionModelKey)
    }

    /// Раскрывает ~ в абсолютный путь.
    static func expand(_ path: String) -> String {
        let trimmed = path.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }
        return (trimmed as NSString).expandingTildeInPath
    }
}

// MARK: - Errors

enum EngineError: LocalizedError, Sendable {
    case pythonNotFound(String)
    case engineDirNotFound(String)
    case launchFailed(String)
    case timeout(TimeInterval)
    case processFailed(exitCode: Int32, detail: String)
    case engineError(String)
    case invalidResponse(String)
    case bootstrapNotFound(String)

    var errorDescription: String? {
        switch self {
        case .pythonNotFound(let path):
            return "Python не найден: \(path). Укажите интерпретатор в настройках (шестерёнка → «Python path»)."
        case .engineDirNotFound(let path):
            return "Каталог движка не найден: \(path). Проверьте путь в настройках (шестерёнка → «Engine dir»)."
        case .launchFailed(let detail):
            return "Не удалось запустить движок: \(detail)"
        case .timeout(let seconds):
            return "Движок не ответил за \(Int(seconds)) с. Проверьте подключение и ключи (DeepSeek, веб-поиск) или попробуйте ещё раз."
        case .processFailed(let exitCode, let detail):
            return "Движок завершился с кодом \(exitCode): \(detail)"
        case .engineError(let message):
            return message
        case .invalidResponse(let detail):
            return "Некорректный ответ движка: \(detail)"
        case .bootstrapNotFound(let engineDir):
            return "bootstrap.py не найден в \(engineDir)/scripts — проверьте путь к движку (шестерёнка → «Engine dir»)."
        }
    }
}

// MARK: - Client

/// Обёртка над CLI движка: `<python> -m revcad_engine.cli <command> [opts]`, cwd = engineDir.
struct EngineClient: Sendable {
    let settings: EngineSettings

    init(settings: EngineSettings) {
        self.settings = settings
    }

    // MARK: Commands

    func templates() async throws -> TemplatesResponse {
        let raw = try await run(["templates"])
        return try decode(TemplatesResponse.self, from: raw)
    }

    func newSession(
        text: String,
        scanPath: String? = nil,
        scanUnit: String = "auto",
        photoPath: String? = nil,
        photoRef: String? = nil,
        drawingPath: String? = nil
    ) async throws -> EngineState {
        var arguments = ["new", "--text", text]
        if let scanPath, !scanPath.isEmpty {
            arguments += ["--scan", scanPath, "--scan-unit", scanUnit]
        }
        if let photoPath, !photoPath.isEmpty {
            arguments += ["--photo", photoPath]
            let ref = (photoRef?.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty == false ? photoRef! : "auto")
            arguments += ["--photo-ref", ref]
        }
        if let drawingPath, !drawingPath.isEmpty {
            arguments += ["--drawing", drawingPath]
        }
        let raw = try await run(arguments)
        return try decode(EngineState.self, from: raw)
    }

    func scan(file: String, unit: String = "auto") async throws -> ScanReport {
        let raw = try await run(["scan", "--file", file, "--unit", unit])
        let envelope = try decode(ScanEnvelope.self, from: raw)
        guard let report = envelope.scan else {
            throw EngineError.invalidResponse("в ответе scan нет поля «scan».")
        }
        return report
    }

    func backends() async throws -> BackendsResponse {
        let raw = try await run(["backends"])
        return try decode(BackendsResponse.self, from: raw)
    }

    /// `scripts/bootstrap.py check --json` — отчёт о Python, пакетах, движке и инструментах.
    func doctor() async throws -> DoctorReport {
        try await runBootstrap(action: "check", timeout: 120)
    }

    /// `scripts/bootstrap.py install --json` — автоустановка недостающего (до 15 минут).
    func installDeps() async throws -> DoctorReport {
        try await runBootstrap(action: "install", timeout: 1200)
    }

    func photo(file: String, ref: String = "auto") async throws -> PhotoReport {
        let raw = try await run(["photo", "--file", file, "--ref", ref])
        let envelope = try decode(PhotoEnvelope.self, from: raw)
        guard let report = envelope.photo else {
            throw EngineError.invalidResponse("в ответе photo нет поля «photo».")
        }
        return report
    }

    /// Анализ чертежа vision-моделью: `drawing --file PATH [--model M]`.
    func drawing(file: String, model: String? = nil) async throws -> DrawingReport {
        var arguments = ["drawing", "--file", file]
        let requestedModel = (model ?? settings.visionModel).trimmingCharacters(in: .whitespacesAndNewlines)
        if !requestedModel.isEmpty {
            arguments += ["--model", requestedModel]
        }
        let raw = try await run(arguments)
        let envelope = try decode(DrawingEnvelope.self, from: raw)
        guard let report = envelope.drawing else {
            throw EngineError.invalidResponse("в ответе drawing нет поля «drawing».")
        }
        return report
    }

    func reply(sessionID: String, text: String) async throws -> EngineState {
        let raw = try await run(["reply", "--session-id", sessionID, "--text", text])
        return try decode(EngineState.self, from: raw)
    }

    func get(sessionID: String) async throws -> EngineState {
        let raw = try await run(["get", "--session-id", sessionID])
        return try decode(EngineState.self, from: raw)
    }

    /// Очищает переписку сессии, сохраняя собранную деталь (template/params/artifacts/…).
    func clearSession(sessionID: String) async throws -> EngineState {
        let raw = try await run(["clear", "--session-id", sessionID])
        return try decode(EngineState.self, from: raw)
    }

    func setParams(sessionID: String, params: [String: JSONValue]) async throws -> EngineState {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        let data = try encoder.encode(params)
        guard let json = String(data: data, encoding: .utf8) else {
            throw EngineError.launchFailed("Не удалось сериализовать параметры в JSON.")
        }
        let raw = try await run(["set-params", "--session-id", sessionID, "--params", json])
        return try decode(EngineState.self, from: raw)
    }

    func export(sessionID: String, format: String, out: String) async throws -> ExportResponse {
        let raw = try await run(["export", "--session-id", sessionID, "--format", format, "--out", out])
        return try decode(ExportResponse.self, from: raw)
    }

    // MARK: Run

    private struct RawResponse: Sendable {
        let stdout: Data
        let stderr: String
    }

    private struct ScanEnvelope: Decodable {
        let scan: ScanReport?
    }

    private struct PhotoEnvelope: Decodable {
        let photo: PhotoReport?
    }

    private struct DrawingEnvelope: Decodable {
        let drawing: DrawingReport?
    }

    private struct ProcessOutput: Sendable {
        let stdout: Data
        let stderr: Data
        let exitCode: Int32
    }

    private func makeEnvironment() -> [String: String] {
        var environment = ProcessInfo.processInfo.environment
        // У GUI-приложений PATH минимальный — добавляем каталоги CLI-агентов и Homebrew впереди.
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let existingPath = environment["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin"
        let prefixedPaths = [
            "\(home)/.opencode/bin",
            "\(home)/.local/bin",
            "/opt/homebrew/bin",
            "/usr/local/bin",
        ]
        environment["PATH"] = (prefixedPaths + [existingPath]).joined(separator: ":")
        let apiKey = settings.apiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        if apiKey.isEmpty {
            environment.removeValue(forKey: "DEEPSEEK_API_KEY")
        } else {
            environment["DEEPSEEK_API_KEY"] = apiKey
        }
        environment["REVCAD_SESSIONS_DIR"] = EngineSettings.expand(settings.sessionsDir)
        let llmBackend = settings.llmBackend.trimmingCharacters(in: .whitespacesAndNewlines)
        if !llmBackend.isEmpty {
            environment["REVCAD_LLM_BACKEND"] = llmBackend
        }
        let searchProvider = EngineSettings.normalizedSearchProvider(settings.searchProvider)
        if searchProvider.isEmpty || searchProvider == "auto" {
            environment.removeValue(forKey: "REVCAD_SEARCH_PROVIDER")
        } else {
            environment["REVCAD_SEARCH_PROVIDER"] = searchProvider
        }
        let searchApiKey = settings.searchApiKey.trimmingCharacters(in: .whitespacesAndNewlines)
        if searchApiKey.isEmpty {
            environment.removeValue(forKey: "REVCAD_SEARCH_API_KEY")
        } else {
            environment["REVCAD_SEARCH_API_KEY"] = searchApiKey
        }
        let visionModel = settings.visionModel.trimmingCharacters(in: .whitespacesAndNewlines)
        if visionModel.isEmpty {
            environment.removeValue(forKey: "REVCAD_VISION_MODEL")
        } else {
            environment["REVCAD_VISION_MODEL"] = visionModel
        }
        environment["PYTHONIOENCODING"] = "utf-8"
        environment["PYTHONUNBUFFERED"] = "1"
        return environment
    }

    /// Таймаут команд движка по умолчанию — 240 с: `new`/`reply` включают LLM и до 2 раундов research.
    private func run(_ arguments: [String], timeout: TimeInterval = 240) async throws -> RawResponse {
        let environment = makeEnvironment()
        let python = settings.pythonPath
        let engineDir = settings.engineDir
        let cliArguments = ["-m", "revcad_engine.cli"] + arguments

        let output = try await Task.detached(priority: .userInitiated) {
            try Self.executeProcess(
                executablePath: python,
                arguments: cliArguments,
                engineDir: engineDir,
                environment: environment,
                timeout: timeout
            )
        }.value

        return try Self.finalize(output: output, throwOnErrorField: true)
    }

    private func runBootstrap(action: String, timeout: TimeInterval) async throws -> DoctorReport {
        let engineDir = settings.engineDir
        let expandedEngineDir = EngineSettings.expand(engineDir)
        let scriptPath = URL(fileURLWithPath: expandedEngineDir, isDirectory: true)
            .appendingPathComponent("scripts")
            .appendingPathComponent("bootstrap.py")
            .path
        guard !expandedEngineDir.isEmpty, FileManager.default.fileExists(atPath: scriptPath) else {
            throw EngineError.bootstrapNotFound(expandedEngineDir.isEmpty ? engineDir : expandedEngineDir)
        }
        let environment = makeEnvironment()
        let pythonArg = EngineSettings.expand(settings.pythonPath)
        let bootstrapArguments = [
            "python3", scriptPath, action, "--json",
            "--engine-dir", expandedEngineDir,
            "--python", pythonArg,
        ]

        let output = try await Task.detached(priority: .userInitiated) {
            try Self.executeProcess(
                executablePath: "/usr/bin/env",
                arguments: bootstrapArguments,
                engineDir: engineDir,
                environment: environment,
                timeout: timeout
            )
        }.value

        // bootstrap.py кладёт подробности (включая error) в сам отчёт — не превращаем его в исключение.
        let raw = try Self.finalize(output: output, throwOnErrorField: false)
        return try decode(DoctorReport.self, from: raw)
    }

    private static func finalize(output: ProcessOutput, throwOnErrorField: Bool) throws -> RawResponse {
        // Ошибка по контракту приходит в поле "error" (обычно с кодом выхода 0).
        if throwOnErrorField,
           let object = (try? JSONSerialization.jsonObject(with: output.stdout)) as? [String: Any],
           let engineMessage = object["error"] as? String,
           !engineMessage.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
            throw EngineError.engineError(engineMessage)
        }
        if output.exitCode != 0 {
            let detail = Self.excerpt(output.stderr.isEmpty ? output.stdout : output.stderr)
            throw EngineError.processFailed(exitCode: output.exitCode, detail: detail)
        }
        if output.stdout.isEmpty {
            throw EngineError.invalidResponse("движок ничего не вывел в stdout. stderr: \(Self.excerpt(output.stderr))")
        }
        return RawResponse(stdout: output.stdout, stderr: Self.excerpt(output.stderr))
    }

    // MARK: Process

    private static func resolveExecutable(_ pythonPath: String, environment: [String: String]) -> String? {
        let expanded = EngineSettings.expand(pythonPath)
        guard !expanded.isEmpty else { return nil }
        if expanded.contains("/") {
            return FileManager.default.isExecutableFile(atPath: expanded) ? expanded : nil
        }
        let searchPath = environment["PATH"] ?? "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin"
        for directory in searchPath.split(separator: ":") {
            let candidate = URL(fileURLWithPath: String(directory)).appendingPathComponent(expanded).path
            if FileManager.default.isExecutableFile(atPath: candidate) {
                return candidate
            }
        }
        return nil
    }

    private static func executeProcess(
        executablePath: String,
        arguments: [String],
        engineDir: String,
        environment: [String: String],
        timeout: TimeInterval
    ) throws -> ProcessOutput {
        let fileManager = FileManager.default
        let workingDirectory = EngineSettings.expand(engineDir)
        var isDirectory: ObjCBool = false
        guard !workingDirectory.isEmpty,
              fileManager.fileExists(atPath: workingDirectory, isDirectory: &isDirectory),
              isDirectory.boolValue else {
            throw EngineError.engineDirNotFound(workingDirectory.isEmpty ? engineDir : workingDirectory)
        }
        guard let executable = resolveExecutable(executablePath, environment: environment) else {
            throw EngineError.pythonNotFound(EngineSettings.expand(executablePath))
        }

        let token = UUID().uuidString
        let temporaryDirectory = fileManager.temporaryDirectory
        let stdoutURL = temporaryDirectory.appendingPathComponent("revcad-\(token).out")
        let stderrURL = temporaryDirectory.appendingPathComponent("revcad-\(token).err")
        guard fileManager.createFile(atPath: stdoutURL.path, contents: nil),
              fileManager.createFile(atPath: stderrURL.path, contents: nil) else {
            throw EngineError.launchFailed("не удалось создать временные файлы в \(temporaryDirectory.path)")
        }
        defer {
            try? fileManager.removeItem(at: stdoutURL)
            try? fileManager.removeItem(at: stderrURL)
        }

        let stdoutHandle: FileHandle
        let stderrHandle: FileHandle
        do {
            stdoutHandle = try FileHandle(forWritingTo: stdoutURL)
            stderrHandle = try FileHandle(forWritingTo: stderrURL)
        } catch {
            throw EngineError.launchFailed(error.localizedDescription)
        }
        defer {
            try? stdoutHandle.close()
            try? stderrHandle.close()
        }

        let process = Process()
        process.executableURL = URL(fileURLWithPath: executable)
        process.arguments = arguments
        process.currentDirectoryURL = URL(fileURLWithPath: workingDirectory, isDirectory: true)
        process.environment = environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = stdoutHandle
        process.standardError = stderrHandle

        do {
            try process.run()
        } catch {
            throw EngineError.launchFailed("\(error.localizedDescription). Проверьте Python path и Engine dir в настройках.")
        }

        let deadline = Date().addingTimeInterval(timeout)
        while process.isRunning && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.02)
        }

        var timedOut = false
        if process.isRunning {
            timedOut = true
            process.terminate()
            let stopDeadline = Date().addingTimeInterval(1.5)
            while process.isRunning && Date() < stopDeadline {
                Thread.sleep(forTimeInterval: 0.02)
            }
            if process.isRunning {
                kill(process.processIdentifier, SIGKILL)
            }
        }
        process.waitUntilExit()

        try? stdoutHandle.close()
        try? stderrHandle.close()
        let stdout = (try? Data(contentsOf: stdoutURL)) ?? Data()
        let stderr = (try? Data(contentsOf: stderrURL)) ?? Data()

        if timedOut {
            throw EngineError.timeout(timeout)
        }
        return ProcessOutput(stdout: stdout, stderr: stderr, exitCode: process.terminationStatus)
    }

    // MARK: Decoding

    private func decode<T: Decodable>(_ type: T.Type, from raw: RawResponse) throws -> T {
        do {
            return try JSONDecoder().decode(type, from: raw.stdout)
        } catch {
            let description = Self.describe(decodingError: error)
            let stdout = Self.excerpt(raw.stdout)
            let stderr = raw.stderr.isEmpty ? "(пусто)" : raw.stderr
            throw EngineError.invalidResponse("\(description). stdout: \(stdout); stderr: \(stderr)")
        }
    }

    private static func describe(decodingError error: Error) -> String {
        guard let decodingError = error as? DecodingError else {
            return error.localizedDescription
        }
        func contextPath(_ context: DecodingError.Context) -> String {
            let path = context.codingPath
                .map { $0.intValue.map(String.init) ?? $0.stringValue }
                .joined(separator: ".")
            return path.isEmpty ? context.debugDescription : "\(path): \(context.debugDescription)"
        }
        switch decodingError {
        case .keyNotFound(let key, let context):
            return "нет ключа «\(key.stringValue)» (\(contextPath(context)))"
        case .typeMismatch(_, let context):
            return contextPath(context)
        case .valueNotFound(_, let context):
            return contextPath(context)
        case .dataCorrupted(let context):
            return contextPath(context)
        @unknown default:
            return decodingError.localizedDescription
        }
    }

    private static func excerpt(_ data: Data, limit: Int = 500) -> String {
        guard let text = String(data: data, encoding: .utf8) else { return "" }
        return excerpt(text, limit: limit)
    }

    private static func excerpt(_ text: String, limit: Int = 500) -> String {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return "" }
        if trimmed.count <= limit { return trimmed }
        return String(trimmed.prefix(limit)) + "…"
    }
}
