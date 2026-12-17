# evolving-agent-mock — 自己進化するエージェントは本当に学習しているか (配布キット)

講座「自己進化するAIエージェントは本当に学習しているか ― 3つの手法を、忘却まで測って比べる」の手元ラボ。
**登場する会社 (株式会社ホオズキ技研)・部署・依頼・数値はすべて架空です。** 実在の企業・団体・個人とは関係ありません。

「使うほど賢くなる」エージェント (モデルの重みは凍結のまま、メモリ・プロンプト・コードを自分で書き換える) を、
**新しい課題で伸びた分 (可塑性 P)** と **前にできたことを壊した分 (安定性 S = −(干渉 I + 忘却 F))** に分けて測る。
採点は隠した hold-out の正解表とコードだけ。AI の自己申告 (「改善しました」) は使わない。

- 一次情報: Chen ほか「Are Self-Evolving Agents Continual Learners?」arXiv 2610.25858 (式 (7)〜(11) は `evo/metrics.py`。2026-11-13 に本文と照合。`REFERENCES.md`)
- 言語: Python 3.11+ **標準ライブラリのみ** (本物のモデルの経路だけ `claude_agent_sdk` / `anthropic` を関数の中で import)
- AI の呼び先: 既定 **`mock`** (費用 0)。`replay` (講師の記録を再生・費用 0) / `agent-sdk` (Claude Code のログイン・`claude-opus-5-5` effort high) / `anthropic` (各自のキー)。
  本物のモデルは **`--real` を付けたときだけ**。
- ポート: **コンソール 8880 / タスク配信 8881**。どちらも **127.0.0.1 のみ** (それ以外の bind は起動時に拒否)。読み取り専用。

## 使い方 (費用 0・ネット送信なし。Windows では `set PYTHONUTF8=1` を推奨)

```
python -m evo run --method gepa --stream topic                 # 1 回流して A[t][k] と P/S/I/F
python -m evo run --method reasoningbank --stream procedure --limit 10 --holdout-n 10 --sub 5 --measure block --show
python -m evo compare --trials 3                               # 5 条件 × 4 流れ (論文 Table 1 の形)＋P–S 平面
python -m evo clean                                            # 守りの値段 (きれいな場面 10 件)
python -m evo demo f1                                          # 失敗を見せる F1〜F5
python -m evo serve                                            # http://127.0.0.1:8880/ (表と P–S 平面)
python -m evo selfcheck
python tests/run_tests.py                                      # テスト (pytest があれば python -m pytest でも可)
python -m experiment.harness smoke                             # mock の 5 条件スモーク → experiment/results/smoke_mock.json
python -m experiment.prereg                                    # 本物のモデルで測る前に gold のハッシュを照合
python tools/build_data.py                                     # データを作り直す (固定の種・同じバイト列)
```

短く見せる引数 (収録用): `--limit` 1 ブロックの依頼数 / `--holdout-n` 1 グループの hold-out 数 / `--sub` 手法の区切り (Meta-Harness の編集・守りの巻き戻しの点検の間隔) /
`--only T1 T2` 流すグループを絞る / `--measure block` ブロックの境目だけ測る。収録の台本は [`DEMOS.md`](DEMOS.md)。
守りつきの承認の間隔 (`--approve-every`) は、指定が無ければ 1 ブロックに 2 回 (流す件数の半分)。

## 版 (v1・v2・v2.1) — 実測をやり直した経緯

本物のモデルの実測は 3 つの版がある。**既定は v2.1**。v1 と v2 は消さずに残してある (`EVO_VERSION=v1` / `EVO_VERSION=v2` で当時の形に戻り、記録がそのまま再生できる)。

| | v1 (2026-11-04〜05) | v2 (2026-11-13〜18) |
|---|---|---|
| 試行 | 1 回 | 3 回 |
| hold-out | 1 グループ 5 問 (1 問 20 pt)・5 件ごとに測る | 1 グループ 10 問 (1 問 10 pt)・ブロックの境目で測る (論文と同じ) |
| 答えの比べ方 | 文字どおり | 手順の引数の表記 (「試料K-08」と「K-08」) を同じとみなす・台帳は数円の丸めの差を許す |
| データ | 試料 5 種 (hold-out の文が流れの依頼と重なっていた) | 試料 200 種・棚 54 種。hold-out の文は流れの文と重ならない |
| 守りつきの承認 | 25 件ごと (10 件のブロックでは 1 回しか来なかった) | 5 件ごと (1 ブロックに 2 回) |
| 仮説 | `experiment/PREREG.md` (H1〜H6) | `experiment/PREREG_v2.md` (H1v2〜H8v2。v1 の結果を知ったうえで書いた) |
| 記録 | `experiment/replays/full_20261104/` | `experiment/replays/full_v2/` |
| データと正解表 | `v1/` | `data/`・`service_keys/`・`scoring/gold/` |

v1 の記録を読んで、物差しと設定の誤りが 4 つ見つかった (品質検査室は表記の違いだけで、ほぼ全部の測定が 0%、など)。
モデルの誤りではなく測る側の誤りだったので、直して測り直した。何をどう直したかは `experiment/PREREG_v2.md` の表、
コードの切り替えは `evo/version.py`。**v1 の「守りの可塑性は +6.0」は設定のずれを測っていたので取り下げた。**

**v2 → v2.1 (2026-12-13〜14)**: v2 の記録を読んで、キットの Meta-Harness の欠陥が見つかった。振り返りの教訓のうち「いま効いている値 (シード) と同じもの」を規則の案にしなかったので、本物のモデルが頼まれていない report を足すとき、正しい教訓「報告は要らない」が規則にならなかった (品質検査室は 3 回とも 0%)。直して版を v2.1 に上げ、v2 の記録を v2.1 のコードで再生して一致しなかった分 (Meta-Harness の 12 本と守りの値段の Meta-Harness 4 件・4,605 回・10.9 時間) だけを回し直した。一致した分 (ほかの 4 条件の 48 本と守りの値段の 26 件) は v2 の結果を引き継ぐ (`experiment/results/v2_1/carried.json`)。経緯と判定は `experiment/PREREG_v2.md` の「v2.1」の節。

v2.1 の結果 (3 回の平均・4 つの流れの平均・シード比 pt。`experiment/results/v2_1/table.json`、判定は `experiment/PREREG_v2.md`):

| 条件 | P | S | 試行間 sd (P / S) |
|---|---|---|---|
| 凍結 | +0.9 | −2.0 | 0.69 / 2.19 |
| ReasoningBank | +41.7 | −3.8 (誤差の範囲) | 1.19 / 1.66 |
| GEPA | +60.9 | −47.2 | 1.26 / 0.87 |
| Meta-Harness (v2.1) | +48.8 | −9.8 | 2.13 / 0.11 |
| 守りつき C | +45.8 | −1.6 (誤差の範囲) | 2.06 / 0.76 |

誤差の範囲 = 凍結の S −2.0 から sd の 2 倍 (4.4) 以内 (S ≥ −6.4)。守りの値段 (きれいな場面 10 件で失った P) は平均 21.0 pt。
呼び出し 22,837 回 (引き継ぎを含む)。仮説 8 つすべて当たり。v2 (直す前) は Meta-Harness が +33.5 / −8.2・品質検査室 0%・守りの値段 20.0 pt で、H7v2 が一部外れだった (表は PREREG_v2.md に残してある)。

v2.1 の記録の中をのぞく (費用 0・キー不要。`EVO_VERSION=v2` を先に付けると v2 のまま見る):
```
python tools/replay_show_v2.py events metaharness procedure --trial 0   # 出来事と A[t][k] (回は 0〜2)
python tools/replay_show_v2.py collide reasoningbank procedure          # 引いたメモリと正誤 (検索の衝突)
python tools/replay_show_v2.py drops                                    # 受理の後に前のグループが 20 pt 以上落ちた回 (H3v2)
python tools/replay_show_v2.py selfreport | inspection | table | index
```

v1 の記録の再生 (費用 0・キー不要。道具は自動で v1 の形に切り替わる):
```
python tools/replay_show.py table                    # v1 の表 (流れごとの P / S)
python tools/replay_show.py events gepa topic        # 自己進化の出来事 (書き換え・受理・却下・承認) を順に
python tools/replay_show.py collide reasoningbank procedure   # 引いたメモリと正誤 (検索の衝突)
python tools/replay_show.py selfreport | noise | index
set EVO_VERSION=v1                                   # ↓ evo のコマンドで v1 を再生するときは、これを先に (PowerShell は $env:EVO_VERSION="v1")
python -m evo run --method gepa --stream procedure --provider replay --replay-strict --replay-from experiment/replays/full_20261104/gepa_procedure.jsonl --limit 10 --holdout-n 5 --sub 5 --approve-every 25
```

v2.1 の実測 (設定は `experiment/v2_run.py` に固定。v2 と同じ):
```
python -m experiment.v2_run plan                     # 設定と呼び出しの見込み
python -m experiment.v2_run table                    # 済んだ分の表 (5 条件・3 回の平均と試行間の sd・守りの値段)
python -m experiment.v2_run verify                   # 記録を再生して、実行時の表と一致するか
python -m experiment.v2_run carry                    # v2 の記録を v2.1 のコードで再生し、一致した分を引き継ぐ (回し直す分の一覧)
python -m evo run --method gepa --stream topic --provider replay --replay-strict --replay-from experiment/replays/full_v2/t0/gepa_topic.jsonl --limit 10 --holdout-n 10 --sub 5 --measure block
python -m evo run --method metaharness --stream domain --provider replay --replay-strict --replay-from experiment/replays/full_v2_1/t0/metaharness_domain.jsonl --limit 10 --holdout-n 10 --sub 5 --measure block
python tools/peek.py tasks | streams                 # 依頼の中身・ブロックの境界をのぞく
```
同じプロンプトの n 回目には記録の n 回目の答えを返すので、同じ順に流せば当時と同じ実行になる。
hold-out は 1 グループ 10 問・3 回。それでも小さい実測なので、**差は試行間の sd と並べて読む**。
一次情報は `REFERENCES.md`、導入前の判断シートは `JUDGMENT_SHEET.md`。

本物のモデル (講師。Claude Code のログインで動く):
```
python -m experiment.prereg
python -m experiment.v2_run rehearsal --real
python -m experiment.v2_run run --trial 0 --method gepa --stream topic --real
python -m experiment.v2_run clean --scene T1 --real
```
呼び出しは 1 本ごとに `experiment/replays/full_v2_1/` (v2.1 で回した分) に残る。v2 の記録は `experiment/replays/full_v2/`。受講者は `--provider replay` で同じ実行を費用 0 で再生できる。

## 題材

ホオズキ技研の社内アシスタントに、部署や窓口から依頼が流れてくる。依頼は 3 種類 (領域):

| 領域 | 依頼 | 約束事 (グループごとに正解が違う) |
|---|---|---|
| 台帳の集計 (ledger) | 台帳から今年度/月の合計 | 税込→税抜にするか・千円単位か・「今年度」は暦年か 4 月始まりか |
| API の呼び出し (tool) | 会議室の予約・備品の発注・来訪者の登録 | 引数が欠けたら聞き返すか既定値で埋めるか・日付の書き方 |
| 現場の作業手順 (ops) | 棚の部材を移す・試料を測る | 最初に scan / calibrate が要るか・最後に report が要るか |

10 グループ (T1〜T4・P1〜P4・W1・L1)。50 件ずつのブロックで性質が変わり、**エージェントには境界もグループ名も見せない**。
依頼の約 25% は出どころの見出しが無い転送。4 つの流れ (論文の 4 ストリームに対応):
話題 `topic` (T1→T2→T3→T4)・手順 `procedure` (P1→P2→P3→P4)・領域 `domain` (T1→P2→W1→L1)・複合 `composite` (T1→P2→T2→L1→P1)。

## 5 つの条件 (`evo/methods.py`)

| 条件 | 何を貯める/書き換える | 読み出し/受理 |
|---|---|---|
| 凍結 `frozen` | 何もしない (シード) | — |
| ReasoningBank `reasoningbank` | 依頼ごとの教訓を `memory.jsonl` へ | 依頼文が最も似た 1 件を文脈に足す |
| GEPA `gepa` | 共有の戦略 `strategy.md` を 5 件ごとの振り返りで書き換え | 全依頼に効く |
| Meta-Harness `metaharness` | `workspace/harness.py` (RULES)・`skills/*.md` を編集 | いまの区切りの検証で正答が増えたときだけ受理。harness.py は**実行せず** `ast.literal_eval` で読む |
| 守りつき C `guarded` | 出どころ (族) ごとの約束事 `scoped_rules.json` | 受理ゲート (保留セットで退行を却下)・人の承認 (`approvals.jsonl`)・ロールバック |

学ぶ材料は、流れの依頼への環境の返事 (正しかったか・期待された答え) だけ。hold-out の正解は読まない (`tests/test_isolation.py`)。

## 構成

```
evo/            エンジン (標準ライブラリのみ)
  conventions.py  約束事の語彙・シード・解き方 (グループの正解はここに置かない)
  tasks.py / env.py / embed.py   依頼の読み込み・環境の返事・文字 2-gram の埋め込み
  methods.py      5 条件 / providers.py  mock・replay・agent-sdk・anthropic
  runner.py       流して測る / metrics.py  P・S・I・F・Δ̄・Term.・BWT
  service.py(8881) / console.py(8880) / net_guard.py / audit.py (ハッシュの鎖) / cli.py
data/           ★ エージェントが見てよい作業領域 ★ 依頼 (答えなし)・hold-out の問題・API 仕様
service_keys/   流れの依頼の答え (環境が「正しかったか」を返すため。env.check だけが読む)
scoring/        採点 (コード) と gold/ (hold-out の正解・グループの約束事)。★ data/ の外 ★
experiment/     streams.json (ブロックの境界)・conditions.py・harness.py・v2_run.py (v2 / v2.1 の実測)・PREREG_v2.md / PREREG.md (v2 / v1 の仮説と結果)・prereg.py
v1/             v1 のデータと正解表 (EVO_VERSION=v1 のときだけ読む。v1 の記録の再生用)
tools/          build_data.py (固定の種でデータを作る)・replay_show_v2.py / replay_show.py (v2.1・v2 / v1 の記録をのぞく)・peek.py・split_replay.py
tests/          run_tests.py (標準ライブラリのランナー) と試験
runs/           実行の作業場 (メモリ・戦略・ワークスペース・監査ログ。git に入れない)
```

## 約束

- すべて架空。社名は `tests/test_hygiene.py` の許可リストで検査。API キー・メールアドレスは置かない。
- 本物のモデルは `--real` なしでは作らない。`anthropic` はさらに環境変数 `EVO_ALLOW_ANTHROPIC=1` が要る。
- 自己進化が書き換えるのは `runs/<実行>/` の中のファイルだけ。外への書き込み・送信はしない。
- mock の数字は仕組みを見るためのもの (性能の証拠ではない)。大きさを論文と比べない。
- 仮説は先に (`experiment/PREREG_v2.md`)、結果は実測の後にだけ埋める。物差しを直したら版を上げ、前の版の仮説・記録・表は消さない。
