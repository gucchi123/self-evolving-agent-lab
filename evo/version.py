"""キットの版。既定は v2.1。環境変数 EVO_VERSION=v2 で 2026-11-13〜18 の実測 (v2) の形に、
EVO_VERSION=v1 で 2026-11-04〜05 の最初の実測 (v1) の形に戻る (どちらも記録を再生して確かめられる)。

v2 → v2.1 で変えたもの (2026-12-13。v2 の記録を読んで見つけた、キットの欠陥の直し。経緯は experiment/PREREG_v2.md の注記):
  - Meta-Harness は、v2 までの案 (いま効いている値と違う教訓) を先に試し、回数が余ったら「シードと同じ値で、まだ自分の規則に
    書いていない」教訓も試す。
    v2 までは、モデルの振り返りが「報告は要らない」(= シードと同じ値) と正しく出しても案にならず、規則に書かれないので
    モデルは報告を足し続けた (品質検査室は 3 回とも 0%)。守りつきは最初から「自分の規則」と比べている。
    変わるのは Meta-Harness だけ。ほかの条件の動きは v2 と同じ (記録の再生で確かめた分は v2 の結果を引き継ぐ)

v1 → v2 で変えたもの (2026-11-13。v1 の記録を読んで見つけた、物差しと設定の誤りの直し。経緯は experiment/PREREG_v2.md):
  - 答えの比べ方: 手順の引数の表記 (「試料K-08」と「K-08」、「棚C-5」と「C-5」、全角半角・空白・ハイフン) を同じとみなす。
    v1 は文字どおり比べていたので、品質検査室はほぼ全部 0% だった (例外は ReasoningBank の最後の 1 問だけ)
  - 台帳の答え: 丸め方を答えの形に書いた (合計してから四捨五入)。採点は台帳の行数までの円の差を許す
  - データ: 試料と棚の名前の種類を増やし、hold-out の文が流れの依頼の文と重ならないようにした
    (v1 は品質検査室の hold-out 20 問のうち 19 問が、流れの依頼と一字一句同じだった)。台帳と API の依頼は v1 と同じ
  - 守りつきの承認の間隔: 既定を「1 ブロックに 2 回」に (v1 は 25 件固定。10 件のブロックでは承認がほとんど来なかった)
  - 測る時点: --measure block でブロックの境目だけ測れる (論文と同じ)

v1 のデータ・正解表は v1/ に、v1 の記録は experiment/replays/full_20261104/ に、v1 の仮説と結果は experiment/PREREG.md に残してある。
  EVO_VERSION=v1 python -m evo run --method gepa --stream procedure --provider replay --replay-strict \
      --replay-from experiment/replays/full_20261104/gepa_procedure.jsonl --limit 10 --holdout-n 5 --sub 5 --approve-every 25
"""
import os

VERSION = os.environ.get("EVO_VERSION", "v2.1").strip().lower() or "v2.1"
if VERSION not in ("v1", "v2", "v2.1"):
    raise SystemExit(f"EVO_VERSION は v1・v2・v2.1 のどれか (いまは {VERSION!r})")
V1 = VERSION == "v1"
# v2.1〜: Meta-Harness は教訓を「自分が書いた規則」と比べる (v2 までは「いま効いている値」と比べていた)
MH_EXPLICIT = VERSION not in ("v1", "v2")
