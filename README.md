# 🐱 桌面宠物

一个 PyQt5 桌面宠物应用，带有 AI 对话、记忆系统和多种交互功能。

## 功能

- 👀 **眼睛追踪** — 瞳孔跟随鼠标，mask 约束 + 虹膜圆约束 + 方向挤压变形
- 😉 **眨眼动画** — 320ms 状态机，模拟真实眨眼节奏
- 🫁 **呼吸浮动** — 身体上下微动，拖拽时自动暂停
- 💬 **AI 对话** — 接入 Coze Bot API v3，SSE 流式回复
- 🧠 **记忆系统** — 短期（最近 N 轮）+ 长期（语义向量检索）
- 🌤️ **天气查询** — IP 定位 + 和风天气，解锁自动播报
- 📚 **学习提醒** — 定时弹窗提醒，全屏时自动跳过
- ⌨️ **全局热键** — Ctrl+Shift+P 切换显示/隐藏
- 🔔 **系统托盘** — 显示/隐藏、学习提醒、退出

## 快速开始

### 环境要求

- Windows 10/11
- Python 3.12+

### 安装

```bash
pip install -r requirements.txt
```

### 配置

设置环境变量：

```powershell
$env:COZE_API_URL = "https://api.coze.cn/v3"
$env:COZE_TOKEN = "<your-token>"
$env:COZE_BOT_ID = "<your-bot-id>"
$env:HEFENG_KEY = "<your-hefeng-key>"  # 可选
```

### 启动

```bash
# 终端 1：嵌入服务（长期记忆需要）
cd embed_service
.\venv\Scripts\python.exe embedding_server.py

# 终端 2：宠物主程序
python main.py
```

### 打包

```bash
python build.py
# → dist/DesktopPet.exe
```

## 目录结构

```
桌面宠物项目/
├── main.py                  # 入口
├── pet_window.py            # 主窗口
├── pet_brain.py             # AI 对话
├── system_monitor.py        # 系统监控 + 天气
├── tray.py                  # 托盘
├── utils.py                 # 工具函数
├── short_memory.py          # 短期记忆
├── long_memory.py           # 长期记忆
├── build.py                 # 打包脚本
├── requirements.txt
├── resources/               # 图片资源
├── embed_service/           # 嵌入服务（独立进程）
├── tools/                   # 工具脚本
├── tests/                   # 测试
└── 桌宠形象设计/             # Web 原型（参考）
```

## 记忆系统

| 类型 | 存储 | 持久化 | 说明 |
|------|------|--------|------|
| 短期 | `pet_memory_db/short_memory.json` | JSON | 最近 5 轮自动注入上下文 |
| 长期 | `pet_memory_db/` (chromadb) | 向量库 | 语义检索，通过嵌入服务 |

嵌入服务运行在独立 venv 中，完全隔离 PyQt5 DLL 冲突。
