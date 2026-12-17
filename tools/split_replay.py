"""講師の記録 (experiment/replays/calls_full_20261104.jsonl = calls.jsonl のうち 2026-11-04 の実測 6,550 回) を、条件 × 流れ の 20 本に切り分ける (講師用・一度だけ)。

  python tools/split_replay.py          → experiment/replays/full_20261104/<条件>_<流れ>.jsonl と index.json

切り分けたあと、1 本ずつ strict で再生して、本物の実行の結果 (experiment/results/full_agent-sdk_20261105_002211.json の A[t][k]) と
一致することを確かめる。一致しなければ何も書かない。
使い方 (受講者): python -m evo run --method gepa --stream procedure --provider replay --replay-strict \
                   --replay-from experiment/replays/full_20261104/gepa_procedure.jsonl --limit 10 --holdout-n 5 --sub 5
"""
import json
import os
import sys

KIT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, KIT)
# この道具は v1 (2026-11-04〜05 の最初の実測) の記録を読む。v1 のデータ・比べ方で動かす (evo/version.py)。
# v2 の記録は python -m experiment.v2_run table / verify で見る。
os.environ.setdefault("EVO_VERSION", "v1")

from evo import providers, runner  # noqa: E402
from experiment import conditions  # noqa: E402

SRC = os.path.join(KIT, "experiment", "replays", "calls_full_20261104.jsonl")   # 講師の手元だけ (同梱しない)
OUT = os.path.join(KIT, "experiment", "replays", "full_20261104")
FULL = os.path.join(KIT, "experiment", "results", "full_agent-sdk_20261105_002211.json")
KW = dict(limit=10, holdout_n=5, sub=5)


def main():
    lines = [l for l in open(SRC, encoding="utf-8") if l.strip()]
    full = {(r["method"], r["stream"]): r for r in json.load(open(FULL, encoding="utf-8"))["runs"]}
    prov = providers.get_provider("replay", replay_from=SRC, replay_strict=True)
    cuts, pos = [], 0
    for m in conditions.CONDITIONS:
        for s in conditions.STREAMS:
            before = prov.hits
            r = runner.run(m, s, prov, **KW)
            n = prov.hits - before
            assert r["A"] == full[(m, s)]["A"], f"{m}/{s}: 通しの再生が記録と違う"
            cuts.append((m, s, pos, pos + n))
            pos += n
    assert pos == len(lines), f"使った行 {pos} / 記録 {len(lines)}"
    os.makedirs(OUT, exist_ok=True)
    index = []
    for m, s, a, b in cuts:
        path = os.path.join(OUT, f"{m}_{s}.jsonl")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(lines[a:b]))
        one = providers.get_provider("replay", replay_from=path, replay_strict=True)
        r = runner.run(m, s, one, **KW)
        ok = r["A"] == full[(m, s)]["A"] and one.misses == 0 and one.overruns == 0 and one.hits == b - a
        assert ok, f"{m}/{s}: 1 本だけの再生が記録と違う"
        index.append({"method": m, "stream": s, "file": f"{m}_{s}.jsonl", "calls": b - a,
                      "solve": sum(1 for l in lines[a:b] if '"kind": "solve"' in l),
                      "reflect": sum(1 for l in lines[a:b] if '"kind": "reflect"' in l)})
        print(f"  {m:<14}{s:<10} {b - a:>4} 回  一致")
    with open(os.path.join(OUT, "index.json"), "w", encoding="utf-8") as f:
        json.dump({"source": "full_20261104.jsonl", "model": "claude-opus-5-5", "effort": "high", "args": KW,
                   "total_calls": pos, "runs": index}, f, ensure_ascii=False, indent=1)
    print(f"{len(index)} 本・{pos} 回 → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
