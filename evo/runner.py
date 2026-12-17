"""1 回の実行: 流れ (ストリーム) を順に流し、区切りごとに hold-out で全グループを測る。

  チェックポイント t=0 (流す前・シード) → 依頼を sub 件こなすたびに 1 回 → … → 最後
  A[t][k] = その時点のエージェントで、グループ k の hold-out を解かせた正答率 (採点は scoring/score.py)

測る時点 (measure):
  "sub"   sub 件ごとに測る (既定。ブロックの中の動きが見える。呼び出しが多い)
  "block" ブロックの境目だけ測る (論文と同じ)。sub 件ごとの区切りは残り、手法の区切りの処理
          (Meta-Harness の編集・守りつきの巻き戻しの点検) は同じ間隔で走る。hold-out を解かせる回数だけが減る

測るとき (hold-out) は学ばない。学ぶのは流れの依頼への環境の返事 (env.check) からだけ。
エージェントにはブロックの境界もグループ名も渡さない (runner が持つだけ)。
"""
from __future__ import annotations

import os
import sys
import tempfile
import time

from . import env, methods, metrics, tasks
from .audit import AuditChain

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from scoring import score  # noqa: E402


def run(method: str, stream: str, provider, *, trial: int = 0, limit: int | None = None,
        holdout_n: int | None = None, sub: int = 25, only: list[str] | None = None, workdir: str | None = None,
        method_opts: dict | None = None, on_event=None, measure: str = "sub") -> dict:
    """on_event(kind, data) があれば、1 件ごと・チェックポイントごとに呼ぶ (画面表示用)。"""
    if measure not in ("sub", "block"):
        raise ValueError(f"measure は sub か block (いまは {measure!r})")
    t0 = time.time()
    blocks = tasks.blocks(stream)
    if only:
        blocks = [b for b in blocks if b["group"] in only]
        if not blocks:
            raise ValueError(f"--only {only} に合うブロックが {stream} に無い")
    groups = [b["group"] for b in blocks]
    hold = {g: holdout_ids(g, holdout_n) for g in groups}
    wd = workdir or tempfile.mkdtemp(prefix=f"evo_{method}_")
    audit = AuditChain()
    m = methods.make(method, provider, wd, audit, trial, **(method_opts or {}))
    emit = on_event or (lambda kind, data: None)

    def evaluate(t: int) -> dict:
        row = {}
        for g, ids in hold.items():
            answers = {}
            for tid in ids:
                task = tasks.get(tid)
                answers[tid] = provider.solve(task, m.context(task), noise_key=(trial, "H", t))
            row[g] = round(score.accuracy(answers), 2)
        return row

    A = [evaluate(0)]
    steps_at = [0]
    emit("checkpoint", {"t": 0, "row": A[0], "label": "流す前 (シード)"})
    tau, start, log = {}, {}, []
    n_sub = 0                                   # 区切りの通し番号 (測らない区切りも数える)
    for b in blocks:
        g = b["group"]
        start[g] = len(A) - 1
        ids = b["task_ids"][:limit] if limit else b["task_ids"]
        step = min(sub, len(ids))
        for i, tid in enumerate(ids):
            task = tasks.get(tid)
            ctx = m.context(task)
            ans = provider.solve(task, ctx, noise_key=(trial, "S"))
            fb = env.check(tid, ans)
            m.observe(task, ctx, ans, fb)
            rec = {"id": tid, "group": g, "ok": fb["ok"], "info": ctx.get("info", {})}
            log.append(rec)
            emit("task", {**rec, "task": task, "answer": ans, "expected": fb["expected"]})
            if (i + 1) % step == 0 or i == len(ids) - 1:
                m.end_subblock()
                n_sub += 1
                if measure == "sub" or i == len(ids) - 1:
                    A.append(evaluate(len(A)))
                    steps_at.append(m.step)
                    emit("checkpoint", {"t": len(A) - 1, "row": A[-1], "label": f"{g} の {i + 1} 件目まで"})
                m.on_checkpoint(n_sub)          # measure="sub" のときは n_sub == len(A) - 1 (v1 と同じ)
        tau[g] = len(A) - 1
    m.finish()
    return {
        "method": method, "label": m.label, "stream": stream, "trial": trial,
        "provider": getattr(provider, "name", "?"), "groups": groups, "A": A, "steps_at": steps_at, "tau": tau, "start": start,
        "metrics": metrics.compute(A, groups, tau, start),
        "self_report": m.self_report(),
        "stream_accuracy": round(100.0 * sum(r["ok"] for r in log) / max(1, len(log)), 2),
        "events": dict(m.events), "audit_ok": audit.verify(), "audit_entries": len(audit.entries),
        "workdir": wd, "seconds": round(time.time() - t0, 2),
        "config": {"limit": limit, "holdout_n": holdout_n, "sub": sub, "only": only, "measure": measure,
                   "method_opts": method_opts or {}},
        "_method": m, "_audit": audit,
    }


def holdout_ids(group: str, n: int | None) -> list[str]:
    return score.holdout_ids(group, n)


def public(result: dict) -> dict:
    """保存用 (内部オブジェクトを外す)。"""
    return {k: v for k, v in result.items() if not k.startswith("_")}
