"""桌面摄像头悬浮窗。

独立顶层小窗，复用 :class:`app.ui.camera_preview.CameraPreviewPanel` 显示
**同一个 VisionWorker 的帧**——本模块绝不打开第二个摄像头、不落盘任何图像。

设计要点：

* 带系统标题栏（可拖动、可拖边缘缩放），关闭按钮只隐藏窗口并通知调用方，
  不退出应用；应用退出由托盘/统一收尾负责。
* 平时置顶；检测到全屏内容消费（视频/游戏/演示）时自动退出置顶，
  退出全屏后自动恢复——沿用主程序注入的 ``fullscreen_provider``。
* 位置与尺寸由调用方持久化（写入 config.json，G 盘），本模块只负责给出
  ``geometry_string`` / ``apply_geometry``，不碰 QSettings（避免写 C 盘）。
"""

from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.i18n import get_translator, tr
from app.ui.camera_preview import CameraPreviewPanel
from app.ui.theme import tokens
from app.utils.logger import get_logger

logger = get_logger(__name__)


class CameraFloatWindow(QWidget):
    """可缩放的桌面摄像头小窗。

    Args:
        fullscreen_provider: 返回是否处于全屏内容消费的可调用对象。
        on_top: 是否启用平时置顶。
        geometry_string: 上次保存的 ``x,y,w,h``；空串表示用默认几何。
        parent: Qt 父对象；默认无父，保证主窗口隐藏时本窗仍显示。
    """

    #: 用户点了关闭按钮（调用方据此把 camera_float_enabled 置 False）
    close_requested = Signal()
    #: 置顶状态实际发生变化（全屏让位 / 恢复）
    pinned_changed = Signal(bool)

    _POLL_INTERVAL_MS = 1000
    _DEFAULT_W = 360
    _DEFAULT_H = 300
    _MIN_W = 280
    _MIN_H = 240

    def __init__(
        self,
        fullscreen_provider: Callable[[], bool] | None = None,
        on_top: bool = True,
        geometry_string: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._fullscreen_provider = fullscreen_provider
        self._on_top = bool(on_top)
        self._pinned = False
        self._panel = CameraPreviewPanel(self)
        # 悬浮窗顶部已有自己的隐私提示，隐藏面板自带的那条避免重复
        self._panel.set_privacy_hint_visible(False)

        self.setWindowTitle(tr("camera.float_title"))
        self.setObjectName("CameraFloatWindow")
        self.setMinimumSize(self._MIN_W, self._MIN_H)
        self.setWindowFlags(
            Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        hint = QLabel(tr("camera.float_hint"), self)
        hint.setObjectName("CameraFloatHint")
        hint.setWordWrap(True)
        hint.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
        )
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(hint, 1)
        layout.addLayout(header)
        layout.addWidget(self._panel, 1)
        self._hint = hint

        self._poll = QTimer(self)
        self._poll.setInterval(self._POLL_INTERVAL_MS)
        self._poll.timeout.connect(self._sync_pinned)

        if not self.apply_geometry(geometry_string):
            self.resize(self._DEFAULT_W, self._DEFAULT_H)
        self.set_pinned(self._on_top)
        get_translator().add_listener(self._on_language_changed)

    # ------------------------------------------------------------------
    # 帧 / 状态（转发给共享预览面板）
    # ------------------------------------------------------------------
    @property
    def preview_active(self) -> bool:
        """悬浮窗可见时才需要送帧，避免后台做无用转换。"""
        return self.isVisible()

    def update_camera_frame(self, frame: Any) -> None:
        self._panel.update_camera_frame(frame)

    def set_vision_status(self, status: str, error: str = "") -> None:
        self._panel.set_vision_status(status, error)

    # ------------------------------------------------------------------
    # 置顶 / 全屏让位
    # ------------------------------------------------------------------
    def set_on_top(self, enabled: bool) -> None:
        self._on_top = bool(enabled)
        self._sync_pinned()

    def _is_fullscreen(self) -> bool:
        if self._fullscreen_provider is None:
            return False
        try:
            return bool(self._fullscreen_provider())
        except Exception:  # noqa: BLE001 - 全屏检测失败时保持置顶
            logger.exception("悬浮窗全屏检测失败")
            return False

    def _sync_pinned(self) -> None:
        """按 on_top 与全屏状态切换置顶标志。

        切换 Qt 窗口标志会让 Windows 上的窗口隐藏，必须在之后重新 show，
        这是 Qt 的既定行为；用 was_visible 记住原状态避免误显示隐藏窗。
        """
        want = self._on_top and not self._is_fullscreen()
        if want == self._pinned:
            return
        was_visible = self.isVisible()
        self.setWindowFlag(
            Qt.WindowType.WindowStaysOnTopHint, want
        )
        self._pinned = want
        if was_visible:
            self.show()
        self.pinned_changed.emit(want)

    def set_pinned(self, pinned: bool) -> None:
        """供启动/测试设置期望置顶态（绕过 provider 判定）。"""
        self._on_top = bool(pinned)
        if pinned == self._pinned:
            return
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
        self._pinned = pinned
        if was_visible:
            self.show()
        self.pinned_changed.emit(pinned)

    # ------------------------------------------------------------------
    # 几何持久化（只给字符串，写入由调用方负责）
    # ------------------------------------------------------------------
    @property
    def geometry_string(self) -> str:
        g = self.geometry()
        return f"{g.x()},{g.y()},{g.width()},{g.height()}"

    def apply_geometry(self, value: str) -> bool:
        """应用 ``x,y,w,h``；格式非法或空串返回 False（调用方用默认几何）。"""
        if not value:
            return False
        try:
            parts = [int(part) for part in str(value).split(",")]
            if len(parts) != 4:
                return False
            x, y, w, h = parts
            if w < self._MIN_W or h < self._MIN_H:
                return False
        except (TypeError, ValueError):
            return False
        self.setGeometry(x, y, w, h)
        return True

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(event)
        self._panel.set_camera_preview_active(True)
        self._poll.start()

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        self._panel.set_camera_preview_active(False)
        self._poll.stop()
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt 命名)
        """关闭按钮只隐藏窗口；是否退出应用由托盘统一入口决定。"""
        event.ignore()
        self.hide()
        self.close_requested.emit()

    def retranslate_ui(self) -> None:
        self.setWindowTitle(tr("camera.float_title"))
        if self._hint is not None:
            self._hint.setText(tr("camera.float_hint"))
        self._panel.retranslate_ui()

    def _on_language_changed(self, _lang: str) -> None:
        self.retranslate_ui()

    def cleanup(self) -> None:
        self._poll.stop()
        self._panel.cleanup()
        try:
            get_translator().remove_listener(self._on_language_changed)
        except Exception:  # noqa: BLE001 - 退出阶段监听器可能已注销
            pass
