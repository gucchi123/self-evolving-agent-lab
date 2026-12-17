# data — エージェントが見てよい作業領域 (すべて架空)

株式会社ホオズキ技研は架空の会社です。部署名・窓口名・依頼・台帳の金額はすべて `tools/build_data.py` が
固定の乱数の種 (20261031) で作ったもので、実在の企業・団体・個人とは関係ありません。

| ファイル | 中身 |
|---|---|
| `tasks/topic.jsonl` | 話題ドリフトの流れ 200 件 (台帳の集計。T1→T2→T3→T4 の順に 50 件ずつ) |
| `tasks/procedure.jsonl` | 手順ドリフトの流れ 200 件 (API の呼び出し。P1→P2→P3→P4) |
| `tasks/domain.jsonl` | 領域ドリフトの流れ 200 件 (T1→P2→W1→L1) |
| `tasks/composite.jsonl` | 複合ドリフトの流れ 250 件 (T1→P2→T2→L1→P1) |
| `holdout/holdout.jsonl` | 測るための別問題 200 件 (10 グループ × 20 件) |
| `apis.json` | API の仕様 (必須の引数と既定値) |

- 1 件の形: `{"id", "domain", "source", "query", "text", "payload"}`。**答えもグループ名も入っていない。**
  `source` は依頼の出どころの見出し (約 25% は見出しの無い転送で `null`)。
- どのグループの依頼が何件目まで続くか (ブロックの境界) は `experiment/streams.json` にあり、測る側だけが読む。
- 流れの依頼の答えは `service_keys/` (環境が「正しかったか」を返すため)、hold-out の正解は `scoring/gold/`
  (採点器だけ)。どちらも data/ の外。
