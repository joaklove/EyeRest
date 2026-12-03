"""桌面摄像头悬浮窗测试。

覆盖：几何持久化、置顶/全屏让位、关闭只隐藏、帧转发、配置注册、双语文本。
"""
from __future__ import annotations

import ast
import os
from pathlib import Path

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import defaults  # noqa: E402
from app.i18n import set_language  # noqa: E402
from app.services.break_service import BreakService  # noqa: E402
from app.ui.camera_float import CameraFloatWindow  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]


class _Harness:
    @classmethod
    def setup_class(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setup_method(self) -> None:
        self.fullscreen = [False]
        self.win = CameraFloatWindow(
            fullscreen_provider=lambda: self.fullscreen[0],
            on_top=True,
            geometry_string="100,120,400,320",
        )
        self.win.show()
        self.app.processEvents()

    def teardown_method(self) -> None:
        self.win.cleanup()
        self.win.hide()
        self.win.deleteLater()
        self.app.processEvents()


class TestCameraFloatWindow(_Harness):
    def test_geometry_restored_and_exported(self) -> None:
        assert self.win.geometry().x() == 100
        assert self.win.geometry().y() == 120
        assert self.win.width() == 400 and self.win.height() == 320
        assert self.win.geometry_string == "100,120,400,320"

    def test_invalid_geometry_ignored(self) -> None:
        assert self.win.apply_geometry("bad,value") is False
        assert self.win.apply_geometry("1,2,10,10") is False
        assert self.win.apply_geometry("10,20,300,260") is True
        assert self.win.geometry_string.startswith("10,20,")

    def test_fullscreen_steps_aside_and_restores(self) -> None:
        assert self.win._pinned is True
        self.fullscreen[0] = True
        self.win._sync_pinned()
        assert self.win._pinned is False
        assert not (self.win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.fullscreen[0] = False
        self.win._sync_pinned()
        assert self.win._pinned is True

    def test_on_top_off_disables_pin(self) -> None:
        self.win.set_on_top(False)
        assert self.win._pinned is False
        self.fullscreen[0] = True
        self.win._sync_pinned()
        assert self.win._pinned is False

    def test_close_only_hides_and_emits(self) -> None:
        seen: list[bool] = []
        self.win.close_requested.connect(lambda: seen.append(True))
        self.win.close()
        self.app.processEvents()
        assert seen == [True]
        assert self.win.isVisible() is False

    def test_frame_forwarded_when_visible_only(self) -> None:
        panel = self.win._panel
        calls: list[object] = []
        panel.update_camera_frame = lambda frame: calls.append(frame)  # type: ignore[method-assign]
        frame = np.zeros((4, 4, 3), dtype=np.uint8)
        assert self.win.preview_active is True
        self.win.update_camera_frame(frame)
        assert calls == [frame]
        self.win.hide()
        self.app.processEvents()
        assert self.win.preview_active is False


class TestCameraFloatConfigAndI18n:
    def test_defaults_declared(self) -> None:
        assert defaults.CAMERA_FLOAT_ENABLED is False
        assert defaults.CAMERA_FLOAT_ON_TOP is True
        assert defaults.CAMERA_FLOAT_GEOMETRY == ""

    def test_registered_in_default_settings(self) -> None:
        assert "camera_float_enabled" in BreakService.DEFAULT_SETTINGS
        assert "camera_float_on_top" in BreakService.DEFAULT_SETTINGS
        assert "camera_float_geometry" in BreakService.DEFAULT_SETTINGS

    def test_i18n_keys_present(self) -> None:
        from app.i18n.translator import _STRINGS
        keys = ("tray.camera_float", "camera.float_title", "camera.float_hint",
                "camera.float_enabled", "camera.float_hint_setting")
        for lang in ("zh", "en"):
            for key in keys:
                assert key in _STRINGS[lang], (lang, key)

    def test_camera_page_has_float_switch(self) -> None:
        """摄像头页必须有悬浮窗开关（双入口之一），否则只能从托盘开。"""
        src = (_ROOT / "app" / "ui" / "camera.py").read_text(encoding="utf-8")
        assert "camera_float_enabled" in src
        assert "camera.float_hint_setting" in src

    def test_no_second_camera_in_source(self) -> None:
        """悬浮窗只能复用预览面板，不得自行打开摄像头或写盘。

        扫描 AST 的 import / 调用名，不扫注释与 docstring（后者会提到
        "不碰 QSettings" 这类说明文字，全文扫描会误报）。
        """
        src = (_ROOT / "app" / "ui" / "camera_float.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        used: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                used.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                used.add(node.module.split(".")[0])
            elif isinstance(node, ast.Attribute):
                used.add(node.attr)
            elif isinstance(node, ast.Name):
                used.add(node.id)
        for banned in ("VideoCapture", "cv2", "imwrite", "QSettings"):
            assert banned not in used, banned
