"""タスク配信 (環境) の返事。流れてくる依頼に答えると「正しかったか」と「期待された答え」が返る。

- これはエージェントが学ぶための合図 (訓練の流れのラベル)。自己進化の手法はこれを材料にする。
- hold-out (測るための別問題) にはこの返事を出さない。hold-out の正解は scoring/gold/ にだけある。
"""
from __future__ import annotations

import functools
import json

from . import conventions, paths, tasks


@functools.lru_cache(maxsize=None)
def _keys() -> dict:
    with open(paths.STREAM_KEYS, encoding="utf-8") as f:
        return json.load(f)


class NotAStreamTask(KeyError):
    pass


def check(task_id: str, answer) -> dict:
    keys = _keys()
    if task_id not in keys:
        raise NotAStreamTask(f"{task_id} は流れの依頼ではない (hold-out の答えは返さない)")
    exp = keys[task_id]
    return {"ok": conventions.same(answer, exp, conventions.tolerance(tasks.get(task_id))), "expected": exp}
