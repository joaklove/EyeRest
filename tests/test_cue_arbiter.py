"""提示仲裁器测试：优先级抢占、预算限流、排队补发、休息保护。"""

from __future__ import annotations

import pytest

from app.core.cue_arbiter import CueArbiter


class _Clock:
    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class TestPriority:
    def test_high_priority_preempts_blink(self):
        clock = _Clock()
        arbiter = CueArbiter(clock)

        decision = arbiter.request("posture", current_kind="blink")

        assert decision.action == "preempt"
        assert decision.hide_current is True

    def test_low_priority_queues_behind_posture(self):
        clock = _Clock()
        arbiter = CueArbiter(clock)

        decision = arbiter.request("blink", current_kind="posture")

        assert decision.action == "queue"
        assert arbiter.pending_kinds() == ("blink",)

    def test_same_priority_queues(self):
        arbiter = CueArbiter(_Clock())
        assert arbiter.request("blink", current_kind="blink").action == "queue"

    def test_idle_slot_shows_immediately(self):
        arbiter = CueArbiter(_Clock())
        assert arbiter.request("posture", current_kind=None).action == "show"


class TestProtectedBreak:
    @pytest.mark.parametrize("current", ["look_away", "deep"])
    def test_break_cues_cannot_be_preempted(self, current):
        arbiter = CueArbiter(_Clock())

        decision = arbiter.request("posture", current_kind=current)

        assert decision.action == "queue"
        assert decision.hide_current is False

    def test_no_cue_while_break_in_progress(self):
        arbiter = CueArbiter(_Clock())

        assert arbiter.request("posture", None, True).action == "queue"
        assert arbiter.request("blink", None, True).action == "queue"

    def test_take_pending_blocked_during_break(self):
        arbiter = CueArbiter(_Clock())
        arbiter.request("blink", current_kind="posture")

        assert arbiter.take_pending(current_kind="look_away") is None
        assert arbiter.take_pending(current_kind=None, break_in_progress=True) is None


class TestBudget:
    def test_blink_budget_caps_hourly_cues(self):
        clock = _Clock()
        arbiter = CueArbiter(clock, budget_per_hour={"blink": 3})

        for _ in range(3):
            assert arbiter.request("blink", None).action == "show"
        assert arbiter.request("blink", None).action == "drop"

    def test_budget_recovers_after_an_hour(self):
        clock = _Clock()
        arbiter = CueArbiter(clock, budget_per_hour={"blink": 1})

        assert arbiter.request("blink", None).action == "show"
        assert arbiter.request("blink", None).action == "drop"

        clock.advance(3601)
        assert arbiter.request("blink", None).action == "show"

    def test_budgets_are_independent_per_kind(self):
        arbiter = CueArbiter(_Clock(), budget_per_hour={"blink": 1, "posture": 1})

        assert arbiter.request("blink", None).action == "show"
        assert arbiter.request("posture", None).action == "show"
        assert arbiter.request("blink", None).action == "drop"
        assert arbiter.request("posture", None).action == "drop"

    def test_empty_budget_means_unlimited(self):
        arbiter = CueArbiter(_Clock(), budget_per_hour={})
        for _ in range(500):
            assert arbiter.request("blink", None).action == "show"


class TestQueue:
    def test_take_pending_when_slot_frees(self):
        arbiter = CueArbiter(_Clock())
        arbiter.request("blink", current_kind="posture")

        assert arbiter.take_pending(current_kind=None) == "blink"
        assert arbiter.pending_kinds() == ()

    def test_queue_expires_after_window(self):
        clock = _Clock()
        arbiter = CueArbiter(clock, queue_seconds=30)

        arbiter.request("blink", current_kind="posture")
        clock.advance(31)

        assert arbiter.pending_kinds() == ()
        assert arbiter.take_pending(current_kind=None) is None

    def test_same_kind_queued_once(self):
        arbiter = CueArbiter(_Clock())
        for _ in range(5):
            arbiter.request("blink", current_kind="posture")

        assert arbiter.pending_kinds() == ("blink",)

    def test_clear_pending(self):
        arbiter = CueArbiter(_Clock())
        arbiter.request("blink", current_kind="posture")
        arbiter.clear_pending()
        assert arbiter.pending_kinds() == ()

    def test_queue_respects_budget_on_take(self):
        arbiter = CueArbiter(_Clock(), budget_per_hour={"blink": 0})
        arbiter.request("blink", current_kind="posture")

        assert arbiter.take_pending(current_kind=None) is None

    def test_blink_storm_does_not_block_posture_slot(self):
        """回归：眨眼每 17 秒刷屏时，坐姿仍应能抢占。"""
        clock = _Clock()
        arbiter = CueArbiter(clock, budget_per_hour={"blink": 60})

        for _ in range(40):
            arbiter.request("blink", current_kind="posture")

        decision = arbiter.request("posture", current_kind="blink")
        assert decision.action == "preempt"
