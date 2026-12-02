r"""生成坐姿语音提醒 WAV（构建时工具，仅 Windows 需要）。

提供两种文案真源：优先读 i18n 的 ``voice.*`` 键（单一真源），
找不到时用本文件内置的 VOICE_LINES 兜底（i18n 尚未接入时）。
运行：.venv\Scripts\python.exe tools\build_voice_prompts.py
"""

from __future__ import annotations

import sys
from pathlib import Path

# 兜底文案（与 i18n 的 voice.* 键保持一致；i18n 接入后以 i18n 为准）
VOICE_LINES: dict[str, dict[str, str]] = {
    "zh": {
        "posture_forward": "头收回来一点，肩膀放松",
        "posture_side_tilt": "肩膀摆正，别往一边歪",
        "sedentary": "坐了一会儿，起来动一动",
        "posture_escalate": "坐久了，站起来走两步",
    },
    "en": {
        "posture_forward": "Sit back a little, relax your shoulders",
        "posture_side_tilt": "Square your shoulders, don't lean to one side",
        "sedentary": "You've been sitting a while, time to move",
        "posture_escalate": "Stand up and stretch for a moment",
    },
}

_KEYS = tuple(VOICE_LINES["zh"])

# SAPI voice 名称关键字（按优先级）
_VOICE_PREFERENCE = {
    "zh": ("Huihui", "Yaoyao", "Kangkang"),
    "en": ("Zira", "David"),
}


def _lines_from_i18n() -> dict[str, dict[str, str]] | None:
    """从 i18n 读取 voice.* 文案；缺键时返回 None 用兜底。"""
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
        from app.i18n.translator import _STRINGS

        data: dict[str, dict[str, str]] = {}
        for lang in ("zh", "en"):
            table = _STRINGS[lang]
            data[lang] = {key: table[f"voice.{key}"] for key in _KEYS}
        return data
    except Exception:  # noqa: BLE001 - 生成工具不因 i18n 结构变化硬失败
        return None


def build(out_root: Path) -> list[Path]:
    """生成所有语音 WAV，返回生成的文件列表。"""
    import win32com.client  # 延迟导入：非 Windows / 未安装时只在调用时失败

    lines = _lines_from_i18n() or VOICE_LINES
    written: list[Path] = []
    voice = win32com.client.Dispatch("SAPI.SpVoice")
    tokens = voice.GetVoices()

    for lang, texts in lines.items():
        target = out_root / lang
        target.mkdir(parents=True, exist_ok=True)
        chosen = None
        for keyword in _VOICE_PREFERENCE[lang]:
            for i in range(tokens.Count):
                token = tokens.Item(i)
                if keyword.lower() in token.GetAttribute("Name").lower():
                    chosen = token
                    break
            if chosen is not None:
                break
        if chosen is None:
            raise RuntimeError(f"找不到可用语音包: lang={lang}")
        voice.Voice = chosen

        for key, text in texts.items():
            path = target / f"{key}.wav"
            stream = win32com.client.Dispatch("SAPI.SpFileStream")
            stream.Open(str(path), 3)  # SSFMCreateForWrite
            voice.AudioOutputStream = stream
            voice.Speak("")  # 预热：首次 Speak 在文件流上会失败(0x80045075)
            voice.Speak(text)
            stream.Close()
            written.append(path)
    return written


def main() -> int:
    root = Path(__file__).resolve().parent.parent / "app" / "assets" / "voice"
    try:
        files = build(root)
    except Exception as exc:  # noqa: BLE001
        print(f"生成语音失败: {exc}", file=sys.stderr)
        return 1
    for path in files:
        print(f"{path.relative_to(root.parent.parent)}  {path.stat().st_size} B")
    print(f"共 {len(files)} 个语音文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
