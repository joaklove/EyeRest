"""本地习惯驱动的提醒计划测试（不读取任何真实用户数据）。"""

from __future__ import annotations

import pytest

from app.vision.smart_reminders import HabitReminderAdvisor


def _report(
    *,
    longest_seated: float = 1800.0,
    standing_count: float = 3.0,
    posture_issue_ratio: float = 0.05,
    incomplete_blink_ratio: float = 0.02,
    blink_rate: float = 15.0,
    posture_seconds: float = 1800.0,
    blink_tracking_seconds: float = 1800.0,
) -> dict:
    return {
        "metrics": {
            "present_seconds": 3600.0,
            "monitoring_seconds": 3600.0,
            "seated_seconds": max(300.0, longest_seated),
            "longest_seated_seconds": longest_seated,
            "standing_count": standing_count,
            "posture_good_seconds": posture_seconds * (1.0 - posture_issue_ratio),
            "posture_forward_seconds": posture_seconds * posture_issue_ratio,
            "posture_side_tilt_seconds": 0.0,
            "blink_tracking_seconds": blink_tracking_seconds,
        },
        "analysis": {
            "posture_issue_ratio": posture_issue_ratio,
            "incomplete_blink_ratio": incomplete_blink_ratio,
            "blink_rate_per_minute": blink_rate,
        },
    }


def test_no_history_keeps_base_timing_and_reports_learning() -> None:
    advisor = HabitReminderAdvisor(lambda _days: [])

    plan = advisor.build({
        "camera_smart_enabled": True,
        "camera_sensitivity": "standard",
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.learning is True
    assert plan.sample_days == 0
    assert plan.sedentary_interval_seconds == 2700.0
    assert plan.posture_dwell_seconds == 6.0
    assert plan.blink_interval_seconds == 15.0
    assert plan.reason_codes == ()


def test_smart_off_never_reads_history_but_still_applies_sensitivity() -> None:
    calls: list[int] = []

    def history(days: int) -> list[dict]:
        calls.append(days)
        return [_report()]

    plan = HabitReminderAdvisor(history).build({
        "camera_smart_enabled": False,
        "camera_sensitivity": "gentle",
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert calls == []
    assert plan.smart_enabled is False
    assert plan.learning is False
    assert plan.sedentary_interval_seconds == 2916.0
    assert plan.posture_dwell_seconds == 7.8
    assert plan.blink_interval_seconds == 18.0


def test_long_sitting_poor_posture_and_low_blink_rate_move_reminders_sooner() -> None:
    advisor = HabitReminderAdvisor(lambda _days: [
        _report(
            longest_seated=2600.0,
            standing_count=1.0,
            posture_issue_ratio=0.50,
            incomplete_blink_ratio=0.40,
            blink_rate=6.0,
        )
    ])

    plan = advisor.build({
        "camera_smart_enabled": True,
        "camera_sensitivity": "standard",
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.learning is False
    assert plan.sample_days == 1
    assert plan.posture_sample_days == 1
    assert plan.blink_sample_days == 1
    assert plan.sedentary_interval_seconds == 2160.0
    assert plan.posture_dwell_seconds == 4.2
    assert plan.posture_recue_seconds == 58.5
    assert plan.blink_interval_seconds == 10.5
    assert set(plan.reason_codes) == {
        "sedentary_sooner",
        "posture_sooner",
        "blink_sooner",
    }


def test_steady_rhythm_can_relax_reminders_after_multiple_valid_days() -> None:
    advisor = HabitReminderAdvisor(lambda _days: [
        _report(longest_seated=600.0, standing_count=4.0),
        _report(longest_seated=700.0, standing_count=5.0),
    ])

    plan = advisor.build({
        "camera_smart_enabled": True,
        "camera_sensitivity": "standard",
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.sedentary_interval_seconds == 2970.0
    assert plan.posture_dwell_seconds == 6.9
    assert plan.blink_interval_seconds == 17.2
    assert set(plan.reason_codes) == {
        "sedentary_later",
        "posture_later",
        "blink_later",
    }


def test_insufficient_observation_durations_do_not_learn_individual_habits() -> None:
    advisor = HabitReminderAdvisor(lambda _days: [
        _report(posture_seconds=60.0, blink_tracking_seconds=60.0)
    ])

    plan = advisor.build({
        "camera_smart_enabled": True,
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.sample_days == 1
    assert plan.posture_sample_days == 0
    assert plan.blink_sample_days == 0
    assert "posture_learning" in plan.reason_codes
    assert "blink_learning" in plan.reason_codes


def test_unreliable_days_are_excluded_and_analysis_stays_paired() -> None:
    unreliable = _report()
    unreliable["metrics"]["present_seconds"] = 60.0
    reliable = _report(posture_issue_ratio=0.5, blink_rate=5.0)
    advisor = HabitReminderAdvisor(lambda _days: [unreliable, reliable])

    plan = advisor.build({"camera_smart_enabled": True})

    assert plan.sample_days == 1
    assert plan.posture_sample_days == 1
    assert plan.blink_sample_days == 1
    assert "posture_sooner" in plan.reason_codes
    assert "blink_sooner" in plan.reason_codes


def test_history_failure_falls_back_to_base_timing_with_reason() -> None:
    def broken_history(_days: int) -> list[dict]:
        raise OSError("disk unavailable")

    plan = HabitReminderAdvisor(broken_history).build({
        "camera_smart_enabled": True,
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.learning is True
    assert plan.sedentary_interval_seconds == 2700.0
    assert plan.blink_interval_seconds == 15.0
    assert plan.reason_codes == ("history_unavailable",)


@pytest.mark.parametrize(
    ("sensitivity", "expected_sedentary", "expected_blink"),
    [
        ("gentle", 2916.0, 18.0),
        ("standard", 2700.0, 15.0),
        ("sensitive", 2484.0, 11.7),
    ],
)
def test_sensitivity_scales_timing_without_history(
    sensitivity: str,
    expected_sedentary: float,
    expected_blink: float,
) -> None:
    plan = HabitReminderAdvisor(lambda _days: []).build({
        "camera_smart_enabled": True,
        "camera_sensitivity": sensitivity,
        "sedentary_interval": 2700,
        "camera_blink_interval": 15,
    })

    assert plan.sedentary_interval_seconds == expected_sedentary
    assert plan.blink_interval_seconds == expected_blink
