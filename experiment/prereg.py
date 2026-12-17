"""PREREG の gold ハッシュを照合する。実測 (本物のモデル) の前に必ず通す。

  python -m experiment.prereg
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scoring import score  # noqa: E402

from evo.version import V1  # noqa: E402

# v1 (2026-11-04〜05 の最初の実測) の仮説と結果は PREREG.md、v2 (正解表・設定を直した後) は PREREG_v2.md。
PREREG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PREREG.md" if V1 else "PREREG_v2.md")


def recorded() -> dict:
    with open(PREREG, encoding="utf-8") as f:
        text = f.read()
    return dict(re.findall(r"`([\w.]+\.json)`\s*:\s*`([0-9a-f]{64})`", text))


def verify():
    rec, now = recorded(), score.gold_sha256()
    bad = {k: (rec.get(k), v) for k, v in now.items() if rec.get(k) != v}
    return (not bad and bool(rec)), bad


def main() -> int:
    ok, bad = verify()
    if ok:
        print("PREREG の gold ハッシュは一致 (正解表は仮説を書いた後に変わっていない)")
        return 0
    print(f"🔴 不一致: {bad}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
