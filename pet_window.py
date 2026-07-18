"""宠物窗口模块 —— 透明、置顶、可拖拽的桌面宠物（桌宠形象设计集成版）

严格匹配 桌宠形象设计/ 原型：
  - body.png 含眼白 → 不绘制眼白
  - lid PNG 眨眼 → QGraphicsOpacityEffect 驱动
  - mask 像素约束 → MaskData 预计算 + 二分查找射线投射
  - 虹膜圆约束 + 方向性挤压
"""

import math
import os
import random
import ctypes

from PyQt5.QtWidgets import (
    QMainWindow, QWidget, QLabel, QMenu, QAction, QApplication,
    QGraphicsOpacityEffect, QInputDialog,
)
from PyQt5.QtCore import Qt, QPoint, QPointF, QTimer, QRect, QThread, pyqtSignal, QSettings
from PyQt5.QtGui import (
    QCursor, QPixmap, QPainter, QBrush, QColor, QImage, QImageReader,
    QPaintEvent, QPainterPath,
)

from utils import resource_path, USER_NAME

_VERBOSE = False  # 调试输出开关，False 时静默大部分 print

# ══════════════════════════════════════════════════════
#  可调参数（严格匹配 桌宠形象设计/ 原型）
# ══════════════════════════════════════════════════════

DEFAULT_WINDOW_SIZE = 400

# ── 眼容器（90×70，匹配 lid/mask PNG 尺寸）──────────
EYE_CONTAINER_W = 90
EYE_CONTAINER_H = 70

# ── 眼位置（来自 index.html data-relx/rely）──────────
# left:  relX=0.383, relY=0.495 → (153.2, 198.0)
# right: relX=0.557, relY=0.488 → (222.8, 195.2)
LEFT_EYE_CENTER   = (153, 198)
RIGHT_EYE_CENTER  = (223, 195)

# ── 瞳孔 ─────────────────────────────────────────────
PUPIL_RADIUS      = 6.25          # 12.5px 直径（原 7.5，缩小 1/6）
PUPIL_COLOR        = QColor(11, 11, 11)  # #0b0b0b（匹配 CSS）

# ── Mask 约束 ────────────────────────────────────────
MASK_MARGIN       = 8             # 瞳孔半径 + 安全余量（匹配 JS MARGIN）
MASK_THRESHOLD    = 0.5           # 亮度阈值（匹配 JS THRESHOLD）
BINARY_ITERATIONS = 12            # 二分查找迭代次数（匹配 JS）

# ── 虹膜圆约束 ───────────────────────────────────────
IRIS_RADIUS       = 15.5          # 虹膜半径 px（匹配 JS）
MAX_IRIS_OFFSET   = IRIS_RADIUS - PUPIL_RADIUS  # = 9.25px

# ── 方向性挤压 ───────────────────────────────────────
SQUISH_THRESHOLD  = 0.7           # 开始挤压的偏移比例（匹配 JS）
SQUISH_SX_FACTOR  = 0.20          # 运动方向最大压缩比 1→0.80
SQUISH_SY_FACTOR  = 0.09          # 垂直方向最大膨胀比 1→1.09

# ── 瞳孔追踪 ─────────────────────────────────────────
TRACK_INTERVAL_MS = 50            # 刷新间隔
SMOOTH_FACTOR     = 0.18          # 低通滤波系数（匹配 JS SMOOTH）
MAX_EFFECT_DIST   = 260           # 最大影响距离（匹配 JS MAX_EFFECT_DISTANCE）
MAX_OFFSET_X      = 15            # 回退用最大水平偏移（匹配 JS）
MAX_OFFSET_Y      = 11            # 回退用最大垂直偏移（匹配 JS）

# ── 待机抖动 ─────────────────────────────────────────
IDLE_TIMEOUT_MS   = 3000          # 鼠标静止多久进入凝视模式
IDLE_JITTER       = 1.5           # 微颤幅度 px

# ── 眨眼 ─────────────────────────────────────────────
BLINK_INTERVAL_MIN = 2500         # 随机眨眼最小间隔 ms（匹配 JS）
BLINK_INTERVAL_MAX = 6500         # 随机眨眼最大间隔 ms（匹配 JS）
BLINK_DURATION     = 320          # 眨眼总时长 ms（匹配 CSS 320ms）

# ── 呼吸浮动 ─────────────────────────────────────────
BREATH_AMPLITUDE  = 3             # 上下浮动振幅 px
BREATH_PERIOD_MS  = 3500          # 完整呼吸周期 ms（3.5 秒）


# ══════════════════════════════════════════════════════
#  MaskData —— 预计算 mask 亮度，O(1) 采样
# ══════════════════════════════════════════════════════

class MaskData:
    """预计算 mask 像素亮度，支持二分查找射线投射约束。

    初始化时遍历 90×70 像素，预计算 BT.709 亮度到 2D 列表。
    constrain_by_ray() 方法直接从列表中 O(1) 采样，
    避免逐帧 QImage 像素查找开销。
    """

    def __init__(self, image_path: str, container_w: int, container_h: int):
        self.w = container_w
        self.h = container_h
        self.valid = False
        self._pixels = None

        if not os.path.exists(image_path):
            return

        img = QImage(image_path)
        if img.isNull():
            return

        # 缩放到容器尺寸
        img = img.scaled(container_w, container_h,
                         Qt.IgnoreAspectRatio, Qt.SmoothTransformation)

        # 预计算每个像素的 BT.709 亮度 (0.0 ~ 1.0)
        self._pixels = [[0.0] * container_h for _ in range(container_w)]
        for x in range(container_w):
            for y in range(container_h):
                c = img.pixelColor(x, y)
                lum = (0.2126 * c.red() + 0.7152 * c.green() + 0.0722 * c.blue()) / 255.0
                self._pixels[x][y] = lum

        self.valid = True

    def luminance_at(self, x: float, y: float) -> float:
        """采样 mask 亮度（0.0~1.0），子像素坐标自动四舍五入。"""
        ix = max(0, min(self.w - 1, int(round(x))))
        iy = max(0, min(self.h - 1, int(round(y))))
        return self._pixels[ix][iy]

    def constrain_by_ray(self, tx: float, ty: float):
        """二分查找射线投射约束。

        从 mask 中心（瞳孔静止位置）向 (tx, ty) 方向发射射线，
        二分查找找到 mask 亮→暗边界，减去 MARGIN 确保整个瞳孔在允许区域内。

        返回 (constrained_tx, constrained_ty)。
        若 mask 无效或中心在暗区，直接返回原始值。
        """
        if not self.valid:
            return tx, ty

        dist = math.hypot(tx, ty)
        if dist < 0.5:
            return tx, ty

        half_w, half_h = self.w / 2.0, self.h / 2.0

        # 守卫：中心必须在允许区域
        if self.luminance_at(half_w, half_h) < MASK_THRESHOLD:
            return tx, ty

        angle = math.atan2(ty, tx)
        cos_a, sin_a = math.cos(angle), math.sin(angle)

        lo, hi = 0.0, dist
        for _ in range(BINARY_ITERATIONS):
            mid = (lo + hi) / 2.0
            mx = half_w + mid * cos_a
            my = half_h + mid * sin_a
            if self.luminance_at(mx, my) > MASK_THRESHOLD:
                lo = mid
            else:
                hi = mid

        max_dist = max(0.0, lo - MASK_MARGIN)
        return (max_dist * cos_a, max_dist * sin_a)


# ══════════════════════════════════════════════════════
#  BodyLabel —— 身体 QLabel，双击时回调
# ══════════════════════════════════════════════════════

class BodyLabel(QLabel):
    """可点击的身体 QLabel。双击时调用外部回调。"""

    def __init__(self, parent: QWidget, on_double_click=None):
        super().__init__(parent)
        self._on_double_click = on_double_click

    def mouseDoubleClickEvent(self, event) -> None:
        if self._on_double_click:
            self._on_double_click()

    def mousePressEvent(self, event) -> None:
        event.ignore()  # 让事件传到底层 PetWindow 处理拖拽

    def mouseMoveEvent(self, event) -> None:
        event.ignore()

    def mouseReleaseEvent(self, event) -> None:
        event.ignore()


# ══════════════════════════════════════════════════════
#  EyeOverlay —— 瞳孔覆盖层（只画瞳孔，不画眼白/眼睑）
# ══════════════════════════════════════════════════════

class EyeOverlay(QWidget):
    """透明覆盖层，QPainter 只画两个黑色瞳孔圆。
    body.png 已有眼白和蓝色虹膜，不需要绘制眼眶。
    """

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent;")

        # 平滑后的瞳孔偏移
        self.left_offset  = QPointF(0.0, 0.0)
        self.right_offset = QPointF(0.0, 0.0)

        # 瞳孔缩放：1.0 = 正常（15px），眨眼/近距离时缩小
        self.left_pupil_scale  = 1.0
        self.right_pupil_scale = 1.0

        # 方向性挤压数据：(sx, sy, angle_degrees) 或 None
        self.left_squish  = None
        self.right_squish = None

    def paintEvent(self, event: QPaintEvent) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        self._draw_pupil(painter, LEFT_EYE_CENTER, self.left_offset,
                         self.left_pupil_scale, self.left_squish)
        self._draw_pupil(painter, RIGHT_EYE_CENTER, self.right_offset,
                         self.right_pupil_scale, self.right_squish)

        painter.end()

    def _draw_pupil(
        self, painter: QPainter, center: tuple[int, int],
        offset: QPointF, pupil_scale: float, squish
    ) -> None:
        """绘制单个瞳孔。squish 为 (sx, sy, angle_deg) 时做方向性挤压。"""
        cx, cy = center
        px = cx + offset.x()
        py = cy + offset.y()
        pr = PUPIL_RADIUS * pupil_scale

        painter.save()
        painter.translate(px, py)

        if squish is not None:
            sx, sy, angle = squish
            # 匹配 CSS transform: rotate(angle) scale(sx,sy) rotate(-angle)
            # CSS 矩阵：R(angle) * S(sx,sy) * R(-angle)
            # QPainter 从右向左乘：rotate(angle) → scale → rotate(-angle)
            # 效果：先转 -angle 对齐推动方向到 x 轴 → scale 沿 x 压缩 → 转回
            painter.rotate(angle)
            painter.scale(sx, sy)
            painter.rotate(-angle)

        painter.setBrush(QBrush(PUPIL_COLOR))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(QPointF(0, 0), pr, pr)

        painter.restore()


# ══════════════════════════════════════════════════════
#  LidWidget —— 眼睑覆盖层（QGraphicsOpacityEffect）
# ══════════════════════════════════════════════════════

class LidWidget(QLabel):
    """眼睑图片 QLabel，通过 QGraphicsOpacityEffect 控制透明度。
    默认 opacity=0 且 hide()，眨眼时 show() 并动画 opacity。
    """

    def __init__(self, parent: QWidget, lid_path: str,
                 container_w: int, container_h: int) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet("background: transparent;")
        self.setFixedSize(container_w, container_h)

        pix = QPixmap(lid_path)
        if not pix.isNull():
            self.setPixmap(pix.scaled(container_w, container_h,
                                      Qt.IgnoreAspectRatio, Qt.SmoothTransformation))

        self._opacity = QGraphicsOpacityEffect(self)
        self._opacity.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity)
        self.hide()

    def set_opacity(self, val: float) -> None:
        """设置 0.0~1.0 透明度。接近 0 时自动 hide 优化渲染。"""
        self._opacity.setOpacity(val)
        if val < 0.01 and self.isVisible():
            self.hide()
        elif val >= 0.01 and not self.isVisible():
            self.show()

    def opacity(self) -> float:
        return self._opacity.opacity()


# ══════════════════════════════════════════════════════
#  ChatBubble —— 聊天气泡弹窗
# ══════════════════════════════════════════════════════

class ChatBubble(QWidget):
    """独立 frameless 弹窗，圆角白底半透明 + 指向宠物的三角箭头。

    - 8 种指针位置，自动选择不溢出屏幕的最佳方向
    - duration_ms=0 时不自动消失（流式对话进行中）
    - update_text() 实时更新内容 + 自适应尺寸 + 重定位
    - paintEvent 根据 _pointer_position 在正确位置绘制三角箭头
    """

    BUBBLE_MAX_W  = 280
    POINTER_H     = 14             # 箭头区域高度/宽度
    MARGIN        = 4              # label 与指针之间的额外间距

    # ── 指针位置常量 ──
    POINTER_BOTTOM       = 0       # ▼ 底部居中（气泡在宠物上方）
    POINTER_TOP          = 1       # ▲ 顶部居中（气泡在宠物下方）
    POINTER_RIGHT        = 2       # ► 右侧居中（气泡在宠物左侧）
    POINTER_LEFT         = 3       # ◄ 左侧居中（气泡在宠物右侧）
    POINTER_BOTTOM_RIGHT = 4       # 右下角（气泡在宠物左上角）
    POINTER_BOTTOM_LEFT  = 5       # 左下角（气泡在宠物右上角）
    POINTER_TOP_RIGHT    = 6       # 右上角（气泡在宠物左下角）
    POINTER_TOP_LEFT     = 7       # 左上角（气泡在宠物右下角）

    def __init__(self, parent: QWidget, text: str, duration_ms: int = 5000):
        super().__init__(None)
        self.setWindowFlags(
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self._parent = parent
        self._duration = duration_ms
        self._full_text = text
        self._pointer_position = self.POINTER_BOTTOM  # 默认上方

        self._label = QLabel(text, self)
        self._label.setWordWrap(True)
        self._label.setStyleSheet("""
            QLabel {
                font-family: "Microsoft YaHei", "微软雅黑", "SimHei", "SimSun", sans-serif;
                font-size: 16px;
                background: rgba(255,255,255,0.92);
                color: #222;
                padding: 10px 14px;
                border-radius: 12px;
            }
        """)
        self._apply_size()
        self._position_near_parent()

        if duration_ms > 0:
            self._dismiss_timer = QTimer.singleShot(duration_ms, self._dismiss)
        else:
            self._dismiss_timer = None

    # ── 尺寸计算 ────────────────────────────────────────

    def _apply_size(self) -> None:
        """四边统一留白 POINTER_H + MARGIN，确保指针在任意方向都有空间。"""
        text = self._full_text or " "

        self._label.setText(text)
        self._label.setFixedWidth(self.BUBBLE_MAX_W)
        self._label.setMinimumHeight(0)
        self._label.setMaximumHeight(16777215)  # QWIDGETSIZE_MAX
        self._label.adjustSize()

        hint = self._label.sizeHint()
        label_h = max(hint.height(), 24)

        pad = self.POINTER_H + self.MARGIN  # = 18px 四边统一
        self._label.setFixedSize(self.BUBBLE_MAX_W, label_h)
        self._label.move(pad, pad)
        self.setFixedSize(self.BUBBLE_MAX_W + pad * 2,
                          label_h + pad * 2)

    # ── 三角箭头 ────────────────────────────────────────

    def paintEvent(self, event: QPaintEvent) -> None:
        """根据 self._pointer_position 在正确位置绘制指向宠物的三角箭头。"""
        super().paintEvent(event)

        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QBrush(QColor(255, 255, 255, 235)))
        painter.setPen(Qt.NoPen)

        lr = self._label.geometry()
        lx, ly = lr.left(), lr.top()
        lw, lh = lr.width(), lr.height()
        lcx, lcy = lr.center().x(), lr.center().y()
        tri_w = 18           # 侧边箭头底边宽度
        ps = self.POINTER_H  # 箭头高度
        leg = 18             # 角箭头直角边长

        pos = self._pointer_position
        path = QPainterPath()

        if pos == self.POINTER_BOTTOM:
            path.moveTo(lcx - tri_w // 2, ly + lh)
            path.lineTo(lcx + tri_w // 2, ly + lh)
            path.lineTo(lcx, ly + lh + ps)

        elif pos == self.POINTER_TOP:
            path.moveTo(lcx - tri_w // 2, ly)
            path.lineTo(lcx + tri_w // 2, ly)
            path.lineTo(lcx, ly - ps)

        elif pos == self.POINTER_RIGHT:
            path.moveTo(lx + lw, lcy - tri_w // 2)
            path.lineTo(lx + lw, lcy + tri_w // 2)
            path.lineTo(lx + lw + ps, lcy)

        elif pos == self.POINTER_LEFT:
            path.moveTo(lx, lcy - tri_w // 2)
            path.lineTo(lx, lcy + tri_w // 2)
            path.lineTo(lx - ps, lcy)

        elif pos == self.POINTER_BOTTOM_RIGHT:
            path.moveTo(lx + lw - leg, ly + lh)
            path.lineTo(lx + lw, ly + lh - leg)
            path.lineTo(lx + lw + ps * 0.7, ly + lh + ps * 0.7)

        elif pos == self.POINTER_BOTTOM_LEFT:
            path.moveTo(lx + leg, ly + lh)
            path.lineTo(lx, ly + lh - leg)
            path.lineTo(lx - ps * 0.7, ly + lh + ps * 0.7)

        elif pos == self.POINTER_TOP_RIGHT:
            path.moveTo(lx + lw - leg, ly)
            path.lineTo(lx + lw, ly + leg)
            path.lineTo(lx + lw + ps * 0.7, ly - ps * 0.7)

        elif pos == self.POINTER_TOP_LEFT:
            path.moveTo(lx + leg, ly)
            path.lineTo(lx, ly + leg)
            path.lineTo(lx - ps * 0.7, ly - ps * 0.7)

        path.closeSubpath()
        painter.drawPath(path)
        painter.end()

    # ── 智能定位 ────────────────────────────────────────

    def _position_near_parent(self) -> None:
        """按优先级尝试 8 个候选位置，选第一个不溢出屏幕的。"""
        if self._parent is None:
            return

        pg = self._parent.frameGeometry()
        bw, bh = self.width(), self.height()
        gap = 6

        # 宠物所在屏幕（多显示器安全）
        screen = QApplication.screenAt(pg.center())
        if screen is None:
            screen = QApplication.primaryScreen()
        sr = screen.availableGeometry()

        pcx, pcy = pg.center().x(), pg.center().y()
        pt, pb = pg.top(), pg.bottom()
        pl, pr = pg.left(), pg.right()

        # ── 候选列表：[(x, y, pointer_pos), ...] ──
        candidates: list[tuple[int, int, int]] = [
            # 1. 上方
            (pcx - bw // 2, pt - bh - gap, self.POINTER_BOTTOM),
            # 2. 下方
            (pcx - bw // 2, pb + gap, self.POINTER_TOP),
            # 3. 左侧
            (pl - bw - gap, pcy - bh // 2, self.POINTER_RIGHT),
            # 4. 右侧
            (pr + gap, pcy - bh // 2, self.POINTER_LEFT),
            # 5. 左上角
            (pl - bw - gap, pt - bh - gap, self.POINTER_BOTTOM_RIGHT),
            # 6. 右上角
            (pr + gap, pt - bh - gap, self.POINTER_BOTTOM_LEFT),
            # 7. 左下角
            (pl - bw - gap, pb + gap, self.POINTER_TOP_RIGHT),
            # 8. 右下角
            (pr + gap, pb + gap, self.POINTER_TOP_LEFT),
        ]

        best_pos = self.POINTER_BOTTOM
        best_xy = (0, 0)
        best_overflow = float("inf")
        found_perfect = False

        for bx, by, ptr_pos in candidates:
            cx = max(sr.left(), min(bx, sr.right() - bw))
            cy = max(sr.top(), min(by, sr.bottom() - bh))
            overflow = abs(cx - bx) + abs(cy - by)

            if overflow == 0:
                best_xy = (bx, by)
                best_pos = ptr_pos
                found_perfect = True
                break

            if overflow < best_overflow:
                best_overflow = overflow
                best_xy = (cx, cy)
                best_pos = ptr_pos

        # 兜底：如果没找到完美的，把非完美候选的指针应用到钳位位置
        if not found_perfect and best_overflow < float("inf"):
            pass  # best_xy / best_pos 已是最优

        self._pointer_position = best_pos
        self.move(best_xy[0], best_xy[1])
        self.update()

    def update_text(self, text: str) -> None:
        """替换全部文本并自适应尺寸 + 重定位。"""
        self._full_text = text
        self._apply_size()
        self._position_near_parent()

    def finish(self, final_text: str, stay_ms: int = 15000) -> None:
        """流式完成：设置最终文本，stay_ms 后自动消失。"""
        self.update_text(final_text)
        QTimer.singleShot(stay_ms, self._dismiss)

    def _dismiss(self):
        try:
            self.hide()
            self.deleteLater()
        except RuntimeError:
            pass


# ══════════════════════════════════════════════════════
#  ChatWorker —— 后台线程执行流式对话
# ══════════════════════════════════════════════════════

class ChatWorker(QThread):
    """在后台线程中调用 brain.chat_stream()，通过信号通知主线程。

    支持安全中断：调用 requestInterruption() 后，run() 在下一个 chunk 循环中退出。

    Signals (all delivered to main thread via queued connections):
        chunk_ready(str)  — 收到一个文本块（增量）
        chat_done(str)    — 对话完成（完整回复文本）
        chat_error(str)   — 出错（错误描述，或 "no_reply" 表示空回复）
    """

    chunk_ready = pyqtSignal(str)
    chat_done = pyqtSignal(str)
    chat_error = pyqtSignal(str)

    def __init__(self, brain, text: str, parent=None):
        super().__init__(parent)
        self.brain = brain
        self.text = text
        self.is_auto_query = False  # 由 PetWindow 设置，标记是否为自动查询

    def run(self) -> None:
        """在后台线程执行，逐块消费 brain.chat_stream()。"""
        full = ""
        try:
            for chunk in self.brain.chat_stream(self.text):
                if self.isInterruptionRequested():
                    return
                if chunk:
                    full += chunk
                    self.chunk_ready.emit(chunk)
            if self.isInterruptionRequested():
                return
            if full.strip():
                self.chat_done.emit(full)
            else:
                self.chat_error.emit("no_reply")
        except Exception as e:
            if not self.isInterruptionRequested():
                self.chat_error.emit(str(e))


# ══════════════════════════════════════════════════════
#  PetWindow —— 桌面宠物主窗口
# ══════════════════════════════════════════════════════

class PetWindow(QMainWindow):
    """桌面宠物主窗口 —— 透明无边框，body.png + 瞳孔跟踪 + lid 眨眼"""

    def __init__(self, brain=None, monitor=None, unlock_notifier=None) -> None:
        super().__init__()

        self.brain = brain
        self.monitor = monitor
        self._unlock_notifier = unlock_notifier

        self._drag_pos: QPoint | None = None
        self._win_w: int = DEFAULT_WINDOW_SIZE
        self._win_h: int = DEFAULT_WINDOW_SIZE

        # 学习提醒
        self._tray = None  # TrayManager 引用（双向同步用）

        self._study_reminder_enabled = True
        self._study_timer: QTimer | None = None

        # 30 秒思考超时（持久 QTimer，避免 killTimer 问题）
        self._thinking_timeout_timer = QTimer(self)
        self._thinking_timeout_timer.setSingleShot(True)
        self._thinking_timeout_timer.timeout.connect(self._on_thinking_timeout)

        # 子组件
        self._overlay: EyeOverlay | None = None
        self._lid_left: LidWidget | None = None
        self._lid_right: LidWidget | None = None

        # Mask 数据（预计算）
        self._mask_left: MaskData | None = None
        self._mask_right: MaskData | None = None

        # 眨眼状态机
        self._blink_state = "open"        # open | closing | closed | opening
        self._blink_elapsed_ms = 0
        self._blink_close_phase = int(BLINK_DURATION * 0.4)   # 128ms
        self._blink_hold_phase  = int(BLINK_DURATION * 0.2)   # 64ms
        self._blink_open_phase  = int(BLINK_DURATION * 0.4)   # 128ms

        # 待机检测
        self._mouse_still_ms = 0
        self._last_mouse_pos = QPoint(0, 0)

        # 呼吸浮动
        self._base_y: int = 0
        self._breath_elapsed_ms: int = 0
        self._is_dragging: bool = False
        self._in_breath_update: bool = False

        # 初始化子组件（顺序决定 Z 轴层级）
        self._setup_window()
        self._setup_pet_body()
        self._setup_masks()
        self._setup_overlay()
        self._setup_lids()
        self._setup_menu()
        self._setup_eye_timer()
        self._setup_blink_timer()
        self._schedule_next_blink()
        self._setup_unlock_handler()
        self._setup_study_reminder()

    # ── 窗口设置 ───────────────────────────────────────

    def _setup_window(self) -> None:
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground)

        self._central = QWidget(self)
        self._central.setAttribute(Qt.WA_TranslucentBackground)
        self._central.setStyleSheet("background: transparent;")
        self._central.installEventFilter(self)
        self.setCentralWidget(self._central)

    # ── 宠物身体 ───────────────────────────────────────

    def _setup_pet_body(self) -> None:
        """加载 body.png（400×400，含眼白和蓝色虹膜）。"""
        body_path = resource_path("resources/body.png")

        if not os.path.exists(body_path):
            # 回退：空窗口
            self.setFixedSize(self._win_w, self._win_h)
            self._central.setFixedSize(self._win_w, self._win_h)
            self._body_label = BodyLabel(self._central, on_double_click=self._show_chat_menu)
            self._body_label.setGeometry(0, 0, self._win_w, self._win_h)
            self._body_label.setAttribute(Qt.WA_TranslucentBackground)
            return

        # 读取图片尺寸
        img_size = QImageReader(body_path).size()
        if img_size.isValid() and img_size.width() > 0:
            self._win_w = img_size.width()
            self._win_h = img_size.height()

        self.setFixedSize(self._win_w, self._win_h)
        self._central.setFixedSize(self._win_w, self._win_h)

        self._body_label = BodyLabel(self._central, on_double_click=self._show_chat_menu)
        self._body_label.setGeometry(0, 0, self._win_w, self._win_h)
        self._body_label.setAlignment(Qt.AlignCenter)
        self._body_label.setAttribute(Qt.WA_TranslucentBackground)
        self._body_label.setPixmap(QPixmap(body_path))

    # ── Mask 预加载 ────────────────────────────────────

    def _setup_masks(self) -> None:
        """预计算 mask 数据（90×70 亮度矩阵）。"""
        left_path = resource_path("resources/mask-left.png")
        right_path = resource_path("resources/mask-right.png")
        self._mask_left = MaskData(left_path, EYE_CONTAINER_W, EYE_CONTAINER_H)
        self._mask_right = MaskData(right_path, EYE_CONTAINER_W, EYE_CONTAINER_H)

    # ── 瞳孔覆盖层 ─────────────────────────────────────

    def _setup_overlay(self) -> None:
        self._overlay = EyeOverlay(self._central)
        self._overlay.setGeometry(0, 0, self._win_w, self._win_h)
        self._overlay.raise_()
        self._overlay.show()

    # ── 眼睑覆盖层 ─────────────────────────────────────

    def _setup_lids(self) -> None:
        """创建 lid 图片 QLabel，中心对准眼位置。"""
        left_lid_path = resource_path("resources/lid-left.png")
        right_lid_path = resource_path("resources/lid-right.png")

        self._lid_left = LidWidget(self._central, left_lid_path,
                                   EYE_CONTAINER_W, EYE_CONTAINER_H)
        self._lid_right = LidWidget(self._central, right_lid_path,
                                    EYE_CONTAINER_W, EYE_CONTAINER_H)

        # 位置：使 widget 中心对准 eye_center
        self._lid_left.move(
            LEFT_EYE_CENTER[0] - EYE_CONTAINER_W // 2,
            LEFT_EYE_CENTER[1] - EYE_CONTAINER_H // 2)
        self._lid_right.move(
            RIGHT_EYE_CENTER[0] - EYE_CONTAINER_W // 2,
            RIGHT_EYE_CENTER[1] - EYE_CONTAINER_H // 2)

        self._lid_left.raise_()
        self._lid_right.raise_()

    # ── 瞳孔追踪定时器 (50ms) ──────────────────────────

    def _setup_eye_timer(self) -> None:
        self._eye_timer = QTimer(self)
        self._eye_timer.timeout.connect(self._update_eyes)
        self._eye_timer.start(TRACK_INTERVAL_MS)

    def _update_eyes(self) -> None:
        """每 50ms：计算目标偏移 → mask 约束 → 虹膜约束 → 低通滤波 → 挤压 → 重绘"""
        if self._overlay is None:
            return

        mouse = QCursor.pos()
        mouse_local = self.mapFromGlobal(mouse)

        # 待机检测
        if mouse == self._last_mouse_pos:
            self._mouse_still_ms += TRACK_INTERVAL_MS
        else:
            self._mouse_still_ms = 0
        self._last_mouse_pos = mouse
        is_idle = self._mouse_still_ms >= IDLE_TIMEOUT_MS

        # ── 左眼 ──
        target_l = self._calc_target_offset(
            LEFT_EYE_CENTER, mouse_local, is_idle, self._mask_left)
        self._overlay.left_offset = QPointF(
            lerp(self._overlay.left_offset.x(), target_l.x(), SMOOTH_FACTOR),
            lerp(self._overlay.left_offset.y(), target_l.y(), SMOOTH_FACTOR),
        )
        if self._blink_state == "open":
            self._overlay.left_pupil_scale = self._calc_pupil_scale(
                LEFT_EYE_CENTER, mouse_local)
        self._overlay.left_squish = self._calc_squish(self._overlay.left_offset)

        # ── 右眼 ──
        target_r = self._calc_target_offset(
            RIGHT_EYE_CENTER, mouse_local, is_idle, self._mask_right)
        self._overlay.right_offset = QPointF(
            lerp(self._overlay.right_offset.x(), target_r.x(), SMOOTH_FACTOR),
            lerp(self._overlay.right_offset.y(), target_r.y(), SMOOTH_FACTOR),
        )
        if self._blink_state == "open":
            self._overlay.right_pupil_scale = self._calc_pupil_scale(
                RIGHT_EYE_CENTER, mouse_local)
        self._overlay.right_squish = self._calc_squish(self._overlay.right_offset)

        self._overlay.update()

        # ── 呼吸浮动 ──
        if not self._is_dragging:
            # 懒初始化 _base_y
            if self._base_y == 0:
                self._base_y = self.y()
            self._breath_elapsed_ms += TRACK_INTERVAL_MS
            phase = (self._breath_elapsed_ms % BREATH_PERIOD_MS) / BREATH_PERIOD_MS
            offset_y = round(math.sin(phase * 2 * math.pi) * BREATH_AMPLITUDE)
            self._in_breath_update = True
            self.move(self.x(), self._base_y + offset_y)
            self._in_breath_update = False

    def _calc_target_offset(
        self, eye_center: tuple[int, int], mouse: QPoint,
        is_idle: bool, mask: MaskData | None
    ) -> QPointF:
        """计算目标瞳孔偏移（mask 约束 + 虹膜约束）。

        约束顺序（匹配 script.js）：
        1. mask 射线投射 → 2. 虹膜圆约束 → 3. 待机抖动
        """
        cx, cy = eye_center
        dx = mouse.x() - cx
        dy = mouse.y() - cy
        dist = math.sqrt(dx * dx + dy * dy)

        if dist < 0.5:
            if is_idle:
                return QPointF(
                    random.uniform(-IDLE_JITTER, IDLE_JITTER),
                    random.uniform(-IDLE_JITTER, IDLE_JITTER))
            return QPointF(0.0, 0.0)

        ux, uy = dx / dist, dy / dist

        # 非线性衰减（匹配 JS: t = clamp(dist/MAX_EFFECT_DISTANCE)）
        t = dist / (dist + MAX_EFFECT_DIST)

        # 原始目标偏移
        tx = ux * MAX_OFFSET_X * t
        ty = uy * MAX_OFFSET_Y * t

        # ── 1. Mask 射线投射约束 ──
        if mask is not None and mask.valid:
            tx, ty = mask.constrain_by_ray(tx, ty)
        else:
            # 回退：椭圆约束（匹配 JS mask 缺失时的行为）
            rx = (EYE_CONTAINER_W / 2.0) - PUPIL_RADIUS
            ry = (EYE_CONTAINER_H / 2.0) - PUPIL_RADIUS
            if rx > 0 and ry > 0:
                norm = (tx * tx) / (rx * rx) + (ty * ty) / (ry * ry)
                if norm > 1.0:
                    scale = 1.0 / math.sqrt(norm)
                    tx *= scale
                    ty *= scale
            else:
                tx = max(-MAX_OFFSET_X, min(MAX_OFFSET_X, tx))
                ty = max(-MAX_OFFSET_Y, min(MAX_OFFSET_Y, ty))

        # ── 2. 虹膜圆约束 ──
        iris_dist = math.hypot(tx, ty)
        if iris_dist > MAX_IRIS_OFFSET and iris_dist > 0.01:
            s = MAX_IRIS_OFFSET / iris_dist
            tx *= s
            ty *= s

        # ── 3. 待机抖动 ──
        if is_idle:
            tx *= 0.3
            tx += random.uniform(-IDLE_JITTER, IDLE_JITTER)
            ty += random.uniform(-IDLE_JITTER, IDLE_JITTER)

        return QPointF(tx, ty)

    def _calc_pupil_scale(self, eye_center: tuple[int, int],
                          mouse: QPoint) -> float:
        """鼠标靠近时瞳孔微微缩小（聚焦效果）。接近眼睛 <100px 时缩至 0.85。"""
        cx, cy = eye_center
        dx = mouse.x() - cx
        dy = mouse.y() - cy
        dist = math.sqrt(dx * dx + dy * dy)
        if dist < 100:
            return 0.85 + 0.15 * (dist / 100.0)
        return 1.0

    def _calc_squish(self, target: QPointF):
        """计算方向性挤压参数。

        瞳孔距虹膜边界 >70% 时，沿鼠标推动方向压扁（模拟软球撞墙）。
        返回 (sx, sy, angle_degrees) 或 None。
        """
        dist = math.hypot(target.x(), target.y())
        ratio = dist / MAX_IRIS_OFFSET if MAX_IRIS_OFFSET > 0 else 0

        if ratio <= SQUISH_THRESHOLD:
            return None

        strength = (ratio - SQUISH_THRESHOLD) / (1.0 - SQUISH_THRESHOLD)  # 0→1
        sx = 1.0 - strength * SQUISH_SX_FACTOR     # 1.0 → 0.78
        sy = 1.0 + strength * SQUISH_SY_FACTOR     # 1.0 → 1.10
        angle = math.degrees(math.atan2(target.y(), target.x()))

        return (sx, sy, angle)

    # ── 眨眼定时器 (50ms，驱动状态机) ──────────────────

    def _setup_blink_timer(self) -> None:
        self._blink_timer = QTimer(self)
        self._blink_timer.timeout.connect(self._blink_tick)
        self._blink_timer.start(50)

    def _schedule_next_blink(self) -> None:
        """随机安排下一次自动眨眼。"""
        interval = random.randint(BLINK_INTERVAL_MIN, BLINK_INTERVAL_MAX)
        QTimer.singleShot(interval, self._trigger_blink)

    def _trigger_blink(self) -> None:
        """触发眨眼（若已在眨眼则忽略）。"""
        if self._blink_state != "open":
            return
        self._blink_state = "closing"
        self._blink_elapsed_ms = 0

    def _blink_tick(self) -> None:
        """眨眼状态机：每 50ms 驱动 lid opacity + 瞳孔缩小。

        时序（严格匹配 CSS lidImgBlink 320ms）：:
          closing  0→128ms (40%): opacity 0→1, pupil 15px→9px
          closed 128→192ms (20%): opacity 1,   pupil 9px
          opening 192→320ms (40%): opacity 1→0, pupil 9px→15px
        """
        if self._blink_state == "open":
            return

        self._blink_elapsed_ms += 50

        if self._blink_state == "closing":
            t = min(self._blink_elapsed_ms / self._blink_close_phase, 1.0)
            self._set_lid_opacity(t)
            self._set_pupil_shrink(t)
            if t >= 1.0:
                self._blink_state = "closed"
                self._blink_elapsed_ms = 0

        elif self._blink_state == "closed":
            self._set_lid_opacity(1.0)
            self._set_pupil_shrink(1.0)
            if self._blink_elapsed_ms >= self._blink_hold_phase:
                self._blink_state = "opening"
                self._blink_elapsed_ms = 0

        elif self._blink_state == "opening":
            t = max(1.0 - self._blink_elapsed_ms / self._blink_open_phase, 0.0)
            self._set_lid_opacity(t)
            self._set_pupil_shrink(t)
            if t <= 0.0:
                self._blink_state = "open"
                self._set_lid_opacity(0.0)
                self._set_pupil_shrink(0.0)
                self._schedule_next_blink()

        if self._overlay:
            self._overlay.update()

    def _set_lid_opacity(self, val: float) -> None:
        if self._lid_left:
            self._lid_left.set_opacity(val)
        if self._lid_right:
            self._lid_right.set_opacity(val)

    def _set_pupil_shrink(self, t: float) -> None:
        """瞳孔缩放：t=0→正常(1.0), t=1→缩小(0.6, 即 9px/15px)。"""
        scale = 1.0 - t * 0.4  # 1.0 → 0.6
        if self._overlay:
            self._overlay.left_pupil_scale = scale
            self._overlay.right_pupil_scale = scale

    # ── 事件过滤（让子组件鼠标事件传到 PetWindow）──

    def eventFilter(self, obj, event) -> bool:
        from PyQt5.QtCore import QEvent
        if event.type() == QEvent.MouseButtonDblClick:
            self.mouseDoubleClickEvent(event)
            return True
        if event.type() == QEvent.MouseButtonPress:
            self._is_dragging = True
            if self._base_y != 0:
                self.move(self.x(), self._base_y)
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            return False
        if event.type() == QEvent.MouseMove and event.buttons() == Qt.LeftButton:
            if self._drag_pos is not None:
                self.move(event.globalPos() - self._drag_pos)
            return False
        if event.type() == QEvent.MouseButtonRelease:
            self._drag_pos = None
            self._base_y = self.y()
            self._breath_elapsed_ms = 0
            self._is_dragging = False
            return False
        return False

    # ── 拖拽 ──────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            # 暂停呼吸，归零偏移
            self._is_dragging = True
            if self._base_y != 0:
                self.move(self.x(), self._base_y)
            self._drag_pos = event.globalPos() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:
        if event.buttons() == Qt.LeftButton and self._drag_pos is not None:
            self.move(event.globalPos() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_pos = None
            # 恢复呼吸，从当前位置重新开始
            self._base_y = self.y()
            self._breath_elapsed_ms = 0
            self._is_dragging = False
            # 自动跟随：拖拽松手后气泡重定位到新位置
            if hasattr(self, "_active_bubble") and self._active_bubble is not None:
                try:
                    if self._active_bubble.isVisible():
                        self._active_bubble._position_near_parent()
                except RuntimeError:
                    pass

    def mouseDoubleClickEvent(self, event) -> None:
        if not self.isVisible():
            self.show()
            return
        self._show_chat_menu()

    def _show_chat_menu(self) -> None:
        """双击宠物 → 弹出快捷短语菜单。"""
        menu = QMenu(self)
        menu.addAction("💬 自由聊天…", self._do_chat)
        menu.addSeparator()
        menu.addAction("😂 讲个笑话", lambda: self._quick_chat("讲个笑话"))
        menu.addAction("💪 胡总辛苦了", lambda: self._quick_chat("胡总辛苦了"))
        menu.addAction("🌤 今天天气", self._query_weather)
        menu.addAction("📚 学习提醒",
            lambda: self._show_bubble(f"{USER_NAME}，该看会儿书啦～", 8000))
        menu.exec_(QCursor.pos())

    def _quick_chat(self, text: str) -> None:
        """快捷短语 → 流式发送给 AI（需 brain 可用）。"""
        if self.brain is None or not self.brain.is_available:
            self._show_bubble(f"{USER_NAME}，AI 还没接上呢～", 3000)
            return
        self._submit_streaming_query(text)

    def _safe_stop_worker(self):
        """安全停止 ChatWorker：请求中断 → 等待 3s → 超时则强制终止。"""
        if hasattr(self, "_chat_worker") and self._chat_worker is not None:
            worker = self._chat_worker
            if worker.isRunning():
                if _VERBOSE:
                    print("[PetWindow] 安全停止 worker")
                worker.requestInterruption()
                worker.wait(3000)
                if worker.isRunning():
                    worker.terminate()
                    worker.wait(1000)
            worker.deleteLater()
            self._chat_worker = None

    # ── 对话 ──────────────────────────────────────────

    def _do_chat(self) -> None:
        """弹出输入框 → 意图解析 → 本地回复或流式 Coze。"""
        if self.brain is None:
            if _VERBOSE:
                print("[PetWindow] brain 为 None")
            self._show_bubble(f"{USER_NAME}，我脑子还没接上呢～", 3000)
            return

        text, ok = QInputDialog.getText(
            self, "和宠物聊天",
            "对 🐱 说句话吧：",
        )
        if not ok or not text.strip():
            if _VERBOSE:
                print("[PetWindow] 用户取消或空输入")
            return

        user_input = text.strip()
        if _VERBOSE:
            print(f"[PetWindow] 用户输入: {user_input}")

        # ── 意图解析：系统查询本地回复，不调 API ──
        local_reply = self.brain.parse_intent(user_input)
        if local_reply is not None:
            if _VERBOSE:
                print("[PetWindow] 本地意图命中 → 直接回复")
            self._show_bubble(local_reply, duration_ms=15000)
            return

        # ── 以下仅对 Coze 对话生效 ──
        if self.brain.in_cooldown:
            self._show_bubble(f"{USER_NAME}，让我歇一下再聊～", 2000)
            return

        if not self.brain.is_available:
            self._show_bubble(f"{USER_NAME}，我还没接上 AI，请先设置 COZE_TOKEN 和 COZE_BOT_ID～", 4000)
            return

        if _VERBOSE:
            print(f"[PetWindow] 流式发送: {user_input}")

        # 安全终止上一个 worker
        self._safe_stop_worker()

        # 显示 "思考中" 气泡（duration_ms=0 不自动消失）
        self._show_bubble(f"{USER_NAME}，让我想想…", duration_ms=0)

        # 30 秒超时保护（持久 QTimer）
        self._thinking_timeout_timer.start(30000)

        # 启动后台流式 worker
        self._chat_worker = ChatWorker(self.brain, user_input)
        self._chat_worker.chunk_ready.connect(self._on_chunk)
        self._chat_worker.chat_done.connect(self._on_chat_done)
        self._chat_worker.chat_error.connect(self._on_chat_error)
        self._chat_worker.finished.connect(self._on_worker_finished)
        self._chat_worker.start()

    def _on_thinking_timeout(self) -> None:
        """30 秒还没收到回复 → 提示超时。"""
        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            try:
                current = getattr(self._active_bubble, "_full_text", "")
                if current == f"{USER_NAME}，让我想想…":
                    self._active_bubble.finish(f"{USER_NAME}，Coze 响应超时，稍后再试试吧～", stay_ms=5000)
            except RuntimeError:
                pass
        # 安全终止 worker
        self._safe_stop_worker()

    def _on_chunk(self, chunk: str) -> None:
        """收到流式文本块 → 实时追加到气泡。"""
        self._cancel_thinking_timeout()
        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            try:
                current = getattr(self._active_bubble, "_full_text", "")
                # 首次收到内容时去掉 "让我想想…"
                if current == f"{USER_NAME}，让我想想…":
                    worker = self.sender()
                    is_auto = getattr(worker, "is_auto_query", False)
                    prefix = "" if is_auto else f"{USER_NAME}，"
                    self._active_bubble.update_text(f"{prefix}{chunk}")
                else:
                    self._active_bubble.update_text(current + chunk)
            except RuntimeError:
                pass

    def _on_chat_done(self, full_text: str) -> None:
        """流式完成 → 最终文本 + 定时消失 + 存储记忆。"""
        if _VERBOSE:
            print(f"[PetWindow] 流式完成: {full_text[:50]}...")

        # 存储本轮对话到记忆
        worker = self.sender()
        user_text = getattr(worker, "text", "")
        if user_text and self.brain is not None:
            self.brain.remember(user_text, full_text)

        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            try:
                is_auto = getattr(worker, "is_auto_query", False)
                prefix = "" if is_auto else f"{USER_NAME}，"
                self._active_bubble.finish(f"{prefix}{full_text}", stay_ms=15000)
            except RuntimeError:
                pass

    def _on_chat_error(self, error: str) -> None:
        """流式出错 → 显示错误提示。"""
        if _VERBOSE:
            print(f"[PetWindow] 流式错误: {error}")
        if error == "no_reply":
            self._show_bubble(f"{USER_NAME}，AI 好像没想好怎么回…", 4000)
        else:
            self._show_bubble(f"{USER_NAME}，网络好像不太通，稍后再试试～", 4000)

    def _on_worker_finished(self) -> None:
        """Worker 线程结束，清理引用。"""
        self._cancel_thinking_timeout()
        if hasattr(self, "_chat_worker") and self._chat_worker is not None:
            self._chat_worker.deleteLater()
            self._chat_worker = None

    def _cancel_thinking_timeout(self) -> None:
        """取消思考超时定时器。"""
        if hasattr(self, "_thinking_timeout_timer"):
            self._thinking_timeout_timer.stop()

    # ── 解锁问候 + 天气查询 ────────────────────────────

    def _setup_unlock_handler(self) -> None:
        """连接解锁信号 → 自动查询天气。"""
        if self._unlock_notifier is not None:
            self._unlock_notifier.unlocked.connect(self._on_unlock)

    def _on_unlock(self) -> None:
        """解锁后延迟 2 秒查询天气。"""
        if _VERBOSE:
            print("[PetWindow] 检测到会话解锁")
        if self.brain is None or not self.brain.is_available:
            return
        # 延迟 2 秒，等网络恢复
        QTimer.singleShot(2000, self._query_weather)

    def _query_weather(self) -> None:
        """IP 定位 + 本地查和风天气，直接显示结果。"""
        if self.monitor is None:
            return
        try:
            result = self.monitor.get_weather_report()
            self._show_bubble(result, duration_ms=15000)
        except Exception as e:
            self._show_bubble(f"{USER_NAME}，{e}", duration_ms=5000)

    def _submit_streaming_query(self, text: str) -> None:
        """以流式方式提交查询（不弹出输入框），结果用气泡显示。"""
        if self.brain is None or not self.brain.is_available:
            return

        # 安全终止旧 worker
        self._safe_stop_worker()

        self._show_bubble(f"{USER_NAME}，让我想想…", duration_ms=0)
        self._chat_worker = ChatWorker(self.brain, text)
        self._chat_worker.is_auto_query = True  # 自动查询不加前缀
        self._chat_worker.chunk_ready.connect(self._on_chunk)
        self._chat_worker.chat_done.connect(self._on_chat_done)
        self._chat_worker.chat_error.connect(self._on_chat_error)
        self._chat_worker.finished.connect(self._on_worker_finished)
        self._chat_worker.start()

    # ── 学习提醒 ────────────────────────────────────────

    def _setup_study_reminder(self) -> None:
        """启动学习提醒定时器（每 10 分钟检查一次）。"""
        self._study_timer = QTimer(self)
        self._study_timer.timeout.connect(self._study_reminder_tick)
        self._study_timer.start(20 * 60 * 1000)  # 20 分钟

        # 恢复持久化设置
        self._load_settings()

    def set_tray_manager(self, tray) -> None:
        """设置托盘管理器引用，用于双向同步学习提醒状态。"""
        self._tray = tray

    def _toggle_visibility(self) -> None:
        """切换宠物窗口显示/隐藏，并同步托盘菜单勾选状态。"""
        if self.isVisible():
            self.hide()
            if self._tray is not None:
                self._tray.set_visibility_checked(False)
        else:
            self.show()
            self.raise_()
            self.activateWindow()
            if self._tray is not None:
                self._tray.set_visibility_checked(True)

    def dispose(self) -> None:
        """清理所有资源：停止定时器、关闭气泡、安全终止 worker。"""
        # 停止所有定时器
        for attr in ("_eye_timer", "_blink_timer", "_study_timer",
                      "_thinking_timeout_timer"):
            timer = getattr(self, attr, None)
            if timer is not None:
                timer.stop()

        # 安全停止对话 worker
        self._safe_stop_worker()

        # 关闭活跃气泡
        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            try:
                self._active_bubble.hide()
                self._active_bubble.deleteLater()
            except RuntimeError:
                pass
            self._active_bubble = None

    def _study_reminder_tick(self) -> None:
        """如果前台窗口未最大化且 30% 概率，弹出学习提醒。"""
        if not self._study_reminder_enabled:
            return

        if random.random() >= 0.3:
            return

        # 检查前台窗口是否最大化
        hwnd = ctypes.windll.user32.GetForegroundWindow()
        if hwnd and ctypes.windll.user32.IsZoomed(hwnd):
            return  # 全屏/最大化时不打扰

        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            return  # 已有气泡时不打扰

        self._show_bubble(f"{USER_NAME}，该看会儿书啦～", duration_ms=8000)

    def toggle_study_reminder(self, enabled: bool | None = None) -> bool:
        """切换学习提醒开关。返回当前状态。无参则翻转。"""
        if enabled is None:
            enabled = not self._study_reminder_enabled
        self._study_reminder_enabled = enabled
        # 同步托盘复选框
        if self._tray is not None:
            self._tray.set_study_checked(enabled)
        # 持久化
        self._save_settings()
        return self._study_reminder_enabled

    # ── 持久化设置 ────────────────────────────────────

    def _load_settings(self) -> None:
        """加载 QSettings 中的窗口位置和学习提醒状态。"""
        settings = QSettings("DesktopPet", "Settings")
        x = settings.value("window/x")
        y = settings.value("window/y")
        if x is not None and y is not None:
            self.move(int(x), int(y))
        self._base_y = self.y()  # 呼吸基准 Y
        study = settings.value("study_reminder")
        if study is not None:
            study_enabled = study == "true" or study is True
            self._study_reminder_enabled = study_enabled
            if self._tray is not None:
                self._tray.set_study_checked(study_enabled)

    def _save_settings(self) -> None:
        """保存窗口位置和学习提醒状态到 QSettings。"""
        settings = QSettings("DesktopPet", "Settings")
        pos = self.pos()
        settings.setValue("window/x", pos.x())
        settings.setValue("window/y", pos.y())
        settings.setValue("study_reminder", self._study_reminder_enabled)

    def moveEvent(self, event) -> None:
        """移动窗口时自动保存位置。呼吸移动跳过保存。"""
        super().moveEvent(event)
        if self._in_breath_update:
            return
        if hasattr(self, "_study_timer"):  # 确保初始化完成后才保存
            self._save_settings()

    def _show_bubble(self, text: str, duration_ms: int = 5000) -> None:
        """在宠物头顶显示聊天气泡。"""
        if _VERBOSE:
            print(f"[PetWindow] 显示气泡: {text[:50]}...")
        # 关闭旧气泡，防止重叠
        if hasattr(self, "_active_bubble") and self._active_bubble is not None:
            try:
                self._active_bubble.hide()
                self._active_bubble.deleteLater()
            except RuntimeError:
                pass
        bubble = ChatBubble(self, text, duration_ms)
        self._active_bubble = bubble  # 保持引用，防止 GC 回收
        bubble.show()

    # ── 右键菜单 ──────────────────────────────────────

    def _setup_menu(self) -> None:
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)

    def _show_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        title = QAction(f"🐱 {USER_NAME} 的桌面宠物", self)
        title.setEnabled(False)
        menu.addAction(title)
        menu.addSeparator()

        act_study = QAction("学习提醒", self)
        act_study.setCheckable(True)
        act_study.setChecked(self._study_reminder_enabled)
        act_study.triggered.connect(lambda checked: self.toggle_study_reminder(checked))
        menu.addAction(act_study)

        menu.addSeparator()

        act_hide = QAction("隐藏", self)
        act_hide.triggered.connect(self.hide)
        menu.addAction(act_hide)

        act_quit = QAction("退出", self)
        act_quit.triggered.connect(QApplication.quit)
        menu.addAction(act_quit)

        menu.exec_(self.mapToGlobal(pos))


# ══════════════════════════════════════════════════════
#  工具函数
# ══════════════════════════════════════════════════════

def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t
