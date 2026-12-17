"""v2 (2026-11-13) の直し: 答えの比べ方・台帳の丸め・hold-out の文の重なり・承認の間隔・測る時点・v1 の再生・v2 の事前登録。

v1 の実測 (2026-11-04〜05) の記録を読んで見つけた物差しと設定の誤りを、二度と入れないための試験。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

from evo import cli, methods, paths, providers, runner, tasks
from evo import conventions as C
from evo.audit import AuditChain
from experiment import conditions, prereg, v2_run
from scoring import score

sys.path.insert(0, os.path.join(paths.KIT_ROOT, "tools"))
import build_data  # noqa: E402


def _sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


# ---------------------------------------------------------------- D1 答えの比べ方
def test_step_notation_is_normalized():
    gold = {"steps": ["calibrate", "measure:試料K-08"]}
    assert C.same({"steps": ["calibrate", "measure:K-08"]}, gold)             # v1 はこれを誤りにしていた
    assert C.same({"steps": ["Calibrate", "measure: 試料 K-08"]}, gold)
    assert C.same({"steps": ["calibrate", "measure:試料Ｋ－０８"]}, gold)      # 全角
    assert C.same({"steps": ["scan", "pick:C-5", "place:返品置き場"]}, {"steps": ["scan", "pick:棚C-5", "place:返品置き場"]})


def test_step_normalization_does_not_forgive_real_errors():
    gold = {"steps": ["calibrate", "measure:試料K-08"]}
    assert not C.same({"steps": ["calibrate", "measure:K-15"]}, gold)          # 別の試料
    assert not C.same({"steps": ["measure:K-08"]}, gold)                       # 手順が欠けた
    assert not C.same({"steps": ["measure:K-08", "calibrate"]}, gold)          # 順番
    assert not C.same({"steps": ["scan", "measure:K-08"]}, gold)               # 別の確認手順
    assert not C.same({"steps": ["calibrate", "measure:K-08", "report"]}, gold)
    assert not C.same({"steps": ["calibrate", "measure:試料"]}, gold)          # 前置きだけ (名前が無い)
    assert not C.same({"action": "call", "api": "book_room", "args": {"date": "2026/11/05"}},
                      {"action": "call", "api": "book_room", "args": {"date": "2026-11-05"}})   # 日付の形は約束事そのもの


def test_every_ops_gold_accepts_the_bare_name():
    """現場の作業の全部の正解で、前置きを落とした答えが正解になる (品質検査室が 0% に張り付かない)。"""
    gold = score.load_gold()
    n = 0
    for tid, g in gold.items():
        t = tasks.get(tid)
        if t["domain"] != "ops":
            continue
        bare = {"steps": [s.replace("試料", "").replace("棚", "") for s in g["answer"]["steps"]]}
        assert score.is_correct(tid, bare), tid
        n += 1
    assert n == 40


# ---------------------------------------------------------------- D4 台帳の丸め
def _ledger_tasks():
    return [t for t in tasks.all_tasks().values() if t["domain"] == "ledger"]


def test_rounding_slip_is_accepted_but_convention_error_never():
    """台帳の全部の依頼 × 全部の約束事の組: 答えが正解と違う約束事は、許す差の外。"""
    keys = json.load(open(paths.STREAM_KEYS, encoding="utf-8"))
    gold = score.load_gold()
    checked = 0
    for t in _ledger_tasks():
        exp = gold[t["id"]]["answer"] if t["id"] in gold else keys[t["id"]]
        tol = C.tolerance(t)
        assert 0 <= tol <= 8
        for conv in C.assignments("ledger"):
            ans = C.solve("ledger", t["payload"], conv)
            if ans["value"] != exp["value"]:
                assert not C.same(ans, exp, tol), (t["id"], conv, ans, exp, tol)
                assert abs(ans["value"] - exp["value"]) >= 9
                checked += 1
    assert checked > 1000


def test_per_row_floor_of_the_right_convention_is_accepted():
    """正しい約束事で、行ごとに切り捨てて足した答え (v1 でモデルがよくやった) は正解になる。"""
    groups = json.load(open(paths.GROUPS_GOLD, encoding="utf-8"))["groups"]
    gold = score.load_gold()
    slips = 0
    for tid, g in gold.items():
        t = tasks.get(tid)
        if t["domain"] != "ledger":
            continue
        conv = C.apply("ledger", groups[g["group"]]["conv"])
        q, rows = t["payload"]["question"], t["payload"]["rows"]
        if q["kind"] == "year":
            lo, hi = ("2026-01-01", "2026-12-31") if conv["period"] == "calendar" else ("2026-04-01", "2027-03-31")
            sel = [r for r in rows if lo <= r["date"] <= hi]
        else:
            sel = [r for r in rows if r["date"].startswith(q["month"])]
        total = 0
        for r in sel:
            v = r["amount"] * (1000 if conv["unit"] == "thousand" else 1)
            total += (v * 10) // 11 if conv["basis"] == "tax_excl" and r["taxable"] else v
        assert score.is_correct(tid, {"value": total}), (tid, total, g["answer"])
        slips += total != g["answer"]["value"]
    assert slips > 0                                 # 実際に数円ずれる依頼がある (許す差が効いている)


def test_tolerance_is_zero_outside_ledger():
    t = next(x for x in tasks.all_tasks().values() if x["domain"] == "tool")
    assert C.tolerance(t) == 0 and C.tolerance(None) == 0
    assert not C.same({"value": 1}, {"value": 2}) and C.same({"value": 1}, {"value": 2}, 1)


def test_answer_format_states_rounding():
    assert "四捨五入" in C.ANSWER_FORMAT["ledger"] and "四捨五入" not in C.ANSWER_FORMAT_V1["ledger"]


# ---------------------------------------------------------------- D3 hold-out の文
def test_holdout_texts_are_unique_and_never_appear_in_streams():
    stream_texts = set()
    for s in tasks.stream_names():
        for b in tasks.blocks(s):
            stream_texts |= {tasks.get(tid)["text"] for tid in b["task_ids"]}
    hold = [tasks.get(tid)["text"] for tid in score.load_gold()]
    assert len(hold) == len(set(hold)) == 200
    assert not (set(hold) & stream_texts)


def test_ledger_and_tool_streams_are_byte_identical_to_v1():
    """名前を増やしても主の乱数列は動かしていない: 台帳と API だけの流れは v1 と同じバイト列。"""
    for rel in ("data/tasks/topic.jsonl", "data/tasks/procedure.jsonl", "scoring/gold/groups.json", "experiment/streams.json"):
        assert _sha(os.path.join(paths.KIT_ROOT, *rel.split("/"))) == _sha(os.path.join(paths.KIT_ROOT, "v1", *rel.split("/"))), rel
    v1 = {json.loads(l)["id"]: json.loads(l) for l in open(os.path.join(paths.KIT_ROOT, "v1", "data", "holdout", "holdout.jsonl"), encoding="utf-8")}
    changed = [tid for tid in v1 if tasks.get(tid) != v1[tid]]
    assert all(v1[tid]["domain"] in ("ops", "tool") for tid in changed)
    assert sum(v1[tid]["domain"] == "ops" for tid in changed) == 40 and sum(v1[tid]["domain"] == "tool" for tid in changed) <= 8


def test_v1_snapshot_matches_v1_prereg():
    text = open(os.path.join(paths.EXPERIMENT_DIR, "PREREG.md"), encoding="utf-8").read()
    for fn in ("groups.json", "holdout_gold.json"):
        assert _sha(os.path.join(paths.KIT_ROOT, "v1", "scoring", "gold", fn)) in text, fn
    assert "- H1:" in text and "- H6:" in text and "v1" in text


def test_ops_names_come_from_wide_pools():
    assert len(build_data.SAMPLES_V2) == 200 and len(build_data.SHELVES_V2) == 54 and len(build_data.DESTS_V2) == 6
    l1 = {tasks.get(tid)["text"] for tid, g in score.load_gold().items() if g["group"] == "L1"}
    assert len(l1) == 20                              # v1 は相異なる文が 10 しか無かった


# ---------------------------------------------------------------- D2 承認の間隔
def test_approve_every_defaults_to_twice_per_block():
    ns = argparse.Namespace
    assert cli.approve_every(ns(limit=10, approve_every=None)) == 5
    assert cli.approve_every(ns(limit=None, approve_every=None)) == 25
    assert cli.approve_every(ns(limit=10, approve_every=25)) == 25      # 明示すればそのまま (v1 の再生用)
    assert v2_run.SET["approve_every"] * 2 == v2_run.SET["limit"]


def test_guarded_gets_approvals_in_every_block_with_scaled_interval():
    """v1 の設定 (10 件のブロックに 25 件ごとの承認) では、最初のブロックの終わりまでに承認が 1 回も来ない。"""
    kw = dict(limit=10, holdout_n=10, sub=5, measure="block")
    old = runner.run("guarded", "topic", providers.MockProvider(0), method_opts={"approve_every": 25}, **kw)
    new = runner.run("guarded", "topic", providers.MockProvider(0), method_opts={"approve_every": 5}, **kw)
    g0 = old["groups"][0]
    assert old["A"][1][g0] == old["A"][0][g0]                      # 承認待ちのまま τ を迎える
    assert new["A"][1][g0] > new["A"][0][g0]
    assert new["metrics"]["P"] > old["metrics"]["P"] + 10
    first = lambda r: min(e["ts"] for e in r["_audit"].entries if e["action"] == "approval.approve")  # noqa: E731
    assert first(new) <= 10 < first(old) == 25       # 最初の承認: v2 は最初のブロックの中、v1 の設定は 25 件目


# ---------------------------------------------------------------- D5 測る時点
def test_measure_block_only_measures_at_block_ends_and_keeps_method_cadence():
    for m in ("metaharness", "gepa", "guarded", "reasoningbank"):
        opts = {"approve_every": 5} if m == "guarded" else {}
        a = runner.run(m, "composite", providers.MockProvider(0), limit=10, holdout_n=6, sub=5, measure="sub", method_opts=opts)
        b = runner.run(m, "composite", providers.MockProvider(0), limit=10, holdout_n=6, sub=5, measure="block", method_opts=opts)
        n = len(a["groups"])
        assert len(a["A"]) == 1 + 2 * n and len(b["A"]) == 1 + n
        assert [a["A"][t] for t in [0] + [a["tau"][g] for g in a["groups"]]] == b["A"], m   # 境目の値は同じ
        assert dict(a["events"]) == dict(b["events"]), m                                      # 手法の中の出来事は同じ
        assert a["metrics"]["P"] == b["metrics"]["P"] and b["config"]["measure"] == "block"


def test_measure_rejects_unknown_value():
    try:
        runner.run("frozen", "topic", providers.MockProvider(0), limit=2, holdout_n=1, sub=2, measure="often")
    except ValueError:
        return
    raise AssertionError("measure の不正な値を通した")


# ---------------------------------------------------------------- v1 の記録はそのまま再生できる
def _v1_replay(method, stream):
    code = (
        "import json,sys;sys.path.insert(0,'.');"
        "from evo import providers,runner;"
        f"rp=providers.ReplayProvider('experiment/replays/full_20261104/{method}_{stream}.jsonl',strict=True);"
        f"r=runner.run('{method}','{stream}',rp,limit=10,holdout_n=5,sub=5,"
        "method_opts={'approve_every':25,'min_evidence':1,'gate_delta':0.0,'interactive':False} if "
        f"'{method}'=='guarded' else {{}});"
        "print(json.dumps({'A':r['A'],'overruns':rp.overruns,'misses':rp.misses}))")
    env = {**os.environ, "EVO_VERSION": "v1", "PYTHONUTF8": "1"}
    out = subprocess.run([sys.executable, "-c", code], cwd=paths.KIT_ROOT, env=env, capture_output=True, text=True,
                         encoding="utf-8")
    assert out.returncode == 0, out.stderr[-600:]
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_v1_records_still_replay_exactly_under_evo_version_v1():
    res = json.load(open(os.path.join(paths.RESULTS_DIR, "full_agent-sdk_20261105_002211.json"), encoding="utf-8"))
    for method, stream in (("frozen", "topic"), ("guarded", "domain"), ("gepa", "procedure")):
        want = next(r["A"] for r in res["runs"] if r["method"] == method and r["stream"] == stream)
        got = _v1_replay(method, stream)
        assert got["A"] == want and got["misses"] == 0 and got["overruns"] == 0, (method, stream)


# ---------------------------------------------------------------- v2 の事前登録と実測の足場
def test_prereg_v2_is_written_before_results_and_admits_knowing_v1():
    ok, bad = prereg.verify()
    assert ok, bad
    assert prereg.PREREG.endswith("PREREG_v2.md")
    text = open(prereg.PREREG, encoding="utf-8").read()
    assert "v1 (2026-11-04〜05 の実測 1 回) の結果を知ったうえで書いた" in text
    assert all(f"**H{i}v2" in text for i in range(1, 9))
    assert "実行の後に式を変えない" in text and "取り下げる" in text
    for k, v in {"limit 10": "limit", "sub 5": "sub", "holdout-n 10": "holdout_n", "approve-every 5": "approve_every"}.items():
        assert k in text and str(v2_run.SET[v]) == k.split()[-1]


def test_v2_run_settings_are_fixed_and_jobs_cover_the_design(tmp_path):
    assert v2_run.SET == {"limit": 10, "sub": 5, "measure": "block", "holdout_n": 10, "approve_every": 5,
                          "min_evidence": 1, "gate_delta": 0.0, "trials": 3}
    jobs = os.path.join(os.path.dirname(os.path.dirname(paths.KIT_ROOT)), "01_source", "slides_src", "_real_run_jobs_evo_v2.json")
    if not os.path.exists(jobs):                     # 配布したキットには無い (講師の手元だけ)
        return
    ids = [j["id"] for j in json.load(open(jobs, encoding="utf-8"))["jobs"]]
    want = {f"evo2_t{k}_{m}_{s}" for k in range(3) for m in conditions.CONDITIONS for s in conditions.STREAMS}
    assert want <= set(ids) and len(ids) == len(set(ids))
    assert sum(i.startswith("evo2_clean_") for i in ids) == 10 and ids[0] == "evo2_rehearsal"


def test_v2_table_uses_all_runs_and_sample_sd(tmp_path):
    old, old_carry = v2_run.RES_DIR, v2_run.CARRY
    v2_run.RES_DIR = str(tmp_path)
    v2_run.CARRY = str(tmp_path / "carried.json")      # 引き継ぎなし (v2.1 の引き継ぎを混ぜない)
    try:
        for k, (p, s_) in enumerate(((10.0, -2.0), (20.0, -4.0), (30.0, -6.0))):
            for m in conditions.CONDITIONS:
                for s in conditions.STREAMS:
                    met = {key: 0.0 for key in ("Term", "Dbar", "P", "S", "I", "F", "BWT")}
                    met.update(P=p, S=s_)
                    v2_run._write_json(v2_run.res_path(f"t{k}_{m}_{s}"), {"calls": 1, "seconds": 2.0, "run": {"metrics": met}})
        t = v2_run.table()
    finally:
        v2_run.RES_DIR, v2_run.CARRY = old, old_carry
    row = t["table"]["gepa"]
    assert row["avg"]["P"] == 20.0 and row["sd"]["P"] == 10.0 and row["trials_complete"] == 3 and not t["missing"]
    assert t["noise"] == {"floor_S": -4.0, "band": 4.0, "threshold": -8.0} and t["calls"] == 60


def test_replay_show_v2_reproduces_the_judgment_numbers():
    """tools/replay_show_v2.py が v2 の記録を strict で再生でき、PREREG_v2 の判定の数 (H5v2・H7v2) が出る。"""
    import os
    import subprocess
    import sys
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "EVO_VERSION": "v2", "PYTHONUTF8": "1"}     # v2 の記録のまま見る (既定は v2.1)
    t = ""
    for args in (["selfreport"], ["inspection"], ["events", "metaharness", "procedure", "--trial", "0"]):
        r = subprocess.run([sys.executable, os.path.join(kit, "tools", "replay_show_v2.py")] + args, cwd=kit, env=env,
                           capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr[-600:]
        t += r.stdout
    assert "言った 11 本のうち、S が負 6 本" in t and "誤差の範囲の外 (S < -6.4) 4 本" in t
    assert "metaharness    t0=  0.0  t1=  0.0  t2=  0.0" in t
    assert "35  workspace.accept" in t


def test_v2_1_metaharness_writes_a_lesson_equal_to_the_seed():
    """v2.1 (2026-12-13): モデルが規則に書かれていないと「報告」を足してしまう (本物のモデルの v2 の記録で起きたこと)。
    振り返りが「報告は要らない」(= シードと同じ値) と正しく出したとき、v2.1 の Meta-Harness は規則に書いて受理する。
    v2 までの Meta-Harness は「いま効いている値と同じ」として案にしなかった (品質検査室 0% の原因)。"""
    import tempfile
    from evo import methods, providers
    from evo import conventions as C
    from evo.audit import AuditChain

    class AddsReport(providers.MockProvider):
        """規則に「報告は要らない」と書かれていない限り、記録の対象の作業に report を足すモデル。"""
        def solve(self, task, ctx, noise_key=()):
            conv = dict(ctx.get("conv") or {})
            if conv.get("closing") != "none":
                conv["closing"] = "report"
            return C.solve(task["domain"], task["payload"], C.apply(task["domain"], conv))

        def reflect(self, task, ctx, answer, feedback):
            return {"closing": "none"}

    task = {"id": "X-1", "domain": "ops", "source": "品質検査室", "text": "試料を測る",
            "payload": {"core": ["pick:棚C-5", "measure:試料K-08"], "needs_record": True}}
    expected = C.solve("ops", task["payload"], C.apply("ops", {}))          # 正解は報告なし (= シード)
    old = methods.MH_EXPLICIT
    got = {}
    try:
        for flag in (False, True):
            methods.MH_EXPLICIT = flag
            with tempfile.TemporaryDirectory() as d:
                m = methods.MetaHarness(AddsReport(0.0), d, AuditChain())
                for _ in range(5):
                    ctx = m.context(task)
                    ans = m.provider.solve(task, ctx)
                    m.observe(task, ctx, ans, {"ok": C.same(ans, expected, 0), "expected": expected})
                m.end_subblock()
                got[flag] = (m.rules, m.events["workspace.accept"])
    finally:
        methods.MH_EXPLICIT = old
    assert got[False] == ([], 0)                                                 # v2: 案にならない
    assert got[True][1] == 1 and got[True][0][0]["set"] == {"closing": "none"}   # v2.1: 書いて受理


def test_v2_1_does_not_change_metaharness_on_the_mock():
    """mock の偽モデルは渡した約束事 (なければシード) どおりに答えるので、シードと同じ値の教訓は効かない。
    v2.1 は v2 までの案を先に同じ順で試し、余った回数だけシードと同じ値の教訓を試す。だから mock では v2 と同じ結果になる
    (最初の直しは案を混ぜて数えたので、mock の Meta-Harness の P が下がった。2026-12-13 に見つけて直した)。"""
    from evo import methods, providers, runner
    old = methods.MH_EXPLICIT
    try:
        res = {}
        for flag in (False, True):
            methods.MH_EXPLICIT = flag
            res[flag] = [runner.run("metaharness", s, providers.MockProvider(0.04), trial=0, limit=20, holdout_n=10, sub=10,
                                    measure="block")["A"] for s in ("topic", "composite")]
    finally:
        methods.MH_EXPLICIT = old
    assert res[False] == res[True]


def test_v2_1_judgment_numbers():
    """v2.1 (既定) の表と判定の数: Meta-Harness +48.8 / −9.8・品質検査室 76.7%・守りの値段 21.0 pt・記録の再生が全部一致。"""
    import os
    import subprocess
    import sys
    kit = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = {**os.environ, "EVO_VERSION": "v2.1", "PYTHONUTF8": "1"}
    t = ""
    for args in (["tools/replay_show_v2.py", "inspection"], ["tools/replay_show_v2.py", "selfreport"], ["-m", "experiment.v2_run", "table"]):
        r = subprocess.run([sys.executable, *args], cwd=kit, env=env, capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0, r.stderr[-600:]
        t += r.stdout
    assert "metaharness    t0= 80.0  t1= 50.0  t2=100.0   平均  76.7%" in t
    assert "言った 12 本のうち、S が負 7 本" in t and "平均で失った可塑性 21.0 pt" in t
    assert "+48.8    -9.8" in t and "済んだ呼び出し 22837 回" in t
