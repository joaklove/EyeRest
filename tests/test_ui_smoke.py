"""UI smoke test（V0.6 Sidebar 暖色版）。

验证：
* MainWindow 可创建（含 Sidebar 4 项导航 + 4 页 stack）
* Sidebar 导航点击可切换页
* SettingsPage 可加载/保存（保留所有业务接口）
* Dashboard update_display() 正常
* StatisticsPage refresh 正常
* Design tokens 完整可用
"""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QFrame  # noqa: E402

from app.config import defaults  # noqa: E402
from app.core.event_bus import EventBus  # noqa: E402
from app.core.state_machine import StateMachine  # noqa: E402
from app.services.break_service import BreakService  # noqa: E402
from app.services.statistics_service import StatisticsService  # noqa: E402
from app.services.usage_service import UsageService  # noqa: E402
from app.config.settings_store import JsonSettingsStore  # noqa: E402
from app.services.stats_store import StatsStore  # noqa: E402
from app.ui.dashboard import Dashboard  # noqa: E402
from app.ui.main_window import MainWindow  # noqa: E402
from app.ui.theme import tokens  # noqa: E402


def _build_window() -> MainWindow:
    """构造一个最小可用的 MainWindow（用 MagicMock 引擎，避免复杂接线）。"""
    tmp = Path(mkdtemp())
    settings_store = JsonSettingsStore(tmp / "config.json")
    stats_store = StatsStore(tmp / "stats.json")
    bus = EventBus()
    state_machine = StateMachine(event_bus=bus)
    timer = MagicMock()
    breaker = MagicMock()
    break_service = BreakService(store=settings_store, event_bus=bus)
    usage = UsageService(store=stats_store)
    statistics = StatisticsService(store=stats_store)
    return MainWindow(
        timer_engine=timer,
        break_engine=breaker,
        state_machine=state_machine,
        usage_service=usage,
        statistics_service=statistics,
        break_service=break_service,
        event_bus=bus,
    )


class TestDesignTokens(unittest.TestCase):
    def test_tokens_present(self) -> None:
        self.assertTrue(tokens.PRIMARY.startswith("#"))
        self.assertTrue(tokens.BG_CANVAS.startswith("#"))
        self.assertTrue(tokens.RADIUS_LG > 0)
        self.assertEqual(tokens.WINDOW_DEFAULT_W, 900)


class TestCueReadability(unittest.TestCase):
    """提示卡文字在卡片底色上必须可读。

    回归背景：V0.6 暖色改版（f487020）把提示卡底从深色
    ``rgba(28, 32, 44, 235)`` 改成暖白 ``rgba(255, 250, 242, 240)``，
    但 ``QLabel`` 的文字色仍留在 ``#eaf4ff``（近白）—— 近白压暖白，
    提示文案实质不可见。此处读样式表解析后的**有效**文字色做守门。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_popup_text_is_dark_on_warm_white_card(self) -> None:
        from PySide6.QtGui import QPalette

        from app.ui.visual_cue import VisualCuePopup

        popup = VisualCuePopup()
        popup.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        popup.show_cue(kind="blink", with_text=True)
        self.app.processEvents()

        color = popup._text.palette().color(QPalette.ColorRole.WindowText)
        luminance = (
            0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()
        )
        self.assertLess(
            luminance,
            0.5,
            f"提示文字 {color.name()} 亮度过高，在暖白卡 #FFFAF2 上不可读",
        )
        popup.hide()


class TestCuePreviewMatchesPopup(unittest.TestCase):
    """位置编辑预览与真实提示卡必须**同一份样式**。

    回归背景：V0.6 暖色改版只改了真卡，编辑预览留在改版前的深色底
    ``rgba(28, 32, 44, 235)`` + 蓝边 —— 用户在编辑器里摆的位置，和平时
    弹出的样子不是同一样东西。2026-09-13 裁定：预览就用暖白 + 绿边。
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_preview_shares_card_stylesheet_with_popup(self) -> None:
        from app.ui.visual_cue import (
            CUE_CARD_OBJECT_NAME,
            VisualCuePopup,
            cue_card_stylesheet,
        )
        from app.ui.visual_cue_preview import VisualCuePreview

        popup = VisualCuePopup()
        popup.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        preview = VisualCuePreview()

        self.assertEqual(preview._card.objectName(), CUE_CARD_OBJECT_NAME)
        self.assertEqual(preview._card.styleSheet(), cue_card_stylesheet())
        self.assertEqual(
            preview._card.styleSheet(),
            popup._card.styleSheet(),
            "预览卡与真实提示卡样式不一致（不允许各写一份）",
        )

    def test_preview_text_is_dark_on_warm_white_card(self) -> None:
        from PySide6.QtGui import QPalette

        from app.ui.visual_cue_preview import VisualCuePreview

        preview = VisualCuePreview()
        preview.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        preview.show()
        self.app.processEvents()

        color = preview._text.palette().color(QPalette.ColorRole.WindowText)
        luminance = (
            0.2126 * color.redF() + 0.7152 * color.greenF() + 0.0722 * color.blueF()
        )
        self.assertLess(
            luminance,
            0.5,
            f"预览文字 {color.name()} 亮度过高，在暖白卡上不可读",
        )
        preview.hide()


class TestMainWindowSidebar(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.window = _build_window()
        self.window.show()

    def tearDown(self) -> None:
        self.window.force_close()
        self.window.deleteLater()

    def test_window_size(self) -> None:
        self.assertEqual(self.window.width(), tokens.WINDOW_DEFAULT_W)
        self.assertEqual(self.window.height(), tokens.WINDOW_DEFAULT_H)
        self.assertEqual(self.window.minimumWidth(), tokens.WINDOW_MIN_W)
        self.assertEqual(self.window.minimumHeight(), tokens.WINDOW_MIN_H)

    def test_sidebar_has_four_items(self) -> None:
        self.assertEqual(len(self.window._nav_buttons), 4)

    def test_top_navigation_is_above_page_stack(self) -> None:
        first = self.window._nav_buttons[0]
        nav_bottom = first.mapTo(self.window, QPoint(0, first.height())).y()
        stack_top = self.window._stack.mapTo(self.window, QPoint(0, 0)).y()
        self.assertLess(nav_bottom, stack_top)

    def test_minimum_width_keeps_home_cards_separate(self) -> None:
        self.window.resize(tokens.WINDOW_MIN_W, tokens.WINDOW_MIN_H)
        QApplication.processEvents()
        buddy = self.window._dashboard.findChild(QFrame, "BuddyCard")
        harvest = self.window._dashboard.findChild(QFrame, "HarvestCard")
        self.assertIsNotNone(buddy)
        self.assertIsNotNone(harvest)
        assert buddy is not None and harvest is not None
        buddy_right = buddy.mapTo(
            self.window._dashboard, QPoint(buddy.width(), 0)
        ).x()
        harvest_left = harvest.mapTo(self.window._dashboard, QPoint(0, 0)).x()
        self.assertLessEqual(buddy_right, harvest_left)

    def test_english_top_navigation_fits_minimum_width(self) -> None:
        from app.i18n import set_language

        self.window.resize(tokens.WINDOW_MIN_W, tokens.WINDOW_MIN_H)
        set_language("en")
        try:
            self.window.retranslate_ui()
            QApplication.processEvents()
            last = self.window._nav_buttons[-1]
            nav_right = last.mapTo(self.window, QPoint(last.width(), 0)).x()
            badge_left = self.window._status_badge.mapTo(
                self.window, QPoint(0, 0)
            ).x()
            self.assertLessEqual(nav_right, badge_left)
        finally:
            set_language("zh")

    def test_default_active_is_dashboard(self) -> None:
        self.assertTrue(self.window._nav_buttons[0].isChecked())
        self.assertEqual(self.window._stack.currentIndex(), 0)

    def test_page_switch_via_nav(self) -> None:
        for idx in range(4):
            self.window._nav_buttons[idx].click()
            QApplication.processEvents()
            self.assertEqual(self.window._stack.currentIndex(),
                             self.window._nav_group.id(self.window._nav_buttons[idx]))
            self.assertTrue(self.window._nav_buttons[idx].isChecked())

    def test_status_badge_visible(self) -> None:
        self.assertTrue(self.window._status_badge.isVisibleTo(self.window))

    def test_about_page_present(self) -> None:
        self.window._switch_page(3)
        QApplication.processEvents()
        self.assertEqual(self.window._stack.currentIndex(), 3)

    def test_settings_edits_survive_page_navigation(self) -> None:
        self.window._switch_page(2)
        spin = self.window._settings_page._spinboxes["short_work_duration"]
        spin.setValue(33)
        self.window._switch_page(0)
        self.window._switch_page(2)
        self.assertEqual(spin.value(), 33)
        self.assertTrue(self.window._settings_page.is_modified())
        self.assertEqual(
            self.window._break_service.get_setting("short_work_duration"),
            defaults.SHORT_WORK_DURATION,
        )

    def test_dashboard_immediate_break_uses_explicit_path(self) -> None:
        self.window._on_quick_break()
        self.window._break_engine.on_break_start.assert_called_once_with(
            "short", immediate=True
        )

    def test_close_to_tray_requires_setting_and_available_tray(self) -> None:
        exits: list[bool] = []
        self.window.exit_requested.connect(lambda: exits.append(True))
        self.window._break_service.set_setting("minimize_to_tray", True)
        with patch("app.ui.main_window.QSystemTrayIcon.isSystemTrayAvailable", return_value=True):
            self.window.close()
        self.assertEqual(exits, [])
        self.assertFalse(self.window.isVisible())

        self.window.show()
        self.window._break_service.set_setting("minimize_to_tray", False)
        self.window.close()
        self.assertEqual(exits, [True])
        self.assertTrue(self.window.isVisible())

    def test_close_requests_exit_when_tray_unavailable(self) -> None:
        exits: list[bool] = []
        self.window.exit_requested.connect(lambda: exits.append(True))
        self.window._break_service.set_setting("minimize_to_tray", True)
        with patch("app.ui.main_window.QSystemTrayIcon.isSystemTrayAvailable", return_value=False):
            self.window.close()
        self.assertEqual(exits, [True])

    def test_english_navigation_does_not_expose_asset_keys(self) -> None:
        from app.i18n import set_language, tr

        set_language("en")
        try:
            self.window.retranslate_ui()
            texts = [button.text().strip() for button in self.window._nav_buttons]
            expected = [
                tr(key)
                for key in ("nav.dashboard", "nav.settings", "nav.statistics", "nav.about")
            ]
            self.assertEqual(texts, expected)
            self.assertFalse(any("nav_" in text or text.startswith("nav.") for text in texts))
            self.assertEqual(self.window._about_page._tagline.text(), tr("about.tagline"))
        finally:
            set_language("zh")


class TestGardenI18n(unittest.TestCase):
    def test_zh_en_translation_keys_match(self) -> None:
        from app.i18n.translator import _STRINGS

        self.assertEqual(set(_STRINGS["zh"]), set(_STRINGS["en"]))

    def test_garden_copy_exists_in_both_languages(self) -> None:
        from app.i18n.translator import _STRINGS

        required = {
            "dashboard.buddy_greeting",
            "dashboard.buddy_watered_speech",
            "dashboard.harvest_total",
            "dashboard.care_subtitle",
        }
        for language in ("zh", "en"):
            self.assertTrue(required.issubset(_STRINGS[language]))
            for key in required:
                self.assertTrue(_STRINGS[language][key].strip())


class TestDashboardV06(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        tmp = Path(mkdtemp())
        self.store = JsonSettingsStore(tmp / "config.json")
        self.stats = StatsStore(tmp / "stats.json")
        self.bus = EventBus()
        self.sm = StateMachine(event_bus=self.bus)
        self.timer = MagicMock()
        self.usage = UsageService(store=self.stats)
        self.dashboard = Dashboard(
            timer_engine=self.timer,
            break_engine=None,
            state_machine=self.sm,
            usage_service=self.usage,
            event_bus=self.bus,
            parent=None,
        )

    def tearDown(self) -> None:
        self.dashboard.cleanup()
        self.dashboard.deleteLater()

    def test_update_display_runs(self) -> None:
        self.dashboard.update_display()
        text = self.dashboard._active_time_label.text()
        self.assertTrue(text)

    def test_signals_exist(self) -> None:
        self.assertTrue(hasattr(self.dashboard, "quick_break_requested"))
        self.assertTrue(hasattr(self.dashboard, "pause_30m_requested"))
        self.assertTrue(hasattr(self.dashboard, "reset_requested"))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
