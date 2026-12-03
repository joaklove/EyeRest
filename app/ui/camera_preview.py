"""Shared camera preview and status surface.

The preview only displays frames delivered by the active VisionWorker. It never
opens a camera, records video, or writes images to disk.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.i18n import get_translator, tr
from app.ui.theme import tokens
from app.utils.logger import get_logger

_log = get_logger(__name__)


class CameraPreview(QFrame):
    """Same-source camera frame held in memory only."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CameraPreview")
        self.setMinimumSize(280, 168)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Preferred,
        )
        self.setAccessibleName(tr("settings.camera_preview"))
        self.setAccessibleDescription(tr("settings.camera_preview_privacy"))
        self._image = QImage()

        self._placeholder = QWidget(self)
        self._placeholder.setObjectName("CameraPlaceholder")
        placeholder_layout = QVBoxLayout(self._placeholder)
        placeholder_layout.setContentsMargins(20, 8, 20, 8)
        placeholder_layout.setSpacing(5)
        placeholder_layout.addStretch(1)
        self._title = QLabel(self._placeholder)
        self._title.setObjectName("CameraPlaceholderTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        self._title.setStyleSheet(
            f"color: {tokens.TEXT_INVERTED}; font-size: 13px; font-weight: bold;"
        )
        placeholder_layout.addWidget(self._title)
        self._detail = QLabel(self._placeholder)
        self._detail.setObjectName("CameraPlaceholderDetail")
        self._detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._detail.setWordWrap(True)
        self._detail.setStyleSheet(
            f"color: {tokens.BORDER}; font-size: 11px;"
        )
        placeholder_layout.addWidget(self._detail)
        placeholder_layout.addStretch(1)

        overlay_layout = QVBoxLayout(self)
        overlay_layout.setContentsMargins(0, 0, 0, 0)
        overlay_layout.addWidget(self._placeholder)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return max(168, int(width * 0.60))

    def sizeHint(self) -> QSize:
        return QSize(360, 216)

    @property
    def has_frame(self) -> bool:
        return not self._image.isNull()

    @property
    def image(self) -> QImage:
        return self._image

    def set_frame(self, image: QImage) -> None:
        self._image = image.copy() if not image.isNull() else QImage()
        self._placeholder.setVisible(self._image.isNull())
        self.update()

    def clear_frame(self) -> None:
        self._image = QImage()
        self._placeholder.setVisible(True)
        self.update()

    def set_message(self, title: str, detail: str) -> None:
        self._title.setText(title)
        self._detail.setText(detail)

    def set_placeholder_visible(self, visible: bool) -> None:
        self._placeholder.setVisible(bool(visible))

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor(tokens.TEXT_PRIMARY))

        clip = QPainterPath()
        clip.addRoundedRect(self.rect(), tokens.RADIUS_MD, tokens.RADIUS_MD)
        painter.setClipPath(clip)
        if self._image.isNull():
            self._paint_camera_glyph(painter)
        else:
            scaled = self._image.scaled(
                self.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            x = max(0, (self.width() - scaled.width()) // 2)
            y = max(0, (self.height() - scaled.height()) // 2)
            painter.drawImage(x, y, scaled)
        painter.setClipping(False)
        painter.setPen(QPen(QColor(tokens.LAVENDER_DEEP), 1))
        painter.drawPath(clip)

    def _paint_camera_glyph(self, painter: QPainter) -> None:
        color = QColor(tokens.LAVENDER_DEEP)
        pen = QPen(color, 2)
        painter.setPen(pen)
        cx = self.width() // 2
        cy = int(self.height() * 0.31)
        body = QPainterPath()
        body.addRoundedRect(cx - 28, cy - 17, 56, 36, 7, 7)
        body.addRoundedRect(cx - 13, cy - 24, 26, 8, 3, 3)
        painter.drawPath(body)
        painter.drawEllipse(cx - 10, cy - 10, 20, 20)
        painter.setBrush(color)
        painter.drawEllipse(cx + 18, cy - 10, 4, 4)


class CameraPreviewPanel(QWidget):
    """Preview, status badge, privacy copy, and frame-quality handling."""

    _FIRST_FRAME_TIMEOUT_MS = 5000
    _BLACK_FRAME_LIMIT = 3
    _PREVIEW_DARK_PEAK = 96
    _PREVIEW_DARK_GAMMA = 0.55

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._camera_preview: CameraPreview | None = None
        self._camera_preview_label: QLabel | None = None
        self._camera_status_badge: QLabel | None = None
        self._vision_status_label: QLabel | None = None
        self._vision_detail_label: QLabel | None = None
        self._vision_hint_label: QLabel | None = None
        self._vision_status = "stopped"
        self._vision_error = ""
        self._preview_active = False
        self._has_camera_frame = False
        self._preview_timed_out = False
        self._black_frame_count = 0

        self._first_frame_timer = QTimer(self)
        self._first_frame_timer.setSingleShot(True)
        self._first_frame_timer.setInterval(self._FIRST_FRAME_TIMEOUT_MS)
        self._first_frame_timer.timeout.connect(self._on_first_frame_timeout)

        self._build_ui()
        self._update_vision_status()
        get_translator().add_listener(self._on_language_changed)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._camera_preview_label = QLabel(tr("settings.camera_preview"), self)
        self._camera_preview_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: 13px; font-weight: bold;"
        )
        header.addWidget(self._camera_preview_label)
        header.addStretch(1)
        self._camera_status_badge = QLabel("", self)
        self._camera_status_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._camera_status_badge.setStyleSheet(self._badge_style("stopped"))
        header.addWidget(self._camera_status_badge)
        layout.addLayout(header)

        self._camera_preview = CameraPreview(self)
        self._vision_status_label = self._camera_preview._title
        self._vision_detail_label = self._camera_preview._detail
        layout.addWidget(self._camera_preview, 1)

        self._vision_hint_label = QLabel(
            tr("settings.camera_preview_privacy"), self
        )
        self._vision_hint_label.setWordWrap(True)
        self._vision_hint_label.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: 11px;"
        )
        layout.addWidget(self._vision_hint_label)

    def set_privacy_hint_visible(self, visible: bool) -> None:
        """控制面板自带隐私说明标签（悬浮窗有自己的顶部提示，需隐藏）。"""
        if self._vision_hint_label is not None:
            self._vision_hint_label.setVisible(bool(visible))

    @property
    def camera_preview_active(self) -> bool:
        return self._preview_active

    @property
    def has_camera_frame(self) -> bool:
        return self._has_camera_frame

    @property
    def preview(self) -> CameraPreview | None:
        return self._camera_preview

    def set_camera_preview_active(self, active: bool) -> None:
        """Drop displayed frames whenever the page or window is hidden."""
        active = bool(active) and self.isVisible()
        if active == self._preview_active:
            return
        self._preview_active = active
        if not active:
            self._has_camera_frame = False
            self._preview_timed_out = False
            self._black_frame_count = 0
            self._first_frame_timer.stop()
            if self._camera_preview is not None:
                self._camera_preview.clear_frame()
        elif self._vision_status == "running" and not self._has_camera_frame:
            self._first_frame_timer.start()
        self._update_vision_status()

    def set_vision_status(self, status: str, error: str = "") -> None:
        status = str(status)
        if status != "running" or self._vision_status != "running":
            self._has_camera_frame = False
            self._preview_timed_out = False
            self._black_frame_count = 0
        self._vision_status = status
        self._vision_error = str(error or "")
        if status == "running":
            if self._preview_active and not self._has_camera_frame:
                self._first_frame_timer.start()
            else:
                self._first_frame_timer.stop()
        else:
            self._first_frame_timer.stop()
            if self._camera_preview is not None:
                self._camera_preview.clear_frame()
        self._update_vision_status()

    def update_camera_frame(self, frame: Any) -> None:
        """Convert a worker BGR frame to a mirrored, display-only QImage."""
        if (
            not self._preview_active
            or not self.isVisible()
            or self._vision_status != "running"
            or self._camera_preview is None
        ):
            return
        if self._is_black_frame(frame):
            self._black_frame_count += 1
            if self._black_frame_count >= self._BLACK_FRAME_LIMIT:
                self._has_camera_frame = False
                self._preview_timed_out = False
                self._camera_preview.clear_frame()
                self._first_frame_timer.start()
                self._update_vision_status()
            return
        self._black_frame_count = 0
        try:
            display_frame = self._brighten_frame_for_display(frame)
            image = self._opencv_frame_to_qimage(display_frame)
        except Exception:  # noqa: BLE001 - preview failure must not affect monitoring
            _log.exception("转换摄像头预览帧失败")
            return
        if image.isNull():
            return
        self._has_camera_frame = True
        self._preview_timed_out = False
        self._first_frame_timer.stop()
        self._camera_preview.set_frame(image)
        self._update_vision_status()

    @staticmethod
    def _is_black_frame(frame: Any) -> bool:
        """Treat only sustained all-black frames as a missing video signal."""
        try:
            import numpy as np

            if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
                return False
            return bool(frame.size and int(frame.max()) <= 8 and float(frame.std()) <= 1.0)
        except Exception:  # noqa: BLE001 - signal checks must not affect monitoring
            return False

    @staticmethod
    def _brighten_frame_for_display(frame: Any) -> Any:
        """Brighten dark previews without changing the analyzer's raw frame."""
        try:
            import numpy as np

            if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8:
                return frame
            peak = int(frame.max()) if frame.size else 0
            if peak == 0 or peak >= CameraPreviewPanel._PREVIEW_DARK_PEAK:
                return frame
            levels = np.arange(256, dtype=np.float32) / 255.0
            lut = np.clip(
                np.power(levels, CameraPreviewPanel._PREVIEW_DARK_GAMMA) * 255.0,
                0,
                255,
            ).astype(np.uint8)
            return lut[frame]
        except Exception:  # noqa: BLE001 - fall back to the original frame
            return frame

    @staticmethod
    def _opencv_frame_to_qimage(frame: Any) -> QImage:
        shape = getattr(frame, "shape", None)
        if shape is None or len(shape) != 3 or int(shape[2]) != 3:
            return QImage()
        height, width = int(shape[0]), int(shape[1])
        if width <= 0 or height <= 0:
            return QImage()
        source = QImage(
            frame.data,
            width,
            height,
            int(frame.strides[0]),
            QImage.Format.Format_BGR888,
        )
        if source.isNull():
            return QImage()
        image = source.copy()
        image.flip(Qt.Orientation.Horizontal)
        return image

    def _on_first_frame_timeout(self) -> None:
        if (
            self._vision_status == "running"
            and self._preview_active
            and not self._has_camera_frame
        ):
            self._preview_timed_out = True
            self._update_vision_status()

    @staticmethod
    def _badge_style(status: str) -> str:
        backgrounds = {
            "stopped": tokens.BG_SOFT,
            "starting": tokens.WARNING_SOFT,
            "running": tokens.PRIMARY_SOFT,
            "paused": tokens.BG_SOFT,
            "error": tokens.DANGER_SOFT,
            "unavailable": tokens.DANGER_SOFT,
        }
        return (
            f"QLabel {{ color: {tokens.TEXT_PRIMARY};"
            f" background-color: {backgrounds.get(status, tokens.BG_SOFT)};"
            f" border-radius: {tokens.RADIUS_PILL}px; padding: 4px 9px;"
            f" font-size: 11px; font-weight: bold; }}"
        )

    def _update_vision_status(self) -> None:
        if self._camera_preview is None or self._camera_status_badge is None:
            return
        status = self._vision_status
        badge_key = "settings.camera_badge_stopped"
        title_key = "settings.camera_empty_title"
        detail_key = "settings.camera_empty_detail"
        badge_status = "stopped"
        working = False

        if status == "starting":
            badge_key = "settings.camera_badge_starting"
            title_key = "settings.camera_starting_title"
            detail_key = "settings.camera_starting_detail"
            badge_status = "starting"
        elif status == "running" and self._has_camera_frame:
            badge_key = "settings.camera_badge_working"
            badge_status = "running"
            working = True
        elif status == "running" and self._preview_timed_out:
            badge_key = "settings.camera_badge_no_signal"
            title_key = "settings.camera_no_signal_title"
            detail_key = "settings.camera_no_signal_detail"
            badge_status = "error"
        elif status == "running":
            badge_key = "settings.camera_badge_running"
            title_key = "settings.camera_waiting_title"
            detail_key = "settings.camera_waiting_detail"
            badge_status = "running"
        elif status == "paused":
            badge_key = "settings.camera_badge_paused"
            title_key = "settings.camera_paused_title"
            detail_key = "settings.camera_paused_detail"
            badge_status = "paused"
        elif status == "error":
            badge_key = "settings.camera_badge_error"
            title_key = "settings.camera_error_title"
            detail_key = "settings.camera_error_detail"
            badge_status = "error"
        elif status == "unavailable":
            badge_key = "settings.camera_badge_unavailable"
            title_key = "settings.camera_unavailable_title"
            detail_key = "settings.camera_unavailable_detail"
            badge_status = "unavailable"

        title = "" if working else tr(title_key)
        detail = "" if working else tr(detail_key)
        if status == "error" and self._vision_error:
            detail = f"{self._vision_error}\n{detail}"
        self._camera_status_badge.setText(tr(badge_key))
        self._camera_status_badge.setStyleSheet(self._badge_style(badge_status))
        self._camera_preview.set_message(title, detail)
        self._camera_preview.set_placeholder_visible(not working)

    def retranslate_ui(self) -> None:
        if self._camera_preview_label is not None:
            self._camera_preview_label.setText(tr("settings.camera_preview"))
        if self._camera_preview is not None:
            self._camera_preview.setAccessibleName(tr("settings.camera_preview"))
            self._camera_preview.setAccessibleDescription(
                tr("settings.camera_preview_privacy")
            )
        if self._vision_hint_label is not None:
            self._vision_hint_label.setText(tr("settings.camera_preview_privacy"))
        self._update_vision_status()

    def _on_language_changed(self, _lang: str) -> None:
        self.retranslate_ui()

    def cleanup(self) -> None:
        self._first_frame_timer.stop()
        self._has_camera_frame = False
        if self._camera_preview is not None:
            self._camera_preview.clear_frame()
        get_translator().remove_listener(self._on_language_changed)

    def showEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(event)
        self.set_camera_preview_active(True)

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        self.set_camera_preview_active(False)
        super().hideEvent(event)
