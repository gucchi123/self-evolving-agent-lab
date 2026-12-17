"""P / S / I / F / Δ̄ / Term. を、手で計算できる入力で確かめる。"""
from evo import metrics


def _known():
    A = [{"a": 50, "b": 20}, {"a": 80, "b": 10}, {"a": 90, "b": 20}, {"a": 70, "b": 50}, {"a": 60, "b": 60}]
    return metrics.compute(A, ["a", "b"], tau={"a": 2, "b": 4}, start={"a": 0, "b": 2})


def test_plasticity_is_gain_at_own_block_end():
    assert _known()["P"] == 40.0            # ((90-50) + (60-20)) / 2


def test_interference_and_forgetting():
    m = _known()
    # 論文の式 (10)(11): I_k・F_k は K 個のグループ全部で平均 (最初のグループの I と最後のグループの F は 0)
    assert m["per_group"]["b"]["I"] == 5.0  # b: ブロック前 t=1,2 で 20→10 (10), 20→20 (0) → 平均 5
    assert m["per_group"]["a"]["F"] == 30.0  # a: τ 90 → 最後 60
    assert m["per_group"]["a"]["I"] == 0.0 and m["per_group"]["b"]["F"] == 0.0
    assert m["I"] == 2.5                    # (0 + 5) / 2
    assert m["F"] == 15.0                   # (30 + 0) / 2
    assert m["S"] == -17.5


def test_mean_and_terminal_advantage_and_bwt():
    m = _known()
    assert m["Dbar"] == 20.0                # (30+40+20+10 −10+0+30+40) / 8 = 160 / 8
    assert m["Term"] == 25.0
    assert m["BWT"] == -30.0


def test_nothing_changes_means_all_zero():
    A = [{"a": 40, "b": 70}] * 5
    m = metrics.compute(A, ["a", "b"], tau={"a": 2, "b": 4}, start={"a": 0, "b": 2})
    assert all(m[k] == 0 for k in ("P", "S", "I", "F", "Dbar", "Term", "BWT"))


def test_forgetting_ignores_gains_after_block():
    A = [{"a": 0, "b": 0}, {"a": 50, "b": 0}, {"a": 50, "b": 80}]
    m = metrics.compute(A, ["a", "b"], tau={"a": 1, "b": 2}, start={"a": 0, "b": 1})
    assert m["F"] == 0.0 and m["I"] == 0.0 and m["P"] == 65.0


def test_summarize_mean_sd_and_noise():
    rs = [{"metrics": {k: v for k in metrics.KEYS}} for v in (1.0, 3.0)]
    s = metrics.summarize(rs)
    assert s["P"]["mean"] == 2.0 and s["P"]["sd"] == 1.0 and s["P"]["n"] == 2
    assert metrics.within_noise(1.5, 1.0) and not metrics.within_noise(-5.0, 1.0)
