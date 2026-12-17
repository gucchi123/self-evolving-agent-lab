# DEMOS ― 収録で動かすコマンドと、そこで見るもの

> **この教材に登場する会社・人物・製品・数値・文書はすべて架空のものです。実在の企業・団体・個人とは関係ありません。**

すべて `course_evolving_agent_ai/` で実行 (Windows は `set PYTHONUTF8=1`)。既定は mock (費用 0)。
mock の数字は仕組みを見るためのもの。講義の実測 (P13) は `--provider agent-sdk --real` で回し、その記録を見せる。
本物のモデルは 1 回の呼び出しに数秒〜数十秒かかるので、収録は短い引数 (`--limit 10 --holdout-n 5 --sub 5`) で回す。

| 部 | コマンド | 見るもの |
|---|---|---|
| P3 流れを作る | `python tools/build_data.py` → `python -m evo serve` で `http://127.0.0.1:8881/streams/topic?limit=5` | 依頼に答えもグループ名も無い。境界は `experiment/streams.json` だけ |
| P4 指標 | `python tests/run_tests.py -k metrics` | 手で計算できる A[t][k] で P・I・F・S・Δ̄・Term. を確かめる |
| P5 凍結 | `python -m evo run --method frozen --stream topic --limit 10 --holdout-n 5 --sub 5` | 何も学ばない。S が 0 でないのは評価のノイズだけ (= ノイズの床) |
| P6 ReasoningBank | `python -m evo run --method reasoningbank --stream procedure --limit 10 --holdout-n 5 --sub 5 --show` | 1 件ごとに「引いたメモリと類似度」。`runs/…/memory.jsonl` が増える |
| P6/P12 F1 検索の衝突 | `python -m evo demo f1` | 似た依頼・逆の手順: 連携システム (P4) の「既定値で埋める・スラッシュ日付」の教訓を夜間バッチ/窓口の依頼に当てて誤る。見出しの無い転送で起きやすい |
| P7 GEPA / F2 干渉 | `python -m evo demo f2 --limit 20 --holdout-n 10` | 共有の戦略が書き換わるたびに、前のグループの hold-out が落ちる (監査ログの書き換え履歴) |
| P8 Meta-Harness / F3 | `python -m evo demo f3 --limit 20 --holdout-n 10` | 検証 (いまの区切り) で 0→7 に上がった編集を受理 → 旧グループ (T1・T4) が落ちる。`harness.py` の RULES |
| P9 トレードオフ | `python -m evo compare --trials 3` → `python -m evo serve` で `http://127.0.0.1:8880/` | 5 条件 × 4 流れの表と P–S 平面。GEPA が右下 (伸びるが忘れる) |
| P10 守り C | `python -m evo run --method guarded --stream composite --limit 20 --holdout-n 10 --sub 10 --interactive` | ゲートの通過/却下・承認を端末で聞く・ロールバック。`approvals.jsonl` |
| P11 守りの値段 / F5 | `python -m evo demo f5` / `python -m evo clean --only T1 P2 W1` | 守るものの無い場面で、守りの分だけ P・Δ̄ が下がる (出どころ不明の転送に当てない・承認待ち) |
| P13 F4 自己申告 | `python -m evo demo f4 --limit 20 --holdout-n 10` | 「経験から 4 回改善・直近 100%」の自己申告と、隠した hold-out の S (大きく負) を並べる |
| P13 実測 | `python -m experiment.prereg` → `python -m experiment.v2_run plan` → `python -m experiment.v2_run table` / `verify` (実測そのものは `v2_run run --trial K --method M --stream S --real` を 60 本) | 本物のモデルの 5 行 × 3 回。結果と判定は `experiment/PREREG_v2.md` (2026-12-13 記入) |
| P13 再生 | `python -m experiment.v2_run verify` / `python tools/replay_show_v2.py drops` など | 講師の v2 の記録 (`experiment/replays/full_v2/`) を費用 0 で再生 (v1 は `tools/replay_show.py`) |
| P14 監査 | `python -m evo verify-audit runs/<実行>/audit.jsonl` | 自己進化の出来事 (メモリ追加・書き換え・受理・却下・承認・ロールバック) がハッシュの鎖で残る |

## 短い引数の目安 (本物のモデル)

`run` 1 回の呼び出し数 ≒ 流れの依頼数 × 2 (答え＋振り返り) ＋ hold-out 数 × グループ数 × チェックポイント数。
v2 の設定 `--limit 10 --holdout-n 10 --sub 5 --measure block` の topic (4 グループ・測るのは境目の 5 回) なら 40×2 ＋ 10×4×5 = 約 280 回 (凍結は振り返りが無く 240 回)。
実行前に見込みを表示する。v1 の設定 (`--holdout-n 5`・5 件ごとに測る 9 回) では 40×2 ＋ 5×4×9 = 約 260 回だった。
