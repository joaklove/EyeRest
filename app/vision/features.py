"""从 MediaPipe 关键点提取纯视觉特征。

这里的函数只接收普通对象与数值，不直接依赖 MediaPipe，便于单元测试。
所有输出均为归一化比例或角度，不会保留关键点本身。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Protocol


class Landmark(Protocol):
    """MediaPipe NormalizedLandmark 的最小协议。"""

    x: float
    y: float
    visibility: float


def _visible(point: Any, minimum: float = 0.35) -> bool:
    return float(getattr(point, "visibility", 1.0)) >= minimum


def _distance(a: Any, b: Any) -> float:
    return math.hypot(float(a.x) - float(b.x), float(a.y) - float(b.y))


def eye_aspect_ratio(landmarks: Sequence[Any], indices: Sequence[int]) -> float | None:
    """计算单眼 EAR（眼睛张开程度）。

    Args:
        landmarks: MediaPipe 人脸关键点序列。
        indices: ``[外眼角, 内眼角, 上眼睑, 下眼睑]``。
    """
    if len(indices) != 4:
        return None
    try:
        outer, inner, upper, lower = (landmarks[index] for index in indices)
        horizontal = max(1e-6, _distance(outer, inner))
        vertical = _distance(upper, lower)
        return vertical / horizontal
    except (IndexError, TypeError, ValueError):
        return None


def average_eye_aspect_ratio(landmarks: Sequence[Any]) -> float | None:
    """计算双眼平均 EAR。"""
    left = eye_aspect_ratio(landmarks, (33, 133, 159, 145))
    right = eye_aspect_ratio(landmarks, (362, 263, 386, 374))
    values = [value for value in (left, right) if value is not None]
    if not values:
        return None
    return sum(values) / len(values)


def face_width_ratio(landmarks: Sequence[Any]) -> float | None:
    """计算人脸包围盒宽度占图像宽度的比例。"""
    if not landmarks:
        return None
    xs = [float(point.x) for point in landmarks]
    return max(0.0, max(xs) - min(xs))


def blendshape_score(
    categories: Sequence[Any], names: Sequence[str]
) -> float | None:
    """读取指定 blendshape 类别的平均得分。"""
    if not categories:
        return None
    wanted = set(names)
    scores = [
        float(category.score)
        for category in categories
        if getattr(category, "category_name", "") in wanted
    ]
    if not scores:
        return None
    return max(0.0, min(1.0, sum(scores) / len(scores)))


def normalize_angle(degrees: float) -> float:
    """把角度归一化到 ``[-180, 180]``。"""
    return (degrees + 180.0) % 360.0 - 180.0


def pose_features(landmarks: Sequence[Any]) -> dict[str, float | bool]:
    """从姿态关键点提取头部偏移、低头与肩宽特征。

    仅使用鼻尖与双肩，避免下半身不在画面内时误判。返回空字典表示
    当前帧没有足够可信的上半身信息。
    """
    if len(landmarks) <= 12:
        return {}
    nose = landmarks[0]
    left_shoulder = landmarks[11]
    right_shoulder = landmarks[12]
    if not all(_visible(point, 0.45) for point in (nose, left_shoulder, right_shoulder)):
        return {}

    shoulder_width = _distance(left_shoulder, right_shoulder)
    if shoulder_width < 0.025:
        return {}

    center_x = (float(left_shoulder.x) + float(right_shoulder.x)) / 2.0
    center_y = (float(left_shoulder.y) + float(right_shoulder.y)) / 2.0
    result: dict[str, float | bool] = {
        "body_visible": True,
        "head_x_offset": (float(nose.x) - center_x) / shoulder_width,
        "head_drop": (float(nose.y) - center_y) / shoulder_width,
        "nose_y": float(nose.y),
        "shoulder_width": shoulder_width,
    }

    left_ear = landmarks[7]
    right_ear = landmarks[8]
    if _visible(left_ear) and _visible(right_ear):
        dx = float(right_ear.x) - float(left_ear.x)
        dy = float(right_ear.y) - float(left_ear.y)
        if math.hypot(dx, dy) > 0.01:
            result["head_roll_degrees"] = math.degrees(math.atan2(dy, dx))
    return result


def brightness_mean(frame: Any) -> float:
    """计算图像平均亮度（0~1）。

    ``frame`` 为 BGR NumPy 数组；OpenCV 在函数内部延迟导入，避免核心
    模块在无摄像头环境下也需要加载视觉依赖。
    """
    try:
        import cv2

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return float(gray.mean()) / 255.0
    except Exception:  # noqa: BLE001 - 亮度只是质量指标，失败不影响主流程
        return 0.0
