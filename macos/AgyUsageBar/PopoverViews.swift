import AppKit
import SwiftUI

struct PopoverRootView: View {
    @ObservedObject var store: UsageStore

    var body: some View {
        VStack(spacing: 0) {
            HeaderBarView(store: store)
                .padding(.horizontal, 14)
                .padding(.top, 10)
                .padding(.bottom, 8)

            Divider()
                .opacity(0.6)

            if let report = store.report {
                if report.summary.steps == 0 {
                    EmptyReportView(report: report, onRefresh: { store.refresh() })
                        .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    ScrollView(.vertical, showsIndicators: true) {
                        VStack(spacing: 8) {
                            if let err = store.errorMessage {
                                ErrorBannerView(message: err, onRetry: { store.refresh() })
                            }
                            if store.selectedTab == .overview {
                                OverviewTabView(store: store, report: report)
                            } else {
                                StatsTabView(store: store, report: report)
                            }
                        }
                        .padding(.horizontal, 14)
                        .padding(.vertical, 9)
                    }
                }
            } else if let err = store.errorMessage {
                ErrorStateView(message: err, onRetry: { store.refresh() })
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                VStack(spacing: 10) {
                    ProgressView()
                        .controlSize(.regular)
                    Text("正在读取本地元数据...")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }

            Divider()
                .opacity(0.6)

            FooterBarView(store: store)
                .padding(.horizontal, 14)
                .padding(.vertical, 7)
        }
        .frame(width: 404, height: 448)
        .background(.ultraThinMaterial)
    }
}

private struct PixelStackMiniIcon: View {
    var body: some View {
        VStack(spacing: 1.8) {
            RoundedRectangle(cornerRadius: 0.7)
                .fill(Color.primary.opacity(0.24))
                .frame(width: 11, height: 1.8)
            RoundedRectangle(cornerRadius: 0.7)
                .fill(Color.primary.opacity(0.24))
                .frame(width: 11, height: 1.8)
            RoundedRectangle(cornerRadius: 0.7)
                .fill(Color.teal)
                .frame(width: 11, height: 1.8)
            RoundedRectangle(cornerRadius: 0.7)
                .fill(Color.teal)
                .frame(width: 11, height: 1.8)
        }
        .frame(width: 13, height: 13)
    }
}

private struct HeaderBarView: View {
    @ObservedObject var store: UsageStore

    private var pinPillIcon: String {
        if store.isPinned { return "pin.fill" }
        if store.isPreviewing { return "eye.fill" }
        return "scope"
    }

    private var pinPillText: String {
        if store.isPinned { return "已固定" }
        if store.isPreviewing { return "临时查看 · 固定" }
        return "自动跟随"
    }

    private var pinPillColor: Color {
        if store.isPinned { return .orange }
        if store.isPreviewing { return .blue }
        return .teal
    }

    private var pinPillHelp: String {
        if store.isPinned {
            return "已固定当前对话，点击恢复自动跟随最新活跃对话"
        }
        if store.isPreviewing {
            return "正在临时查看该对话（关闭弹窗自动恢复），点击固定锁住它"
        }
        return "正在自动跟随最新活跃对话，点击固定当前对话"
    }

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 6) {
                PixelStackMiniIcon()
                Text("AGY Usage")
                    .font(.system(size: 13, weight: .semibold))
            }

            Button {
                store.togglePin()
            } label: {
                HStack(spacing: 3) {
                    Image(systemName: pinPillIcon)
                        .font(.system(size: 9.5, weight: .semibold))
                    Text(pinPillText)
                        .font(.system(size: 10.5, weight: .medium))
                }
                .padding(.horizontal, 7)
                .padding(.vertical, 3)
                .background(
                    Capsule()
                        .fill(pinPillColor.opacity(0.14))
                )
                .foregroundStyle(pinPillColor)
            }
            .buttonStyle(.plain)
            .help(pinPillHelp)

            Spacer()

            Picker("", selection: $store.selectedTab) {
                ForEach(PopoverTab.allCases) { tab in
                    Text(tab.rawValue).tag(tab)
                }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .frame(width: 104)

            Button {
                store.refresh()
            } label: {
                Image(systemName: "arrow.clockwise")
                    .font(.system(size: 12, weight: .medium))
                    .foregroundStyle(store.isLoading ? .secondary : .primary)
                    .frame(width: 24, height: 24)
            }
            .buttonStyle(.plain)
            .disabled(store.isLoading)
            .help("立即刷新")

            Menu {
                Button {
                    store.toggleShowCost()
                } label: {
                    HStack {
                        Text("显示参考费用")
                        if store.showCost {
                            Image(systemName: "checkmark")
                        }
                    }
                }

                Button("打开本地配置目录") {
                    openConfigDirectory()
                }

                Divider()

                Button("退出 AgyUsageBar") {
                    NSApp.terminate(nil)
                }
            } label: {
                Image(systemName: "ellipsis.circle")
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(.secondary)
                    .frame(width: 24, height: 24)
            }
            .menuStyle(.borderlessButton)
            .menuIndicator(.hidden)
            .fixedSize()
        }
    }

    private func openConfigDirectory() {
        let dirPath = NSHomeDirectory() + "/.config/agy-usage"
        let dirURL = URL(fileURLWithPath: dirPath, isDirectory: true)
        if !FileManager.default.fileExists(atPath: dirPath) {
            try? FileManager.default.createDirectory(at: dirURL, withIntermediateDirectories: true)
        }
        NSWorkspace.shared.open(dirURL)
    }
}

private struct OverviewTabView: View {
    @ObservedObject var store: UsageStore
    let report: UsageReportPayload

    var body: some View {
        VStack(spacing: 8) {
            if !store.quickSwitchSessions.isEmpty {
                QuickSwitcherStrip(store: store, report: report)
            }

            if let session = store.displayedSession {
                SessionFocusCard(
                    session: session,
                    highThreshold: report.contextHighThreshold,
                    isPinned: store.isPinned,
                    isPreviewing: store.isPreviewing,
                    showCost: store.showCost
                )
            } else {
                CardSurface {
                    Text("暂无未归档活跃对话（已归档对话仍计入下方历史总账）")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
            }

            PeriodSummaryPair(
                last7d: report.last7d,
                summary: report.summary,
                totalConversations: report.totalConversations,
                showCost: store.showCost
            )

            HealthAlertsCard(
                store: store,
                bloatAlerts: store.recent24hBloatAlerts,
                missAlerts: store.recent5hCacheMissAlerts,
                totalMiss5h: report.recent5hCacheMissCount,
                totalBloat24h: report.recent24hBloatCount
            )
        }
    }
}

private struct QuickSwitcherStrip: View {
    @ObservedObject var store: UsageStore
    let report: UsageReportPayload

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 6) {
                if store.isPinned || store.isPreviewing {
                    Button {
                        store.enableAutoFollow()
                    } label: {
                        HStack(spacing: 3) {
                            Image(systemName: "arrow.uturn.backward")
                                .font(.system(size: 9.5, weight: .semibold))
                            Text("自动")
                                .font(.system(size: 11, weight: .medium))
                        }
                        .padding(.horizontal, 8)
                        .padding(.vertical, 4.5)
                        .background(
                            Capsule()
                                .fill(Color.primary.opacity(0.06))
                        )
                        .overlay(
                            Capsule()
                                .strokeBorder(Color.primary.opacity(0.12), lineWidth: 0.75)
                        )
                    }
                    .buttonStyle(.plain)
                    .help("切回自动跟随最新活跃对话")
                }

                ForEach(store.quickSwitchSessions) { sess in
                    let isSelected = store.displayedSession?.convId == sess.convId
                    let badgeText = sess.shortContextBadge(highThreshold: report.contextHighThreshold)
                    Button {
                        store.selectPreview(sess.convId)
                    } label: {
                        HStack(spacing: 5) {
                            Circle()
                                .fill(StyleColor.bloat(sess.bloatLevel))
                                .frame(width: 6, height: 6)
                            Text(AgyFormat.trunc(sess.displayName, maxChars: 11))
                                .font(.system(size: 11, weight: isSelected ? .semibold : .regular))
                                .lineLimit(1)
                            Text(badgeText)
                                .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                .foregroundStyle(isSelected ? .primary : .secondary)
                        }
                        .padding(.horizontal, 9)
                        .padding(.vertical, 4.5)
                        .background(
                            Capsule()
                                .fill(isSelected ? Color.accentColor.opacity(0.16) : Color.primary.opacity(0.05))
                        )
                        .overlay(
                            Capsule()
                                .strokeBorder(
                                    isSelected ? Color.accentColor.opacity(0.65) : Color.primary.opacity(0.10),
                                    lineWidth: isSelected ? 1.1 : 0.7
                                )
                        )
                    }
                    .buttonStyle(.plain)
                    .help(
                        sess.compactedPending
                            ? "\(sess.displayName) (\(sess.shortId)) · 已压缩（待下轮更新）"
                            : "\(sess.displayName) (\(sess.shortId)) · 上下文 \(AgyFormat.compact(sess.latestContext))"
                    )
                }
            }
            .padding(.vertical, 1)
        }
    }
}

private struct SessionFocusCard: View {
    let session: SessionPayload
    let highThreshold: Int
    let isPinned: Bool
    let isPreviewing: Bool
    let showCost: Bool

    var body: some View {
        let cap = max(1, highThreshold)
        let pct = session.contextPercent(highThreshold: cap)
        let isOver = session.isOverSuggestedLine(highThreshold: cap)
        let statusColor = StyleColor.bloat(session.bloatLevel)

        CardSurface {
            VStack(alignment: .leading, spacing: 7) {
                HStack(alignment: .center, spacing: 6) {
                    Circle()
                        .fill(statusColor)
                        .frame(width: 7, height: 7)
                    Text(session.displayName)
                        .font(.system(size: 13.5, weight: .semibold))
                        .lineLimit(1)
                        .truncationMode(.tail)
                        .help("\(session.displayName) · UUID \(session.convId)")

                    Spacer(minLength: 4)

                    Text("\(AgyFormat.relativeTime(session.lastActiveLocal)) · \(session.steps) 轮")
                        .font(.system(size: 10.5).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }

                HStack(spacing: 6) {
                    let modelLabel = AgyFormat.model(session.effectiveModel)
                    let modelText = AgyFormat.contextWindow(session.modelContextWindow).map {
                        "\(modelLabel) · \($0)"
                    } ?? modelLabel
                    let multiModelTip = session.distinctKnownModels.count > 1
                        ? "最近一轮: \(modelLabel)\n本对话混用模型: \(session.distinctKnownModels.joined(separator: "、"))"
                        : "当前模型: \(modelLabel)"

                    Text(modelText)
                        .font(.system(size: 10, weight: .medium))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        .padding(.horizontal, 6)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(Color.primary.opacity(0.06)))
                        .help(multiModelTip)

                    if session.otherModelsCount > 0 {
                        Text("+\(session.otherModelsCount)")
                            .font(.system(size: 9.5, weight: .medium).monospacedDigit())
                            .foregroundStyle(.secondary)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 2)
                            .background(Capsule().fill(Color.primary.opacity(0.06)))
                            .help("本对话混用多个底层模型（如 Orchestrator 接力或中途切换）：\(session.distinctKnownModels.joined(separator: "、"))")
                    }

                    Text(session.shortId)
                        .font(.system(size: 10, design: .monospaced))
                        .foregroundStyle(.tertiary)

                    if isPinned {
                        Text("已固定")
                            .font(.system(size: 9.5, weight: .medium))
                            .foregroundStyle(.orange)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1.5)
                            .background(Capsule().fill(Color.orange.opacity(0.14)))
                    } else if isPreviewing {
                        Text("临时查看")
                            .font(.system(size: 9.5, weight: .medium))
                            .foregroundStyle(.blue)
                            .padding(.horizontal, 5)
                            .padding(.vertical, 1.5)
                            .background(Capsule().fill(Color.blue.opacity(0.14)))
                    }

                    Spacer()
                }

                HStack(alignment: .firstTextBaseline) {
                    if session.compactedPending {
                        HStack(alignment: .firstTextBaseline, spacing: 5) {
                            Text("已压缩")
                                .font(.system(size: 17, weight: .bold))
                                .foregroundStyle(.blue)
                            Text("· 待下轮更新")
                                .font(.system(size: 11.5))
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text("压缩前 \(AgyFormat.compact(session.latestContext))")
                            .font(.system(size: 11).monospacedDigit())
                            .foregroundStyle(.secondary)
                    } else if isOver {
                        HStack(alignment: .firstTextBaseline, spacing: 4) {
                            Text(AgyFormat.compact(session.latestContext))
                                .font(.system(size: 18, weight: .bold).monospacedDigit())
                                .foregroundStyle(.red)
                            Text("/ \(AgyFormat.shortThreshold(cap)) 建议线")
                                .font(.system(size: 11.5).monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(">\(AgyFormat.shortThreshold(cap))")
                            .font(.system(size: 16, weight: .bold).monospacedDigit())
                            .foregroundStyle(.red)
                    } else {
                        HStack(alignment: .firstTextBaseline, spacing: 4) {
                            Text(AgyFormat.compact(session.latestContext))
                                .font(.system(size: 18, weight: .bold).monospacedDigit())
                            Text("/ \(AgyFormat.shortThreshold(cap)) 建议线")
                                .font(.system(size: 11.5).monospacedDigit())
                                .foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text("\(pct)%")
                            .font(.system(size: 18, weight: .bold).monospacedDigit())
                            .foregroundStyle(statusColor)
                    }
                }

                PixelContextProgressBar(
                    latestContext: session.latestContext,
                    highThreshold: cap,
                    isCompactedPending: session.compactedPending,
                    fillColor: statusColor
                )

                if let trace = session.contextTrace, trace.count >= 2 {
                    ContextSparkline(
                        convId: session.convId,
                        points: trace.compactMap(ContextTracePoint.init),
                        highThreshold: cap,
                        lineColor: statusColor
                    )
                }

                HStack {
                    Text(bloatAdviceText(session.bloatLevel))
                        .font(.system(size: 10.5, weight: .semibold))
                        .foregroundStyle(statusColor)
                        .padding(.horizontal, 7)
                        .padding(.vertical, 2)
                        .background(Capsule().fill(statusColor.opacity(0.14)))

                    Spacer()

                    Text("20 格 = \(AgyFormat.shortThreshold(cap)) 建议线")
                        .font(.system(size: 10).monospacedDigit())
                        .foregroundStyle(.tertiary)
                }

                Divider().opacity(0.5)

                HStack(spacing: 0) {
                    MetricCell(label: "本对话累计", value: AgyFormat.compact(session.total))
                    MetricCell(
                        label: "最新缓存命中",
                        value: AgyFormat.pct(session.latestCacheHitRate),
                        valueColor: StyleColor.hitRate(session.latestCacheHitRate)
                    )
                }

                HStack(spacing: 4) {
                    Text(
                        "未缓存 \(AgyFormat.compact(session.uncachedInput)) · 缓存复用 \(AgyFormat.compact(session.cacheRead)) · 输出 \(AgyFormat.compact(session.output))"
                    )
                    .font(.system(size: 10).monospacedDigit())
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                    .truncationMode(.tail)

                    if showCost, let usd = session.estimatedCostUsd {
                        Spacer(minLength: 4)
                        Text(AgyFormat.usd(usd))
                            .font(.system(size: 10, weight: .medium).monospacedDigit())
                            .foregroundStyle(.purple)
                    }
                }
            }
        }
    }

    private func bloatAdviceText(_ level: String) -> String {
        switch level {
        case "compacted":
            return "已压缩 · 等待下轮回复更新"
        case "high":
            return "已超建议线 · 建议 /compact 或新开对话"
        case "warn":
            return "偏大 · 可考虑 /compact"
        default:
            return "正常 · 上下文充裕"
        }
    }
}

private struct PeriodSummaryPair: View {
    let last7d: TokenStatsPayload
    let summary: TokenStatsPayload
    let totalConversations: Int
    let showCost: Bool

    var body: some View {
        HStack(spacing: 10) {
            CardSurface {
                VStack(alignment: .leading, spacing: 5) {
                    Text("近 7 天")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                    Text(AgyFormat.compact(last7d.total))
                        .font(.system(size: 15, weight: .bold).monospacedDigit())
                    Text("\(AgyFormat.intStr(last7d.steps)) 轮 · 命中 \(AgyFormat.pct(last7d.cacheHitRate))")
                        .font(.system(size: 10).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    if showCost, let usd = last7d.estimatedCostUsd {
                        Text("参考 \(AgyFormat.usd(usd))")
                            .font(.system(size: 10).monospacedDigit())
                            .foregroundStyle(.purple)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }

            CardSurface {
                VStack(alignment: .leading, spacing: 5) {
                    Text("历史累计")
                        .font(.system(size: 11, weight: .semibold))
                        .foregroundStyle(.secondary)
                    Text(AgyFormat.compact(summary.total))
                        .font(.system(size: 15, weight: .bold).monospacedDigit())
                    Text("\(totalConversations) 对话 · \(AgyFormat.intStr(summary.steps)) 轮")
                        .font(.system(size: 10).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    if showCost, let saved = summary.cacheSavedUsd {
                        Text("缓存省 \(AgyFormat.usd(saved))")
                            .font(.system(size: 10).monospacedDigit())
                            .foregroundStyle(.purple)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
        }
    }
}

private struct HealthAlertsCard: View {
    @ObservedObject var store: UsageStore
    let bloatAlerts: [ContextBloatAlertPayload]
    let missAlerts: [CacheMissAlertPayload]
    let totalMiss5h: Int
    let totalBloat24h: Int

    var body: some View {
        CardSurface {
            if bloatAlerts.isEmpty && missAlerts.isEmpty {
                HStack(spacing: 7) {
                    Image(systemName: "checkmark.circle.fill")
                        .font(.system(size: 13))
                        .foregroundStyle(.green)
                    Text("近期运行健康 · 24h 无膨胀对话，5h 无异常缓存失效")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                    Spacer()
                }
            } else {
                VStack(alignment: .leading, spacing: 7) {
                    HStack {
                        Label("近期健康提醒", systemImage: "exclamationmark.triangle.fill")
                            .font(.system(size: 11.5, weight: .semibold))
                            .foregroundStyle(.orange)
                        Spacer()
                        Text("5h 失效 \(totalMiss5h) · 24h 膨胀 \(totalBloat24h)")
                            .font(.system(size: 10).monospacedDigit())
                            .foregroundStyle(.secondary)
                    }

                    ForEach(Array(bloatAlerts.prefix(2).enumerated()), id: \.offset) { _, item in
                        Button {
                            store.selectPreview(item.convId)
                        } label: {
                            HStack(spacing: 6) {
                                Text(item.level == "high" ? "超线" : "偏大")
                                    .font(.system(size: 9.5, weight: .semibold))
                                    .foregroundStyle(item.level == "high" ? Color.red : Color.orange)
                                    .padding(.horizontal, 5)
                                    .padding(.vertical, 1.5)
                                    .background(
                                        Capsule().fill((item.level == "high" ? Color.red : Color.orange).opacity(0.14))
                                    )
                                Text(AgyFormat.trunc(item.displayName, maxChars: 14))
                                    .font(.system(size: 11, weight: .medium))
                                    .lineLimit(1)
                                Spacer()
                                Text(AgyFormat.compact(item.latestContext))
                                    .font(.system(size: 10.5).monospacedDigit())
                                    .foregroundStyle(.secondary)
                                Image(systemName: "chevron.right")
                                    .font(.system(size: 9))
                                    .foregroundStyle(.tertiary)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .help("点击临时查看该对话")
                    }

                    ForEach(Array(missAlerts.prefix(2).enumerated()), id: \.offset) { _, item in
                        Button {
                            store.selectPreview(item.convId)
                        } label: {
                            HStack(spacing: 6) {
                                Text("失效")
                                    .font(.system(size: 9.5, weight: .semibold))
                                    .foregroundStyle(.red)
                                    .padding(.horizontal, 5)
                                    .padding(.vertical, 1.5)
                                    .background(Capsule().fill(Color.red.opacity(0.14)))
                                Text("\(AgyFormat.trunc(item.displayName, maxChars: 12)) T\(item.plannerTurnIndex)")
                                    .font(.system(size: 11, weight: .medium))
                                    .lineLimit(1)
                                Spacer()
                                Text("\(AgyFormat.compact(item.stepContext)) · \(AgyFormat.pct(item.cacheHitRate))")
                                    .font(.system(size: 10).monospacedDigit())
                                    .foregroundStyle(.secondary)
                            }
                            .contentShape(Rectangle())
                        }
                        .buttonStyle(.plain)
                        .help("点击临时查看该对话")
                    }
                }
            }
        }
    }
}

private struct StatsTabView: View {
    @ObservedObject var store: UsageStore
    let report: UsageReportPayload

    var body: some View {
        VStack(spacing: 10) {
            Trends7dCard(buckets: report.trends7d, showCost: store.showCost)
            if let hourly = report.hourly7d, hourly.count == report.trends7d.count, !hourly.isEmpty {
                HourlyHeatmapCard(rows: hourly, dayLabels: report.trends7d.map(\.label))
            }
            ModelsCard(models: report.models, showCost: store.showCost)
            RecentSessionsCard(
                store: store,
                sessions: store.recentTopSessions,
                highThreshold: report.contextHighThreshold,
                showCost: store.showCost
            )
        }
    }
}

private struct Trends7dCard: View {
    let buckets: [TrendBucketPayload]
    let showCost: Bool

    var body: some View {
        let maxTotal = buckets.map(\.total).max() ?? 0

        CardSurface {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("近 7 天用量趋势")
                        .font(.system(size: 12, weight: .semibold))
                    Spacer()
                    Text("本地自然日")
                        .font(.system(size: 10))
                        .foregroundStyle(.tertiary)
                }

                VStack(spacing: 6) {
                    ForEach(buckets) { b in
                        let ratio = maxTotal > 0 ? Double(b.total) / Double(maxTotal) : 0.0
                        let isPeak = maxTotal > 0 && b.total == maxTotal

                        HStack(spacing: 8) {
                            Text(shortDayLabel(b.label))
                                .font(.system(size: 10.5).monospacedDigit())
                                .foregroundStyle(.secondary)
                                .frame(width: 68, alignment: .leading)

                            GeometryReader { geo in
                                ZStack(alignment: .leading) {
                                    Capsule()
                                        .fill(Color.primary.opacity(0.05))
                                    if b.total > 0 {
                                        Capsule()
                                            .fill(isPeak ? Color.teal : Color.teal.opacity(0.68))
                                            .frame(width: max(4, geo.size.width * CGFloat(ratio)))
                                    }
                                }
                            }
                            .frame(height: 7)

                            Text(AgyFormat.compact(b.total))
                                .font(.system(size: 10.5, weight: isPeak ? .semibold : .regular).monospacedDigit())
                                .frame(width: 74, alignment: .trailing)

                            Text(pctLabel(b.total, ratio: ratio))
                                .font(.system(size: 10, weight: isPeak ? .semibold : .regular).monospacedDigit())
                                .foregroundStyle(isPeak ? Color.teal : .secondary)
                                .frame(width: 32, alignment: .trailing)

                            if showCost, let usd = b.estimatedCostUsd {
                                Text(AgyFormat.usd(usd))
                                    .font(.system(size: 10).monospacedDigit())
                                    .foregroundStyle(.purple)
                                    .frame(width: 48, alignment: .trailing)
                            }
                        }
                    }
                }

                Text(
                    maxTotal > 0
                        ? "注: 以本表峰值总计 (\(AgyFormat.compact(maxTotal))) 为 100%，仅横向对比相对用量，非额度上限"
                        : "注: 近 7 天暂无用量记录"
                )
                .font(.system(size: 9.5))
                .foregroundStyle(.tertiary)
            }
        }
    }

    private func shortDayLabel(_ raw: String) -> String {
        // Input format: "2026-11-23 (周一)" -> "11-23 周一"
        if raw.count >= 14 {
            let mmddStart = raw.index(raw.startIndex, offsetBy: 5)
            let mmddEnd = raw.index(raw.startIndex, offsetBy: 10)
            let mmdd = raw[mmddStart..<mmddEnd]
            if let openParen = raw.firstIndex(of: "("), let closeParen = raw.firstIndex(of: ")") {
                let weekday = raw[raw.index(after: openParen)..<closeParen]
                return "\(mmdd) \(weekday)"
            }
            return String(mmdd)
        }
        return raw
    }

    private func pctLabel(_ total: Int, ratio: Double) -> String {
        if total <= 0 { return "-" }
        if ratio < 0.005 { return "<1%" }
        return "\(Int((ratio * 100.0).rounded()))%"
    }
}

private struct ModelsCard: View {
    let models: [ModelStatsPayload]
    let showCost: Bool

    var body: some View {
        CardSurface {
            VStack(alignment: .leading, spacing: 8) {
                Text("按模型分拆用量")
                    .font(.system(size: 12, weight: .semibold))

                ForEach(models) { m in
                    HStack(spacing: 6) {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(AgyFormat.model(m.model))
                                .font(.system(size: 11, weight: .medium))
                                .lineLimit(1)
                            Text("\(m.conversations) 对话 · \(AgyFormat.intStr(m.steps)) 轮")
                                .font(.system(size: 9.5).monospacedDigit())
                                .foregroundStyle(.secondary)
                        }

                        Spacer()

                        VStack(alignment: .trailing, spacing: 2) {
                            Text(AgyFormat.compact(m.total))
                                .font(.system(size: 11, weight: .semibold).monospacedDigit())
                            HStack(spacing: 5) {
                                Text("命中 \(AgyFormat.pct(m.cacheHitRate))")
                                    .foregroundStyle(StyleColor.hitRate(m.cacheHitRate))
                                if showCost, let usd = m.estimatedCostUsd {
                                    Text(AgyFormat.usd(usd))
                                        .foregroundStyle(.purple)
                                }
                            }
                            .font(.system(size: 9.5).monospacedDigit())
                        }
                    }
                    if m.id != models.last?.id {
                        Divider().opacity(0.4)
                    }
                }
            }
        }
    }
}

private struct RecentSessionsCard: View {
    @ObservedObject var store: UsageStore
    let sessions: [SessionPayload]
    let highThreshold: Int
    let showCost: Bool

    var body: some View {
        CardSurface {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    Text("最近活跃对话 Top \(sessions.count)")
                        .font(.system(size: 12, weight: .semibold))
                    Spacer()
                    Text("点击临时查看")
                        .font(.system(size: 10))
                        .foregroundStyle(.tertiary)
                }

                if sessions.isEmpty {
                    Text("暂无未归档对话")
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                        .padding(.vertical, 4)
                }

                ForEach(sessions) { sess in
                    let isSelected = store.displayedSession?.convId == sess.convId
                    let pct = sess.contextPercent(highThreshold: highThreshold)
                    let modelSuffix = sess.otherModelsCount > 0 ? " (+\(sess.otherModelsCount))" : ""
                    let rowTip = sess.distinctKnownModels.count > 1
                        ? "混用模型: \(sess.distinctKnownModels.joined(separator: "、")) · 点击临时查看"
                        : "点击临时查看该对话"

                    Button {
                        store.selectPreview(sess.convId)
                        store.selectedTab = .overview
                    } label: {
                        HStack(spacing: 7) {
                            Circle()
                                .fill(StyleColor.bloat(sess.bloatLevel))
                                .frame(width: 6.5, height: 6.5)

                            VStack(alignment: .leading, spacing: 2) {
                                HStack(spacing: 4) {
                                    Text(sess.displayName)
                                        .font(.system(size: 11.5, weight: isSelected ? .semibold : .medium))
                                        .lineLimit(1)
                                    if isSelected {
                                        Text("当前")
                                            .font(.system(size: 9, weight: .medium))
                                            .foregroundStyle(Color.accentColor)
                                            .padding(.horizontal, 4)
                                            .padding(.vertical, 1)
                                            .background(Capsule().fill(Color.accentColor.opacity(0.14)))
                                    }
                                }
                                Text("\(AgyFormat.model(sess.effectiveModel))\(modelSuffix) · \(sess.steps) 轮 · \(AgyFormat.relativeTime(sess.lastActiveLocal))")
                                    .font(.system(size: 9.5).monospacedDigit())
                                    .foregroundStyle(.secondary)
                                    .lineLimit(1)
                            }

                            Spacer(minLength: 4)

                            VStack(alignment: .trailing, spacing: 2) {
                                if sess.compactedPending {
                                    Text("已压缩")
                                        .font(.system(size: 10.5, weight: .medium))
                                        .foregroundStyle(.blue)
                                } else if sess.isOverSuggestedLine(highThreshold: highThreshold) {
                                    Text("\(AgyFormat.compact(sess.latestContext)) · 超线")
                                        .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                        .foregroundStyle(.red)
                                } else {
                                    Text("\(AgyFormat.compact(sess.latestContext)) (\(pct)%)")
                                        .font(.system(size: 10.5, weight: .medium).monospacedDigit())
                                        .foregroundStyle(StyleColor.bloat(sess.bloatLevel))
                                }
                                HStack(spacing: 5) {
                                    Text(AgyFormat.compact(sess.total))
                                        .foregroundStyle(.secondary)
                                    Text(AgyFormat.pct(sess.cacheHitRate))
                                        .foregroundStyle(StyleColor.hitRate(sess.cacheHitRate))
                                    if showCost, let usd = sess.estimatedCostUsd {
                                        Text(AgyFormat.usd(usd))
                                            .foregroundStyle(.purple)
                                    }
                                }
                                .font(.system(size: 9.5).monospacedDigit())
                            }
                        }
                        .padding(.vertical, 3)
                        .contentShape(Rectangle())
                    }
                    .buttonStyle(.plain)
                    .help(rowTip)

                    if sess.id != sessions.last?.id {
                        Divider().opacity(0.4)
                    }
                }
            }
        }
    }
}

private struct FooterBarView: View {
    @ObservedObject var store: UsageStore

    var body: some View {
        HStack {
            if store.isLoading {
                Text("正在同步本地日志...")
                    .foregroundStyle(.secondary)
            } else if let updated = store.lastUpdated {
                Text("更新于 \(AgyFormat.timeHMS(updated))")
                    .foregroundStyle(.secondary)
            } else {
                Text("等待数据")
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Text("纯本地只读 (零正文 / 零网络)")
                .foregroundStyle(.tertiary)
        }
        .font(.system(size: 10).monospacedDigit())
    }
}

struct ContextTracePoint {
    let turn: Int
    let context: Int
    let isMiss: Bool

    init?(_ raw: [Int]) {
        guard raw.count >= 3 else { return nil }
        turn = raw[0]
        context = raw[1]
        isMiss = raw[2] != 0
    }
}

/// View-local UI state kept in an ObservableObject: the command-line `swiftc` build has no
/// SwiftUI macro plugin, so `@State` (a macro in current SDKs) is unavailable here.
private final class SparklineUIState: ObservableObject {
    @Published var drawProgress: CGFloat = 0
    @Published var hoverIndex: Int?
}

private final class HeatmapUIState: ObservableObject {
    @Published var hoverCell: Int?  // day * 24 + hour
    @Published var appeared = false
}

/// Context size of the last N turns, scaled so the suggested-compact line sits near the top.
private struct ContextSparkline: View {
    let convId: String
    let points: [ContextTracePoint]
    let highThreshold: Int
    let lineColor: Color

    @StateObject private var ui = SparklineUIState()

    private let chartHeight: CGFloat = 40
    private let pad: CGFloat = 3

    var body: some View {
        let maxCtx = points.map(\.context).max() ?? 0
        let domain = Double(max(highThreshold, maxCtx, 1)) * 1.05
        let missCount = points.filter(\.isMiss).count
        let avgGrowth = points.count >= 2
            ? (points.last!.context - points.first!.context) / (points.count - 1)
            : 0

        VStack(alignment: .leading, spacing: 3) {
            HStack(spacing: 4) {
                Text(hoverCaption ?? "最近 \(points.count) 轮上下文")
                    .font(.system(size: 10).monospacedDigit())
                    .foregroundStyle(ui.hoverIndex == nil ? .tertiary : .secondary)
                    .lineLimit(1)
                Spacer(minLength: 4)
                Text("每轮约 \(avgGrowth >= 0 ? "+" : "")\(AgyFormat.compact(avgGrowth))")
                    .font(.system(size: 10).monospacedDigit())
                    .foregroundStyle(.tertiary)
                if missCount > 0 {
                    Circle().fill(Color.red).frame(width: 5, height: 5)
                    Text("缓存失效 \(missCount)")
                        .font(.system(size: 10).monospacedDigit())
                        .foregroundStyle(.tertiary)
                }
            }

            GeometryReader { geo in
                let w = geo.size.width
                let xAt: (Int) -> CGFloat = { i in
                    pad + CGFloat(i) * (w - 2 * pad) / CGFloat(max(1, points.count - 1))
                }
                let yAt: (Int) -> CGFloat = { v in
                    chartHeight - pad - CGFloat(Double(v) / domain) * (chartHeight - 2 * pad)
                }
                let capY = yAt(highThreshold)

                ZStack(alignment: .topLeading) {
                    Path { path in
                        path.move(to: CGPoint(x: 0, y: capY))
                        path.addLine(to: CGPoint(x: w, y: capY))
                    }
                    .stroke(Color.red.opacity(0.45), style: StrokeStyle(lineWidth: 0.8, dash: [3, 3]))

                    Text(AgyFormat.shortThreshold(highThreshold))
                        .font(.system(size: 8.5).monospacedDigit())
                        .foregroundStyle(Color.red.opacity(0.7))
                        .position(x: 14, y: capY + 7)

                    Path { path in
                        path.move(to: CGPoint(x: xAt(0), y: chartHeight))
                        for (i, pt) in points.enumerated() {
                            path.addLine(to: CGPoint(x: xAt(i), y: yAt(pt.context)))
                        }
                        path.addLine(to: CGPoint(x: xAt(points.count - 1), y: chartHeight))
                        path.closeSubpath()
                    }
                    .fill(LinearGradient(
                        colors: [lineColor.opacity(0.26), lineColor.opacity(0.0)],
                        startPoint: .top, endPoint: .bottom
                    ))
                    .opacity(Double(ui.drawProgress))

                    Path { path in
                        for (i, pt) in points.enumerated() {
                            let p = CGPoint(x: xAt(i), y: yAt(pt.context))
                            if i == 0 { path.move(to: p) } else { path.addLine(to: p) }
                        }
                    }
                    .trim(from: 0, to: ui.drawProgress)
                    .stroke(lineColor, style: StrokeStyle(lineWidth: 1.6, lineCap: .round, lineJoin: .round))

                    ForEach(Array(points.enumerated()), id: \.offset) { i, pt in
                        if pt.isMiss {
                            Circle()
                                .fill(Color.red)
                                .frame(width: 5.5, height: 5.5)
                                .position(x: xAt(i), y: yAt(pt.context))
                                .opacity(Double(ui.drawProgress))
                        }
                    }

                    if let last = points.last {
                        Circle()
                            .fill(lineColor)
                            .overlay(Circle().strokeBorder(Color.white.opacity(0.9), lineWidth: 1.2))
                            .frame(width: 6.5, height: 6.5)
                            .position(x: xAt(points.count - 1), y: yAt(last.context))
                            .opacity(Double(ui.drawProgress))
                    }

                    if let hi = ui.hoverIndex, hi < points.count {
                        Path { path in
                            path.move(to: CGPoint(x: xAt(hi), y: 0))
                            path.addLine(to: CGPoint(x: xAt(hi), y: chartHeight))
                        }
                        .stroke(Color.primary.opacity(0.18), lineWidth: 0.8)
                        Circle()
                            .strokeBorder(Color.primary, lineWidth: 1.2)
                            .frame(width: 7, height: 7)
                            .position(x: xAt(hi), y: yAt(points[hi].context))
                    }
                }
                .contentShape(Rectangle())
                .onContinuousHover { phase in
                    switch phase {
                    case .active(let loc):
                        let step = (w - 2 * pad) / CGFloat(max(1, points.count - 1))
                        let idx = Int(((loc.x - pad) / step).rounded())
                        ui.hoverIndex = min(max(0, idx), points.count - 1)
                    case .ended:
                        ui.hoverIndex = nil
                    }
                }
            }
            .frame(height: chartHeight)
        }
        .onAppear { animateIn() }
        .onChange(of: convId) { _, _ in
            ui.drawProgress = 0
            animateIn()
        }
    }

    private var hoverCaption: String? {
        guard let hi = ui.hoverIndex, hi < points.count else { return nil }
        let pt = points[hi]
        return "T\(pt.turn) · \(AgyFormat.compact(pt.context))\(pt.isMiss ? " · 缓存失效" : "")"
    }

    private func animateIn() {
        withAnimation(.easeOut(duration: 0.9)) { ui.drawProgress = 1 }
    }
}

/// 7 local days x 24 local hours of total tokens.
private struct HourlyHeatmapCard: View {
    let rows: [[Int]]
    let dayLabels: [String]

    @StateObject private var ui = HeatmapUIState()

    var body: some View {
        let maxVal = rows.flatMap { $0 }.max() ?? 0

        CardSurface {
            VStack(alignment: .leading, spacing: 6) {
                HStack {
                    Text("近 7 天 × 24 小时用量")
                        .font(.system(size: 12, weight: .semibold))
                    Spacer()
                    Text("本地时间 · 按总 token")
                        .font(.system(size: 10))
                        .foregroundStyle(.tertiary)
                }

                VStack(spacing: 2) {
                    ForEach(Array(rows.enumerated()), id: \.offset) { d, row in
                        HStack(spacing: 2) {
                            Text(shortDay(d))
                                .font(.system(size: 10).monospacedDigit())
                                .foregroundStyle(.secondary)
                                .frame(width: 58, alignment: .leading)
                            ForEach(0..<24, id: \.self) { h in
                                HeatmapCell(
                                    color: cellColor(h < row.count ? row[h] : 0, maxVal: maxVal),
                                    cellId: d * 24 + h,
                                    delay: Double(h) * 0.01 + Double(d) * 0.02,
                                    ui: ui
                                )
                            }
                        }
                    }
                    HStack(spacing: 2) {
                        Color.clear.frame(width: 58, height: 1)
                        ForEach(0..<24, id: \.self) { h in
                            Text(h % 6 == 0 ? "\(h)" : "")
                                .font(.system(size: 8.5).monospacedDigit())
                                .foregroundStyle(.tertiary)
                                .fixedSize()
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                    }
                }

                HStack(spacing: 3) {
                    Text(footerText(maxVal: maxVal))
                        .font(.system(size: 10).monospacedDigit())
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                    Spacer(minLength: 6)
                    Text("少").font(.system(size: 9)).foregroundStyle(.tertiary)
                    ForEach([0.0, 0.05, 0.2, 0.5, 1.0], id: \.self) { r in
                        RoundedRectangle(cornerRadius: 2)
                            .fill(cellColor(Int(r * Double(maxVal)), maxVal: maxVal))
                            .frame(width: 9, height: 9)
                    }
                    Text("多").font(.system(size: 9)).foregroundStyle(.tertiary)
                }
            }
        }
        .onAppear { ui.appeared = true }
    }

    private func cellColor(_ v: Int, maxVal: Int) -> Color {
        guard v > 0, maxVal > 0 else { return Color.primary.opacity(0.07) }
        return Color.teal.opacity(0.22 + 0.78 * sqrt(Double(v) / Double(maxVal)))
    }

    private func shortDay(_ d: Int) -> String {
        guard d < dayLabels.count else { return "" }
        let raw = dayLabels[d]  // "2026-11-23 (周一)"
        guard raw.count >= 14,
              let open = raw.firstIndex(of: "("), let close = raw.firstIndex(of: ")") else { return raw }
        let mmdd = raw[raw.index(raw.startIndex, offsetBy: 5)..<raw.index(raw.startIndex, offsetBy: 10)]
        return "\(mmdd) \(raw[raw.index(after: open)..<close])"
    }

    private func footerText(maxVal: Int) -> String {
        if let cell = ui.hoverCell, cell / 24 < rows.count {
            let day = cell / 24
            let hour = cell % 24
            let v = hour < rows[day].count ? rows[day][hour] : 0
            let amount = v > 0 ? AgyFormat.compact(v) : "无用量"
            return "\(shortDay(day)) \(hour):00–\(hour + 1):00 · \(amount)"
        }
        guard maxVal > 0 else { return "近 7 天暂无用量" }
        var hourSum = [Int](repeating: 0, count: 24)
        for row in rows { for h in 0..<min(24, row.count) { hourSum[h] += row[h] } }
        var bestH = 0
        var best = -1
        for h in 0..<23 where hourSum[h] + hourSum[h + 1] > best {
            best = hourSum[h] + hourSum[h + 1]
            bestH = h
        }
        return "最忙时段 \(bestH):00–\(bestH + 2):00 · 单小时峰值 \(AgyFormat.compact(maxVal))"
    }
}

private struct HeatmapCell: View {
    let color: Color
    let cellId: Int
    let delay: Double
    @ObservedObject var ui: HeatmapUIState

    var body: some View {
        let isHover = ui.hoverCell == cellId
        let shape = RoundedRectangle(cornerRadius: 2, style: .continuous)
        shape
            .fill(color)
            .overlay(shape.strokeBorder(Color.primary.opacity(isHover ? 0.8 : 0), lineWidth: 1))
            .aspectRatio(1, contentMode: .fit)
            .scaleEffect(ui.appeared ? 1 : 0.3)
            .opacity(ui.appeared ? 1 : 0)
            .animation(.easeOut(duration: 0.3).delay(delay), value: ui.appeared)
            .onHover { inside in
                if inside {
                    ui.hoverCell = cellId
                } else if ui.hoverCell == cellId {
                    ui.hoverCell = nil
                }
            }
    }
}

private struct CardSurface<Content: View>: View {
    @ViewBuilder let content: Content

    var body: some View {
        content
            .padding(10)
            .background(
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .fill(.regularMaterial)
            )
            .overlay(
                RoundedRectangle(cornerRadius: 11, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08), lineWidth: 0.75)
            )
    }
}

private struct MetricCell: View {
    let label: String
    let value: String
    var valueColor: Color = .primary

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(label)
                .font(.system(size: 9.5))
                .foregroundStyle(.secondary)
            Text(value)
                .font(.system(size: 12, weight: .semibold).monospacedDigit())
                .foregroundStyle(valueColor)
                .lineLimit(1)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

private struct PixelContextProgressBar: View {
    let latestContext: Int
    let highThreshold: Int
    let isCompactedPending: Bool
    let fillColor: Color

    private let blockCount = 20

    var body: some View {
        let cap = max(1, highThreshold)
        let ratio = max(0.0, Double(latestContext) / Double(cap))
        let filledCount: Int = {
            if isCompactedPending { return 0 }
            if latestContext <= 0 { return 0 }
            if latestContext > cap { return blockCount }
            return max(1, min(blockCount, Int((ratio * Double(blockCount)).rounded())))
        }()

        HStack(spacing: 2.5) {
            ForEach(0..<blockCount, id: \.self) { idx in
                if isCompactedPending {
                    if idx == 0 {
                        RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                            .strokeBorder(Color.blue, lineWidth: 1.2)
                    } else {
                        RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                            .fill(Color.primary.opacity(0.08))
                    }
                } else {
                    let active = idx < filledCount
                    RoundedRectangle(cornerRadius: 1.5, style: .continuous)
                        .fill(active ? fillColor : Color.primary.opacity(0.09))
                }
            }
        }
        .frame(height: 10)
    }
}

private struct ErrorBannerView: View {
    let message: String
    let onRetry: () -> Void

    var body: some View {
        HStack(spacing: 8) {
            Image(systemName: "exclamationmark.triangle.fill")
                .foregroundStyle(.orange)
            Text(message)
                .font(.system(size: 10.5))
                .lineLimit(2)
            Spacer()
            Button("重试", action: onRetry)
                .font(.system(size: 10.5, weight: .medium))
        }
        .padding(9)
        .background(RoundedRectangle(cornerRadius: 9).fill(Color.orange.opacity(0.12)))
    }
}

private struct ErrorStateView: View {
    let message: String
    let onRetry: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill")
                .font(.system(size: 26))
                .foregroundStyle(.orange)
            Text("读取本地用量失败")
                .font(.headline)
            Text(message)
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 24)
            Button("重试", action: onRetry)
                .buttonStyle(.borderedProminent)
        }
    }
}

private struct EmptyReportView: View {
    let report: UsageReportPayload
    let onRefresh: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: "tray")
                .font(.system(size: 26))
                .foregroundStyle(.secondary)
            Text("暂未发现有效模型轮次记录")
                .font(.headline)
            Text("目录: \(report.dataDir)\n文件数: \(report.filesScanned)")
                .font(.caption)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Button("刷新", action: onRefresh)
                .buttonStyle(.bordered)
        }
        .padding(20)
    }
}

private enum StyleColor {
    static func bloat(_ level: String) -> Color {
        switch level {
        case "compacted": return .blue
        case "high": return .red
        case "warn": return .orange
        default: return .green
        }
    }

    static func hitRate(_ rate: Double) -> Color {
        if rate >= 0.80 { return .green }
        if rate >= 0.60 { return .orange }
        return .red
    }
}
