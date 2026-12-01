"""坐姿三级干预阶梯的单元测试（纯逻辑，无 Qt 依赖）。"""

import pytest

from app.core.posture_ladder import (
    L1,
    L2,
    L3,
    FullscreenPostureGate,
    PostureLadder,
)


class TestPostureLadder:
    def test_ladder_ascends_once_per_level(self):
        ladder = PostureLadder()
        assert ladder.update("forward", 2.0, "forward") is None
        assert ladder.update("forward", 3.0, "forward") == L1
        assert ladder.update("forward", 10.0, "forward") is None
        assert ladder.update("forward", 15.0, "forward") == L2
        assert ladder.update("forward", 30.0, "forward") is None
        assert ladder.update("forward", 45.0, "forward") == L3
        # 继续歪不重复触发
        assert ladder.update("forward", 60.0, "forward") is None
        assert ladder.level == L3

    def test_duration_dip_does_not_repeat_levels(self):
        ladder = PostureLadder()
        assert ladder.update("side_tilt", 16.0, "side_tilt") == L2
        # 抖动让时长回落到 3s，不应重复触发
        assert ladder.update("side_tilt", 3.0, "side_tilt") is None
        assert ladder.update("side_tilt", 16.0, "side_tilt") is None
        assert ladder.level == L2
        assert ladder.kind == "side_tilt"

    def test_good_resets_after_stable_seconds(self):
        ladder = PostureLadder()
        # 跳变到 20s 直接到 L2（不逐帧补发）
        assert ladder.update("forward", 20.0, "forward") == L2
        assert ladder.level == L2
        # 短暂回正（不足 reset）不清零
        assert ladder.update("good", 1.0, "") is None
        assert ladder.level == L2
        # 稳定回正 2s 后重置
        assert ladder.update("good", 2.0, "") is None
        assert ladder.level == 0
        # 重置后重新歪可以再次走阶梯
        assert ladder.update("forward", 3.0, "forward") == L1

    def test_unknown_and_calibrating_treated_as_upright(self):
        ladder = PostureLadder()
        assert ladder.update("forward", 16.0, "forward") == L2
        assert ladder.update("unknown", 3.0, "") is None
        assert ladder.level == 0
        assert ladder.update("forward", 16.0, "forward") == L2
        assert ladder.update("calibrating", 3.0, "") is None
        assert ladder.level == 0

    def test_custom_thresholds(self):
        ladder = PostureLadder(l1_seconds=1.0, l2_seconds=2.0, l3_seconds=3.0)
        assert ladder.update("forward", 1.0, "forward") == L1
        assert ladder.update("forward", 2.0, "forward") == L2
        assert ladder.update("forward", 3.0, "forward") == L3

    def test_thresholds_clamped_monotonic(self):
        # 传入逆序阈值应被夹紧为单调不减：L2→10s、L3→10s，
        # 一次读到 10s 直接跳到 L3（当前时长对应的最高级）。
        ladder = PostureLadder(l1_seconds=10.0, l2_seconds=5.0, l3_seconds=1.0)
        assert ladder.ladder_thresholds() == (10.0, 10.0, 10.0)
        assert ladder.update("forward", 10.0, "forward") == L3

    def test_manual_reset(self):
        ladder = PostureLadder()
        assert ladder.update("forward", 20.0, "forward") == L2
        ladder.reset()
        assert ladder.level == 0
        assert ladder.kind == ""

    def test_negative_duration_treated_as_zero(self):
        ladder = PostureLadder()
        assert ladder.update("forward", -5.0, "forward") is None


class TestFullscreenPostureGate:
    def test_levels_degrade_only_in_fullscreen(self):
        gate = FullscreenPostureGate()
        # 非全屏：L2/L3 不降级
        assert gate.on_level(L2) is False
        assert gate.on_level(L3) is False
        assert gate.note_exit() == 0

    def test_counts_degraded_levels_and_reports_on_exit(self):
        gate = FullscreenPostureGate()
        gate.note_fullscreen()
        assert gate.active is True
        assert gate.on_level(L1) is False  # L1 本就是微光，不算降级
        assert gate.on_level(L2) is True
        assert gate.on_level(L3) is True
        assert gate.note_exit() == 2
        assert gate.active is False
        # 退出后再次调用不重复汇总
        assert gate.note_exit() == 0

    def test_reenter_fullscreen_starts_fresh_count(self):
        gate = FullscreenPostureGate()
        gate.note_fullscreen()
        gate.on_level(L2)
        assert gate.note_exit() == 1
        gate.note_fullscreen()
        gate.on_level(L3)
        assert gate.note_exit() == 1
