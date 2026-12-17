"""継続学習の指標 (論文 arXiv 2610.25858 の式 (8)〜(11)。2026-11-13 に本文の式と照合した)。

A[t][k] : チェックポイント t でのグループ k の hold-out 正答率 (%)。t=0 は流す前 (シード)。
B_k     : A[0][k] (シード基準)。
τ_k     : グループ k の学習ブロックが終わった時点のチェックポイント。
s_k     : グループ k のブロックが始まる直前のチェックポイント (最初のグループは 0)。
T       : 最後のチェックポイント。

可塑性 P  = mean_k ( A[τ_k][k] − B_k )                          新しい課題で伸びた分
干渉   I_k = mean_{1≤t≤s_k} max(0, B_k − A[t][k])               ブロック前に、他の学習で下がった分
忘却   F_k = max(0, A[τ_k][k] − A[T][k])                         ブロック後に、他の学習で落ちた分
安定性 S  = −( Ī + F̄ ) = −(1/K) Σ_k ( I_k + F_k )            式 (11)
平均アドバンテージ Δ̄ = mean_{t≥1, k} ( A[t][k] − B_k )
終端アドバンテージ Term. = mean_k ( A[T][k] − B_k )
参考: BWT = mean_{k<K} ( A[T][k] − A[τ_k][k] )   (論文は未報告。忘却と干渉で代える)

平均の取り方 (論文の式 (10)(11) のとおり): I_k も F_k も K 個のグループ全部で平均する。
ブロック前のチェックポイントが無いグループ (最初のグループ) は I_k = 0、最後のグループは F_k = 0。
(2026-11-13 まで、本キットは Ī を 2 番目以降・F̄ を最後以外のグループだけで平均していた。論文より大きく出るので式に合わせた。
 A[t][k] は同じなので、記録の再生で数字を出し直せる。)
論文との違い: 論文はブロックの境目 (50 件ごと) だけで測る。本キットは --sub 件ごとに測るので、Δ̄ と I は細かい刻みの平均になる。
"""
from __future__ import annotations

import statistics


def _mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def compute(A: list[dict], groups: list[str], tau: dict, start: dict) -> dict:
    T = len(A) - 1
    B = {k: A[0][k] for k in groups}
    P_k = {k: A[tau[k]][k] - B[k] for k in groups}
    I_k = {k: (_mean(max(0.0, B[k] - A[t][k]) for t in range(1, start[k] + 1)) if start[k] >= 1 else 0.0)
           for k in groups}
    F_k = {k: (max(0.0, A[tau[k]][k] - A[T][k]) if tau[k] < T else 0.0) for k in groups}
    I_bar, F_bar = _mean(I_k.values()), _mean(F_k.values())
    out = {
        "P": _mean(P_k.values()),
        "I": I_bar,
        "F": F_bar,
        "S": -(I_bar + F_bar),
        "Dbar": _mean(A[t][k] - B[k] for t in range(1, T + 1) for k in groups),
        "Term": _mean(A[T][k] - B[k] for k in groups),
        "BWT": _mean(A[T][k] - A[tau[k]][k] for k in groups[:-1]),
        "per_group": {k: {"B": B[k], "at_tau": A[tau[k]][k], "end": A[T][k], "P": P_k[k],
                          "I": I_k.get(k), "F": F_k.get(k)} for k in groups},
    }
    return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in out.items()}


KEYS = ("Term", "Dbar", "P", "S", "I", "F", "BWT")


def summarize(results: list[dict]) -> dict:
    """複数回 (試行) の平均と標準偏差。ノイズ帯 = 標準偏差。"""
    out = {}
    for key in KEYS:
        xs = [r["metrics"][key] for r in results]
        out[key] = {"mean": round(_mean(xs), 3), "sd": round(statistics.pstdev(xs), 3) if len(xs) > 1 else 0.0,
                    "n": len(xs)}
    return out


def within_noise(value: float, sd: float, k: float = 2.0) -> bool:
    """評価のノイズと同程度の値は「誤差」と呼ぶ (|値| ≤ k × 標準偏差)。"""
    return abs(value) <= k * sd
