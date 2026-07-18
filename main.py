"""DesktopPet —— 桌面宠物入口"""

import os
import sys
import logging

import PyQt5

logger = logging.getLogger("main")
from PyQt5.QtCore import QLibraryInfo, QTimer
from PyQt5.QtWidgets import QApplication

from pet_window import PetWindow
from pet_brain import PetBrain
from system_monitor import SystemMonitor
from tray import TrayManager
from utils import (
    SessionUnlockNotifier, HotkeyNotifier,
    start_embed_service, wait_embed_service, stop_embed_service,
    ensure_embed_alive,
)
from short_memory import ShortMemory
from long_memory import LongMemoryStore
import utils


def _setup_qt_plugin_path():
    """安全设置 Qt 平台插件路径，必须在 QApplication 创建前调用"""
    plugins_path = QLibraryInfo.location(QLibraryInfo.PluginsPath)
    if os.path.isdir(plugins_path):
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = plugins_path
        return

    pyqt_plugins = os.path.join(os.path.dirname(PyQt5.__file__), "Qt5", "plugins")
    if os.path.isdir(pyqt_plugins):
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = pyqt_plugins
        return

    fallback = os.path.join(sys.prefix, "Library", "plugins")
    if os.path.isdir(fallback):
        os.environ["QT_QPA_PLATFORM_PLUGIN_PATH"] = fallback


def main():
    # ── 1. 设置 Qt 插件路径 ──
    _setup_qt_plugin_path()

    # ── 2. 嵌入服务 + 记忆模块（必须在 QApplication 之前）──
    logger.info("启动嵌入服务...")
    if start_embed_service() and wait_embed_service():
        logger.info("嵌入服务已连接")
        utils.ENABLE_LONG_MEMORY = True
    else:
        logger.info("嵌入服务未就绪，长期记忆禁用")

    short_memory = ShortMemory()
    short_memory.load()
    long_memory = LongMemoryStore()
    if utils.ENABLE_LONG_MEMORY:
        if long_memory.warm_up():
            logger.info("长期记忆就绪")
        else:
            logger.info("长期记忆降级")
            utils.ENABLE_LONG_MEMORY = False

    # ── 长期记忆开关回调 ──
    def _toggle_long_memory(enabled):
        utils.ENABLE_LONG_MEMORY = enabled
        if enabled:
            if not ensure_embed_alive() or not long_memory.warm_up():
                utils.ENABLE_LONG_MEMORY = False
                tray.set_memory_checked(False)
                tray.show_message("DesktopPet", "长期记忆启动失败，嵌入服务不可用")

    # ── 3. 创建 QApplication ──
    QApplication.setApplicationName("DesktopPet")
    QApplication.setOrganizationName("MyOrg")

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)

    # ── 核心组件 ──
    monitor = SystemMonitor()
    brain = PetBrain(monitor=monitor,
                     short_memory=short_memory,
                     long_memory=long_memory)

    notifier = SessionUnlockNotifier()
    hotkey = HotkeyNotifier()

    pet = PetWindow(brain=brain, monitor=monitor, unlock_notifier=notifier)
    pet.move(800, 400)
    pet.show()

    notifier.start(int(pet.winId()))
    hotkey.start(int(pet.winId()))

    # ── 托盘 ──
    tray = TrayManager(pet)
    pet.set_tray_manager(tray)
    tray.toggle_visibility.connect(pet._toggle_visibility)
    tray.study_toggled.connect(pet.toggle_study_reminder)
    tray.memory_toggled.connect(lambda enabled: _toggle_long_memory(enabled))
    if not utils.ENABLE_LONG_MEMORY:
        tray.set_memory_checked(False)
    hotkey.triggered.connect(pet._toggle_visibility)
    tray.show_message("DesktopPet", "我来啦！")

    # ── 嵌入服务保活定时器（每 5 分钟检查一次）──
    def _check_embed_health():
        if utils.ENABLE_LONG_MEMORY and not ensure_embed_alive():
            utils.ENABLE_LONG_MEMORY = False
            tray.set_memory_checked(False)
            tray.show_message("DesktopPet", "嵌入服务断开，长期记忆已禁用")

    embed_watchdog = QTimer(app)
    embed_watchdog.timeout.connect(_check_embed_health)
    embed_watchdog.start(5 * 60 * 1000)  # 5 分钟

    # ── 退出清理 ──
    def cleanup():
        embed_watchdog.stop()
        pet.dispose()
        hotkey.stop()
        notifier.stop()
        monitor.stop()
        brain.shutdown()
        short_memory.save()
        long_memory.shutdown()
        stop_embed_service()

    def on_quit():
        cleanup()
        QApplication.quit()

    tray.quit_requested.connect(on_quit)
    app.aboutToQuit.connect(cleanup)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
