"""坐姿三级干预阶梯：把「歪了多久」映射为「该发哪一级提醒」。

## 为什么独立成层

视觉核心（``app.vision.health``）只负责判定姿态并发出 ``POSTURE_CUE``（歪满
阈值那一刻一次）；它不该知道「提醒分几级、每级什么形态」。本模块接收姿态状态
与持续时长，纯逻辑地决定当前应升到哪一级，每级只触发一次，坐直后重置。

三级（阈值可在构造时覆盖）：

* **L1 微光**（默认 3s）：不弹卡片，只在屏幕边缘短暂柔光，不打断当前操作。
* **L2 卡片**（默认 15s）：弹分类卡片，文案按 ``kind``（前倾 / 侧歪）区分。
* **L3 引导**（默认 45s）：不再催坐姿，改为引导起身或远眺，联动活动引擎。

## 状态语义

* 只在姿态为「不良」（``forward`` / ``side_tilt``）时累计并判级；
* ``GOOD`` / ``UNKNOWN`` / ``CALIBRATING`` 视为「已坐直」，持续 ``reset_seconds``
  后重置阶梯（避免瞬间抖动把等级清零）；
* 等级只升不重复：同一轮不良姿态里 L1/L2/L3 各最多触发一次；
* 等级升级后若姿态严重程度下降（如 L3 后暂时回到 GOOD 但不足 reset），
  重新变不良时不会重复触发已发过的等级。

纯逻辑、无 Qt 依赖、时钟与阈值可注入，便于单元测试。
"""

from __future__ import annotations

import threading
from typing import Optional

#: 被视为「不良姿态」的状态值。
_BAD_POSTURES: frozenset[str] = frozenset({"forward", "side_tilt"})

#: 三档默认阈值（秒）。
DEFAULT_L1_SECONDS = 3.0
DEFAULT_L2_SECONDS = 15.0
DEFAULT_L3_SECONDS = 45.0
DEFAULT_RESET_SECONDS = 2.0

#: 等级常量。
L1 = 1
L2 = 2
L3 = 3


class FullscreenPostureGate:
    """全屏期间把坐姿强提示降级为微光的边沿状态机（纯逻辑）。

    * ``note_fullscreen()``：标记当前处于全屏内容消费；
    * ``on_level(level)``：全屏中收到 L2/L3 时计数并降级，返回 ``"micro"``；
    * ``note_exit()``：退出全屏，返回被降级的次数（>0 时调用方补一条汇总）。
    """

    def __init__(self) -> None:
        self._active = False
        self._count = 0

    def note_fullscreen(self) -> None:
        self._active = True

    def on_level(self, level: int) -> bool:
        """全屏中把 L2/L3 降级为微光；返回 True 表示已降级。"""
        if self._active and level >= L2:
            self._count += 1
            return True
        return False

    def note_exit(self) -> int:
        """退出全屏，返回期间被降级的次数并清零。"""
        if not self._active:
            return 0
        self._active = False
        count = self._count
        self._count = 0
        return count

    @property
    def active(self) -> bool:
        return self._active


class PostureLadder:
    """坐姿三级干预状态机。

    Args:
        l1_seconds: 进入 L1（微光）的姿态持续秒数。
        l2_seconds: 进入 L2（分类卡片）的秒数。
        l3_seconds: 进入 L3（起身引导）的秒数。
        reset_seconds: 姿态回正持续多久后重置阶梯。
    """

    def __init__(
        self,
        *,
        l1_seconds: float = DEFAULT_L1_SECONDS,
        l2_seconds: float = DEFAULT_L2_SECONDS,
        l3_seconds: float = DEFAULT_L3_SECONDS,
        reset_seconds: float = DEFAULT_RESET_SECONDS,
    ) -> None:
        self._l1 = max(0.0, float(l1_seconds))
        self._l2 = max(self._l1, float(l2_seconds))
        self._l3 = max(self._l2, float(l3_seconds))
        self._reset = max(0.0, float(reset_seconds))
        self._lock = threading.RLock()
        self._reset_state()

    def _reset_state(self) -> None:
        self._level = 0
        self._last_kind = ""

    # ------------------------------------------------------------------
    # 主接口
    # ------------------------------------------------------------------
    def update(
        self, posture: str, duration_seconds: float, kind: str = ""
    ) -> Optional[int]:
        """用当前姿态与已持续时长推进阶梯，返回新触发的等级（无则 None）。

        Args:
            posture: 姿态状态值，来自 ``snapshot()["posture"]``。
            duration_seconds: 当前姿态已持续的秒数（由视觉层提供）。
            kind: 不良姿态子类型（``forward`` / ``side_tilt``），记录用。
        """
        with self._lock:
            bad = posture in _BAD_POSTURES
            dur = max(0.0, float(duration_seconds))
            if not bad:
                # 回正：稳定一段时间后重置，避免瞬间抖动把等级清零。
                if dur >= self._reset:
                    self._reset_state()
                return None

            if kind:
                self._last_kind = kind

            # 等级只升不重复：按「当前姿态已持续时长」算出目标等级，
            # 一步跳到目标（而非每帧补一级——那样应用刚启动、首次读到
            # 已歪 20s 时会在 500ms 内连发微光+卡片+引导，非常吵）。
            target = 0
            if dur >= self._l3:
                target = L3
            elif dur >= self._l2:
                target = L2
            elif dur >= self._l1:
                target = L1
            if target > self._level:
                self._level = target
                return target
            return None

    @property
    def level(self) -> int:
        """当前已达到的等级（0 表示未触发）。"""
        with self._lock:
            return self._level

    @property
    def kind(self) -> str:
        """本轮不良姿态的子类型。"""
        with self._lock:
            return self._last_kind

    def ladder_thresholds(self) -> tuple[float, float, float]:
        """返回夹紧后的 (L1, L2, L3) 阈值，供智能策略读取/测试断言。"""
        return (self._l1, self._l2, self._l3)

    def reset(self) -> None:
        """手动重置（暂停、锁屏、会话结束时调用）。"""
        with self._lock:
            self._reset_state()
