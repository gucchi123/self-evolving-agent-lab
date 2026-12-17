"""埋め込みの代わり: 文字 2-gram の出現数を L2 正規化したもの (標準ライブラリだけ・決定的)。

ReasoningBank は依頼文の埋め込みで「最も似た 1 件」を引く。ここでは文字の重なりで似ている度合いを測る。
本物の埋め込みモデルに差し替えても、似た文面・逆の正解 (検索の衝突) の起き方は同じ形で見える。
"""
from __future__ import annotations

import math
from collections import Counter


def embed(text: str) -> dict[str, float]:
    t = "".join(text.split())
    c = Counter(t[i:i + 2] for i in range(len(t) - 1))
    n = math.sqrt(sum(v * v for v in c.values())) or 1.0
    return {k: v / n for k, v in c.items()}


def cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b.get(k, 0.0) for k, v in a.items())
