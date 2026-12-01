"""视觉健康判定：在位、久坐、坐姿与眨眼事件。"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from statistics import median
from typing import Any

from app.vision.features import normalize_angle
from app.vision.models import (
    PostureState,
    PresenceState,
    VisionEvent,
    VisionEventType,
    VisionObservation,
)


@dataclass(frozen=True, slots=True)
class VisionHealthConfig:
    """视觉判定阈值。"""

    away_after_seconds: float = 20.0
    natural_rest_seconds: float = 180.0
    sedentary_cue_seconds: float = 2700.0
    sedentary_recue_seconds: float = 900.0
    posture_dwell_seconds: float = 6.0
    posture_recue_seconds: float = 90.0
    posture_good_seconds: float = 2.0
    forward_scale_delta: float = 0.10
    forward_drop_delta: float = 0.12
    side_tilt_degrees: float = 12.0
    standing_delta: float = 0.11
    standing_scale_delta: float = 0.20
    standing_dwell_seconds: float = 1.5
    sitting_return_seconds: float = 2.0
    calibration_samples: int = 35
    calibration_max_seconds: float = 12.0
    blink_close_threshold: float = 0.62
    blink_open_threshold: float = 0.35
    min_blink_seconds: float = 0.05
    max_blink_seconds: float = 0.55


class VisionHealthService:
    """把逐帧特征转换为低频、可提醒的事件。"""

    def __init__(self, config: VisionHealthConfig | None = None) -> None:
        self._config = config or VisionHealthConfig()
        self._lock = threading.RLock()
        self._reset_state()

    def update_config(self, config: VisionHealthConfig) -> None:
        """更新判定阈值；已采集的校准样本保持有效。"""
        with self._lock:
            self._config = config

    def _reset_state(self) -> None:
        self._presence = PresenceState.UNKNOWN
        self._posture = PostureState.UNKNOWN
        self._last_timestamp: float | None = None
        self._present_since: float | None = None
        self._absent_since: float | None = None
        self._seated_since: float | None = None
        self._natural_rest_emitted = False
        self._calibration_started: float | None = None
        self._calibration_samples: list[dict[str, float]] = []
        self._calibrated = False
        self._baseline: dict[str, float] = {}
        self._standing = False
        self._stand_candidate_since: float | None = None
        self._sit_candidate_since: float | None = None
        self._last_sedentary_cue: float | None = None
        self._last_posture_cue: float | None = None
        self._posture_candidate: PostureState | None = None
        self._posture_candidate_since: float | None = None
        self._posture_good_since: float | None = None
        self._awaiting_correction = False
        self._blink_closing_since: float | None = None
        self._blink_peak = 0.0
        self._last_observation: VisionObservation | None = None
        self._face_visible_seconds = 0.0
        self._blink_tracking_seconds = 0.0

    @property
    def presence(self) -> PresenceState:
        with self._lock:
            return self._presence

    @property
    def posture(self) -> PostureState:
        with self._lock:
            return self._posture

    @property
    def is_calibrated(self) -> bool:
        with self._lock:
            return self._calibrated

    @property
    def calibration_progress(self) -> float:
        with self._lock:
            required = max(1, self._config.calibration_samples)
            return min(1.0, len(self._calibration_samples) / required)

    def reset(self) -> None:
        """暂停、恢复或新会话时清空临时判定状态。"""
        with self._lock:
            self._reset_state()

    def snapshot(self) -> dict[str, Any]:
        """返回当前判定快照，不包含任何原始视觉数据。"""
        with self._lock:
            now = self._last_timestamp
            age_seconds = (
                max(0.0, time.monotonic() - self._last_observation.timestamp_ms / 1000.0)
                if self._last_observation is not None
                else None
            )
            observation = self._last_observation
            return {
                "presence": self._presence.value,
                "posture": self._posture.value,
                # 当前姿态候选已持续的秒数（供三级干预阶梯判级用）。
                # 用 candidate_since 而非 posture_since：姿势判定以候选状态为准，
                # 与 _handle_posture 里的 candidate_seconds 同一基准。
                "posture_duration_seconds": (
                    round(max(0.0, now - self._posture_candidate_since), 1)
                    if now is not None and self._posture_candidate_since is not None
                    else 0.0
                ),
                "calibrated": self._calibrated,
                "calibration_progress": round(self.calibration_progress, 3),
                "present_seconds": (
                    round(max(0.0, now - self._present_since), 1)
                    if now is not None and self._present_since is not None
                    else 0.0
                ),
                "seated_seconds": (
                    round(max(0.0, now - self._seated_since), 1)
                    if now is not None and self._seated_since is not None
                    else 0.0
                ),
                "standing": self._standing,
                "face_visible": bool(
                    observation is not None
                    and age_seconds is not None
                    and age_seconds <= 3.0
                    and observation.present
                    and observation.face_visible
                ),
                "blink_trackable": bool(
                    observation is not None
                    and age_seconds is not None
                    and age_seconds <= 3.0
                    and observation.present
                    and observation.face_visible
                    and observation.eye_aspect_ratio is not None
                ),
                "observation_age_seconds": (
                    round(age_seconds, 3) if age_seconds is not None else None
                ),
                "face_visible_seconds": round(self._face_visible_seconds, 1),
                "blink_tracking_seconds": round(self._blink_tracking_seconds, 1),
                "baseline": dict(self._baseline),
            }

    def process(self, observation: VisionObservation) -> list[VisionEvent]:
        """处理一帧观察，返回本次产生的事件。"""
        with self._lock:
            now = observation.timestamp_ms / 1000.0
            if self._last_timestamp is not None and now - self._last_timestamp > 5.0:
                # 长时间中断（休眠、暂停或线程卡顿）后重新校准，避免误报。
                self._reset_state()
            elif self._last_timestamp is not None and self._last_observation is not None:
                elapsed = min(5.0, max(0.0, now - self._last_timestamp))
                if self._last_observation.present and self._last_observation.face_visible:
                    self._face_visible_seconds += elapsed
                if self._last_observation.present and self._last_observation.eye_aspect_ratio is not None:
                    self._blink_tracking_seconds += elapsed
            self._last_timestamp = now
            self._last_observation = observation
            events: list[VisionEvent] = []

            if observation.present:
                events.extend(self._handle_present(observation, now))
            else:
                events.extend(self._handle_absent(now))

            events.extend(self._handle_blink(observation, now))
            return events

    def _handle_present(
        self, observation: VisionObservation, now: float
    ) -> list[VisionEvent]:
        events: list[VisionEvent] = []
        self._absent_since = None
        if self._presence is not PresenceState.PRESENT:
            previous = self._presence
            self._presence = PresenceState.PRESENT
            self._present_since = now
            self._absent_since = None
            self._natural_rest_emitted = False
            if previous is not PresenceState.UNKNOWN or self._seated_since is None:
                self._seated_since = now
            events.append(
                VisionEvent(
                    VisionEventType.PRESENCE_CHANGED,
                    observation.timestamp_ms,
                    {"state": PresenceState.PRESENT.value, "previous": previous.value},
                )
            )

        if self._seated_since is None:
            self._seated_since = now

        if not self._calibrated:
            events.extend(self._collect_calibration(observation, now))
            return events

        if observation.nose_y is not None:
            rise = self._baseline["nose_y"] - observation.nose_y
            scale_drop = 0.0
            if (
                observation.face_width_ratio is not None
                and self._baseline.get("face_width_ratio", 0.0) > 0.0
            ):
                scale_drop = (
                    1.0
                    - observation.face_width_ratio
                    / self._baseline["face_width_ratio"]
                )
            standing_candidate = rise > self._config.standing_delta or (
                scale_drop > self._config.standing_scale_delta
                and rise > self._config.standing_delta * 0.35
            )
            events.extend(
                self._handle_standing(
                    standing_candidate, rise, observation.timestamp_ms, now
                )
            )
            if self._standing:
                return events

        seated_seconds = max(
            0.0,
            now - self._seated_since if self._seated_since is not None else 0.0,
        )
        if (
            seated_seconds + 1e-9 >= self._config.sedentary_cue_seconds
            and (
                self._last_sedentary_cue is None
                or now - self._last_sedentary_cue
                >= self._config.sedentary_recue_seconds
            )
        ):
            self._last_sedentary_cue = now
            events.append(
                VisionEvent(
                    VisionEventType.SEDENTARY_CUE,
                    observation.timestamp_ms,
                    {
                        "seated_seconds": round(seated_seconds, 1),
                        "suggested_duration": 180,
                    },
                )
            )

        events.extend(self._handle_posture(observation, now))
        return events

    def _handle_absent(self, now: float) -> list[VisionEvent]:
        events: list[VisionEvent] = []
        if self._absent_since is None:
            self._absent_since = now
        absent_seconds = max(0.0, now - self._absent_since)
        if self._presence is not PresenceState.AWAY:
            if absent_seconds + 1e-9 >= self._config.away_after_seconds:
                previous = self._presence
                self._presence = PresenceState.AWAY
                self._posture = PostureState.UNKNOWN
                self._posture_candidate = None
                self._posture_candidate_since = None
                self._posture_good_since = None
                self._awaiting_correction = False
                events.append(
                    VisionEvent(
                        VisionEventType.PRESENCE_CHANGED,
                        int(now * 1000),
                        {"state": PresenceState.AWAY.value, "previous": previous.value},
                    )
                )
        elif (
            absent_seconds + 1e-9 >= self._config.natural_rest_seconds
            and not self._natural_rest_emitted
        ):
            self._natural_rest_emitted = True
            self._seated_since = None
            self._last_sedentary_cue = None
            events.append(
                VisionEvent(
                    VisionEventType.NATURAL_REST_DETECTED,
                    int(now * 1000),
                    {"away_seconds": round(absent_seconds, 1)},
                )
            )
        self._reset_blink()
        return events

    def _collect_calibration(
        self, observation: VisionObservation, now: float
    ) -> list[VisionEvent]:
        if self._calibration_started is None:
            self._calibration_started = now
            self._posture = PostureState.CALIBRATING

        required = (
            observation.nose_y is not None
            and observation.head_drop is not None
            and observation.head_roll_degrees is not None
            and observation.face_width_ratio is not None
        )
        if required:
            self._calibration_samples.append(
                {
                    "nose_y": float(observation.nose_y),
                    "head_drop": float(observation.head_drop),
                    "head_roll_degrees": float(observation.head_roll_degrees),
                    "face_width_ratio": float(observation.face_width_ratio),
                }
            )

        enough_samples = len(self._calibration_samples) >= max(
            1, self._config.calibration_samples
        )
        enough_time = (
            now - self._calibration_started >= self._config.calibration_max_seconds
        )
        if not enough_samples and not enough_time:
            return []
        if not self._calibration_samples:
            return []

        self._baseline = {
            key: float(median(sample[key] for sample in self._calibration_samples))
            for key in self._calibration_samples[0]
        }
        self._calibrated = True
        self._posture = PostureState.GOOD
        self._calibration_samples.clear()
        return [
            VisionEvent(
                VisionEventType.CALIBRATION_COMPLETE,
                observation.timestamp_ms,
                {"baseline": dict(self._baseline)},
            )
        ]

    def _handle_standing(
        self, candidate: bool, rise: float, timestamp_ms: int, now: float
    ) -> list[VisionEvent]:
        events: list[VisionEvent] = []
        if not self._standing:
            if candidate:
                if self._stand_candidate_since is None:
                    self._stand_candidate_since = now
                elif (
                    now - self._stand_candidate_since
                    >= self._config.standing_dwell_seconds
                ):
                    self._standing = True
                    self._seated_since = None
                    self._last_sedentary_cue = None
                    self._posture = PostureState.UNKNOWN
                    self._posture_candidate = None
                    self._posture_candidate_since = None
                    self._awaiting_correction = False
                    events.append(
                        VisionEvent(
                            VisionEventType.STANDING_DETECTED,
                            timestamp_ms,
                            {"rise": round(rise, 4)},
                        )
                    )
            else:
                self._stand_candidate_since = None
            return events

        # 已站起：头部回落到基线附近并持续一段时间，视为重新坐下。
        if rise <= self._config.standing_delta * 0.35:
            if self._sit_candidate_since is None:
                self._sit_candidate_since = now
            elif now - self._sit_candidate_since >= self._config.sitting_return_seconds:
                self._standing = False
                self._sit_candidate_since = None
                self._stand_candidate_since = None
                self._seated_since = now
                self._calibrated = False
                self._calibration_started = None
                self._calibration_samples.clear()
                self._baseline = {}
                self._posture = PostureState.CALIBRATING
                events.append(
                    VisionEvent(
                        VisionEventType.SITTING_DETECTED,
                        timestamp_ms,
                        {},
                    )
                )
        else:
            self._sit_candidate_since = None
        return events

    def _handle_posture(
        self, observation: VisionObservation, now: float
    ) -> list[VisionEvent]:
        if not self._calibrated or self._standing:
            return []
        events: list[VisionEvent] = []
        candidate = PostureState.GOOD
        scale_delta = 0.0
        drop_delta = 0.0
        tilt_delta = 0.0

        if observation.face_width_ratio is not None:
            baseline_width = self._baseline.get("face_width_ratio", 0.0)
            if baseline_width > 0.0:
                scale_delta = observation.face_width_ratio / baseline_width - 1.0
        if observation.head_drop is not None:
            drop_delta = observation.head_drop - self._baseline.get("head_drop", 0.0)
        if observation.head_roll_degrees is not None:
            tilt_delta = abs(
                normalize_angle(
                    observation.head_roll_degrees
                    - self._baseline.get("head_roll_degrees", 0.0)
                )
            )

        if (
            scale_delta > self._config.forward_scale_delta
            or drop_delta > self._config.forward_drop_delta
        ):
            candidate = PostureState.FORWARD
        elif tilt_delta > self._config.side_tilt_degrees:
            candidate = PostureState.SIDE_TILT

        if candidate is not self._posture_candidate:
            self._posture_candidate = candidate
            self._posture_candidate_since = now

        previous = self._posture
        self._posture = candidate
        if previous is not candidate:
            events.append(
                VisionEvent(
                    VisionEventType.POSTURE_CHANGED,
                    observation.timestamp_ms,
                    {"state": candidate.value, "previous": previous.value},
                )
            )

        if candidate is PostureState.GOOD:
            self._posture_good_since = self._posture_good_since or now
            if (
                self._awaiting_correction
                and now - self._posture_good_since >= self._config.posture_good_seconds
            ):
                self._awaiting_correction = False
                events.append(
                    VisionEvent(
                        VisionEventType.POSTURE_CORRECTED,
                        observation.timestamp_ms,
                        {},
                    )
                )
            return events

        self._posture_good_since = None
        candidate_seconds = (
            now - (self._posture_candidate_since or now)
        )
        cooled_down = (
            self._last_posture_cue is None
            or now - self._last_posture_cue >= self._config.posture_recue_seconds
        )
        if candidate_seconds >= self._config.posture_dwell_seconds and cooled_down:
            self._last_posture_cue = now
            self._awaiting_correction = True
            events.append(
                VisionEvent(
                    VisionEventType.POSTURE_CUE,
                    observation.timestamp_ms,
                    {
                        "kind": candidate.value,
                        "duration": round(candidate_seconds, 1),
                        "scale_delta": round(scale_delta, 4),
                        "drop_delta": round(drop_delta, 4),
                        "tilt_delta": round(tilt_delta, 2),
                    },
                )
            )
        return events

    def _handle_blink(
        self, observation: VisionObservation, now: float
    ) -> list[VisionEvent]:
        score = observation.blink_score
        if not observation.present or not observation.face_visible or score is None:
            self._reset_blink()
            return []

        if self._blink_closing_since is None:
            if score >= self._config.blink_close_threshold:
                self._blink_closing_since = now
                self._blink_peak = score
            return []

        self._blink_peak = max(self._blink_peak, score)
        duration = now - self._blink_closing_since
        if score <= self._config.blink_open_threshold:
            if (
                self._config.min_blink_seconds
                <= duration
                <= self._config.max_blink_seconds
            ):
                event = VisionEvent(
                    VisionEventType.BLINK_DETECTED,
                    observation.timestamp_ms,
                    {
                        "duration_ms": round(duration * 1000.0, 1),
                        "peak": round(self._blink_peak, 3),
                        "incomplete": self._blink_peak < 0.85,
                    },
                )
                self._reset_blink()
                return [event]
            self._reset_blink()
        elif duration > self._config.max_blink_seconds:
            self._reset_blink()
        return []

    def _reset_blink(self) -> None:
        self._blink_closing_since = None
        self._blink_peak = 0.0
