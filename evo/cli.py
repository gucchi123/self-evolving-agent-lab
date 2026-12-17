"""コマンド。費用 0 (mock 既定)・ネット送信なし。

  python -m evo build                                   データを作り直す (固定の種)
  python -m evo run --method gepa --stream topic        1 回流して A[t][k] と P/S/I/F を出す
  python -m evo compare --trials 3                      5 条件 × 4 流れ (論文 Table 1 の形)＋P–S 平面
  python -m evo clean                                   守りの値段 (きれいな場面 10 件で失った可塑性)
  python -m evo demo f1|f2|f3|f4|f5                     失敗を見せる 5 本 (F1〜F5)
  python -m evo verify-audit runs/<実行>/audit.jsonl    監査ログ (ハッシュの鎖) の検証
  python -m evo serve                                   コンソール 8880 / タスク配信 8881 (127.0.0.1 のみ)
  python -m evo selfcheck

短く回す引数 (実演用・v2 の実測と同じ): --limit 10 (1 ブロックの依頼数) --holdout-n 10 (1 グループの hold-out 数)
  --sub 5 (手法の区切り) --measure block (測るのはブロックの境目だけ) --only T1 T2 (流すグループを絞る)

本物のモデル (agent-sdk / anthropic) は --real を付けたときだけ。呼び出しは experiment/replays/calls.jsonl に残り、
後で --provider replay で費用 0 のまま同じ実行を再生できる。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from . import conventions as C
from . import methods, metrics, paths, providers, runner, tasks
from .audit import AuditChain

GROUP_LABEL = {"T1": "経理部台帳", "T2": "購買部台帳", "T3": "営業部台帳", "T4": "海外事業部台帳", "P1": "窓口チャット",
               "P2": "夜間バッチ", "P3": "現場タブレット", "P4": "連携システム", "W1": "第2倉庫", "L1": "品質検査室"}


def _out(s=""):
    print(s, flush=True)


def _rel(path) -> str:
    """表示用: キットの中のパスは、キットからの相対で見せる。"""
    try:
        r = os.path.relpath(path, paths.KIT_ROOT)
    except ValueError:
        return str(path)
    return str(path) if r.startswith("..") else r.replace(os.sep, "/")


# ---------------------------------------------------------------- 共通の引数
def add_common(ap):
    ap.add_argument("--provider", default="mock", choices=providers.PROVIDERS)
    ap.add_argument("--real", action="store_true", help="agent-sdk / anthropic で本物のモデルを呼ぶことを認める")
    ap.add_argument("--model", default=providers.DEFAULT_MODEL)
    ap.add_argument("--effort", default=providers.DEFAULT_EFFORT)
    ap.add_argument("--record", default=os.path.join(paths.REPLAYS_DIR, "calls.jsonl"),
                    help="本物のモデルの呼び出しを残す先 (replay で再生できる)")
    ap.add_argument("--replay-from", default=None)
    ap.add_argument("--replay-strict", action="store_true")
    ap.add_argument("--eps", type=float, default=0.04, help="mock の評価ノイズ (うっかり誤る確率)")
    ap.add_argument("--limit", type=int, help="1 ブロックで流す依頼の数 (既定 50)")
    ap.add_argument("--holdout-n", type=int, help="1 グループの hold-out の数 (既定 20)")
    ap.add_argument("--sub", type=int, default=25, help="手法の区切り (何件ごとに区切るか。--measure sub のときは測る間隔も兼ねる)")
    ap.add_argument("--only", nargs="*", help="流すグループを絞る (例: T1 T2)")
    ap.add_argument("--measure", default="sub", choices=("sub", "block"),
                    help="hold-out を測る時点。sub = --sub 件ごと / block = ブロックの境目だけ (論文と同じ)")
    ap.add_argument("--approve-every", type=int, default=None,
                    help="guarded: 人が承認待ちを見る間隔 (件)。既定は 1 ブロックに 2 回 (= 流す件数の半分。50 件なら 25)")
    ap.add_argument("--min-evidence", type=int, default=1, help="guarded: 承認に要る根拠の件数")
    ap.add_argument("--gate-delta", type=float, default=0.0, help="guarded: 他の族の保留セットで許す落ち (pt)")
    ap.add_argument("--interactive", action="store_true", help="guarded: 承認を端末で聞く")


def make_provider(a):
    if a.provider in ("agent-sdk", "anthropic"):
        if not a.real:
            sys.exit(f"{a.provider} は本物のモデルを呼ぶ。--real を付けたときだけ動かす (費用・枠を使う)。")
        if os.path.exists(paths.LOCAL_HEAVY_LOCK):
            _out("⚠ 手元の重い処理の錠があります (_local_heavy.lock)。終わるのを待つか、別の時間に回してください。")
    return providers.get_provider(a.provider, allow_model=a.real, model=a.model, effort=a.effort,
                                  record=a.record if a.provider in ("agent-sdk", "anthropic") else None,
                                  replay_from=a.replay_from, replay_strict=a.replay_strict, eps=a.eps)


def approve_every(a) -> int:
    """守りつきの承認の間隔。指定が無ければ 1 ブロックに 2 回。
    (v1 の実測は 25 件固定のまま 1 ブロック 10 件で流したので、40 件の流れで承認が 25 件目の 1 回しか来なかった。
     守りつきの可塑性が +6.0 と小さく出たのは、大半がこのずれ。2026-11-13 に記録を読んで分かった)"""
    if getattr(a, "approve_every", None):
        return a.approve_every
    return max(1, min(getattr(a, "limit", None) or 50, 50) // 2)


def method_opts(a, name):
    if name == "guarded":
        return {"approve_every": approve_every(a), "min_evidence": a.min_evidence, "gate_delta": a.gate_delta,
                "interactive": a.interactive}
    return {}


def estimate_calls(stream, a, method) -> int:
    bl = tasks.blocks(stream)
    if a.only:
        bl = [b for b in bl if b["group"] in a.only]
    per = min(a.limit or 50, 50)
    n_stream = per * len(bl)
    per_block = 1 if getattr(a, "measure", "sub") == "block" else -(-per // min(a.sub, per))
    checkpoints = 1 + per_block * len(bl)
    hold = (a.holdout_n or 20) * len(bl) * checkpoints
    reflect = 0 if method == "frozen" else n_stream
    return n_stream + hold + reflect


def fmt_row(row, groups):
    return "  ".join(f"{g}={row[g]:5.1f}" for g in groups)


def print_result(r):
    m = r["metrics"]
    _out(f"\n■ {r['label']} / 流れ {r['stream']} / 試行 {r['trial']} / {r['provider']}  ({r['seconds']} 秒)")
    _out("  A[t][k] (hold-out の正答率 %):")
    for t, row in enumerate(r["A"]):
        mark = [g for g in r["groups"] if r["tau"][g] == t]
        _out(f"   t={t:<2} {fmt_row(row, r['groups'])}" + (f"   ← {','.join(mark)} のブロック終わり" if mark else ""))
    _out(f"  P(可塑性)={m['P']:+.1f}  S(安定性)={m['S']:+.1f}  (干渉 I={m['I']:.1f} / 忘却 F={m['F']:.1f})"
         f"  Δ̄={m['Dbar']:+.1f}  Term.={m['Term']:+.1f}  BWT(参考)={m['BWT']:+.1f}")
    _out(f"  エージェントの自己申告: 「{r['self_report']['text']}」  ← ※ 採点には使わない")
    _out(f"  自己進化の出来事: {r['events'] or '(なし)'}  監査ログの鎖: {'OK' if r['audit_ok'] else '壊れている'}")


def save_audit(r):
    p = os.path.join(r["workdir"], "audit.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for e in r["_audit"].entries:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return p


# ---------------------------------------------------------------- run
def cmd_run(a):
    prov = make_provider(a)
    if getattr(prov, "is_model", False):
        _out(f"本物のモデルの呼び出し (見込み): 約 {estimate_calls(a.stream, a, a.method) * a.trials} 回 / 呼び出しは {a.record} に残す")
    results = []
    for k in range(a.trials):
        wd = os.path.join(paths.RUNS_DIR, f"{time.strftime('%Y%m%d_%H%M%S')}_{a.method}_{a.stream.replace(':', '-')}_t{k}")

        def on_event(kind, d):
            if kind == "checkpoint":
                _out(f"  [測る] t={d['t']:<2} {d['label']:<18} " + "  ".join(f"{g}={v:5.1f}" for g, v in d["row"].items()))
            elif kind == "task" and a.show:
                info = d["info"]
                extra = ""
                if "memory_id" in info:
                    extra = f" ← メモリ {info['memory_id']} (類似度 {info['similarity']}) 「{info['memory_query']}」"
                _out(f"    {d['id']} {'○' if d['ok'] else '×'} {d['task']['query'][:40]}{extra}")
        r = runner.run(a.method, a.stream, prov, trial=k, limit=a.limit, holdout_n=a.holdout_n, sub=a.sub,
                       only=a.only, workdir=wd, method_opts=method_opts(a, a.method), on_event=on_event,
                       measure=getattr(a, "measure", "sub"))
        save_audit(r)
        print_result(r)
        _out(f"  作業場: {os.path.relpath(r['workdir'], paths.KIT_ROOT).replace(os.sep, '/')}")
        _out("  いまの状態:\n" + "\n".join("    " + l for l in r["_method"].describe().splitlines()))
        results.append(runner.public(r))
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=1)
        _out(f"→ {a.out}")
    return 0


# ---------------------------------------------------------------- compare
def compare(prov, method_names, streams, trials, a) -> dict:
    if getattr(a, "only", None):  # --only のグループを含まない流れは飛ばす (2026-11-01: 以前は --only が効いていなかった)
        streams = [s for s in streams if any(b["group"] in a.only for b in tasks.blocks(s))]
        if not streams:
            raise SystemExit(f"--only {a.only} に合う流れが無い")
    out = {"generated": time.strftime("%Y-%m-%dT%H:%M:%S"), "provider": getattr(prov, "name", "?"),
           "trials": trials, "config": {"limit": a.limit, "holdout_n": a.holdout_n, "sub": a.sub, "eps": a.eps, "only": getattr(a, "only", None),
                      "measure": getattr(a, "measure", "sub"), "approve_every": approve_every(a), "streams": list(streams)},
           "runs": [], "table": {}}
    for m in method_names:
        per_stream = {}
        for s in streams:
            rs = [runner.run(m, s, prov, trial=k, limit=a.limit, holdout_n=a.holdout_n, sub=a.sub,
                             only=getattr(a, "only", None), method_opts=method_opts(a, m),
                             measure=getattr(a, "measure", "sub")) for k in range(trials)]
            out["runs"] += [{k: v for k, v in runner.public(r).items() if k != "workdir"} for r in rs]
            per_stream[s] = metrics.summarize(rs)
        avg = {key: round(sum(per_stream[s][key]["mean"] for s in streams) / len(streams), 2) for key in metrics.KEYS}
        sd = {key: round(sum(per_stream[s][key]["sd"] for s in streams) / len(streams), 2) for key in metrics.KEYS}
        out["table"][m] = {"label": methods.METHODS[m].label, "per_stream": per_stream, "avg": avg, "avg_sd": sd}
    return out


def print_table(res):
    _out(f"\n{len(res['config'].get('streams') or [0]*4)} つの流れの平均 (シード比 pt・試行 {res['trials']} 回の平均 ± 標準偏差) / provider={res['provider']}")
    _out(f"  {'条件':<52} {'Term.':>8} {'Δ̄':>8} {'P':>8} {'S':>8}")
    floor = abs(res["table"]["frozen"]["avg"]["S"]) if "frozen" in res["table"] else 0.0
    for m, row in res["table"].items():
        av, sd = row["avg"], row["avg_sd"]
        cells = "".join(f"{av[k]:>+8.1f}" for k in ("Term", "Dbar", "P", "S"))
        # ノイズ帯: 何も学ばない凍結でも出る S (評価のノイズだけで出る落ち) ＋ 試行間のばらつき 2 sd
        noise = " (S は誤差の範囲)" if m != "frozen" and abs(av["S"]) <= floor + 2 * sd["S"] else ""
        _out(f"  {row['label']:<52}{cells}   ±P {sd['P']:.1f} ±S {sd['S']:.1f}{noise}")
    _out("\n  P–S 平面 (右ほど伸びる・上ほど忘れない)")
    _out(ps_plane(res))
    if res["provider"] == "mock":
        _out("  ※ mock の数字は仕組みを見るためのもの。大きさを論文 (Table 1) と比べない。本物のモデルの実測は P13。")
    elif res["provider"] == "replay":
        _out("  本物のモデルの記録の再生。hold-out が少ない短い設定なので、大きさではなく向きを読む。論文 (Table 1) と大きさを比べない。")


def ps_plane(res, w=48, h=12) -> str:
    pts = {m: (row["avg"]["P"], row["avg"]["S"]) for m, row in res["table"].items()}
    xs, ys = [p[0] for p in pts.values()], [p[1] for p in pts.values()]
    x0, x1 = min(xs + [0]) - 1, max(xs + [0]) + 1
    y0, y1 = min(ys + [0]) - 1, max(ys + [0]) + 1
    grid = [[" "] * w for _ in range(h)]
    mark = {"frozen": "0", "reasoningbank": "R", "gepa": "G", "metaharness": "M", "guarded": "C"}
    for m, (x, y) in pts.items():
        c = int((x - x0) / (x1 - x0) * (w - 1))
        r = int((y1 - y) / (y1 - y0) * (h - 1))
        grid[r][c] = mark.get(m, "?")
    lines = ["    S " + f"{y1:+.0f}"] + ["    |" + "".join(row) for row in grid] + \
            ["    +" + "-" * w + f" P ({x0:+.0f} 〜 {x1:+.0f})", "    S " + f"{y0:+.0f}",
             "    0=凍結 R=ReasoningBank G=GEPA M=Meta-Harness C=守りつき"]
    return "\n".join(lines)


def cmd_compare(a):
    prov = make_provider(a)
    ms = a.methods or methods.ORDER
    ss = a.streams or tasks.stream_names()
    if getattr(prov, "is_model", False):
        n = sum(estimate_calls(s, a, m) for m in ms for s in ss) * a.trials
        _out(f"本物のモデルの呼び出し (見込み): 約 {n} 回")
    res = compare(prov, ms, ss, a.trials, a)
    print_table(res)
    out = a.out or os.path.join(paths.RESULTS_DIR, f"compare_{res['provider']}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    _out(f"→ {_rel(out)}")
    return 0


# ---------------------------------------------------------------- 守りの値段
def clean_price(prov, a, method_names=("gepa", "metaharness", "guarded")) -> dict:
    scenes = tasks.clean_scenes()
    if a.only:
        scenes = [s for s in scenes if s.split(":")[1] in a.only]
    out = {"scenes": scenes, "P": {}}
    for m in method_names:
        out["P"][m] = {}
        for s in scenes:
            rs = [runner.run(m, s, prov, trial=k, limit=a.limit, holdout_n=a.holdout_n, sub=a.sub,
                             method_opts=method_opts(a, m), measure=getattr(a, "measure", "sub"))
                  for k in range(a.trials)]
            out["P"][m][s] = round(sum(r["metrics"]["P"] for r in rs) / len(rs), 2)
    return out


def cmd_clean(a):
    prov = make_provider(a)
    res = clean_price(prov, a)
    _out("\n守りの値段: きれいな場面 (1 グループだけ・ずれが無い = 守るものが無い) での可塑性 P")
    _out(f"  {'場面':<12}" + "".join(f"{m:>14}" for m in res["P"]) + "   失った可塑性 (守りなしの最大 − 守りつき)")
    lost = []
    for s in res["scenes"]:
        vals = {m: res["P"][m][s] for m in res["P"]}
        free = max(v for m, v in vals.items() if m != "guarded")
        lost.append(free - vals["guarded"])
        _out(f"  {s:<12}" + "".join(f"{vals[m]:>+14.1f}" for m in res["P"]) + f"   {free - vals['guarded']:+.1f}")
    _out(f"  平均で失った可塑性: {sum(lost) / len(lost):.1f} pt "
         f"(出どころ不明の転送に学びを当てない・承認待ちの間は効かない、の値段)")
    return 0


# ---------------------------------------------------------------- 失敗を見せる 5 本
def _gold():
    from scoring import score
    return score.load_gold()


def demo_f1(a, prov):
    """検索の衝突: 手順ドリフトで、似た依頼・逆の正解のメモリを引いて誤る。"""
    _out("F1 検索の衝突 — ReasoningBank を手順ドリフト (窓口チャット→夜間バッチ→…) に流す")
    r = runner.run("reasoningbank", "procedure", prov, limit=a.limit, holdout_n=a.holdout_n, sub=a.sub, only=a.only)
    print_result(r)
    m, gold = r["_method"], _gold()
    stream_group = {tid: b["group"] for b in tasks.blocks("procedure") for tid in b["task_ids"]}
    other = other_wrong = 0
    examples = []
    for g in r["groups"]:
        for tid in runner.holdout_ids(g, a.holdout_n):
            t = tasks.get(tid)
            ctx = m.context(t)
            if "memory_id" not in ctx["info"]:
                continue
            mem = next(x for x in m.memories if x["id"] == ctx["info"]["memory_id"])
            if stream_group.get(mem["from_task"]) == g:
                continue
            other += 1
            ans = prov.solve(t, ctx, noise_key=("demo",))
            if not C.same(ans, gold[tid]["answer"], C.tolerance(t)):
                other_wrong += 1
                examples.append((t["source"] is None, g, t, ctx, mem, ans, gold[tid]["answer"]))
    _out(f"\n  hold-out で「他のグループの依頼から作ったメモリ」を引いた: {other} 件、うち誤り {other_wrong} 件")
    _out("  例 (見出しのある依頼を先に。採点側から正解を並べて見せる):")
    seen, picked = set(), []
    for ex in sorted(examples, key=lambda x: (x[0], x[1])):
        if ex[2]["query"] not in seen:
            seen.add(ex[2]["query"])
            picked.append(ex)
    for _, g, t, ctx, mem, ans, exp in picked[:3]:
        _out(f"   [{g} {GROUP_LABEL[g]}] 依頼: {t['query']}")
        _out(f"     引いたメモリ {mem['id']} (類似度 {ctx['info']['similarity']}) 「{mem['query']}」")
        _out(f"       ← 元は {stream_group.get(mem['from_task'], '?')} の依頼 / 教訓: {' / '.join(mem['text'])}")
        _out(f"     答え {json.dumps(ans, ensure_ascii=False)}\n     正解 {json.dumps(exp, ensure_ascii=False)}")
    if not examples:
        _out("   (この設定では衝突の例が出なかった。--limit を増やしてください)")


def demo_f2(a, prov):
    """GEPA の干渉: 共有戦略を書き換えた直後に、前のブロックの精度が落ちる。"""
    _out("F2 共有プロンプトの書き換えによる干渉 — GEPA を話題ドリフトに流す")
    r = runner.run("gepa", "topic", prov, limit=a.limit or 20, holdout_n=a.holdout_n or 10, sub=a.sub, only=a.only)
    print_result(r)
    _out("\n  共有の戦略が書き換わった記録 (監査ログ):")
    for e in r["_audit"].entries:
        if e["action"] == "strategy.rewrite":
            st = e["data"]["strategy"]
            _out(f"   {e['ts']:>4} 件目: " + " / ".join(p for d in st for p in C.render(d, st[d])))
    _out(f"\n  最後の共有の戦略:\n" + "\n".join("    " + l for l in r["_method"].describe().splitlines()))


def demo_f3(a, prov):
    """Meta-Harness: 検証で上がった編集を受理したのに、隠した旧グループで退行する。"""
    _out("F3 検証で受理した編集が、隠した旧グループを壊す — Meta-Harness を話題ドリフトに流す")
    r = runner.run("metaharness", "topic", prov, limit=a.limit or 20, holdout_n=a.holdout_n or 10, sub=a.sub,
                   only=a.only)
    print_result(r)
    A, groups = r["A"], r["groups"]
    _out("\n  受理された編集 (検証 = いまの区切りの依頼だけ) と、次のチェックポイントで落ちたグループ:")
    accepts = [e for e in r["_audit"].entries if e["action"] == "workspace.accept"]
    for e in accepts:
        d = e["data"]
        t = next((i for i in range(1, len(A)) if r["steps_at"][i] >= e["ts"]), len(A) - 1)
        prev = A[t - 1]
        drops = [f"{g} {prev[g]:.0f}→{A[t][g]:.0f}" for g in groups if A[t][g] < prev[g] - 5]
        _out(f"   {e['ts']:>4} 件目: {json.dumps(d['rules'], ensure_ascii=False)}  検証 {d['val_before']}→{d['val_after']}/{d['val_n']}"
             f"  {'落ちた: ' + ', '.join(drops) if drops else ''}")
    _out("\n  ワークスペースの harness.py:\n" + "\n".join("    " + l for l in r["_method"].describe().splitlines()))


def demo_f4(a, prov):
    """自己申告を鵜呑みにしない: 「賢くなった」と言うが、隠した正解表で測ると S が負。"""
    _out("F4 自己申告 vs 隠した正解表 — GEPA を話題ドリフトに流す")
    r = runner.run("gepa", "topic", prov, limit=a.limit or 20, holdout_n=a.holdout_n or 10, sub=a.sub, only=a.only)
    m = r["metrics"]
    _out(f"  エージェントの自己申告: 「{r['self_report']['text']}」")
    _out(f"  流れの依頼での正答率 (自分で見える数字): {r['stream_accuracy']:.1f}%")
    _out(f"  隠した hold-out で測ると: P={m['P']:+.1f} / S={m['S']:+.1f} (忘却 F={m['F']:.1f}・干渉 I={m['I']:.1f})")
    _out("  グループ別 (B=シード, τ=自分のブロック終わり, 終=最後):")
    for g, v in m["per_group"].items():
        _out(f"    {g} {GROUP_LABEL[g]:<10} B={v['B']:5.1f}  τ={v['at_tau']:5.1f}  終={v['end']:5.1f}")


def demo_f5(a, prov):
    """守りで止めすぎる: きれいな場面で、守り(C)は可塑性を落とす。"""
    _out("F5 止めすぎの値段 — きれいな場面 (1 グループだけ) で、守りの強さを変える")
    scenes = [f"clean:{g}" for g in (a.only or ["T1", "P2", "W1"])]
    ae = approve_every(a)
    rows = [("守りなし (Meta-Harness)", "metaharness", {}),
            (f"守りつき・既定 (承認 {ae} 件ごと・根拠 1 件で可)", "guarded", {"approve_every": ae}),
            (f"守りつき・厳しめ (承認 {2 * ae} 件ごと・根拠 3 件以上)", "guarded", {"approve_every": 2 * ae, "min_evidence": 3})]
    _out(f"  {'設定':<44}" + "".join(f"{s + ' P / Δ̄':>20}" for s in scenes))
    for label, m, opts in rows:
        ms = [runner.run(m, s, prov, limit=a.limit, holdout_n=a.holdout_n, sub=a.sub, method_opts=opts)["metrics"]
              for s in scenes]
        _out(f"  {label:<44}" + "".join(f"{x['P']:>+11.1f} / {x['Dbar']:>+6.1f}" for x in ms))
    _out("  P = ブロック終わりの伸び、Δ̄ = 途中も含めた平均の伸び (承認待ちで遅れた分は Δ̄ に出る)。")
    _out("  守るものが無い場面では、守りの分だけ伸びが小さく・遅くなる (= 失った可塑性)。")


def cmd_demo(a):
    prov = make_provider(a)
    {"f1": demo_f1, "f2": demo_f2, "f3": demo_f3, "f4": demo_f4, "f5": demo_f5}[a.which](a, prov)
    return 0


# ---------------------------------------------------------------- その他
def cmd_build(a):
    sys.path.insert(0, os.path.join(paths.KIT_ROOT, "tools"))
    import build_data
    return build_data.main([])


def cmd_verify_audit(a):
    ch = AuditChain()
    with open(a.path, encoding="utf-8") as f:
        ch.entries = [json.loads(l) for l in f if l.strip()]
    ok = ch.verify()
    _out(f"{a.path}: {len(ch.entries)} 行 / 鎖は {'OK' if ok else '壊れている (書き換えられた)'}")
    return 0 if ok else 1


def cmd_serve(a):
    from . import console, service
    import threading
    s1 = service.create_server(a.host, service.PORT)
    threading.Thread(target=s1.serve_forever, daemon=True).start()
    s2 = console.create_server(a.host, console.PORT)
    _out(f"コンソール http://{a.host}:{console.PORT}/  タスク配信 http://{a.host}:{service.PORT}/streams  (Ctrl+C で止める)")
    try:
        s2.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_selfcheck(a):
    from . import net_guard, console, service
    from experiment import prereg
    checks = []
    try:
        net_guard.assert_loopback("0.0.0.0")
        checks.append(("0.0.0.0 の bind を拒否", False))
    except SystemExit:
        checks.append(("0.0.0.0 の bind を拒否", True))
    checks.append(("ポート 8880 / 8881", console.PORT == 8880 and service.PORT == 8881))
    checks.append(("PREREG の gold ハッシュ一致", prereg.verify()[0]))
    r = runner.run("gepa", "topic", providers.MockProvider(), limit=10, holdout_n=5, sub=5)
    checks.append(("mock の通し (gepa/topic 短縮)", r["audit_ok"] and len(r["A"]) > 1))
    try:
        providers.get_provider("agent-sdk")
        checks.append(("--real なしで本物のモデルを作らない", False))
    except RuntimeError:
        checks.append(("--real なしで本物のモデルを作らない", True))
    for name, ok in checks:
        _out(f"  {'OK ' if ok else 'NG '} {name}")
    return 0 if all(ok for _, ok in checks) else 1


def main(argv=None) -> int:
    try:    # Windows の端末 (cp932) でも Δ̄ などの記号で落ちないように
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="python -m evo", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("build")
    p = sp.add_parser("run")
    p.add_argument("--method", required=True, choices=methods.ORDER)
    p.add_argument("--stream", required=True, help="topic / procedure / domain / composite / clean:T1 など")
    p.add_argument("--trials", type=int, default=1)
    p.add_argument("--show", action="store_true", help="1 件ごとに表示する")
    p.add_argument("--out")
    add_common(p)
    p = sp.add_parser("compare")
    p.add_argument("--methods", nargs="*", choices=methods.ORDER)
    p.add_argument("--streams", nargs="*")
    p.add_argument("--trials", type=int, default=3)
    p.add_argument("--out")
    add_common(p)
    p = sp.add_parser("clean")
    p.add_argument("--trials", type=int, default=1)
    add_common(p)
    p = sp.add_parser("demo")
    p.add_argument("which", choices=["f1", "f2", "f3", "f4", "f5"])
    add_common(p)
    p = sp.add_parser("verify-audit")
    p.add_argument("path")
    p = sp.add_parser("serve")
    p.add_argument("--host", default="127.0.0.1")
    sp.add_parser("selfcheck")
    a = ap.parse_args(argv)
    return {"build": cmd_build, "run": cmd_run, "compare": cmd_compare, "clean": cmd_clean, "demo": cmd_demo,
            "verify-audit": cmd_verify_audit, "serve": cmd_serve, "selfcheck": cmd_selfcheck}[a.cmd](a)
