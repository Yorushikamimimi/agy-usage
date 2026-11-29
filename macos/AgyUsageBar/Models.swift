import Foundation

struct UsageReportPayload: Decodable {
    let generatedAtLocal: String
    let dataDir: String
    let filesScanned: Int
    let totalConversations: Int
    let skippedLines: Int
    let unreadableFiles: Int
    let summary: TokenStatsPayload
    let rolling5h: TokenStatsPayload
    let last7d: TokenStatsPayload
    let activeSession: SessionPayload?
    let models: [ModelStatsPayload]
    let sessions: [SessionPayload]
    let trends5h: [TrendBucketPayload]
    let trends7d: [TrendBucketPayload]
    let cacheMissAlerts: [CacheMissAlertPayload]
    let contextBloatAlerts: [ContextBloatAlertPayload]
    let contextHighThreshold: Int
    let contextWarnThreshold: Int
    let recent5hCacheMissCount: Int
    let recent24hBloatCount: Int
    let pace5h: Pace5hPayload
    let hourly7d: [[Int]]?

    enum CodingKeys: String, CodingKey {
        case generatedAtLocal = "generated_at_local"
        case dataDir = "data_dir"
        case filesScanned = "files_scanned"
        case totalConversations = "total_conversations"
        case skippedLines = "skipped_lines"
        case unreadableFiles = "unreadable_files"
        case summary
        case rolling5h = "rolling_5h"
        case last7d = "last_7d"
        case activeSession = "active_session"
        case models
        case sessions
        case trends5h = "trends_5h"
        case trends7d = "trends_7d"
        case cacheMissAlerts = "cache_miss_alerts"
        case contextBloatAlerts = "context_bloat_alerts"
        case contextHighThreshold = "context_high_threshold"
        case contextWarnThreshold = "context_warn_threshold"
        case recent5hCacheMissCount = "recent_5h_cache_miss_count"
        case recent24hBloatCount = "recent_24h_bloat_count"
        case pace5h = "pace_5h"
        case hourly7d = "hourly_7d"
    }
}

struct TokenStatsPayload: Decodable {
    let steps: Int
    let uncachedInput: Int
    let cacheRead: Int
    let output: Int
    let total: Int
    let cacheHitRate: Double
    let estimatedCostUsd: Double?
    let cacheSavedUsd: Double?

    enum CodingKeys: String, CodingKey {
        case steps
        case uncachedInput = "uncached_input"
        case cacheRead = "cache_read"
        case output
        case total
        case cacheHitRate = "cache_hit_rate"
        case estimatedCostUsd = "estimated_cost_usd"
        case cacheSavedUsd = "cache_saved_usd"
    }
}

struct Pace5hPayload: Decodable {
    let currentTokens: Int
    let currentUncached: Int
    let mode: String
    let level: String
    let label: String
    let budgetTokens: Int?
    let historySampleCount: Int
    let historyMedianTokens: Int
    let historyP75Tokens: Int
    let historyPeakTokens: Int
    let ratioToMedian: Double?
    let ratioToPeak: Double?
    let ratioToBudget: Double?
    let barRatio: Double
    let detailText: String
    let disclaimer: String

    enum CodingKeys: String, CodingKey {
        case currentTokens = "current_tokens"
        case currentUncached = "current_uncached"
        case mode
        case level
        case label
        case budgetTokens = "budget_tokens"
        case historySampleCount = "history_sample_count"
        case historyMedianTokens = "history_median_tokens"
        case historyP75Tokens = "history_p75_tokens"
        case historyPeakTokens = "history_peak_tokens"
        case ratioToMedian = "ratio_to_median"
        case ratioToPeak = "ratio_to_peak"
        case ratioToBudget = "ratio_to_budget"
        case barRatio = "bar_ratio"
        case detailText = "detail_text"
        case disclaimer
    }
}

struct SessionPayload: Decodable, Identifiable {
    let convId: String
    let shortId: String
    let alias: String?
    let title: String?
    let displayName: String
    let primaryModel: String
    let models: [String]
    let steps: Int
    let latestContext: Int
    let peakContext: Int
    let latestCacheHitRate: Double
    let lastActiveLocal: String
    let lastActiveTs: Double
    let uncachedInput: Int
    let cacheRead: Int
    let output: Int
    let total: Int
    let cacheHitRate: Double
    let estimatedCostUsd: Double?
    let cacheSavedUsd: Double?
    let bloatLevel: String
    let isCompactedPending: Bool?
    let lastCheckpointLocal: String?
    let modelContextWindow: Int?
    let latestModel: String?
    let isArchived: Bool?
    /// Last turns as [planner_turn_index, step_context, is_cache_miss(0/1)].
    let contextTrace: [[Int]]?

    var id: String { convId }
    var compactedPending: Bool { isCompactedPending ?? false }
    var archived: Bool { isArchived ?? false }
    var effectiveModel: String {
        if let latestModel, !latestModel.isEmpty {
            return latestModel
        }
        return primaryModel
    }
    var distinctKnownModels: [String] { models.filter { $0 != "unknown" } }
    var otherModelsCount: Int { max(0, distinctKnownModels.count - 1) }

    enum CodingKeys: String, CodingKey {
        case convId = "conv_id"
        case shortId = "short_id"
        case alias
        case title
        case displayName = "display_name"
        case primaryModel = "primary_model"
        case models
        case steps
        case latestContext = "latest_context"
        case peakContext = "peak_context"
        case latestCacheHitRate = "latest_cache_hit_rate"
        case lastActiveLocal = "last_active_local"
        case lastActiveTs = "last_active_ts"
        case uncachedInput = "uncached_input"
        case cacheRead = "cache_read"
        case output
        case total
        case cacheHitRate = "cache_hit_rate"
        case estimatedCostUsd = "estimated_cost_usd"
        case cacheSavedUsd = "cache_saved_usd"
        case bloatLevel = "bloat_level"
        case isCompactedPending = "is_compacted_pending"
        case lastCheckpointLocal = "last_checkpoint_local"
        case modelContextWindow = "model_context_window"
        case latestModel = "latest_model"
        case isArchived = "is_archived"
        case contextTrace = "context_trace"
    }

    func isOverSuggestedLine(highThreshold: Int) -> Bool {
        let cap = max(1, highThreshold)
        return !compactedPending && latestContext > cap
    }

    func contextPercent(highThreshold: Int) -> Int {
        let cap = max(1, highThreshold)
        let raw = Int(((Double(latestContext) / Double(cap)) * 100.0).rounded())
        return max(0, min(100, raw))
    }

    func shortContextBadge(highThreshold: Int) -> String {
        if compactedPending {
            return "已压缩"
        }
        let cap = max(1, highThreshold)
        if latestContext > cap {
            return ">\(AgyFormat.shortThreshold(cap))"
        }
        return "\(contextPercent(highThreshold: cap))%"
    }
}

struct ModelStatsPayload: Decodable, Identifiable {
    let model: String
    let conversations: Int
    let steps: Int
    let uncachedInput: Int
    let cacheRead: Int
    let output: Int
    let total: Int
    let cacheHitRate: Double
    let estimatedCostUsd: Double?
    let cacheSavedUsd: Double?

    var id: String { model }

    enum CodingKeys: String, CodingKey {
        case model
        case conversations
        case steps
        case uncachedInput = "uncached_input"
        case cacheRead = "cache_read"
        case output
        case total
        case cacheHitRate = "cache_hit_rate"
        case estimatedCostUsd = "estimated_cost_usd"
        case cacheSavedUsd = "cache_saved_usd"
    }
}

struct TrendBucketPayload: Decodable, Identifiable {
    let label: String
    let startLocal: String
    let endLocal: String
    let steps: Int
    let uncachedInput: Int
    let cacheRead: Int
    let output: Int
    let total: Int
    let cacheHitRate: Double
    let estimatedCostUsd: Double?

    var id: String { label }

    enum CodingKeys: String, CodingKey {
        case label
        case startLocal = "start_local"
        case endLocal = "end_local"
        case steps
        case uncachedInput = "uncached_input"
        case cacheRead = "cache_read"
        case output
        case total
        case cacheHitRate = "cache_hit_rate"
        case estimatedCostUsd = "estimated_cost_usd"
    }
}

struct CacheMissAlertPayload: Decodable, Identifiable {
    let convId: String
    let shortId: String
    let displayName: String
    let stepIndex: Int
    let plannerTurnIndex: Int
    let timestampLocal: String
    let model: String
    let stepContext: Int
    let uncachedInput: Int
    let cacheRead: Int
    let cacheHitRate: Double
    let estimatedCostUsd: Double?

    var id: String { "\(convId)-\(stepIndex)-\(plannerTurnIndex)" }

    enum CodingKeys: String, CodingKey {
        case convId = "conv_id"
        case shortId = "short_id"
        case displayName = "display_name"
        case stepIndex = "step_index"
        case plannerTurnIndex = "planner_turn_index"
        case timestampLocal = "timestamp_local"
        case model
        case stepContext = "step_context"
        case uncachedInput = "uncached_input"
        case cacheRead = "cache_read"
        case cacheHitRate = "cache_hit_rate"
        case estimatedCostUsd = "estimated_cost_usd"
    }
}

struct ContextBloatAlertPayload: Decodable, Identifiable {
    let convId: String
    let shortId: String
    let displayName: String
    let level: String
    let latestContext: Int
    let peakContext: Int
    let primaryModel: String
    let lastActiveLocal: String

    var id: String { convId }

    enum CodingKeys: String, CodingKey {
        case convId = "conv_id"
        case shortId = "short_id"
        case displayName = "display_name"
        case level
        case latestContext = "latest_context"
        case peakContext = "peak_context"
        case primaryModel = "primary_model"
        case lastActiveLocal = "last_active_local"
    }
}

enum AgyFormat {
    static func compact(_ value: Int) -> String {
        let sign = value < 0 ? "-" : ""
        let absVal = abs(value)
        if absVal < 1_000 {
            return "\(value)"
        }
        if absVal < 1_000_000 {
            return String(format: "%@%.1fK", sign, Double(absVal) / 1_000.0)
        }
        if absVal < 1_000_000_000 {
            return String(format: "%@%.2fM", sign, Double(absVal) / 1_000_000.0)
        }
        return String(format: "%@%.2fB", sign, Double(absVal) / 1_000_000_000.0)
    }

    static func shortThreshold(_ value: Int) -> String {
        let absVal = abs(value)
        let sign = value < 0 ? "-" : ""
        if absVal >= 1_000_000 {
            if absVal % 1_000_000 == 0 || absVal == 1_048_576 {
                return "\(sign)\(Int((Double(absVal) / 1_000_000.0).rounded()))M"
            }
            return String(format: "%@%.1fM", sign, Double(absVal) / 1_000_000.0)
        }
        if absVal >= 1_000 {
            if absVal % 1_000 == 0 {
                return "\(sign)\(absVal / 1_000)K"
            }
            return String(format: "%@%.1fK", sign, Double(absVal) / 1_000.0)
        }
        return "\(value)"
    }

    static func contextWindow(_ tokens: Int?) -> String? {
        guard let tokens, tokens > 0 else { return nil }
        return shortThreshold(tokens)
    }

    static func pct(_ rate: Double) -> String {
        String(format: "%.1f%%", rate * 100.0)
    }

    static func intStr(_ value: Int) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        return formatter.string(from: NSNumber(value: value)) ?? "\(value)"
    }

    static func usd(_ amount: Double) -> String {
        if amount > 0 && amount < 0.01 {
            return String(format: "$%.4f", amount)
        }
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencyCode = "USD"
        formatter.currencySymbol = "$"
        formatter.minimumFractionDigits = 2
        formatter.maximumFractionDigits = 2
        return formatter.string(from: NSNumber(value: amount)) ?? String(format: "$%.2f", amount)
    }

    static func model(_ raw: String) -> String {
        raw == "unknown" ? "早期未记录" : raw
    }

    static func trunc(_ text: String, maxChars: Int) -> String {
        if text.count <= maxChars {
            return text
        }
        return String(text.prefix(max(1, maxChars - 1))) + "…"
    }

    static func parseLocalISO(_ str: String) -> Date? {
        let basic = ISO8601DateFormatter()
        basic.formatOptions = [.withInternetDateTime]
        if let dt = basic.date(from: str) {
            return dt
        }
        let frac = ISO8601DateFormatter()
        frac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return frac.date(from: str)
    }

    static func shortDateTime(_ iso: String) -> String {
        guard iso.count >= 16 else { return iso.isEmpty ? "-" : iso }
        let start = iso.index(iso.startIndex, offsetBy: 5)
        let end = iso.index(iso.startIndex, offsetBy: 16)
        return String(iso[start..<end]).replacingOccurrences(of: "T", with: " ")
    }

    static func timeHMS(_ date: Date) -> String {
        let fmt = DateFormatter()
        fmt.dateFormat = "HH:mm:ss"
        return fmt.string(from: date)
    }

    static func relativeTime(_ iso: String, now: Date = Date()) -> String {
        guard let date = parseLocalISO(iso) else {
            return shortDateTime(iso)
        }
        let delta = max(0, now.timeIntervalSince(date))
        if delta < 60 {
            return "刚刚"
        }
        if delta < 3600 {
            return "\(Int(delta / 60))分钟前"
        }
        if delta < 86400 {
            return "\(Int(delta / 3600))小时前"
        }
        return shortDateTime(iso)
    }
}
