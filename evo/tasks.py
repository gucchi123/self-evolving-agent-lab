"""依頼 (タスク) の読み込み。ここで読むのは data/ (答えなし) と experiment/streams.json (境界) だけ。"""
from __future__ import annotations

import functools
import json
import os

from . import paths


def _jsonl(path: str) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


@functools.lru_cache(maxsize=None)
def all_tasks() -> dict[str, dict]:
    out = {}
    for fn in sorted(os.listdir(paths.TASKS_DIR)):
        if fn.endswith(".jsonl"):
            for t in _jsonl(os.path.join(paths.TASKS_DIR, fn)):
                out[t["id"]] = t
    for t in _jsonl(paths.HOLDOUT_TASKS):
        out[t["id"]] = t
    return out


def get(task_id: str) -> dict:
    return all_tasks()[task_id]


@functools.lru_cache(maxsize=None)
def streams() -> dict:
    with open(paths.STREAMS_PATH, encoding="utf-8") as f:
        return json.load(f)


def stream_names() -> list[str]:
    return list(streams()["streams"])


def blocks(stream: str) -> list[dict]:
    """[{"group": "T1", "task_ids": [...]}, ...]。clean:<G> は G だけの 1 ブロック (守りの値段を測るきれいな場面)。"""
    s = streams()
    if stream.startswith("clean:"):
        g = stream.split(":", 1)[1]
        for name in s["streams"]:
            for b in s["streams"][name]["blocks"]:
                if b["group"] == g:
                    return [b]
        raise KeyError(f"きれいな場面のグループが無い: {g}")
    return s["streams"][stream]["blocks"]


def clean_scenes() -> list[str]:
    return [f"clean:{g}" for g in streams()["clean_groups"]]
