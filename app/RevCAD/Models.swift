import Foundation

// MARK: - Mixed JSON value (params)

/// Смешанное значение из JSON: число, булево, строка или null.
/// Нужен для `params`, где движок возвращает и Double, и Int, и Bool.
enum JSONValue: Codable, Hashable, Sendable {
    case number(Double)
    case bool(Bool)
    case string(String)
    case null

    init(from decoder: Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() {
            self = .null
            return
        }
        // Bool проверяем раньше чисел: JSONDecoder различает их по CFBoolean.
        if let boolValue = try? container.decode(Bool.self) {
            self = .bool(boolValue)
            return
        }
        if let doubleValue = try? container.decode(Double.self) {
            self = .number(doubleValue)
            return
        }
        if let intValue = try? container.decode(Int.self) {
            self = .number(Double(intValue))
            return
        }
        if let stringValue = try? container.decode(String.self) {
            self = .string(stringValue)
            return
        }
        throw DecodingError.dataCorruptedError(
            in: container,
            debugDescription: "Неподдерживаемое значение JSON"
        )
    }

    func encode(to encoder: Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .number(let value):
            try container.encode(value)
        case .bool(let value):
            try container.encode(value)
        case .string(let value):
            try container.encode(value)
        case .null:
            try container.encodeNil()
        }
    }

    /// Человекочитаемая запись для полей ввода: 60.0 → «60», 4.5 → «4.5».
    var displayString: String {
        switch self {
        case .number(let value):
            guard value.isFinite else { return "" }
            if value == value.rounded(), abs(value) < 1e15 {
                return String(Int(value))
            }
            return String(value)
        case .bool(let value):
            return value ? "true" : "false"
        case .string(let value):
            return value
        case .null:
            return ""
        }
    }
}

// MARK: - Tolerant decoding helpers

private extension KeyedDecodingContainer {
    /// Значение по ключу, если оно есть и нужного типа; иначе — значение по умолчанию.
    func tolerant<T: Decodable>(_ key: Key, default defaultValue: T) -> T {
        (try? decodeIfPresent(T.self, forKey: key)) ?? defaultValue
    }

    /// Необязательное значение по ключу; отсутствие ключа, null или неверный тип → nil.
    func tolerantOptional<T: Decodable>(_ key: Key) -> T? {
        do {
            return try decodeIfPresent(T.self, forKey: key)
        } catch {
            return nil
        }
    }
}

// MARK: - Engine state (docs/contract.md, раздел 6)

struct EngineState: Codable, Sendable, Equatable {
    var sessionID: String = ""
    var status: String = ""
    var messages: [ChatMessage] = []
    var question: String?
    var template: String?
    var params: [String: JSONValue] = [:]
    var missing: [String] = []
    var assumptions: [String] = []
    var spec: PartSpec?
    var artifacts: Artifacts?
    var checks: [CheckIssue] = []
    var volumeCm3: Double?
    var massG: Double?
    var error: String?
    var scan: ScanReport?
    var photo: PhotoReport?
    var drawing: DrawingReport?

    init() {}

    init(
        sessionID: String = "",
        status: String = "",
        messages: [ChatMessage] = [],
        question: String? = nil,
        template: String? = nil,
        params: [String: JSONValue] = [:],
        missing: [String] = [],
        assumptions: [String] = [],
        spec: PartSpec? = nil,
        artifacts: Artifacts? = nil,
        checks: [CheckIssue] = [],
        volumeCm3: Double? = nil,
        massG: Double? = nil,
        error: String? = nil,
        scan: ScanReport? = nil,
        photo: PhotoReport? = nil,
        drawing: DrawingReport? = nil
    ) {
        self.sessionID = sessionID
        self.status = status
        self.messages = messages
        self.question = question
        self.template = template
        self.params = params
        self.missing = missing
        self.assumptions = assumptions
        self.spec = spec
        self.artifacts = artifacts
        self.checks = checks
        self.volumeCm3 = volumeCm3
        self.massG = massG
        self.error = error
        self.scan = scan
        self.photo = photo
        self.drawing = drawing
    }

    enum CodingKeys: String, CodingKey {
        case sessionID = "session_id"
        case status
        case messages
        case question
        case template
        case params
        case missing
        case assumptions
        case spec
        case artifacts
        case checks
        case volumeCm3 = "volume_cm3"
        case massG = "mass_g"
        case error
        case scan
        case photo
        case drawing
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        sessionID = c.tolerant(.sessionID, default: "")
        status = c.tolerant(.status, default: "")
        messages = c.tolerant(.messages, default: [])
        question = c.tolerantOptional(.question)
        template = c.tolerantOptional(.template)
        params = c.tolerant(.params, default: [:])
        missing = c.tolerant(.missing, default: [])
        assumptions = c.tolerant(.assumptions, default: [])
        spec = c.tolerantOptional(.spec)
        artifacts = c.tolerantOptional(.artifacts)
        checks = c.tolerant(.checks, default: [])
        volumeCm3 = c.tolerantOptional(.volumeCm3)
        massG = c.tolerantOptional(.massG)
        error = c.tolerantOptional(.error)
        scan = c.tolerantOptional(.scan)
        photo = c.tolerantOptional(.photo)
        drawing = c.tolerantOptional(.drawing)
    }

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(sessionID, forKey: .sessionID)
        try c.encode(status, forKey: .status)
        try c.encode(messages, forKey: .messages)
        try c.encodeIfPresent(question, forKey: .question)
        try c.encodeIfPresent(template, forKey: .template)
        try c.encode(params, forKey: .params)
        try c.encode(missing, forKey: .missing)
        try c.encode(assumptions, forKey: .assumptions)
        try c.encodeIfPresent(spec, forKey: .spec)
        try c.encodeIfPresent(artifacts, forKey: .artifacts)
        try c.encode(checks, forKey: .checks)
        try c.encodeIfPresent(volumeCm3, forKey: .volumeCm3)
        try c.encodeIfPresent(massG, forKey: .massG)
        try c.encodeIfPresent(error, forKey: .error)
        try c.encodeIfPresent(scan, forKey: .scan)
        try c.encodeIfPresent(photo, forKey: .photo)
        try c.encodeIfPresent(drawing, forKey: .drawing)
    }
}

struct ChatMessage: Codable, Sendable, Hashable {
    var role: String = "assistant"
    var text: String = ""

    init(role: String = "assistant", text: String = "") {
        self.role = role
        self.text = text
    }

    var isUser: Bool { role.lowercased() == "user" }

    enum CodingKeys: String, CodingKey {
        case role
        case text
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        role = c.tolerant(.role, default: "assistant")
        text = c.tolerant(.text, default: "")
    }
}

struct Artifacts: Codable, Sendable, Equatable {
    var step: String?
    var stl: String?

    init(step: String? = nil, stl: String? = nil) {
        self.step = step
        self.stl = stl
    }

    enum CodingKeys: String, CodingKey {
        case step
        case stl
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        step = c.tolerantOptional(.step)
        stl = c.tolerantOptional(.stl)
    }

    var preferredPath: String? {
        if let step, !step.isEmpty { return step }
        if let stl, !stl.isEmpty { return stl }
        return nil
    }
}

struct CheckIssue: Codable, Sendable, Equatable {
    var code: String = ""
    var severity: String = ""
    var param: String?
    var text: String = ""

    init(code: String = "", severity: String = "", param: String? = nil, text: String = "") {
        self.code = code
        self.severity = severity
        self.param = param
        self.text = text
    }

    enum CodingKeys: String, CodingKey {
        case code
        case severity
        case param
        case text
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        code = c.tolerant(.code, default: "")
        severity = c.tolerant(.severity, default: "")
        param = c.tolerantOptional(.param)
        text = c.tolerant(.text, default: "")
    }

    var isError: Bool { severity.lowercased() == "error" }
    var isWarning: Bool { severity.lowercased() == "warning" }
}

struct PartSpec: Codable, Sendable, Equatable {
    var specVersion: String = "1.0"
    var template: String?
    var units: String = "mm"
    var params: [String: JSONValue] = [:]
    var assumptions: [String] = []

    init(
        specVersion: String = "1.0",
        template: String? = nil,
        units: String = "mm",
        params: [String: JSONValue] = [:],
        assumptions: [String] = []
    ) {
        self.specVersion = specVersion
        self.template = template
        self.units = units
        self.params = params
        self.assumptions = assumptions
    }

    enum CodingKeys: String, CodingKey {
        case specVersion = "spec_version"
        case template
        case units
        case params
        case assumptions
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        specVersion = c.tolerant(.specVersion, default: "1.0")
        template = c.tolerantOptional(.template)
        units = c.tolerant(.units, default: "mm")
        params = c.tolerant(.params, default: [:])
        assumptions = c.tolerant(.assumptions, default: [])
    }
}

// MARK: - Templates

struct TemplatesResponse: Codable, Sendable, Equatable {
    var revcad: String = "1.0"
    var templates: [TemplateInfo] = []
    var error: String?

    init(revcad: String = "1.0", templates: [TemplateInfo] = [], error: String? = nil) {
        self.revcad = revcad
        self.templates = templates
        self.error = error
    }

    enum CodingKeys: String, CodingKey {
        case revcad
        case templates
        case error
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        revcad = c.tolerant(.revcad, default: "1.0")
        templates = c.tolerant(.templates, default: [])
        error = c.tolerantOptional(.error)
    }
}

struct TemplateInfo: Codable, Sendable, Equatable, Identifiable {
    var id: String = ""
    var title: String = ""
    var description: String = ""
    var params: [TemplateParam] = []

    init(id: String = "", title: String = "", description: String = "", params: [TemplateParam] = []) {
        self.id = id
        self.title = title
        self.description = description
        self.params = params
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case description
        case params
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.tolerant(.id, default: "")
        title = c.tolerant(.title, default: "")
        description = c.tolerant(.description, default: "")
        params = c.tolerant(.params, default: [])
    }

    func param(named name: String) -> TemplateParam? {
        params.first { $0.name == name }
    }
}

struct TemplateParam: Codable, Sendable, Equatable, Identifiable {
    var name: String = ""
    var label: String = ""
    var kind: String = ""
    var required: Bool = false
    var min: Double?
    var max: Double?
    var defaultValue: JSONValue?
    var question: String = ""
    var hint: String = ""

    var id: String { name }

    init(
        name: String = "",
        label: String = "",
        kind: String = "",
        required: Bool = false,
        min: Double? = nil,
        max: Double? = nil,
        defaultValue: JSONValue? = nil,
        question: String = "",
        hint: String = ""
    ) {
        self.name = name
        self.label = label
        self.kind = kind
        self.required = required
        self.min = min
        self.max = max
        self.defaultValue = defaultValue
        self.question = question
        self.hint = hint
    }

    enum CodingKeys: String, CodingKey {
        case name
        case label
        case kind
        case required
        case min
        case max
        case defaultValue = "default"
        case question
        case hint
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.tolerant(.name, default: "")
        label = c.tolerant(.label, default: "")
        kind = c.tolerant(.kind, default: "")
        required = c.tolerant(.required, default: false)
        min = c.tolerantOptional(.min)
        max = c.tolerantOptional(.max)
        defaultValue = c.tolerantOptional(.defaultValue)
        question = c.tolerant(.question, default: "")
        hint = c.tolerant(.hint, default: "")
    }
}

// MARK: - Export

struct ExportResponse: Codable, Sendable, Equatable {
    var revcad: String = "1.0"
    var format: String = ""
    var path: String = ""
    var bytes: Int?

    init(revcad: String = "1.0", format: String = "", path: String = "", bytes: Int? = nil) {
        self.revcad = revcad
        self.format = format
        self.path = path
        self.bytes = bytes
    }

    enum CodingKeys: String, CodingKey {
        case revcad
        case format
        case path
        case bytes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        revcad = c.tolerant(.revcad, default: "1.0")
        format = c.tolerant(.format, default: "")
        path = c.tolerant(.path, default: "")
        bytes = c.tolerantOptional(.bytes)
    }
}

// MARK: - Scan report

struct BBoxMm: Codable, Sendable, Equatable {
    var x: Double?
    var y: Double?
    var z: Double?

    init(x: Double? = nil, y: Double? = nil, z: Double? = nil) {
        self.x = x
        self.y = y
        self.z = z
    }

    enum CodingKeys: String, CodingKey {
        case x
        case y
        case z
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        x = c.tolerantOptional(.x)
        y = c.tolerantOptional(.y)
        z = c.tolerantOptional(.z)
    }
}

struct ScanReport: Codable, Sendable, Equatable {
    var file: String = ""
    var format: String = ""
    var vertices: Int = 0
    var faces: Int = 0
    var watertight: Bool = false
    var unitAssumed: String = "mm"
    var scaleApplied: Double = 1.0
    var dimsSortedMm: [Double] = []
    var bboxMm: BBoxMm?
    var volumeCm3: Double?
    var areaCm2: Double?
    var notes: [String] = []

    init(
        file: String = "",
        format: String = "",
        vertices: Int = 0,
        faces: Int = 0,
        watertight: Bool = false,
        unitAssumed: String = "mm",
        scaleApplied: Double = 1.0,
        dimsSortedMm: [Double] = [],
        bboxMm: BBoxMm? = nil,
        volumeCm3: Double? = nil,
        areaCm2: Double? = nil,
        notes: [String] = []
    ) {
        self.file = file
        self.format = format
        self.vertices = vertices
        self.faces = faces
        self.watertight = watertight
        self.unitAssumed = unitAssumed
        self.scaleApplied = scaleApplied
        self.dimsSortedMm = dimsSortedMm
        self.bboxMm = bboxMm
        self.volumeCm3 = volumeCm3
        self.areaCm2 = areaCm2
        self.notes = notes
    }

    enum CodingKeys: String, CodingKey {
        case file
        case format
        case vertices
        case faces
        case watertight
        case unitAssumed = "unit_assumed"
        case scaleApplied = "scale_applied"
        case dimsSortedMm = "dims_sorted_mm"
        case bboxMm = "bbox_mm"
        case volumeCm3 = "volume_cm3"
        case areaCm2 = "area_cm2"
        case notes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        file = c.tolerant(.file, default: "")
        format = c.tolerant(.format, default: "")
        vertices = c.tolerant(.vertices, default: 0)
        faces = c.tolerant(.faces, default: 0)
        watertight = c.tolerant(.watertight, default: false)
        unitAssumed = c.tolerant(.unitAssumed, default: "mm")
        scaleApplied = c.tolerant(.scaleApplied, default: 1.0)
        dimsSortedMm = c.tolerant(.dimsSortedMm, default: [])
        bboxMm = c.tolerantOptional(.bboxMm)
        volumeCm3 = c.tolerantOptional(.volumeCm3)
        areaCm2 = c.tolerantOptional(.areaCm2)
        notes = c.tolerant(.notes, default: [])
    }
}

// MARK: - LLM backends

struct BackendsResponse: Codable, Sendable, Equatable {
    var revcad: String = "1.0"
    var backends: [BackendInfo] = []
    var active: String?

    init(revcad: String = "1.0", backends: [BackendInfo] = [], active: String? = nil) {
        self.revcad = revcad
        self.backends = backends
        self.active = active
    }

    enum CodingKeys: String, CodingKey {
        case revcad
        case backends
        case active
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        revcad = c.tolerant(.revcad, default: "1.0")
        backends = c.tolerant(.backends, default: [])
        active = c.tolerantOptional(.active)
    }
}

struct BackendInfo: Codable, Sendable, Equatable, Identifiable {
    var id: String = ""
    var title: String = ""
    var binary: String = ""
    var available: Bool = false
    var verified: Bool = false
    var description: String = ""

    init(
        id: String = "",
        title: String = "",
        binary: String = "",
        available: Bool = false,
        verified: Bool = false,
        description: String = ""
    ) {
        self.id = id
        self.title = title
        self.binary = binary
        self.available = available
        self.verified = verified
        self.description = description
    }

    enum CodingKeys: String, CodingKey {
        case id
        case title
        case binary
        case available
        case verified
        case description
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.tolerant(.id, default: "")
        title = c.tolerant(.title, default: "")
        binary = c.tolerant(.binary, default: "")
        available = c.tolerant(.available, default: false)
        verified = c.tolerant(.verified, default: false)
        description = c.tolerant(.description, default: "")
    }
}

// MARK: - Environment doctor (scripts/bootstrap.py)

struct DoctorPython: Codable, Sendable, Equatable {
    var path: String?
    var version: String?
    var usable: Bool = false
    var isVenv: Bool = false
    var supported: Bool = false
    var missing: [String] = []
    var error: String?

    init() {}

    enum CodingKeys: String, CodingKey {
        case path
        case version
        case usable
        case isVenv = "is_venv"
        case supported
        case missing
        case error
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        path = c.tolerantOptional(.path)
        version = c.tolerantOptional(.version)
        usable = c.tolerant(.usable, default: false)
        isVenv = c.tolerant(.isVenv, default: false)
        supported = c.tolerant(.supported, default: false)
        missing = c.tolerant(.missing, default: [])
        error = c.tolerantOptional(.error)
    }
}

struct DoctorPackage: Codable, Sendable, Equatable, Identifiable {
    var name: String = ""
    var ok: Bool = false
    var version: String?

    var id: String { name }

    init() {}

    enum CodingKeys: String, CodingKey {
        case name
        case ok
        case version
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        name = c.tolerant(.name, default: "")
        ok = c.tolerant(.ok, default: false)
        version = c.tolerantOptional(.version)
    }
}

struct DoctorEngine: Codable, Sendable, Equatable {
    var dir: String = ""
    var ok: Bool = false
    var package: Bool = false

    init() {}

    enum CodingKeys: String, CodingKey {
        case dir
        case ok
        case package
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        dir = c.tolerant(.dir, default: "")
        ok = c.tolerant(.ok, default: false)
        package = c.tolerant(.package, default: false)
    }
}

struct DoctorTool: Codable, Sendable, Equatable, Identifiable {
    var id: String = ""
    var available: Bool = false
    var path: String?

    init() {}

    enum CodingKeys: String, CodingKey {
        case id
        case available
        case path
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        id = c.tolerant(.id, default: "")
        available = c.tolerant(.available, default: false)
        path = c.tolerantOptional(.path)
    }
}

struct DoctorInstaller: Codable, Sendable, Equatable {
    var uv: String?
    var brew: String?
    var basePython: String?

    init() {}

    enum CodingKeys: String, CodingKey {
        case uv
        case brew
        case basePython = "base_python"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        uv = c.tolerantOptional(.uv)
        brew = c.tolerantOptional(.brew)
        basePython = c.tolerantOptional(.basePython)
    }
}

struct DoctorReport: Codable, Sendable, Equatable {
    var revcad: String = "1.0"
    var action: String = ""
    var ok: Bool = false
    var python: DoctorPython?
    var packages: [DoctorPackage] = []
    var missingPackages: [String] = []
    var engine: DoctorEngine?
    var tools: [DoctorTool] = []
    var installer: DoctorInstaller?
    var canInstall: Bool = false
    var installed: [String] = []
    var actions: [String] = []
    var hints: [String] = []
    var error: String?

    init() {}

    enum CodingKeys: String, CodingKey {
        case revcad
        case action
        case ok
        case python
        case packages
        case missingPackages = "missing_packages"
        case engine
        case tools
        case installer
        case canInstall = "can_install"
        case installed
        case actions
        case hints
        case error
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        revcad = c.tolerant(.revcad, default: "1.0")
        action = c.tolerant(.action, default: "")
        ok = c.tolerant(.ok, default: false)
        python = c.tolerantOptional(.python)
        packages = c.tolerant(.packages, default: [])
        missingPackages = c.tolerant(.missingPackages, default: [])
        engine = c.tolerantOptional(.engine)
        tools = c.tolerant(.tools, default: [])
        installer = c.tolerantOptional(.installer)
        canInstall = c.tolerant(.canInstall, default: false)
        installed = c.tolerant(.installed, default: [])
        actions = c.tolerant(.actions, default: [])
        hints = c.tolerant(.hints, default: [])
        error = c.tolerantOptional(.error)
    }
}

// MARK: - Photo report (photo --file ... --ref ...)

struct PhotoReference: Codable, Sendable, Equatable {
    var type: String = ""
    var found: Bool = false
    var knownMm: Double?
    var sizePx: Double?

    init() {}

    enum CodingKeys: String, CodingKey {
        case type
        case found
        case knownMm = "known_mm"
        case sizePx = "size_px"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        type = c.tolerant(.type, default: "")
        found = c.tolerant(.found, default: false)
        knownMm = c.tolerantOptional(.knownMm)
        sizePx = c.tolerantOptional(.sizePx)
    }
}

struct PhotoObject: Codable, Sendable, Equatable {
    var found: Bool = false
    var dimsMm: [Double]?
    var angleDeg: Double?
    var widthPx: Double?
    var heightPx: Double?

    init() {}

    enum CodingKeys: String, CodingKey {
        case found
        case dimsMm = "dims_mm"
        case angleDeg = "angle_deg"
        case widthPx = "width_px"
        case heightPx = "height_px"
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        found = c.tolerant(.found, default: false)
        dimsMm = c.tolerantOptional(.dimsMm)
        angleDeg = c.tolerantOptional(.angleDeg)
        widthPx = c.tolerantOptional(.widthPx)
        heightPx = c.tolerantOptional(.heightPx)
    }
}

struct PhotoReport: Codable, Sendable, Equatable {
    var file: String = ""
    var widthPx: Int = 0
    var heightPx: Int = 0
    var reference: PhotoReference?
    var mmPerPx: Double?
    var object: PhotoObject?
    var notes: [String] = []

    init() {}

    enum CodingKeys: String, CodingKey {
        case file
        case widthPx = "width_px"
        case heightPx = "height_px"
        case reference
        case mmPerPx = "mm_per_px"
        case object
        case notes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        file = c.tolerant(.file, default: "")
        widthPx = c.tolerant(.widthPx, default: 0)
        heightPx = c.tolerant(.heightPx, default: 0)
        reference = c.tolerantOptional(.reference)
        mmPerPx = c.tolerantOptional(.mmPerPx)
        object = c.tolerantOptional(.object)
        notes = c.tolerant(.notes, default: [])
    }
}

// MARK: - Drawing report (drawing --file ... [--model ...])

struct DrawingReport: Codable, Sendable, Equatable {
    var file: String = ""
    var widthPx: Int?
    var heightPx: Int?
    var analyzed: Bool = false
    var backend: String?
    var model: String?
    var template: String?
    var params: [String: JSONValue] = [:]
    var foundDimensions: [String] = []
    var summary: String = ""
    var unclear: [String] = []
    var notes: [String] = []

    init() {}

    enum CodingKeys: String, CodingKey {
        case file
        case widthPx = "width_px"
        case heightPx = "height_px"
        case analyzed
        case backend
        case model
        case template
        case params
        case foundDimensions = "found_dimensions"
        case summary
        case unclear
        case notes
    }

    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        file = c.tolerant(.file, default: "")
        widthPx = c.tolerantOptional(.widthPx)
        heightPx = c.tolerantOptional(.heightPx)
        analyzed = c.tolerant(.analyzed, default: false)
        backend = c.tolerantOptional(.backend)
        model = c.tolerantOptional(.model)
        template = c.tolerantOptional(.template)
        params = c.tolerant(.params, default: [:])
        foundDimensions = c.tolerant(.foundDimensions, default: [])
        summary = c.tolerant(.summary, default: "")
        unclear = c.tolerant(.unclear, default: [])
        notes = c.tolerant(.notes, default: [])
    }
}
