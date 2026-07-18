"""工具函数模块"""

import os
import sys
import ctypes
import logging
from ctypes import wintypes

from PyQt5.QtCore import QAbstractNativeEventFilter, pyqtSignal, QObject

# ── 共享日志 ────────────────────────────────────────
_LOG_FORMAT = "[%(name)s] %(message)s"
logging.basicConfig(level=logging.INFO, format=_LOG_FORMAT, stream=sys.stdout)


def get_logger(name: str) -> logging.Logger:
    """获取模块级 logger。用法: logger = get_logger(__name__)"""
    return logging.getLogger(name)

# ── 可配置常量 ──────────────────────────────────────
USER_NAME = "胡总"

# HuggingFace 国内镜像（解决模型下载超时问题）
import os as _os
if "HF_ENDPOINT" not in _os.environ:
    _os.environ["HF_ENDPOINT"] = "https://hf-mirror.com"

# ── 记忆模块开关 ────────────────────────────────────
ENABLE_SHORT_MEMORY = True          # 短期记忆（最近 N 轮）
ENABLE_LONG_MEMORY = True           # 长期向量记忆（需要 embed_service 先启动）
SHORT_MEMORY_MAX_ROUNDS = 20        # 短期最大存储轮数
SHORT_MEMORY_CONTEXT_ROUNDS = 5     # 注入上下文的轮数
LONG_MEMORY_TOP_K = 3               # 长期检索返回条数


def resource_path(relative_path: str) -> str:
    """获取资源文件的绝对路径（兼容开发模式和 PyInstaller 打包）"""
    if getattr(sys, "frozen", False):
        base = sys._MEIPASS
    else:
        base = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, relative_path)



# ══════════════════════════════════════════════════════
#  Windows 会话解锁监听（ctypes，无需 pywin32）
# ══════════════════════════════════════════════════════

WM_WTSSESSION_CHANGE = 0x02B1
WTS_SESSION_UNLOCK = 0x8
NOTIFY_FOR_THIS_SESSION = 0

# ctypes MSG 结构体（用于解析原生事件）
class _WinMSG(ctypes.Structure):
    _fields_ = [
        ("hwnd",    wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam",  wintypes.WPARAM),
        ("lParam",  wintypes.LPARAM),
        ("time",    wintypes.DWORD),
        ("pt_x",    wintypes.LONG),
        ("pt_y",    wintypes.LONG),
    ]


class SessionUnlockNotifier(QObject, QAbstractNativeEventFilter):
    """监听 Windows 会话解锁（Win+L 后重新登录），发射 unlocked 信号。

    用法：
        notifier = SessionUnlockNotifier()
        notifier.unlocked.connect(on_unlock)
        notifier.start(hwnd)   # hwnd = int(widget.winId())
    """

    unlocked = pyqtSignal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._hwnd = 0
        self._registered = False

    def start(self, hwnd: int) -> None:
        """注册 WTS 会话通知并安装原生事件过滤器。hwnd 是接收消息的窗口句柄。"""
        if self._registered:
            return
        self._hwnd = hwnd

        wtsapi32 = ctypes.windll.wtsapi32
        ok = wtsapi32.WTSRegisterSessionNotification(
            wintypes.HWND(hwnd),
            wintypes.DWORD(NOTIFY_FOR_THIS_SESSION),
        )
        if ok:
            self._registered = True
            from PyQt5.QtWidgets import QApplication
            QApplication.instance().installNativeEventFilter(self)

    def stop(self) -> None:
        """注销 WTS 通知。"""
        if self._registered:
            ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(
                wintypes.HWND(self._hwnd)
            )
            self._registered = False

    def nativeEventFilter(self, eventType: bytes, message: int) -> tuple[bool, int]:
        """捕获 WM_WTSSESSION_CHANGE → WTS_SESSION_UNLOCK → 发射信号。"""
        if eventType != b"windows_generic_MSG":
            return False, 0
        try:
            msg = _WinMSG.from_address(message)
            if msg.message == WM_WTSSESSION_CHANGE and msg.wParam == WTS_SESSION_UNLOCK:
                self.unlocked.emit()
        except Exception:
            pass
        return False, 0


# ══════════════════════════════════════════════════════
#  全局热键 Ctrl+Shift+P（ctypes + RegisterHotKey）
# ══════════════════════════════════════════════════════

WM_HOTKEY   = 0x0312
MOD_CONTROL = 0x0002
MOD_SHIFT   = 0x0004
VK_P        = 0x50
HOTKEY_ID   = 1


class HotkeyNotifier(QObject, QAbstractNativeEventFilter):
    """监听全局热键 Ctrl+Shift+P，发射 triggered 信号。

    用法：
        hotkey = HotkeyNotifier()
        hotkey.triggered.connect(on_hotkey)
        hotkey.start(hwnd)
    """

    triggered = pyqtSignal()

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._hwnd = 0
        self._registered = False

    def start(self, hwnd: int) -> None:
        """注册全局热键并安装原生事件过滤器。"""
        if self._registered:
            return
        self._hwnd = hwnd

        ok = ctypes.windll.user32.RegisterHotKey(
            wintypes.HWND(hwnd),
            HOTKEY_ID,
            MOD_CONTROL | MOD_SHIFT,   # 0x0006
            VK_P,                       # 0x50
        )
        if ok:
            self._registered = True
            from PyQt5.QtWidgets import QApplication
            QApplication.instance().installNativeEventFilter(self)

    def stop(self) -> None:
        """注销全局热键。"""
        if self._registered:
            ctypes.windll.user32.UnregisterHotKey(
                wintypes.HWND(self._hwnd),
                HOTKEY_ID,
            )
            self._registered = False

    def nativeEventFilter(self, eventType: bytes, message: int) -> tuple[bool, int]:
        if eventType != b"windows_generic_MSG":
            return False, 0
        try:
            msg = _WinMSG.from_address(message)
            if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                self.triggered.emit()
                return True, 0
        except Exception:
            pass
        return False, 0


# ══════════════════════════════════════════════════════
#  开机自启（Windows Startup 文件夹 .lnk 快捷方式）
# ══════════════════════════════════════════════════════

def set_autostart(enabled: bool, app_name: str = "DesktopPet") -> bool:
    """创建或删除 Windows 开机自启快捷方式。

    使用 PowerShell COM 对象创建 .lnk（无额外依赖、无控制台闪烁）。
    PyInstaller 打包后自动指向 .exe，开发模式指向 pythonw.exe。

    Returns: True 表示操作成功。
    """
    import subprocess

    startup_dir = os.path.join(
        os.getenv("APPDATA", ""),
        r"Microsoft\Windows\Start Menu\Programs\Startup",
    )
    shortcut_path = os.path.join(startup_dir, f"{app_name}.lnk")

    if not enabled:
        # 删除快捷方式
        if os.path.exists(shortcut_path):
            try:
                os.remove(shortcut_path)
            except OSError:
                return False
        return True

    # ── 创建快捷方式 ──
    if getattr(sys, "frozen", False):
        # PyInstaller 打包：直接指向 .exe
        target = sys.executable
        working_dir = os.path.dirname(sys.executable)
        args = ""
    else:
        # 开发模式：pythonw.exe（无控制台窗口）启动 main.py
        target = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        working_dir = os.path.dirname(os.path.abspath(__file__))
        main_script = os.path.join(working_dir, "main.py")
        args = f'"{main_script}"'

    # 图标路径（用于 .lnk 的图标显示）
    icon_path = os.path.join(working_dir, "resources", "icon.ico")
    icon_cmd = f"$sc.IconLocation = '{icon_path}'; " if os.path.exists(icon_path) else ""

    ps_script = (
        f"$ws = New-Object -ComObject WScript.Shell; "
        f"$sc = $ws.CreateShortcut('{shortcut_path}'); "
        f"$sc.TargetPath = '{target}'; "
        f"$sc.Arguments = '{args}'; "
        f"$sc.WorkingDirectory = '{working_dir}'; "
        f"{icon_cmd}"
        f"$sc.Save()"
    )
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        capture_output=True, text=True,
    )
    return result.returncode == 0


# ══════════════════════════════════════════════════════
#  嵌入服务管理（独立 venv + Flask 进程）
# ══════════════════════════════════════════════════════

import subprocess as _sp
import time as _time

EMBED_SERVICE_URL = "http://127.0.0.1:5001"
_embed_proc = None


def _embed_service_dir() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "embed_service")


def start_embed_service() -> bool:
    """启动嵌入服务子进程（无命令行窗口）。成功返回 True。"""
    global _embed_proc
    try:
        svc_dir = _embed_service_dir()
        python_exe = os.path.join(svc_dir, "venv", "Scripts", "python.exe")
        server_py = os.path.join(svc_dir, "embedding_server.py")

        if not os.path.exists(python_exe):
            logging.getLogger("embed").warning("venv 不存在，请先运行 embed_service/setup_venv.bat")
            return False

        _embed_proc = _sp.Popen(
            [python_exe, server_py],
            stdout=_sp.DEVNULL,
            stderr=_sp.DEVNULL,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
        return True
    except Exception:
        return False


def wait_embed_service(timeout: float = 15.0) -> bool:
    """轮询 /health 直到服务就绪或超时。"""
    import requests as _r
    deadline = _time.time() + timeout
    while _time.time() < deadline:
        try:
            resp = _r.get(f"{EMBED_SERVICE_URL}/health", timeout=2.0)
            if resp.status_code == 200:
                return True
        except Exception:
            pass
        _time.sleep(0.5)
    return False


def stop_embed_service():
    """关闭嵌入服务子进程。"""
    global _embed_proc
    if _embed_proc is not None:
        try:
            _embed_proc.terminate()
            _embed_proc.wait(timeout=5)
        except Exception:
            try:
                _embed_proc.kill()
            except Exception:
                pass
        _embed_proc = None


def restart_embed_service() -> bool:
    """重启嵌入服务。用于崩溃恢复。"""
    stop_embed_service()
    _time.sleep(1)
    if start_embed_service():
        return wait_embed_service(timeout=15)
    return False


def ensure_embed_alive() -> bool:
    """检查嵌入服务是否存活，如崩溃则自动重启。返回在线状态。"""
    import requests as _r
    try:
        resp = _r.get(f"{EMBED_SERVICE_URL}/health", timeout=2)
        return resp.status_code == 200
    except Exception:
        return restart_embed_service()
