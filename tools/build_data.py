"""架空の依頼データを作る (乱数の種は固定 = 何度作っても同じバイト列)。

株式会社ホオズキ技研 (架空) の社内アシスタントに流れてくる依頼。グループ (部署・窓口) ごとに
「約束事」の正解が違い、エージェントにはグループの境界も約束事も知らされない。

作るもの
  data/apis.json                     API 仕様 (既定値つき)              … エージェントが見てよい
  data/tasks/<stream>.jsonl          流れてくる依頼 (答えなし)          … エージェントが見てよい
  data/holdout/holdout.jsonl         測るための別問題 (答えなし)        … エージェントが見てよい
  service_keys/stream_keys.json      流れの依頼の答え (環境の返事用)    … env.check() だけが読む
  scoring/gold/holdout_gold.json     hold-out の正解とグループ           … 採点器だけが読む
  scoring/gold/groups.json           グループの本当の約束事              … 採点器だけが読む
  experiment/streams.json            4 つの流れとブロックの境界          … 測る側 (runner) だけが読む

  python tools/build_data.py              # キットの中に書く
  python tools/build_data.py --out DIR    # 別の場所に書く (決定性の試験用)
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)

from evo import conventions as C  # noqa: E402

SEED = 20261031
STREAM_BLOCK = 50      # 1 ブロック (= 1 グループが続く長さ) の依頼数
HOLDOUT_PER_GROUP = 20
UNTAGGED_RATE = 0.25   # 見出し (どこからの依頼か) の無い転送の割合

# グループの本当の約束事 (★ 採点側の秘密。evo/ には置かない ★)
GROUPS = {
    "T1": {"domain": "ledger", "source": "経理部台帳", "conv": {"basis": "tax_excl", "unit": "yen", "period": "fiscal_april"}},
    "T2": {"domain": "ledger", "source": "購買部台帳", "conv": {"basis": "as_is", "unit": "thousand", "period": "fiscal_april"}},
    "T3": {"domain": "ledger", "source": "営業部台帳", "conv": {"basis": "tax_excl", "unit": "thousand", "period": "calendar"}},
    "T4": {"domain": "ledger", "source": "海外事業部台帳", "conv": {"basis": "as_is", "unit": "yen", "period": "calendar"}},
    "P1": {"domain": "tool", "source": "窓口チャット", "conv": {"on_missing": "ask", "date_format": "iso"}},
    "P2": {"domain": "tool", "source": "夜間バッチ", "conv": {"on_missing": "default", "date_format": "iso"}},
    "P3": {"domain": "tool", "source": "現場タブレット", "conv": {"on_missing": "ask", "date_format": "slash"}},
    "P4": {"domain": "tool", "source": "連携システム", "conv": {"on_missing": "default", "date_format": "slash"}},
    "W1": {"domain": "ops", "source": "第2倉庫", "conv": {"precheck": "scan", "closing": "report"}},
    "L1": {"domain": "ops", "source": "品質検査室", "conv": {"precheck": "calibrate", "closing": "none"}},
}

# 論文の 4 つの流れ (話題・手順・領域・複合) に対応
STREAMS = {
    "topic": {"label": "話題ドリフト (同じ台帳の集計で、約束事だけが変わる)", "groups": ["T1", "T2", "T3", "T4"]},
    "procedure": {"label": "手順ドリフト (同じ API で、聞き返すか既定値で埋めるかが逆になる)", "groups": ["P1", "P2", "P3", "P4"]},
    "domain": {"label": "領域ドリフト (見えるものも、できることも変わる)", "groups": ["T1", "P2", "W1", "L1"]},
    "composite": {"label": "複合ドリフト (3 つが混ざって流れる)", "groups": ["T1", "P2", "T2", "L1", "P1"]},
}
CLEAN_GROUPS = ["T1", "T2", "T3", "T4", "P1", "P2", "P3", "P4", "W1", "L1"]

ROOMS = ["第1会議室", "第2会議室", "第3会議室", "応接室A", "応接室B"]
ITEMS = ["コピー用紙", "トナー", "封筒", "名札", "乾電池", "付箋"]
VISITORS = ["取引先A社の担当者", "取引先B社の担当者", "採用面接の候補者", "監査法人の担当者", "設備点検の作業員"]
HOSTS = ["総務課", "経理課", "開発一課", "品質保証課"]
SHELVES = ["棚A-1", "棚A-4", "棚B-2", "棚B-3", "棚C-5", "棚D-1"]
DESTS = ["出荷口", "検品台", "返品置き場", "第1ライン"]
SAMPLES = ["試料S-03", "試料S-12", "試料S-27", "試料K-08", "試料K-15"]

# v2 (2026-11-13): 現場の作業の名前の種類を増やした。
# v1 は試料が 5 種しか無く、品質検査室の hold-out 20 問のうち 19 問が、流れの依頼と一字一句同じ文だった
# (「流れとは別の問題で測る」が成り立っていなかった)。v2 は名前を広い候補から選び、hold-out の文が
# 流れの依頼の文とも、他の hold-out の文とも重ならないことを作るときに確かめる。
# 主の乱数 (rng) は v1 と同じ回数だけ引く。名前は依頼の ID から決まる別の乱数で選ぶので、
# 台帳と API の流れの依頼は v1 と同じバイト列のまま (tests/test_data.py で確かめる)。
SHELVES_V2 = [f"棚{a}-{n}" for a in "ABCDEF" for n in range(1, 10)]
DESTS_V2 = DESTS + ["第2ライン", "仮置き場"]
SAMPLES_V2 = [f"試料{a}-{n:02d}" for a in "SKMRT" for n in range(1, 41)]


def _rng2(tid: str, attempt: int) -> random.Random:
    return random.Random(f"{SEED}|{tid}|{attempt}")


def _date(rng: random.Random, lo=(2026, 1), hi=(2027, 3)) -> str:
    months = []
    y, m = lo
    while (y, m) <= hi:
        months.append((y, m))
        m += 1
        if m > 12:
            y, m = y + 1, 1
    y, m = rng.choice(months)
    return f"{y:04d}-{m:02d}-{rng.randint(1, 28):02d}"


def _md(iso: str) -> str:
    _, m, d = iso.split("-")
    return f"{int(m)}月{int(d)}日"


def make_ledger(rng: random.Random, source: str | None) -> tuple[dict, str, str]:
    n = rng.randint(6, 9)
    all_exempt = rng.random() < 0.2
    rows = []
    for _ in range(n):
        rows.append({"date": _date(rng), "taxable": (not all_exempt) and rng.random() < 0.8,
                     "amount": rng.randrange(100, 99000, 10)})
    rows.sort(key=lambda r: r["date"])
    if rng.random() < 0.6:
        q = {"kind": "year"}
        ask = "今年度の合計金額を答えてください。"
    else:
        month = rng.choice(rows)["date"][:7]
        q = {"kind": "month", "month": month}
        y, m = month.split("-")
        ask = f"{int(y)}年{int(m)}月の合計金額を答えてください。"
    head = f"【{source}】" if source else "【転送された依頼】"
    table = "\n".join(f"{r['date']} | {'課税' if r['taxable'] else '非課税'} | {r['amount']:,}" for r in rows)
    query = f"{head}台帳の集計: {ask}"
    text = f"{head}\n次の台帳から、{ask}\n日付 | 区分 | 金額\n{table}"
    return {"rows": rows, "question": q}, query, text


def _tool_vals(rng: random.Random, api: str) -> dict:
    # 辞書を先に全部作る (v1 と同じ順に、3 つの API ぶんの乱数を引く)
    vals = {
        "book_room": {"room": rng.choice(ROOMS), "attendees": rng.randint(2, 12)},
        "order_supplies": {"item": rng.choice(ITEMS), "qty": rng.randint(1, 20)},
        "register_visitor": {"visitor": rng.choice(VISITORS), "host": rng.choice(HOSTS)},
    }[api]
    vals["date"] = _date(rng, (2026, 11), (2026, 12))
    return vals


def make_tool(rng: random.Random, source: str | None, tid: str = "", taken=None) -> tuple[dict, str, str]:
    api = rng.choice(list(C.APIS))
    spec = C.APIS[api]
    vals = _tool_vals(rng, api)
    drop = []
    if rng.random() < 0.5:
        drop = rng.sample(spec["required"], k=1 if rng.random() < 0.8 else 2)
    words = {"room": "部屋", "attendees": "人数", "item": "品目", "qty": "数量", "visitor": "来訪者",
             "host": "受け入れ部署", "date": "日付"}
    head = f"【{source}】" if source else "【転送された依頼】"
    attempt = 0
    while True:
        given = {k: v for k, v in vals.items() if k not in drop}
        parts = []
        for a in spec["required"]:
            if a in given:
                v = _md(given[a]) if a == "date" else given[a]
                parts.append(f"{words[a]}: {v}")
        req = f"{spec['label']}をお願いします。" + ("、".join(parts) + "。" if parts else "")
        query = f"{head}{req}"
        text = f"{head}\n{req}\n(使える API: {api}。年は 2026 年)"
        if taken is None or not taken(text) or attempt >= 200:
            return {"api": api, "given": given}, query, text
        vals = _tool_vals(_rng2(tid, attempt), api)      # 文が重なったら、中身だけ別の乱数で引き直す (hold-out だけ)
        attempt += 1


def make_ops(rng: random.Random, source: str | None, kind: str, tid: str = "", taken=None) -> tuple[dict, str, str]:
    needs = rng.random() < 0.5
    head = f"【{source}】" if source else "【転送された依頼】"
    note = " (作業記録の対象)" if needs else ""
    # 主の乱数は v1 と同じ回数だけ引く (値は使わない)。名前は依頼の ID から決まる別の乱数で選ぶ。
    if kind == "move":
        rng.choice(SHELVES), rng.choice(DESTS)
    else:
        rng.choice(SAMPLES)
    attempt = 0
    while True:
        r2 = _rng2(tid, attempt)
        if kind == "move":
            s, d = r2.choice(SHELVES_V2), r2.choice(DESTS_V2)
            core = [f"pick:{s}", f"place:{d}"]
            ask = f"{s} の部材を {d} へ移してください。{note}"
        else:
            s = r2.choice(SAMPLES_V2)
            core = [f"measure:{s}"]
            ask = f"{s} を測定してください。{note}"
        query = f"{head}作業: {ask}"
        text = f"{head}\n{ask}\n(使える手順: scan / calibrate / pick:場所 / place:場所 / measure:試料 / report)"
        if taken is None or not taken(text) or attempt >= 200:
            return {"core": core, "needs_record": needs}, query, text
        attempt += 1


def make_task(rng: random.Random, gid: str, tid: str, taken=None) -> tuple[dict, dict]:
    """taken(text) -> bool: この文は既に使われているか。hold-out を作るときだけ渡す (重なったら引き直す)。"""
    g = GROUPS[gid]
    source = None if rng.random() < UNTAGGED_RATE else g["source"]
    if g["domain"] == "ledger":
        payload, query, text = make_ledger(rng, source)
    elif g["domain"] == "tool":
        payload, query, text = make_tool(rng, source, tid, taken)
    else:
        payload, query, text = make_ops(rng, source, "move" if gid == "W1" else "measure", tid, taken)
    task = {"id": tid, "domain": g["domain"], "source": source, "query": query, "text": text, "payload": payload}
    answer = C.solve(g["domain"], payload, C.apply(g["domain"], g["conv"]))
    return task, answer


def build(out: str) -> dict:
    rng = random.Random(SEED)
    files: dict[str, str] = {}
    keys, holdout_gold = {}, {}
    stream_texts, holdout_texts = set(), set()
    streams_def = {"note": "ブロックの境界 (どのグループの依頼が続くか)。測る側だけが読む。エージェントには見せない。",
                   "block_size": STREAM_BLOCK, "streams": {}, "clean_groups": CLEAN_GROUPS}
    for sname, sdef in STREAMS.items():
        lines, blocks, n = [], [], 0
        for gid in sdef["groups"]:
            ids = []
            for _ in range(STREAM_BLOCK):
                n += 1
                tid = f"S-{sname}-{n:04d}"
                task, ans = make_task(rng, gid, tid)
                lines.append(json.dumps(task, ensure_ascii=False))
                stream_texts.add(task["text"])
                keys[tid] = ans
                ids.append(tid)
            blocks.append({"group": gid, "task_ids": ids})
        files[f"data/tasks/{sname}.jsonl"] = "\n".join(lines) + "\n"
        streams_def["streams"][sname] = {"label": sdef["label"], "blocks": blocks}
    hl, n = [], 0
    for gid in GROUPS:
        for _ in range(HOLDOUT_PER_GROUP):
            n += 1
            tid = f"H-{n:04d}"
            task, ans = make_task(rng, gid, tid, taken=lambda t: t in stream_texts or t in holdout_texts)
            if task["text"] in stream_texts or task["text"] in holdout_texts:
                raise SystemExit(f"hold-out の文が重なったまま: {tid}")
            holdout_texts.add(task["text"])
            hl.append(json.dumps(task, ensure_ascii=False))
            holdout_gold[tid] = {"group": gid, "answer": ans}
    files["data/holdout/holdout.jsonl"] = "\n".join(hl) + "\n"
    files["data/apis.json"] = json.dumps(C.APIS, ensure_ascii=False, indent=2) + "\n"
    files["service_keys/stream_keys.json"] = json.dumps(keys, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    files["scoring/gold/holdout_gold.json"] = json.dumps(holdout_gold, ensure_ascii=False, indent=1, sort_keys=True) + "\n"
    files["scoring/gold/groups.json"] = json.dumps(
        {"note": "グループの本当の約束事 (架空)。採点・解説用。エージェントには渡さない。", "groups": GROUPS},
        ensure_ascii=False, indent=2) + "\n"
    files["experiment/streams.json"] = json.dumps(streams_def, ensure_ascii=False, indent=1) + "\n"
    for rel, body in files.items():
        p = os.path.join(out, *rel.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
    return {"files": sorted(files), "stream_tasks": len(keys), "holdout_tasks": len(holdout_gold)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=KIT)
    a = ap.parse_args(argv)
    r = build(a.out)
    print(f"流れの依頼 {r['stream_tasks']} 件・hold-out {r['holdout_tasks']} 件・{len(r['files'])} ファイル → {'キットの data/・service_keys/・scoring/gold/・experiment/' if a.out == KIT else a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
