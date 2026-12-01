"""视觉提示、托盘操作与翻译完整性的回归测试。"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import unittest
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.core.event_bus import EventBus, EventType  # noqa: E402
from app.i18n import set_language, tr  # noqa: E402
from app.i18n.translator import _STRINGS  # noqa: E402
from app.ui.tray import TrayIcon  # noqa: E402
from app.ui.visual_cue import VisualCuePopup  # noqa: E402


class TestVisualCueRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.cue = VisualCuePopup()
        self.cue.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)

    def tearDown(self) -> None:
        self.cue.hide_cue()
        self.cue.deleteLater()
        self.app.processEvents()

    def test_drag_save_emits_local_position_without_missing_helper(self) -> None:
        positions: list[tuple[int, int, int]] = []
        self.cue.cue_position_changed.connect(lambda x, y, m: positions.append((x, y, m)))
        self.cue.current_position = lambda: (123, 45, 2)

        self.cue._dragged = True
        self.cue._save_position()

        self.assertEqual(positions, [(123, 45, 2)])
        self.assertEqual(self.cue._pos_mode, "custom")
        self.assertEqual((self.cue._pos_x, self.cue._pos_y, self.cue._pos_monitor), (123, 45, 2))

    def test_countdown_is_not_extended_by_prominent_intensity(self) -> None:
        self.cue.apply_appearance(intensity="prominent")
        self.cue.show_cue(kind="look_away", duration=20, countdown_seconds=20)
        self.assertEqual(self.cue._hide_timer.interval(), 20_000)
        self.assertTrue(self.cue._countdown_timer.isActive())

    def test_micro_glow_has_no_text_and_low_opacity(self) -> None:
        # posture 类型默认强制带文字；micro 必须覆盖这条规则。
        self.cue.show_cue(kind="posture", micro=True, duration=1.2)
        self.assertFalse(self.cue._text.isVisible())
        self.assertEqual(self.cue._text.text(), "")
        self.assertTrue(self.cue._micro)
        from PySide6.QtCore import QAbstractAnimation

        self.assertEqual(self.cue._breath.state(), QAbstractAnimation.State.Stopped)
        self.assertLess(self.cue._opacity.opacity(), 0.6)
        self.assertEqual(self.cue._hide_timer.interval(), 1200)

    def test_explicit_text_overrides_i18n_lookup(self) -> None:
        self.cue.show_cue(kind="posture", text="把屏幕抬平，头收回来")
        self.assertTrue(self.cue._text.isVisible())
        self.assertEqual(self.cue._text.text(), "把屏幕抬平，头收回来")

    def test_normal_posture_still_shows_text(self) -> None:
        # 回归：非 micro 的 posture 仍带文字，不能被 micro 改动破坏。
        self.cue.show_cue(kind="posture", duration=6.0)
        self.assertTrue(self.cue._text.isVisible())
        self.assertFalse(getattr(self.cue, "_micro", False))


class TestTrayRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.bus = EventBus()
        self.window = MagicMock()
        self.tray = TrayIcon(self.window, event_bus=self.bus)
        self.events: list[tuple[EventType, object]] = []
        for event_type in (EventType.APP_PAUSE, EventType.APP_RESUME):
            self.bus.subscribe(event_type, self._recorder(event_type))

    def _recorder(self, event_type: EventType):
        def record(data: object) -> None:
            self.events.append((event_type, data))

        return record

    def tearDown(self) -> None:
        self.tray.cleanup()

    def test_break_now_emits_signal_instead_of_malformed_event(self) -> None:
        requested: list[bool] = []
        self.tray.break_now_requested.connect(lambda: requested.append(True))
        self.tray._on_break_now()
        self.assertEqual(requested, [True])
        self.assertEqual(self.events, [])

    def test_pause_request_does_not_optimistically_change_state(self) -> None:
        self.tray._on_toggle_pause_30m()
        self.assertFalse(self.tray._is_paused)
        self.assertEqual(self.events, [(EventType.APP_PAUSE, {"duration_minutes": 30})])

        self.bus.publish(EventType.STATE_CHANGED, {"new_state": "PAUSED"})
        self.assertTrue(self.tray._is_paused)

    def test_game_mode_and_pause_today_payloads(self) -> None:
        self.tray._on_game_mode()
        self.tray._on_pause_today()
        self.assertEqual(
            self.events,
            [
                (EventType.APP_PAUSE, {"duration_minutes": None}),
                (EventType.APP_PAUSE, {"duration": "today"}),
            ],
        )

    def test_camera_toggle_waits_for_real_setting_state(self) -> None:
        self.tray._build_context_menu()
        requested: list[bool] = []
        self.tray.camera_toggle_requested.connect(requested.append)
        action = self.tray._camera_action
        assert action is not None

        action.trigger()

        self.assertEqual(requested, [True])
        self.assertFalse(action.isChecked())
        self.assertEqual(action.text(), "开启摄像头")

        self.bus.publish(
            EventType.SETTINGS_CHANGED,
            {"key": "camera_enabled", "value": True},
        )
        self.assertTrue(action.isChecked())
        self.assertEqual(action.text(), "关闭摄像头")

        action.trigger()
        self.assertEqual(requested, [True, False])
        self.assertTrue(action.isChecked())

    def test_camera_page_action_opens_main_window_page(self) -> None:
        self.tray._build_context_menu()
        action = self.tray._camera_page_action
        assert action is not None

        action.trigger()

        self.window.show_camera_page.assert_called_once_with()


class TestTranslationRegressions(unittest.TestCase):
    def test_language_tables_have_identical_keys(self) -> None:
        self.assertEqual(set(_STRINGS["zh"]), set(_STRINGS["en"]))

    def test_all_literal_translation_keys_used_by_app_exist(self) -> None:
        root = Path(__file__).resolve().parents[1] / "app"
        used: set[str] = set()
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                is_tr = isinstance(func, ast.Name) and func.id == "tr"
                is_tr = is_tr or (
                    isinstance(func, ast.Attribute) and func.attr == "tr"
                )
                if not is_tr or not node.args:
                    continue
                key = node.args[0]
                if isinstance(key, ast.Constant) and isinstance(key.value, str):
                    used.add(key.value)

        for language, table in _STRINGS.items():
            missing = sorted(used - set(table))
            self.assertEqual(missing, [], f"{language} 缺少静态翻译键")

    def test_dashboard_english_keys_are_translated(self) -> None:
        set_language("en")
        try:
            for key in (
                "dashboard.quick_intensity",
                "dashboard.quick_more",
                "dashboard.quick_position",
                "dashboard.quick_settings_title",
                "dashboard.quick_sound",
                "dashboard.stat_active",
                "dashboard.status_next_label",
                "dashboard.status_title",
                "dashboard.today_title",
            ):
                self.assertNotEqual(tr(key), key)
        finally:
            set_language("zh")
