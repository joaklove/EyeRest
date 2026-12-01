"""Daily habit aggregation and local persistence tests."""

from __future__ import annotations

import json
from datetime import date

from app.services.habit_service import HabitService
from app.vision.models import VisionEvent, VisionEventType, VisionStatus


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _event(event_type: VisionEventType, **data: object) -> VisionEvent:
    return VisionEvent(type=event_type, timestamp_ms=0, data=dict(data))


def test_events_are_aggregated_and_persisted_without_raw_visual_data(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.record_status(VisionStatus.RUNNING)
    service.record_event(_event(VisionEventType.BLINK_DETECTED, incomplete=False))
    service.record_event(_event(VisionEventType.BLINK_DETECTED, incomplete=True))
    service.record_event(_event(VisionEventType.POSTURE_CUE))
    service.record_event(_event(VisionEventType.POSTURE_CORRECTED))
    service.record_event(_event(VisionEventType.SEDENTARY_CUE))
    service.record_event(_event(VisionEventType.STANDING_DETECTED))
    service.record_event(_event(VisionEventType.SITTING_DETECTED))
    service.record_event(_event(VisionEventType.NATURAL_REST_DETECTED))
    service.record_event(_event(VisionEventType.CALIBRATION_COMPLETE))
    service.record_event(_event(VisionEventType.POSTURE_CHANGED, state="forward"))
    service.record_event(_event(VisionEventType.POSTURE_CHANGED, state="side_tilt"))
    service.record_status(VisionStatus.ERROR)
    service.flush()

    path = tmp_path / "2026-11-30.json"
    assert path.exists()
    reloaded = HabitService(tmp_path, clock=clock, today_provider=lambda: day).today()
    metrics = reloaded["metrics"]
    assert metrics["blink_count"] == 2
    assert metrics["incomplete_blink_count"] == 1
    assert metrics["posture_cue_count"] == 1
    assert metrics["posture_corrected_count"] == 1
    assert metrics["sedentary_cue_count"] == 1
    assert metrics["standing_count"] == 1
    assert metrics["sitting_count"] == 1
    assert metrics["natural_rest_count"] == 1
    assert metrics["calibration_count"] == 1
    assert metrics["posture_forward_episodes"] == 1
    assert metrics["posture_side_tilt_episodes"] == 1
    assert metrics["monitoring_session_count"] == 1
    assert metrics["vision_error_count"] == 1
    assert reloaded["privacy"] == {
        "video_recorded": False,
        "raw_landmarks_saved": False,
        "images_saved": False,
    }
    assert not ({"frame", "image", "video", "landmarks"} & set(reloaded))
    assert not ({"frame", "image", "video", "landmarks"} & set(metrics))


def test_tick_accumulates_durations_and_longest_seated(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 10})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "forward", "standing": False, "seated_seconds": 11})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 12})
    clock.advance(1.0)
    service.tick({"presence": "away", "posture": "unknown", "standing": False, "seated_seconds": 0})
    service.flush()

    metrics = service.today()["metrics"]
    assert metrics["monitoring_seconds"] == 3.0
    assert metrics["present_seconds"] == 2.0
    assert metrics["away_seconds"] == 1.0
    assert metrics["posture_good_seconds"] == 1.0
    assert metrics["posture_forward_seconds"] == 1.0
    assert metrics["seated_seconds"] == 2.0
    assert metrics["longest_seated_seconds"] == 12.0


def test_visual_observation_durations_are_aggregated_and_blink_rate_uses_tracking(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.record_event(_event(VisionEventType.BLINK_DETECTED, incomplete=False))
    service.tick({
        "presence": "present",
        "face_visible": True,
        "blink_trackable": True,
        "posture": "good",
        "standing": False,
        "seated_seconds": 1,
    })
    clock.advance(1.0)
    service.tick({
        "presence": "present",
        "face_visible": True,
        "blink_trackable": True,
        "posture": "good",
        "standing": False,
        "seated_seconds": 2,
    })
    clock.advance(1.0)
    service.tick({
        "presence": "present",
        "face_visible": False,
        "blink_trackable": False,
        "posture": "unknown",
        "standing": False,
        "seated_seconds": 3,
    })
    clock.advance(1.0)
    service.tick({
        "presence": "away",
        "face_visible": False,
        "blink_trackable": False,
        "posture": "unknown",
        "standing": False,
        "seated_seconds": 0,
    })
    service.flush()

    report = service.today()
    assert report["metrics"]["face_visible_seconds"] == 1.0
    assert report["metrics"]["blink_tracking_seconds"] == 1.0
    assert report["analysis"]["blink_rate_per_minute"] == 60.0
    reloaded = HabitService(tmp_path, clock=clock, today_provider=lambda: day).today()
    assert reloaded["metrics"]["face_visible_seconds"] == 1.0
    assert reloaded["metrics"]["blink_tracking_seconds"] == 1.0
    assert reloaded["privacy"]["images_saved"] is False


def test_paused_samples_do_not_count_off_camera_time(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 2})
    clock.advance(60.0)
    service.tick(None)
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 2})
    service.flush()

    assert service.today()["metrics"]["monitoring_seconds"] == 3.0


def test_day_rollover_flushes_previous_report(tmp_path) -> None:
    clock = _Clock()
    current = [date(2026, 11, 30)]
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: current[0])
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 2})

    current[0] = date(2026, 12, 1)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 2})
    service.flush()

    assert (tmp_path / "2026-11-30.json").exists()
    assert (tmp_path / "2026-12-01.json").exists()
    assert service.get_day("2026-11-30")["metrics"]["monitoring_seconds"] == 1.0
    assert service.get_day("2026-12-01")["metrics"]["monitoring_seconds"] == 1.0


def test_writes_are_throttled_then_flushed(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.record_event(_event(VisionEventType.BLINK_DETECTED))
    assert not (tmp_path / "2026-11-30.json").exists()

    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 1})
    clock.advance(4.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 5})
    assert not (tmp_path / "2026-11-30.json").exists()

    clock.advance(1.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 6})
    assert (tmp_path / "2026-11-30.json").exists()
    assert json.loads((tmp_path / "2026-11-30.json").read_text(encoding="utf-8"))["metrics"]["blink_count"] == 1


def test_corrupt_report_recovers_to_empty_day(tmp_path) -> None:
    day = date(2026, 11, 30)
    (tmp_path / "2026-11-30.json").write_text("{broken", encoding="utf-8")
    service = HabitService(tmp_path, today_provider=lambda: day)
    report = service.today()
    assert report["metrics"]["blink_count"] == 0
    assert report["analysis"]["insights"] == [{"code": "insufficient_data"}]


def test_history_returns_empty_reports_for_missing_days(tmp_path) -> None:
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, today_provider=lambda: day)
    reports = service.history(3)
    assert [report["date"] for report in reports] == [
        "2026-11-30",
        "2026-11-29",
        "2026-11-28",
    ]
    assert all(report["metrics"]["monitoring_seconds"] == 0.0 for report in reports)


def test_long_sitting_insight_uses_configured_threshold(tmp_path) -> None:
    clock = _Clock()
    day = date(2026, 11, 30)
    service = HabitService(tmp_path, clock=clock, today_provider=lambda: day)
    service.set_sedentary_threshold_seconds(60.0)
    service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 61})
    for _ in range(30):
        clock.advance(2.0)
        service.tick({"presence": "present", "posture": "good", "standing": False, "seated_seconds": 61})
    service.flush()
    codes = {item["code"] for item in service.today()["analysis"]["insights"]}
    assert "long_sitting" in codes
