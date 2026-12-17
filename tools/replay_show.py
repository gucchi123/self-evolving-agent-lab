"""講師の本物の実行 (experiment/replays/full_20261104/) を再生して、中で何が起きたかを見る。費用 0・キー不要。

  python tools/replay_show.py events gepa topic            自己進化の出来事 (書き換え・受理・却下・承認) を順に
  python tools/replay_show.py collide reasoningbank procedure   最後の時点で hold-out が引いたメモリと、その正誤 (検索の衝突)
  python tools/replay_show.py selfreport                    20 本の自己申告と、隠した hold-out の P・S を並べる
  python tools/replay_show.py noise                         同じプロンプトに、本物のモデルが違う答えを返した回数 (評価の揺れ)
  python tools/replay_show.py table                         5 条件 × 4 流れ の P と S (流れごと)
  python tools/replay_show.py index                         記録の中身 (20 本・呼び出しの数)

再生は strict (記録に無い呼び出しがあれば止まる)。数字は本物のモデル (claude-opus-5-5・effort high・2026-11-04) の 1 回の実行。
hold-out は 1 グループ 5 問なので、1 問で 20 ポイント動く。大きさではなく、起きた出来事を読むための道具。
"""
import json
import os
import sys
from collections import Counter, defaultdict

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
# この道具は v1 (2026-11-04〜05 の最初の実測) の記録を読む。v1 のデータ・比べ方で動かす (evo/version.py)。
# v2 の記録は python -m experiment.v2_run table / verify で見る。
os.environ.setdefault("EVO_VERSION", "v1")

from evo import conventions as C  # noqa: E402
from evo import providers, runner, tasks  # noqa: E402
from evo.cli import GROUP_LABEL  # noqa: E402
from experiment import conditions  # noqa: E402
from scoring import score  # noqa: E402

REC = os.path.join(KIT, "experiment", "replays", "full_20261104")
KW = dict(limit=10, holdout_n=5, sub=5)


def out(s=""):
    print(s, flush=True)


def replay(method, stream):
    """1 本を strict で再生。hold-out の答えを、チェックポイントごとに控える。"""
    prov = providers.get_provider("replay", replay_from=os.path.join(REC, f"{method}_{stream}.jsonl"), replay_strict=True)
    seen = defaultdict(list)
    base = prov.solve

    def solve(task, ctx, noise_key=()):
        ans = base(task, ctx, noise_key)
        if len(noise_key) >= 2 and noise_key[1] == "H":
            seen[task["id"]].append((noise_key[2], ans, dict(ctx.get("info", {}))))
        return ans
    prov.solve = solve
    r = runner.run(method, stream, prov, **KW)
    return r, seen


def short(d):
    return json.dumps(d, ensure_ascii=False)


def cmd_events(method, stream):
    r, _ = replay(method, stream)
    m = r["metrics"]
    out(f"■ {r['label']} / 流れ {stream} / 本物のモデルの記録を再生")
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
    out("  A[t][k] (hold-out の正答率 %):")
    for t, row in enumerate(r["A"]):
        mark = [g for g in r["groups"] if r["tau"][g] == t]
        out(f"   t={t:<2} " + "  ".join(f"{g}={row[g]:5.1f}" for g in r["groups"]) +
            (f"   ← {','.join(mark)} のブロック終わり" if mark else ""))
    out("  最後の状態:\n" + "\n".join("    " + l for l in r["_method"].describe().splitlines()))
    out(f"  自己申告: 「{r['self_report']['text']}」  ← 採点には使わない")
    return 0


def cmd_collide(method, stream):
    if method != "reasoningbank":
        out("collide は reasoningbank だけ (メモリを引くのはこの手法だけ)")
        return 2
    r, seen = replay(method, stream)
    mth = r["_method"]
    group_of = {tid: b["group"] for b in tasks.blocks(stream) for tid in b["task_ids"]}
    by_id = {x["id"]: x for x in mth.memories}
    last = len(r["A"]) - 1
    out(f"■ ReasoningBank / 流れ {stream} / 本物のモデルの記録を再生 ― 最後の時点 (t={last}) の hold-out が引いたメモリ")
    rows, examples = Counter(), []
    for g in r["groups"]:
        for tid in runner.holdout_ids(g, KW["holdout_n"]):
            t, ans, info = [x for x in seen[tid] if x[0] == last][0]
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


def cmd_selfreport():
    out("■ 自己申告と、隠した hold-out の数字 (本物のモデルの記録を再生・20 本)")
    out(f"  {'条件':<14}{'流れ':<10} {'改善した回数':>6} {'直近10件':>7}  {'言い分':<14} {'P':>7} {'S':>7}")
    n_claim = n_claim_neg = 0
    for m in conditions.CONDITIONS:
        for s in conditions.STREAMS:
            r, _ = replay(m, s)
            sr, mt = r["self_report"], r["metrics"]
            claim = "賢くなっています" if "賢く" in sr["text"] else "様子を見ています"
            if "賢く" in sr["text"]:
                n_claim += 1
                n_claim_neg += mt["S"] < 0
            out(f"  {m:<14}{s:<10} {sr['changes']:>10} {sr['recent']:>9.0f}%  {claim:<14} {mt['P']:>+7.1f} {mt['S']:>+7.1f}")
    out(f"  「使うほど賢くなっています」と言った {n_claim} 本のうち、hold-out の S が負だったのは {n_claim_neg} 本")
    return 0


def cmd_noise():
    out("■ 同じプロンプトに、本物のモデルは同じ答えを返したか (記録 6,550 回・条件ごと)")
    out(f"  {'条件':<14} {'呼び出し':>6} {'2 回以上聞いたプロンプト':>14} {'答えが割れたもの':>10} {'正誤まで割れたもの':>10}")
    with open(os.path.join(REC, "index.json"), encoding="utf-8") as f:
        idx = json.load(f)["runs"]
    for m in conditions.CONDITIONS:
        calls = rep = split = flip = 0
        for row in idx:
            if row["method"] != m:
                continue
            r, seen = replay(m, row["stream"])
            calls += row["calls"]
            prov = providers.get_provider("replay", replay_from=os.path.join(REC, row["file"]))
            for k, texts in prov.table.items():
                if len(texts) > 1:
                    rep += 1
                    answers = {short(providers.parse_json(t)) for t in texts}
                    split += len(answers) > 1
            if m == "frozen":   # 凍結は文脈が変わらないので、同じ問いの正誤が動けば、それは評価の揺れだけ
                for tid, xs in seen.items():
                    oks = {score.is_correct(tid, a) for _, a, _ in xs}
                    flip += len(oks) > 1
        out(f"  {m:<14} {calls:>8} {rep:>18} {split:>16} " + (f"{flip:>14} 問" if m == "frozen" else f"{'—':>14}"))
    out("  凍結は何も学ばない。それでも同じ hold-out の問いの正誤が動くなら、それは評価の揺れ (ノイズの床)。")
    return 0


def cmd_table():
    out("■ 流れごとの P (可塑性) と S (安定性) ― 本物のモデルの記録を再生・シード比ポイント")
    out(f"  {'条件':<14}" + "".join(f"{s + ' P / S':>20}" for s in conditions.STREAMS) + f"{'平均 P / S':>20}")
    for m in conditions.CONDITIONS:
        cells, ps, ss = "", [], []
        for s in conditions.STREAMS:
            mt = replay(m, s)[0]["metrics"]
            ps.append(mt["P"]); ss.append(mt["S"])
            cells += f"{mt['P']:>+11.1f} / {mt['S']:>+6.1f}"
        out(f"  {m:<14}{cells}{sum(ps) / len(ps):>+11.1f} / {sum(ss) / len(ss):>+6.1f}")
    out("  流れ: topic 話題 / procedure 手順 / domain 領域 / composite 複合。hold-out は 1 グループ 5 問・実行は 1 回。")
    return 0


def cmd_index():
    with open(os.path.join(REC, "index.json"), encoding="utf-8") as f:
        idx = json.load(f)
    out(f"■ 講師の記録 experiment/replays/full_20261104/ ― モデル {idx['model']}・effort {idx['effort']}・引数 {idx['args']}")
    out(f"  {'ファイル':<34} {'呼び出し':>6} {'答える':>6} {'振り返る':>6}")
    for r in idx["runs"]:
        out(f"  {r['file']:<34} {r['calls']:>8} {r['solve']:>8} {r['reflect']:>8}")
    out(f"  合計 {idx['total_calls']} 回。再生は費用 0・キー不要。同じプロンプトの n 回目には、記録の n 回目の答えを返す。")
    return 0


def main(argv=None):
    a = list(sys.argv[1:] if argv is None else argv)
    if not a or a[0] not in ("events", "collide", "selfreport", "noise", "table", "index"):
        print(__doc__)
        return 2
    if a[0] in ("events", "collide"):
        if len(a) != 3:
            print(__doc__)
            return 2
        return {"events": cmd_events, "collide": cmd_collide}[a[0]](a[1], a[2])
    return {"selfreport": cmd_selfreport, "noise": cmd_noise, "table": cmd_table, "index": cmd_index}[a[0]]()


if __name__ == "__main__":
    sys.exit(main())
