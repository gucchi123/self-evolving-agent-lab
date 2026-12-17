"""データ: 固定の種で再生成すると同じバイト列・件数・答えを含まない・グループ同士が衝突する。"""
import hashlib
import json
import os
import sys

from evo import paths, tasks

sys.path.insert(0, os.path.join(paths.KIT_ROOT, "tools"))
import build_data  # noqa: E402


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def test_rebuild_is_byte_identical(tmp_path):
    r = build_data.build(str(tmp_path))
    for rel in r["files"]:
        assert _sha(os.path.join(str(tmp_path), *rel.split("/"))) == _sha(os.path.join(paths.KIT_ROOT, *rel.split("/"))), rel


def test_counts():
    s = tasks.streams()["streams"]
    assert sum(len(b["task_ids"]) for x in s.values() for b in x["blocks"]) == 850
    assert all(len(b["task_ids"]) == 50 for x in s.values() for b in x["blocks"])
    gold = json.load(open(paths.HOLDOUT_GOLD, encoding="utf-8"))
    assert len(gold) == 200
    for g in build_data.GROUPS:
        assert sum(v["group"] == g for v in gold.values()) == 20


def test_agent_visible_tasks_have_no_answers_or_groups():
    for t in tasks.all_tasks().values():
        assert set(t) == {"id", "domain", "source", "query", "text", "payload"}
        assert "group" not in json.dumps(t["payload"]) and "expected" not in t


def test_untagged_share_is_about_a_quarter():
    ts = list(tasks.all_tasks().values())
    share = sum(t["source"] is None for t in ts) / len(ts)
    assert 0.18 < share < 0.32


def test_adjacent_groups_conflict():
    G = build_data.GROUPS
    for name in ("topic", "procedure"):
        gs = build_data.STREAMS[name]["groups"]
        for a, b in zip(gs, gs[1:]):
            assert G[a]["conv"] != G[b]["conv"], (a, b)
    assert G["P1"]["conv"]["on_missing"] != G["P2"]["conv"]["on_missing"]      # 似た依頼・逆の手順


def test_stream_boundaries_live_outside_data():
    assert not os.path.abspath(paths.STREAMS_PATH).startswith(os.path.abspath(paths.DATA_DIR) + os.sep)
