"""Local daily habit analysis.

Only normalized vision events and coarse state samples enter this service.
The persisted report contains aggregate counters and durations for one local
calendar day; images, video, landmarks and observations are never stored.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from copy import deepcopy
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from app.config import defaults
from app.utils.logger import get_logger
from app.utils.system import get_app_data_dir
from app.vision.models import VisionEvent, VisionEventType, VisionStatus

logger = get_logger(__name__)

_SAVE_INTERVAL_SECONDS = 5.0
_MAX_SAMPLE_GAP_SECONDS = 2.0
_SCHEMA_VERSION = 1

_METRIC_DEFAULTS: dict[str, int | float] = {
    "monitoring_seconds": 0.0,
    "present_seconds": 0.0,
    "away_seconds": 0.0,
    "presence_unknown_seconds": 0.0,
    "face_visible_seconds": 0.0,
    "blink_tracking_seconds": 0.0,
    "posture_good_seconds": 0.0,
    "posture_forward_seconds": 0.0,
    "posture_side_tilt_seconds": 0.0,
    "posture_unknown_seconds": 0.0,
    "seated_seconds": 0.0,
    "standing_seconds": 0.0,
    "longest_seated_seconds": 0.0,
    "blink_count": 0,
    "incomplete_blink_count": 0,
    "posture_cue_count": 0,
    "posture_corrected_count": 0,
    "posture_forward_episodes": 0,
    "posture_side_tilt_episodes": 0,
    "sedentary_cue_count": 0,
    "standing_count": 0,
    "sitting_count": 0,
    "natural_rest_count": 0,
    "calibration_count": 0,
    "monitoring_session_count": 0,
    "vision_error_count": 0,
}

_COUNT_METRICS = {
    "blink_count",
    "incomplete_blink_count",
    "posture_cue_count",
    "posture_corrected_count",
    "posture_forward_episodes",
    "posture_side_tilt_episodes",
    "sedentary_cue_count",
    "standing_count",
    "sitting_count",
    "natural_rest_count",
    "calibration_count",
    "monitoring_session_count",
    "vision_error_count",
}


def _empty_report(day: date) -> dict[str, Any]:
    return {
        "schema_version": _SCHEMA_VERSION,
        "date": day.isoformat(),
        "updated_at": "",
        "privacy": {
            "video_recorded": False,
            "raw_landmarks_saved": False,
            "images_saved": False,
        },
        "metrics": dict(_METRIC_DEFAULTS),
        "analysis": {},
    }


def _normalize_report(raw: Any, day: date) -> dict[str, Any]:
    report = _empty_report(day)
    if not isinstance(raw, dict):
        return report

    metrics = raw.get("metrics")
    if isinstance(metrics, dict):
        for key, default in _METRIC_DEFAULTS.items():
            value = metrics.get(key, default)
            try:
                number = float(value)
            except (TypeError, ValueError):
                number = float(default)
            if not number >= 0.0 or number == float("inf"):
                number = float(default)
            report["metrics"][key] = int(number) if key in _COUNT_METRICS else number

    privacy = raw.get("privacy")
    if isinstance(privacy, dict):
        # These are factual guarantees of this storage format, not user values.
        report["privacy"] = {
            "video_recorded": False,
            "raw_landmarks_saved": False,
            "images_saved": False,
        }
    return report


def _validated_day(value: str) -> date:
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError(f"Invalid habit report date: {value!r}")
    return parsed


class HabitService:
    """Aggregate and persist local daily habit reports."""

    def __init__(
        self,
        directory: str | Path | None = None,
        *,
        clock: Callable[[], float] = time.monotonic,
        today_provider: Callable[[], date] = date.today,
    ) -> None:
        self._directory = (
            Path(directory)
            if directory is not None
            else get_app_data_dir() / defaults.HABITS_DIRNAME
        )
        self._clock = clock
        self._today_provider = today_provider
        self._lock = threading.RLock()
        self._day = self._today_provider()
        self._sedentary_threshold_seconds = float(defaults.CAMERA_SEDENTARY_INTERVAL)
        self._report = self._load_day(self._day)
        self._last_tick: float | None = None
        self._last_save = self._clock()
        self._dirty = False
        self._last_status: VisionStatus | None = None

    @property
    def directory(self) -> Path:
        return self._directory

    def today(self) -> dict[str, Any]:
        with self._lock:
            self._ensure_day()
            return deepcopy(self._report)

    def get_day(self, day: str) -> dict[str, Any]:
        parsed = _validated_day(day)
        with self._lock:
            self._ensure_day()
            if parsed == self._day:
                return deepcopy(self._report)
            return deepcopy(self._load_day(parsed))

    def history(self, days: int = 7) -> list[dict[str, Any]]:
        count = max(1, min(90, int(days)))
        with self._lock:
            self._ensure_day()
            end = self._day
            return [
                self.today() if offset == 0 else self.get_day((end - timedelta(days=offset)).isoformat())
                for offset in range(count)
            ]

    def set_sedentary_threshold_seconds(self, seconds: float) -> None:
        threshold = max(60.0, float(seconds))
        with self._lock:
            if threshold == self._sedentary_threshold_seconds:
                return
            self._sedentary_threshold_seconds = threshold
            self._dirty = True

    def record_event(self, event: VisionEvent) -> None:
        with self._lock:
            self._ensure_day()
            metrics = self._report["metrics"]
            event_type = event.type
            if event_type is VisionEventType.BLINK_DETECTED:
                metrics["blink_count"] += 1
                if bool(event.data.get("incomplete", False)):
                    metrics["incomplete_blink_count"] += 1
            elif event_type is VisionEventType.POSTURE_CUE:
                metrics["posture_cue_count"] += 1
            elif event_type is VisionEventType.POSTURE_CORRECTED:
                metrics["posture_corrected_count"] += 1
            elif event_type is VisionEventType.SEDENTARY_CUE:
                metrics["sedentary_cue_count"] += 1
            elif event_type is VisionEventType.STANDING_DETECTED:
                metrics["standing_count"] += 1
            elif event_type is VisionEventType.SITTING_DETECTED:
                metrics["sitting_count"] += 1
            elif event_type is VisionEventType.NATURAL_REST_DETECTED:
                metrics["natural_rest_count"] += 1
            elif event_type is VisionEventType.CALIBRATION_COMPLETE:
                metrics["calibration_count"] += 1
            elif event_type is VisionEventType.POSTURE_CHANGED:
                posture = event.data.get("state")
                if posture == "forward":
                    metrics["posture_forward_episodes"] += 1
                elif posture == "side_tilt":
                    metrics["posture_side_tilt_episodes"] += 1
            self._dirty = True

    def record_status(self, status: VisionStatus | str) -> None:
        try:
            normalized = status if isinstance(status, VisionStatus) else VisionStatus(status)
        except ValueError:
            return
        with self._lock:
            if normalized is self._last_status:
                return
            previous = self._last_status
            self._last_status = normalized
            if normalized is VisionStatus.ERROR:
                self._report["metrics"]["vision_error_count"] += 1
            elif normalized is VisionStatus.RUNNING and previous is not VisionStatus.RUNNING:
                self._report["metrics"]["monitoring_session_count"] += 1
            self._dirty = True

    def tick(self, snapshot: dict[str, Any] | None) -> None:
        """Accumulate one coarse monitoring sample.

        ``snapshot`` comes from ``VisionHealthService.snapshot()``. Passing
        ``None`` resets the sampling baseline so paused/off-camera time is not
        counted when monitoring resumes.
        """

        with self._lock:
            self._ensure_day()
            now = self._clock()
            if self._last_tick is None:
                self._last_tick = now
                return

            delta = now - self._last_tick
            self._last_tick = now
            if snapshot is None or delta <= 0.0:
                return
            delta = min(delta, _MAX_SAMPLE_GAP_SECONDS)

            metrics = self._report["metrics"]
            metrics["monitoring_seconds"] += delta

            presence = str(snapshot.get("presence", "unknown"))
            if presence == "present":
                metrics["present_seconds"] += delta
            elif presence == "away":
                metrics["away_seconds"] += delta
            else:
                metrics["presence_unknown_seconds"] += delta

            # Only coarse durations leave the vision layer; no observations
            # or identity-bearing data are retained in the daily report.
            if bool(snapshot.get("face_visible", False)):
                metrics["face_visible_seconds"] += delta
            if bool(snapshot.get("blink_trackable", False)):
                metrics["blink_tracking_seconds"] += delta

            posture = str(snapshot.get("posture", "unknown"))
            posture_key = {
                "good": "posture_good_seconds",
                "forward": "posture_forward_seconds",
                "side_tilt": "posture_side_tilt_seconds",
            }.get(posture)
            if posture_key is not None:
                metrics[posture_key] += delta
            else:
                metrics["posture_unknown_seconds"] += delta

            if presence == "present":
                if bool(snapshot.get("standing", False)):
                    metrics["standing_seconds"] += delta
                else:
                    metrics["seated_seconds"] += delta

            try:
                seated_seconds = max(0.0, float(snapshot.get("seated_seconds", 0.0) or 0.0))
            except (TypeError, ValueError):
                seated_seconds = 0.0
            metrics["longest_seated_seconds"] = max(
                float(metrics["longest_seated_seconds"]), seated_seconds
            )
            self._dirty = True
            self._save_if_due(now)

    def flush(self) -> None:
        with self._lock:
            self._save(force=True)

    def _ensure_day(self) -> None:
        current = self._today_provider()
        if current == self._day:
            return
        self._save(force=True)
        self._day = current
        self._report = self._load_day(current)
        self._last_tick = None
        self._last_status = None
        self._dirty = False

    def _path_for(self, day: date) -> Path:
        return self._directory / f"{day.isoformat()}.json"

    def _load_day(self, day: date) -> dict[str, Any]:
        path = self._path_for(day)
        try:
            with path.open("r", encoding="utf-8") as handle:
                report = _normalize_report(json.load(handle), day)
        except FileNotFoundError:
            report = _empty_report(day)
        except (OSError, ValueError, TypeError) as exc:
            logger.warning("Could not load habit report %s: %s", path, exc)
            report = _empty_report(day)
        return self._with_analysis(report)

    def _save_if_due(self, now: float) -> None:
        if self._dirty and now - self._last_save >= _SAVE_INTERVAL_SECONDS:
            self._save(force=True)

    def _save(self, *, force: bool) -> None:
        if not force and not self._dirty:
            return
        if not self._dirty:
            return

        report = self._with_analysis(self._report)
        report["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
        self._directory.mkdir(parents=True, exist_ok=True)
        path = self._path_for(self._day)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f".{self._day.isoformat()}-", suffix=".tmp", dir=str(self._directory)
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(report, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        finally:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)

        self._report = report
        self._dirty = False
        self._last_save = self._clock()

    def _with_analysis(self, report: dict[str, Any]) -> dict[str, Any]:
        metrics = report["metrics"]
        for key, value in _METRIC_DEFAULTS.items():
            metrics.setdefault(key, value)
        monitoring = max(0.0, float(metrics["monitoring_seconds"]))
        present = max(0.0, float(metrics["present_seconds"]))
        posture_observed = (
            float(metrics["posture_good_seconds"])
            + float(metrics["posture_forward_seconds"])
            + float(metrics["posture_side_tilt_seconds"])
        )
        blinks = int(metrics["blink_count"])
        incomplete = int(metrics["incomplete_blink_count"])
        blink_observation_seconds = float(metrics["blink_tracking_seconds"]) or present
        forward = float(metrics["posture_forward_seconds"])
        side_tilt = float(metrics["posture_side_tilt_seconds"])
        longest_seated = float(metrics["longest_seated_seconds"])

        insights: list[dict[str, Any]] = []
        if present < 60.0:
            insights.append({"code": "insufficient_data"})
        else:
            if incomplete > 0:
                insights.append({"code": "incomplete_blinks", "count": incomplete})
            if forward >= 30.0:
                insights.append({"code": "forward_posture", "minutes": round(forward / 60.0, 1)})
            if side_tilt >= 30.0:
                insights.append({"code": "side_tilt", "minutes": round(side_tilt / 60.0, 1)})
            if longest_seated >= self._sedentary_threshold_seconds:
                insights.append(
                    {
                        "code": "long_sitting",
                        "minutes": round(longest_seated / 60.0, 1),
                    }
                )
            if int(metrics["standing_count"]) > 0:
                insights.append({"code": "standing_good", "count": int(metrics["standing_count"])})
            if int(metrics["natural_rest_count"]) > 0:
                insights.append(
                    {"code": "natural_rest_good", "count": int(metrics["natural_rest_count"])}
                )
            if int(metrics["vision_error_count"]) > 0:
                insights.append(
                    {"code": "camera_fallback", "count": int(metrics["vision_error_count"])}
                )
            if not insights:
                insights.append({"code": "steady_rhythm"})

        report["analysis"] = {
            "blink_rate_per_minute": (
                round(blinks * 60.0 / blink_observation_seconds, 1)
                if blink_observation_seconds > 0.0
                else 0.0
            ),
            "presence_rate": round(present / monitoring, 3) if monitoring > 0.0 else 0.0,
            "posture_issue_ratio": round(
                (forward + side_tilt) / posture_observed, 3
            )
            if posture_observed > 0.0
            else 0.0,
            "incomplete_blink_ratio": round(incomplete / blinks, 3) if blinks > 0 else 0.0,
            "longest_seated_minutes": round(longest_seated / 60.0, 1),
            "insights": insights[:7],
        }
        return report
