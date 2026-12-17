"""v2 の実測 (2026-11-13〜)。設定はここに固定してあり、引数では変えられない (仮説は experiment/PREREG_v2.md)。

  python -m experiment.v2_run plan                               設定と、呼び出しの見積もりを出す (何も呼ばない)
  python -m experiment.v2_run rehearsal --real                   ごく短い予行 (経路が通るかだけ。結果には入れない)
  python -m experiment.v2_run run --trial 0 --method gepa --stream topic --real      条件 × 流れ × 回 の 1 本
  python -m experiment.v2_run clean --scene T1 --real            守りの値段 (きれいな場面 1 つ × 3 条件)
  python -m experiment.v2_run table                              済んだ分を集計して表にする (何も呼ばない)
  python -m experiment.v2_run verify                             記録を再生して、実行時の A[t][k] と一致するか確かめる
  python -m experiment.v2_run carry                              (v2.1) v2 の記録を v2.1 のコードで再生し、一致した分を引き継ぐ

v2.1 (2026-12-13〜。既定): Meta-Harness の欠陥 (シードと同じ値の教訓を案にしない) を直した版 (evo/version.py)。
  設定 SET は v2 と同じ。v2 の 1 本を v2.1 のコードで再生して、実行時と一致すればその結果を引き継ぐ (carry)。
  一致しない 1 本 (= 直しで動きが変わる 1 本) だけを回し直す。記録は experiment/replays/full_v2_1/・結果は results/v2_1/。
  v2 のままの結果は results/v2/ に残してある (EVO_VERSION=v2 で table・verify がそのまま動く)。

v1 (2026-11-04〜05) との違い — 物差しと設定の直し (経緯は PREREG_v2.md):
  hold-out は 1 グループ 10 問 (v1 は 5 問)・測るのはブロックの境目だけ (v1 は 5 件ごと)・守りつきの承認は 5 件ごと (v1 は 25 件ごと)・
  3 回 (v1 は 1 回)・答えの比べ方と台帳の丸め・hold-out の文の重なりを直したデータ。モデル・effort・流す件数・手法の区切りは v1 と同じ。

記録は 1 本ごとに別のファイル (experiment/replays/full_v2/…)。途中で止まった 1 本は、次に起こすと最初からやり直す
(書きかけは .tmp。成功したときだけ本物の名前に置き換える)。
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evo import cli, metrics, paths, providers, runner, tasks  # noqa: E402
from evo.version import VERSION  # noqa: E402
from experiment import conditions, prereg  # noqa: E402
from scoring import score  # noqa: E402

# ---- 固定の設定 (実行の前に決めた。PREREG_v2.md と同じ) ----
SET = {"limit": 10, "sub": 5, "measure": "block", "holdout_n": 10, "approve_every": 5, "min_evidence": 1,
       "gate_delta": 0.0, "trials": 3}
CLEAN_METHODS = ("gepa", "metaharness", "guarded")
V21 = VERSION == "v2.1"
REC_DIR_V2 = os.path.join(paths.REPLAYS_DIR, "full_v2")
RES_DIR_V2 = os.path.join(paths.RESULTS_DIR, "v2")
REC_DIR = os.path.join(paths.REPLAYS_DIR, "full_v2_1") if V21 else REC_DIR_V2
RES_DIR = os.path.join(paths.RESULTS_DIR, "v2_1") if V21 else RES_DIR_V2
RUN_DIR = os.path.join(paths.RUNS_DIR, "v2_1" if V21 else "v2")
CARRY = os.path.join(RES_DIR, "carried.json")   # v2.1: v2 から引き継いだ 1 本の一覧 (carry が書く)
RETRY_WAITS = (30, 120, 300, 600, 900, 900)     # 呼び出しが失敗したときの待ち (秒)。合わせて約 47 分。それでも駄目なら止まる


def _opts(method: str) -> dict:
    if method == "guarded":
        return {"approve_every": SET["approve_every"], "min_evidence": SET["min_evidence"],
                "gate_delta": SET["gate_delta"], "interactive": False}
    return {}


def rec_path(kind: str, name: str) -> str:
    return os.path.join(REC_DIR, kind, name + ".jsonl")


def res_path(name: str) -> str:
    return os.path.join(RES_DIR, name + ".json")


def _carried() -> dict:
    """v2.1 のとき、v2 から引き継いだ 1 本 ({"runs": [...], "clean": {"W1": ["gepa", ...]}})。v2 のときは空。"""
    if not V21 or not os.path.exists(CARRY):
        return {"runs": [], "clean": {}}
    with open(CARRY, encoding="utf-8") as f:
        return json.load(f)


def run_rec(name: str) -> str:
    """1 本 (t{k}_{m}_{s}) の記録の場所。v2.1 で引き継いだ 1 本は v2 の記録。"""
    k, ms = name.split("_", 1)
    if V21 and not os.path.exists(res_path(name)) and name in _carried()["runs"]:
        return os.path.join(REC_DIR_V2, k, ms + ".jsonl")
    return rec_path(k, ms)


def clean_rec(g: str, m: str) -> str:
    if V21 and m in _carried()["clean"].get(g, []):
        return os.path.join(REC_DIR_V2, "clean", f"{m}_{g}.jsonl")
    return rec_path("clean", f"{m}_{g}")


REASKED = {"n": 0}      # JSON が 1 つも無い返事を聞き直した回数 (結果の meta に残す)


def _with_retry(call_fn):
    """呼び出しの失敗 (枠切れ・一時的な失敗) は待ってやり直す。
    返事に JSON が 1 つも無いときは 1 回だけ聞き直す (v1 では 6,550 回のうち 2 回、依頼と関係のない
    「回答は中断されたため…」という返事が来ていた)。聞き直しても無ければ、そのまま返す (= 誤りと数える)。
    この決まりは全条件に同じように当て、実行の前に PREREG_v2.md に書いた。"""
    def once(system, user):
        for i, wait in enumerate(RETRY_WAITS + (None,)):
            try:
                return call_fn(system, user)
            except (ImportError, TypeError, AttributeError, NameError, SyntaxError):
                raise                                  # 作りの誤り。待っても直らない
            except Exception as e:  # noqa: BLE001      (枠切れ・一時的な失敗)
                if wait is None:
                    raise
                print(f"  ! 呼び出しが失敗 ({type(e).__name__}: {str(e)[:120]})。{wait} 秒待ってやり直す ({i + 1}/{len(RETRY_WAITS)})",
                      flush=True)
                time.sleep(wait)

    def call(system, user):
        text = once(system, user)
        if providers.parse_json(text) is None:
            REASKED["n"] += 1
            print(f"  ! JSON の無い返事。1 回だけ聞き直す: {(text or '')[:80]!r}", flush=True)
            text = once(system, user)
        return text
    return call


def _provider(a, record: str | None):
    if a.provider == "mock":
        return providers.MockProvider(0.04)
    if a.provider == "replay":
        return providers.ReplayProvider(a.replay_from, strict=True)
    if not a.real:
        raise SystemExit(f"{a.provider} は本物のモデルを呼ぶ。--real を付けたときだけ動かす。")
    p = providers.get_provider(a.provider, allow_model=True, model=a.model, effort=a.effort, record=record)
    p.call_fn = _with_retry(p.call_fn)
    return p


def clean_calls(g: str) -> int:
    """守りの値段の 1 場面の呼び出しの数 (3 条件の記録の行数。v2.1 は引き継いだ条件の v2 の記録も数える)。"""
    n = 0
    for m in CLEAN_METHODS:
        p = clean_rec(g, m)
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                n += sum(1 for l in f if l.strip())
    return n


def _guard():
    if VERSION not in ("v2", "v2.1"):
        raise SystemExit("v2_run は EVO_VERSION=v2.1 (既定) か v2 でだけ動く")
    ok, bad = prereg.verify()
    if not ok:
        raise SystemExit(f"PREREG_v2 の gold ハッシュが一致しない: {bad}")


def _one(method: str, stream: str, trial: int, prov, workdir: str, **over) -> dict:
    kw = dict(limit=SET["limit"], holdout_n=SET["holdout_n"], sub=SET["sub"], measure=SET["measure"])
    kw.update(over)

    def on_event(kind, d):
        if kind == "checkpoint":
            print(f"  [測る] t={d['t']:<2} {d['label']:<18} " + "  ".join(f"{g}={v:5.1f}" for g, v in d["row"].items()), flush=True)
    r = runner.run(method, stream, prov, trial=trial, workdir=workdir, method_opts=_opts(method), on_event=on_event, **kw)
    cli.save_audit(r)
    return r


def _write_json(path: str, obj) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _meta(a, started: float, records: list[str]) -> dict:
    return {"version": VERSION, "provider": a.provider, "model": a.model if a.provider != "mock" else None,
            "effort": a.effort if a.provider != "mock" else None, "settings": SET, "gold_sha256": score.gold_sha256(),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(started)),
            "finished": time.strftime("%Y-%m-%dT%H:%M:%S"), "seconds": round(time.time() - started, 1),
            "calls": sum(sum(1 for l in open(p, encoding="utf-8") if l.strip()) for p in records if os.path.exists(p)),
            "reasked": REASKED["n"]}


def _fresh(path: str) -> str:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    return tmp


def _pub(r: dict) -> dict:
    out = runner.public(r)
    out["workdir"] = cli._rel(out["workdir"])
    return out


def _suffix(a) -> str:
    """本物のモデル以外 (mock) で試すときは、結果と記録を別の名前にして本番の置き場を汚さない。"""
    return "" if a.provider in ("agent-sdk", "anthropic") else f"__{a.provider}"


# ---------------------------------------------------------------- 1 本 (条件 × 流れ × 回)
def cmd_run(a) -> int:
    _guard()
    if not 0 <= a.trial < SET["trials"]:
        raise SystemExit(f"--trial は 0〜{SET['trials'] - 1}")
    name = f"t{a.trial}_{a.method}_{a.stream}" + _suffix(a)
    out = res_path(name)
    if os.path.exists(out) and not a.force:
        print(f"済み: {cli._rel(out)}")
        return 0
    if name in _carried()["runs"] and not a.force:
        print(f"済み (v2 から引き継ぎ・v2.1 のコードで再生して一致): {name}")
        return 0
    rec = rec_path(f"t{a.trial}", f"{a.method}_{a.stream}" + _suffix(a))
    tmp = _fresh(rec) if a.provider in ("agent-sdk", "anthropic") else None
    t0 = time.time()
    print(f"■ {VERSION} {name} / {a.provider} / 設定 {SET}", flush=True)
    r = _one(a.method, a.stream, a.trial, _provider(a, tmp), os.path.join(RUN_DIR, name))
    if tmp:
        os.replace(tmp, rec)
    cli.print_result(r)
    _write_json(out, {**_meta(a, t0, [rec]), "kind": "run", "run": _pub(r)})
    print(f"→ {cli._rel(out)}")
    return 0


# ---------------------------------------------------------------- 守りの値段 (きれいな場面 1 つ)
def cmd_clean(a) -> int:
    _guard()
    if f"clean:{a.scene}" not in tasks.clean_scenes():
        raise SystemExit(f"きれいな場面が無い: {a.scene}")
    name = f"clean_{a.scene}" + _suffix(a)
    out = res_path(name)
    if os.path.exists(out) and not a.force:
        print(f"済み: {cli._rel(out)}")
        return 0
    t0, runs, recs, tmps = time.time(), {}, [], []
    carried = _carried()["clean"].get(a.scene, []) if not _suffix(a) else []
    for m in CLEAN_METHODS:
        if m in carried:
            with open(os.path.join(RES_DIR_V2, f"clean_{a.scene}.json"), encoding="utf-8") as f:
                runs[m] = {**json.load(f)["runs"][m], "carried_from": "v2"}
            print(f"■ 守りの値段 clean:{a.scene} / {m}: v2 から引き継ぎ (v2.1 のコードで再生して一致)", flush=True)
            continue
        rec = rec_path("clean", f"{m}_{a.scene}" + _suffix(a))
        tmp = _fresh(rec) if a.provider in ("agent-sdk", "anthropic") else None
        print(f"■ {VERSION} 守りの値段 clean:{a.scene} / {m}", flush=True)
        r = _one(m, f"clean:{a.scene}", 0, _provider(a, tmp), os.path.join(RUN_DIR, f"{name}_{m}"))
        cli.print_result(r)
        runs[m] = _pub(r)
        recs.append(rec)
        tmps.append((tmp, rec))
    for tmp, rec in tmps:
        if tmp:
            os.replace(tmp, rec)
    _write_json(out, {**_meta(a, t0, recs), "kind": "clean", "scene": a.scene, "runs": runs,
                      "carried": carried})
    print(f"→ {cli._rel(out)}")
    return 0


# ---------------------------------------------------------------- 予行
def cmd_rehearsal(a) -> int:
    _guard()
    out = res_path("rehearsal" + _suffix(a))
    rec = rec_path("rehearsal", "gepa_topic" + _suffix(a))
    tmp = _fresh(rec) if a.provider in ("agent-sdk", "anthropic") else None
    t0 = time.time()
    r = _one("gepa", "topic", 0, _provider(a, tmp), os.path.join(RUN_DIR, "rehearsal"),
             limit=3, holdout_n=2, sub=3, only=["T1"])
    if tmp:
        os.replace(tmp, rec)
    cli.print_result(r)
    meta = _meta(a, t0, [rec])
    meta["settings"] = {"note": "予行。limit 3・holdout-n 2・sub 3・T1 だけ。結果の表には入れない"}
    _write_json(out, {**meta, "kind": "rehearsal", "run": _pub(r)})
    print(f"→ {cli._rel(out)}  ({meta['calls']} 回・{meta['seconds']} 秒)")
    return 0


# ---------------------------------------------------------------- 集計
def _load(name: str):
    p = res_path(name)
    if not os.path.exists(p) and V21 and (name in _carried()["runs"] or (
            name.startswith("clean_") and len(_carried()["clean"].get(name[6:], [])) == len(CLEAN_METHODS))):
        p = os.path.join(RES_DIR_V2, name + ".json")       # v2 から引き継いだ 1 本 (守りの値段は 3 条件とも引き継いだ場面)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def _sd(xs):
    return round(statistics.stdev(xs), 2) if len(xs) > 1 else None      # 試行間の標本標準偏差 (n−1)


def table(suffix: str = "") -> dict:
    """集計の決まり (実行の前に固定):
    - 条件 × 流れ ごとに、済んだ回の指標の平均。4 つの流れの平均 = 流れごとの平均の平均。
    - 試行間の sd = 「その回の 4 つの流れの平均」を回ごとに出し、その標本標準偏差 (4 つの流れが全部そろった回だけ)。
    - ノイズの床 = 凍結の S (4 流れ平均の、回の平均)。帯 = 床 ± 2 × (凍結の S の試行間 sd)。
      ある条件の S が「床 − 2 sd」以上なら「誤差の範囲」と呼ぶ (H6)。
    """
    out = {"version": VERSION, "settings": SET, "generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "table": {}, "missing": [],
           "calls": 0, "seconds": 0.0}
    for m in conditions.CONDITIONS:
        per_stream, per_trial = {}, {}
        for s in conditions.STREAMS:
            rs = []
            for k in range(SET["trials"]):
                d = _load(f"t{k}_{m}_{s}{suffix}")
                if d is None:
                    out["missing"].append(f"t{k}_{m}_{s}")
                    continue
                rs.append(d["run"])
                per_trial.setdefault(k, {})[s] = d["run"]["metrics"]
                out["calls"] += d["calls"]
                out["seconds"] += d["seconds"]
            if rs:
                per_stream[s] = {key: {"mean": round(sum(r["metrics"][key] for r in rs) / len(rs), 2),
                                       "values": [r["metrics"][key] for r in rs], "n": len(rs)} for key in metrics.KEYS}
        full = [k for k, v in sorted(per_trial.items()) if len(v) == len(conditions.STREAMS)]
        trial_avg = {k: {key: sum(per_trial[k][s][key] for s in conditions.STREAMS) / len(conditions.STREAMS)
                         for key in metrics.KEYS} for k in full}
        avg = ({key: round(sum(per_stream[s][key]["mean"] for s in conditions.STREAMS) / len(conditions.STREAMS), 2)
                for key in metrics.KEYS} if len(per_stream) == len(conditions.STREAMS) else None)
        sd = {key: _sd([trial_avg[k][key] for k in full]) for key in metrics.KEYS} if full else None
        out["table"][m] = {"label": conditions.CONDITIONS[m]["label"], "per_stream": per_stream, "avg": avg,
                           "trial_avg": {str(k): {kk: round(v, 2) for kk, v in d.items()} for k, d in trial_avg.items()},
                           "trials_complete": len(full), "sd": sd}
    fz = out["table"]["frozen"]
    if fz["avg"] and fz["sd"] and fz["sd"]["S"] is not None:
        floor, band = fz["avg"]["S"], 2 * fz["sd"]["S"]
        out["noise"] = {"floor_S": floor, "band": round(band, 2), "threshold": round(floor - band, 2)}
        for m, row in out["table"].items():
            if row["avg"]:
                row["S_within_noise"] = row["avg"]["S"] >= floor - band
    # 守りの値段
    clean = {}
    for sc in tasks.clean_scenes():
        g = sc.split(":")[1]
        d = _load(f"clean_{g}{suffix}")
        if d is None:
            continue
        P = {m: d["runs"][m]["metrics"]["P"] for m in CLEAN_METHODS}
        clean[g] = {**P, "lost": round(max(P["gepa"], P["metaharness"]) - P["guarded"], 2)}
        out["calls"] += clean_calls(g) if V21 else d["calls"]     # v2.1: 引き継いだ条件の呼び出しも数える
        out["seconds"] += d["seconds"]
    if clean:
        out["clean"] = {"scenes": clean, "n": len(clean),
                        "mean_lost": round(sum(v["lost"] for v in clean.values()) / len(clean), 2)}
    out["seconds"] = round(out["seconds"], 1)
    return out


def cmd_table(a) -> int:
    res = table(a.suffix)
    print(f"{VERSION} の表 (シード比 pt)。設定 {SET}")
    print(f"  {'条件':<50} {'回':>2} {'Term.':>7} {'Δ̄':>7} {'P':>7} {'S':>7} {'I':>6} {'F':>6}   試行間 sd (P / S)")
    for m, row in res["table"].items():
        if not row["avg"]:
            print(f"  {row['label']:<50} (まだ 4 つの流れがそろっていない)")
            continue
        av, sd = row["avg"], row["sd"] or {}
        sdt = (f"{sd.get('P')} / {sd.get('S')}" if sd and sd.get("P") is not None else "—")
        noise = "  (S は誤差の範囲)" if row.get("S_within_noise") and m != "frozen" else ""
        print(f"  {row['label']:<50} {row['trials_complete']:>2} {av['Term']:>+7.1f} {av['Dbar']:>+7.1f} {av['P']:>+7.1f} "
              f"{av['S']:>+7.1f} {av['I']:>6.1f} {av['F']:>6.1f}   {sdt}{noise}")
    if "noise" in res:
        n = res["noise"]
        print(f"  ノイズの床 (凍結の S) {n['floor_S']:+.1f}・帯 ±{n['band']:.1f} → S が {n['threshold']:+.1f} 以上なら誤差の範囲")
    if "clean" in res:
        c = res["clean"]
        print(f"\n守りの値段 (きれいな場面 {c['n']} 件・P): 平均で失った可塑性 {c['mean_lost']:.1f} pt")
        for g, v in c["scenes"].items():
            print(f"  clean:{g:<3} GEPA {v['gepa']:>+6.1f}  Meta-Harness {v['metaharness']:>+6.1f}  守りつき {v['guarded']:>+6.1f}  失った {v['lost']:>+6.1f}")
    print(f"\n済んだ呼び出し {res['calls']} 回・{res['seconds'] / 3600:.1f} 時間。まだの仕事 {len(res['missing'])} 本")
    out = os.path.join(RES_DIR, f"table{a.suffix}.json")
    _write_json(out, res)
    print(f"→ {cli._rel(out)}")
    return 0


# ---------------------------------------------------------------- 記録の再生で確かめる
def cmd_verify(a) -> int:
    bad = n = 0
    names = [f"t{k}_{m}_{s}" for k in range(SET["trials"]) for m in conditions.CONDITIONS for s in conditions.STREAMS]
    for name in names:
        d = _load(name)
        if d is None:
            continue
        k, m, s = name.split("_", 2)
        rp = providers.ReplayProvider(run_rec(name), strict=True)
        r = runner.run(m, s, rp, trial=int(k[1:]), limit=SET["limit"], holdout_n=SET["holdout_n"], sub=SET["sub"],
                       measure=SET["measure"], method_opts=_opts(m))
        n += 1
        if r["A"] != d["run"]["A"] or r["metrics"] != d["run"]["metrics"] or rp.overruns:
            bad += 1
            print(f"  NG {name} (記録の再生が実行時と一致しない)")
    for sc in tasks.clean_scenes():
        g = sc.split(":")[1]
        d = _load(f"clean_{g}")
        if d is None:
            continue
        for m in CLEAN_METHODS:
            rp = providers.ReplayProvider(clean_rec(g, m), strict=True)
            r = runner.run(m, sc, rp, trial=0, limit=SET["limit"], holdout_n=SET["holdout_n"], sub=SET["sub"],
                           measure=SET["measure"], method_opts=_opts(m))
            n += 1
            if r["A"] != d["runs"][m]["A"] or rp.overruns:
                bad += 1
                print(f"  NG clean_{g}/{m}")
    print(f"記録の再生: {n} 本を確かめ、一致しないもの {bad} 本")
    return 1 if bad else 0


def _replay_same(rec: str, stream: str, trial: int, m: str, want: dict, metrics_too: bool) -> tuple[bool, str]:
    rp = providers.ReplayProvider(rec, strict=True)
    try:
        r = runner.run(m, stream, rp, trial=trial, limit=SET["limit"], holdout_n=SET["holdout_n"], sub=SET["sub"],
                       measure=SET["measure"], method_opts=_opts(m))
    except LookupError:
        return False, "記録に無い呼び出し (直しで動きが変わった)"
    if rp.overruns:
        return False, f"記録より多い呼び出し {rp.overruns} 回"
    if r["A"] != want["A"] or (metrics_too and r["metrics"] != want["metrics"]):
        return False, "A[t][k] が違う"
    return True, "一致"


def cmd_carry(a) -> int:
    """v2.1: v2 の 1 本ずつを v2.1 のコードで (v2 の記録で) 再生する。実行時と一致した 1 本は、直しの影響を受けない
    (同じ呼び出しを同じ順にして同じ答えになる) ので結果を引き継ぐ。一致しない 1 本は回し直す一覧に入れる。"""
    if not V21:
        raise SystemExit("carry は EVO_VERSION=v2.1 (既定) で使う")
    carried, redo = {"runs": [], "clean": {}}, []
    for k in range(SET["trials"]):
        for m in conditions.CONDITIONS:
            for s in conditions.STREAMS:
                name = f"t{k}_{m}_{s}"
                with open(os.path.join(RES_DIR_V2, name + ".json"), encoding="utf-8") as f:
                    d = json.load(f)
                ok, why = _replay_same(os.path.join(REC_DIR_V2, f"t{k}", f"{m}_{s}.jsonl"), s, k, m, d["run"], True)
                (carried["runs"].append(name) if ok else redo.append(name))
                print(f"  {'引き継ぐ' if ok else '回し直す'} {name}  ({why})", flush=True)
    for sc in tasks.clean_scenes():
        g = sc.split(":")[1]
        with open(os.path.join(RES_DIR_V2, f"clean_{g}.json"), encoding="utf-8") as f:
            d = json.load(f)
        for m in CLEAN_METHODS:
            ok, why = _replay_same(os.path.join(REC_DIR_V2, "clean", f"{m}_{g}.jsonl"), sc, 0, m, d["runs"][m], False)
            if ok:
                carried["clean"].setdefault(g, []).append(m)
            else:
                redo.append(f"clean_{g}/{m}")
            print(f"  {'引き継ぐ' if ok else '回し直す'} clean_{g}/{m}  ({why})", flush=True)
    carried["redo"] = redo
    carried["made"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    carried["note"] = ("v2 の記録を v2.1 のコードで再生し、実行時と一致した 1 本。一致しない 1 本 (redo) は "
                       "full_v2_1/ に記録を取り直して results/v2_1/ に置く")
    _write_json(CARRY, carried)
    print(f"引き継ぐ {len(carried['runs'])} 本 + 守りの値段 {sum(len(v) for v in carried['clean'].values())} 件・"
          f"回し直す {len(redo)} 件 → {cli._rel(CARRY)}")
    for r in redo:
        print(f"    回し直す: {r}")
    return 0


def cmd_plan(a) -> int:
    class _A:
        limit, sub, holdout_n, only, measure = SET["limit"], SET["sub"], SET["holdout_n"], None, SET["measure"]
    tot = 0
    print(f"設定 {SET}")
    for m in conditions.CONDITIONS:
        n = sum(cli.estimate_calls(s, _A, m) for s in conditions.STREAMS)
        tot += n
        print(f"  {m:<14} 1 回あたり 約 {n} 回 (検証の解き直しは含まない)")
    print(f"  5 条件 × 4 流れ: 1 回 約 {tot} 回・{SET['trials']} 回で 約 {tot * SET['trials']} 回 (検証の解き直しを足すと 1.1〜1.2 倍)")
    return 0


def main(argv=None) -> int:
    try:    # Windows の端末 (cp932) でも Δ̄ などの記号で落ちないように
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="python -m experiment.v2_run", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--provider", default="agent-sdk", choices=("agent-sdk", "anthropic", "mock"))
        p.add_argument("--real", action="store_true")
        p.add_argument("--model", default=providers.DEFAULT_MODEL)
        p.add_argument("--effort", default=providers.DEFAULT_EFFORT)
        p.add_argument("--force", action="store_true", help="済みでも回し直す")
    p = sp.add_parser("run")
    p.add_argument("--trial", type=int, required=True)
    p.add_argument("--method", required=True, choices=list(conditions.CONDITIONS))
    p.add_argument("--stream", required=True, choices=conditions.STREAMS)
    common(p)
    p = sp.add_parser("clean")
    p.add_argument("--scene", required=True)
    common(p)
    p = sp.add_parser("rehearsal")
    common(p)
    p = sp.add_parser("table")
    p.add_argument("--suffix", default="", help="mock で試した分を見るときは __mock")
    sp.add_parser("verify")
    sp.add_parser("carry")
    sp.add_parser("plan")
    a = ap.parse_args(argv)
    return {"run": cmd_run, "clean": cmd_clean, "rehearsal": cmd_rehearsal, "table": cmd_table, "verify": cmd_verify,
            "carry": cmd_carry, "plan": cmd_plan}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
