"""统计断链守门：视觉事件必须进得了 stats.json。

回归背景：main.py 写入 blink / posture_cue / posture_corrected / standing，
但 KIND_KEYS 只有 5 个节奏键，日志刷「未知统计类型」，提醒弹了却进不了统计。
"""

from __future__ import annotations

import json

import pytest

from app.services import stats_store as mod


@pytest.fixture
def store(tmp_path):
    return mod.StatsStore(tmp_path / "stats.json")


def test_vision_keys_are_registered():
    for key in ("blink", "posture_cue", "posture_corrected", "standing"):
        assert key in mod.KIND_KEYS


@pytest.mark.parametrize(
    "kind", ["blink", "posture_cue", "posture_corrected", "standing"]
)
def test_record_vision_event(store, kind, caplog):
    store.record(kind)
    assert store.today()[kind] == 1

    store.record(kind, count=3)
    assert store.today()[kind] == 4

    assert not [r for r in caplog.records if "未知统计类型" in r.getMessage()]


def test_blink_and_blink_cue_are_separate(store):
    """真实眨眼次数和眨眼提醒次数不能混为一谈。"""
    store.record("blink", count=20)
    store.record("blink_cue", count=4)

    today = store.today()
    assert today["blink"] == 20
    assert today["blink_cue"] == 4


def test_old_stats_file_gets_missing_keys_on_load(tmp_path):
    """旧版 stats.json 缺视觉键时，读取后应补齐为零。"""
    path = tmp_path / "stats.json"
    path.write_text(
        json.dumps(
            {
                "days": {
                    "2026-11-30": {
                        "screen_seconds": 3600.0,
                        "blink_cue": 12,
                        "move": 3,
                    }
                }
            }
        ),
        encoding="utf-8",
    )

    day = mod.StatsStore(path).get_day("2026-11-30")

    assert day["screen_seconds"] == 3600.0
    assert day["blink_cue"] == 12
    assert day["blink"] == 0
    assert day["posture_cue"] == 0
    assert day["posture_corrected"] == 0
    assert day["standing"] == 0
    assert set(mod.KIND_KEYS).issubset(day)


def test_vision_counts_survive_reload(store):
    """落盘后重开仍能读到视觉事件计数。"""
    store.record("posture_cue", count=7)
    store.record("standing", count=2)
    store.flush()

    assert mod.StatsStore(store.path).today()["posture_cue"] == 7
    assert mod.StatsStore(store.path).today()["standing"] == 2
