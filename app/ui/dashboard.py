"""Dashboard 首页（V0.7「芽芽陪伴」）。

* 问候 + 实时状态
* 芽芽 Buddy Card：气泡、吉祥物、下一次休息与大倒计时
* 今日小收获：真实统计，不做扣分与虚假打卡
* 接下来会发生什么 + 快捷设置
* 四种照顾方式与底部操作

保留既有测试/业务接口：``_status_label`` / ``_status_dot``、
``_active_time_label`` / ``_uptime_label``、``_progress_bar``、
``_countdown_label`` / ``_countdown_title``、三个统计 legacy 别名与
``_rhythm_rows``。所有数据刷新方法保持原语义。
"""

from __future__ import annotations

import math
from typing import Any, Optional

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.core.event_bus import EventBus
from app.i18n import get_translator, tr
from app.ui.theme import (
    GhostButton,
    PrimaryButton,
    RhythmCard,
    SectionTitle,
    SoftCard,
    StatTile,
    assets,
    tokens,
)
from app.ui.theme.components import rgba
from app.utils.logger import get_logger

logger = get_logger(__name__)


def _display_font(point_size: int) -> QFont:
    """品牌展示字体（圆体）；未加载成功时回退系统字体。"""
    font = QFont()
    if tokens.FONT_DISPLAY:
        font.setFamily(tokens.FONT_DISPLAY)
    font.setPointSize(point_size)
    font.setWeight(tokens.WEIGHT_BOLD)
    return font


# ---------------------------------------------------------------------------
# 状态颜色（保留原 COLOR_PRIMARY 等以兼容 _state_display）
# ---------------------------------------------------------------------------
COLOR_PRIMARY = tokens.PRIMARY
COLOR_WARNING = tokens.WARNING
COLOR_DANGER = tokens.DANGER
COLOR_GRAY = tokens.TEXT_MUTED
COLOR_TEXT = tokens.TEXT_PRIMARY
COLOR_TEXT_SECONDARY = tokens.TEXT_SECONDARY
COLOR_CARD_BG = tokens.BG_SURFACE
COLOR_PAGE_BG = tokens.BG_CANVAS
COLOR_PROGRESS_BG = tokens.BG_SOFT


# ---------------------------------------------------------------------------
# 卡片容器（保留以兼容旧引用，软阴影 + 圆角）
# ---------------------------------------------------------------------------
class _CardFrame(QFrame):
    """白色圆角卡片容器（V0.6：暖色 + 柔阴影 + 极淡边框）。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setStyleSheet(
            f"""
            QFrame#card {{
                background-color: {tokens.BG_SURFACE};
                border-radius: {tokens.RADIUS_LG}px;
                border: 1px solid {tokens.BORDER_SOFT};
            }}
            """
        )
        try:
            shadow = QGraphicsDropShadowEffect(self)
            shadow.setBlurRadius(18)
            shadow.setOffset(0, 2)
            shadow.setColor(QColor(77, 54, 113, 24))
            self.setGraphicsEffect(shadow)
        except Exception:  # noqa: BLE001
            pass


class _QuickTile(QFrame):
    """快捷设置入口（圆底图标 + 标题 + 当前值）。

    注意：不能用 QPushButton 做容器——其 sizeHint 基于文字而非子布局，
    子内容会被裁剪；QFrame 由布局驱动尺寸，点击用 mousePressEvent 发信号。
    """

    clicked = Signal()

    def __init__(
        self,
        label: str,
        parent: Optional[QWidget] = None,
        icon_asset: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet(
            f"QFrame {{ background-color: transparent;"
            f" border: none; border-radius: {tokens.RADIUS_MD}px; }}"
        )
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(4)
        chip = QLabel(self)
        chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chip.setFixedSize(36, 36)
        chip.setStyleSheet(
            f"QLabel {{ background-color: {tokens.LAVENDER};"
            f" border-radius: 14px; }}"
        )
        if icon_asset and assets.has(icon_asset):
            chip.setPixmap(assets.pixmap(icon_asset, 23))
        else:
            chip.setText("•")
        col.addWidget(chip, alignment=Qt.AlignmentFlag.AlignCenter)
        self._label = QLabel(label, self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: 10px;"
            f" font-weight: {tokens.WEIGHT_MEDIUM}; background: transparent;"
        )
        col.addWidget(self._label)
        self._sub = QLabel("", self)
        self._sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub.setStyleSheet(
            f"color: {tokens.TEXT_MUTED}; font-size: 9px; background: transparent;"
        )
        col.addWidget(self._sub)

    def set_sub(self, text: str) -> None:
        self._sub.setText(text)

    def set_label(self, text: str) -> None:
        self._label.setText(text)

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class _HarvestStat(QFrame):
    """珊瑚收获卡里的迷你统计值（白字、透明底）。"""

    def __init__(self, label: str, value: str = "--", parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(3)
        col.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._value = QLabel(value, self)
        self._value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._value.setStyleSheet(
            f"color: {tokens.TEXT_INVERTED}; font-size: 15px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        col.addWidget(self._value)
        self._label = QLabel(label, self)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet(
            "color: rgba(255, 255, 255, 0.82); font-size: 9px; background: transparent;"
        )
        col.addWidget(self._label)

    def set_value(self, value: str) -> None:
        self._value.setText(value)

    def set_label(self, value: str) -> None:
        self._label.setText(value)


class _BuddyArt(QWidget):
    """芽芽与薰衣草圆底（同层绘制，避免布局互相遮挡）。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setFixedSize(170, 190)

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(tokens.LAVENDER))
        painter.drawEllipse(QRectF(7, 34, 156, 156))
        pm = assets.pixmap("sprout_buddy", 150)
        painter.drawPixmap(QRectF(10, 9, 150, 181), pm, QRectF(pm.rect()))
        painter.end()


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
class Dashboard(QWidget):
    """Dashboard 首页。"""

    quick_break_requested = Signal()
    pause_30m_requested = Signal()
    reset_requested = Signal()
    #: 用户点击快捷设置入口（跳转设置页）
    open_settings_requested = Signal()

    def __init__(
        self,
        timer_engine: Any,
        break_engine: Any,
        state_machine: Any,
        usage_service: Any,
        event_bus: Optional[EventBus] = None,
        parent: Optional[QWidget] = None,
        screen_session_engine: Any = None,
        blink_engine: Any = None,
        move_engine: Any = None,
        blink_stats_provider: Any = None,
        habit_stats_provider: Any = None,
        settings_provider: Any = None,
    ) -> None:
        super().__init__(parent)
        self._timer = timer_engine
        self._break = break_engine
        self._state_machine = state_machine
        self._usage = usage_service
        self._bus = event_bus
        self._session = screen_session_engine
        self._blink = blink_engine
        self._move = move_engine
        self._blink_stats = blink_stats_provider
        self._habit_stats = habit_stats_provider
        #: 设置读取回调（MainWindow 传入 break_service.get_all_settings），
        #: 用于快捷设置入口显示当前值
        self._settings_provider = settings_provider

        self._rhythm_title: Optional[QLabel] = None
        self._rhythm_rows: dict[str, dict] = {}
        self._watered = False
        self._harvest_total: Optional[QLabel] = None
        self._harvest_leaves: list[QLabel] = []
        self._water_btn: Optional[QPushButton] = None
        self._buddy_speech: Optional[QLabel] = None
        self._buddy_description: Optional[QLabel] = None
        self._next_time_label: Optional[QLabel] = None
        self._care_subtitle: Optional[QLabel] = None
        self._adjust_button: Optional[QPushButton] = None
        self._buddy_next_label: Optional[QLabel] = None
        self._buddy_heading: Optional[QLabel] = None
        self._timer_suffix_label: Optional[QLabel] = None
        self._next_title_label: Optional[QLabel] = None
        self._next_event_label: Optional[QLabel] = None
        self._next_event_sub_label: Optional[QLabel] = None
        self._next_note_label: Optional[QLabel] = None
        self._harvest_title_label: Optional[QLabel] = None
        self._harvest_note_label: Optional[QLabel] = None
        self._habit_summary_label: Optional[QLabel] = None
        # 今日数据三列的取值标签由 legacy 别名暴露（见 _build_today_card）：
        # ``_break_count_label`` → 远眺、``_skipped_label`` → 活动、``_natural_label`` → 长休。
        # 三列各自取独立数据源，不再共用一个求和值。

        self.setup_ui()
        self._subscribe_events()
        self.update_display()
        get_translator().add_listener(self._on_language_changed)

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------
    def setup_ui(self) -> None:
        """构建 Dashboard 主页（V0.6 暖色版：滚动区 + 分区块）。"""
        self.setObjectName("bgCanvasScope")
        self.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 滚动区
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setStyleSheet(
            f"QScrollArea {{ background-color: {tokens.BG_CANVAS}; border: none; }}"
        )
        outer.addWidget(scroll)

        content = QWidget(scroll)
        content.setObjectName("bgCanvasScope")
        content.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        scroll.setWidget(content)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(28, 20, 28, 22)
        layout.setSpacing(16)

        # ① 问候与状态
        layout.addWidget(self._build_hero())

        # ② 芽芽陪伴 + 今日收获 / 下一步
        playground = QHBoxLayout()
        playground.setSpacing(14)
        playground.addWidget(self._build_buddy_card(), 5)
        care = QVBoxLayout()
        care.setSpacing(14)
        care.addWidget(self._build_today_stats_card())
        care.addWidget(self._build_status_card())
        playground.addLayout(care, 3)
        layout.addLayout(playground)

        # ③ 四种照顾方式
        layout.addWidget(self._build_rhythm_grid())
        # ④ 快捷操作
        layout.addLayout(self._build_quick_actions())
        layout.addStretch(1)

    # ------------------------------------------------------------------
    # ① Hero：问候横幅（暖色渐变 + 问候语 + 专注时长胶囊）
    # ------------------------------------------------------------------
    def _build_hero(self) -> QWidget:
        """问候、屏幕暴露时长与状态 chip。"""
        wrap = QWidget(self)
        wrap.setObjectName("bgCanvasScope")
        wrap.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        layout = QHBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        text_col = QVBoxLayout()
        text_col.setSpacing(4)
        self._hero_greeting = QLabel(tr("dashboard.buddy_greeting"), wrap)
        self._hero_greeting.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; background: transparent;"
            f" font-family: '{tokens.FONT_DISPLAY or 'Microsoft YaHei UI'}';"
        )
        self._hero_greeting.setFont(_display_font(24))
        text_col.addWidget(self._hero_greeting)
        self._hero_wish = QLabel(tr("dashboard.buddy_subtitle", time="00:00"), wrap)
        self._hero_wish.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.SECONDARY}px;"
            f" background: transparent;"
        )
        self._hero_wish.setWordWrap(True)
        text_col.addWidget(self._hero_wish)
        layout.addLayout(text_col, 1)

        right = QVBoxLayout()
        right.setSpacing(6)
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        self._status_dot = QLabel("●", wrap)
        self._status_dot.setStyleSheet(
            f"color: {tokens.PRIMARY}; font-size: 12px; background: transparent;"
        )
        badge_row.addWidget(self._status_dot)
        self._status_label = QLabel(tr("state.active"), wrap)
        self._status_label.setStyleSheet(
            f"color: {tokens.PRIMARY_TEXT}; font-size: {tokens.CAPTION}px;"
            f" font-weight: {tokens.WEIGHT_MEDIUM};"
            f" background-color: {tokens.PRIMARY_SOFT};"
            f" border-radius: {tokens.RADIUS_PILL}px; padding: 5px 12px;"
        )
        badge_row.addWidget(self._status_label)
        right.addLayout(badge_row)

        time_row = QHBoxLayout()
        time_row.setSpacing(6)
        self._active_time_label = QLabel("--:--:--", wrap)
        self._active_time_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.CAPTION}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        time_row.addWidget(self._active_time_label)
        self._uptime_label = QLabel("", wrap)
        self._uptime_label.setStyleSheet(
            f"color: {tokens.TEXT_MUTED}; font-size: {tokens.CAPTION}px; background: transparent;"
        )
        time_row.addWidget(self._uptime_label)
        right.addLayout(time_row)
        layout.addLayout(right)
        return wrap

    # ------------------------------------------------------------------
    # ② 芽芽 Buddy Card
    # ------------------------------------------------------------------
    def _build_buddy_card(self) -> QWidget:
        card = QFrame(self)
        card.setObjectName("BuddyCard")
        card.setMinimumHeight(330)
        card.setStyleSheet(
            f"QFrame#BuddyCard {{ background-color: {tokens.CREAM};"
            f" border: 1px solid {tokens.BG_SURFACE};"
            f" border-radius: 28px; }}"
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 6)
        shadow.setColor(QColor(77, 54, 113, 28))
        card.setGraphicsEffect(shadow)

        layout = QHBoxLayout(card)
        layout.setContentsMargins(26, 24, 22, 22)
        layout.setSpacing(12)

        chat = QVBoxLayout()
        chat.setSpacing(7)
        label = QLabel(tr("dashboard.buddy_next_label"), card)
        self._buddy_next_label = label
        label.setStyleSheet(
            f"color: {tokens.CORAL_DEEP}; font-size: {tokens.CAPTION}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        chat.addWidget(label)
        heading = QLabel(tr("dashboard.buddy_title"), card)
        self._buddy_heading = heading
        heading.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; background: transparent;"
            f" font-family: '{tokens.FONT_DISPLAY or 'Microsoft YaHei UI'}';"
        )
        heading.setFont(_display_font(24))
        heading.setWordWrap(True)
        chat.addWidget(heading)
        self._buddy_description = QLabel(tr("dashboard.buddy_description"), card)
        self._buddy_description.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.SECONDARY}px;"
            f" background: transparent;"
        )
        self._buddy_description.setWordWrap(True)
        chat.addWidget(self._buddy_description)
        chat.addSpacing(6)

        self._countdown_title = QLabel(tr("dashboard.next_break_title"), card)
        self._countdown_title.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
            f" background: transparent;"
        )
        chat.addWidget(self._countdown_title)
        timer_row = QHBoxLayout()
        timer_row.setSpacing(9)
        self._countdown_label = QLabel("--:--", card)
        self._countdown_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; background: transparent;"
        )
        self._countdown_label.setFont(_display_font(42))
        timer_row.addWidget(self._countdown_label)
        suffix = QLabel(tr("dashboard.timer_suffix"), card)
        self._timer_suffix_label = suffix
        suffix.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
            f" background: transparent;"
        )
        timer_row.addWidget(suffix, alignment=Qt.AlignmentFlag.AlignBottom)
        timer_row.addStretch(1)
        chat.addLayout(timer_row)

        self._progress_bar = QProgressBar(card)
        self._progress_bar.setRange(0, 100)
        self._progress_bar.setValue(0)
        self._progress_bar.setTextVisible(False)
        self._progress_bar.setFixedHeight(7)
        self._progress_bar.setStyleSheet(
            f"QProgressBar {{ background-color: {tokens.ACCENT_SOFT}; border: none;"
            f" border-radius: 4px; }}"
            f"QProgressBar::chunk {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:0,"
            f" stop:0 {tokens.PRIMARY}, stop:1 {tokens.SUN}); border-radius: 4px; }}"
        )
        chat.addWidget(self._progress_bar)
        chat.addStretch(1)
        layout.addLayout(chat, 1)

        art = QVBoxLayout()
        art.setSpacing(8)
        self._buddy_speech = QLabel(tr("dashboard.buddy_speech"), card)
        self._buddy_speech.setWordWrap(True)
        self._buddy_speech.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._buddy_speech.setStyleSheet(
            f"QLabel {{ color: {tokens.TEXT_SECONDARY}; background-color: {tokens.BG_RAISED};"
            f" border: 1px solid {tokens.BORDER_SOFT}; border-radius: 15px;"
            f" padding: 10px 12px; font-size: 10px; }}"
        )
        art.addWidget(self._buddy_speech)
        art.addWidget(_BuddyArt(card), alignment=Qt.AlignmentFlag.AlignHCenter)
        art.addStretch(1)
        layout.addLayout(art)
        return card

    # ------------------------------------------------------------------
    # ② 四层节奏卡（4 个 RhythmCard 并排）
    # ------------------------------------------------------------------
    def _build_rhythm_grid(self) -> QWidget:
        wrap = QWidget(self)
        wrap.setObjectName("bgCanvasScope")
        wrap.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        layout = QVBoxLayout(wrap)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = SectionTitle(tr("dashboard.care_title"), wrap)
        self._rhythm_title = title
        title_col.addWidget(title)
        subtitle = QLabel(tr("dashboard.care_subtitle"), wrap)
        self._care_subtitle = subtitle
        subtitle.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.CAPTION}px;"
            f" background: transparent;"
        )
        title_col.addWidget(subtitle)
        title_row.addLayout(title_col)
        title_row.addStretch(1)
        adjust = QPushButton(tr("dashboard.adjust_plan"), wrap)
        self._adjust_button = adjust
        adjust.setCursor(Qt.CursorShape.PointingHandCursor)
        adjust.setStyleSheet(
            f"QPushButton {{ color: {tokens.CORAL_DEEP}; background: transparent;"
            f" border: none; font-size: {tokens.CAPTION}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; padding: 4px; }}"
        )
        adjust.clicked.connect(self.open_settings_requested.emit)
        title_row.addWidget(adjust, alignment=Qt.AlignmentFlag.AlignBottom)
        layout.addLayout(title_row)

        row = QHBoxLayout()
        row.setSpacing(10)
        items = [
            ("blink", "👁", tr("dashboard.rhythm_blink"), tokens.RHYTHM_BLINK, "icon_blink"),
            ("short", "🌿", tr("dashboard.rhythm_short"), tokens.RHYTHM_LOOK, "icon_lookaway"),
            ("move", "🚶", tr("dashboard.rhythm_move"), tokens.RHYTHM_MOVE, "icon_move"),
            ("long", "🧘", tr("dashboard.rhythm_long"), tokens.RHYTHM_DEEP, "icon_deep"),
        ]
        self._rhythm_widgets: dict[str, RhythmCard] = {}
        for key, icon, title_text, accent, asset in items:
            card = RhythmCard(icon=icon, title=title_text, accent=accent,
                              parent=wrap, icon_asset=asset)
            row.addWidget(card, 1)
            self._rhythm_widgets[key] = card
            self._rhythm_rows[key] = {
                "value": card._value,  # type: ignore[attr-defined]
                "bar": card._progress,  # type: ignore[attr-defined]
            }
        layout.addLayout(row)
        return wrap

    def _make_dummy_bar(self) -> QProgressBar:
        """为兼容 _refresh_rhythm 中的 row["bar"] 引用，创建一个隐藏 bar。

        V0.6 不再画传统进度条（用 rhythm widget 自身的视觉替代），
        但保留属性以便旧的 update_display 调用不报错。
        """
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        bar.setVisible(False)
        return bar

    # ------------------------------------------------------------------
    # ③ 当前状态卡（含小角色 + 下一次提醒）
    # ------------------------------------------------------------------
    def _build_status_card(self) -> QWidget:
        """下一步提示 + 四个快捷设置入口。"""
        card = _CardFrame(self)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(9)

        title = QLabel(tr("dashboard.next_title"), card)
        self._next_title_label = title
        title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H3}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        layout.addWidget(title)

        event = QHBoxLayout()
        event.setSpacing(10)
        icon = QLabel("☀", card)
        icon.setFixedSize(36, 36)
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setStyleSheet(
            f"color: {tokens.WARNING}; background-color: {tokens.SUN_SOFT};"
            f" border-radius: 14px; font-size: 18px;"
        )
        event.addWidget(icon)
        text = QVBoxLayout()
        text.setSpacing(2)
        event_title = QLabel(tr("dashboard.next_event"), card)
        self._next_event_label = event_title
        event_title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.SECONDARY}px;"
            f" font-weight: {tokens.WEIGHT_MEDIUM}; background: transparent;"
        )
        text.addWidget(event_title)
        event_sub = QLabel(tr("dashboard.next_event_sub"), card)
        self._next_event_sub_label = event_sub
        event_sub.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: 10px; background: transparent;"
        )
        text.addWidget(event_sub)
        event.addLayout(text, 1)
        self._next_time_label = QLabel("--:--", card)
        self._next_time_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H3}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        event.addWidget(self._next_time_label)
        layout.addLayout(event)

        note = QLabel(tr("dashboard.next_note"), card)
        self._next_note_label = note
        note.setWordWrap(True)
        note.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: 10px; background: transparent;"
        )
        layout.addWidget(note)

        divider = QFrame(card)
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"QFrame {{ background-color: {tokens.BORDER_SOFT}; border: none; }}")
        layout.addWidget(divider)
        layout.addLayout(self._build_quick_settings_row(card))
        return card

    # ------------------------------------------------------------------
    # ④ 快捷设置卡（4 个可点击圆形入口 + 当前值副文本）
    # ------------------------------------------------------------------
    def _build_quick_settings_row(self, parent: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        items = [
            (tr("dashboard.quick_position"), "position", "icon_position"),
            (tr("dashboard.quick_intensity"), "intensity", "icon_intensity"),
            (tr("dashboard.quick_sound"), "sound", "icon_sound"),
            (tr("dashboard.quick_more"), "more", "icon_more"),
        ]
        self._quick_tiles: dict[str, _QuickTile] = {}
        for label, key, asset in items:
            tile = _QuickTile(label, parent, icon_asset=asset)
            tile.clicked.connect(self.open_settings_requested.emit)
            row.addWidget(tile, 1)
            self._quick_tiles[key] = tile
        self.refresh_quick_values()
        return row

    def _build_quick_settings_card(self) -> QWidget:
        """兼容旧调用：独立快捷设置卡。"""
        card = _CardFrame(self)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(12)
        title = QLabel(tr("dashboard.quick_settings_title"), card)
        title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H3}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        layout.addWidget(title)
        layout.addLayout(self._build_quick_settings_row(card))
        layout.addStretch(1)
        return card

    def refresh_quick_values(self) -> None:
        """刷新快捷设置入口的当前值副文本（从 settings_provider 读取）。"""
        if self._settings_provider is None:
            return
        try:
            settings = dict(self._settings_provider() or {})
        except Exception:  # noqa: BLE001
            logger.exception("读取设置用于快捷入口显示失败")
            return
        mapping = {
            "position": (
                "cue_position",
                {
                    "default": "settings.position_default",
                    "bottom_left": "settings.position_bottom_left",
                    "bottom_right": "settings.position_bottom_right",
                    "top_left": "settings.position_top_left",
                    "top_right": "settings.position_top_right",
                    "custom": "settings.position_custom",
                },
            ),
            "intensity": (
                "cue_intensity",
                {
                    "quiet": "settings.intensity_quiet",
                    "standard": "settings.intensity_standard",
                    "prominent": "settings.intensity_prominent",
                },
            ),
            "sound": (
                "sound_scheme",
                {
                    "breath": "settings.sound_breath",
                    "wood": "settings.sound_wood",
                    "glass": "settings.sound_glass",
                    "nature": "settings.sound_nature",
                    "bell": "settings.sound_bell",
                },
            ),
        }
        for tile_key, (setting_key, value_map) in mapping.items():
            tile = self._quick_tiles.get(tile_key)
            if tile is None:
                continue
            raw = str(settings.get(setting_key, ""))
            text_key = value_map.get(raw)
            tile.set_sub(tr(text_key) if text_key else "")
        # 「更多设置」入口副文本固定为版本号
        more = self._quick_tiles.get("more")
        if more is not None:
            from app.config import defaults as _defaults
            more.set_sub(f"v{_defaults.APP_VERSION}")

    # ------------------------------------------------------------------
    # ⑤ 今日数据（5 个 StatTile）
    # ------------------------------------------------------------------
    def _build_today_stats_card(self) -> QWidget:
        """今日小收获：只展示真实累计，不做扣分或断签。"""
        card = QFrame(self)
        card.setObjectName("HarvestCard")
        card.setStyleSheet(
            f"QFrame#HarvestCard {{ background-color: {tokens.CORAL};"
            f" border: none; border-radius: 24px; }}"
        )
        shadow = QGraphicsDropShadowEffect(card)
        shadow.setBlurRadius(22)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(230, 109, 88, 36))
        card.setGraphicsEffect(shadow)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(7)

        top = QHBoxLayout()
        top.setSpacing(6)
        title = QLabel(tr("dashboard.today_title"), card)
        self._harvest_title_label = title
        title.setStyleSheet(
            "color: rgba(255, 255, 255, 0.88); font-size: 11px;"
            " font-weight: 700; background: transparent;"
        )
        top.addWidget(title)
        top.addStretch(1)
        self._harvest_leaves = []
        for color in (tokens.SUN, tokens.LAVENDER_DEEP, tokens.PRIMARY_SOFT, tokens.ACCENT_SOFT):
            leaf = QLabel(card)
            leaf.setFixedSize(10, 16)
            leaf.setStyleSheet(
                f"QLabel {{ background-color: rgba(255, 255, 255, 0.25);"
                f" border-radius: 7px 2px 7px 2px; }}"
            )
            leaf._leaf_color = color  # type: ignore[attr-defined]
            self._harvest_leaves.append(leaf)
            top.addWidget(leaf)
        layout.addLayout(top)

        self._harvest_total = QLabel(tr("dashboard.harvest_total", count=0), card)
        self._harvest_total.setStyleSheet(
            "color: #FFFFFF; font-size: 19px; font-weight: 700; background: transparent;"
        )
        self._harvest_total.setWordWrap(True)
        layout.addWidget(self._harvest_total)
        note = QLabel(tr("dashboard.harvest_note"), card)
        self._harvest_note_label = note
        note.setWordWrap(True)
        note.setStyleSheet(
            "color: rgba(255, 255, 255, 0.82); font-size: 10px; background: transparent;"
        )
        layout.addWidget(note)

        self._habit_summary_label = QLabel("", card)
        self._habit_summary_label.setWordWrap(True)
        self._habit_summary_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: 11px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: rgba(255, 255, 255, 0.16);"
            f" border-radius: 8px; padding: 5px 7px;"
        )
        layout.addWidget(self._habit_summary_label)

        row = QHBoxLayout()
        row.setSpacing(2)
        self._active_tile = _HarvestStat(tr("dashboard.stat_active"), "--", card)
        self._blink_tile = _HarvestStat(tr("dashboard.stat_blink_cues"), "0", card)
        look_away = _HarvestStat(tr("dashboard.rhythm_short"), "0", card)
        move_tile = _HarvestStat(tr("dashboard.rhythm_move"), "0", card)
        long_tile = _HarvestStat(tr("dashboard.rhythm_long"), "0", card)
        self._look_tile = look_away
        self._move_tile = move_tile
        self._long_tile = long_tile
        self._break_count_label = {"value": look_away._value}  # type: ignore[attr-defined]
        self._skipped_label = {"value": move_tile._value}  # type: ignore[attr-defined]
        self._natural_label = {"value": long_tile._value}  # type: ignore[attr-defined]
        for tile in (self._active_tile, self._blink_tile, look_away, move_tile, long_tile):
            row.addWidget(tile, 1)
        layout.addLayout(row)

        self._water_btn = QPushButton(tr("dashboard.water_buddy"), card)
        self._water_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._water_btn.setStyleSheet(
            "QPushButton { color: #FFFFFF; background: rgba(255, 255, 255, 0.14);"
            " border: 1px solid rgba(255, 255, 255, 0.42); border-radius: 12px;"
            " padding: 6px 10px; font-size: 11px; font-weight: 700; }"
            "QPushButton:hover { background: rgba(255, 255, 255, 0.22); }"
            "QPushButton:disabled { color: rgba(255, 255, 255, 0.78); }"
        )
        self._water_btn.clicked.connect(self._on_water_buddy)
        layout.addWidget(self._water_btn)
        return card

    def _on_water_buddy(self) -> None:
        """仅本次会话的轻反馈，不写入统计或设置。"""
        if self._watered:
            return
        self._watered = True
        if self._buddy_speech is not None:
            self._buddy_speech.setText(tr("dashboard.buddy_watered_speech"))
        if self._water_btn is not None:
            self._water_btn.setText(tr("dashboard.watered"))
            self._water_btn.setEnabled(False)

    # ------------------------------------------------------------------
    # ⑥ 休息倒计时卡（已并入"当前状态"，保留为软删占位）
    # ------------------------------------------------------------------
    def _build_break_countdown_card(self) -> QWidget:
        wrap = QWidget(self)
        wrap.setObjectName("bgCanvasScope")
        wrap.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        lay = QVBoxLayout(wrap)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        return wrap

    # ------------------------------------------------------------------
    # ⑥+ 引言卡（展示板：适当的停顿，是为了更好的前行）
    # ------------------------------------------------------------------
    def _build_quote_card(self) -> QWidget:
        card = QFrame(self)
        card.setObjectName("QuoteCard")
        card.setStyleSheet(
            f"QFrame#QuoteCard {{"
            f"  background-color: qlineargradient(x1:0, y1:0, x2:1, y2:1,"
            f"    stop:0 {tokens.ACCENT_SOFT}, stop:1 {rgba(tokens.ACCENT, 0.35)});"
            f"  border: 1px solid {rgba(tokens.ACCENT_DEEP, 0.25)};"
            f"  border-radius: {tokens.RADIUS_XL}px;"
            f"}}"
        )
        layout = QVBoxLayout(card)
        layout.setContentsMargins(22, 18, 22, 18)
        layout.setSpacing(6)

        leaf = QLabel(card)
        leaf.setPixmap(assets.pixmap("plant", 40))
        leaf.setFixedSize(44, 44)
        leaf.setScaledContents(False)
        layout.addWidget(leaf)
        layout.addStretch(1)

        line1 = QLabel(tr("dashboard.quote_line1"), card)
        line1.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H3}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        layout.addWidget(line1)
        line2 = QLabel(tr("dashboard.quote_line2"), card)
        line2.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.BODY}px; background: transparent;"
        )
        layout.addWidget(line2)
        layout.addStretch(1)
        return card

    # ------------------------------------------------------------------
    # ⑦ 底部快捷操作
    # ------------------------------------------------------------------
    def _build_quick_actions(self) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(10)

        self._break_btn = PrimaryButton(tr("common.rest_now"), self)
        self._break_btn.clicked.connect(self.quick_break_requested.emit)

        self._pause_btn = GhostButton(tr("common.pause_30m"), self)
        self._pause_btn.clicked.connect(self.pause_30m_requested.emit)

        self._reset_btn = GhostButton(tr("dashboard.reset_timer"), self)
        self._reset_btn.clicked.connect(self.reset_requested.emit)

        row.addWidget(self._break_btn, 2)
        row.addWidget(self._pause_btn, 1)
        row.addWidget(self._reset_btn, 1)
        return row

    # ------------------------------------------------------------------
    # 旧的 _build_* 占位方法（保留以兼容可能的外部调用）
    # ------------------------------------------------------------------
    def _build_status_card_legacy(self) -> QWidget:  # noqa: D401
        return QWidget()

    def _build_rhythm_card(self) -> QWidget:  # noqa: D401
        return QWidget()

    def _create_rhythm_row(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401
        return None

    def _build_active_time_card(self) -> QWidget:  # noqa: D401
        return QWidget()

    def _build_today_stats_card_legacy(self) -> QWidget:  # noqa: D401
        return QWidget()

    def _create_stat_block(self, *args: Any, **kwargs: Any) -> None:  # noqa: D401
        return None

    def _button_style(self, *args: Any, **kwargs: Any) -> str:  # noqa: D401
        return ""

    # ------------------------------------------------------------------
    # 事件订阅 / 清理
    # ------------------------------------------------------------------
    def _subscribe_events(self) -> None:
        if self._bus is None:
            return
        try:
            from app.core.event_bus import EventType
            self._bus.subscribe(EventType.STATE_CHANGED, self._on_state_changed)
        except Exception:  # noqa: BLE001
            logger.exception("订阅 STATE_CHANGED 失败")

    def _unsubscribe_events(self) -> None:
        if self._bus is None:
            return
        try:
            from app.core.event_bus import EventType
            self._bus.unsubscribe(EventType.STATE_CHANGED, self._on_state_changed)
        except Exception:  # noqa: BLE001
            logger.exception("取消 STATE_CHANGED 订阅失败")

    def cleanup(self) -> None:
        try:
            get_translator().remove_listener(self._on_language_changed)
        except Exception:  # noqa: BLE001
            pass
        self._unsubscribe_events()

    def _on_state_changed(self, payload: Any) -> None:
        """状态变化事件回调（V0.6 简化为直接刷新）。"""
        try:
            self.update_display()
        except Exception:  # noqa: BLE001
            logger.exception("处理状态变化事件失败")

    def _on_language_changed(self, lang: str) -> None:
        self.retranslate_ui()

    # ------------------------------------------------------------------
    # update_display + 刷新（V0.6 仍兼容旧 _refresh_* 接口）
    # ------------------------------------------------------------------
    def update_display(self) -> None:
        self._refresh_status()
        active_seconds = self._safe_get_active_seconds()
        self._active_time_label.setText(self._usage.format_duration(active_seconds))
        uptime = self._safe_get_app_uptime()
        self._uptime_label.setText(
            tr("dashboard.uptime_format", time=self._usage.format_duration(uptime))
        )
        self._hero_greeting.setText(tr("dashboard.buddy_greeting"))
        self._hero_wish.setText(
            tr("dashboard.buddy_subtitle", time=self._usage.format_short_duration(active_seconds))
        )
        state_name = self._safe_get_state_name()
        if self._buddy_description is not None:
            self._buddy_description.setText(
                tr("dashboard.buddy_paused_description")
                if state_name == "PAUSED"
                else tr("dashboard.buddy_description")
            )
        if self._buddy_speech is not None and not self._watered:
            self._buddy_speech.setText(
                tr("dashboard.buddy_paused_speech")
                if state_name == "PAUSED"
                else tr("dashboard.buddy_speech")
            )
        self._refresh_rhythm()
        self._refresh_countdown(active_seconds)
        self._refresh_today_stats()

    def _refresh_status(self) -> None:
        state_name = self._safe_get_state_name()
        state_text, color = self._state_display(state_name)
        self._status_label.setText(state_text)
        self._status_dot.setStyleSheet(
            f"color: {color}; font-size: 12px; background: transparent;"
        )
        self._status_label.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.CAPTION}px;"
            f" font-weight: {tokens.WEIGHT_MEDIUM};"
            f" background-color: {rgba(color, 0.16)};"
            f" border-radius: {tokens.RADIUS_PILL}px; padding: 3px 12px;"
        )

    def _state_display(self, state_name: str) -> tuple[str, str]:
        mapping = {
            "ACTIVE": ("state.active", tokens.PRIMARY),
            "IDLE": ("state.idle", tokens.WARNING),
            "BREAK_WARNING": ("state.break_warning", tokens.WARNING),
            "SHORT_BREAK": ("state.short_break", tokens.INFO),
            "LONG_BREAK": ("state.long_break", tokens.INFO),
            "PAUSED": ("state.paused", tokens.TEXT_MUTED),
            "LOCKED": ("state.locked", tokens.TEXT_MUTED),
            "SLEEP": ("state.sleep", tokens.TEXT_MUTED),
            "INACTIVE": ("state.inactive", tokens.TEXT_MUTED),
        }
        key, color = mapping.get(state_name, ("state.active", tokens.PRIMARY))
        return tr(key), color

    def _refresh_rhythm(self) -> None:
        if not self._rhythm_rows:
            return
        state = self._safe_session_state()
        blink_remaining = 0.0
        blink_total = 60.0
        if self._blink is not None:
            try:
                blink_remaining = float(self._blink.seconds_until_next_cue())
                blink_total = max(1.0, float(self._blink.cue_interval))
            except Exception:  # noqa: BLE001
                logger.exception("读取眨眼倒计时失败")

        short_remaining = self._safe_get_remaining_seconds()
        long_remaining = self._safe_get_long_remaining_seconds()
        long_total = max(long_remaining, float(self._safe_get_long_work_duration()))

        move_remaining = None
        move_total = 0.0
        if self._move is not None:
            try:
                move_remaining = float(self._move.get_remaining_seconds())
                move_total = max(1.0, float(self._move.interval))
                move_remaining = None  # type: ignore[assignment]
            except Exception:  # noqa: BLE001
                move_remaining = None

        self._set_rhythm_row("blink", blink_remaining, blink_total, state)
        self._set_rhythm_row(
            "short",
            short_remaining,
            short_remaining + self._safe_get_active_seconds(),
            state,
        )
        if move_remaining is not None:
            self._set_rhythm_row("move", move_remaining, move_total, state)
        self._set_rhythm_row("long", long_remaining, long_total, state)

    def _set_rhythm_row(
        self, key: str, remaining: float, total: float, state: str
    ) -> None:
        row = self._rhythm_rows.get(key)
        if row is None:
            return
        if state == "AWAY":
            row["value"].setText(tr("dashboard.rhythm_away"))
            return
        if state == "OFF":
            row["value"].setText(tr("dashboard.rhythm_off"))
            row["bar"].setValue(0)
            return
        if not math.isfinite(remaining):
            row["value"].setText("--:--")
            row["bar"].setValue(0)
            return
        text = self._usage.format_short_duration(remaining)
        row["value"].setText(text)
        if math.isfinite(total) and total > 0:
            progress = int(max(0.0, min(1.0, 1.0 - remaining / total)) * 100)
            row["bar"].setValue(progress)

    def _refresh_countdown(self, active_seconds: float) -> None:
        remaining = self._safe_get_remaining_seconds()
        total = active_seconds + remaining
        progress = 0
        if total > 0:
            progress = min(100, int((active_seconds / total) * 100))
        self._progress_bar.setValue(progress)
        self._countdown_label.setText(
            self._usage.format_short_duration(remaining)
            if math.isfinite(remaining)
            else "--:--"
        )
        if self._next_time_label is not None:
            self._next_time_label.setText(self._countdown_label.text())
        state_name = self._safe_get_state_name()
        if state_name in ("SHORT_BREAK", "LONG_BREAK"):
            self._countdown_title.setText(tr("dashboard.break_in_progress"))
            self._countdown_label.setText(tr("dashboard.breaking"))
        elif state_name == "BREAK_WARNING":
            self._countdown_title.setText(tr("dashboard.break_upcoming"))
        else:
            self._countdown_title.setText(tr("dashboard.next_break_title"))

    def _refresh_today_stats(self) -> None:
        summary: dict[str, Any] = {}
        try:
            summary = self._usage.get_today_summary()
        except Exception:  # noqa: BLE001
            logger.exception("获取今日摘要失败")

        # 专注时长
        active_seconds = self._safe_get_active_seconds()
        if self._active_tile is not None:
            self._active_tile.set_value(self._usage.format_short_duration(active_seconds))

        # 眨眼提示次数：优先读取独立引擎的实时统计；未接线时回退到
        # UsageService 的今日摘要，避免首页与统计页对同一份数据给出不同结果。
        blink_value = str(max(0, int(summary.get("blink_cues", 0))))
        if self._blink_stats is not None:
            try:
                stats_result = self._blink_stats()
                if isinstance(stats_result, (tuple, list)):
                    blink_value = str(int(stats_result[0]))
                else:
                    blink_value = str(int(stats_result))
            except Exception:  # noqa: BLE001
                logger.exception("获取眨眼提示统计失败")
        if self._blink_tile is not None:
            self._blink_tile.set_value(blink_value)

        # 远眺 / 活动 / 长休 —— 三列各取独立数据源。
        # 修复前：远眺显示"远眺+长休"的合计、活动显示"跳过次数"、长休读一个
        # 从不递增的 UI 局部计数（恒为 0）。见 SPEC_COMPONENTS_AND_BLOCKS.md §4 第 3 条。
        look_away_count = int(summary.get("look_away_count", 0))
        deep_count = int(summary.get("deep_break_count", 0))
        move_count = int(summary.get("move_count", 0))
        blink_count = int(blink_value)
        self._break_count_label["value"].setText(str(look_away_count))   # 远眺
        self._skipped_label["value"].setText(str(move_count))            # 活动
        self._natural_label["value"].setText(str(deep_count))            # 长休

        total = max(0, blink_count + look_away_count + move_count + deep_count)
        if self._harvest_total is not None:
            self._harvest_total.setText(tr("dashboard.harvest_total", count=total))
        for i, leaf in enumerate(self._harvest_leaves):
            color = leaf._leaf_color if i < min(4, total) else "rgba(255, 255, 255, 0.25)"  # type: ignore[attr-defined]
            leaf.setStyleSheet(
                f"QLabel {{ background-color: {color}; border-radius: 7px 2px 7px 2px; }}"
            )
        self._refresh_habit_summary()

    def _refresh_habit_summary(self) -> None:
        if self._habit_summary_label is None:
            return
        if self._habit_stats is None:
            self._habit_summary_label.clear()
            self._habit_summary_label.hide()
            return
        try:
            report = self._habit_stats()
            metrics = report.get("metrics", {}) if isinstance(report, dict) else {}
            if float(metrics.get("monitoring_seconds", 0.0)) < 1.0:
                self._habit_summary_label.setText(tr("dashboard.habit_empty"))
            else:
                self._habit_summary_label.setText(
                    tr(
                        "dashboard.habit_summary",
                        blinks=int(metrics.get("blink_count", 0)),
                        posture=int(metrics.get("posture_cue_count", 0)),
                        sedentary=int(metrics.get("sedentary_cue_count", 0)),
                        standing=int(metrics.get("standing_count", 0)),
                    )
                )
            self._habit_summary_label.show()
        except Exception:  # noqa: BLE001
            logger.exception("获取每日习惯摘要失败")
            self._habit_summary_label.clear()
            self._habit_summary_label.hide()

    # ------------------------------------------------------------------
    # 容错辅助
    # ------------------------------------------------------------------
    def _safe_get_state_name(self) -> str:
        if self._state_machine is None:
            return "ACTIVE"
        try:
            state = self._state_machine.get_state()
            if hasattr(state, "name"):
                return state.name
            return str(state)
        except Exception:  # noqa: BLE001
            logger.exception("获取状态失败")
            return "ACTIVE"

    def _safe_get_active_seconds(self) -> float:
        if self._session is not None:
            try:
                return max(0.0, float(self._session.exposure_seconds))
            except Exception:  # noqa: BLE001
                logger.exception("读取屏幕暴露时长失败，回退 TimerEngine")
        if self._timer is None:
            return 0.0
        try:
            return float(self._timer.get_active_seconds())
        except Exception:  # noqa: BLE001
            return 0.0

    def _safe_session_state(self) -> str:
        if self._session is None:
            return "ON"
        try:
            return str(self._session.state)
        except Exception:  # noqa: BLE001
            return "ON"

    def _safe_get_long_remaining_seconds(self) -> float:
        if self._break is None:
            return 0.0
        try:
            return max(0.0, float(self._break.get_long_remaining_seconds()))
        except Exception:  # noqa: BLE001
            return 0.0

    def _safe_get_long_work_duration(self) -> float:
        if self._break is None:
            return 0.0
        try:
            return max(0.0, float(self._break.get_long_work_duration()))
        except Exception:  # noqa: BLE001
            return 0.0

    def _safe_get_app_uptime(self) -> float:
        if self._usage is None:
            return 0.0
        try:
            return max(0.0, float(self._usage.get_app_uptime()))
        except Exception:  # noqa: BLE001
            return 0.0

    def _safe_get_remaining_seconds(self) -> float:
        if self._break is None:
            return 0.0
        try:
            return max(0.0, float(self._break.get_remaining_seconds()))
        except Exception:  # noqa: BLE001
            return 0.0

    def retranslate_ui(self) -> None:
        """语言切换时刷新所有静态文本。"""
        if self._rhythm_title is not None:
            self._rhythm_title.setText(tr("dashboard.care_title"))
        if self._care_subtitle is not None:
            self._care_subtitle.setText(tr("dashboard.care_subtitle"))
        if self._adjust_button is not None:
            self._adjust_button.setText(tr("dashboard.adjust_plan"))
        for key, card in self._rhythm_widgets.items():
            title_map = {
                "blink": tr("dashboard.rhythm_blink"),
                "short": tr("dashboard.rhythm_short"),
                "move": tr("dashboard.rhythm_move"),
                "long": tr("dashboard.rhythm_long"),
            }
            card._title.setText(title_map.get(key, card._title.text()))  # type: ignore[attr-defined]

        self._hero_greeting.setText(tr("dashboard.buddy_greeting"))
        if self._buddy_next_label is not None:
            self._buddy_next_label.setText(tr("dashboard.buddy_next_label"))
        if self._buddy_heading is not None:
            self._buddy_heading.setText(tr("dashboard.buddy_title"))
        if self._timer_suffix_label is not None:
            self._timer_suffix_label.setText(tr("dashboard.timer_suffix"))
        if self._buddy_speech is not None and self._watered:
            self._buddy_speech.setText(tr("dashboard.buddy_watered_speech"))
        if self._next_title_label is not None:
            self._next_title_label.setText(tr("dashboard.next_title"))
        if self._next_event_label is not None:
            self._next_event_label.setText(tr("dashboard.next_event"))
        if self._next_event_sub_label is not None:
            self._next_event_sub_label.setText(tr("dashboard.next_event_sub"))
        if self._next_note_label is not None:
            self._next_note_label.setText(tr("dashboard.next_note"))
        if self._harvest_title_label is not None:
            self._harvest_title_label.setText(tr("dashboard.today_title"))
        if self._harvest_note_label is not None:
            self._harvest_note_label.setText(tr("dashboard.harvest_note"))
        if self._water_btn is not None:
            self._water_btn.setText(
                tr("dashboard.watered") if self._watered else tr("dashboard.water_buddy")
            )
        if self._active_tile is not None:
            self._active_tile.set_label(tr("dashboard.stat_active"))
        if self._blink_tile is not None:
            self._blink_tile.set_label(tr("dashboard.stat_blink_cues"))
        self._look_tile.set_label(tr("dashboard.rhythm_short"))
        self._move_tile.set_label(tr("dashboard.rhythm_move"))
        self._long_tile.set_label(tr("dashboard.rhythm_long"))

        quick_labels = {
            "position": tr("dashboard.quick_position"),
            "intensity": tr("dashboard.quick_intensity"),
            "sound": tr("dashboard.quick_sound"),
            "more": tr("dashboard.quick_more"),
        }
        for key, entry in self._quick_tiles.items():
            if key in quick_labels:
                entry.set_label(quick_labels[key])
        self._refresh_status()
        self._break_btn.setText(tr("common.rest_now"))
        self._pause_btn.setText(tr("common.pause_30m"))
        self._reset_btn.setText(tr("dashboard.reset_timer"))
        self.refresh_quick_values()
        self.update_display()
