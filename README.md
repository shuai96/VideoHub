# VideoHub

全网视频搜索与剧集整理工具。输入影视名称 → 搜索全网资源 → 识别完整剧集 → 选择剧集 → 播放。

技术栈：Python 3.12+ + PySide6 / ddgr（--noua）/ yt-dlp / MPV / SQLite + SQLAlchemy / httpx / Pydantic Settings。

## 启动

```bash
cd ~/Projects/VideoHub

# 桌面 UI（内置单实例保护，重复启动只激活已有窗口）
.venv/bin/python main.py ui

# 搜索 + 解析
.venv/bin/python main.py search "不死法医" --alias Forever 不朽法医 --parse

# 工具链真实可用性探测（ddgr / yt-dlp / mpv）
.venv/bin/python main.py doctor

# 测试
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q
```

## 项目设计文档

- [功能兼容与验收标准](README_FEATURES.md)：产品页面、搜索、爬虫、资源验证、播放、个人中心的功能要求。
- [技术栈、架构与设计](README_TECHNICAL.md)：Python、PySide6、搜索引擎、Query Planner、爬虫、播放器和跨平台工程方案。


## 播放器功能

- 播放器全屏通过切换主窗口显示状态实现，MPV 进程和原生视频窗口保持不变；支持双击、F / F11、Esc。
- 播放 / 暂停、停止、进度拖动、音量、0.5x–2.0x 倍速。
- 支持 MPV 可用的音轨与字幕轨切换。
- 支持自动连播、上一集 / 下一集、断点续播。
- 播放进程意外退出时显示重试入口。
- 快捷键：空格播放/暂停，左右方向键快退/快进 10 秒，上下方向键调节音量，F 全屏，Esc 退出全屏。
- 本地影视库、收藏与观看历史保存在 SQLite。

说明：音轨/字幕/视频质量选项取决于站点和 MPV 实际解析出的轨道；并非每个网页都提供多音轨或多清晰度。站点登录、地区限制和网络访问也会影响播放结果。

## 日志与级别开关

所有外部命令（ddgr、yt-dlp、合集解析、mpv 启动与 IPC、Bing HTTP）都经 `core/command.py`
统一执行并打印：**完整命令行 → 返回码 → 耗时 → stdout/stderr**。

| 级别 | 输出内容 |
| --- | --- |
| INFO（默认） | 命令行、返回码、耗时、输出摘要（默认截断 2000 字符） |
| DEBUG | 以上 + stdout/stderr 全文、mpv 高频查询 IPC |
| WARNING / ERROR | 仅告警与错误 |

四种开关方式，优先级从高到低：

```bash
# 1. 子命令级
.venv/bin/python main.py search "不死法医" --log-level DEBUG --parse
# 2. 全局级（放在子命令前）
.venv/bin/python main.py --log-level DEBUG doctor
# 3. 环境变量
VIDEO_SEARCH_LOG_LEVEL=DEBUG .venv/bin/python main.py ui
# 4. 设置页「日志」卡片：级别下拉即时生效，无需重启
```

其他开关：

- `--no-command-log`：只保留返回码/耗时摘要，不打印命令行与输出内容。
- `VIDEO_SEARCH_LOG_COMMANDS=false`、`VIDEO_SEARCH_LOG_OUTPUT_LIMIT=0`（0 = 不截断）。
- 日志文件 `data/videosearch.log` 默认按 DEBUG 保留全量，便于事后排查；
  可用 `VIDEO_SEARCH_LOG_FILE_LEVEL` / `VIDEO_SEARCH_LOG_FILE_ENABLED` 调整。

## 设计原则

- **不使用任何 mock / 演示数据**：最近搜索读数据库，服务状态实际执行 `--version` 探测，
  剧集与完整度只来自真实解析结果；无数据即显示"未识别 / 暂无"。
- 搜索结果与可播放资源分离：搜索阶段跨搜索词并发查询 ddgr / Bing，不限定视频平台；合集页由 yt-dlp 展开为剧集。\n- 多 P 视频的 `?p=N` 等剧集参数参与 URL 去重，避免同一合集的不同分 P 被错误合并。\n- 全剧搜索会收集所有查询变体的结果，不因找到第一条可播放链接就提前结束。
- 预期集数来自作品元数据，不用搜索网页数量推测。
- 同一集多平台聚合，按 (季, 集) 去重、集数排序。
- 季号来自实际解析（支持任意季，不假定第 1 季）。
- 剧名过滤干扰项（如"夜行法医"）。
- 完整度检测数字全部来自实际解析结果。

## 结构

```
main.py                  CLI 入口
app/                     配置与启动
core/                    领域模型/搜索/解析/整合/播放
database/                SQLAlchemy 模型与仓储
ui/                      主窗口 + 六页面 + 深色 QSS + 状态中心
tests/                   自动化测试
```

## 合规

仅整理公开可访问资源链接，不破解版权保护、不绕过付费墙。请遵守当地法律法规。
