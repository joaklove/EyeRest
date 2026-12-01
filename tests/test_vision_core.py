"""视觉监测核心单元测试。"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace

import numpy as np
import pytest

from app.vision.camera import OpenCVCameraService
from app.vision.features import (
    average_eye_aspect_ratio,
    blendshape_score,
    eye_aspect_ratio,
    pose_features,
)
from app.vision.health import VisionHealthConfig, VisionHealthService
from app.vision.models import (
    PostureState,
    PresenceState,
    VisionEventType,
    VisionObservation,
    VisionStatus,
)
from app.vision.worker import VisionWorker


@dataclass
class _Point:
    x: float
    y: float
    visibility: float = 1.0


def _observation(
    timestamp_ms: int,
    *,
    present: bool = True,
    face_width_ratio: float | None = 0.20,
    head_drop: float | None = -0.20,
    head_roll_degrees: float | None = 0.0,
    nose_y: float | None = 0.40,
    blink_score: float | None = 0.0,
    eye_aspect_ratio: float | None = None,
) -> VisionObservation:
    return VisionObservation(
        timestamp_ms=timestamp_ms,
        present=present,
        confidence=0.9 if present else 0.0,
        face_visible=present,
        body_visible=present,
        face_width_ratio=face_width_ratio,
        head_drop=head_drop,
        head_roll_degrees=head_roll_degrees,
        nose_y=nose_y,
        blink_score=blink_score,
        eye_aspect_ratio=eye_aspect_ratio,
    )


def _events(service: VisionHealthService, observation: VisionObservation):
    return service.process(observation)


def _event_types(events) -> set[VisionEventType]:
    return {event.type for event in events}


def _calibrated_service(**overrides) -> VisionHealthService:
    values = {
        "calibration_samples": 3,
        "away_after_seconds": 2.0,
        "natural_rest_seconds": 5.0,
        "sedentary_cue_seconds": 10.0,
        "sedentary_recue_seconds": 5.0,
        "posture_dwell_seconds": 2.0,
        "posture_recue_seconds": 5.0,
        "posture_good_seconds": 1.0,
        "standing_dwell_seconds": 1.0,
        "sitting_return_seconds": 1.0,
    }
    values.update(overrides)
    service = VisionHealthService(VisionHealthConfig(**values))
    for index in range(3):
        _events(service, _observation(index * 100))
    assert service.is_calibrated
    return service


class TestVisionFeatures:
    def test_eye_aspect_ratio(self) -> None:
        points = [_Point(0, 0) for _ in range(478)]
        points[33] = _Point(0.0, 0.0)
        points[133] = _Point(0.2, 0.0)
        points[159] = _Point(0.1, 0.05)
        points[145] = _Point(0.1, -0.05)
        assert eye_aspect_ratio(points, (33, 133, 159, 145)) == pytest.approx(0.5)
        assert average_eye_aspect_ratio(points) is not None

    def test_blendshape_score(self) -> None:
        @dataclass
        class _Category:
            category_name: str
            score: float

        categories = [
            _Category("eyeBlinkLeft", 0.8),
            _Category("eyeBlinkRight", 0.6),
            _Category("browDownLeft", 1.0),
        ]
        assert blendshape_score(
            categories, ("eyeBlinkLeft", "eyeBlinkRight")
        ) == pytest.approx(0.7)
        assert blendshape_score(categories, ("missing",)) is None

    def test_pose_features_are_normalized(self) -> None:
        points = [_Point(0.5, 0.5, 0.0) for _ in range(33)]
        points[0] = _Point(0.50, 0.30, 0.99)
        points[7] = _Point(0.45, 0.25, 0.99)
        points[8] = _Point(0.59, 0.25, 0.99)
        points[11] = _Point(0.35, 0.55, 0.99)
        points[12] = _Point(0.65, 0.55, 0.99)
        features = pose_features(points)
        assert features["body_visible"] is True
        assert features["head_x_offset"] == pytest.approx(0.0, abs=1e-6)
        assert features["head_drop"] == pytest.approx(-0.8333333333, abs=1e-6)
        assert features["head_roll_degrees"] == pytest.approx(0.0, abs=1e-6)
        assert features["shoulder_width"] == pytest.approx(0.3)


class TestVisionHealth:
    def test_calibration_and_presence(self) -> None:
        service = VisionHealthService(
            VisionHealthConfig(calibration_samples=2, away_after_seconds=1.0)
        )
        first = _events(service, _observation(0))
        assert VisionEventType.PRESENCE_CHANGED in _event_types(first)
        second = _events(service, _observation(100))
        assert VisionEventType.CALIBRATION_COMPLETE in _event_types(second)
        assert service.presence is PresenceState.PRESENT
        assert service.posture is PostureState.GOOD

    def test_away_and_natural_rest(self) -> None:
        service = _calibrated_service()
        _events(service, _observation(300, present=False))
        assert service.presence is PresenceState.PRESENT
        _events(service, _observation(1000, present=False))
        _events(service, _observation(2100, present=False))
        away = _events(service, _observation(2300, present=False))
        assert VisionEventType.PRESENCE_CHANGED in _event_types(away)
        assert service.presence is PresenceState.AWAY
        rest = _events(service, _observation(5300, present=False))
        assert VisionEventType.NATURAL_REST_DETECTED in _event_types(rest)

    def test_brief_absence_does_not_poison_next_absence(self) -> None:
        service = _calibrated_service()
        _events(service, _observation(300, present=False))
        _events(service, _observation(400))
        _events(service, _observation(500, present=False))
        assert service.presence is PresenceState.PRESENT
        away = _events(service, _observation(2500, present=False))
        assert service.presence is PresenceState.AWAY
        assert VisionEventType.PRESENCE_CHANGED in _event_types(away)

    def test_sedentary_cue_and_recue(self) -> None:
        service = _calibrated_service()
        for timestamp in range(300, 10300, 1000):
            _events(service, _observation(timestamp))
        events = _events(service, _observation(10300))
        assert VisionEventType.SEDENTARY_CUE in _event_types(events)
        assert not _event_types(_events(service, _observation(11000)))
        events = _events(service, _observation(15400))
        assert VisionEventType.SEDENTARY_CUE in _event_types(events)

    def test_posture_cue_then_correction(self) -> None:
        service = _calibrated_service()
        forward = _observation(400, face_width_ratio=0.24, head_drop=-0.10)
        _events(service, forward)
        cue = _events(service, _observation(2500, face_width_ratio=0.24, head_drop=-0.10))
        assert VisionEventType.POSTURE_CUE in _event_types(cue)
        assert service.posture is PostureState.FORWARD
        _events(service, _observation(2600))
        corrected = _events(service, _observation(3800))
        assert VisionEventType.POSTURE_CORRECTED in _event_types(corrected)

    def test_side_tilt_cue(self) -> None:
        service = _calibrated_service()
        _events(service, _observation(400, head_roll_degrees=20.0))
        cue = _events(service, _observation(2500, head_roll_degrees=20.0))
        assert VisionEventType.POSTURE_CUE in _event_types(cue)
        assert service.posture is PostureState.SIDE_TILT

    def test_snapshot_exposes_posture_duration_for_ladder(self) -> None:
        """三级干预阶梯需要「当前姿态已持续多久」，snapshot 必须提供。"""
        service = _calibrated_service()
        _events(service, _observation(400, face_width_ratio=0.24, head_drop=-0.10))
        first = service.snapshot()["posture_duration_seconds"]
        _events(service, _observation(5400, face_width_ratio=0.24, head_drop=-0.10))
        second = service.snapshot()["posture_duration_seconds"]
        assert first == pytest.approx(0.0)
        assert second >= 4.9

    def test_blink_detection_and_long_closure_rejection(self) -> None:
        service = _calibrated_service()
        _events(service, _observation(400, blink_score=0.9))
        blink = _events(service, _observation(550, blink_score=0.1))
        assert VisionEventType.BLINK_DETECTED in _event_types(blink)
        assert blink[0].data["incomplete"] is False

        _events(service, _observation(700, blink_score=0.9))
        assert not _event_types(_events(service, _observation(1400, blink_score=0.9)))

    def test_snapshot_reports_only_fresh_face_and_blink_observations(self) -> None:
        service = VisionHealthService(VisionHealthConfig(calibration_samples=1))
        now_ms = time.monotonic_ns() // 1_000_000
        service.process(_observation(now_ms, eye_aspect_ratio=0.30))
        service.process(_observation(now_ms + 1000, eye_aspect_ratio=0.30))

        fresh = service.snapshot()
        assert fresh["face_visible"] is True
        assert fresh["blink_trackable"] is True
        assert fresh["face_visible_seconds"] == 1.0
        assert fresh["blink_tracking_seconds"] == 1.0
        assert fresh["observation_age_seconds"] <= 3.0

        service.process(_observation(now_ms + 2000, present=False))
        away = service.snapshot()
        assert away["face_visible"] is False
        assert away["blink_trackable"] is False
        assert away["face_visible_seconds"] == 2.0
        assert away["blink_tracking_seconds"] == 2.0

        stale_service = VisionHealthService(VisionHealthConfig(calibration_samples=1))
        stale_service.process(_observation(now_ms - 4000, eye_aspect_ratio=0.30))
        stale = stale_service.snapshot()
        assert stale["observation_age_seconds"] >= 4.0
        assert stale["face_visible"] is False
        assert stale["blink_trackable"] is False

    def test_standing_resets_sedentary_and_recalibrates_on_sitting(self) -> None:
        service = _calibrated_service()
        _events(service, _observation(400, nose_y=0.20, face_width_ratio=0.12))
        standing = _events(service, _observation(1500, nose_y=0.20, face_width_ratio=0.12))
        assert VisionEventType.STANDING_DETECTED in _event_types(standing)
        assert service.snapshot()["seated_seconds"] == 0.0
        _events(service, _observation(2600))
        sitting = _events(service, _observation(3700))
        assert VisionEventType.SITTING_DETECTED in _event_types(sitting)
        assert service.posture is PostureState.CALIBRATING


class TestOpenCVCameraService:
    def test_dshow_black_frames_fall_back_to_default_backend(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        black = np.zeros((24, 32, 3), dtype=np.uint8)
        visible = np.full((24, 32, 3), 120, dtype=np.uint8)

        class Capture:
            def __init__(self, frames: list[tuple[bool, object]], opened: bool = True) -> None:
                self.frames = list(frames)
                self.opened = opened
                self.released = False

            def isOpened(self) -> bool:
                return self.opened

            def set(self, _prop: int, _value: float) -> bool:
                return True

            def read(self) -> tuple[bool, object]:
                return self.frames.pop(0) if self.frames else (False, None)

            def release(self) -> None:
                self.released = True

        failed_default = Capture([], opened=False)
        dshow = Capture([(True, black)] * 3)
        default = Capture([(True, visible)])
        created: list[tuple[int, int]] = []

        def video_capture(index: int, backend: int) -> Capture:
            created.append((index, backend))
            if len(created) == 1:
                return failed_default
            return dshow if backend == 700 else default

        monkeypatch.setitem(
            sys.modules,
            "cv2",
            SimpleNamespace(
                CAP_DSHOW=700,
                CAP_ANY=0,
                CAP_PROP_FRAME_WIDTH=3,
                CAP_PROP_FRAME_HEIGHT=4,
                CAP_PROP_FPS=5,
                CAP_PROP_BUFFERSIZE=6,
                VideoCapture=video_capture,
            ),
        )
        monkeypatch.setattr("app.vision.camera.sys.platform", "win32")
        service = OpenCVCameraService(index=2)
        service.open()

        for _ in range(2):
            ok, frame = service.read()
            assert ok and frame is black
        ok, frame = service.read()

        assert ok and frame is visible
        assert created == [(2, 0), (2, 700), (2, 0)]
        assert failed_default.released
        assert dshow.released
        assert not default.released
        assert service._backend == "default"
        service.release()
        assert default.released

    def test_dark_non_black_frame_does_not_switch_backend(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        dark = np.full((24, 32, 3), 20, dtype=np.uint8)
        captures: list[object] = []

        class Capture:
            def isOpened(self) -> bool:
                return True

            def set(self, _prop: int, _value: float) -> bool:
                return True

            def read(self) -> tuple[bool, object]:
                return True, dark

            def release(self) -> None:
                return None

        def video_capture(_index: int, _backend: int) -> Capture:
            capture = Capture()
            captures.append(capture)
            return capture

        monkeypatch.setitem(
            sys.modules,
            "cv2",
            SimpleNamespace(
                CAP_DSHOW=700,
                CAP_ANY=0,
                CAP_PROP_FRAME_WIDTH=3,
                CAP_PROP_FRAME_HEIGHT=4,
                CAP_PROP_FPS=5,
                CAP_PROP_BUFFERSIZE=6,
                VideoCapture=video_capture,
            ),
        )
        monkeypatch.setattr("app.vision.camera.sys.platform", "win32")
        service = OpenCVCameraService()
        service.open()

        ok, frame = service.read()

        assert ok and frame is dark
        assert len(captures) == 1
        assert service._backend == "default"
        service.release()

    def test_failed_default_fallback_reports_camera_obstruction(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        black = np.zeros((24, 32, 3), dtype=np.uint8)

        class Capture:
            def __init__(self, opened: bool, frames: list[object] | None = None) -> None:
                self.opened = opened
                self.frames = frames or []

            def isOpened(self) -> bool:
                return self.opened

            def set(self, _prop: int, _value: float) -> bool:
                return True

            def read(self) -> tuple[bool, object]:
                return True, self.frames.pop(0)

            def release(self) -> None:
                return None

        dshow = Capture(True, [black] * 3)
        default = Capture(False)
        calls: list[int] = []

        def video_capture(_index: int, backend: int) -> Capture:
            calls.append(backend)
            if len(calls) == 1:
                return Capture(False)
            return dshow if backend == 700 else default

        monkeypatch.setitem(
            sys.modules,
            "cv2",
            SimpleNamespace(
                CAP_DSHOW=700,
                CAP_ANY=0,
                CAP_PROP_FRAME_WIDTH=3,
                CAP_PROP_FRAME_HEIGHT=4,
                CAP_PROP_FPS=5,
                CAP_PROP_BUFFERSIZE=6,
                VideoCapture=video_capture,
            ),
        )
        monkeypatch.setattr("app.vision.camera.sys.platform", "win32")
        service = OpenCVCameraService()
        service.open()
        service.read()
        service.read()

        with pytest.raises(RuntimeError, match="默认摄像头后端也无法打开"):
            service.read()

    def test_release_timeout_does_not_block_caller(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        release_started = threading.Event()
        unblock_release = threading.Event()

        class SlowCapture:
            def release(self) -> None:
                release_started.set()
                unblock_release.wait(timeout=1.0)

        monkeypatch.setattr(OpenCVCameraService, "_RELEASE_TIMEOUT_SECONDS", 0.05)
        service = OpenCVCameraService()
        service._capture = SlowCapture()
        started = time.monotonic()

        service.release()

        assert release_started.is_set()
        assert time.monotonic() - started < 0.4
        assert service._capture is None
        unblock_release.set()


class _FakeCamera:
    def __init__(self, fail_open: bool = False) -> None:
        self.fail_open = fail_open
        self.released = threading.Event()
        self.read_count = 0

    def open(self) -> None:
        if self.fail_open:
            raise RuntimeError("camera unavailable")

    def read(self) -> tuple[bool, object]:
        self.read_count += 1
        time.sleep(0.01)
        return True, object()

    def release(self) -> None:
        self.released.set()


class _FakeAnalyzer:
    def __init__(self) -> None:
        self.closed = threading.Event()
        self.loaded = False
        self.counter = 0

    def load(self) -> None:
        self.loaded = True

    def analyze(self, frame: object, timestamp_ms: int) -> VisionObservation:
        self.counter += 1
        return _observation(timestamp_ms)

    def close(self) -> None:
        self.closed.set()


class TestVisionWorker:
    def test_worker_lifecycle_and_callbacks(self) -> None:
        camera = _FakeCamera()
        analyzer = _FakeAnalyzer()
        processed = threading.Event()
        statuses: list[VisionStatus] = []
        observations: list[VisionObservation] = []

        def on_observation(observation: VisionObservation) -> None:
            observations.append(observation)
            if len(observations) >= 3:
                processed.set()

        worker = VisionWorker(
            camera=camera,
            analyzer=analyzer,
            health_config=VisionHealthConfig(calibration_samples=2),
            on_observation=on_observation,
            on_status=statuses.append,
            target_fps=30,
        )
        worker.start()
        assert processed.wait(timeout=3.0)
        worker.stop()
        assert analyzer.loaded
        assert not analyzer.closed.is_set()
        assert camera.released.is_set()
        assert worker.status is VisionStatus.STOPPED
        assert VisionStatus.STARTING in statuses
        assert VisionStatus.RUNNING in statuses
        assert worker.stats_snapshot()["frames_processed"] >= 3
        worker.shutdown()
        assert analyzer.closed.is_set()

    def test_worker_emits_throttled_preview_from_captured_frames(self) -> None:
        class FrameCamera(_FakeCamera):
            def read(self) -> tuple[bool, object]:
                self.read_count += 1
                time.sleep(0.005)
                return True, {"frame": self.read_count}

        camera = FrameCamera()
        analyzer = _FakeAnalyzer()
        previews: list[object] = []
        enough = threading.Event()

        def on_frame(frame: object) -> None:
            previews.append(frame)
            if len(previews) >= 4:
                enough.set()

        worker = VisionWorker(
            camera=camera,
            analyzer=analyzer,
            on_frame=on_frame,
            target_fps=60,
            preview_fps=10,
        )
        worker.start()
        assert enough.wait(timeout=3.0)
        worker.stop()
        assert len(previews) >= 4
        assert len(previews) < camera.read_count
        assert previews[0] is not previews[-1]
        worker.shutdown()

    def test_rapid_restart_does_not_overlap_or_accept_stale_status(self) -> None:
        camera = _FakeCamera()
        analyzer = _FakeAnalyzer()
        statuses: list[VisionStatus] = []
        running = threading.Event()

        def on_status(status: VisionStatus) -> None:
            statuses.append(status)
            if status is VisionStatus.RUNNING:
                running.set()

        worker = VisionWorker(
            camera=camera,
            analyzer=analyzer,
            on_status=on_status,
            target_fps=60,
        )

        assert worker.start() is True
        first_generation = worker._generation
        assert worker.start() is False
        worker.stop()
        assert not worker.is_alive
        assert worker.start() is True
        assert running.wait(timeout=3.0)
        assert worker._generation > first_generation

        worker._set_status(VisionStatus.STOPPED, first_generation)
        assert worker.status is VisionStatus.RUNNING
        worker.stop()
        assert worker.status is VisionStatus.STOPPED
        assert statuses[-1] is VisionStatus.STOPPED
        worker.shutdown()

    def test_camera_failure_sets_error_without_raising(self) -> None:
        camera = _FakeCamera(fail_open=True)
        analyzer = _FakeAnalyzer()
        failed = threading.Event()
        worker = VisionWorker(
            camera=camera,
            analyzer=analyzer,
            on_status=lambda status: failed.set() if status is VisionStatus.ERROR else None,
        )
        worker.start()
        assert failed.wait(timeout=3.0)
        worker.stop()
        assert worker.status is VisionStatus.ERROR
        assert "camera unavailable" in (worker.stats_snapshot()["last_error"] or "")
        worker.shutdown()
