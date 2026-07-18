# 桌面宠物 (Desktop Pet)

PyQt5 桌面宠物 — 透明浮动窗口 + 眼睛追踪 + AI 对话 + 记忆系统 + 天气 + 学习提醒。

## 架构

```
main.py                  — 入口：组装 QApplication + 生命周期管理
  pet_window.py          — 主窗口 (~1400行)：渲染/拖拽/对话气泡/眼睛动画/眨眼/菜单/呼吸
  pet_brain.py           — AI 大脑：Coze Bot API v3 (SSE 流式 + 轮询) + 本地意图解析
  system_monitor.py      — 系统监控：CPU/内存/电池 + 文件浏览 + 和风天气
  tray.py                — 托盘图标 + 右键菜单
  utils.py               — 工具：资源路径 + 解锁检测 + 全局热键 + 开机自启 + 嵌入服务管理
  short_memory.py        — 短期记忆：轮次型对话存储 + JSON 持久化
  long_memory.py         — 长期记忆：HTTP 客户端调用嵌入服务进行语义检索

embed_service/           — 独立 Flask 进程 (:5001)，隔离 PyQt5 DLL 冲突
  embedding_server.py    — sentence-transformers 嵌入 + chromadb 向量存储
  venv/                  — 独立虚拟环境 (flask, sentence-transformers, chromadb)

tools/
  check_env.py           — 环境验证
  generate_icon.py       — 图标生成 (PNG → ICO)

tests/
  test_memory.py         — 记忆模块集成测试（无 chromadb）
  test_memory_full.py    — 记忆模块完整测试（需 embed_service）
```

## 快速启动

```bash
# 1. 启动嵌入服务（另一个终端）
cd embed_service
.\venv\Scripts\python.exe embedding_server.py

# 2. 启动宠物
cd ..
python main.py
```

## 环境变量

| 变量 | 必须 | 用途 |
|------|------|------|
| `COZE_API_URL` | 是 | Coze API 地址 (默认 `https://api.coze.cn/v3`) |
| `COZE_TOKEN` | 是 | Coze API Bearer Token |
| `COZE_BOT_ID` | 是 | Coze Bot ID |
| `HEFENG_KEY` | 否 | 和风天气 API Key |
| `HF_ENDPOINT` | 否 | HuggingFace 镜像 (默认 `https://hf-mirror.com`) |

## 配置常量 (utils.py)

| 常量 | 默认值 | 说明 |
|------|--------|------|
| `USER_NAME` | `"胡总"` | 对话中使用的称呼 |
| `ENABLE_SHORT_MEMORY` | `True` | 短期记忆开关 |
| `ENABLE_LONG_MEMORY` | `True` | 长期记忆开关（需 embed_service） |
| `SHORT_MEMORY_MAX_ROUNDS` | `20` | 短期最大轮数 |
| `SHORT_MEMORY_CONTEXT_ROUNDS` | `5` | 注入上下文的轮数 |
| `LONG_MEMORY_TOP_K` | `3` | 长期检索返回条数 |

## 快捷键

| 快捷键 | 功能 |
|--------|------|
| `Ctrl+Shift+P` | 显示/隐藏宠物 |
| 双击宠物身体 | 快捷对话菜单 |
| 右键宠物 | 设置菜单 |
