"""坐姿语音播报服务测试。

覆盖：文案单一真源、资源完整、默认关闭、静音门控、同类冷却、语言选择。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "tools"))


class FakeEffect:
    """最小 QSoundEffect 替身。"""

    def __init__(self) -> None:
        self.volume: float | None = None
        self.source: tuple[str, str] | None = None
        self.play_count = 0

    def setVolume(self, value: float) -> None:
        self.volume = value

    def setSource(self, source: tuple[str, str]) -> None:
        self.source = source

    def play(self) -> None:
        self.play_count += 1


class FakeQUrl:
    @staticmethod
    def fromLocalFile(path: str) -> tuple[str, str]:
        return ("local", path)


@pytest.fixture()
def voice_mod(monkeypatch: pytest.MonkeyPatch):
    """注入假的 Qt 多媒体后端。"""
    from app.services import voice_service

    monkeypatch.setattr(voice_service, "_QT_SOUND_AVAILABLE", True)
    monkeypatch.setattr(voice_service, "QSoundEffect", FakeEffect)
    monkeypatch.setattr(voice_service, "QUrl", FakeQUrl)
    return voice_service


@pytest.fixture()
def real_assets() -> Path:
    return _ROOT / "app" / "assets" / "voice"


def test_voice_keys_match_i18n() -> None:
    """语音键必须与 i18n voice.* 完全一致（单一真源守门）。"""
    from app.i18n.translator import _STRINGS
    from app.services.voice_service import VOICE_KEYS

    for lang in ("zh", "en"):
        for key in VOICE_KEYS:
            assert f"voice.{key}" in _STRINGS[lang], (lang, key)


def test_voice_settings_registered() -> None:
    """设置项必须注册进默认值与设置页字段表，否则保存会被当未知键丢弃。"""
    from app.config import defaults
    from app.services.break_service import BreakService
    from app.ui.settings import _CHECKBOX_FIELDS, _SECTION_DEFS

    assert defaults.ENABLE_VOICE is False
    assert "enable_voice" in BreakService.DEFAULT_SETTINGS
    assert BreakService.DEFAULT_SETTINGS["enable_voice"] is defaults.ENABLE_VOICE
    assert ("enable_voice", "settings.enable_voice") in _CHECKBOX_FIELDS
    sound_fields = next(fields for title, fields, _ in _SECTION_DEFS if title == "settings.group_sound")
    assert "enable_voice" in sound_fields


def test_generator_prompts_match_i18n() -> None:
    """生成器的兜底文案与 i18n 必须一字不差，否则换语言后资源与文案脱节。"""
    import build_voice_prompts as gen
    from app.i18n.translator import _STRINGS

    for lang in ("zh", "en"):
        for key, text in gen.VOICE_LINES[lang].items():
            assert _STRINGS[lang][f"voice.{key}"] == text, (lang, key)


def test_all_wav_resources_present(real_assets: Path) -> None:
    """8 条语音资源（zh/en × 4 键）必须全部打包在 assets/voice/。"""
    from app.services.voice_service import VOICE_KEYS

    for lang in ("zh", "en"):
        for key in VOICE_KEYS:
            wav = real_assets / lang / f"{key}.wav"
            assert wav.exists() and wav.stat().st_size > 1000, wav


def test_disabled_by_default(voice_mod, real_assets: Path) -> None:
    """默认关闭，不启用时任何语音都不播。"""
    service = voice_mod.VoiceService(enabled=False, assets_root=real_assets)
    assert service.speak("posture_forward") is False


def test_speak_plays_and_applies_cooldown(voice_mod, real_assets: Path) -> None:
    """启用后能播一次；同类语音冷却内第二次被拒；不同类不受影响。"""
    now = [0.0]
    service = voice_mod.VoiceService(
        enabled=True,
        assets_root=real_assets,
        cooldown_seconds=600.0,
        clock=lambda: now[0],
    )
    assert service.speak("posture_forward") is True
    now[0] = 100.0
    assert service.can_speak("posture_forward") is False
    assert service.speak("posture_side_tilt") is True
    now[0] = 700.0
    assert service.can_speak("posture_forward") is True


def test_muted_blocks_speak(voice_mod, real_assets: Path) -> None:
    """调用方传入静音条件（会议/游戏/全屏/休息）时不播、也不记冷却。"""
    service = voice_mod.VoiceService(enabled=True, assets_root=real_assets)
    assert service.speak("sedentary", muted=True) is False
    assert service.can_speak("sedentary") is True


def test_language_selects_asset_dir(voice_mod, real_assets: Path) -> None:
    """按当前语言选择 zh / en 资源目录。"""
    lang = ["zh"]
    service = voice_mod.VoiceService(
        enabled=True, assets_root=real_assets, language_provider=lambda: lang[0]
    )
    assert service.voice_path("posture_forward").parent.name == "zh"
    lang[0] = "en"
    assert service.voice_path("posture_forward").parent.name == "en"


def test_missing_resource_does_not_play(voice_mod, tmp_path: Path) -> None:
    """资源缺失时静默降级，不抛异常。"""
    service = voice_mod.VoiceService(enabled=True, assets_root=tmp_path)
    assert service.speak("posture_forward") is False


def test_unknown_key_rejected(voice_mod, real_assets: Path) -> None:
    """非白名单键不被播报。"""
    service = voice_mod.VoiceService(enabled=True, assets_root=real_assets)
    assert service.speak("blink") is False
