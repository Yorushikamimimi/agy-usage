import Combine
import Foundation
import SwiftUI

enum PopoverTab: String, CaseIterable, Identifiable {
    case overview = "概览"
    case stats = "统计"

    var id: String { rawValue }
}

private struct CommandSpec {
    let executable: String
    let arguments: [String]
}

private enum CommandError: LocalizedError {
    case binaryNotFound
    case nonZeroExit(Int32, String)
    case invalidOutput(String)
    case timedOut

    var errorDescription: String? {
        switch self {
        case .binaryNotFound:
            return "未找到 agy-usage 可执行文件，请检查安装路径"
        case .nonZeroExit(let code, let stderrText):
            let detail = stderrText.trimmingCharacters(in: .whitespacesAndNewlines)
            return detail.isEmpty ? "agy-usage 执行失败 (退出码 \(code))" : "agy-usage 执行失败: \(detail)"
        case .invalidOutput(let detail):
            return "解析用量数据失败: \(detail)"
        case .timedOut:
            return "agy-usage 执行超时 (超过 \(Int(UsageStore.commandTimeout)) 秒)，已终止，稍后自动重试"
        }
    }
}

@MainActor
final class UsageStore: ObservableObject {
    @Published var report: UsageReportPayload?
    @Published var isLoading: Bool = false
    @Published var errorMessage: String?
    @Published var lastUpdated: Date?
    @Published var pinnedConvId: String?
    @Published var previewConvId: String?
    @Published var selectedTab: PopoverTab = .overview
    @AppStorage("showCost") var showCost: Bool = false

    private var timer: Timer?
    private var isPopoverOpen: Bool = false
    private var pendingRefresh: Bool = false
    private var lastObservedSignature: String = ""
    private var lastForcedClosedRefresh: Date = .distantPast
    private let openRefreshInterval: TimeInterval = 2.0
    private let closedRefreshInterval: TimeInterval = 6.0
    private let closedSafetyRefreshInterval: TimeInterval = 30.0
    nonisolated static let commandTimeout: TimeInterval = 20.0

    init() {
        refresh(force: true)
        startTimer()
    }

    deinit {
        timer?.invalidate()
    }

    func setPopoverOpen(_ open: Bool) {
        guard isPopoverOpen != open else { return }
        isPopoverOpen = open
        startTimer()
        if open {
            refresh(force: true)
        }
    }

    func startTimer() {
        timer?.invalidate()
        let interval = isPopoverOpen ? openRefreshInterval : closedRefreshInterval
        timer = Timer.scheduledTimer(withTimeInterval: interval, repeats: true) { [weak self] _ in
            Task { @MainActor [weak self] in
                guard let self else { return }
                self.refresh(force: false)
            }
        }
    }

    func refresh(force: Bool = true) {
        if isLoading {
            if force {
                pendingRefresh = true
            }
            return
        }
        guard let spec = Self.resolveCommandSpec() else {
            self.errorMessage = CommandError.binaryNotFound.localizedDescription
            return
        }

        let shouldForceRun = force
        let knownDataDir = report?.dataDir ?? Self.resolveDefaultDataDir()
        let prevSignature = lastObservedSignature
        let needSafetyRefresh = Date().timeIntervalSince(lastForcedClosedRefresh) >= closedSafetyRefreshInterval

        if !shouldForceRun && !needSafetyRefresh && !prevSignature.isEmpty {
            isLoading = true
            DispatchQueue.global(qos: .utility).async { [weak self] in
                let signature = Self.computeTranscriptSignature(dataDir: knownDataDir)
                if signature == prevSignature {
                    DispatchQueue.main.async {
                        guard let self else { return }
                        self.isLoading = false
                        if self.pendingRefresh {
                            self.pendingRefresh = false
                            self.refresh(force: true)
                        }
                    }
                    return
                }
                let result = Self.runCommand(spec)
                DispatchQueue.main.async {
                    self?.handleRefreshResult(result, signature: signature)
                }
            }
            return
        }

        isLoading = true
        DispatchQueue.global(qos: .userInitiated).async { [weak self] in
            let signature = Self.computeTranscriptSignature(dataDir: knownDataDir)
            let result = Self.runCommand(spec)
            DispatchQueue.main.async {
                self?.handleRefreshResult(result, signature: signature)
            }
        }
    }

    private func handleRefreshResult(
        _ result: Result<UsageReportPayload, CommandError>,
        signature: String
    ) {
        self.isLoading = false
        if !signature.isEmpty {
            self.lastObservedSignature = signature
        }
        self.lastForcedClosedRefresh = Date()

        switch result {
        case .success(let decoded):
            self.report = decoded
            self.lastUpdated = Date()
            self.errorMessage = nil
            if let pinned = self.pinnedConvId,
               !self.visibleSessions.contains(where: { $0.convId == pinned }) {
                self.pinnedConvId = nil
            }
            if let preview = self.previewConvId,
               !self.visibleSessions.contains(where: { $0.convId == preview }) {
                self.previewConvId = nil
            }
        case .failure(let err):
            self.errorMessage = err.localizedDescription
        }

        if self.pendingRefresh {
            self.pendingRefresh = false
            self.refresh(force: true)
        }
    }

    var visibleSessions: [SessionPayload] {
        (report?.sessions ?? []).filter { !$0.archived }
    }

    var statusBarSession: SessionPayload? {
        guard let report else { return nil }
        if let pinned = pinnedConvId,
           let matched = visibleSessions.first(where: { $0.convId == pinned }) {
            return matched
        }
        if let active = report.activeSession, !active.archived {
            return active
        }
        return visibleSessions.max {
            if $0.lastActiveTs != $1.lastActiveTs {
                return $0.lastActiveTs < $1.lastActiveTs
            }
            return $0.total < $1.total
        }
    }

    var displayedSession: SessionPayload? {
        guard report != nil else { return nil }
        if let preview = previewConvId,
           let matched = visibleSessions.first(where: { $0.convId == preview }) {
            return matched
        }
        return statusBarSession
    }

    var isPreviewing: Bool {
        guard let preview = previewConvId, let displayed = displayedSession else {
            return false
        }
        return displayed.convId == preview && preview != pinnedConvId
    }

    var isPinned: Bool {
        guard !isPreviewing, let pinned = pinnedConvId, let displayed = displayedSession else {
            return false
        }
        return displayed.convId == pinned
    }

    var quickSwitchSessions: [SessionPayload] {
        let sortedByRecent = visibleSessions.sorted {
            if $0.lastActiveTs != $1.lastActiveTs {
                return $0.lastActiveTs > $1.lastActiveTs
            }
            return $0.total > $1.total
        }
        var top5 = Array(sortedByRecent.prefix(5))
        if let current = displayedSession,
           !current.archived,
           !top5.contains(where: { $0.convId == current.convId }) {
            top5.append(current)
        }
        return top5
    }

    var recentTopSessions: [SessionPayload] {
        let sortedByRecent = visibleSessions.sorted {
            if $0.lastActiveTs != $1.lastActiveTs {
                return $0.lastActiveTs > $1.lastActiveTs
            }
            return $0.total > $1.total
        }
        return Array(sortedByRecent.prefix(8))
    }

    var recent24hBloatAlerts: [ContextBloatAlertPayload] {
        guard let report else { return [] }
        let refNow = AgyFormat.parseLocalISO(report.generatedAtLocal) ?? Date()
        let cutoff = refNow.addingTimeInterval(-24 * 3600)
        return report.contextBloatAlerts.filter { item in
            guard let ts = AgyFormat.parseLocalISO(item.lastActiveLocal) else { return false }
            return cutoff <= ts && ts <= refNow
        }
    }

    var recent5hCacheMissAlerts: [CacheMissAlertPayload] {
        guard let report else { return [] }
        let refNow = AgyFormat.parseLocalISO(report.generatedAtLocal) ?? Date()
        let cutoff = refNow.addingTimeInterval(-5 * 3600)
        return report.cacheMissAlerts.filter { item in
            guard let ts = AgyFormat.parseLocalISO(item.timestampLocal) else { return false }
            return cutoff < ts && ts <= refNow
        }
    }

    func selectPreview(_ convId: String) {
        if pinnedConvId == convId {
            previewConvId = nil
            return
        }
        if pinnedConvId == nil, statusBarSession?.convId == convId {
            previewConvId = nil
            return
        }
        previewConvId = convId
    }

    func clearPreview() {
        previewConvId = nil
    }

    func enableAutoFollow() {
        pinnedConvId = nil
        previewConvId = nil
    }

    func togglePin() {
        if isPinned {
            pinnedConvId = nil
            previewConvId = nil
        } else if let current = displayedSession {
            pinnedConvId = current.convId
            previewConvId = nil
        }
    }

    func toggleShowCost() {
        objectWillChange.send()
        showCost.toggle()
    }

    nonisolated private static func resolveDefaultDataDir() -> String {
        let env = ProcessInfo.processInfo.environment
        if let overrideDir = env["AGY_DATA_DIR"]?.trimmingCharacters(in: .whitespacesAndNewlines),
           !overrideDir.isEmpty {
            return (overrideDir as NSString).expandingTildeInPath
        }
        return NSHomeDirectory() + "/.gemini/antigravity/brain"
    }

    nonisolated private static func computeTranscriptSignature(dataDir: String) -> String {
        let fm = FileManager.default
        let rootURL = URL(fileURLWithPath: dataDir, isDirectory: true)
        guard let entries = try? fm.contentsOfDirectory(
            at: rootURL,
            includingPropertiesForKeys: [.isDirectoryKey],
            options: [.skipsHiddenFiles]
        ) else {
            return ""
        }

        var count = 0
        var maxMtime: TimeInterval = 0
        var totalSize: UInt64 = 0

        for entry in entries {
            let isDir = (try? entry.resourceValues(forKeys: [.isDirectoryKey]).isDirectory) ?? false
            if !isDir {
                continue
            }
            let transcriptPath = entry
                .appendingPathComponent(".system_generated", isDirectory: true)
                .appendingPathComponent("logs", isDirectory: true)
                .appendingPathComponent("transcript.jsonl", isDirectory: false)
                .path
            guard fm.fileExists(atPath: transcriptPath),
                  let attrs = try? fm.attributesOfItem(atPath: transcriptPath) else {
                continue
            }
            count += 1
            if let mtime = (attrs[.modificationDate] as? Date)?.timeIntervalSince1970,
               mtime > maxMtime {
                maxMtime = mtime
            }
            if let size = attrs[.size] as? NSNumber {
                totalSize &+= size.uint64Value
            }
        }

        let parentDir = rootURL.deletingLastPathComponent()
        var dbParts: [String] = []
        for fileName in ["conversation_summaries.db", "conversation_summaries.db-wal"] {
            let dbFilePath = parentDir.appendingPathComponent(fileName, isDirectory: false).path
            if let attrs = try? fm.attributesOfItem(atPath: dbFilePath) {
                let mtimeMs = Int64((((attrs[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0) * 1000.0).rounded())
                let sizeVal = (attrs[.size] as? NSNumber)?.uint64Value ?? 0
                dbParts.append("\(mtimeMs):\(sizeVal)")
            } else {
                dbParts.append("0:0")
            }
        }
        return "\(count)|\(Int64((maxMtime * 1000.0).rounded()))|\(totalSize)|\(dbParts.joined(separator: ","))"
    }

    nonisolated private static func resolveCommandSpec() -> CommandSpec? {
        let fm = FileManager.default
        let env = ProcessInfo.processInfo.environment

        if let envBin = env["AGY_USAGE_BIN"], !envBin.isEmpty, fm.isExecutableFile(atPath: envBin) {
            return CommandSpec(executable: envBin, arguments: ["--json", "--compact"])
        }

        if let plistBin = Bundle.main.object(forInfoDictionaryKey: "AgyUsageExecutable") as? String,
           !plistBin.isEmpty,
           fm.isExecutableFile(atPath: plistBin) {
            return CommandSpec(executable: plistBin, arguments: ["--json", "--compact"])
        }

        let fallbackBins = [
            NSHomeDirectory() + "/.local/share/mise/shims/agy-usage",
            "/usr/local/bin/agy-usage",
            "/opt/homebrew/bin/agy-usage",
        ]
        for candidate in fallbackBins where fm.isExecutableFile(atPath: candidate) {
            return CommandSpec(executable: candidate, arguments: ["--json", "--compact"])
        }

        if let pyBin = Bundle.main.object(forInfoDictionaryKey: "AgyUsagePythonExecutable") as? String,
           !pyBin.isEmpty,
           fm.isExecutableFile(atPath: pyBin) {
            return CommandSpec(executable: pyBin, arguments: ["-m", "agy_usage", "--json", "--compact"])
        }

        return nil
    }

    nonisolated private static func runCommand(_ spec: CommandSpec) -> Result<UsageReportPayload, CommandError> {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: spec.executable)
        process.arguments = spec.arguments

        let stdoutPipe = Pipe()
        let stderrPipe = Pipe()
        process.standardOutput = stdoutPipe
        process.standardError = stderrPipe
        process.standardInput = FileHandle.nullDevice

        do {
            try process.run()
        } catch {
            return .failure(.invalidOutput(error.localizedDescription))
        }

        let group = DispatchGroup()
        var stdoutData = Data()
        var stderrData = Data()

        group.enter()
        DispatchQueue.global(qos: .userInitiated).async {
            stdoutData = stdoutPipe.fileHandleForReading.readDataToEndOfFile()
            group.leave()
        }

        group.enter()
        DispatchQueue.global(qos: .userInitiated).async {
            stderrData = stderrPipe.fileHandleForReading.readDataToEndOfFile()
            group.leave()
        }

        if group.wait(timeout: .now() + commandTimeout) == .timedOut {
            process.terminate()
            _ = group.wait(timeout: .now() + 2.0)
            return .failure(.timedOut)
        }
        process.waitUntilExit()

        guard process.terminationStatus == 0 else {
            let errStr = String(data: stderrData, encoding: .utf8) ?? ""
            return .failure(.nonZeroExit(process.terminationStatus, errStr))
        }

        do {
            let decoded = try JSONDecoder().decode(UsageReportPayload.self, from: stdoutData)
            return .success(decoded)
        } catch {
            return .failure(.invalidOutput(error.localizedDescription))
        }
    }
}
