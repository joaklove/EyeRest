"""Design System 通用组件（V0.7「芽芽陪伴」）。

仅放跨页面复用的最小原子组件。组件内部颜色、字号、圆角全部从
:mod:`app.ui.theme.tokens` 取，保证桌面端与方案 3 的视觉语言一致。
"""

from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import assets, tokens


def rgba(hex_color: str, alpha: float) -> str:
    """``#RRGGBB`` → ``rgba(r, g, b, a)``（QSS 圆底/软背景用）。"""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


class SoftCard(QFrame):
    """奶油纸卡：柔和边框与方案 3 的大圆角。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("SoftCard")
        self.setStyleSheet(
            f"QFrame#SoftCard {{"
            f"  background-color: {tokens.BG_SURFACE};"
            f"  border: 1px solid {tokens.BORDER_SOFT};"
            f"  border-radius: {tokens.RADIUS_LG};"
            f"}}"
        )


class SectionTitle(QLabel):
    """区块标题：靠字重与留白建立层级，不依赖装饰竖线。"""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY};"
            f"font-size: {tokens.H2}px;"
            f"font-weight: {tokens.WEIGHT_BOLD};"
            f"padding-left: 0px;"
            f"border: none;"
        )


class PrimaryButton(QPushButton):
    """珊瑚主操作按钮。"""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {tokens.CORAL};"
            f"  color: {tokens.TEXT_INVERTED};"
            f"  border: none;"
            f"  border-radius: {tokens.RADIUS_BUTTON}px;"
            f"  padding: {tokens.BUTTON_PAD_V}px {tokens.BUTTON_PAD_H}px;"
            f"  font-size: {tokens.BODY}px;"
            f"  font-weight: {tokens.WEIGHT_BOLD};"
            f"}}"
            f"QPushButton:hover {{ background-color: {tokens.CORAL_DEEP}; }}"
            f"QPushButton:pressed {{ background-color: {tokens.CORAL_DEEP}; }}"
            f"QPushButton:focus {{ border: 2px solid {tokens.CORAL_DEEP}; }}"
            f"QPushButton:disabled {{ background-color: {tokens.BORDER}; color: {tokens.TEXT_DISABLED}; }}"
        )


class GhostButton(QPushButton):
    """奶油纸面次按钮。"""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumHeight(38)
        self.setStyleSheet(
            f"QPushButton {{"
            f"  background-color: {tokens.BG_SURFACE};"
            f"  color: {tokens.TEXT_PRIMARY};"
            f"  border: 1px solid {tokens.BORDER};"
            f"  border-radius: {tokens.RADIUS_BUTTON}px;"
            f"  padding: {tokens.BUTTON_PAD_V}px {tokens.BUTTON_PAD_H}px;"
            f"  font-size: {tokens.BODY}px;"
            f"  font-weight: {tokens.WEIGHT_MEDIUM};"
            f"}}"
            f"QPushButton:hover {{ background-color: {tokens.BG_RAISED}; border-color: {tokens.LAVENDER_TEXT}; }}"
            f"QPushButton:pressed {{ background-color: {tokens.BG_SOFT}; }}"
            f"QPushButton:disabled {{ color: {tokens.TEXT_DISABLED}; border-color: {tokens.BORDER_SOFT}; }}"
        )


class NoScrollSpinBox(QSpinBox):
    """禁滚轮数值框（设置页使用，鼠标滚轮不会改变数值）。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setMinimumHeight(34)
        self.setStyleSheet(
            f"QSpinBox {{"
            f"  background-color: {tokens.BG_SURFACE};"
            f"  color: {tokens.TEXT_PRIMARY};"
            f"  border: 1px solid {tokens.BORDER};"
            f"  border-radius: {tokens.RADIUS_MD};"
            f"  padding: 4px 12px;"
            f"  font-size: {tokens.BODY}px;"
            f"}}"
            f"QSpinBox:focus {{ border-color: {tokens.CORAL_DEEP}; }}"
        )

    def wheelEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        event.ignore()


class StatTile(QFrame):
    """今日数据小方块（展示板风格：彩色圆底图标 + 数值 + 标签 竖排）。"""

    def __init__(
        self,
        icon: str,
        label: str,
        value: str = "--",
        accent: str = tokens.PRIMARY,
        parent: Optional[QWidget] = None,
        icon_asset: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StatTile")
        self._accent = accent
        self._build(icon, label, icon_asset)
        self.set_value(value)

    def _build(self, icon: str, label: str, icon_asset: Optional[str] = None) -> None:
        self.setStyleSheet(
            f"QFrame#StatTile {{"
            f"  background-color: {rgba(self._accent, 0.10)};"
            f"  border: 1px solid {rgba(self._accent, 0.20)};"
            f"  border-radius: {tokens.RADIUS_LG}px;"
            f"}}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 14, 10, 12)
        layout.setSpacing(6)
        layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # 彩色圆底图标（有插画资产用插画，否则回退 emoji 文字）
        self._icon = QLabel(icon, self)
        self._icon.setFixedSize(36, 36)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setStyleSheet(
            f"QLabel {{ background-color: {rgba(self._accent, 0.14)};"
            f" border-radius: 18px; font-size: 16px; }}"
        )
        if icon_asset and assets.has(icon_asset):
            self._icon.setText("")
            self._icon.setPixmap(assets.pixmap(icon_asset, 24))
        layout.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignHCenter)

        # 数值
        self._value = QLabel("--", self)
        font = QFont()
        font.setPointSize(tokens.H3)
        font.setWeight(tokens.WEIGHT_BOLD)
        self._value.setFont(font)
        self._value.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; background: transparent;"
        )
        self._value.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._value)

        # 标签
        self._label = QLabel(label, self)
        self._label.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px; background: transparent;"
        )
        self._label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout.addWidget(self._label)

    def set_value(self, value: str) -> None:
        self._value.setText(value)


class RhythmCard(QFrame):
    """照顾方式卡：语义底色、倒计时与真实进度条。"""

    def __init__(
        self,
        icon: str,
        title: str,
        accent: str = tokens.PRIMARY,
        parent: Optional[QWidget] = None,
        icon_asset: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self._accent = accent
        self.setObjectName("RhythmCard")
        self.setStyleSheet(
            f"QFrame#RhythmCard {{"
            f"  background-color: {rgba(accent, 0.10)};"
            f"  border: 1px solid {rgba(accent, 0.20)};"
            f"  border-radius: {tokens.RADIUS_LG}px;"
            f"}}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 14)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        self._icon = QLabel(icon, self)
        self._icon.setFixedSize(36, 36)
        self._icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon.setStyleSheet(
            f"QLabel {{ background-color: {rgba(accent, 0.20)};"
            f" border-radius: 14px; font-size: 15px; }}"
        )
        if icon_asset and assets.has(icon_asset):
            self._icon.setText("")
            self._icon.setPixmap(assets.pixmap(icon_asset, 24))
        top.addWidget(self._icon)
        self._title = QLabel(title, self)
        self._title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.SECONDARY}px;"
            f" font-weight: {tokens.WEIGHT_MEDIUM}; background: transparent;"
        )
        top.addWidget(self._title)
        top.addStretch(1)
        layout.addLayout(top)

        self._value = QLabel("--", self)
        font = QFont()
        font.setPointSize(22)
        font.setWeight(tokens.WEIGHT_BOLD)
        self._value.setFont(font)
        self._value.setStyleSheet(
            f"color: {self._accent}; background: transparent;"
        )
        layout.addWidget(self._value)

        self._progress = QProgressBar(self)
        self._progress.setRange(0, 100)
        self._progress.setValue(0)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(6)
        self._progress.setStyleSheet(
            f"QProgressBar {{ background-color: {rgba(accent, 0.14)};"
            f" border: none; border-radius: 3px; }}"
            f"QProgressBar::chunk {{ background-color: {accent}; border-radius: 3px; }}"
        )
        layout.addWidget(self._progress)

    def set_value(self, value: str) -> None:
        self._value.setText(value)

    def set_progress(self, value: int) -> None:
        self._progress.setValue(max(0, min(100, int(value))))
