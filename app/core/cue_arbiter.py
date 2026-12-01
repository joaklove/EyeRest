"""提示仲裁：优先级抢占 + 每小时预算 + 短时排队补发。

## 为什么需要这一层

各引擎各自调 ``VisualCue.show_cue()``，谁都可以覆盖谁；main.py 里又有一刀切
「有任何提示在显示就 return」。结果是眨眼提示每 17 秒刷一次，把坐姿事件
淹没在背景噪音里——日志里同一时段 blink 105 次、posture 13 次。

本模块把「能不能弹」集中成纯逻辑决策，三条规则：

1. **优先级**：休息 > 坐姿/活动 > 眨眼。高优先级可抢占低优先级；
   低优先级排队，30 秒内补发，超时丢弃。
2. **预算**：强提示按类型限制每小时次数（默认 blink 60 / posture 20 /
   move 20），防止高频提示变成背景噪音。
3. **保护**：``look_away`` / ``deep`` 由 BreakEngine 状态机管理，
   ``cue_finished`` 是完成信号，一旦被覆盖会永久卡在休息态——
   因此它们**不可被抢占**，且休息进行中不发任何提示。

纯逻辑、无 Qt 依赖，时钟可注入，便于单元测试。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

#: 优先级数值越大越优先。
PRIORITY: dict[str, int] = {
    "deep": 100,
    "look_away": 90,
    "posture": 70,
    "move": 60,
    "blink": 10,
}

#: 不可被抢占的类型：它们携带状态机的完成信号。
PROTECTED: frozenset[str] = frozenset({"deep", "look_away"})

#: 每小时强提示预算（默认）。look_away / deep 是节奏核心，不设预算。
DEFAULT_BUDGET_PER_HOUR: dict[str, int] = {
    "blink": 60,
    "posture": 20,
    "move": 20,
}

_HOUR = 3600.0


@dataclass(frozen=True, slots=True)
class CueDecision:
    """一次提示请求的裁决结果。"""

    #: ``show`` 立即显示 / ``preempt`` 抢占当前提示 / ``queue`` 排队 / ``drop`` 丢弃
    action: str
    #: 抢占时是否应先隐藏当前提示
    hide_current: bool = False


class CueArbiter:
    """提示仲裁器。

    Args:
        clock: 返回单调秒数的可调用对象；默认 ``time.monotonic``。
        queue_seconds: 排队补发有效期（秒），默认 30。
        budget_per_hour: 各类型每小时强提示上限；为 None 时用默认值，
            传入空字典表示不设预算。
    """

    def __init__(
        self,
        clock: Optional[Callable[[], float]] = None,
        *,
        queue_seconds: float = 30.0,
        budget_per_hour: Optional[dict[str, int]] = None,
    ) -> None:
        self._clock = clock or time.monotonic
        self._queue_seconds = max(0.0, float(queue_seconds))
        self._budget = dict(
            DEFAULT_BUDGET_PER_HOUR if budget_per_hour is None else budget_per_hour
        )
        self._lock = threading.RLock()
        self._shown: dict[str, list[float]] = {kind: [] for kind in self._budget}
        #: 排队项：(kind, 入队时间)
        self._pending: list[tuple[str, float]] = []

    # ------------------------------------------------------------------
    # 决策
    # ------------------------------------------------------------------
    def request(
        self,
        kind: str,
        current_kind: Optional[str],
        break_in_progress: bool = False,
    ) -> CueDecision:
        """裁决一次提示请求，并在内部记下已显示/已排队状态。"""
        kind = self._normalize(kind)
        now = self._clock()

        with self._lock:
            self._expire(now)

            if break_in_progress or current_kind in PROTECTED:
                return self._queue(kind, now)

            if not self._budget_allows(kind, now):
                return CueDecision("drop")

            if current_kind is None:
                self._mark_shown(kind, now)
                return CueDecision("show")

            if PRIORITY.get(kind, 0) > PRIORITY.get(current_kind, 0):
                self._mark_shown(kind, now)
                return CueDecision("preempt", hide_current=True)

            return self._queue(kind, now)

    def take_pending(
        self,
        current_kind: Optional[str],
        break_in_progress: bool = False,
    ) -> Optional[str]:
        """取一个到期的排队提示；休息中或 Protected 显示时不取。"""
        now = self._clock()
        with self._lock:
            self._expire(now)
            if break_in_progress or (
                current_kind is not None and current_kind in PROTECTED
            ):
                return None
            for index, (kind, _queued_at) in enumerate(self._pending):
                if self._budget_allows(kind, now):
                    self._pending.pop(index)
                    self._mark_shown(kind, now)
                    return kind
            return None

    def clear_pending(self) -> None:
        """丢弃所有排队提示（暂停/退出/位置编辑时用）。"""
        with self._lock:
            self._pending.clear()

    def pending_kinds(self) -> tuple[str, ...]:
        """当前排队的类型（调试与测试用）。"""
        with self._lock:
            self._expire(self._clock())
            return tuple(kind for kind, _ in self._pending)

    # ------------------------------------------------------------------
    # 内部
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize(kind: str) -> str:
        return kind if kind in PRIORITY else "blink"

    def _expire(self, now: float) -> None:
        cutoff = now - self._queue_seconds
        self._pending = [(k, t) for k, t in self._pending if t >= cutoff]
        for kind, stamps in self._shown.items():
            day_cutoff = now - _HOUR
            self._shown[kind] = [t for t in stamps if t > day_cutoff]

    def _budget_allows(self, kind: str, now: float) -> bool:
        limit = self._budget.get(kind)
        if limit is None:
            return True
        return len(self._shown.get(kind, ())) < limit

    def _mark_shown(self, kind: str, now: float) -> None:
        if kind in self._shown:
            self._shown[kind].append(now)

    def _queue(self, kind: str, now: float) -> CueDecision:
        if kind not in PROTECTED and not any(k == kind for k, _ in self._pending):
            self._pending.append((kind, now))
            return CueDecision("queue")
        return CueDecision("drop")

    def __repr__(self) -> str:  # pragma: no cover - 调试辅助
        return (
            f"CueArbiter(pending={self.pending_kinds()}, "
            f"blinks_last_hour={len(self._shown.get('blink', ()))})"
        )
