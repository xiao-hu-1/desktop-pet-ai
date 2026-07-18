"""系统托盘模块"""

import os

from PyQt5.QtWidgets import QSystemTrayIcon, QMenu, QAction, QApplication
from PyQt5.QtGui import QIcon
from PyQt5.QtCore import pyqtSignal, QObject

from utils import resource_path


class TrayManager(QObject):
    """系统托盘管理器"""

    toggle_visibility = pyqtSignal()   # 切换宠物显示/隐藏
    quit_requested = pyqtSignal()      # 退出请求（由 main 执行清理）
    study_toggled = pyqtSignal(bool)   # 学习提醒开关切换
    memory_toggled = pyqtSignal(bool)  # 长期记忆开关切换

    def __init__(self, parent=None):
        super().__init__(parent)

        self._tray = QSystemTrayIcon(self)
        self._tray.setToolTip("DesktopPet")

        # 图标：优先 resources/icon.ico → body.png → 系统图标
        icon_path = resource_path("resources/icon.ico")
        if not os.path.exists(icon_path):
            icon_path = resource_path("resources/body.png")
        if os.path.exists(icon_path):
            self._icon = QIcon(icon_path)
        else:
            self._icon = QApplication.style().standardIcon(
                QApplication.style().SP_ComputerIcon
            )
        self._tray.setIcon(self._icon)

        # ── 菜单 ──
        menu = QMenu()

        # 显示宠物（checkable，勾选=可见）
        self._act_visible = QAction("显示宠物", self)
        self._act_visible.setCheckable(True)
        self._act_visible.setChecked(True)
        self._act_visible.triggered.connect(self.toggle_visibility.emit)
        menu.addAction(self._act_visible)

        # 学习提醒开关
        self._act_study = QAction("学习提醒", self)
        self._act_study.setCheckable(True)
        self._act_study.setChecked(True)
        self._act_study.triggered.connect(
            lambda checked: self.study_toggled.emit(checked)
        )
        menu.addAction(self._act_study)

        # 长期记忆开关
        self._act_memory = QAction("长期记忆", self)
        self._act_memory.setCheckable(True)
        self._act_memory.setChecked(True)
        self._act_memory.triggered.connect(
            lambda checked: self.memory_toggled.emit(checked)
        )
        menu.addAction(self._act_memory)

        menu.addSeparator()

        act_quit = QAction("退出", self)
        act_quit.triggered.connect(self.quit_requested.emit)
        menu.addAction(act_quit)

        self._tray.setContextMenu(menu)
        self._tray.show()

    # ── 公开方法 ──────────────────────────────────────

    def show_message(self, title: str, msg: str, duration_ms: int = 3000):
        self._tray.showMessage(title, msg, QSystemTrayIcon.Information, duration_ms)

    def set_visibility_checked(self, visible: bool) -> None:
        self._act_visible.setChecked(visible)

    def set_study_checked(self, enabled: bool) -> None:
        self._act_study.setChecked(enabled)

    def set_memory_checked(self, enabled: bool) -> None:
        self._act_memory.setChecked(enabled)
