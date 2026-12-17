"""コマンド: 短い引数で動く (収録用)・本物のモデルは --real なしで拒否・PREREG は結果空欄でハッシュ一致。"""
import contextlib
import io
import json

import pytest

from evo import cli
from experiment import harness, prereg


def _cap(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(argv)
    return rc, buf.getvalue()


def test_run_short_args(tmp_path):
    out = str(tmp_path / "r.json")
    rc, text = _cap(["run", "--method", "reasoningbank", "--stream", "procedure", "--limit", "6", "--holdout-n", "3",
                     "--sub", "3", "--only", "P1", "P2", "--out", out])
    assert rc == 0 and "P(可塑性)" in text and "採点には使わない" in text
    r = json.load(open(out, encoding="utf-8"))[0]
    assert r["groups"] == ["P1", "P2"] and len(r["A"]) == 5


def test_compare_writes_table(tmp_path):
    out = str(tmp_path / "c.json")
    rc, text = _cap(["compare", "--streams", "topic", "--trials", "2", "--limit", "10", "--holdout-n", "4",
                     "--sub", "5", "--out", out])
    res = json.load(open(out, encoding="utf-8"))
    assert rc == 0 and set(res["table"]) == {"frozen", "reasoningbank", "gepa", "metaharness", "guarded"}
    assert "P–S 平面" in text and res["table"]["gepa"]["per_stream"]["topic"]["P"]["n"] == 2


def test_demos_run():
    for w in ["f1", "f2", "f3", "f4", "f5"]:
        rc, text = _cap(["demo", w, "--limit", "20", "--holdout-n", "8", "--sub", "10"])
        assert rc == 0 and text.startswith(w.upper()), w


def test_clean_price_runs():
    rc, text = _cap(["clean", "--only", "T1", "P2", "--limit", "20", "--holdout-n", "8", "--sub", "10"])
    assert rc == 0 and "失った可塑性" in text


def test_real_model_needs_flag():
    with pytest.raises(SystemExit):
        cli.main(["run", "--method", "gepa", "--stream", "topic", "--provider", "agent-sdk", "--limit", "1"])
    with pytest.raises(SystemExit):
        harness.main(["full", "--provider", "agent-sdk"])


def test_prereg_hash_matches_and_hypotheses_kept():
    """正解表は仮説の後に変わっていない。v2 の仮説 H1v2〜H8v2 が残っていて、結果は空欄か「実測の後に記入」。
    v1 の仮説 H1〜H6 と結果の注記も PREREG.md に残っている (消さない)。"""
    ok, bad = prereg.verify()
    assert ok, bad
    text = open(prereg.PREREG, encoding="utf-8").read()
    assert "結果を先に書かない" in text and all(f"**H{i}v2" in text for i in range(1, 9))
    assert "_(空欄。実測の後に記入する)_" in text or all(f"| H{i}v2 | **" in text for i in range(1, 9))
    # 結果を記入した後も、仮説の節 (「## 仮説」から「## 指標」の前まで) は記入前の控えと一字一句同じ
    import os
    before = os.path.join(os.path.dirname(prereg.PREREG), "PREREG_v2.md.before_results_20261213")
    if os.path.exists(before):
        sec = lambda t: t[t.index("## 仮説 (v2"):t.index("## 指標 (コード採点")]
        assert sec(text) == sec(open(before, encoding="utf-8").read())
    import os
    v1 = open(os.path.join(os.path.dirname(prereg.PREREG), "PREREG.md"), encoding="utf-8").read()
    assert all(f"- H{i}:" in v1 for i in range(1, 7))
    assert "結果の注記 (2026-11-13 に記入。仮説の節は書き換えていない)" in v1


def test_selfcheck():
    rc, text = _cap(["selfcheck"])
    assert rc == 0 and "NG" not in text
