"""独立摄像头页、同源预览与智能计划展示测试。"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config.settings_store import JsonSettingsStore  # noqa: E402
from app.core.event_bus import EventBus  # noqa: E402
from app.i18n import set_language  # noqa: E402
from app.services.break_service import BreakService  # noqa: E402
from app.ui.camera import CameraPage  # noqa: E402
from app.ui.camera_preview import CameraPreviewPanel  # noqa: E402
from app.vision.smart_reminders import SmartReminderPlan  # noqa: E402


class TestCameraPreviewPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self.panel = CameraPreviewPanel()
        self.panel.show()
        self.app.processEvents()

    def tearDown(self) -> None:
        self.panel.cleanup()
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_converts_bgr_and_mirrors(self) -> None:
        frame = np.zeros((2, 2, 3), dtype=np.uint8)
        frame[0, 0] = (10, 20, 30)
        frame[0, 1] = (40, 50, 60)
        frame[1, 0] = (70, 80, 90)
        frame[1, 1] = (100, 110, 120)

        image = self.panel._opencv_frame_to_qimage(frame)

        self.assertEqual(image.size().width(), 2)
        self.assertEqual(image.size().height(), 2)
        self.assertEqual(image.pixelColor(0, 0), QColor(60, 50, 40))
        self.assertEqual(image.pixelColor(1, 0), QColor(30, 20, 10))
        self.assertEqual(image.pixelColor(0, 1), QColor(120, 110, 100))
        self.assertEqual(image.pixelColor(1, 1), QColor(90, 80, 70))

    def test_brightens_dark_display_only(self) -> None:
        frame = np.full((4, 4, 3), 20, dtype=np.uint8)
        original = frame.copy()

        display = self.panel._brighten_frame_for_display(frame)

        self.assertEqual(display.shape, frame.shape)
        self.assertEqual(display.dtype, frame.dtype)
        self.assertGreater(int(display.max()), int(frame.max()))
        self.assertTrue(np.array_equal(frame, original))
        bright = np.full((4, 4, 3), 200, dtype=np.uint8)
        self.assertIs(self.panel._brighten_frame_for_display(bright), bright)

    def test_continuous_black_frames_report_no_signal(self) -> None:
        self.panel._first_frame_timer.setInterval(25)
        self.panel.set_vision_status("running")
        black = np.zeros((24, 32, 3), dtype=np.uint8)

        for _ in range(self.panel._BLACK_FRAME_LIMIT):
            self.panel.update_camera_frame(black)
        QTest.qWait(80)

        self.assertFalse(self.panel.has_camera_frame)
        self.assertTrue(self.panel.preview.image.isNull())
        self.assertEqual(self.panel._camera_status_badge.text(), "未收到画面")
        self.assertIn("没有画面", self.panel._vision_status_label.text())

    def test_shows_work_and_clears_on_stop(self) -> None:
        self.panel.set_vision_status("running")
        self.panel.update_camera_frame(np.full((24, 32, 3), 120, dtype=np.uint8))

        self.assertTrue(self.panel.has_camera_frame)
        self.assertTrue(self.panel.preview.has_frame)
        self.assertEqual(self.panel._camera_status_badge.text(), "摄像头正在工作")
        self.assertFalse(self.panel.preview._placeholder.isVisible())

        self.panel.set_vision_status("stopped")

        self.assertFalse(self.panel.has_camera_frame)
        self.assertTrue(self.panel.preview.image.isNull())
        self.assertEqual(self.panel._camera_status_badge.text(), "摄像头已关闭")
        self.assertIn("实时画面", self.panel._vision_detail_label.text())

    def test_drops_hidden_frames_and_resets(self) -> None:
        self.panel.set_vision_status("running")
        frame = np.full((24, 32, 3), 120, dtype=np.uint8)
        self.panel.update_camera_frame(frame)
        self.assertTrue(self.panel.has_camera_frame)

        self.panel.hide()
        self.app.processEvents()
        self.panel.update_camera_frame(frame)

        self.assertFalse(self.panel.camera_preview_active)
        self.assertFalse(self.panel.has_camera_frame)
        self.assertTrue(self.panel.preview.image.isNull())

        self.panel.show()
        self.app.processEvents()
        self.panel.update_camera_frame(frame)
        self.assertTrue(self.panel.camera_preview_active)
        self.assertTrue(self.panel.has_camera_frame)

    def test_reports_no_frame_then_recovers(self) -> None:
        self.panel._first_frame_timer.setInterval(25)
        self.panel.set_vision_status("running")
        QTest.qWait(80)

        self.assertEqual(self.panel._camera_status_badge.text(), "未收到画面")
        self.assertIn("没有画面", self.panel._vision_status_label.text())

        self.panel.update_camera_frame(np.full((24, 32, 3), 120, dtype=np.uint8))

        self.assertEqual(self.panel._camera_status_badge.text(), "摄像头正在工作")
        self.assertFalse(self.panel._preview_timed_out)

    def test_error_and_pause_states(self) -> None:
        self.panel.set_vision_status("error", "device busy")
        self.assertEqual(self.panel._camera_status_badge.text(), "启动失败")
        self.assertIn("device busy", self.panel._vision_detail_label.text())
        self.assertIn("相机权限", self.panel._vision_detail_label.text())

        self.panel.set_vision_status("paused")
        self.assertEqual(self.panel._camera_status_badge.text(), "已暂停")
        self.assertIn("摄像头已关闭", self.panel._vision_detail_label.text())

        self.panel.set_vision_status("unavailable")
        self.assertEqual(self.panel._camera_status_badge.text(), "功能不可用")
        self.assertTrue(self.panel.preview.image.isNull())

    def test_ignores_invalid_frames(self) -> None:
        self.panel.set_vision_status("running")
        self.panel.update_camera_frame(object())

        self.assertFalse(self.panel.has_camera_frame)
        self.assertTrue(self.panel.preview.image.isNull())

    def test_copy_retranslates(self) -> None:
        set_language("en")
        try:
            self.assertEqual(self.panel._camera_preview_label.text(), "Camera preview")
            self.assertIn("no recording or upload", self.panel._vision_hint_label.text())
            self.assertEqual(self.panel._camera_status_badge.text(), "Camera off")
        finally:
            set_language("zh")


class TestCameraPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmpdir = Path(tempfile.mkdtemp(prefix="eyerest_camera_page_"))
        self.bus = EventBus()
        self.service = BreakService(
            store=JsonSettingsStore(self._tmpdir / "config.json"),
            event_bus=self.bus,
        )
        self.page = CameraPage(
            break_service=self.service,
            event_bus=self.bus,
        )

    def tearDown(self) -> None:
        self.page.cleanup()
        self.page.close()
        self.page.deleteLater()
        self.app.processEvents()
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_controls_persist_immediately(self) -> None:
        self.page._toggle_button.click()
        self.page._device_combo.setCurrentIndex(2)
        self.page._sedentary_spin.setValue(50)
        self.page._blink_spin.setValue(20)
        self.page._checks["camera_posture_enabled"].setChecked(False)
        self.page._sensitivity_combo.setCurrentIndex(2)

        self.assertTrue(self.service.get_setting("camera_enabled"))
        self.assertEqual(self.service.get_setting("camera_index"), 2)
        self.assertEqual(self.service.get_setting("sedentary_interval"), 3000)
        self.assertEqual(self.service.get_setting("camera_blink_interval"), 20)
        self.assertFalse(self.service.get_setting("camera_posture_enabled"))
        self.assertEqual(self.service.get_setting("camera_sensitivity"), "sensitive")
        self.assertEqual(self.page._toggle_button.text(), "关闭摄像头")

        self.assertTrue(self.page._smart_check.isChecked())
        self.page._smart_check.click()
        self.assertFalse(self.service.get_setting("camera_smart_enabled"))
        self.assertFalse(self.page._smart_check.isChecked())
        self.page._smart_check.click()
        self.assertTrue(self.service.get_setting("camera_smart_enabled"))
        self.assertTrue(self.page._smart_check.isChecked())

    def test_external_setting_changes_refresh_controls(self) -> None:
        self.service.set_setting("camera_enabled", True)
        self.service.set_setting("camera_blink_enabled", False)

        self.assertEqual(self.page._toggle_button.text(), "关闭摄像头")
        self.assertFalse(self.page._blink_spin.isEnabled())
        self.assertFalse(self.page._blink_label.isEnabled())

    def test_smart_plan_explains_reasons_and_effective_timing(self) -> None:
        plan = SmartReminderPlan(
            smart_enabled=True,
            learning=False,
            sample_days=4,
            sedentary_interval_seconds=2160.0,
            sedentary_recue_seconds=720.0,
            posture_dwell_seconds=4.2,
            posture_recue_seconds=58.5,
            blink_interval_seconds=10.5,
            blink_close_threshold=0.62,
            blink_open_threshold=0.35,
            reason_codes=("sedentary_sooner", "blink_sooner"),
        )

        self.page.set_reminder_plan(plan)

        self.assertIn("4 天", self.page._plan_title.text())
        self.assertIn("适当提前活动提醒", self.page._plan_detail.text())
        self.assertIn("提前护眼提示", self.page._plan_detail.text())
        self.assertIn("久坐 36 分钟", self.page._plan_effective.text())
        self.assertIn("未眨眼 10.5 秒", self.page._plan_effective.text())

    def test_recalibrate_requires_running_camera_and_emits(self) -> None:
        requested: list[bool] = []
        self.page.recalibrate_requested.connect(lambda: requested.append(True))
        self.assertFalse(self.page._recalibrate_button.isEnabled())

        self.page.set_vision_status("running")
        self.assertTrue(self.page._recalibrate_button.isEnabled())
        self.page._recalibrate_button.click()

        self.assertEqual(requested, [True])

    def test_page_retranslates_new_labels(self) -> None:
        set_language("en")
        try:
            self.assertEqual(self.page._title_label.text(), "Camera")
            self.assertEqual(self.page._options_group.title(), "Monitoring options")
            self.assertEqual(self.page._smart_group.title(), "Smart reminders")
            self.assertEqual(self.page._plan_group.title(), "Current reminder plan")
            self.assertEqual(self.page._device_label.text(), "Camera index")
            self.assertIn("last 7 days", self.page._smart_hint.text())
            self.assertFalse(
                any("camera." in label.text() for label in self.page._check_labels.values())
            )
        finally:
            set_language("zh")


if __name__ == "__main__":
    unittest.main()
