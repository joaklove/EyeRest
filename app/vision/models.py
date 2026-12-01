"""视觉监测核心的数据结构。

本模块只包含纯数据与枚举，不依赖 Qt、OpenCV 或 MediaPipe，便于在
后台线程、事件桥接层和测试之间复用。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class VisionStatus(str, Enum):
    """摄像头与视觉工作线程状态。"""

    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    PAUSED = "paused"
    ERROR = "error"
    UNAVAILABLE = "unavailable"


class PresenceState(str, Enum):
    """用户是否处于摄像头前的判定。"""

    UNKNOWN = "unknown"
    PRESENT = "present"
    AWAY = "away"


class PostureState(str, Enum):
    """坐姿判定状态。"""

    UNKNOWN = "unknown"
    CALIBRATING = "calibrating"
    GOOD = "good"
    FORWARD = "forward"
    SIDE_TILT = "side_tilt"


class VisionEventType(str, Enum):
    """视觉核心发布的事件类型。"""

    STATUS_CHANGED = "status_changed"
    PRESENCE_CHANGED = "presence_changed"
    NATURAL_REST_DETECTED = "natural_rest_detected"
    CALIBRATION_COMPLETE = "calibration_complete"
    BLINK_DETECTED = "blink_detected"
    POSTURE_CHANGED = "posture_changed"
    POSTURE_CUE = "posture_cue"
    POSTURE_CORRECTED = "posture_corrected"
    SEDENTARY_CUE = "sedentary_cue"
    STANDING_DETECTED = "standing_detected"
    SITTING_DETECTED = "sitting_detected"


@dataclass(slots=True)
class VisionObservation:
    """一帧图像提取出的归一化视觉特征。

    所有距离均已归一化，不包含原始图像、关键点坐标或任何可识别
    个人信息。时间戳使用单调时钟毫秒值。
    """

    timestamp_ms: int
    present: bool = False
    confidence: float = 0.0
    face_visible: bool = False
    body_visible: bool = False
    face_width_ratio: float | None = None
    eye_aspect_ratio: float | None = None
    blink_score: float | None = None
    head_x_offset: float | None = None
    head_drop: float | None = None
    head_roll_degrees: float | None = None
    nose_y: float | None = None
    shoulder_width: float | None = None
    brightness: float = 0.0
    inference_ms: float = 0.0


@dataclass(slots=True)
class VisionEvent:
    """视觉健康判定产生的事件。"""

    type: VisionEventType
    timestamp_ms: int
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class VisionWorkerStats:
    """视觉线程运行统计，供状态页与降级判断使用。"""

    frames_captured: int = 0
    frames_processed: int = 0
    frames_dropped: int = 0
    read_errors: int = 0
    inference_errors: int = 0
    average_inference_ms: float = 0.0
    last_error: str | None = None

    def snapshot(self) -> dict[str, Any]:
        """返回可序列化的统计快照。"""
        return {
            "frames_captured": self.frames_captured,
            "frames_processed": self.frames_processed,
            "frames_dropped": self.frames_dropped,
            "read_errors": self.read_errors,
            "inference_errors": self.inference_errors,
            "average_inference_ms": round(self.average_inference_ms, 2),
            "last_error": self.last_error,
        }
