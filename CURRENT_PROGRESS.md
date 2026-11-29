# 当前进度（CURRENT_PROGRESS）

- **当前状态**：`v1.7 已实机验收并正式收口（改动保留在本地工作区，尚未执行 git commit，后续按需归档或继续优化）`
- **最后更新时间**：2026-11-29

## 协作与执行来源
- **起源**：项目在反重力（Antigravity）开启，v1.0–v1.7 都在那边完成。
- **Claude 主控**（2026-11-29 本人指定）：Claude 桌面版 Code 中本项目的对话，是 Claude 这边的主控。跨 Harness 续接以本文件和 Git 为准。
- 2026-11-29｜Claude 桌面版 Code／主控｜接手并读完入口文档，登记主控。

## v1.7 改动清单（全部完成）
1. [x] **隐藏已归档对话（方案 A）**：
   - [parser.py](src/agy_usage/parser.py) 新增 `load_conversation_metadata`（仅从 `conversation_summaries.db` `mode=ro&immutable=1` 独立查询 `conversation_summaries` 标题与 `conversations_fts WHERE chunk_index = -1` 的 `archived` 标志，绝不读取任何正文列）；
   - [stats.py](src/agy_usage/stats.py) 新增 `is_archived`，使 `active_session`、`context_bloat_alerts` 与 `recent_24h_bloat_count` 自动排除已归档对话，同时保留近 7 天、历史累计与分模型总账完整入账；
   - [cli.py](src/agy_usage/cli.py) 与 [render.py](src/agy_usage/render.py) 默认仅在焦点/`stats` 展示未归档对话（同名 `--conv` 优先未归档，显式指定已归档 UUID 仍可查，`stats --all` 显示 `(已归档)` 历史记录）；
   - [Models.swift](macos/AgyUsageBar/Models.swift)、[UsageStore.swift](macos/AgyUsageBar/UsageStore.swift)、[PopoverViews.swift](macos/AgyUsageBar/PopoverViews.swift) 与 [StatusBarController.swift](macos/AgyUsageBar/StatusBarController.swift) 全面基于未归档会话列表渲染顶部胶囊、活跃主卡与统计页最近对话，对话被归档时自动解除旧固定/预览，并在收起 6s 签名中以只读 `stat` 感知 `conversation_summaries.db`/`db-wal` 变更。
2. [x] **对话模型展示改为跟随最新一轮模型**：
   - [stats.py](src/agy_usage/stats.py) 新增 `_pick_latest_model` 与 `latest_model`（取最近一轮非 `unknown` 实际模型），并据此匹配 `model_context_window`；
   - [render.py](src/agy_usage/render.py)、[Models.swift](macos/AgyUsageBar/Models.swift) 与 [PopoverViews.swift](macos/AgyUsageBar/PopoverViews.swift) 主卡与近期列表改为显示最新模型与对应窗口上限，若同对话混用过多个底层模型（如 `Orchestrator` 接力或中途切换），显示紧凑 `+N` 标记并支持悬浮提示查看全部混用模型；`watch` 单步差异标记同步跟进最新模型。

## 待办与后续优化（Backlog）
- 当前无待办项（原 2 项已在 v1.7 全部完成并纳入单测）。

## 当前已验证基线（v1.7）
- **单测与红线**：`pytest -q` **25 passed**（新增 `conversations_fts` 归档标记读取与 FTS 正文金丝雀测试、方案 A 归档隐藏与历史保账测试、`latest_model` 与窗口上限跟随测试，及 CLI 端到端隐藏/切模型测试）；Python (`src/agy_usage/`)、Swift (`macos/AgyUsageBar/*.swift`) 静态零网络扫描与 `parser.py` SQL 无正文列审计退出码均为 0。
- **真实日志与状态栏 App**：
  - `agy-usage`、`agy-usage stats`、`agy-usage watch --once`、`agy-usage --json`、`agy-usage stats --json` 全通过；实机确认 `active_session` 仅选取未归档对话、`context_bloat_alerts` 与默认 `stats` 不含已归档对话、`latest_model` 变更时 `model_context_window` 准确跟随、且历史总账完整保留；
  - [build_menubar.sh](scripts/build_menubar.sh) 使用原生 `swiftc` 离线重建 `dist/AgyUsageBar.app`（`1.7.0`，`arm64` + `plutil -lint OK`）并已重新拉起运行；
  - `agy-usage --json` 单次执行前后 `conversation_summaries.db` / `-shm` / `-wal` 的 `mtime` 与大小完全未变（`CLI_DB_UNCHANGED=OK`）。
- **仓库与系统状态**：本地 Git 基准提交为 v1.6，v1.7 改动留在工作区待你确认；已在本机配置并由用户在面板启用 Antigravity 原生 Sidecar（`AGY Usage 菜单栏`，`~/.gemini/config/sidecars/agy-usage-bar/sidecar.json`，`restart_policy: "on-failure"`），实现“随 Antigravity 启动自动拉起、退出自动关闭”；未配置 remote、未 push，未安装任何 macOS 开机自启或系统级常驻服务（登录项 / `launchd`，亦可在菜单栏右键 `退出 AgyUsageBar` 关闭），未向 `~/.gemini/antigravity/` 写入任何文件。

## v1.6 改动清单（全部完成）
1. [x] **上下文超 100% 消除（方案 1）**：[render.py](src/agy_usage/render.py)、[Models.swift](macos/AgyUsageBar/Models.swift) 与 [PopoverViews.swift](macos/AgyUsageBar/PopoverViews.swift) 以 `250K` 建议压缩线为满格，超出时显示 `260.5K · 已超 250.0K 建议线` / `>250K`，彻底不再显示 `104%`。
2. [x] **`/compact` 后即时识别**：[parser.py](src/agy_usage/parser.py)（严格 8 字段白名单内）追踪最新 `CHECKPOINT`，[stats.py](src/agy_usage/stats.py) 对尾部 `CHECKPOINT` 标为 `is_compacted_pending = True`（`bloat_level = "compacted"`），抑制红字告警并在 UI 显示「已压缩 · 待下轮更新」。
3. [x] **单位一并精简**：[render.py](src/agy_usage/render.py)、[stats.py](src/agy_usage/stats.py) 与 [Models.swift](macos/AgyUsageBar/Models.swift) 统一改为纯 `K` / `M` / `B`。
4. [x] **移除状态栏弹窗「近 5 小时用量」卡片**：概览页专注于当前对话与 `近 7 天` / `历史累计`（CLI `pace_5h` 与历史分时统计保持完整可用）。
5. [x] **命令行风格像素格进度条（建议 C）**：弹窗主卡切换为 `PixelContextProgressBar`（20 格长方形像素块 = `250K 建议线`）。
6. [x] **纯图标状态栏（图标 A · 像素格柱 + 状态着微色）**：[StatusBarController.swift](macos/AgyUsageBar/StatusBarController.swift) 去掉百分比文字，用 AppKit 矢量绘制 4 格堆叠像素图标（自适应浅/深色菜单栏，按正常绿/注意橙/超线红/已压缩蓝着微色）。
7. [x] **刷新同步提速**：[UsageStore.swift](macos/AgyUsageBar/UsageStore.swift) 结合 `NSPopoverDelegate`，弹窗打开时每 `2s` 刷新；收起时每 `6s` 仅检查 `transcript.jsonl` 文件数/mtime/大小签名，有变化即同步（含 `pendingRefresh` 防竞争锁与 30s 兜底）。
8. [x] **移除弹窗「历史峰值」**：对话主卡只保留「本对话累计」与「最新缓存命中」。
9. [x] **前置调研与纯本地模型窗口映射**：调研确认 Antigravity 下 `gemini-4-neon` 上限 `512K`、`gemini-4-hydrogen` 等 `1M`、平台建议压缩线约 `250K–256K`；拒绝进程/RPC 探测，在 [config.py](src/agy_usage/config.py) 新增静态 `model_context_windows`（支持 `config.json` 覆盖）并在模型标签旁轻量标注窗口上限。
10. [x] **已确认采纳的建议 A / B**：[UsageStore.swift](macos/AgyUsageBar/UsageStore.swift) 与 [PopoverViews.swift](macos/AgyUsageBar/PopoverViews.swift) 分离「临时查看」（关闭弹窗自动回退）与「已固定」；弹窗收紧为 `404×448` 一屏紧凑视图。

## 必须持续遵守的硬约束
1. **零封号与零网络红线**：绝不发任何外部网络请求，不探测本地语言服务器/RPC/端口，不读 `state.vscdb`、Cookie 或账号信息；Swift 端同样禁用任何网络框架。
2. **隐私红线**：解析层严格仅保留 `transcript.jsonl` 的 8 个元数据字段，及 `conversation_summaries.db`（仅以 `mode=ro&immutable=1` 读取 `conversation_id`/`title` 与 `chunk_index = -1` 元数据行的 `archived` 标志），绝不读取、打印或存储对话正文/`preview`/`user_body`/`agent_body`。
3. **只读与仓库边界**：绝不写入或更改 `~/.gemini/antigravity/`（含不动 `.db`/`.db-shm`/`.db-wal`）；不加载与本项目无关的外部个人笔记库；未经明确授权不 `commit`、不 `push`、不装开机自启 daemon。

## 历史里程碑

### v1.5 - 个人 5h 用量节奏与 macOS 原生菜单栏状态栏弹窗
- [x] **个人 5h 预算可选配置**：[config.py](src/agy_usage/config.py) `Thresholds` 新增 `personal_5h_budget_tokens: int | None = None`
- [x] **个人 5h 用量节奏计算 (`pace_5h`)**：[stats.py](src/agy_usage/stats.py) 对近 7 天按 336 个 30 分钟桶滑动计算活跃 5h 窗口中位数/P75/峰值，生成 `budget` / `history` / `insufficient` 三模式 `Pace5hStats` 并在 `UsageReport` 输出 `context_warn_threshold` 与 `pace_5h`
- [x] **首页 `--conv` 与 5h 节奏展示**：[cli.py](src/agy_usage/cli.py) 与 [render.py](src/agy_usage/render.py) 支持主命令 `--conv <关键词>` 指定查看对话并在概览表下方展示 `近 5h 节奏`
- [x] **原生 macOS 状态栏弹窗 (`AgyUsageBar.app`)**：[macos/AgyUsageBar/](macos/AgyUsageBar/) + [build_menubar.sh](scripts/build_menubar.sh) 零依赖构建，顶部状态栏显示三色仪表图标 + 上下文占比（%），弹窗提供 `概览 / 统计` 双页签、最近 5 个对话胶囊快切、`自动跟随 / 已固定` 图钉切换、默认隐藏参考费用（`⋯` 或右键菜单可开）
- [x] **单测与文档同步**：更新 [test_stats.py](tests/test_stats.py)、[test_cli.py](tests/test_cli.py) 与 [DESIGN.md](DESIGN.md)

### v1.4 - 体验微调（双语对照单位 + 自解释相对峰值趋势柱图）
- [x] **双语对照单位**：[render.py](src/agy_usage/render.py) `fmt_compact` 升级为 `< 1,000` 原整数、`K(千)`、`M(百万)`、`B(十亿)`（如 `31.93M(百万)`、`1.79B(十亿)`、`250.0K(千)`），兼顾英文习惯与中文量级直觉
- [x] **自解释趋势柱图**：[render.py](src/agy_usage/render.py) 新增 `_make_trend_bar` 并将趋势表列头由 `趋势` 改为 `用量柱图 (相对峰值)`，去除易误解为额度的空心底轨 `░`，在柱右显示相对峰值的百分比（如 `100%` / `65%` / `<1%`），并在表底附 `注:` 明确说明以本表峰值总计为 100%，非额度上限
- [x] **单测与文档同步**：更新 [test_cli.py](tests/test_cli.py) 与 [DESIGN.md](DESIGN.md)

### v1.3 - 体验优化（对话标题 + 中文单位 + 首页/stats 一屏化）
- [x] **对话标题自动显示**：[parser.py](src/agy_usage/parser.py) 通过 `sqlite3` `file:...?mode=ro&immutable=1` 只读不可变模式读取 `conversation_id` 与 `title`；[stats.py](src/agy_usage/stats.py) 按 `alias > title > short_id` 优先级生成展示名；[cli.py](src/agy_usage/cli.py) 支持 `watch --conv` 按标题子串匹配
- [x] **中文计数单位**：[render.py](src/agy_usage/render.py) `fmt_compact` 改为 `<1万` 千分位整数、`<100万` 用 `万`、`<1亿` 用 `百万`、`>=1亿` 用 `亿`
- [x] **首页加量、stats 减负**：默认 `agy-usage` 活跃卡片新增 `本对话累计`（总计 + 未缓存/复用/输出拆分 + 峰值）并精简内联告警为各最多 2 条；默认 `agy-usage stats` 改为一屏精简布局（分模型 + 最近 Top 5 对话 + 近 7 天趋势 + 1 行健康告警摘要），`--all` 展开 5h 分段趋势、完整历史告警表与 Top 20

### v1.2 - CLI 命令极简收口（3+1 方案）
- [x] 子命令从 8 组精简为 **3+1**：
  - `agy-usage [--detail]`：默认总览，并将近期健康提醒（近 5h 缓存失效与近 24h 上下文膨胀各最多 3 条）直接内联展示在首页
  - `agy-usage stats [--top N] [--sort recent|total|uncached|context|cost] [--all]`：合屏依次展示分模型用量、对话排行、近 5 小时 / 近 7 天趋势与健康告警（默认近 24h，加 `--all` 展全历史并默认 Top 20）
  - `agy-usage watch [--interval 2] [--conv <前缀>] [--once]`：实时盯活跃对话
  - `agy-usage alias [<前缀> <备注名> | --rm <前缀>]`：去子词简化，无参时列出备注并显示配置文件路径
- [x] [stats.py](src/agy_usage/stats.py) 新增 `"5h"` 告警窗口过滤支持；[render.py](src/agy_usage/render.py) 与 [cli.py](src/agy_usage/cli.py) 同步重构；[DESIGN.md](DESIGN.md) 与 [tests/](tests/test_cli.py) 同步更新

### v1.1 - 终端可读性与信息密度优化（基于实机终端截图反馈）
- [x] 全中文直观表头与状态标签（`未缓存输入`/`缓存复用`/`输出`/`总计`/`缓存命中`/`参考费用`，终端中将 `unknown` 显示为 `早期未记录` 而 `--json` 保留 `unknown`）
- [x] 精简首页 `summary`：去掉双层嵌套边框，**当前活跃对话**置顶并标出刻度（如 `189.0K / 250.0K (76%)`）；概览按 `近 5 小时 → 近 7 天 → 历史累计` 排序，默认只保留 6 个核心列，完整拆解与分模型表收进 `--detail`；健康提醒改为聚焦 `近 5h 缓存失效 / 近 24h 膨胀对话`
- [x] 优化 `sessions`（默认按 `最近活跃` 排序展示 Top 10）、`models`（模型名不再截断）、`trends`（精简为 6 列）、`alerts`（默认只看 `24h`，支持 `--window 7d|all`）与 `watch`（显示最近 8 轮与单步上下文增量 `本步变化`）
- [x] 自验通过：`pytest -q` **13 passed in 0.09s**，零网络静态扫描通过，本机 95 个日志 11,943 步全量渲染验证通过

### Phase 0 - 调研与设计
- [x] 开源生态调研与本机 `transcript.jsonl` 元数据只读抽查
- [x] 产品取舍确认与唯一设计文档 [DESIGN.md](DESIGN.md) 定稿

### M1 - 项目脚手架、隐私白名单解析器与本地配置
- [x] [pyproject.toml](pyproject.toml)（`setuptools` 构建、`rich>=13.0` 依赖、`agy-usage` 入口）与离线可编辑安装
- [x] [parser.py](src/agy_usage/parser.py)（严格 8 字段白名单、仅统计含 token 的 `PLANNER_RESPONSE`、缺失 `model` 归 `unknown`、残缺尾行容错跳过、UTC 时间解析）
- [x] [config.py](src/agy_usage/config.py)（内置阈值与离线参考单价、写前守卫禁止写入 `~/.gemini/antigravity/`、`alias` 与 `config init/path` 管理）

### M2 - 核心聚合计算与 Pro 订阅告警
- [x] [stats.py](src/agy_usage/stats.py)（`step_context = input + cache_read`、累计/分模型/分对话排行、近 5 小时 30 分钟分桶 & 近 7 天本地自然日分桶、非首步大上下文缓存失效告警、上下文膨胀提醒、参考 API 费用估算）

### M3 - 终端渲染与全子命令 CLI
- [x] [render.py](src/agy_usage/render.py) 与 [cli.py](src/agy_usage/cli.py)（`summary`、`models`、`sessions`、`trends`、`alerts`、`watch`、`alias`、`config`，支持 `--json`、`--no-cost`、`--data-dir`、`--config` 及 `AGY_DATA_DIR`）

### M4 - 单元测试与机器自验（2026-11-23 实测通过）
- [x] 单元测试与隐私金丝雀测试（[test_parser_privacy.py](tests/test_parser_privacy.py)、[test_stats.py](tests/test_stats.py)、[test_cli.py](tests/test_cli.py)）：`pytest -q` **11 passed in 0.08s**
- [x] 静态零网络与零侵入扫描：`! grep -rnE "urllib|http\.client|requests|httpx|aiohttp|socket|state\.vscdb" src/agy_usage/` 退出码 0（无任何命中）
- [x] 本机真实日志只读回归（95 个 `transcript.jsonl`、93 个有效对话、11,891 步、0 跳过行）：
  - `python3 -m agy_usage --json` 与 `agy-usage --json` 校验通过
  - `/usr/bin/time -p python3 -m agy_usage summary` 耗时 **0.24s**（远低于 2s 要求）
  - `models`、`sessions --top 5`、`trends`、`alerts --limit 5`、`watch --once` 全通过，源日志目录无任何新增写入

## 当前可用命令与状态栏应用速查（v1.7）
- `agy-usage`：默认总览面板（支持 `--conv <前缀/标题/备注>` 指定查看对话，同名优先未归档；显示真实标题、20 格实时上下文刻度、最新一轮模型及官方窗口标注、多模型 `(+N模型)` 提示、`/compact` 压缩态识别、本对话累计拆解、近 5h/7d/累计、`近 5h 节奏` 与最多各 2 条近期告警；精简单位 `K/M/B`；加 `--detail` 展开完整分项与分模型）
- `agy-usage stats`：一屏精简统计（分模型 + 最近 Top 5 未归档对话 + 近 7 天趋势含相对峰值柱图与说明 + 1 行健康告警；支持 `--top N`、`--sort recent|total|uncached|context|cost`；加 `--all` 展开 5h 分段趋势、完整历史告警、历史归档对话与 Top 20）
- `agy-usage watch`：实时盯当前活跃对话上下文与最近 8 轮单步变化（`--conv <前缀/标题/备注>` 指定对话、`--once` 单次快照）
- `agy-usage alias`：查看本地备注表与配置文件路径；`agy-usage alias <短UUID> <备注名>` 绑定（优先级高于自动标题）；`agy-usage alias --rm <短UUID>` 移除
- `dist/AgyUsageBar.app`：macOS 原生顶部状态栏应用（纯 4 格像素柱状图标 · 状态着微色、左键展开 `404×448` 一屏概览/统计弹窗、自动隐藏已归档对话、最新一轮模型与 `+N` 多模型悬浮提示、临时查看 vs 主动固定、2s/6s 无入侵同步、右键快速菜单；已由 Antigravity 原生 Sidecar `AGY Usage 菜单栏` 随主程序启停托管，亦可在 `sidecar://dashboard` 开关、`bash scripts/build_menubar.sh` 重建或手动 `open dist/AgyUsageBar.app` 启动）
- 全局选项（放命令前后均可）：`--json`（`watch` 除外）、`--no-cost`、`--data-dir`、`--config`、`--version`
