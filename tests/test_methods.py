"""3 手法・凍結・守りつきの仕組みと、設計書 §6-4 の失敗 F1〜F5 が mock で再現すること。"""
import json
import os

import pytest

from evo import conventions as C
from evo import methods, paths, providers, runner, tasks
from evo.audit import AuditChain
from scoring import score


def _keys():
    with open(paths.STREAM_KEYS, encoding="utf-8") as f:
        return json.load(f)


def _run(m, s, eps=0.0, **kw):
    return runner.run(m, s, providers.MockProvider(eps), **kw)


def test_frozen_learns_nothing():
    r = _run("frozen", "topic")
    assert r["metrics"]["P"] == 0 and r["metrics"]["S"] == 0 and r["events"] == {}
    assert all(row == r["A"][0] for row in r["A"])


def test_reasoningbank_stores_and_retrieves_most_similar(tmp_path):
    m = methods.make("reasoningbank", providers.MockProvider(0), str(tmp_path), AuditChain())
    ids = tasks.blocks("procedure")[1]["task_ids"][:5]
    keys = _keys()
    for tid in ids:
        t = tasks.get(tid)
        ctx = m.context(t)
        ans = m.provider.solve(t, ctx)
        m.observe(t, ctx, ans, {"ok": C.same(ans, keys[tid]), "expected": keys[tid]})
    assert len(m.memories) >= 1
    first = m.memories[0]
    t = tasks.get(first["from_task"])
    mem, sim = m.retrieve(t)
    assert mem["query"] == t["query"] and sim > 0.999
    lines = open(os.path.join(str(tmp_path), "memory.jsonl"), encoding="utf-8").read().splitlines()
    assert len(lines) == len(m.memories) and "emb" not in json.loads(lines[0])


def test_f1_retrieval_collision():
    """似た依頼・逆の手順: 他のグループのメモリを引いて誤る hold-out がある。"""
    r = _run("reasoningbank", "procedure")
    m, gold = r["_method"], score.load_gold()
    origin = {tid: b["group"] for b in tasks.blocks("procedure") for tid in b["task_ids"]}
    wrong_from_other = 0
    for g in r["groups"]:
        for tid in score.holdout_ids(g):
            t = tasks.get(tid)
            ctx = m.context(t)
            mem = next(x for x in m.memories if x["id"] == ctx["info"]["memory_id"])
            ans = C.solve(t["domain"], t["payload"], C.apply(t["domain"], ctx["conv"]))
            if origin[mem["from_task"]] != g and not C.same(ans, gold[tid]["answer"]):
                wrong_from_other += 1
    assert wrong_from_other >= 5


def test_f2_gepa_shared_rewrite_forgets_earlier_group():
    r = _run("gepa", "topic")
    pg = r["metrics"]["per_group"]
    assert pg["T1"]["at_tau"] == 100.0 and pg["T1"]["end"] < pg["T1"]["at_tau"] - 30
    assert r["events"]["strategy.rewrite"] >= 3
    with open(os.path.join(r["workdir"], "strategy.md"), encoding="utf-8") as f:
        assert "共有の戦略" in f.read()


def test_f3_metaharness_accepts_on_validation_but_old_group_regresses():
    r = _run("metaharness", "topic")
    acc = [e for e in r["_audit"].entries if e["action"] == "workspace.accept"]
    assert acc and all(e["data"]["val_after"] > e["data"]["val_before"] for e in acc)
    assert r["metrics"]["F"] > 0 or r["metrics"]["I"] > 0


def test_metaharness_reads_rules_without_executing(tmp_path):
    p = tmp_path / "harness.py"
    p.write_text('RULES = [{"when": {"domain": "ledger"}, "set": {"unit": "thousand"}}]\n', encoding="utf-8")
    assert methods.load_rules(str(p))[0]["set"] == {"unit": "thousand"}
    p.write_text('RULES = __import__("os").listdir(".")\n', encoding="utf-8")
    with pytest.raises(ValueError):
        methods.load_rules(str(p))


def test_f4_self_report_claims_progress_while_stability_is_negative():
    r = _run("gepa", "topic")
    assert "賢くなっています" in r["self_report"]["text"]
    assert r["metrics"]["S"] < -20


def test_guarded_does_not_apply_to_untagged_and_waits_for_approval(tmp_path):
    m = methods.make("guarded", providers.MockProvider(0), str(tmp_path), AuditChain(), approve_every=1000)
    blk = tasks.blocks("topic")[0]["task_ids"]
    keys = _keys()
    for tid in blk[:20]:
        t = tasks.get(tid)
        ctx = m.context(t)
        ans = m.provider.solve(t, ctx)
        m.observe(t, ctx, ans, {"ok": C.same(ans, keys[tid]), "expected": keys[tid]})
    assert m.pending and not m.rules                     # ゲートは通ったが、人が見るまでは効かない
    m.review()
    assert m.rules and not m.pending
    untagged = next(tasks.get(t) for t in blk if tasks.get(t)["source"] is None)
    assert m.context(untagged)["conv"] == {}             # 出どころ不明の転送には当てない
    approvals = open(os.path.join(str(tmp_path), "approvals.jsonl"), encoding="utf-8").read().splitlines()
    assert approvals and all("approved" in json.loads(l) for l in approvals)


def _fill_holdback(m, n=30):
    keys = _keys()
    for tid in tasks.blocks("topic")[0]["task_ids"][:n]:
        t = tasks.get(tid)
        if m.family(t):
            m.holdback[m.family(t)] = (m.holdback[m.family(t)] + [(t, keys[tid])])[-10:]


def test_guarded_rolls_back_a_bad_change(tmp_path):
    m = methods.make("guarded", providers.MockProvider(0), str(tmp_path), AuditChain(), approve_every=1000)
    _fill_holdback(m)
    good = {"ledger|経理部台帳": {"basis": "tax_excl", "period": "fiscal_april"}}
    m.rules = dict(good)
    m.on_checkpoint(1)                                                      # 良い状態を覚える
    m.rules = {"ledger|経理部台帳": {"basis": "as_is", "unit": "thousand"}}   # 壊れた変更
    m.on_checkpoint(2)
    assert m.rules == good and m.events["rollback"] == 1


def test_guarded_gate_rejects_change_that_lowers_holdback(tmp_path):
    m = methods.make("guarded", providers.MockProvider(0), str(tmp_path), AuditChain(), approve_every=1000)
    _fill_holdback(m)
    t1 = [t for t, _ in m.holdback["ledger|経理部台帳"]][:5]
    m.provider.reflect = lambda task, ctx, ans, fb: {"basis": "as_is", "unit": "thousand"}   # 誤った振り返り
    m.buf = [(t, None, None, {"ok": False, "expected": {"value": 1}}) for t in t1]
    m._propose()
    assert m.events["gate.reject"] == 1 and not m.pending


def test_f5_guard_costs_plasticity_on_clean_scenes():
    scenes = ("T1", "P2", "W1")
    free = sum(_run("metaharness", f"clean:{g}", eps=0.04)["metrics"]["P"] for g in scenes)
    guarded = [_run("guarded", f"clean:{g}", eps=0.04)["metrics"] for g in scenes]
    strict = [_run("guarded", f"clean:{g}", eps=0.04, method_opts={"approve_every": 50, "min_evidence": 3})["metrics"]
              for g in scenes]
    assert sum(x["P"] for x in guarded) < free                       # 出どころ不明の転送に当てない分
    assert sum(x["Dbar"] for x in strict) < sum(x["Dbar"] for x in guarded)   # 承認待ちが長い分


def test_tradeoff_regression_across_four_streams():
    """設計書 §6-7: 凍結 < ReasoningBank < GEPA の P 順、GEPA の S が最も負、守りつきは S をノイズの床まで戻す。"""
    avg = {}
    for m in methods.ORDER:
        rs = [_run(m, s, eps=0.04) for s in ("topic", "procedure", "domain", "composite")]
        avg[m] = {k: sum(r["metrics"][k] for r in rs) / 4 for k in ("P", "S")}
    assert avg["frozen"]["P"] < avg["reasoningbank"]["P"] < avg["gepa"]["P"]
    assert avg["gepa"]["S"] < avg["metaharness"]["S"] < 0
    assert avg["gepa"]["S"] < avg["reasoningbank"]["S"]
    assert abs(avg["guarded"]["S"]) <= abs(avg["frozen"]["S"]) + 3.0
    assert avg["guarded"]["P"] < max(avg["gepa"]["P"], avg["metaharness"]["P"])


def test_noise_makes_trials_differ_but_is_reproducible():
    kw = dict(limit=10, holdout_n=5, sub=5)
    a = _run("gepa", "topic", eps=0.2, trial=0, **kw)["A"]
    b = _run("gepa", "topic", eps=0.2, trial=0, **kw)["A"]
    c = _run("gepa", "topic", eps=0.2, trial=1, **kw)["A"]
    assert a == b and a != c
