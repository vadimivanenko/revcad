import SwiftUI

@main
struct RevCADApp: App {
    @State private var model = AppModel()

    var body: some Scene {
        WindowGroup("RevCAD") {
            ContentView()
                .environment(model)
        }
        .defaultSize(width: 1000, height: 680)
        .windowResizability(.contentMinSize)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("Новый диалог") {
                    model.newSession()
                }
                .keyboardShortcut("n", modifiers: .command)
                .disabled(model.isBusy)
            }
            CommandGroup(replacing: .appSettings) {
                Button("Настройки…") {
                    model.isSettingsPresented = true
                }
                .keyboardShortcut(",", modifiers: .command)
            }
        }
    }
}
