import AppKit
import Combine
import SwiftUI

@MainActor
final class StatusBarController: NSObject, NSPopoverDelegate {
    private let store: UsageStore
    private let statusItem: NSStatusItem
    private let popover: NSPopover
    private var cancellables: Set<AnyCancellable> = []

    init(store: UsageStore) {
        self.store = store
        self.statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        self.popover = NSPopover()
        super.init()

        setupPopover()
        setupStatusButton()
        observeStore()
        updateStatusBarItem()
    }

    private func setupPopover() {
        popover.behavior = .transient
        popover.animates = true
        popover.contentSize = NSSize(width: 404, height: 448)
        popover.delegate = self
        popover.contentViewController = NSHostingController(rootView: PopoverRootView(store: store))
    }

    private func setupStatusButton() {
        guard let button = statusItem.button else { return }
        button.imagePosition = .imageOnly
        button.title = ""
        button.attributedTitle = NSAttributedString(string: "")
        button.target = self
        button.action = #selector(handleStatusButtonClick(_:))
        button.sendAction(on: [.leftMouseUp, .rightMouseUp])
    }

    private func observeStore() {
        store.$report
            .combineLatest(store.$pinnedConvId, store.$errorMessage)
            .receive(on: RunLoop.main)
            .sink { [weak self] _, _, _ in
                self?.updateStatusBarItem()
            }
            .store(in: &cancellables)
    }

    func popoverWillShow(_ notification: Notification) {
        store.setPopoverOpen(true)
    }

    func popoverDidClose(_ notification: Notification) {
        store.setPopoverOpen(false)
        store.clearPreview()
    }

    private func updateStatusBarItem() {
        guard let button = statusItem.button else { return }

        let session = store.statusBarSession
        let highThreshold = store.report?.contextHighThreshold ?? 250_000

        button.image = makePixelStackIcon(session: session, highThreshold: highThreshold)
        button.title = ""
        button.attributedTitle = NSAttributedString(string: "")

        if store.report != nil {
            if let session {
                let pinTag = (store.pinnedConvId == session.convId) ? " [已固定]" : ""
                if session.compactedPending {
                    button.toolTip = "\(session.displayName)\(pinTag) · 已压缩（待下轮更新）"
                } else if session.isOverSuggestedLine(highThreshold: highThreshold) {
                    button.toolTip = "\(session.displayName)\(pinTag) · 上下文 \(AgyFormat.compact(session.latestContext))（已超 \(AgyFormat.shortThreshold(highThreshold)) 建议线）"
                } else {
                    let pct = session.contextPercent(highThreshold: highThreshold)
                    button.toolTip = "\(session.displayName)\(pinTag) · 上下文 \(AgyFormat.compact(session.latestContext)) / \(AgyFormat.shortThreshold(highThreshold)) (\(pct)%)"
                }
            } else {
                button.toolTip = "AGY Usage · 暂无未归档活跃对话"
            }
        } else if let err = store.errorMessage {
            button.toolTip = "AGY Usage · \(err)"
        } else {
            button.toolTip = "AGY Usage · 正在读取本地元数据..."
        }
    }

    private func makePixelStackIcon(session: SessionPayload?, highThreshold: Int) -> NSImage {
        let iconSize = NSSize(width: 18, height: 18)
        let image = NSImage(size: iconSize, flipped: false) { [highThreshold] _ in
            let barX: CGFloat = 3.2
            let barW: CGFloat = 11.6
            let barH: CGFloat = 2.2
            let radius: CGFloat = 0.9
            let ys: [CGFloat] = [2.8, 6.2, 9.6, 13.0]

            let dimColor = NSColor.labelColor.withAlphaComponent(0.24)
            let faintColor = NSColor.labelColor.withAlphaComponent(0.16)

            enum IconMode {
                case empty
                case compacted
                case active(filled: Int, accent: NSColor)
            }

            let mode: IconMode
            if let session {
                if session.compactedPending {
                    mode = .compacted
                } else if session.bloatLevel == "high" || session.latestContext > highThreshold {
                    mode = .active(filled: 4, accent: .systemRed)
                } else if session.bloatLevel == "warn" {
                    mode = .active(filled: 3, accent: .systemOrange)
                } else {
                    let thresholdQuarter = max(1, highThreshold / 4)
                    let filledCount = session.latestContext >= thresholdQuarter ? 2 : 1
                    mode = .active(filled: filledCount, accent: .systemGreen)
                }
            } else {
                mode = .empty
            }

            for (idx, y) in ys.enumerated() {
                let rect = NSRect(x: barX, y: y, width: barW, height: barH)
                switch mode {
                case .empty:
                    dimColor.setFill()
                    NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).fill()
                case .compacted:
                    if idx == 0 {
                        let insetRect = rect.insetBy(dx: 0.6, dy: 0.35)
                        let path = NSBezierPath(roundedRect: insetRect, xRadius: radius, yRadius: radius)
                        path.lineWidth = 1.25
                        NSColor.systemBlue.setStroke()
                        path.stroke()
                    } else {
                        faintColor.setFill()
                        NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).fill()
                    }
                case .active(let filled, let accent):
                    let color = idx < filled ? accent : dimColor
                    color.setFill()
                    NSBezierPath(roundedRect: rect, xRadius: radius, yRadius: radius).fill()
                }
            }
            return true
        }
        image.isTemplate = false
        return image
    }

    @objc private func handleStatusButtonClick(_ sender: AnyObject?) {
        guard let button = statusItem.button else { return }
        let event = NSApp.currentEvent
        if event?.type == .rightMouseUp {
            showContextMenu(from: button)
            return
        }
        togglePopover(from: button)
    }

    private func togglePopover(from button: NSStatusBarButton) {
        if popover.isShown {
            popover.performClose(button)
            return
        }
        store.refresh()
        popover.show(relativeTo: button.bounds, of: button, preferredEdge: .minY)
        popover.contentViewController?.view.window?.makeKey()
        NSApp.activate(ignoringOtherApps: true)
    }

    private func showContextMenu(from button: NSStatusBarButton) {
        let menu = NSMenu()

        let refreshItem = NSMenuItem(title: "立即刷新", action: #selector(menuRefresh), keyEquivalent: "r")
        refreshItem.target = self
        menu.addItem(refreshItem)

        let costItem = NSMenuItem(title: "显示参考费用", action: #selector(menuToggleCost), keyEquivalent: "")
        costItem.target = self
        costItem.state = store.showCost ? .on : .off
        menu.addItem(costItem)

        menu.addItem(.separator())

        let quitItem = NSMenuItem(title: "退出 AgyUsageBar", action: #selector(menuQuit), keyEquivalent: "q")
        quitItem.target = self
        menu.addItem(quitItem)

        statusItem.menu = menu
        button.performClick(nil)
        statusItem.menu = nil
    }

    @objc private func menuRefresh() {
        store.refresh()
    }

    @objc private func menuToggleCost() {
        store.toggleShowCost()
    }

    @objc private func menuQuit() {
        NSApp.terminate(nil)
    }
}
