# scoring/gold — 採点器だけが読む正解表 (架空)

- `holdout_gold.json` : hold-out (測るための別問題) 200 件の正解とグループ。グループごとに 20 件。
- `groups.json`       : 10 グループの本当の約束事 (解説・採点用)。

どちらも `tools/build_data.py` が乱数の種を固定して作る。手で書き換えない。
エージェント (evo/methods.py・evo/providers.py) はここを読まない (tests/test_isolation.py)。
ハッシュは `experiment/PREREG.md` に記録し、実測の前に `python -m experiment.prereg` で照合する。
