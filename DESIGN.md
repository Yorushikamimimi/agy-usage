# agy-usage 设计文档（v1.7.0）

## 1. 项目定位与一句话目标

`agy-usage` 是一个**纯本地、只读硬盘日志**的 Antigravity（反重力）用量与上下文统计工具，包含终端 CLI（`agy-usage`）与 macOS 原生顶部状态栏弹窗应用（`AgyUsageBar.app`）。

核心能力：查看累计 Token、按模型分拆用量、按对话排行、当前活跃对话（及临时切换/主动固定）实时上下文刻度、`/compact`（`CHECKPOINT`）压缩状态即时识别、纯本地静态模型上下文上限标注、面向 Pro 订阅的额度效率（缓存失效与上下文膨胀）告警、近 5 小时 / 近 7 天用量趋势，以及可选的本地参考美元估算（API 等价体感）。

---

## 2. 红线与硬约束

1. **零封号红线（零网络、零侵入）**
   - 绝不发起任何外部网络请求（不连官方服务器、不拉远程单价表、不检查更新）。
   - 绝不探测本机 Antigravity 后台进程、Connect-RPC 端口、本地环回 API 或客户端 SQLite 状态库（`state.vscdb`）。
   - 绝不读取任何账号信息、Cookie、OAuth/Session Token，也不劫持代理流量。
   - 只做本地硬盘 `transcript.jsonl` 文件的只读扫描。
2. **隐私红线（严格只读元数据白名单）**
   - `transcript.jsonl` 解析层实施**字段白名单**：逐行解析 JSON 后，仅提取并保留以下 8 个元数据字段：
     `step_index`、`type`、`status`、`created_at`、`model`、`input_tokens`、`cache_read_tokens`、`output_tokens`。
   - 其余所有字段（包括但不限于 `content`、`thinking`、`tool_calls`、`media` 等）在解析瞬间立即丢弃。
   - 对话元数据映射（v1.3 / v1.7）：数据库存在非空 `-wal` 时，先把 `.db` 与 `.db-wal` 复制到权限 0700 的私有临时目录（`agy-usage-meta-*`）再查询，查完立即整目录删除，原文件不写、不加锁；无 WAL 或快照失败时回退为 SQLite `file:...?mode=ro&immutable=1` 不可变只读模式（该模式看不到尚未合并进主库的 WAL 改动）。两种方式都只查询同目录下 `conversation_summaries.db` 中 `conversation_summaries` 表的 `conversation_id` 与 `title` 两列，以及 `conversations_fts` 中 `chunk_index = -1` 元数据行的 `conversation_id` 与 `archived` 两列；绝不读取 `preview`、`raw_summary`、`user_body`、`agent_body` 或任何对话正文。
3. **只读源目录与独立仓库红线**
   - 绝不向 `~/.gemini/antigravity/` 写入、修改或删除任何文件（包含不生成索引/缓存文件污染源目录）。
   - 本项目为独立仓库，不加载与本项目无关的外部个人笔记库。
   - 未经用户明确授权，不执行 `git commit`、`git push`，不安装任何系统级常驻服务（launchd / daemon）。

---

## 3. 数据源与实测口径（基于本机只读抽查）

### 3.1 数据源路径
- 默认扫描路径：`~/.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl`
- 元数据映射源（只读）：`data_dir/../conversation_summaries.db`（有 WAL 时读私有临时快照，否则不可变只读；存在时仅读取 `conversation_id`/`title` 与 `chunk_index = -1` 的 `archived` 标志，不读取正文列，也不写入 `.db`/`.db-shm`/`.db-wal`）
- 支持通过全局参数 `--data-dir <path>` 或环境变量 `AGY_DATA_DIR` 覆盖根目录（方便测试与自定义数据目录）。
- 说明：`brain/*` 目录既包含主对话，也可能包含子代理（subagent）会话；1.0 统一纳入总用量统计，因为它们同样真实消耗订阅额度。

### 3.2 有效步骤过滤与 `/compact` 压缩态识别
日志内包含 `USER_INPUT`、`PLANNER_RESPONSE`、`CHECKPOINT`、`GENERIC`、`SYSTEM_MESSAGE` 等记录，且抽查发现存在 `status == "RUNNING"` 且无 token 字段的中间记录。
- **用量过滤规则**：仅统计 `type == "PLANNER_RESPONSE"` 且至少包含数值型 token 字段（`input_tokens`、`cache_read_tokens`、`output_tokens` 之一非空）的记录。
- **压缩检测规则（v1.6）**：在相同 8 字段白名单内额外追踪每个对话最新的有效 `type == "CHECKPOINT"`（`status != "ERROR"`）。若最新 `CHECKPOINT` 的 `(created_at, step_index)` 晚于最后一条 `PLANNER_RESPONSE`，则将对话标记为 `is_compacted_pending = True`（`bloat_level = "compacted"`），抑制压缩前的红字膨胀告警并在界面展示「已压缩 · 待下轮更新」；当用户发出下一轮并产生新的 `PLANNER_RESPONSE` 后，自动退出该状态并更新真实上下文刻度。

### 3.3 核心计算公式
基于本机日志实测（例如某步合计 23,735，紧接着下一步记为 `cache_read_tokens=23736`、`input_tokens=9811`）：
- `uncached_input = max(0, int(input_tokens or 0))` —— **未命中缓存的新增/重传输入**（而非总上下文）
- `cache_read = max(0, int(cache_read_tokens or 0))` —— **命中缓存读取的上下文**
- `output = max(0, int(output_tokens or 0))` —— **模型输出**
- **单步真实上下文大小**：`step_context = uncached_input + cache_read`
- **单步总 Token**：`step_total = uncached_input + cache_read + output`
- **单步缓存命中率**：`step_cache_hit_rate = cache_read / step_context`（当 `step_context > 0`；否则 `0.0`）
- **汇总/分模型/分对话整体缓存命中率**：`sum(cache_read) / sum(uncached_input + cache_read)`（分母 > 0 时；否则 `0.0`）

### 3.4 常见技术坑与容错策略（大白话说明）

| 序号 | 是什么（现象） | 不处理会发生什么 | 影响多大 | 1.0 默认处理策略 |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `input_tokens` 不是总上下文，而是未命中缓存的增量输入 | 上下文大小严重算少，缓存命中率算出 >100% 的荒谬值 | **高** | 强制以 `input_tokens + cache_read_tokens` 作为 `step_context` |
| 2 | 历史日志及部分对话早期步骤缺少 `model` 字段（为 `None`） | 分模型统计直接报错崩溃，或整段历史用量漏算 | **中** | 保留全部用量，缺失或空 `model` 统一归入 `unknown` |
| 3 | 活跃对话正在边聊边写文件，末尾可能出现半行残缺 JSON | 实时刷新时 `json.loads` 抛异常导致程序闪退 | **中** | 逐行流式读取，单行解析失败安全跳过并累计 `skipped_lines`，下次刷新补齐 |
| 4 | `created_at` 全是 UTC 零时区（如 `2026-11-22T16:39:48Z`） | 北京时间早上 0:00–8:00 的用量全被算进“昨天”，近 7 天趋势错位 | **中** | 统一解析为带时区时间并转换为系统本地时区后再做 5h / 7d 分桶 |
| 5 | 空目录、0 日志、非数字或异常负值 token | 除零崩溃或打印错误堆叠 | **低** | 数值钳位 `>= 0`，空状态友好提示且退出码为 `0` |

---

## 4. 产品功能与端侧形态（v1.7 范围）

### 4.1 形态与依赖
- **终端 CLI（`agy-usage`）**：轻量高速、敲命令即出结果，搭配 `watch` 实时盯盘；数量单位采用极简英文缩写（`< 1,000` 原整数、`K`、`M`、`B`），实时上下文使用 20 格像素条以 `250.0K` 建议压缩线为满格（超出时明确提示 `已超 250.0K 建议线` 而非 `>100%`），对话主模型跟随最新一轮实际模型（`latest_model`）并匹配纯本地静态窗口上限（如 `512K`、`1M`，多模型切换或 `Orchestrator` 接力时附加 `(+N模型)` 提示）；默认活跃焦点、上下文膨胀告警、缓存失效告警与 `stats` 对话排行按方案 A 自动隐藏已归档对话（历史总账完整保留，加 `stats --all` 可查看历史归档）；趋势表采用相对峰值柱图（`用量柱图 (相对峰值)`，标出相对该表最高时段的百分比与表底说明）。
- **macOS 原生状态栏弹窗（`dist/AgyUsageBar.app`）**：零第三方依赖，直接基于系统 Swift 6 / SwiftUI / AppKit 编译，不占 Dock（`LSUIElement`），不装开机自启 daemon；**顶部状态栏仅保留 4 格堆叠纯像素图标（按正常/偏大/超线/已压缩自动着微色，并自适应浅/深色菜单栏）**，点击展开 `404×448` 一屏紧凑 `概览 / 统计` 原生毛玻璃弹窗。概览页专注展示未归档活跃对话（**20 格长方形像素进度条**、**最近 20 轮上下文折线**（虚线标建议线、红点标缓存失效轮、悬停看单轮数值）、**最新一轮模型 + 官方窗口标注 + 多模型 `(+N)` 悬浮提示**、本对话累计与最新缓存命中）、`近 7 天` 与 `历史累计` 双卡及近期健康提醒（自动隐藏已归档对话）；统计页在近 7 天趋势下方增加 **7 天 × 24 小时用量热力图**（本地时间、按总 token，悬停看单格、底部标最忙 2 小时段）；点击胶囊/告警/排行默认进入「临时查看」（关闭弹窗自动还原），仅主动点击图钉才锁定「已固定」（对话被归档时自动释放）；弹窗展开时每 2s、收起时每 6s 做一次只读文件元数据签名检查（包含 `transcript.jsonl` 与 `conversation_summaries.db`/`db-wal` 的 stat），签名变化才重跑 CLI，另有 30s 兜底；打开弹窗时立即强制刷新一次。菜单栏调用 `agy-usage --json --compact`（去掉各对话 `recent_steps`、已归档对话的 `context_trace`，缓存失效告警只留近 5h），单次超过 20s 即终止并提示。状态栏**默认隐藏参考费用**，可在右上角 `⋯` 菜单或右键菜单勾选开启。
- **运行环境**：Python 3.12+（仅 `rich` 与标准库）、macOS 原生 `swiftc`（仅 `AppKit` / `SwiftUI` / `Combine` / `Foundation`，严格零网络调用）。

### 4.2 全局选项
- `--data-dir <path>`：指定日志扫描路径（覆盖默认 `~/.gemini/antigravity/brain` 与 `AGY_DATA_DIR`）。
- `--config <path>`：指定配置文件路径（默认 `~/.config/agy-usage/config.json`）。
- `--json`：输出机器可读的纯净 JSON（除 `watch` 外全子命令支持）。
- `--no-cost`：隐藏参考美元估算列与金额汇总。
- `--compact`（仅主命令 `--json`）：菜单栏用精简输出，去掉各对话 `recent_steps`，缓存失效告警只保留近 5h。
- JSON 附加字段：每个对话 `context_trace`（最近 20 轮 `[轮次, 上下文, 是否缓存失效]`，失效口径同缓存失效告警）；报告级 `hourly_7d`（与 `trends_7d` 同序的 7 天 × 24 小时总 token）。

### 4.3 子命令清单（v1.5 · 3+1 精简布局）

| 命令 | 说明 | 核心展示字段 |
| :--- | :--- | :--- |
| `agy-usage [--detail] [--conv <关键词>]` | 默认总览面板（对标 `/usage`） | 当前活跃（或 `--conv` 指定）对话标题（`alias` 优先，其次自动读取标题，回退短 UUID）、实时上下文刻度、**本对话累计用量与峰值**、近 5 小时 / 近 7 天 / 历史累计总览、**近 5h 个人用量节奏**（加 `--detail` 展开完整拆解与分模型）、近期健康提醒与内联最新 2 条近期告警、参考费用估算 |
| `agy-usage stats [--top N] [--sort recent\|total\|uncached\|context\|cost] [--all]` | 综合统计报告（对标 `/stats`） | 默认一屏精简视图：按模型分拆统计、对话排行（默认按最近活跃排 Top 5）、近 7 天本地自然日趋势、1 行健康告警摘要；加 `--all` 展开近 5 小时（30 分钟分桶）分段趋势、完整历史告警表并默认 Top 20 对话 |
| `agy-usage watch [--interval 2] [--conv <关键词或前缀>] [--once]` | 实时盯活跃对话 | 轮询最新（或按前缀/备注/标题匹配的）对话文件：对话标题、实时上下文刻度、本对话累计 Token、最近 8 轮上下文与单步变化走势、状态徽章（`Ctrl+C` 退出，非后台常驻） |
| `agy-usage alias [<uuid前缀> <备注名> \| --rm <uuid前缀>]` | 本地对话备注管理 | 无参数时列出已绑定备注并提示 `config.json` 路径；传 `<前缀> <备注名>` 绑定；加 `--rm <前缀>` 移除，仅保存在 `~/.config/agy-usage/config.json` |

### 4.4 个人 5h 用量节奏估算（`pace_5h`）
- **设计初衷**：绝不探测官方账号接口，转而以用户**过去 7 天自身活跃 5 小时滚动窗口**（336 个 30 分钟桶滑动求和，自动过滤 0 值睡眠/空闲窗口）作个人标尺，或采用 `config.json` 中自定义的 `thresholds.personal_5h_budget_tokens`。
- **三种模式**：
  - `budget`：配置了正整数 `personal_5h_budget_tokens` 时按个人预算比（`<45%` 轻松、`<80%` 常规节奏、`<100%` 接近预算、`>=100%` 超出预算）。
  - `history`：近 7 天存在 `>= 3` 个不同活跃 5h 时段时，对比历史中位数与峰值（区分 `轻松`、`常规节奏`、`高强度`、`接近峰值`、`刷新近7天峰值`）。
  - `insufficient`：活跃时段不足 3 个时显示 `样本积累中`。
- **透明口径**：界面明确提示「基于近 7 天个人活跃 5h 节奏（或预算线）估算，非官方剩余额度」。

> **对话命名优先级与零正文规范**：展示名称优先级为 `手动 alias > 只读 SQLite 对话标题 (title) > 短 UUID (前 8 位)`，全程绝不读取对话正文内容（`content`/`thinking`/`preview`/`user_body`/`agent_body`）。

---

## 5. 告警规则（适配 Pro 订阅，全部可配置）

### 5.1 为什么有 Harness 且是 Pro 订阅依然会遇到缓存失效与上下文膨胀？
- **是什么**：在本机 11/19 的真实日志中已直接抓到案例——第 14 步上下文 6.35 万、缓存命中率 94.5%；隔了 5 小时继续聊时，第 17 步 `cache_read_tokens` 直接掉为 `0`，6.56 万上下文全量以 `input_tokens` 重传。原因通常是服务端 Prompt Cache 到期（TTL 过期）、切换模型或系统提示词变化，客户端 Harness 无法让服务端已过期的缓存复活。
- **会发生什么**：Pro 订阅虽不按美元实时扣费，但有**滑动窗口配额/限流**；未命中缓存的输入在算力消耗上约是命中缓存的 4–10 倍，且大上下文重传会导致首字延迟变慢、长上下文推理精度下降。
- **影响多大**：**中高**（直接决定 Pro 订阅滑动额度多久耗尽，以及响应速度与代码/推理质量）。

### 5.2 1.0 默认告警规则
1. **缓存失效告警（防冷启动误报）**
   - 触发条件（同时满足）：
     1. 非该对话第 1 个有效模型步（`planner_turn_index >= 2`，排除新开对话第 1 步缓存天然为 0 的冷启动）
     2. 单步总上下文 `step_context >= 30_000`
     3. 单步缓存命中率 `step_cache_hit_rate < 0.60`
   - 提示含义：大上下文未命中缓存，正在高倍消耗 Pro 滑动配额。
2. **上下文膨胀提醒**
   - 触发条件：对话**最新一步** `step_context >= 150_000`（提醒级 `WARN`）或 `>= 250_000`（高危级 `HIGH`）。
   - 提示含义：上下文已偏大，建议执行 `/compact` 压缩或新开对话以省配额并保持推理质量。

以上数值均可在 `~/.config/agy-usage/config.json` 中自定义修改。

---

## 6. 本地配置与参考单价表（`~/.config/agy-usage/config.json`）

- **零配置开箱即用**：配置文件不存在时，直接内置默认值运行，不强制写磁盘；当用户执行 `agy-usage alias <前缀> <备注名>` 或 `alias --rm` 时会自动生成并更新 `~/.config/agy-usage/config.json`（绝不写入 `~/.gemini/antigravity/`），运行 `agy-usage alias` 也可随时查看当前配置文件路径。
- **参考美元估算口径**：
  - 所有金额均明确标注为 `Est. API Equiv. (参考)`，纯属基于本地内置单价表的**等价 API 花费体感估算**，不代表 Pro 订阅真实账单。
  - 单价单位为 `USD / 1M tokens`，分三项：`uncached_input_per_1m`、`cache_read_per_1m`、`output_per_1m`。
  - 模型匹配规则：先精确匹配模型名，再按前缀匹配（如 `gemini-4-neon`、`claude-` 等），未匹配及 `unknown` 统一回落到 `_default` 兜底单价。

默认配置示例：
```json
{
  "thresholds": {
    "cache_miss_min_context": 30000,
    "cache_miss_max_hit_rate": 0.6,
    "context_warn": 150000,
    "context_high": 250000,
    "personal_5h_budget_tokens": null
  },
  "pricing": {
    "_default": {
      "uncached_input_per_1m": 1.25,
      "cache_read_per_1m": 0.125,
      "output_per_1m": 5.0
    },
    "gemini-4-neon-high": {
      "uncached_input_per_1m": 2.0,
      "cache_read_per_1m": 0.2,
      "output_per_1m": 12.0
    },
    "gemini-4-neon-medium": {
      "uncached_input_per_1m": 1.25,
      "cache_read_per_1m": 0.125,
      "output_per_1m": 5.0
    },
    "gemini-4-neon-low": {
      "uncached_input_per_1m": 0.5,
      "cache_read_per_1m": 0.05,
      "output_per_1m": 2.0
    }
  },
  "aliases": {},
  "model_context_windows": {
    "gemini-4-neon": 512000,
    "gemini-4-hydrogen": 1000000,
    "gemini-4-carbon": 1000000,
    "gemini-4-argon": 1000000,
    "gemini-2.5-pro": 1000000,
    "gemini-2.5-flash": 1000000,
    "claude-sonnet": 200000,
    "claude-opus": 200000
  }
}
```

---

## 7. 代码架构规划

```text
agy-usage/
├── README.md
├── LICENSE
├── DESIGN.md
├── pyproject.toml
├── scripts/
│   └── build_menubar.sh      # 零依赖 swiftc 构建 dist/AgyUsageBar.app 与签名脚本
├── macos/
│   └── AgyUsageBar/
│       ├── AppMain.swift             # .accessory 状态栏应用入口与防重复启动
│       ├── Models.swift              # JSON 解码模型、K/M/B 精简格式与窗口/超线助手
│       ├── UsageStore.swift          # 2s/6s 元数据签名门控刷新、20s 超时、临时查看 vs 固定管理
│       ├── StatusBarController.swift # NSStatusItem 纯像素格柱图标(状态着微色)与 Popover 生命周期
│       ├── PopoverViews.swift        # 404×448 一屏概览/统计弹窗、20 格像素条与临时切换
│       └── Info.plist.template       # LSUIElement 菜单栏 Bundle 模板
├── src/
│   └── agy_usage/
│       ├── __init__.py       # 包版本与常量定义
│       ├── config.py         # 本地 config.json 读写、默认阈值与个人5h预算、alias 增删查
│       ├── parser.py         # transcript.jsonl 只读扫描、8 字段白名单抽取、只读标题映射
│       ├── stats.py          # 累计/分模型/分对话/5h个人节奏/趋势/告警/参考费用聚合计算
│       ├── render.py         # rich 终端表格、趋势图、watch 实时面板
│       └── cli.py            # argparse 命令路由、root --conv 与 --json 输出
└── tests/
    ├── test_parser_privacy.py  # 隐私金丝雀测试（正文/DB preview 绝不泄露）、损坏 DB 容错
    ├── test_stats.py           # 上下文公式、5h 个人节奏、UTC->本地时区、告警与费用测试
    └── test_cli.py             # 3+1 子命令端到端、--conv、--json、--no-cost、alias 持久化测试
```

---

## 8. 最小验收标准（DoD）与机器自验命令

### 8.1 验收标准（DoD）
1. **隐私红线 100% 通过**：构造含唯一金丝雀正文（`content`/`thinking`/`tool_calls`/`media` 及 DB `preview`/`user_body`/`agent_body`）的测试日志与库表，金丝雀字符串绝不出现在解析结构、JSON 输出、终端输出与配置文件中。
2. **零网络红线 100% 通过**：Python 与 Swift 源码静态扫描确认不含任何网络请求库或本地端口/RPC 探测调用（无 `urllib`、`http.client`、`requests`、`httpx`、`aiohttp`、`socket`、`state.vscdb`、`URLSession`、`CFNetwork`、`import Network`）。
3. **核心口径与边界 100% 单测覆盖**：覆盖 `step_context = input + cache_read`、缺 `model` 归 `unknown`、残缺尾行安全跳过、UTC 转本地时区、`pace_5h` 三种模式、第 1 步冷启动不误报缓存失效、30K + <60% 准确告警、上下文膨胀提醒、参考费用估算与 `--no-cost`。
4. **真实日志与原生状态栏应用跑通**：在本机 `~/.gemini/antigravity/brain` 全量真实日志上，默认总览、`stats`、`watch --once`、`--json`、`alias` 全部无报错运行；`dist/AgyUsageBar.app` 编译、plist 校验与本地启动正常。
5. **源日志目录零写入**：运行前对比运行后，`~/.gemini/antigravity/` 下文件数与修改时间（含 `.db`/`.db-shm`/`.db-wal`）无任何由本工具引起的变更。

### 8.2 机器自验命令清单（逐条执行）
```bash
# 1. 全量单元测试与隐私红线测试
pytest -q

# 2. 静态零网络与零侵入检查（预期无任何匹配，返回退出码 0）
! grep -rnE "urllib|http\.client|requests|httpx|aiohttp|socket|state\.vscdb" src/agy_usage/
! grep -rnE "URLSession|CFNetwork|NWConnection|import Network|http://|https://" macos/AgyUsageBar/*.swift

# 3. 真实日志 JSON 输出合法性与核心字段校验
python3 -m agy_usage --json | python3 -c "import sys, json; d = json.load(sys.stdin); assert 'summary' in d and 'active_session' in d and 'pace_5h' in d"
python3 -m agy_usage stats --json | python3 -c "import sys, json; d = json.load(sys.stdin); assert 'models' in d and 'sessions' in d and 'trends_5h' in d and 'trends_7d' in d"

# 4. 真实日志 3+1 命令与 macOS 状态栏 App 构建校验
time python3 -m agy_usage
python3 -m agy_usage stats
python3 -m agy_usage watch --once
python3 -m agy_usage alias
bash scripts/build_menubar.sh && plutil -lint dist/AgyUsageBar.app/Contents/Info.plist
```
