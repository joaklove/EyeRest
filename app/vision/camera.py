"""摄像头生命周期与帧读取。

仅负责打开、读取和释放摄像头，不做图像分析，也不保存任何帧。
OpenCV 采用延迟导入，确保未启用视觉功能时不影响应用启动。
"""

from __future__ import annotations

import sys
import threading
from typing import Any

from app.utils.logger import get_logger

_log = get_logger(__name__)


class OpenCVCameraService:
    """基于 OpenCV 的摄像头帧源。"""

    _BLACK_FRAME_LIMIT = 3
    _RELEASE_TIMEOUT_SECONDS = 1.0

    def __init__(
        self,
        index: int = 0,
        width: int = 640,
        height: int = 480,
        fps: int = 15,
    ) -> None:
        self.index = max(0, int(index))
        self.width = max(160, int(width))
        self.height = max(120, int(height))
        self.fps = max(1, int(fps))
        self._capture: Any = None
        self._backend = "any"
        self._consecutive_black_frames = 0
        self._backend_fallback_attempted = False

    @property
    def is_open(self) -> bool:
        """摄像头是否已打开。"""
        return self._capture is not None and bool(self._capture.isOpened())

    @staticmethod
    def enumerate_devices(max_devices: int = 4) -> list[int]:
        """枚举可用摄像头索引。

        枚举会短暂打开设备；失败或没有摄像头时返回空列表。Windows
        优先使用 OpenCV 默认后端，失败后再尝试 DirectShow。
        """
        try:
            import cv2
        except ImportError:
            return []

        backends = [cv2.CAP_ANY, cv2.CAP_DSHOW] if sys.platform == "win32" else [cv2.CAP_ANY]
        found: list[int] = []
        for index in range(max(1, int(max_devices))):
            opened = False
            for backend in backends:
                capture = cv2.VideoCapture(index, backend)
                try:
                    if capture.isOpened():
                        found.append(index)
                        opened = True
                        break
                finally:
                    OpenCVCameraService._release_capture_object(capture)
            if opened:
                continue
        return found

    def open(self) -> None:
        """打开摄像头；已经打开时不做任何操作。"""
        if self.is_open:
            return
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("未安装 OpenCV，无法启用摄像头监测") from exc

        backends = [cv2.CAP_ANY, cv2.CAP_DSHOW] if sys.platform == "win32" else [cv2.CAP_ANY]
        errors: list[str] = []
        for backend in backends:
            capture = cv2.VideoCapture(self.index, backend)
            if not capture.isOpened():
                self._release_capture_object(capture)
                errors.append(f"backend={backend}")
                continue
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
            capture.set(cv2.CAP_PROP_FPS, self.fps)
            capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self._capture = capture
            self._backend = "dshow" if backend == cv2.CAP_DSHOW else "default"
            self._consecutive_black_frames = 0
            self._backend_fallback_attempted = False
            return
        raise RuntimeError(
            f"无法打开摄像头 {self.index}（尝试过 {', '.join(errors)}）；"
            "请检查设备连接和 Windows 相机权限"
        )

    def read(self) -> tuple[bool, Any | None]:
        """读取一帧 BGR 图像。"""
        if self._capture is None:
            return False, None
        try:
            ok, frame = self._capture.read()
        except Exception:  # noqa: BLE001 - 由工作线程统一处理并降级
            return False, None
        if not ok or frame is None:
            return False, None
        if self._is_black_frame(frame):
            self._consecutive_black_frames += 1
            if (
                self._backend == "dshow"
                and not self._backend_fallback_attempted
                and self._consecutive_black_frames >= self._BLACK_FRAME_LIMIT
            ):
                self._backend_fallback_attempted = True
                self._switch_to_default_backend()
                return self.read()
        else:
            self._consecutive_black_frames = 0
        return True, frame

    @staticmethod
    def _is_black_frame(frame: Any) -> bool:
        """识别持续全黑帧；普通暗光画面不触发后端回退。"""
        try:
            return bool(
                getattr(frame, "size", 0)
                and int(frame.max()) <= 8
                and float(frame.std()) <= 1.0
            )
        except Exception:  # noqa: BLE001 - 无法统计时按正常帧处理
            return False

    def _switch_to_default_backend(self) -> None:
        """DirectShow 返回全黑帧时改走 OpenCV 默认后端。"""
        try:
            import cv2
        except ImportError as exc:
            raise RuntimeError("未安装 OpenCV，无法切换摄像头后端") from exc

        self._release_capture()
        capture = cv2.VideoCapture(self.index, cv2.CAP_ANY)
        if not capture.isOpened():
            self._release_capture_object(capture)
            raise RuntimeError(
                "DirectShow 连续返回全黑画面，且默认摄像头后端也无法打开；"
                "请检查摄像头是否被遮挡或程序占用"
            )
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        capture.set(cv2.CAP_PROP_FPS, self.fps)
        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        self._capture = capture
        self._backend = "default"
        self._consecutive_black_frames = 0
        _log.warning("DirectShow 连续返回全黑画面，已切换到默认摄像头后端")

    @classmethod
    def _release_capture_object(cls, capture: Any) -> None:
        """限时释放设备，避免驱动卡住时阻塞 Qt 主线程。"""

        def release() -> None:
            try:
                capture.release()
            except Exception:  # noqa: BLE001 - 释放失败不应影响退出
                _log.exception("释放摄像头失败")

        thread = threading.Thread(target=release, name="EyeRestCameraRelease", daemon=True)
        thread.start()
        thread.join(timeout=cls._RELEASE_TIMEOUT_SECONDS)
        if thread.is_alive():
            _log.warning("摄像头释放超时，已交由后台线程继续处理")

    def _release_capture(self) -> None:
        capture = self._capture
        self._capture = None
        if capture is not None:
            self._release_capture_object(capture)

    def release(self) -> None:
        """释放摄像头设备。"""
        self._release_capture()
        self._backend = "any"
        self._consecutive_black_frames = 0
        self._backend_fallback_attempted = False

    def __enter__(self) -> OpenCVCameraService:
        self.open()
        return self

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        self.release()
