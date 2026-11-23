import AppKit

@MainActor
final class AgyAppDelegate: NSObject, NSApplicationDelegate {
    private var store: UsageStore?
    private var statusController: StatusBarController?

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let bundleId = Bundle.main.bundleIdentifier {
            let currentPid = ProcessInfo.processInfo.processIdentifier
            let others = NSRunningApplication.runningApplications(withBundleIdentifier: bundleId)
                .filter { $0.processIdentifier != currentPid }
            if !others.isEmpty {
                NSApp.terminate(nil)
                return
            }
        }
        NSApp.setActivationPolicy(.accessory)
        let usageStore = UsageStore()
        let controller = StatusBarController(store: usageStore)
        self.store = usageStore
        self.statusController = controller
    }
}

@main
enum AgyUsageBarMain {
    @MainActor
    static func main() {
        let app = NSApplication.shared
        let delegate = AgyAppDelegate()
        app.delegate = delegate
        withExtendedLifetime(delegate) {
            app.run()
        }
    }
}
