"""Qt 主线程与后台视觉线程之间的安全桥接。

工作线程只发射信号，所有提醒、统计和 UI 更新均在 Qt 主线程执行。
摄像头默认关闭；暂停、锁屏、睡眠和位置编辑时释放设备。
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from app.vision.health import VisionHealthConfig
from app.vision.models import VisionEvent, VisionObservation, VisionStatus
from app.vision.smart_reminders import HabitReminderAdvisor, SmartReminderPlan
from app.vision.worker import VisionWorker
from app.utils.logger import get_logger

_log = get_logger(__name__)


class VisionController(QObject):
    """管理视觉线程、设置、智能计划与计时提醒降级。"""

    event_received = Signal(object)
    status_changed = Signal(object)
    error_changed = Signal(str)
    frame_received = Signal(object)
    plan_changed = Signal(object)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        advisor: HabitReminderAdvisor | None = None,
    ) -> None:
        super().__init__(parent)
        self._advisor = advisor or HabitReminderAdvisor(lambda _days: [])
        self._worker = VisionWorker(
            on_event=self.event_received.emit,
            on_status=self._forward_status,
            on_frame=self.frame_received.emit,
        )
        self._enabled = False
        self._suspended = False
        self._camera_index = 0
        self._status = VisionStatus.STOPPED
        self._settings: dict[str, Any] = {}
        self._plan = self._advisor.build({})
        self._worker.update_health_config(self._plan.health_config())
        self._plan_refresh_ticks = 0
        self.status_changed.connect(self._on_status)
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._refresh)
        self._timer.start()

    @property
    def status(self) -> VisionStatus:
        return self._status

    @property
    def is_monitoring(self) -> bool:
        return self._status is VisionStatus.RUNNING

    @property
    def error_message(self) -> str:
        return str(self._worker.stats_snapshot().get("last_error") or "")

    @property
    def health_snapshot(self) -> dict[str, Any]:
        """Return normalized coarse state for local aggregate statistics."""
        return self._worker.health.snapshot()

    @property
    def reminder_plan(self) -> SmartReminderPlan:
        return self._plan

    @property
    def recognition_available(self) -> bool:
        """Whether posture/sedentary detection currently has a usable face."""
        if not self.is_monitoring:
            return False
        snapshot = self.health_snapshot
        return bool(snapshot.get("face_visible", False))

    @property
    def blink_tracking_available(self) -> bool:
        """Whether a no-blink timer can safely use visual observations."""
        if not self.is_monitoring:
            return False
        snapshot = self.health_snapshot
        return bool(snapshot.get("blink_trackable", False))

    def apply_settings(self, settings: dict[str, Any], *, suspended: bool = False) -> None:
        """应用设置；配置热更新，设备和总开关变化才重启线程。"""
        self._settings = dict(settings)
        enabled = bool(settings.get("camera_enabled", False))
        was_enabled = self._enabled
        camera_index = max(0, int(settings.get("camera_index", 0) or 0))
        camera_changed = camera_index != self._camera_index
        if camera_changed:
            if self._status in (VisionStatus.RUNNING, VisionStatus.STARTING):
                self._worker.stop()
            self._worker.set_camera_index(camera_index)
            self._worker.reset_error()
            self._camera_index = camera_index

        self._enabled = enabled
        self._suspended = bool(suspended)
        self._rebuild_plan()
        should_run = enabled and not self._suspended
        if should_run:
            if self._status is VisionStatus.ERROR and not was_enabled:
                self._worker.reset_error()
            self._try_start()
        elif self._status in (VisionStatus.RUNNING, VisionStatus.STARTING):
            if enabled:
                self._worker.pause()
            else:
                self._worker.stop()

    def set_suspended(self, suspended: bool) -> None:
        _log.debug("视觉暂停状态=%s enabled=%s status=%s", suspended, self._enabled, self._status)
        self._suspended = bool(suspended)
        if self._suspended:
            if self._status in (VisionStatus.RUNNING, VisionStatus.STARTING):
                self._worker.pause()
        elif self._enabled:
            self._try_start()

    def recalibrate(self) -> None:
        """重新采集坐姿基线，不影响摄像头开关状态。"""
        self._worker.health.reset()

    def refresh_reminder_plan(self) -> None:
        """重新读取本地聚合历史（页面进入或设置变化时）。"""
        self._rebuild_plan()

    def _try_start(self) -> None:
        if not self._enabled or self._suspended:
            return
        if self._status is VisionStatus.ERROR:
            return
        if not self._worker.is_alive:
            self._worker.start()

    def _forward_status(self, status: VisionStatus) -> None:
        self.status_changed.emit(status)

    def _on_status(self, status: VisionStatus) -> None:
        if status is VisionStatus.STOPPED and self._worker.status is not VisionStatus.STOPPED:
            return
        self._status = status

    def _rebuild_plan(self) -> None:
        plan = self._advisor.build(self._settings)
        if plan != self._plan:
            self._plan = plan
            self._worker.update_health_config(plan.health_config())
            self.plan_changed.emit(plan)

    def _refresh(self) -> None:
        """同步后台错误、延迟重试启动，并低频刷新本地习惯计划。"""
        stats = self._worker.stats_snapshot()
        message = str(stats.get("last_error") or "")
        if message and self._status is VisionStatus.ERROR:
            self.error_changed.emit(message)
        self._try_start()
        self._plan_refresh_ticks += 1
        if self._plan_refresh_ticks >= 300:
            self._plan_refresh_ticks = 0
            self._rebuild_plan()

    def shutdown(self) -> None:
        self._timer.stop()
        self._worker.shutdown()
