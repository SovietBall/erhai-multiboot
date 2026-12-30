// SPDX-License-Identifier: BSD-2-Clause-Patent
// Copyright (c) 2026 Erhai MultiBoot contributors
import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow?
    private let vm = WizardViewModel()

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSApp.setActivationPolicy(.regular)

        let hosting = NSHostingController(rootView: ContentView(vm: vm))
        let win = NSWindow(contentViewController: hosting)
        win.title = "SHNGDATA Wizard"
        win.setContentSize(NSSize(width: 780, height: 740))
        win.minSize = NSSize(width: 720, height: 640)
        win.styleMask = [.titled, .closable, .miniaturizable, .resizable]
        win.titlebarAppearsTransparent = true
        win.appearance = NSAppearance(named: .darkAqua)
        win.center()
        win.makeKeyAndOrderFront(nil)
        self.window = win

        NSApp.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }
}

@main
struct SHNGDATAWizardMain {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.run()
    }
}
