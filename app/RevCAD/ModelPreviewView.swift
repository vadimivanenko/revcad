import AppKit
import SceneKit
import SwiftUI
import simd

/// 3D-предпросмотр STL на SceneKit (Y-up, STL Z → вверх поворотом root-узла на −π/2).
struct ModelPreviewView: NSViewRepresentable {
    let stlPath: String?
    var wireframe: Bool = false
    var resetToken: Int = 0

    func makeCoordinator() -> Coordinator {
        Coordinator()
    }

    func makeNSView(context: Context) -> SCNView {
        let view = SCNView(frame: .zero)
        view.backgroundColor = .clear
        view.antialiasingMode = .multisampling4X
        view.allowsCameraControl = true
        view.autoenablesDefaultLighting = false
        view.preferredFramesPerSecond = 60
        view.rendersContinuously = false
        context.coordinator.attach(view: view)
        context.coordinator.sync(stlPath: stlPath, wireframe: wireframe, resetToken: resetToken)
        return view
    }

    func updateNSView(_ nsView: SCNView, context: Context) {
        context.coordinator.sync(stlPath: stlPath, wireframe: wireframe, resetToken: resetToken)
    }

    @MainActor
    final class Coordinator {
        private weak var view: SCNView?
        private let scene = SCNScene()
        private var modelRoot: SCNNode?
        private var geometryNode: SCNNode?
        private var cameraNode: SCNNode?
        private var fillLightNode: SCNNode?

        private var loadedPath: String?
        private var loadedModificationDate: Date?
        private var loadedFileSize: Int?
        private var lastResetToken: Int?
        private var wireframe = false
        private var worldCenter = SIMD3<Float>(repeating: 0)
        private var boundingRadius: Float = 1

        // MARK: Setup

        func attach(view: SCNView) {
            self.view = view
            view.scene = scene
            view.backgroundColor = .clear
            view.allowsCameraControl = true
            view.autoenablesDefaultLighting = false

            let ambient = SCNNode()
            let ambientLight = SCNLight()
            ambientLight.type = .ambient
            ambientLight.color = NSColor(calibratedWhite: 0.55, alpha: 1.0)
            ambientLight.intensity = 550
            ambient.light = ambientLight
            ambient.name = "ambientLight"
            scene.rootNode.addChildNode(ambient)

            let key = SCNNode()
            let keyLight = SCNLight()
            keyLight.type = .directional
            keyLight.color = NSColor(calibratedRed: 1.0, green: 0.97, blue: 0.93, alpha: 1.0)
            keyLight.intensity = 1000
            key.light = keyLight
            key.eulerAngles = SCNVector3(-Float.pi / 4, Float.pi / 5, 0)
            key.name = "keyLight"
            scene.rootNode.addChildNode(key)

            let fill = SCNNode()
            let fillLight = SCNLight()
            fillLight.type = .omni
            fillLight.color = NSColor(calibratedRed: 0.82, green: 0.90, blue: 1.0, alpha: 1.0)
            fillLight.intensity = 550
            fill.position = SCNVector3(30, 40, 60)
            fill.light = fillLight
            fill.name = "fillLight"
            scene.rootNode.addChildNode(fill)
            fillLightNode = fill
        }

        // MARK: Sync

        func sync(stlPath: String?, wireframe: Bool, resetToken: Int) {
            self.wireframe = wireframe

            let normalizedPath: String? = {
                guard let stlPath else { return nil }
                let trimmed = stlPath.trimmingCharacters(in: .whitespacesAndNewlines)
                return trimmed.isEmpty ? nil : (trimmed as NSString).expandingTildeInPath
            }()
            let signature = fileSignature(for: normalizedPath)
            let needsReload = normalizedPath != loadedPath
                || signature.date != loadedModificationDate
                || signature.size != loadedFileSize

            if needsReload {
                loadModel(from: normalizedPath, signature: signature)
                lastResetToken = resetToken
            } else if resetToken != lastResetToken {
                lastResetToken = resetToken
                rebuildCamera()
            }
            applyWireframe()
        }

        private func fileSignature(for path: String?) -> (date: Date?, size: Int?) {
            guard let path,
                  let attributes = try? FileManager.default.attributesOfItem(atPath: path) else {
                return (nil, nil)
            }
            let date = attributes[.modificationDate] as? Date
            let size = (attributes[.size] as? NSNumber)?.intValue
            return (date, size)
        }

        // MARK: Scene

        private func loadModel(from path: String?, signature: (date: Date?, size: Int?)) {
            loadedPath = path
            loadedModificationDate = signature.date
            loadedFileSize = signature.size
            clearModel()

            guard let path,
                  let data = try? Data(contentsOf: URL(fileURLWithPath: path)),
                  !data.isEmpty else {
                return
            }
            do {
                let mesh = try STLLoader.load(data: data)
                buildScene(mesh: mesh)
            } catch {
                NSLog("RevCAD ModelPreview: не удалось загрузить STL %@: %@", path, error.localizedDescription)
            }
        }

        private func clearModel() {
            modelRoot?.removeFromParentNode()
            modelRoot = nil
            geometryNode = nil
            cameraNode?.removeFromParentNode()
            cameraNode = nil
            view?.pointOfView = nil
            fillLightNode?.position = SCNVector3(30, 40, 60)
            worldCenter = SIMD3<Float>(repeating: 0)
            boundingRadius = 1
        }

        private func buildScene(mesh: STLMesh) {
            let vertices = mesh.positions.map { SCNVector3($0.x, $0.y, $0.z) }
            let normalVectors = mesh.normals.map { SCNVector3($0.x, $0.y, $0.z) }
            let vertexSource = SCNGeometrySource(vertices: vertices)
            let normalSource = SCNGeometrySource(normals: normalVectors)
            let indices: [UInt32] = (0..<UInt32(mesh.positions.count)).map { $0 }
            let element = SCNGeometryElement(indices: indices, primitiveType: .triangles)
            let geometry = SCNGeometry(sources: [vertexSource, normalSource], elements: [element])

            let material = SCNMaterial()
            material.lightingModel = .physicallyBased
            material.diffuse.contents = NSColor(calibratedRed: 0.62, green: 0.72, blue: 0.86, alpha: 1.0)
            material.roughness.contents = NSNumber(value: 0.6)
            material.metalness.contents = NSNumber(value: 0.05)
            material.isDoubleSided = true
            material.fillMode = wireframe ? .lines : .fill
            geometry.materials = [material]

            let root = SCNNode()
            root.name = "modelRoot"
            // STL Z-up → SceneKit Y-up.
            root.eulerAngles = SCNVector3(-Float.pi / 2, 0, 0)
            let node = SCNNode(geometry: geometry)
            node.name = "model"
            root.addChildNode(node)
            scene.rootNode.addChildNode(root)
            modelRoot = root
            geometryNode = node

            let localCenter = mesh.center
            let centerWorld = root.convertPosition(
                SCNVector3(localCenter.x, localCenter.y, localCenter.z),
                to: scene.rootNode
            )
            worldCenter = SIMD3<Float>(Float(centerWorld.x), Float(centerWorld.y), Float(centerWorld.z))
            boundingRadius = max(mesh.boundingRadius, 0.001)

            if let fill = fillLightNode {
                fill.position = SCNVector3(
                    worldCenter.x + boundingRadius * 2.0,
                    worldCenter.y + boundingRadius * 2.5,
                    worldCenter.z + boundingRadius * 3.0
                )
            }
            rebuildCamera()
        }

        // MARK: Camera

        private func rebuildCamera() {
            guard let view else { return }
            cameraNode?.removeFromParentNode()
            cameraNode = nil

            guard modelRoot != nil else {
                view.pointOfView = nil
                return
            }

            let camera = SCNCamera()
            camera.fieldOfView = 35
            camera.zNear = 0.05
            camera.zFar = 1e6
            camera.automaticallyAdjustsZRange = false

            let node = SCNNode()
            node.camera = camera
            node.name = "previewCamera"

            let fovRadians = Float(35.0 * Double.pi / 180.0)
            let distance = max(boundingRadius, 0.001) / sin(fovRadians / 2) * 1.3
            let direction = simd_normalize(SIMD3<Float>(1.0, -1.1, 0.9))
            let position = worldCenter + direction * distance
            node.position = SCNVector3(position.x, position.y, position.z)

            scene.rootNode.addChildNode(node)
            node.look(at: SCNVector3(worldCenter.x, worldCenter.y, worldCenter.z))
            cameraNode = node
            view.pointOfView = node
        }

        // MARK: Wireframe

        private func applyWireframe() {
            guard let geometry = geometryNode?.geometry else { return }
            let mode: SCNFillMode = wireframe ? .lines : .fill
            var changed = false
            for material in geometry.materials where material.fillMode != mode {
                material.fillMode = mode
                changed = true
            }
            if changed, let view {
                view.setNeedsDisplay(view.bounds)
            }
        }
    }
}
