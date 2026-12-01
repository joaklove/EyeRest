"""视觉提醒桥接与摄像头设置测试（不访问真实摄像头）。"""

from __future__ import annotations

import os
from unittest import mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.services.break_service import BreakService  # noqa: E402
from app.ui.camera import CameraPage  # noqa: E402
from app.ui.visual_cue import VisualCuePopup  # noqa: E402
from app.vision.controller import VisionController  # noqa: E402
from app.vision.models import VisionStatus  # noqa: E402
from app.vision.smart_reminders import HabitReminderAdvisor  # noqa: E402


class _FakeWorker:
    def __init__(self) -> None:
        self.status = VisionStatus.STOPPED
        self.started = 0
        self.paused = 0
        self.stopped = 0
        self.closed = False
        self.alive = False
        self.index = 0
        self.config = None
        self.callbacks = {}
        self.health = mock.MagicMock()
        self.health.snapshot.return_value = {}

    @property
    def is_alive(self) -> bool:
        return self.alive

    def start(self) -> bool:
        if self.alive:
            return False
        self.started += 1
        self.alive = True
        self.status = VisionStatus.RUNNING
        callback = self.callbacks.get("status")
        if callback:
            callback(self.status)
        return True

    def pause(self) -> None:
        self.paused += 1
        self.stopped += 1
        self.alive = False
        self.status = VisionStatus.PAUSED
        callback = self.callbacks.get("status")
        if callback:
            callback(self.status)

    def stop(self) -> None:
        self.stopped += 1
        self.alive = False
        self.status = VisionStatus.STOPPED
        callback = self.callbacks.get("status")
        if callback:
            callback(self.status)

    def reset_error(self) -> None:
        self.status = VisionStatus.STOPPED
        callback = self.callbacks.get("status")
        if callback:
            callback(self.status)

    def set_camera_index(self, index: int) -> None:
        self.index = index

    def update_health_config(self, config) -> None:
        self.config = config

    def stats_snapshot(self) -> dict:
        return {"last_error": "camera denied" if self.status is VisionStatus.ERROR else ""}

    def shutdown(self) -> None:
        self.closed = True
        self.alive = False


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _controller(qapp, worker: _FakeWorker) -> VisionController:
    controller = VisionController()
    worker.callbacks = {
        "status": controller.status_changed.emit,
        "event": controller.event_received.emit,
    }
    controller._worker = worker
    return controller


def test_camera_opt_in_and_pause_release(qapp) -> None:
    worker = _FakeWorker()
    controller = _controller(qapp, worker)
    try:
        controller.apply_settings({"camera_enabled": False})
        assert worker.started == 0
        controller.apply_settings({"camera_enabled": True})
        assert worker.started == 1
        assert controller.is_monitoring
        controller.set_suspended(True)
        assert worker.paused == 1
        controller.set_suspended(False)
        assert worker.started == 2
    finally:
        controller.shutdown()
    assert worker.closed


def test_stale_stopped_signal_does_not_overwrite_pause(qapp) -> None:
    worker = _FakeWorker()
    controller = _controller(qapp, worker)
    try:
        worker.status = VisionStatus.PAUSED
        controller.status_changed.emit(VisionStatus.PAUSED)
        controller.status_changed.emit(VisionStatus.STOPPED)
        assert controller.status is VisionStatus.PAUSED
    finally:
        controller.shutdown()


def test_error_falls_back_and_can_retry_after_toggle(qapp) -> None:
    worker = _FakeWorker()
    controller = _controller(qapp, worker)
    try:
        worker.status = VisionStatus.ERROR
        controller.status_changed.emit(VisionStatus.ERROR)
        assert not controller.is_monitoring
        controller.apply_settings({"camera_enabled": False})
        worker.status = VisionStatus.STOPPED
        controller.status_changed.emit(VisionStatus.STOPPED)
        controller.apply_settings({"camera_enabled": True})
        assert worker.started == 1
    finally:
        controller.shutdown()


def test_controller_forwards_same_worker_preview_frames(qapp) -> None:
    with mock.patch("app.vision.controller.VisionWorker") as worker_type:
        controller = VisionController()
        received: list[object] = []
        controller.frame_received.connect(received.append)
        frame = object()
        worker_type.call_args.kwargs["on_frame"](frame)
        assert received == [frame]
        controller.shutdown()


def test_posture_cue_has_icon_and_localized_text(qapp) -> None:
    cue = VisualCuePopup()
    cue.show_cue(kind="posture", duration=0.01)
    assert cue.current_kind() == "posture"
    assert cue._text.text()
    cue.hide_cue()


def test_camera_settings_round_trip(qapp, tmp_path) -> None:
    # 通过公开存储构造，避免触碰真实用户配置。
    from app.config.settings_store import JsonSettingsStore

    service = BreakService(store=JsonSettingsStore(tmp_path / "config.json"))
    page = CameraPage(break_service=service)
    page._toggle_button.click()
    page._device_combo.setCurrentIndex(1)
    page._sedentary_spin.setValue(60)

    assert service.get_setting("camera_enabled") is True
    assert service.get_setting("camera_index") == 1
    assert service.get_setting("sedentary_interval") == 3600
    page.set_vision_status("error", "device busy")
    assert "device busy" in page._preview_panel._vision_detail_label.text()
    page.cleanup()


def test_smart_plan_applies_to_health_config_and_emits_only_on_change(qapp) -> None:
    history: list[list[dict]] = [[]]
    advisor = HabitReminderAdvisor(lambda days: history[0])
    worker = _FakeWorker()
    controller = VisionController(advisor=advisor)
    worker.callbacks = {
        "status": controller.status_changed.emit,
        "event": controller.event_received.emit,
    }
    controller._worker = worker
    plans: list[object] = []
    controller.plan_changed.connect(plans.append)
    try:
        history[0] = [{
            "metrics": {
                "present_seconds": 3600.0,
                "monitoring_seconds": 3600.0,
                "seated_seconds": 3000.0,
                "longest_seated_seconds": 3000.0,
                "standing_count": 1,
                "posture_forward_seconds": 900.0,
                "blink_tracking_seconds": 1800.0,
            },
            "analysis": {
                "posture_issue_ratio": 0.5,
                "incomplete_blink_ratio": 0.4,
                "blink_rate_per_minute": 6.0,
            },
        }]
        settings = {
            "camera_enabled": True,
            "camera_smart_enabled": True,
            "camera_sensitivity": "standard",
            "sedentary_interval": 2700,
            "camera_blink_interval": 15,
        }
        controller.apply_settings(settings)
        first = controller.reminder_plan
        assert first.sedentary_interval_seconds < 2700
        assert first.posture_dwell_seconds < 6
        assert first.blink_interval_seconds < 15
        assert worker.config == first.health_config()
        assert len(plans) == 1

        controller.apply_settings(settings)
        assert len(plans) == 1
        controller.refresh_reminder_plan()
        assert len(plans) == 1

        settings["camera_sensitivity"] = "sensitive"
        controller.apply_settings(settings)
        assert len(plans) == 2
        assert controller.reminder_plan.blink_interval_seconds < first.blink_interval_seconds
    finally:
        controller.shutdown()


def test_controller_exposes_recognition_and_recalibrates_without_restart(qapp) -> None:
    worker = _FakeWorker()
    controller = _controller(qapp, worker)
    try:
        controller.apply_settings({"camera_enabled": True})
        assert controller.is_monitoring
        assert not controller.recognition_available
        assert not controller.blink_tracking_available

        worker.health.snapshot.return_value = {
            "face_visible": True,
            "blink_trackable": False,
        }
        assert controller.recognition_available
        assert not controller.blink_tracking_available

        worker.health.snapshot.return_value = {
            "face_visible": True,
            "blink_trackable": True,
        }
        assert controller.blink_tracking_available

        controller.recalibrate()
        worker.health.reset.assert_called_once_with()
        assert worker.started == 1
    finally:
        controller.shutdown()


def test_camera_disable_releases_and_reenable_starts_once(qapp) -> None:
    worker = _FakeWorker()
    controller = _controller(qapp, worker)
    try:
        controller.apply_settings({"camera_enabled": True})
        controller.apply_settings({"camera_enabled": True})
        assert worker.started == 1

        controller.apply_settings({"camera_enabled": False})
        assert worker.stopped == 1
        assert not worker.alive
        assert controller.status is VisionStatus.STOPPED

        controller.apply_settings({"camera_enabled": True})
        assert worker.started == 2
        assert controller.status is VisionStatus.RUNNING
    finally:
        controller.shutdown()
