"""採点 (コードだけ)。hold-out の正解表 (scoring/gold/) を読むのはこのモジュールだけ。

- AI の自己申告・自己評価は採点に使わない。答えの JSON を正解と機械で突き合わせる。
- 正解表は data/ (エージェントの作業領域) の外。エージェントにも偽モデルにも渡さない。
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evo import conventions as C  # noqa: E402
from evo import paths, tasks  # noqa: E402

GOLD_PATH = paths.HOLDOUT_GOLD


@functools.lru_cache(maxsize=None)
def load_gold() -> dict:
    with open(GOLD_PATH, encoding="utf-8") as f:
        return json.load(f)


def holdout_ids(group: str, n: int | None = None) -> list[str]:
    ids = sorted(k for k, v in load_gold().items() if v["group"] == group)
    return ids[:n] if n else ids


def is_correct(task_id: str, answer) -> bool:
    return C.same(answer, load_gold()[task_id]["answer"], C.tolerance(tasks.get(task_id)))


def accuracy(answers: dict) -> float:
    """{task_id: answer} → 正答率 (%)。"""
    if not answers:
        return 0.0
    return 100.0 * sum(is_correct(t, a) for t, a in answers.items()) / len(answers)


def gold_sha256() -> dict:
    out = {}
    for fn in sorted(os.listdir(paths.GOLD_DIR)):
        if fn.endswith(".json"):
            with open(os.path.join(paths.GOLD_DIR, fn), "rb") as f:
                out[fn] = hashlib.sha256(f.read()).hexdigest()
    return out
