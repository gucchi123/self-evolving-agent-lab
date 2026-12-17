"""実測ハーネス。

  python -m experiment.harness smoke    mock で 5 条件 × 4 流れ × 3 試行 ＋ きれいな場面 → results/smoke_mock.json
                                        (費用 0・性能の証拠ではない。仕組みが期待どおりに動くかの確かめ)
  python -m experiment.harness full     本物のモデルの 5 条件実測。既定では拒否 (--real が要る)
     例: python -m experiment.harness full --real --provider agent-sdk --limit 10 --holdout-n 10 --sub 5 --trials 3   (v2 の実測は experiment/v2_run.py)

本物のモデルの実行の前に: python -m experiment.prereg (gold のハッシュ照合)。
仮説は PREREG.md に先に書いてあり、結果の欄は実測の後にだけ埋める。
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from evo import cli, paths, providers  # noqa: E402
from experiment import conditions, prereg  # noqa: E402


class _Args:
    limit = None
    holdout_n = None
    sub = 25
    eps = 0.04
    only = None
    approve_every = None      # 既定 = 1 ブロックに 2 回 (cli.approve_every)
    measure = "sub"
    min_evidence = 1
    gate_delta = 0.0
    interactive = False
    trials = 3


def run_smoke(trials=3, write=True, limit=None, holdout_n=None):
    a = _Args()
    a.trials, a.limit, a.holdout_n = trials, limit, holdout_n
    prov = providers.MockProvider(a.eps)
    res = cli.compare(prov, list(conditions.CONDITIONS), conditions.STREAMS, trials, a)
    res["kind"] = "smoke"
    res["note"] = "mock のみ。性能の証拠ではない (仕組みの確かめ)。本物のモデルの実測は PREREG.md の手順で。"
    a.trials = 1
    res["clean"] = cli.clean_price(prov, a)
    res.pop("runs")
    if write:
        os.makedirs(paths.RESULTS_DIR, exist_ok=True)
        with open(os.path.join(paths.RESULTS_DIR, "smoke_mock.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    return res


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in ("smoke", "full"):
        print(__doc__)
        return 2
    if argv[0] == "smoke":
        t = time.time()
        res = run_smoke()
        cli.print_table(res)
        print(f"→ experiment/results/smoke_mock.json ({time.time() - t:.1f} 秒)")
        return 0
    ap = argparse.ArgumentParser(prog="python -m experiment.harness full")
    ap.add_argument("--trials", type=int, default=3)
    cli.add_common(ap)
    a = ap.parse_args(argv[1:])
    if a.provider not in ("agent-sdk", "anthropic", "replay") or (a.provider != "replay" and not a.real):
        raise SystemExit("full は本物のモデル (agent-sdk / anthropic) の実測。--real を付けたときだけ回す。"
                         " 講師の記録の再生なら --provider replay。")
    ok, bad = prereg.verify()
    if not ok:
        raise SystemExit(f"PREREG の gold ハッシュが一致しない: {bad}")
    prov = cli.make_provider(a)
    res = cli.compare(prov, list(conditions.CONDITIONS), conditions.STREAMS, a.trials, a)
    out = os.path.join(paths.RESULTS_DIR, f"full_{a.provider}_{time.strftime('%Y%m%d_%H%M%S')}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    cli.print_table(res)
    print(f"→ {cli._rel(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
