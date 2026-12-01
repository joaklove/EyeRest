"""后台视觉工作线程。

线程只做摄像头读取、模型推理与事件判定，不接触 Qt UI。调用方应通过
信号桥接或队列把观察与事件投递到主线程。
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from typing import Any

from app.utils.logger import get_logger
from app.vision.analyzer import MediaPipeVisionAnalyzer
from app.vision.camera import OpenCVCameraService
from app.vision.health import VisionHealthConfig, VisionHealthService
from app.vision.models import (
    VisionEvent,
    VisionObservation,
    VisionStatus,
    VisionWorkerStats,
)

_log = get_logger(__name__)


class VisionWorker:
    """摄像头 + 推理 + 健康判定的后台生命周期。"""

    def __init__(
        self,
        camera: Any | None = None,
        analyzer: Any | None = None,
        health: VisionHealthService | None = None,
        health_config: VisionHealthConfig | None = None,
        on_observation: Callable[[VisionObservation], None] | None = None,
        on_event: Callable[[VisionEvent], None] | None = None,
        on_status: Callable[[VisionStatus], None] | None = None,
        target_fps: int = 10,
        on_frame: Callable[[Any], None] | None = None,
        preview_fps: float = 5.0,
    ) -> None:
        self._camera = camera if camera is not None else OpenCVCameraService()
        self._analyzer = analyzer if analyzer is not None else MediaPipeVisionAnalyzer()
        self._health = health or VisionHealthService(health_config)
        self._on_observation = on_observation
        self._on_event = on_event
        self._on_status = on_status
        self._on_frame = on_frame
        self._target_fps = max(1, int(target_fps))
        self._interval = 1.0 / self._target_fps
        self._preview_interval = 1.0 / max(1.0, min(30.0, float(preview_fps)))
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._generation = 0
        self._lock = threading.RLock()
        self._status = VisionStatus.STOPPED
        self._latest_observation: VisionObservation | None = None
        self._stats = VisionWorkerStats()

    @property
    def status(self) -> VisionStatus:
        with self._lock:
            return self._status

    @property
    def is_running(self) -> bool:
        return self.status is VisionStatus.RUNNING

    @property
    def latest_observation(self) -> VisionObservation | None:
        with self._lock:
            return self._latest_observation

    @property
    def is_alive(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def health(self) -> VisionHealthService:
        return self._health

    def stats_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._stats.snapshot()

    def set_callbacks(
        self,
        on_observation: Callable[[VisionObservation], None] | None = None,
        on_event: Callable[[VisionEvent], None] | None = None,
        on_status: Callable[[VisionStatus], None] | None = None,
        on_frame: Callable[[Any], None] | None = None,
    ) -> None:
        """更新回调；用于 Qt 信号桥接在组装完成后接线。"""
        with self._lock:
            self._on_observation = on_observation
            self._on_event = on_event
            self._on_status = on_status
            self._on_frame = on_frame

    def set_camera_index(self, index: int) -> None:
        """更换摄像头索引；仅在摄像头已释放后调用。"""
        with self._lock:
            self._camera.index = max(0, int(index))

    def update_health_config(self, config: VisionHealthConfig) -> None:
        """热更新久坐等判定阈值，不打断当前监测。"""
        self._health.update_config(config)

    def reset_error(self) -> None:
        """用户关闭开关或更换设备后，允许再次尝试启动。"""
        with self._lock:
            if self._status is not VisionStatus.ERROR:
                return
        self._set_status(VisionStatus.STOPPED)

    def start(self) -> bool:
        """启动后台线程；返回是否实际创建了新线程。"""
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return False
            self._stop_event.clear()
            self._health.reset()
            self._stats = VisionWorkerStats()
            self._latest_observation = None
            self._generation += 1
            generation = self._generation
            self._thread = threading.Thread(
                target=self._run,
                args=(generation,),
                name="EyeRestVision",
                daemon=True,
            )
            self._thread.start()
            return True

    def stop(self) -> None:
        """停止线程并释放摄像头；旧线程退出不会覆盖新会话状态。"""
        with self._lock:
            previous_status = self._status
            self._generation += 1
            generation = self._generation
        self._stop_event.set()
        camera = self._camera
        try:
            camera.release()
        except Exception:  # noqa: BLE001 - 释放失败不应影响退出
            _log.exception("释放摄像头失败")
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)
        with self._lock:
            if generation == self._generation and not (thread and thread.is_alive()):
                self._thread = None
        if generation == self._generation and previous_status is not VisionStatus.ERROR:
            self._set_status(VisionStatus.STOPPED)

    def pause(self) -> None:
        """暂停监测并释放摄像头。"""
        self.stop()
        self._set_status(VisionStatus.PAUSED)

    def resume(self) -> None:
        """从暂停状态恢复监测。"""
        self.start()

    def shutdown(self) -> None:
        """应用退出时停止线程并结束分析器生命周期。"""
        self.stop()
        try:
            self._analyzer.close()
        except Exception:  # noqa: BLE001 - 退出阶段不能抛异常
            _log.exception("结束视觉分析器失败")

    def _set_status(self, status: VisionStatus, generation: int | None = None) -> None:
        with self._lock:
            if generation is not None and generation != self._generation:
                return
            if self._status is status:
                return
            self._status = status
            callback = self._on_status
        _log.info("视觉监测状态: %s", status.value)
        if callback is not None:
            self._call(callback, status, "状态回调")

    def _run(self, generation: int) -> None:
        failed = False
        try:
            self._set_status(VisionStatus.STARTING, generation)
            self._camera.open()
            self._analyzer.load()
            if self._stop_event.is_set():
                return
            self._set_status(VisionStatus.RUNNING, generation)
            self._loop()
        except Exception as exc:  # noqa: BLE001 - 后台线程不能异常退出到 UI
            failed = True
            with self._lock:
                self._stats.last_error = str(exc)
            _log.exception("视觉监测失败，将回退到计时提醒: %s", exc)
        finally:
            try:
                self._camera.release()
            except Exception:  # noqa: BLE001
                _log.exception("视觉线程释放摄像头失败")
            self._set_status(
                VisionStatus.ERROR if failed else VisionStatus.STOPPED,
                generation,
            )

    def _loop(self) -> None:
        consecutive_read_errors = 0
        consecutive_inference_errors = 0
        last_processed = 0.0
        last_preview = 0.0
        while not self._stop_event.is_set():
            ok, frame = self._camera.read()
            if not ok or frame is None:
                consecutive_read_errors += 1
                with self._lock:
                    self._stats.read_errors += 1
                    self._stats.last_error = "摄像头连续读取失败"
                if consecutive_read_errors >= 3:
                    raise RuntimeError("摄像头连续 3 次读取失败")
                self._stop_event.wait(0.25)
                continue
            consecutive_read_errors = 0
            with self._lock:
                self._stats.frames_captured += 1

            now = time.monotonic()
            with self._lock:
                frame_callback = self._on_frame
            if frame_callback is not None and (
                not last_preview or now - last_preview >= self._preview_interval
            ):
                # 预览直接复用本次读取的帧；不另开摄像头，也不复制到磁盘。
                last_preview = now
                self._call(frame_callback, frame, "预览帧回调")

            if last_processed and now - last_processed < self._interval:
                with self._lock:
                    self._stats.frames_dropped += 1
                continue

            timestamp_ms = time.monotonic_ns() // 1_000_000
            try:
                observation = self._analyzer.analyze(frame, timestamp_ms)
                events = self._health.process(observation)
            except Exception as exc:  # noqa: BLE001 - 单帧失败不立即终止监测
                consecutive_inference_errors += 1
                with self._lock:
                    self._stats.inference_errors += 1
                    self._stats.last_error = str(exc)
                _log.exception("视觉推理失败: %s", exc)
                if consecutive_inference_errors >= 5:
                    raise RuntimeError("视觉推理连续 5 次失败") from exc
                continue
            consecutive_inference_errors = 0
            last_processed = now

            with self._lock:
                self._latest_observation = observation
                self._stats.frames_processed += 1
                previous_average = self._stats.average_inference_ms
                count = self._stats.frames_processed
                self._stats.average_inference_ms = (
                    previous_average
                    + (observation.inference_ms - previous_average) / count
                )
                observation_callback = self._on_observation
                event_callback = self._on_event
            if observation_callback is not None:
                self._call(observation_callback, observation, "观察回调")
            if event_callback is not None:
                for event in events:
                    self._call(event_callback, event, "事件回调")

    @staticmethod
    def _call(callback: Callable[[Any], None], value: Any, label: str) -> None:
        try:
            callback(value)
        except Exception:  # noqa: BLE001 - 回调失败不能拖垮视觉线程
            logging.getLogger(__name__).exception("视觉%s执行失败", label)
