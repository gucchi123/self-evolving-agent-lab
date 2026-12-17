"""データの中身をのぞく (読むだけ)。

  python tools/peek.py tasks      各流れの最初の依頼を 1 件ずつ。答えもグループ名も入っていないことを確かめる
  python tools/peek.py streams    ブロックの境界 (測る側だけが読む experiment/streams.json) を要約する
"""
import json
import os
import sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)

from evo import paths, tasks  # noqa: E402


def out(s=""):
    print(s, flush=True)


def cmd_tasks():
    for name in tasks.stream_names():
        with open(os.path.join(paths.TASKS_DIR, f"{name}.jsonl"), encoding="utf-8") as f:
            rows = [json.loads(l) for l in f if l.strip()]
        t = rows[0]
        out(f"■ data/tasks/{name}.jsonl  {len(rows)} 件 (見出しの無い転送 {sum(1 for r in rows if not r['source'])} 件)")
        out(f"  項目: {sorted(t)}")
        out(f"  id={t['id']}  domain={t['domain']}  source={t['source']}")
        for line in t["text"].splitlines()[:6]:
            out(f"    {line}")
        hidden = [k for k in ("answer", "expected", "group", "gold") if k in t]
        out(f"  答え・グループ名の項目: {hidden or '無い'}")
    with open(paths.HOLDOUT_TASKS, encoding="utf-8") as f:
        n = sum(1 for l in f if l.strip())
    out(f"■ data/holdout/holdout.jsonl  {n} 件 (測るための別問題。正解は scoring/gold/ にだけある)")
    return 0


def cmd_streams():
    s = tasks.streams()
    out(f"■ experiment/streams.json ― {s['note']}")
    for name, st in s["streams"].items():
        out(f"  {name:<10} {st['label']}")
        pos = 0
        for b in st["blocks"]:
            n = len(b["task_ids"])
            out(f"     {pos + 1:>3}〜{pos + n:>3} 件目  グループ {b['group']}  ({b['task_ids'][0]} 〜 {b['task_ids'][-1]})")
            pos += n
    out(f"  きれいな場面 (1 グループだけ): {' '.join(s['clean_groups'])}")
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["tasks"]:
        sys.exit(cmd_tasks())
    if a[:1] == ["streams"]:
        sys.exit(cmd_streams())
    print(__doc__)
    sys.exit(2)
