# VideoSearch

全网视频搜索与剧集整理工具。输入影视名称 → 搜索全网资源 → 识别完整剧集 → 选择剧集 → 播放。

技术栈：Python 3.13 + PySide6 / ddgr（--noua）/ yt-dlp / MPV / SQLite + SQLAlchemy / httpx / Pydantic Settings。

## 启动

```bash
cd /home/shuai/Projects/VideoHub

# 桌面 UI（内置单实例保护，重复启动只激活已有窗口）
.venv/bin/python main.py ui

# 搜索 + 解析
.venv/bin/python main.py search "不死法医" --alias Forever 不朽法医 --parse

# 离线验证核心链路
.venv/bin/python main.py demo

# 测试
QT_QPA_PLATFORM=offscreen .venv/bin/python -m pytest tests/ -q
```

## 设计原则

- 搜索结果与可播放资源分离：只有 yt-dlp 给出直链才 `playable=True`。
- 预期集数来自作品元数据，不用搜索网页数量推测。
- 同一集多平台聚合，按 (季, 集) 去重、集数排序。
- 剧名过滤干扰项（如"夜行法医"）。
- 完整度检测数字全部来自实际解析结果。

## 结构

```
main.py                  CLI 入口
app/                     配置与启动
core/                    领域模型/搜索/解析/整合/播放
database/                SQLAlchemy 模型与仓储
ui/                      主窗口 + 六页面 + 深色 QSS + 状态中心
tests/                   测试 + 真实 ddgr fixture
```

## 合规

仅整理公开可访问资源链接，不破解版权保护、不绕过付费墙。请遵守当地法律法规。
