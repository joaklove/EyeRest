"""坐姿语音播报服务。

设计要点：

* **预生成资源**：WAV 由构建时工具 :mod:`tools.build_voice_prompts` 生成，
  打包在 ``app/assets/voice/{zh,en}/``；运行时只读取，不做任何在线合成，
  也不依赖 pywin32 / 系统语音包（便携版拷到别的机器照样能播）。
* **不抢焦点**：用 ``QSoundEffect`` 播放，与提示音同一套不抢焦点机制。
* **低打扰**：默认关闭；同类语音 10 分钟内最多播一次；调用方在会议、
  游戏、全屏、暂停、休息中传入静音条件，本服务不自行判断业务状态。
* **语言联动**：按当前 i18n 语言选择 zh / en 子目录。

文案键与 :data:`VOICE_KEYS` 一一对应，由测试守门与 i18n ``voice.*`` 一致。
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable

from app.config import defaults
from app.utils.logger import get_logger
from app.utils.system import get_resource_path

logger = get_logger(__name__)

#: 支持的语音文案键（对应 i18n voice.* 与 assets/voice/{lang}/<key>.wav）
VOICE_KEYS: tuple[str, ...] = (
    "posture_forward",
    "posture_side_tilt",
    "sedentary",
    "posture_escalate",
)

# QSoundEffect 需要 Qt；导入失败时降级为"无声但不报错"
try:  # pragma: no cover - 依赖运行环境
    from PySide6.QtCore import QUrl
    from PySide6.QtMultimedia import QSoundEffect

    _QT_SOUND_AVAILABLE = True
except Exception:  # noqa: BLE001
    QSoundEffect = None  # type: ignore[assignment]
    QUrl = None  # type: ignore[assignment]
    _QT_SOUND_AVAILABLE = False


class VoiceService:
    """坐姿语音播报服务。

    Args:
        enabled: 是否启用；默认取 :data:`defaults.ENABLE_VOICE`。
        volume: 音量 0.0~1.0。
        cooldown_seconds: 同类语音最短间隔（秒）。
        language_provider: 返回当前语言代码（``zh`` / ``en``）的可调用对象。
        clock: 返回单调秒数的可调用对象（测试注入用）。
        assets_root: 语音资源根目录；默认 ``app/assets/voice``。
    """

    def __init__(
        self,
        enabled: bool | None = None,
        volume: float | None = None,
        cooldown_seconds: float | None = None,
        language_provider: Callable[[], str] | None = None,
        clock: Callable[[], float] | None = None,
        assets_root: Path | str | None = None,
    ) -> None:
        self._enabled = bool(
            defaults.ENABLE_VOICE if enabled is None else enabled
        )
        self._volume = float(defaults.VOICE_VOLUME if volume is None else volume)
        self._cooldown = float(
            defaults.VOICE_COOLDOWN_SECONDS
            if cooldown_seconds is None
            else cooldown_seconds
        )
        self._language_provider = language_provider
        self._clock = clock or time.monotonic
        self._root = (
            Path(assets_root)
            if assets_root is not None
            else get_resource_path("app/assets/voice")
        )
        self._last_spoken: dict[str, float] = {}
        self._effects: dict[Path, Any] = {}
        self._available = _QT_SOUND_AVAILABLE

    # ------------------------------------------------------------------
    # 属性 / 设置
    # ------------------------------------------------------------------
    @property
    def is_available(self) -> bool:
        """当前环境是否可以播放语音。"""
        return self._available

    @property
    def enabled(self) -> bool:
        return self._enabled

    def update_settings(
        self,
        enabled: bool | None = None,
        volume: float | None = None,
        cooldown_seconds: float | None = None,
    ) -> None:
        """热更新语音设置（设置页保存后调用）。"""
        if enabled is not None:
            self._enabled = bool(enabled)
        if volume is not None:
            self._volume = max(0.0, min(1.0, float(volume)))
        if cooldown_seconds is not None:
            self._cooldown = max(0.0, float(cooldown_seconds))
        logger.info(
            "语音设置已更新: enabled=%s volume=%.2f cooldown=%.0fs",
            self._enabled,
            self._volume,
            self._cooldown,
        )

    def _language(self) -> str:
        if self._language_provider is None:
            return "zh"
        try:
            code = str(self._language_provider()).lower()
        except Exception:  # noqa: BLE001
            return "zh"
        return "en" if code.startswith("en") else "zh"

    def voice_path(self, key: str, lang: str | None = None) -> Path:
        """返回指定文案键对应的 WAV 路径。"""
        target_lang = lang or self._language()
        return self._root / target_lang / f"{key}.wav"

    # ------------------------------------------------------------------
    # 播放
    # ------------------------------------------------------------------
    def can_speak(self, key: str) -> bool:
        """是否允许播报（启用 + 可用 + 未过冷却 + 资源存在）。"""
        if not self._enabled or not self._available:
            return False
        if key not in VOICE_KEYS:
            return False
        now = self._clock()
        last = self._last_spoken.get(key)
        if last is not None and now - last < self._cooldown:
            return False
        return self.voice_path(key).exists()

    def speak(self, key: str, *, muted: bool = False) -> bool:
        """播报一条语音。

        Args:
            key: :data:`VOICE_KEYS` 中的文案键。
            muted: 调用方传入的静音条件（会议/游戏/全屏/暂停/休息中为真）。

        Returns:
            是否真的播放了。
        """
        if muted or not self.can_speak(key):
            return False
        path = self.voice_path(key)
        effect = self._get_effect(path)
        if effect is None:
            return False
        try:
            effect.setVolume(max(0.0, min(1.0, self._volume)))
            effect.play()
            self._last_spoken[key] = self._clock()
            logger.debug("播报坐姿语音: key=%s path=%s", key, path.name)
            return True
        except Exception:  # noqa: BLE001
            logger.exception("播报语音失败: key=%s", key)
            return False

    def reset_cooldown(self) -> None:
        """清空冷却记录（测试 / 会话重置用）。"""
        self._last_spoken.clear()

    # ------------------------------------------------------------------
    # 内部实现
    # ------------------------------------------------------------------
    def _get_effect(self, path: Path) -> Any:
        cached = self._effects.get(path)
        if cached is not None:
            return cached
        try:
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(str(path)))
            self._effects[path] = effect
            return effect
        except Exception:  # noqa: BLE001
            logger.exception("加载语音文件失败: %s", path)
            return None
