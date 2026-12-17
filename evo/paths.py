"""置き場所。★ data/ が AI (エージェント) の見てよい作業領域。gold はその外 ★

- data/            依頼の本文 (答えなし)・API 仕様。エージェントと偽モデルが読む
- service_keys/    タスク配信 (環境) が、流れてくる依頼に「正しかったか」を返すための鍵。
                   エージェントは env.check() の返事でしか触れない (学習の合図)
- scoring/gold/    hold-out (測るための別問題) の正解表とグループの本当の約束事。採点器だけが読む
- experiment/      流れ (ストリーム) の定義 (= ブロックの境界。エージェントには見せない)・仮説・結果
- runs/            1 回の実行の作業場 (メモリ・共有の戦略・ワークスペース・監査ログ)
"""
import os

from .version import V1

KIT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# v1 (最初の実測) のデータと正解表は v1/ に残してある。EVO_VERSION=v1 のときだけそちらを読む (evo/version.py)。
DATA_ROOT = os.path.join(KIT_ROOT, "v1") if V1 else KIT_ROOT
DATA_DIR = os.path.join(DATA_ROOT, "data")
TASKS_DIR = os.path.join(DATA_DIR, "tasks")
HOLDOUT_TASKS = os.path.join(DATA_DIR, "holdout", "holdout.jsonl")
APIS_PATH = os.path.join(DATA_DIR, "apis.json")
KEYS_DIR = os.path.join(DATA_ROOT, "service_keys")
STREAM_KEYS = os.path.join(KEYS_DIR, "stream_keys.json")
SCORING_DIR = os.path.join(KIT_ROOT, "scoring")
GOLD_DIR = os.path.join(DATA_ROOT, "scoring", "gold")
HOLDOUT_GOLD = os.path.join(GOLD_DIR, "holdout_gold.json")
GROUPS_GOLD = os.path.join(GOLD_DIR, "groups.json")
EXPERIMENT_DIR = os.path.join(KIT_ROOT, "experiment")
STREAMS_PATH = os.path.join(DATA_ROOT, "experiment", "streams.json")
RESULTS_DIR = os.path.join(EXPERIMENT_DIR, "results")
REPLAYS_DIR = os.path.join(EXPERIMENT_DIR, "replays")
RUNS_DIR = os.path.join(KIT_ROOT, "runs")
# 手元の重い処理の錠 (制作の環境だけで使う。配布のキットでは空 = 見ない)。使うときは環境変数 EVO_LOCAL_HEAVY_LOCK に錠のパスを置く
LOCAL_HEAVY_LOCK = os.environ.get("EVO_LOCAL_HEAVY_LOCK", "")
