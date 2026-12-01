"""MediaPipe 人脸与姿态分析器。"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from app.utils.logger import get_logger
from app.utils.system import get_resource_path
from app.vision.features import (
    average_eye_aspect_ratio,
    blendshape_score,
    brightness_mean,
    face_width_ratio,
    pose_features,
)
from app.vision.models import VisionObservation

_log = get_logger(__name__)


class MediaPipeVisionAnalyzer:
    """在后台线程中运行 FaceLandmarker 与 PoseLandmarker。"""

    def __init__(
        self,
        face_model_path: Path | str | None = None,
        pose_model_path: Path | str | None = None,
        max_width: int = 480,
    ) -> None:
        self._face_model_path = Path(
            face_model_path
            if face_model_path is not None
            else get_resource_path("app/assets/models/face_landmarker.task")
        )
        self._pose_model_path = Path(
            pose_model_path
            if pose_model_path is not None
            else get_resource_path("app/assets/models/pose_landmarker_lite.task")
        )
        self._max_width = max(160, int(max_width))
        self._face_landmarker: Any = None
        self._pose_landmarker: Any = None
        self._mp: Any = None
        self._vision: Any = None
        self._base_options: Any = None
        self._last_timestamp_ms = -1

    def _ensure_loaded(self) -> None:
        if self._face_landmarker is not None and self._pose_landmarker is not None:
            return
        if not self._face_model_path.exists():
            raise RuntimeError(f"人脸模型不存在: {self._face_model_path}")
        if not self._pose_model_path.exists():
            raise RuntimeError(f"姿态模型不存在: {self._pose_model_path}")

        try:
            import mediapipe as mp
            from mediapipe.tasks.python import vision
            from mediapipe.tasks.python.core import base_options
        except ImportError as exc:
            raise RuntimeError("未安装 MediaPipe，无法启用摄像头监测") from exc

        self._mp = mp
        self._vision = vision
        self._base_options = base_options
        self._face_landmarker = vision.FaceLandmarker.create_from_options(
            vision.FaceLandmarkerOptions(
                base_options=base_options.BaseOptions(
                    model_asset_path=str(self._face_model_path)
                ),
                running_mode=vision.RunningMode.VIDEO,
                num_faces=1,
                min_face_detection_confidence=0.5,
                min_face_presence_confidence=0.5,
                min_tracking_confidence=0.5,
                output_face_blendshapes=True,
                output_facial_transformation_matrixes=False,
            )
        )
        self._pose_landmarker = vision.PoseLandmarker.create_from_options(
            vision.PoseLandmarkerOptions(
                base_options=base_options.BaseOptions(
                    model_asset_path=str(self._pose_model_path)
                ),
                running_mode=vision.RunningMode.VIDEO,
                num_poses=1,
                min_pose_detection_confidence=0.5,
                min_pose_presence_confidence=0.5,
                min_tracking_confidence=0.5,
                output_segmentation_masks=False,
            )
        )
        _log.info("MediaPipe 视觉模型已加载")

    def load(self) -> None:
        """预加载模型，便于工作线程在进入 RUNNING 前确认依赖可用。"""
        self._ensure_loaded()

    def analyze(self, frame_bgr: Any, timestamp_ms: int) -> VisionObservation:
        """分析一帧 BGR 图像，返回归一化特征。"""
        started = time.perf_counter()
        self._ensure_loaded()
        import cv2

        height, width = frame_bgr.shape[:2]
        if width > self._max_width:
            scale = self._max_width / float(width)
            frame_bgr = cv2.resize(
                frame_bgr,
                (self._max_width, max(1, int(height * scale))),
                interpolation=cv2.INTER_AREA,
            )

        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        timestamp = max(int(timestamp_ms), self._last_timestamp_ms + 1)
        self._last_timestamp_ms = timestamp

        face_result = self._face_landmarker.detect_for_video(image, timestamp)
        pose_result = self._pose_landmarker.detect_for_video(image, timestamp)

        face_landmarks = (
            face_result.face_landmarks[0] if face_result.face_landmarks else []
        )
        pose_landmarks = (
            pose_result.pose_landmarks[0] if pose_result.pose_landmarks else []
        )
        blendshapes = (
            face_result.face_blendshapes[0] if face_result.face_blendshapes else []
        )
        features = pose_features(pose_landmarks)
        face_visible = bool(face_landmarks)
        body_visible = bool(features)
        present = face_visible or body_visible
        confidence = 0.92 if face_visible else (0.72 if body_visible else 0.0)

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        return VisionObservation(
            timestamp_ms=timestamp,
            present=present,
            confidence=confidence,
            face_visible=face_visible,
            body_visible=body_visible,
            face_width_ratio=face_width_ratio(face_landmarks) if face_visible else None,
            eye_aspect_ratio=(
                average_eye_aspect_ratio(face_landmarks) if face_visible else None
            ),
            blink_score=(
                blendshape_score(
                    blendshapes, ("eyeBlinkLeft", "eyeBlinkRight")
                )
                if face_visible
                else None
            ),
            head_x_offset=features.get("head_x_offset"),
            head_drop=features.get("head_drop"),
            head_roll_degrees=features.get("head_roll_degrees"),
            nose_y=features.get("nose_y"),
            shoulder_width=features.get("shoulder_width"),
            brightness=brightness_mean(frame_bgr),
            inference_ms=elapsed_ms,
        )

    def close(self) -> None:
        """结束分析器生命周期。

        MediaPipe 1.2.3 在当前 Windows/Python 组合下，原生
        ``FaceLandmarker.close()`` 与 ``PoseLandmarker.close()`` 各会阻塞
       约 42 秒。这里不在 UI 进程内同步关闭原生模型，而是禁用对象的
        析构关闭并让操作系统在进程退出时回收资源；运行期间模型由
        ``VisionWorker`` 复用，暂停时只释放摄像头。
        """
        for name in ("_face_landmarker", "_pose_landmarker"):
            landmarker = getattr(self, name)
            if landmarker is None:
                continue
            try:
                # MediaPipe 的 __del__ 会调用 self.close()。置为 no-op，
                # 避免解释器退出或对象回收时再次触发 42 秒原生关闭。
                setattr(landmarker, "close", lambda: None)
            except Exception:  # noqa: BLE001 - 退出阶段尽力避免阻塞
                _log.exception("禁用 MediaPipe 析构关闭失败: %s", name)
            setattr(self, name, None)
        self._last_timestamp_ms = -1

    def __enter__(self) -> MediaPipeVisionAnalyzer:
        self._ensure_loaded()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.close()
