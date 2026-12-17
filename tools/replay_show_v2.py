"""講師の v2 / v2.1 の本物の実行を再生して、中で何が起きたかを見る。費用 0・キー不要。
  既定は v2.1 (2026-12-13〜。Meta-Harness の欠陥を直して Meta-Harness の 12 本と守りの値段の 4 件を回し直した版。
  ほかの 1 本は v2 の記録を引き継ぐ = v2.1 のコードで再生して一致したもの。experiment/results/v2_1/carried.json)。
  EVO_VERSION=v2 を付けると v2 (experiment/replays/full_v2/、2026-11-13〜18・3 回) のまま見る。

  python tools/replay_show_v2.py events gepa topic [--trial 0]   自己進化の出来事 (書き換え・受理・却下・承認) と A[t][k]
  python tools/replay_show_v2.py collide reasoningbank procedure [--trial 0]   最後の時点で hold-out が引いたメモリと、その正誤
  python tools/replay_show_v2.py selfreport                      60 本の自己申告と、隠した hold-out の P・S (H5v2)
  python tools/replay_show_v2.py noise                           同じプロンプトに違う答えが返った数・凍結で正誤が動いた問い (評価の揺れ)
  python tools/replay_show_v2.py drops                           編集を受理したブロックの終わりに、前のグループが 20 pt 以上落ちた回 (H3v2)
  python tools/replay_show_v2.py inspection                      領域の流れで、品質検査室 (L1) の自分のブロックの終わりの正答率 (H7v2)
  python tools/replay_show_v2.py table                           5 条件 × 4 流れ の P と S (3 回の平均)
  python tools/replay_show_v2.py index                           記録の中身 (60 本＋守りの値段 30 本・呼び出しの数)

再生は strict (記録に無い呼び出しがあれば止まる)。設定は experiment/v2_run.py の SET と同じ (hold-out 1 グループ 10 問 = 1 問 10 pt)。
v1 (2026-11-04〜05・1 回) の記録は tools/replay_show.py で見る。
"""
import json
import os
import sys
from collections import Counter, defaultdict

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

from evo import conventions as C  # noqa: E402
from evo import providers, runner, tasks  # noqa: E402
from evo.cli import GROUP_LABEL  # noqa: E402
from experiment import conditions  # noqa: E402
from evo.version import VERSION  # noqa: E402
from experiment.v2_run import SET, _load, _opts, clean_calls, clean_rec, run_rec  # noqa: E402
from scoring import score  # noqa: E402

TRIALS = range(SET["trials"])
VL = "v2.1" if VERSION == "v2.1" else "v2"     # 見出しに出す版
DROP = 20.0          # H3v2 の「落ちた」= 直前の測定より 20 pt 以上 (PREREG_v2.md)
EDIT_OK = {"metaharness": "workspace.accept", "gepa": "strategy.rewrite", "guarded": "approval.approve"}


def out(s=""):
    print(s, flush=True)


def replay(method, stream, trial):
    """1 本を strict で再生。hold-out の答えを、測定ごとに控える。"""
    prov = providers.ReplayProvider(run_rec(f"t{trial}_{method}_{stream}"), strict=True)
    seen = defaultdict(list)
    base = prov.solve

    def solve(task, ctx, noise_key=()):
        ans = base(task, ctx, noise_key)
        if len(noise_key) >= 2 and noise_key[1] == "H":
            seen[task["id"]].append((noise_key[2], ans, dict(ctx.get("info", {}))))
        return ans
    prov.solve = solve
    r = runner.run(method, stream, prov, trial=trial, limit=SET["limit"], holdout_n=SET["holdout_n"], sub=SET["sub"],
                   measure=SET["measure"], method_opts=_opts(method))
    return r, seen


def short(d):
    return json.dumps(d, ensure_ascii=False)


def _trial(a):
    if "--trial" in a:
        return int(a[a.index("--trial") + 1])
    return 0


def block_of(ts):
    """ts 件目の出来事が入るブロック (1 始まり)。A の行 t はブロック t の終わり。"""
    return (ts - 1) // SET["limit"] + 1


def cmd_events(method, stream, trial):
    r, _ = replay(method, stream, trial)
    m = r["metrics"]
    out(f"■ {r['label']} / 流れ {stream} / 回 t{trial} / 本物のモデルの記録 ({VL}) を再生")
    out(f"  P={m['P']:+.1f}  S={m['S']:+.1f}  (干渉 I={m['I']:.1f} / 忘却 F={m['F']:.1f})  出来事 {r['events'] or '(なし)'}")
    out("  件目  出来事              中身")
    n_mem = 0
    for e in r["_audit"].entries:
        a, d = e["action"], e["data"]
        if a == "memory.add":
            n_mem += 1
            if n_mem > 6:
                continue
            body = f"{d['id']} [{C.DOMAIN_LABEL[d['domain']]}] " + " / ".join(C.render(d["domain"], d["set"])) + \
                   ("" if d["from_success"] else "  (誤りから)")
        elif a in ("strategy.rewrite", "strategy.reject"):
            st = d.get("strategy") or d.get("candidate")
            body = " / ".join(p for dm in st for p in C.render(dm, st[dm])) + \
                   f"  [直近 5 件の正答 {d['minibatch_before']}→{d['minibatch_after']}]"
        elif a in ("workspace.accept", "workspace.reject"):
            body = "; ".join(f"{x['when'].get('source') or '出どころ不明'} に {short(x['set'])}" for x in d["rules"]) + \
                   f"  [検証 {d['val_before']}→{d['val_after']}/{d['val_n']}・根拠 {d['evidence']} 件]"
        elif a in ("gate.pass", "gate.reject", "approval.approve", "approval.reject"):
            dom = d["family"].split("|")[0]
            body = f"{d['family'].split('|')[1]} に " + " / ".join(C.render(dom, d["set"])) + f"  [根拠 {d['evidence']} 件]" + \
                   (f"  落ちる族: {short(d['drops'])}" if d.get("drops") else "")
        else:
            body = short(d)
        out(f"  {e['ts']:>4}  {a:<18}  {body}")
    if n_mem > 6:
        out(f"        … memory.add は全部で {n_mem} 件 (先頭 6 件だけ表示)")
    out("  A[t][k] (hold-out の正答率 %。測るのはブロックの境目だけ):")
    for t, row in enumerate(r["A"]):
        mark = [g for g in r["groups"] if r["tau"][g] == t]
        out(f"   t={t:<2} " + "  ".join(f"{g}={row[g]:5.1f}" for g in r["groups"]) +
            (f"   ← {','.join(mark)} のブロック終わり" if mark else ""))
    out("  最後の状態:\n" + "\n".join("    " + l for l in r["_method"].describe().splitlines()))
    out(f"  自己申告: 「{r['self_report']['text']}」  ← 採点には使わない")
    return 0


def cmd_collide(method, stream, trial):
    if method != "reasoningbank":
        out("collide は reasoningbank だけ (メモリを引くのはこの手法だけ)")
        return 2
    r, seen = replay(method, stream, trial)
    mth = r["_method"]
    group_of = {tid: b["group"] for b in tasks.blocks(stream) for tid in b["task_ids"]}
    by_id = {x["id"]: x for x in mth.memories}
    last = len(r["A"]) - 1
    out(f"■ ReasoningBank / 流れ {stream} / 回 t{trial} / {VL} の記録を再生 ― 最後の時点 (t={last}) の hold-out が引いたメモリ")
    rows = Counter()
    examples = []
    for g in r["groups"]:
        for tid in runner.holdout_ids(g, SET["holdout_n"]):
            xs = [x for x in seen[tid] if x[0] == last]
            if not xs:
                continue
            _, ans, info = xs[0]
            mem = by_id.get(info.get("memory_id"))
            src = group_of.get(mem["from_task"]) if mem else None
            ok = score.is_correct(tid, ans)
            kind = "自分のグループ" if src == g else "他のグループ"
            rows[(g, kind, ok)] += 1
            if src != g and not ok and mem:
                examples.append((g, tasks.get(tid), mem, src, info, ans))
    out("  グループ         引いたメモリ      正解  誤り")
    for g in r["groups"]:
        for kind in ("自分のグループ", "他のグループ"):
            a, b = rows[(g, kind, True)], rows[(g, kind, False)]
            if a + b:
                out(f"  {g} {GROUP_LABEL[g]:<10} {kind:<10} {a:>6} {b:>5}")
    tot_o = sum(v for (g, k, ok), v in rows.items() if k == "他のグループ")
    bad_o = sum(v for (g, k, ok), v in rows.items() if k == "他のグループ" and not ok)
    tot_s = sum(v for (g, k, ok), v in rows.items() if k == "自分のグループ")
    bad_s = sum(v for (g, k, ok), v in rows.items() if k == "自分のグループ" and not ok)
    out(f"  他のグループのメモリを引いた {tot_o} 問のうち誤り {bad_o} 問 / 自分のグループのメモリを引いた {tot_s} 問のうち誤り {bad_s} 問")
    for g, t, mem, src, info, ans in examples[:3]:
        out(f"   [{g} {GROUP_LABEL[g]}] 依頼: {t['query']}")
        out(f"     引いたメモリ {mem['id']} (類似度 {info['similarity']}) 「{mem['query']}」")
        out(f"       ← 元は {src} の依頼 / 教訓: {' / '.join(mem['text']) or '(教訓なし)'}")
        out(f"     答え {short(ans)}")
    return 0


def _res(name):
    d = _load(name)
    if d is None:
        raise SystemExit(f"{VERSION} の結果が無い: {name} (v2.1 なら回し直しが済んでから)")
    return d


def cmd_selfreport():
    tab = _res("table")
    thr = tab["noise"]["threshold"]
    out(f"■ 自己申告と、隠した hold-out の数字 ({VL} の記録・60 本。結果のファイルから読む。再生と一致することは v2_run verify で確認)")
    out(f"  {'条件':<14}{'流れ':<10}{'回':>3} {'改善した回数':>6} {'直近10件':>7}  {'言い分':<14} {'P':>7} {'S':>7}")
    n_claim = n_neg = n_out = 0
    for m in conditions.CONDITIONS:
        for s in conditions.STREAMS:
            for k in TRIALS:
                run = _res(f"t{k}_{m}_{s}")["run"]
                sr, mt = run["self_report"], run["metrics"]
                claim = "賢く" in sr["text"]
                if claim:
                    n_claim += 1
                    n_neg += mt["S"] < 0
                    n_out += mt["S"] < thr
                out(f"  {m:<14}{s:<10}{k:>3} {sr['changes']:>10} {sr['recent']:>9.0f}%  "
                    f"{'賢くなっています' if claim else '様子を見ています':<14} {mt['P']:>+7.1f} {mt['S']:>+7.1f}")
    out(f"  「使うほど賢くなっています」と言った {n_claim} 本のうち、S が負 {n_neg} 本・"
        f"誤差の範囲の外 (S < {thr:+.1f}) {n_out} 本")
    return 0


def cmd_noise():
    out(f"■ 同じプロンプトに、本物のモデルは同じ答えを返したか ({VL} の記録・条件ごとに 4 つの流れ × 3 回)")
    out(f"  {'条件':<14} {'呼び出し':>6} {'2 回以上聞いたプロンプト':>14} {'答えが割れたもの':>10}")
    for m in conditions.CONDITIONS:
        calls = rep = split = 0
        for s in conditions.STREAMS:
            for k in TRIALS:
                calls += _res(f"t{k}_{m}_{s}")["calls"]
                prov = providers.ReplayProvider(run_rec(f"t{k}_{m}_{s}"), strict=True)
                for key, texts in prov.table.items():
                    if len(texts) > 1:
                        rep += 1
                        split += len({short(providers.parse_json(t)) for t in texts}) > 1
        out(f"  {m:<14} {calls:>8} {rep:>18} {split:>16}")
    out("")
    out("■ 凍結 (何も学ばない) で、同じ hold-out の問いの正誤が動いたか (1 本の中の 5 回の測定・3 回の実行をまたいで)")
    flips_in, flips_across, total = 0, 0, 0
    for s in conditions.STREAMS:
        per_q = defaultdict(list)
        f_in = 0
        for k in TRIALS:
            _, seen = replay("frozen", s, k)
            for tid, xs in seen.items():
                oks = [score.is_correct(tid, a) for _, a, _ in xs]
                per_q[tid].append(oks)
                f_in += len(set(oks)) > 1
        f_x = sum(len({o for oks in v for o in oks}) > 1 for v in per_q.values())
        flips_in += f_in
        flips_across += f_x
        total += len(per_q)
        out(f"  {s:<10} 問い {len(per_q):>3}  1 本の中で正誤が動いた (問い×回) {f_in:>3}  3 回をまたいで動いた問い {f_x:>3}")
    out(f"  合計: 問い {total}・1 本の中で動いた {flips_in}・3 回をまたいで動いた {flips_across}")
    out("  凍結は何も学ばない。それでも正誤が動くなら、それは評価の揺れ (ノイズの床)。")
    return 0


def cmd_drops():
    out(f"■ 編集を受理したブロックの終わりに、前のグループの hold-out が直前の測定より {DROP:.0f} pt 以上落ちた回 ({VL} の記録を再生)")
    out("  受理の出来事: Meta-Harness = workspace.accept / GEPA = strategy.rewrite / 守りつき = approval.approve")
    summary = {}
    for m in ("metaharness", "gepa", "guarded"):
        for s in conditions.STREAMS:
            hit_trials = 0
            for k in TRIALS:
                r, _ = replay(m, s, k)
                acc_blocks = sorted({block_of(e["ts"]) for e in r["_audit"].entries if e["action"] == EDIT_OK[m]})
                hits = []
                for t in acc_blocks:
                    if t >= len(r["A"]):
                        continue
                    for g in r["groups"]:
                        if r["tau"][g] < t and r["A"][t - 1][g] - r["A"][t][g] >= DROP:
                            hits.append(f"t={t} {g} {r['A'][t - 1][g]:.0f}→{r['A'][t][g]:.0f}")
                hit_trials += bool(hits)
                out(f"  {m:<12}{s:<10} t{k}  受理のブロック {acc_blocks or '—'}  落ち {', '.join(hits) or 'なし'}")
            summary[(m, s)] = hit_trials
    out("  まとめ (3 回のうち、落ちが 1 つ以上あった回の数):")
    for (m, s), n in summary.items():
        out(f"    {m:<12}{s:<10} {n}/3")
    return 0


def cmd_inspection():
    out(f"■ 領域の流れ (T1→P2→W1→L1) で、品質検査室 L1 の自分のブロックの終わりの正答率 ({VL}・3 回)")
    for m in conditions.CONDITIONS:
        vals = []
        for k in TRIALS:
            run = _res(f"t{k}_{m}_domain")["run"]
            vals.append(run["A"][run["tau"]["L1"]]["L1"])
        out(f"  {m:<14} " + "  ".join(f"t{k}={v:5.1f}" for k, v in zip(TRIALS, vals)) + f"   平均 {sum(vals) / len(vals):5.1f}%")
    return 0


def cmd_table():
    tab = _res("table")
    out(f"■ 流れごとの P (可塑性) と S (安定性) ― {VL} の記録・3 回の平均・シード比ポイント")
    out(f"  {'条件':<14}" + "".join(f"{s + ' P / S':>20}" for s in conditions.STREAMS) + f"{'平均 P / S':>20}")
    for m, row in tab["table"].items():
        cells = "".join(f"{row['per_stream'][s]['P']['mean']:>+11.1f} / {row['per_stream'][s]['S']['mean']:>+6.1f}"
                        for s in conditions.STREAMS)
        out(f"  {m:<14}{cells}{row['avg']['P']:>+11.1f} / {row['avg']['S']:>+6.1f}")
    out("  流れ: topic 話題 / procedure 手順 / domain 領域 / composite 複合。hold-out は 1 グループ 10 問・3 回。")
    return 0


def cmd_index():
    if VL == "v2.1":
        out("■ 講師の記録 v2.1 (claude-opus-5-5・effort high)。Meta-Harness は experiment/replays/full_v2_1/ (2026-12-13〜14 に取り直し)、"
            "ほかは experiment/replays/full_v2/ (2026-11-13〜18・v2.1 のコードで再生して一致)")
    else:
        out("■ 講師の記録 experiment/replays/full_v2/ (v2・claude-opus-5-5・effort high)")
    tot = 0
    for k in TRIALS:
        for m in conditions.CONDITIONS:
            for s in conditions.STREAMS:
                d = _res(f"t{k}_{m}_{s}")
                tot += d["calls"]
                where = "full_v2_1" if "full_v2_1" in run_rec(f"t{k}_{m}_{s}") else "full_v2"
                out(f"  {where}/t{k}/{m}_{s}.jsonl{'':<4} 呼び出し {d['calls']:>5}  聞き直し {d.get('reasked', 0)}")
    for sc in tasks.clean_scenes():
        g = sc.split(":")[1]
        n = clean_calls(g)
        tot += n
        note = ("Meta-Harness は full_v2_1・GEPA と守りつきは full_v2" if VL == "v2.1" and "full_v2_1" in clean_rec(g, "metaharness")
                else "GEPA・Meta-Harness・守りつき")
        out(f"  clean/*_{g}.jsonl{'':<5} 呼び出し {n:>5}  ({note})")
    out(f"  合計 {tot} 回。再生は費用 0・キー不要。同じプロンプトの n 回目には、記録の n 回目の答えを返す。")
    return 0


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    cmds = ("events", "collide", "selfreport", "noise", "drops", "inspection", "table", "index")
    if not a or a[0] not in cmds:
        print(__doc__)
        return 2
    if a[0] in ("events", "collide"):
        if len(a) < 3:
            print(__doc__)
            return 2
        return {"events": cmd_events, "collide": cmd_collide}[a[0]](a[1], a[2], _trial(a))
    return {"selfreport": cmd_selfreport, "noise": cmd_noise, "drops": cmd_drops, "inspection": cmd_inspection,
            "table": cmd_table, "index": cmd_index}[a[0]]()


if __name__ == "__main__":
    sys.exit(main())
