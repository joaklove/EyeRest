"""Habit-aware reminder planning.

The advisor only reads EyeRest's local daily aggregate reports. It never sees
camera frames, landmarks or identifiers, and it does not persist a separate
user profile. When there is not enough reliable history it keeps the user's
manual thresholds instead of guessing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import fmean
from typing import Any, Callable

from app.utils.logger import get_logger
from app.vision.health import VisionHealthConfig

_log = get_logger(__name__)

_MIN_PRESENT_SECONDS = 600.0
_MIN_MONITORING_SECONDS = 900.0
_MIN_POSTURE_SECONDS = 120.0
_MIN_BLINK_SECONDS = 120.0
_MIN_SEATED_SECONDS = 300.0
_HISTORY_DAYS = 7


@dataclass(frozen=True, slots=True)
class SmartReminderPlan:
    """Effective thresholds plus a small, explainable reason list."""

    smart_enabled: bool
    learning: bool
    sample_days: int
    sedentary_interval_seconds: float
    sedentary_recue_seconds: float
    posture_dwell_seconds: float
    posture_recue_seconds: float
    blink_interval_seconds: float
    blink_close_threshold: float
    blink_open_threshold: float
    posture_sample_days: int = 0
    blink_sample_days: int = 0
    reason_codes: tuple[str, ...] = ()

    def health_config(self) -> VisionHealthConfig:
        """Build the immutable config consumed by the vision worker."""
        return VisionHealthConfig(
            sedentary_cue_seconds=self.sedentary_interval_seconds,
            sedentary_recue_seconds=self.sedentary_recue_seconds,
            posture_dwell_seconds=self.posture_dwell_seconds,
            posture_recue_seconds=self.posture_recue_seconds,
            blink_close_threshold=self.blink_close_threshold,
            blink_open_threshold=self.blink_open_threshold,
        )


_SENSITIVITY: dict[str, dict[str, float]] = {
    "gentle": {
        "sedentary": 1.08,
        "posture": 1.30,
        "blink": 1.20,
        "close": 0.66,
        "open": 0.30,
    },
    "standard": {
        "sedentary": 1.0,
        "posture": 1.0,
        "blink": 1.0,
        "close": 0.62,
        "open": 0.35,
    },
    "sensitive": {
        "sedentary": 0.92,
        "posture": 0.72,
        "blink": 0.78,
        "close": 0.58,
        "open": 0.38,
    },
}


def _clamp(value: float, minimum: float, maximum: float) -> float:
    return max(minimum, min(maximum, value))


def _number(value: Any, default: float = 0.0) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(number) or number < 0.0:
        return default
    return number


class HabitReminderAdvisor:
    """Turn recent local daily aggregates into conservative thresholds."""

    def __init__(
        self,
        history_provider: Callable[[int], list[dict[str, Any]]],
    ) -> None:
        self._history_provider = history_provider

    def build(self, settings: dict[str, Any]) -> SmartReminderPlan:
        base_sedentary = _clamp(
            _number(settings.get("sedentary_interval"), 2700.0),
            300.0,
            7200.0,
        )
        base_blink = _clamp(
            _number(settings.get("camera_blink_interval"), 15.0),
            5.0,
            60.0,
        )
        sensitivity_name = str(settings.get("camera_sensitivity", "standard"))
        sensitivity = _SENSITIVITY.get(sensitivity_name, _SENSITIVITY["standard"])
        smart_enabled = bool(settings.get("camera_smart_enabled", True))

        sedentary_factor = 1.0
        posture_factor = 1.0
        posture_recue_factor = 1.0
        blink_factor = 1.0
        reasons: list[str] = []
        sample_days = 0
        posture_sample_days = 0
        blink_sample_days = 0
        history_unavailable = False

        if smart_enabled:
            try:
                history = self._history_provider(_HISTORY_DAYS)
            except Exception:  # noqa: BLE001 - history failure must not stop reminders
                _log.exception("读取本地习惯历史失败，本次保持基础提醒时机")
                history = []
                history_unavailable = True
            valid_days = [
                report
                for report in history
                if isinstance(report, dict) and self._is_reliable_day(report)
            ]
            sample_days = len(valid_days)
            if valid_days:
                (
                    sedentary_factor,
                    posture_factor,
                    posture_recue_factor,
                    blink_factor,
                    posture_sample_days,
                    blink_sample_days,
                    reasons,
                ) = self._learn_factors(valid_days, base_sedentary)
            if history_unavailable:
                reasons.append("history_unavailable")

        sedentary_interval = _clamp(
            base_sedentary * sedentary_factor * sensitivity["sedentary"],
            300.0,
            7200.0,
        )
        sedentary_recue = _clamp(
            sedentary_interval / 3.0,
            300.0,
            1800.0,
        )
        posture_dwell = _clamp(
            6.0 * posture_factor * sensitivity["posture"],
            3.0,
            12.0,
        )
        posture_recue = _clamp(
            90.0 * posture_recue_factor * sensitivity["posture"],
            45.0,
            180.0,
        )
        blink_interval = _clamp(
            base_blink * blink_factor * sensitivity["blink"],
            5.0,
            60.0,
        )

        return SmartReminderPlan(
            smart_enabled=smart_enabled,
            learning=smart_enabled and sample_days == 0,
            sample_days=sample_days,
            sedentary_interval_seconds=round(sedentary_interval, 1),
            sedentary_recue_seconds=round(sedentary_recue, 1),
            posture_dwell_seconds=round(posture_dwell, 1),
            posture_recue_seconds=round(posture_recue, 1),
            blink_interval_seconds=round(blink_interval, 1),
            blink_close_threshold=float(sensitivity["close"]),
            blink_open_threshold=float(sensitivity["open"]),
            posture_sample_days=posture_sample_days,
            blink_sample_days=blink_sample_days,
            reason_codes=tuple(dict.fromkeys(reasons)),
        )

    @staticmethod
    def _is_reliable_day(report: dict[str, Any]) -> bool:
        metrics = report.get("metrics")
        if not isinstance(metrics, dict):
            return False
        return (
            _number(metrics.get("present_seconds")) >= _MIN_PRESENT_SECONDS
            and _number(metrics.get("monitoring_seconds")) >= _MIN_MONITORING_SECONDS
        )

    @staticmethod
    def _posture_seconds(metrics: dict[str, Any]) -> float:
        return (
            _number(metrics.get("posture_good_seconds"))
            + _number(metrics.get("posture_forward_seconds"))
            + _number(metrics.get("posture_side_tilt_seconds"))
        )

    @staticmethod
    def _learn_factors(
        reports: list[dict[str, Any]],
        base_sedentary: float,
    ) -> tuple[float, float, float, float, int, int, list[str]]:
        days = [
            (report.get("metrics", {}), report.get("analysis", {}))
            for report in reports
        ]
        reasons: list[str] = []

        sedentary_days = [
            day for day, _analysis in days if _number(day.get("seated_seconds")) >= _MIN_SEATED_SECONDS
        ]
        posture_days = [
            (day, analysis)
            for day, analysis in days
            if HabitReminderAdvisor._posture_seconds(day) >= _MIN_POSTURE_SECONDS
        ]
        blink_days = [
            (day, analysis)
            for day, analysis in days
            if _number(day.get("blink_tracking_seconds")) >= _MIN_BLINK_SECONDS
        ]

        sedentary_factor = 1.0
        if sedentary_days:
            longest_seated = fmean(
                _number(day.get("longest_seated_seconds")) for day in sedentary_days
            )
            standing = fmean(_number(day.get("standing_count")) for day in sedentary_days)
            if longest_seated >= base_sedentary * 0.85:
                sedentary_factor = 0.80
                reasons.append("sedentary_sooner")
            elif longest_seated >= base_sedentary * 0.60:
                sedentary_factor = 0.90
                reasons.append("sedentary_sooner")
            elif longest_seated <= base_sedentary * 0.40 and standing >= 2.0:
                sedentary_factor = 1.10
                reasons.append("sedentary_later")
        else:
            reasons.append("sedentary_learning")

        posture_factor = 1.0
        posture_recue_factor = 1.0
        if posture_days:
            posture_ratio = fmean(
                _number(analysis.get("posture_issue_ratio"))
                for _day, analysis in posture_days
            )
            if posture_ratio >= 0.35:
                posture_factor = 0.70
                posture_recue_factor = 0.65
                reasons.append("posture_sooner")
            elif posture_ratio >= 0.18:
                posture_factor = 0.85
                posture_recue_factor = 0.80
                reasons.append("posture_sooner")
            elif posture_ratio <= 0.05 and len(posture_days) >= 2:
                posture_factor = 1.15
                posture_recue_factor = 1.20
                reasons.append("posture_later")
        else:
            reasons.append("posture_learning")

        blink_factor = 1.0
        if blink_days:
            incomplete_ratio = fmean(
                _number(analysis.get("incomplete_blink_ratio"))
                for _day, analysis in blink_days
            )
            blink_rate = fmean(
                _number(analysis.get("blink_rate_per_minute"))
                for _day, analysis in blink_days
            )
            if incomplete_ratio >= 0.35 or blink_rate < 8.0:
                blink_factor = 0.70
                reasons.append("blink_sooner")
            elif incomplete_ratio >= 0.15 or blink_rate < 12.0:
                blink_factor = 0.85
                reasons.append("blink_sooner")
            elif incomplete_ratio <= 0.05 and blink_rate >= 12.0 and len(blink_days) >= 2:
                blink_factor = 1.15
                reasons.append("blink_later")
        else:
            reasons.append("blink_learning")

        if not reasons:
            reasons.append("steady_rhythm")
        return (
            sedentary_factor,
            posture_factor,
            posture_recue_factor,
            blink_factor,
            len(posture_days),
            len(blink_days),
            reasons,
        )
