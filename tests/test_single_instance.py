"""单实例保护测试：重复启动不得打开第二个摄像头/进程。"""
from __future__ import annotations

import ast
import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.utils.single_instance import SERVER_NAME, SingleInstanceGuard  # noqa: E402

_ROOT = Path(__file__).resolve().parents[1]


class TestSingleInstanceGuard:
    @classmethod
    def setup_class(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_primary_acquire_then_release(self) -> None:
        name = "EyeRest-Test-Primary"
        g1 = SingleInstanceGuard(name)
        assert g1.acquire() is True
        g1.release()
        # 释放后同一名字可再次监听（无残留 stale pipe 阻断）
        g2 = SingleInstanceGuard(name)
        assert g2.acquire() is True
        g2.release()

    def test_second_launch_is_rejected_and_activates_primary(self) -> None:
        name = "EyeRest-Test-Second"
        calls = []
        g1 = SingleInstanceGuard(name)
        g1.set_activate_callback(lambda: calls.append(True))
        assert g1.acquire() is True
        g2 = SingleInstanceGuard(name)
        assert g2.acquire() is False
        self.app.processEvents()
        self.app.processEvents()
        assert calls, "第二实例的激活消息应触发主实例回调"
        g1.release()
        g2.release()

    def test_server_name_is_unique_and_stable(self) -> None:
        assert SERVER_NAME.startswith("EyeRest-")
        assert "v" in SERVER_NAME

    def test_release_without_acquire_is_safe(self) -> None:
        SingleInstanceGuard("EyeRest-Test-NoAcquire").release()

    def test_main_guards_camera_single_instance(self) -> None:
        """主入口必须在创建 QApplication 后抢锁、退出时释放。"""
        source = (_ROOT / "app" / "main.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        fn = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main"
        )
        segment = ast.get_source_segment(source, fn) or ""
        assert "SingleInstanceGuard" in segment
        assert "guard.acquire()" in segment
        assert "guard.release()" in segment
        assert segment.index("guard.acquire()") < segment.index("window = MainWindow(")
