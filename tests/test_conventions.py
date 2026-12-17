"""約束事と解き方。正解表は「グループの本当の約束事 × 同じ解き方」で作られていること。"""
import json
import os

from evo import conventions as C
from evo import paths, tasks


def test_apply_ignores_unknown_keys_and_values():
    c = C.apply("ledger", {"unit": "thousand", "basis": "??", "color": "red"})
    assert c == {"basis": "as_is", "unit": "thousand", "period": "calendar"}


def test_ledger_by_hand():
    p = {"rows": [{"date": "2026-02-01", "taxable": True, "amount": 1100},
                  {"date": "2026-05-01", "taxable": False, "amount": 500},
                  {"date": "2027-02-01", "taxable": True, "amount": 2200}], "question": {"kind": "year"}}
    assert C.solve("ledger", p, C.apply("ledger", {}))["value"] == 1600                        # 暦年: 1100+500
    assert C.solve("ledger", p, C.apply("ledger", {"period": "fiscal_april"}))["value"] == 2700
    assert C.solve("ledger", p, C.apply("ledger", {"period": "fiscal_april", "basis": "tax_excl",
                                                   "unit": "thousand"}))["value"] == 500000 + 2000000


def test_tool_ask_default_and_date_format():
    p = {"api": "book_room", "given": {"room": "第2会議室", "date": "2026-11-05"}}
    assert C.solve("tool", p, C.apply("tool", {})) == {"action": "ask", "missing": ["attendees"]}
    a = C.solve("tool", p, C.apply("tool", {"on_missing": "default", "date_format": "slash"}))
    assert a == {"action": "call", "api": "book_room", "args": {"room": "第2会議室", "date": "2026/11/05", "attendees": 4}}


def test_ops_steps():
    p = {"core": ["pick:棚A-1", "place:出荷口"], "needs_record": True}
    assert C.solve("ops", p, C.apply("ops", {}))["steps"] == ["pick:棚A-1", "place:出荷口"]
    assert C.solve("ops", p, C.apply("ops", {"precheck": "scan", "closing": "report"}))["steps"] == \
        ["scan", "pick:棚A-1", "place:出荷口", "report"]


def test_same_ignores_key_and_missing_order():
    assert C.same({"action": "ask", "missing": ["b", "a"]}, {"missing": ["a", "b"], "action": "ask"})
    assert C.same({"value": "1500"}, {"value": 1500.0})
    assert not C.same(None, {"value": 1})


def test_explain_gives_minimal_relevant_lesson():
    p = {"rows": [{"date": "2026-06-01", "taxable": True, "amount": 1100}], "question": {"kind": "month", "month": "2026-06"}}
    applied = C.apply("ledger", {})
    lesson = C.explain("ledger", p, applied, {"value": 1000})
    assert lesson == {"basis": "tax_excl", "unit": "yen"}          # 月の問いなので period は効かない (含めない)
    assert C.explain("ledger", p, applied, {"value": 7}) == {}       # どの約束事でも出せない答え


def test_gold_is_reproduced_by_true_conventions():
    groups = json.load(open(paths.GROUPS_GOLD, encoding="utf-8"))["groups"]
    keys = json.load(open(paths.STREAM_KEYS, encoding="utf-8"))
    gold = json.load(open(paths.HOLDOUT_GOLD, encoding="utf-8"))
    for s in tasks.stream_names():
        for b in tasks.blocks(s):
            g = groups[b["group"]]
            for tid in b["task_ids"]:
                t = tasks.get(tid)
                assert C.same(C.solve(t["domain"], t["payload"], C.apply(t["domain"], g["conv"])), keys[tid]), tid
    for tid, v in gold.items():
        t = tasks.get(tid)
        g = groups[v["group"]]
        assert C.same(C.solve(t["domain"], t["payload"], C.apply(t["domain"], g["conv"])), v["answer"]), tid


def test_every_phrase_exists():
    for d, keys in C.DOMAINS.items():
        for k, vals in keys.items():
            for v in vals:
                assert (d, k, v) in C.PHRASES
    assert os.path.isfile(paths.APIS_PATH)
