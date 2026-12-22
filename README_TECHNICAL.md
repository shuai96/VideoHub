# VideoHub 技术栈、架构与设计说明

> 本文描述目标架构与技术选型。依赖版本必须以 CI 实测矩阵为准；不要仅因 Python 有新版本就盲目升级生产依赖。

## 1. 技术选型
| 层 | 技术 | 职责 |
|---|---|---|
| 语言 | Python 3.12+，CI 测试 3.12 / 3.13 / 3.14 | 类型系统、并发、业务实现 |
| 桌面 UI | PySide6 / Qt Widgets / QSS | Windows 与 Linux 共用 UI |
| 配置 | pydantic-settings | 环境变量和配置文件 |
| 数据校验 | Pydantic v2 | LLM 输出、Provider DTO |
| HTTP | httpx | 同步/异步 HTTP 客户端 |
| 并发 | asyncio TaskGroup、Semaphore、QThreadPool | I/O 并发和 UI 任务隔离 |
| HTML | selectolax 或 BeautifulSoup | 静态 HTML 解析 |
| 动态网页 | Playwright + Chromium（可选依赖） | 静态页面无有效元数据时按需回退，限制同源请求并遵守 robots |
| 媒体解析 | yt-dlp | 公开页面媒体/播放列表解析 |
| 播放 | libmpv → libVLC → Linux MPV CLI/IPC → OS 默认应用 | Windows/Linux 多后端降级播放 |
| 数据库 | SQLite + SQLAlchemy 2.x + Alembic | 作品、季、集、资源、进度、收藏 |
| 缓存 | SQLite TTL / 内存缓存 | 搜索、元数据、robots 和页面缓存 |
| 测试 | pytest、pytest-qt、respx | 单元、HTTP 和 UI 测试 |
| 质量 | Ruff、mypy（逐步引入） | 格式、静态检查和类型检查 |
| 打包 | PyInstaller 或 Nuitka（评估） | Windows/Linux 分发 |

### Python 新特性
- Python 3.11：asyncio.TaskGroup、ExceptionGroup、tomllib、StrEnum。
- Python 3.12：更成熟的类型参数语法；仅在提升可读性时使用。
- Python 3.13 / 3.14：在 CI 兼容矩阵验证后再采用新语法或运行时特性。
- dataclass(slots=True) 用于稳定 DTO；TypedDict / Protocol 定义边界。
- 不为了炫技而使用难维护的动态元编程。

## 2. 分层架构
```text
VideoHub/
  app/                  # 组合根、配置、日志、凭据、生命周期
  domain/               # Work / Season / Episode / Resource / Progress
  application/          # Search / Metadata / Verification / Library / Playback 用例
  adapters/search/      # ddgr / Bing / Google / Baidu Provider
  adapters/crawler/     # HTTP crawler / robots / browser crawler
  adapters/metadata/    # TMDb / OMDb / 本地元数据适配器
  adapters/media/       # yt-dlp、媒体探测
  adapters/player/      # MPV、VLC、系统默认播放器、OS 适配
  adapters/persistence/ # SQLAlchemy Repository、Alembic
  infrastructure/       # HTTP、缓存、日志脱敏、SSRF、Secret Store
  ui/pages/             # Home / Detail / Player / Personal Center / Settings
  ui/widgets/           # 海报、线路卡片、进度、筛选控件
  tests/                # unit / integration / ui / fixtures
  docs/
```

UI 只依赖 application 层用例和 DTO，不直接创建 Provider、爬虫、数据库 Session 或 OS 进程。依赖由应用启动时显式组装。

## 3. 搜索引擎流水线
用户关键词 → Query Planner → 规则 Prompt / 可选 LLM → Pydantic 校验 → Provider Dispatcher → ddgr / Bing / Google / 百度千帆 / 公开页面爬虫 → 归一化去重 → 相关性排序 → 验证状态机 → 仅展示 PLAYABLE → 影视详情。

### Provider Protocol
- name: str
- async search(query, limit) -> list[SearchHit]
- health_check() -> ProviderHealth
- Provider 不向 UI 泄漏原始 HTTP Response。
- ddgr 用 asyncio subprocess 或专用线程；HTTP Provider 使用共享 httpx.AsyncClient。

### 并发策略
- asyncio.TaskGroup 组织查询计划内 Provider 请求。
- asyncio.Semaphore 控制全局和域名并发；asyncio.timeout 限制耗时。
- 单个 Provider 异常必须在边界捕获，不能让一个失败取消其他来源。
- 通过 Qt signal 将进度送回 UI；网络、爬虫、yt-dlp 不在 Qt 主线程运行。

### Google Provider 异常响应处理
- Google 返回 HTTP 200 时，仍需检查正文是否为搜索结果页；HTTP 状态码不能作为搜索成功判据。
- `/httpservice/retry/enablejs`、`noscript` refresh 等特征会被分类为 `javascript_required`，随后改用无头浏览器执行搜索并解析结果链接；浏览器不可用时才记录并跳过该查询。
- Consent、验证码/异常流量页面分别分类；未知 HTML 无法提取结果时记录 `markup_changed` 并返回空列表。
- 每轮搜索对 Google 使用批次级熔断：首次遇到 JavaScript 过渡页、Consent 或验证码/异常流量页面后，跳过本轮其余排队查询，避免对相同异常页面进行高并发重复请求；下一轮搜索重新启用 Google。
- 熔断只作用于 Google Provider；ddgr、Bing、百度仍独立执行。
- Google 的浏览器端搜索适配位于 GoogleProvider，通过 `core/browser.py` 共享渲染层复用系统 Chrome/Chromium，并在浏览器会话内真实点击解析 `/goto?url=` 目标地址；PlaywrightCrawler 仍只负责公开网页元数据抽取，不把爬虫职责耦合进 Provider。

### 爬虫策略
- 静态采集优先：HTTP GET → robots 检查 → HTML 解析 → 提取公开元数据和链接。
- 动态采集作为二级回退，使用独立任务和严格预算；Crawl4AI 不作为默认依赖。
- robots 缓存、域名速率限制、最大重定向、响应体大小、页面深度、总耗时。
- URL scheme / host / DNS 校验，拒绝私网和本地地址，防止 SSRF。
- 明确 User-Agent、缓存、退避和 Retry-After 处理；不绕过访问控制。

## 4. Query Planner 与 Prompt Engineering
### QueryPlan DTO
- original_query、normalized_title、aliases、year、season、episode、media_type、language。
- queries: list[SearchVariant]、confidence、reasoning_summary（可解释的决策摘要，不保存隐藏思维链）。
- 输出必须为 JSON 并通过 Pydantic 校验；模型自由文本不能作为 URL、命令或爬虫指令执行。

### Prompt 模板约束
- 只做意图解析和检索词扩展，不生成播放链接、不宣称资源真实存在。
- 保留专有名词和季集约束；不臆造年份和别名。
- 同名作品不武断决定，应返回候选消歧信息。
- 模板版本采用 query-planner/v1；保留离线评估样本。
- LLM 可选；规则模式始终可运行，模型超时或 JSON 错误时自动回退。

### 排序与评估
- 特征：标题精确/别名匹配、年份、季集、来源可靠度、页面更新时间、页面类型、验证状态、媒体质量、重复惩罚。
- 指标：Recall@K、Precision@K、MRR / nDCG、Playable Rate、Episode Coverage、Duplicate Rate、Provider latency / error rate。
- 建立人工标注评估集，避免只凭主观感受调整 Prompt。

## 5. 元数据与资源领域分离
```text
Work
  MetadataRecord(provider, provider_id, confidence, fetched_at)
  Season
    Episode
      Resource(provider, page_url, media_url, verification_state, quality, last_verified_at)
  WatchProgress(episode_id, position, duration, updated_at)
```
资源 URL 可能包含临时签名和 Cookie。优先保存原始公开页面 URL；媒体直链只做短期缓存，不写普通日志。元数据字段记录来源以支持冲突合并。

## 6. 播放器架构
定义 PlayerBackend Protocol：open、play、pause、stop、seek、position、duration、set_volume、set_speed、select_audio_track、select_subtitle_track、events。

当前代码实际播放器回退链：
1. Windows：libmpv → libVLC → 系统默认应用。
2. Linux：libmpv → MPV CLI/IPC → libVLC → 系统默认应用（优先保证 Wayland/XWayland 下既有 MPV 路径）。
3. libVLC 通过可选 python-vlc 绑定加载；系统必须另行安装 VLC/libVLC 运行库。Linux 嵌入使用 X11 窗口句柄，Wayland 下依赖 XWayland。
4. Playwright 动态采集通过可选 Chromium，在静态页面没有提取到有效元数据时作为二级回退；只处理搜索已发现的公开 URL，并执行 robots 与同源请求限制。

可选依赖安装：`pip install -r requirements-optional.txt`；动态采集还需 `playwright install chromium`。缺少可选依赖时自动跳过对应后端。系统默认应用模式不承诺应用内进度、线路切换或自动连播。Windows libmpv DLL 尚未随安装包打包；真实 Windows/Linux 播放仍需在目标机器验收。一个播放会话只拥有一个播放器实例；切换集数和线路优先调用后端 load/open，不重建进程；全屏不停止、不重启播放器。

## 7. 数据库与迁移
建议表：works、metadata_records、seasons、episodes、resources、resource_verifications、watch_progress、favorites、search_history、provider_runs、query_plans。
使用 SQLAlchemy 2.x typed Declarative Mapping；Alembic 负责升级。Repository 返回 DTO，不把 ORM Entity 直接传给 UI。禁止通过删除用户 SQLite 数据库完成升级。

## 8. 日志、可观测性与安全
- 统一字段：timestamp、level、logger、event、correlation_id、query_id、provider、duration_ms、status。
- 不记录 API Key、Authorization、Cookie、完整签名媒体 URL。
- HTTP 正文默认不记录；DEBUG 也只能输出截断且脱敏的片段。
- 日志文件轮转；搜索和爬虫任务支持取消、超时和资源上限。
- SSRF 防护拒绝 localhost、私有、链路本地、保留地址及非 HTTP(S)，并限制重定向和响应大小。
- API Key 进入系统 Secret Store；HTML 是不可信输入，不执行页面脚本。

## 9. 测试与 CI
- 单元：QueryPlanner、URL normalize、ranker、robots、SSRF、验证状态机。
- Provider 集成：respx / fixture 覆盖超时、限流、错误响应和 schema 漂移。
- UI：pytest-qt / offscreen 验证导航、取消搜索、进度和状态渲染。
- 播放器契约：本地测试媒体验证 play/pause/seek/end；不依赖第三方站点。
- 当前 CI：Ubuntu 24.04 + Windows，Python 3.12 / 3.13 / 3.14；执行依赖安装、compileall 和 pytest。此前提交 `adeaed1b` 的六个矩阵任务通过；本轮新增 Playwright/libVLC 后的最新 HEAD（`644ad68d`）CI 尚在排队/运行，不能提前标记为通过。
- 当前 CI 尚未执行 Ruff、mypy，也没有运行真实 MPV/libmpv/VLC 播放验收；动态 Chromium 页面采集也未在 CI 中启动真实浏览器。
- 真实系统播放、全屏、线路切换、自动连播及 Windows DLL 加载必须在目标机器单独记录验收结果。

## 10. 开源项目借鉴边界
- MoviePilot：领域拆分、插件、任务和媒体自动化工作流。
- Stremio：Catalog / Metadata / Stream 分离与 Provider 聚合。
- Jellyfin：媒体库、元数据 Provider、插件和观看状态。
- SearXNG：搜索适配器、来源独立失败和聚合策略。
- Crawl4AI：动态页面抽取思路；不作为默认抓取所有网站的理由。
- python-mpv / libmpv：MPV 嵌入式控制与跨平台后端。
- python-vlc：备用播放器适配。
只借鉴架构和设计思想。复制第三方代码前必须审查许可证、依赖和版权义务。

## 11. 实施与验收顺序
1. 修复当前 CI 和导航/数据模型基础。
2. 稳定 DTO、Provider Protocol、QueryPlan 与验证状态机。
3. 接入 Prompt 规则模式和可选 LLM Adapter。
4. 接入合规 HTTP crawler、robots、SSRF 和缓存。
5. 元数据 Provider 与详情 UI。
6. Player Protocol、libmpv/libVLC/MPV CLI 跨平台适配和 OS fallback；真实播放验收覆盖各后端。
7. 首页发现、分类、个人中心和数据库迁移。
8. Windows/Linux CI、打包和真实播放验收。

每个切片必须附测试和变更说明；不能把提交代码等同于功能已经验证可用。