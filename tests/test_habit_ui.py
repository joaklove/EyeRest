"""Habit report UI wiring tests (offscreen)."""

from __future__ import annotations

import os
from types import SimpleNamespace
from unittest.mock import MagicMock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.services.habit_service import HabitService  # noqa: E402
from app.services.statistics_service import StatisticsService  # noqa: E402
from app.services.stats_store import StatsStore  # noqa: E402
from app.ui.dashboard import Dashboard  # noqa: E402
from app.ui.statistics import StatisticsPage  # noqa: E402
from app.vision.models import VisionEvent, VisionEventType  # noqa: E402


def _habit_with_sample(tmp_path) -> HabitService:
    now = [0.0]
    habit = HabitService(tmp_path / "habits", clock=lambda: now[0])
    habit.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    now[0] = 1.0
    habit.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 2})
    return habit


def test_statistics_page_shows_today_and_history(tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    habit = _habit_with_sample(tmp_path)
    habit.record_event(VisionEvent(VisionEventType.BLINK_DETECTED, 0, {}))
    habit.record_event(VisionEvent(VisionEventType.BLINK_DETECTED, 0, {}))
    habit.record_event(VisionEvent(VisionEventType.POSTURE_CUE, 0, {}))
    habit.record_event(VisionEvent(VisionEventType.SEDENTARY_CUE, 0, {}))
    habit.record_event(VisionEvent(VisionEventType.STANDING_DETECTED, 0, {}))
    habit.flush()

    statistics = StatisticsService(StatsStore(tmp_path / "stats.json"))
    page = StatisticsPage(statistics, habit_service=habit)
    app.processEvents()

    assert page._habit_values["blinks"].text() == "2"
    assert page._habit_values["posture"].text() == "1 / 0"
    assert page._habit_values["sedentary"].text() == "1"
    assert page._habit_values["standing"].text() == "1"
    assert page._habit_table.rowCount() == 7
    assert page._habit_table.item(0, 1).text() == "2"
    page.cleanup()
    page.close()


def test_dashboard_shows_compact_local_habit_summary(tmp_path) -> None:
    app = QApplication.instance() or QApplication([])
    habit = _habit_with_sample(tmp_path)
    habit.record_event(VisionEvent(VisionEventType.BLINK_DETECTED, 0, {}))
    habit.record_event(VisionEvent(VisionEventType.POSTURE_CUE, 0, {}))
    habit.flush()

    usage = MagicMock()
    usage.get_today_summary.return_value = {}
    usage.format_duration.return_value = "0m"
    usage.format_short_duration.return_value = "0m"
    state = MagicMock()
    state.get_state.return_value = SimpleNamespace(name="ACTIVE")
    dashboard = Dashboard(
        timer_engine=MagicMock(),
        break_engine=None,
        state_machine=state,
        usage_service=usage,
        habit_stats_provider=habit.today,
    )
    dashboard._refresh_habit_summary()
    app.processEvents()

    assert "真实眨眼 1 次" in dashboard._habit_summary_label.text()
    assert "坐姿提醒 1 次" in dashboard._habit_summary_label.text()
    dashboard.cleanup()
    dashboard.close()
