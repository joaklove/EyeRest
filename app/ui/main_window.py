"""主窗口（V0.7「芽芽陪伴」顶部导航版）。

* 薰衣草画布 + 奶油纸面，珊瑚品牌符号与主要操作
* 顶部紧凑导航：首页 / 设置 / 统计 / 关于
* 状态徽章常驻顶栏，页面切换与业务接口保持原样
"""

from __future__ import annotations

from typing import Any, Optional

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStackedWidget,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from app.config import defaults
from app.core.event_bus import EventBus, EventType
from app.i18n import get_translator, tr
from app.ui.camera import CameraPage
from app.ui.dashboard import Dashboard
from app.ui.settings import SettingsPage
from app.ui.statistics import StatisticsPage
from app.ui.theme import assets, tokens
from app.ui.theme.components import rgba
from app.ui.theme.styles_qss import GLOBAL_QSS
from app.utils.logger import get_logger

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# 侧边栏导航项
# ---------------------------------------------------------------------------

_NAV_ITEMS = [
    # (i18n key, 插画资产名, page index)
    ("nav.dashboard", "nav_home", 0),
    ("nav.settings", "nav_settings", 2),   # 顺序：首页→设置→摄像头→统计→关于
    ("nav.camera", "nav_camera", 4),
    ("nav.statistics", "nav_stats", 1),
    ("nav.about", "nav_about", 3),
]


class _SidebarButton(QPushButton):
    """顶部导航项：奶油纸面 pill 高亮。"""

    _STYLE_TEMPLATE = """
    QPushButton {{
        background-color: {bg};
        color: {text};
        border: 1px solid transparent;
        border-radius: 14px;
        padding: 8px 12px;
        text-align: center;
        font-size: {font}px;
        font-weight: {weight};
    }}
    QPushButton:hover {{
        background-color: {hover};
    }}
    """

    def __init__(self, text: str, icon: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setMinimumHeight(38)
        if assets.has(icon):
            self.setIcon(assets.icon(icon, 16))
            self.setIconSize(QSize(16, 16))
        self._apply(False)

    def _apply(self, active: bool) -> None:
        if active:
            self.setStyleSheet(self._STYLE_TEMPLATE.format(
                bg=tokens.SIDEBAR_ITEM_ACTIVE_BG,
                text=tokens.SIDEBAR_ITEM_ACTIVE_TEXT,
                hover=tokens.SIDEBAR_ITEM_ACTIVE_BG,
                font=tokens.SECONDARY,
                weight=tokens.WEIGHT_BOLD,
            ))
        else:
            self.setStyleSheet(self._STYLE_TEMPLATE.format(
                bg="transparent",
                text=tokens.TEXT_SECONDARY,
                hover=tokens.SIDEBAR_ITEM_HOVER,
                font=tokens.SECONDARY,
                weight=tokens.WEIGHT_MEDIUM,
            ))

    def set_active(self, active: bool) -> None:
        self.setChecked(active)
        self._apply(active)


# ---------------------------------------------------------------------------
# 关于页（极简占位）
# ---------------------------------------------------------------------------

class _AboutPage(QWidget):
    """关于 EyeRest（极简静态页，无业务依赖）。"""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("bgCanvasScope")
        self.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(40, 40, 40, 40)
        layout.setSpacing(14)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._row_labels: list[tuple[QLabel, str]] = []
        self._row_values: list[tuple[QLabel, str]] = []

        hero = QWidget(self)
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(0, 0, 0, 0)
        hero_layout.setSpacing(20)

        text_column = QVBoxLayout()
        text_column.setContentsMargins(0, 0, 0, 0)
        text_column.setSpacing(8)
        title = QLabel("EyeRest", hero)
        title.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.DISPLAY}px; font-weight: {tokens.WEIGHT_BOLD};"
        )
        text_column.addWidget(title)

        sub = QLabel(tr("about.tagline"), hero)
        self._tagline = sub
        sub.setWordWrap(True)
        sub.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.H3}px;"
        )
        text_column.addWidget(sub)
        text_column.addStretch(1)
        hero_layout.addLayout(text_column, 1)

        buddy = QLabel(hero)
        buddy.setPixmap(assets.pixmap("sprout_buddy", 112))
        buddy.setStyleSheet("background: transparent;")
        buddy.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_layout.addWidget(buddy)
        layout.addWidget(hero)

        from app.ui.theme.components import SoftCard
        card = SoftCard(self)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(20, 18, 20, 18)
        cl.setSpacing(8)
        cl.addWidget(self._row("about.version", defaults.APP_VERSION))
        cl.addWidget(self._row("about.principle", tr("about.principle_value"), "about.principle_value"))
        cl.addWidget(self._row("about.persisted", tr("about.persisted_value"), "about.persisted_value"))
        layout.addWidget(card)
        layout.addStretch(1)

    def _row(self, key: str, value: str, value_key: str | None = None) -> QWidget:
        row = QWidget(self)
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(12)
        k = QLabel(tr(key), row)
        self._row_labels.append((k, key))
        k.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: {tokens.BODY}px; min-width: 110px;"
        )
        v = QLabel(value, row)
        if value_key is not None:
            self._row_values.append((v, value_key))
        v.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.BODY}px; font-weight: {tokens.WEIGHT_MEDIUM};"
        )
        v.setWordWrap(True)
        h.addWidget(k)
        h.addWidget(v, 1)
        return row


    def retranslate_ui(self) -> None:
        """刷新关于页静态文案。"""
        self._tagline.setText(tr("about.tagline"))
        for label, key in self._row_labels:
            label.setText(tr(key))
        for label, key in self._row_values:
            label.setText(tr(key))


# ---------------------------------------------------------------------------
# MainWindow
# ---------------------------------------------------------------------------


class MainWindow(QMainWindow):
    """EyeRest 主窗口（V0.6 侧边栏版）。"""

    _REFRESH_INTERVAL_MS = 1000

    #: 用户关闭窗口且设置要求退出时，通知 main 执行统一收尾。
    exit_requested = Signal()

    def __init__(
        self,
        timer_engine: Any = None,
        break_engine: Any = None,
        state_machine: Any = None,
        usage_service: Any = None,
        statistics_service: Any = None,
        break_service: Any = None,
        event_bus: Optional[EventBus] = None,
        parent: Optional[QWidget] = None,
        screen_session_engine: Any = None,
        blink_engine: Any = None,
        move_engine: Any = None,
        blink_stats_provider: Any = None,
        settings_hooks: Any = None,
        habit_service: Any = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{defaults.APP_NAME} v{defaults.APP_VERSION}")
        self.resize(tokens.WINDOW_DEFAULT_W, tokens.WINDOW_DEFAULT_H)
        self.setMinimumSize(tokens.WINDOW_MIN_W, tokens.WINDOW_MIN_H)
        self.setStyleSheet(GLOBAL_QSS)

        self._timer_engine = timer_engine
        self._break_engine = break_engine
        self._state_machine = state_machine
        self._usage_service = usage_service
        self._statistics_service = statistics_service
        self._break_service = break_service
        self._event_bus = event_bus
        self._screen_session_engine = screen_session_engine
        self._blink_engine = blink_engine
        self._move_engine = move_engine
        self._blink_stats_provider = blink_stats_provider
        self._habit_service = habit_service
        self._settings_hooks = settings_hooks or {}
        self._force_close: bool = False
        self._refresh_timer: Optional[QTimer] = None
        self._vision_controller: Any | None = None
        self._camera_float: Any | None = None

        self._dashboard: Optional[Dashboard] = None
        self._stats_page: Optional[StatisticsPage] = None
        self._settings_page: Optional[SettingsPage] = None
        self._camera_page: Optional[CameraPage] = None
        self._about_page: Optional[_AboutPage] = None
        self._placeholders: list[tuple[QLabel, str]] = []

        self._build_central_widget()
        self._start_refresh_timer()
        self._subscribe_events()
        get_translator().add_listener(self._on_language_changed)
        logger.debug("MainWindow 初始化完成（V0.7 顶部导航版）")

    # ------------------------------------------------------------------
    # 顶部导航 + 页面
    # ------------------------------------------------------------------
    def _build_central_widget(self) -> None:
        central = QWidget(self)
        central.setObjectName("centralWidget")
        outer = QVBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 顶部品牌、导航与状态徽章
        outer.addWidget(self._build_sidebar())

        # 页面堆叠
        self._stack = QStackedWidget(central)
        self._stack.setObjectName("bgCanvasScope")
        self._stack.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        outer.addWidget(self._stack, 1)

        # 第 0 页：Dashboard
        if self._usage_service is not None:
            self._dashboard = Dashboard(
                timer_engine=self._timer_engine,
                break_engine=self._break_engine,
                state_machine=self._state_machine,
                usage_service=self._usage_service,
                event_bus=self._event_bus,
                parent=self._stack,
                screen_session_engine=self._screen_session_engine,
                blink_engine=self._blink_engine,
                move_engine=self._move_engine,
                blink_stats_provider=self._blink_stats_provider,
                habit_stats_provider=(
                    self._habit_service.today if self._habit_service is not None else None
                ),
                settings_provider=(
                    self._break_service.get_all_settings
                    if self._break_service is not None
                    else None
                ),
            )
            self._stack.addWidget(self._dashboard)
        else:
            self._stack.addWidget(self._build_placeholder("main.dashboard_placeholder"))

        # 第 1 页：Statistics
        if self._statistics_service is not None:
            self._stats_page = StatisticsPage(
                statistics_service=self._statistics_service,
                habit_service=self._habit_service,
                parent=self._stack,
            )
            self._stack.addWidget(self._stats_page)
        else:
            self._stack.addWidget(self._build_placeholder("main.stats_placeholder"))

        # 第 2 页：Settings
        if self._break_service is not None:
            self._settings_page = SettingsPage(
                break_service=self._break_service,
                parent=self._stack,
                notifier=self._settings_hooks.get("notify"),
            )
            self._connect_settings_hooks()
            self._stack.addWidget(self._settings_page)
        else:
            self._stack.addWidget(self._build_placeholder("main.settings_placeholder"))

        # 第 3 页：About
        self._about_page = _AboutPage(self._stack)
        self._stack.addWidget(self._about_page)

        # 第 4 页：独立摄像头监测页（保持原页面索引兼容）
        if self._break_service is not None:
            self._camera_page = CameraPage(
                break_service=self._break_service,
                parent=self._stack,
                event_bus=self._event_bus,
            )
            self._settings_page.camera_page_requested.connect(self.show_camera_page)
            self._stack.addWidget(self._camera_page)
        else:
            self._stack.addWidget(self._build_placeholder("main.camera_placeholder"))

        self.setCentralWidget(central)

    def _build_sidebar(self) -> QWidget:
        """构建顶部导航（保留旧方法名，避免外部集成断裂）。"""
        topbar = QFrame(self)
        topbar.setObjectName("TopBar")
        topbar.setStyleSheet(
            f"QFrame#TopBar {{"
            f"  background-color: {tokens.BG_CANVAS};"
            f"  border-bottom: 1px solid {tokens.BORDER_SOFT};"
            f"}}"
        )
        layout = QHBoxLayout(topbar)
        layout.setContentsMargins(24, 10, 24, 10)
        layout.setSpacing(12)

        # 品牌符号：珊瑚圆角方块 + EyeRest 字标
        logo_row = QHBoxLayout()
        logo_row.setContentsMargins(0, 0, 0, 0)
        logo_row.setSpacing(9)
        logo_badge = QLabel(topbar)
        logo_badge.setFixedSize(38, 38)
        logo_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_badge.setStyleSheet(
            f"QLabel {{ background-color: {tokens.CORAL}; border-radius: 15px; }}"
        )
        if assets.has("logo_eye"):
            logo_badge.setPixmap(assets.pixmap("logo_eye", 26))
        else:
            logo_badge.setText("EYE")
        logo_row.addWidget(logo_badge)
        logo_col = QVBoxLayout()
        logo_col.setSpacing(0)
        logo = QLabel(defaults.APP_NAME, topbar)
        logo.setStyleSheet(
            f"color: {tokens.TEXT_PRIMARY}; font-size: {tokens.H3}px;"
            f" font-weight: {tokens.WEIGHT_BOLD}; background: transparent;"
        )
        logo_col.addWidget(logo)
        sub = QLabel(tr("sidebar.tagline"), topbar)
        self._sidebar_tagline = sub
        sub.setStyleSheet(
            f"color: {tokens.TEXT_SECONDARY}; font-size: 10px; background: transparent;"
        )
        logo_col.addWidget(sub)
        logo_row.addLayout(logo_col)
        self._brand_widget = QWidget(topbar)
        brand_layout = QHBoxLayout(self._brand_widget)
        brand_layout.setContentsMargins(0, 0, 0, 0)
        brand_layout.addLayout(logo_row)
        layout.addWidget(self._brand_widget)
        layout.addStretch(1)

        # 顶部胶囊导航
        nav_shell = QFrame(topbar)
        nav_shell.setObjectName("NavShell")
        nav_shell.setStyleSheet(
            f"QFrame#NavShell {{ background-color: {rgba(tokens.BG_SURFACE, 0.72)};"
            f" border: 1px solid {tokens.BG_SURFACE}; border-radius: 18px; }}"
        )
        nav_layout = QHBoxLayout(nav_shell)
        nav_layout.setContentsMargins(4, 4, 4, 4)
        nav_layout.setSpacing(2)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_buttons: list[_SidebarButton] = []
        for _i, (key, icon, page_idx) in enumerate(_NAV_ITEMS):
            btn = _SidebarButton(tr(key), icon, nav_shell)
            btn.clicked.connect(lambda _checked=False, idx=page_idx: self._switch_page(idx))
            self._nav_group.addButton(btn, page_idx)
            self._nav_buttons.append(btn)
            nav_layout.addWidget(btn)
        layout.addWidget(nav_shell)
        layout.addStretch(1)

        # 随时可用的摄像头总开关；不离开当前页面。
        self._camera_toggle_button = QPushButton(topbar)
        self._camera_toggle_button.setObjectName("QuickCameraToggle")
        self._camera_toggle_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._camera_toggle_button.setMinimumHeight(34)
        self._camera_toggle_button.clicked.connect(self._on_quick_camera_toggle)
        layout.addWidget(self._camera_toggle_button)

        # 状态徽章
        self._status_badge = QLabel(f"●  {tr('main.state_active')}", topbar)
        self._status_badge.setStyleSheet(
            f"QLabel {{"
            f"  color: {tokens.PRIMARY_TEXT};"
            f"  background-color: {tokens.PRIMARY_SOFT};"
            f"  border-radius: {tokens.RADIUS_PILL};"
            f"  padding: 6px 12px;"
            f"  font-size: {tokens.CAPTION}px;"
            f"  font-weight: {tokens.WEIGHT_MEDIUM};"
            f"}}"
        )
        layout.addWidget(self._status_badge)

        self._nav_buttons[0].set_active(True)
        self._update_camera_toggle()
        return topbar

    def _on_quick_camera_toggle(self) -> None:
        if self._break_service is None:
            return
        enabled = not bool(self._break_service.get_setting("camera_enabled", False))
        self._break_service.set_setting("camera_enabled", enabled)
        self._update_camera_toggle()
        logger.info("顶栏摄像头开关=%s", enabled)

    def _update_camera_toggle(self) -> None:
        button = getattr(self, "_camera_toggle_button", None)
        if button is None or self._break_service is None:
            return
        enabled = bool(self._break_service.get_setting("camera_enabled", False))
        button.setText(tr("camera.quick_off" if enabled else "camera.quick_on"))
        button.setToolTip(
            tr("camera.turn_off_hint" if enabled else "camera.turn_on_hint")
        )
        button.setStyleSheet(
            f"QPushButton#QuickCameraToggle {{ background-color: "
            f"{tokens.PRIMARY_SOFT if enabled else tokens.BG_SURFACE};"
            f" color: {tokens.PRIMARY_TEXT if enabled else tokens.TEXT_SECONDARY};"
            f" border: 1px solid {tokens.BORDER if not enabled else tokens.PRIMARY};"
            f" border-radius: {tokens.RADIUS_PILL}px; padding: 6px 12px;"
            f" font-size: {tokens.CAPTION}px; font-weight: {tokens.WEIGHT_BOLD}; }}"
            f"QPushButton#QuickCameraToggle:hover {{ border-color: {tokens.PRIMARY}; }}"
        )

    def resizeEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().resizeEvent(event)
        brand = getattr(self, "_brand_widget", None)
        if brand is not None:
            brand.setVisible(self.width() >= 1080)

    def _build_placeholder(self, text_key: str) -> QWidget:
        """占位页（依赖缺失时显示）。"""
        page = QWidget()
        page.setObjectName("bgCanvasScope")
        page.setStyleSheet(f"QWidget#bgCanvasScope {{ background-color: {tokens.BG_CANVAS}; }}")
        layout = QVBoxLayout(page)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label = QLabel(tr(text_key), page)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setStyleSheet(
            f"color: {tokens.TEXT_MUTED}; font-size: {tokens.H3}px;"
        )
        layout.addWidget(label)
        self._placeholders.append((label, text_key))
        return page

    # ------------------------------------------------------------------
    # 页面切换
    # ------------------------------------------------------------------
    def _switch_page(self, index: int) -> None:
        if hasattr(self, "_stack"):
            self._stack.setCurrentIndex(index)
        # 同步顶部导航选中态
        for btn in self._nav_buttons:
            btn.set_active(self._nav_group.id(btn) == index)
        if index == 1 and self._stats_page is not None:
            try:
                self._stats_page.refresh()
            except Exception:  # noqa: BLE001
                logger.exception("刷新统计页失败")
        # 设置页不在每次进入时重载：否则用户未保存的修改会被旧配置覆盖。
        logger.debug("切换到页面 %d", index)

    # ------------------------------------------------------------------
    # 刷新定时器
    # ------------------------------------------------------------------
    def _start_refresh_timer(self) -> None:
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setInterval(self._REFRESH_INTERVAL_MS)
        self._refresh_timer.timeout.connect(self._on_refresh)
        self._refresh_timer.start()
        logger.debug("Dashboard 刷新定时器已启动 (%dms)", self._REFRESH_INTERVAL_MS)

    def _on_refresh(self) -> None:
        if self._dashboard is not None:
            self._dashboard.update_display()
        self._refresh_status_badge()
        self._update_camera_toggle()

    def _refresh_status_badge(self) -> None:
        """刷新顶部状态徽章。"""
        state_text = tr("main.state_active")
        is_active = True
        if self._state_machine is not None:
            try:
                state = self._state_machine.get_state()
                state_name = getattr(state, "name", str(state))
                is_active = state_name not in ("PAUSED", "OFF")
                state_text = tr("main.state_format", state=state_name)
            except Exception:  # noqa: BLE001
                logger.exception("获取状态失败")
        if not hasattr(self, "_status_badge"):
            return
        self._status_badge.setText(f"●  {state_text}")
        if is_active:
            self._status_badge.setStyleSheet(
                f"QLabel {{ color: {tokens.PRIMARY_TEXT}; background-color: {tokens.PRIMARY_SOFT};"
                f" border-radius: {tokens.RADIUS_PILL}; padding: 4px 12px;"
                f" font-size: {tokens.CAPTION}px; font-weight: {tokens.WEIGHT_MEDIUM}; }}"
            )
        else:
            self._status_badge.setStyleSheet(
                f"QLabel {{ color: {tokens.TEXT_SECONDARY}; background-color: {tokens.BG_SOFT};"
                f" border-radius: {tokens.RADIUS_PILL}; padding: 4px 12px;"
                f" font-size: {tokens.CAPTION}px; font-weight: {tokens.WEIGHT_MEDIUM}; }}"
            )

    # ------------------------------------------------------------------
    # 事件订阅
    # ------------------------------------------------------------------
    def _subscribe_events(self) -> None:
        if self._event_bus is None:
            return
        try:
            self._event_bus.subscribe(EventType.STATE_CHANGED, self._on_state_changed)
        except Exception:  # noqa: BLE001
            logger.exception("订阅 STATE_CHANGED 事件失败")

    def _unsubscribe_events(self) -> None:
        if self._event_bus is None:
            return
        try:
            self._event_bus.unsubscribe(EventType.STATE_CHANGED, self._on_state_changed)
        except Exception:  # noqa: BLE001
            logger.exception("取消 STATE_CHANGED 订阅失败")

    def _on_state_changed(self, payload: Any) -> None:
        try:
            self._refresh_status_badge()
        except Exception:  # noqa: BLE001
            logger.exception("处理状态变化事件失败")

    # ------------------------------------------------------------------
    # 快捷操作处理
    # ------------------------------------------------------------------
    def update_vision_status(self, status: str, error: str = "") -> None:
        """把摄像头状态转发到独立页面。"""
        if self._camera_page is not None:
            self._camera_page.set_vision_status(status, error)
        if self._camera_float is not None:
            self._camera_float.set_vision_status(status, error)

    def connect_camera_float(self, float_window: Any) -> None:
        """接入桌面悬浮窗（复用同一帧源，不另开摄像头）。"""
        self._camera_float = float_window

    def connect_vision_controller(self, controller: Any) -> None:
        """接线现有视觉线程的同源帧；不会创建第二个摄像头。"""
        if self._vision_controller is not None:
            for signal, slot in (
                (self._vision_controller.frame_received, self._on_camera_frame),
                (self._vision_controller.plan_changed, self._on_reminder_plan),
            ):
                try:
                    signal.disconnect(slot)
                except (RuntimeError, TypeError):
                    pass
        self._vision_controller = controller
        controller.frame_received.connect(self._on_camera_frame)
        controller.plan_changed.connect(self._on_reminder_plan)
        self._on_reminder_plan(controller.reminder_plan)
        if self._camera_page is not None:
            self._camera_page.recalibrate_requested.connect(controller.recalibrate)
            self._camera_page.plan_refresh_requested.connect(controller.refresh_reminder_plan)

    def _refresh_reminder_plan(self) -> None:
        if self._vision_controller is not None:
            self._on_reminder_plan(self._vision_controller.reminder_plan)

    def _on_reminder_plan(self, plan: Any) -> None:
        if self._camera_page is not None:
            self._camera_page.set_reminder_plan(plan)

    def _on_camera_frame(self, frame: object) -> None:
        if (
            self._camera_page is not None
            and self._camera_page.camera_preview_active
        ):
            self._camera_page.update_camera_frame(frame)
        # 悬浮窗独立拿帧：主窗口最小化后 camera page 不可见，但它仍要显示。
        if self._camera_float is not None and self._camera_float.preview_active:
            self._camera_float.update_camera_frame(frame)

    def connect_dashboard_actions(self) -> None:
        if self._dashboard is None:
            return
        self._dashboard.quick_break_requested.connect(self._on_quick_break)
        self._dashboard.pause_30m_requested.connect(self._on_pause_30m)
        self._dashboard.reset_requested.connect(self._on_reset)
        self._dashboard.open_settings_requested.connect(self.show_settings)

    def _on_quick_break(self) -> None:
        logger.info("用户触发立即休息")
        if self._break_engine is not None:
            try:
                self._break_engine.on_break_start("short", immediate=True)
            except Exception:  # noqa: BLE001
                logger.exception("触发立即休息失败")
        if hasattr(self, "_status_badge"):
            self._flash_status(tr("main.break_triggered"))

    def _flash_status(self, text: str, ms: int = 3000) -> None:
        """在顶部状态徽章闪现一条提示，ms 毫秒后自动恢复。"""
        if not hasattr(self, "_status_badge"):
            return
        self._status_badge.setText(f"●  {text}")
        QTimer.singleShot(ms, self._refresh_status_badge)

    def _on_pause_30m(self) -> None:
        logger.info("用户触发暂停 30 分钟")
        if self._event_bus is not None:
            self._event_bus.publish(
                EventType.APP_PAUSE,
                {"duration_minutes": 30, "source": "dashboard"},
            )
        elif self._state_machine is not None:
            try:
                if self._state_machine.pause(duration_minutes=30):
                    self._flash_status(tr("main.paused_30m"))
            except Exception:  # noqa: BLE001
                logger.exception("暂停保护失败")

    def _on_reset(self) -> None:
        logger.info("用户触发重置计时")
        if self._screen_session_engine is not None:
            try:
                self._screen_session_engine.reset_session("manual")
            except Exception:  # noqa: BLE001
                logger.exception("重置屏幕暴露会话失败")
        if self._blink_engine is not None:
            try:
                self._blink_engine.reset()
            except Exception:  # noqa: BLE001
                logger.exception("重置眨眼计时失败")
        if self._move_engine is not None:
            try:
                self._move_engine.reset()
            except Exception:  # noqa: BLE001
                logger.exception("重置活动计时失败")
        if self._timer_engine is not None:
            try:
                self._timer_engine.reset()
            except Exception:  # noqa: BLE001
                logger.exception("重置计时失败")
        if self._dashboard is not None:
            self._dashboard.update_display()
        if hasattr(self, "_status_badge"):
            self._flash_status(tr("main.timer_reset"))

    # ------------------------------------------------------------------
    # 语言切换
    # ------------------------------------------------------------------
    def retranslate_ui(self) -> None:
        """语言变化时刷新顶部导航/状态文案与占位页。"""
        for i, (key, _icon, _idx) in enumerate(_NAV_ITEMS):
            self._nav_buttons[i].setText(tr(key))
        # 副标题/Logo 不变（Logo 文本来自 APP_NAME）
        for label, key in self._placeholders:
            label.setText(tr(key))
        if hasattr(self, "_sidebar_tagline"):
            self._sidebar_tagline.setText(tr("sidebar.tagline"))
        if self._about_page is not None:
            self._about_page.retranslate_ui()
        if self._camera_page is not None:
            self._camera_page.retranslate_ui()
        self._update_camera_toggle()
        self._refresh_status_badge()

    def _on_language_changed(self, lang: str) -> None:
        self.retranslate_ui()

    # ------------------------------------------------------------------
    # 窗口事件
    # ------------------------------------------------------------------
    def showEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        super().showEvent(event)
        if self._camera_page is not None:
            self._camera_page.set_camera_preview_active(True)

    def hideEvent(self, event) -> None:  # noqa: N802 (Qt 命名)
        if self._camera_page is not None:
            self._camera_page.set_camera_preview_active(False)
        super().hideEvent(event)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt 命名)
        if self._force_close:
            logger.info("主窗口真正关闭")
            if self._refresh_timer is not None:
                self._refresh_timer.stop()
            for page in (
                self._dashboard,
                self._stats_page,
                self._settings_page,
                self._camera_page,
                self._about_page,
            ):
                if page is not None and hasattr(page, "cleanup"):
                    page.cleanup()
            get_translator().remove_listener(self._on_language_changed)
            self._unsubscribe_events()
            event.accept()
            super().closeEvent(event)
        else:
            minimize_to_tray = False
            if self._break_service is not None:
                try:
                    minimize_to_tray = bool(
                        self._break_service.get_setting("minimize_to_tray", True)
                    )
                except Exception:  # noqa: BLE001
                    logger.exception("读取关闭到托盘设置失败")
            if minimize_to_tray and QSystemTrayIcon.isSystemTrayAvailable():
                logger.info("主窗口最小化到托盘")
                event.ignore()
                self.hide()
            else:
                logger.info("用户关闭主窗口，请求退出应用")
                event.ignore()
                self.exit_requested.emit()

    # ------------------------------------------------------------------
    # 托盘集成
    # ------------------------------------------------------------------
    def show_window(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        logger.debug("主窗口已从托盘恢复显示")

    def force_close(self) -> None:
        self._force_close = True
        self.close()

    def _connect_settings_hooks(self) -> None:
        if self._settings_page is None:
            return
        hooks = self._settings_hooks

        def _open_editor() -> None:
            callback = hooks.get("open_position_editor")
            if callable(callback):
                callback()

        def _apply_preset(value: str) -> None:
            callback = hooks.get("apply_preset_position")
            if callable(callback):
                callback(value)

        def _preview_sound(scheme: str) -> None:
            callback = hooks.get("preview_sound")
            if callable(callback):
                callback(scheme)

        self._settings_page.position_custom_requested.connect(_open_editor)
        self._settings_page.position_preset_requested.connect(_apply_preset)
        self._settings_page.sound_scheme_requested.connect(_preview_sound)
        self._settings_page.settings_changed.connect(self._on_settings_changed)

    def _on_settings_changed(self, _changed: dict) -> None:
        """设置保存后刷新 Dashboard 快捷入口的当前值副文本。"""
        if self._dashboard is not None:
            try:
                self._dashboard.refresh_quick_values()
            except Exception:  # noqa: BLE001
                logger.exception("刷新快捷设置显示失败")

    def notify(self, text: str) -> None:
        """在顶部状态徽章 + 设置页提示区显示轻量反馈。"""
        if hasattr(self, "_status_badge"):
            self._flash_status(text, ms=2500)
        if self._settings_page is not None and hasattr(self._settings_page, "show_message"):
            self._settings_page.show_message(text)

    def show_settings(self) -> None:
        self._switch_page(2)
        logger.info("打开设置页")

    def show_camera_page(self) -> None:
        if self.isMinimized():
            self.showNormal()
        self._switch_page(4)
        self.show()
        self.raise_()
        self.activateWindow()
        logger.info("打开摄像头页")
