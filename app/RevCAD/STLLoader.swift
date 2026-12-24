import Foundation
import simd

/// Треугольная сетка STL: вершины и нормали по 3 на треугольник.
struct STLMesh: Sendable {
    let positions: [SIMD3<Float>]
    let normals: [SIMD3<Float>]
    let triangleCount: Int
    let bounds: (min: SIMD3<Float>, max: SIMD3<Float>)

    var size: SIMD3<Float> { bounds.max - bounds.min }
    var center: SIMD3<Float> { (bounds.min + bounds.max) / 2 }

    /// Радиус описанной вокруг bounding box сферы (для автоподгона камеры).
    var boundingRadius: Float {
        simd_length(size / 2)
    }
}

enum STLLoaderError: LocalizedError, Sendable {
    case emptyFile
    case unsupportedFormat
    case noTriangles
    case invalidData(String)
    case binarySizeMismatch(declaredTriangles: Int, expectedBytes: Int, actualBytes: Int)

    var errorDescription: String? {
        switch self {
        case .emptyFile:
            return "Файл STL пуст."
        case .unsupportedFormat:
            return "Не удалось распознать STL: файл не бинарный и не ASCII (нет «solid»/«facet»/«vertex»)."
        case .noTriangles:
            return "В STL нет треугольников."
        case .invalidData(let detail):
            return "Повреждённые данные STL: \(detail)"
        case .binarySizeMismatch(let triangles, let expected, let actual):
            return "Повреждённый бинарный STL: заявлено \(triangles) треугольников (ожидалось \(expected) байт), фактически \(actual) байт."
        }
    }
}

enum STLLoader {
    /// Загружает бинарный (OpenCASCADE и др.) или ASCII STL из данных файла.
    static func load(data: Data) throws -> STLMesh {
        guard !data.isEmpty else { throw STLLoaderError.emptyFile }

        if data.count >= 84 {
            let declared = Int(readUInt32LE(data, 80))
            let expected = 84 + 50 * declared
            if declared > 0, expected == data.count {
                return try parseBinary(data, triangleCount: declared)
            }
            if declared == 0, data.count == 84 {
                throw STLLoaderError.noTriangles
            }
            if !looksLikeASCII(data), declared > 0 {
                throw STLLoaderError.binarySizeMismatch(
                    declaredTriangles: declared,
                    expectedBytes: expected,
                    actualBytes: data.count
                )
            }
        }

        if looksLikeASCII(data) {
            return try parseASCII(data)
        }
        throw STLLoaderError.unsupportedFormat
    }

    // MARK: - Format detection

    private static func looksLikeASCII(_ data: Data) -> Bool {
        let text: String
        if let utf8 = String(data: data, encoding: .utf8) {
            text = utf8
        } else if let latin = String(data: data, encoding: .isoLatin1) {
            text = latin
        } else {
            return false
        }
        let prefix = text.prefix(4096).lowercased()
        return prefix.contains("solid") || prefix.contains("facet") || prefix.contains("vertex")
    }

    // MARK: - Binary STL

    private static func parseBinary(_ data: Data, triangleCount: Int) throws -> STLMesh {
        var positions: [SIMD3<Float>] = []
        var normals: [SIMD3<Float>] = []
        positions.reserveCapacity(triangleCount * 3)
        normals.reserveCapacity(triangleCount * 3)

        for index in 0..<triangleCount {
            let base = 84 + index * 50
            let rawNormal = SIMD3<Float>(
                readFloatLE(data, base),
                readFloatLE(data, base + 4),
                readFloatLE(data, base + 8)
            )
            let a = SIMD3<Float>(
                readFloatLE(data, base + 12),
                readFloatLE(data, base + 16),
                readFloatLE(data, base + 20)
            )
            let b = SIMD3<Float>(
                readFloatLE(data, base + 24),
                readFloatLE(data, base + 28),
                readFloatLE(data, base + 32)
            )
            let c = SIMD3<Float>(
                readFloatLE(data, base + 36),
                readFloatLE(data, base + 40),
                readFloatLE(data, base + 44)
            )
            guard isFinite(a), isFinite(b), isFinite(c) else {
                throw STLLoaderError.invalidData("некорректные координаты вершины в треугольнике \(index)")
            }
            let normal = unitNormal(rawNormal) ?? faceNormal(a, b, c)
            positions.append(a)
            positions.append(b)
            positions.append(c)
            normals.append(normal)
            normals.append(normal)
            normals.append(normal)
        }
        return try makeMesh(positions: positions, normals: normals)
    }

    private static func readUInt32LE(_ data: Data, _ offset: Int) -> UInt32 {
        let base = data.startIndex + offset
        let b0 = UInt32(data[base])
        let b1 = UInt32(data[base + 1]) << 8
        let b2 = UInt32(data[base + 2]) << 16
        let b3 = UInt32(data[base + 3]) << 24
        return b0 | b1 | b2 | b3
    }

    private static func readFloatLE(_ data: Data, _ offset: Int) -> Float {
        Float(bitPattern: readUInt32LE(data, offset))
    }

    // MARK: - ASCII STL

    private static func parseASCII(_ data: Data) throws -> STLMesh {
        let text: String
        if let utf8 = String(data: data, encoding: .utf8) {
            text = utf8
        } else if let latin = String(data: data, encoding: .isoLatin1) {
            text = latin
        } else {
            throw STLLoaderError.unsupportedFormat
        }

        var positions: [SIMD3<Float>] = []
        var normals: [SIMD3<Float>] = []
        var facetNormal: SIMD3<Float>?
        var facetVertices: [SIMD3<Float>] = []

        func flushFacet() {
            defer {
                facetVertices.removeAll(keepingCapacity: true)
                facetNormal = nil
            }
            guard facetVertices.count >= 3 else { return }
            let first = facetVertices[0]
            for index in 1..<(facetVertices.count - 1) {
                let b = facetVertices[index]
                let c = facetVertices[index + 1]
                let normal = facetNormal ?? faceNormal(first, b, c)
                positions.append(first)
                positions.append(b)
                positions.append(c)
                normals.append(normal)
                normals.append(normal)
                normals.append(normal)
            }
        }

        for rawLine in text.split(whereSeparator: \.isNewline) {
            let line = rawLine.trimmingCharacters(in: .whitespaces)
            guard !line.isEmpty else { continue }
            let parts = line.split(whereSeparator: { $0 == " " || $0 == "\t" })
            guard let keyword = parts.first?.lowercased() else { continue }

            if keyword == "facet" {
                flushFacet()
                if parts.count >= 5, parts[1].lowercased() == "normal",
                   let nx = parseFloat(parts[2]),
                   let ny = parseFloat(parts[3]),
                   let nz = parseFloat(parts[4]) {
                    facetNormal = unitNormal(SIMD3<Float>(nx, ny, nz))
                }
            } else if keyword == "vertex" {
                if parts.count >= 4,
                   let x = parseFloat(parts[1]),
                   let y = parseFloat(parts[2]),
                   let z = parseFloat(parts[3]) {
                    facetVertices.append(SIMD3<Float>(x, y, z))
                }
            } else if keyword == "endfacet" {
                flushFacet()
            }
        }
        flushFacet()

        return try makeMesh(positions: positions, normals: normals)
    }

    private static func parseFloat(_ token: Substring) -> Float? {
        guard let value = Float(String(token)), value.isFinite else { return nil }
        return value
    }

    // MARK: - Geometry helpers

    private static func makeMesh(positions: [SIMD3<Float>], normals: [SIMD3<Float>]) throws -> STLMesh {
        guard !positions.isEmpty else { throw STLLoaderError.noTriangles }
        guard positions.count % 3 == 0, normals.count == positions.count else {
            throw STLLoaderError.invalidData("число вершин (\(positions.count)) не кратно трём или не совпадает с числом нормалей")
        }

        var minBound = SIMD3<Float>(repeating: .greatestFiniteMagnitude)
        var maxBound = SIMD3<Float>(repeating: -.greatestFiniteMagnitude)
        for position in positions {
            guard isFinite(position) else {
                throw STLLoaderError.invalidData("бесконечная или NaN-координата вершины")
            }
            minBound = simd_min(minBound, position)
            maxBound = simd_max(maxBound, position)
        }

        return STLMesh(
            positions: positions,
            normals: normals,
            triangleCount: positions.count / 3,
            bounds: (min: minBound, max: maxBound)
        )
    }

    private static func isFinite(_ vector: SIMD3<Float>) -> Bool {
        vector.x.isFinite && vector.y.isFinite && vector.z.isFinite
    }

    private static func unitNormal(_ vector: SIMD3<Float>) -> SIMD3<Float>? {
        guard isFinite(vector) else { return nil }
        let length = simd_length(vector)
        guard length.isFinite, length > 1e-6 else { return nil }
        return vector / length
    }

    private static func faceNormal(_ a: SIMD3<Float>, _ b: SIMD3<Float>, _ c: SIMD3<Float>) -> SIMD3<Float> {
        unitNormal(simd_cross(b - a, c - a)) ?? SIMD3<Float>(0, 0, 1)
    }
}
