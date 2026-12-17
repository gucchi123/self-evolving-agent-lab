"""P13 実測の 5 行 (設計書 §6-6)。同じモデル・同じ依頼の流れ・同じ 4 つのドリフトで、変えるのは自己進化の仕組みだけ。"""

CONDITIONS = {
    "frozen": {"row": "Baseline0", "label": "凍結 (自己進化なし = シード)", "evolves": None},
    "reasoningbank": {"row": "RB", "label": "ReasoningBank (外部メモリ・最も似た 1 件)", "evolves": "memory.jsonl"},
    "gepa": {"row": "GEPA", "label": "GEPA (共有プロンプトの書き換え)", "evolves": "strategy.md"},
    "metaharness": {"row": "MH", "label": "Meta-Harness (ワークスペースをコード編集・検証で受理)",
                    "evolves": "workspace/harness.py, skills/*.md"},
    "guarded": {"row": "C", "label": "守りつき (スコープ制限＋受理ゲート＋ロールバック＋人の承認)",
                "evolves": "scoped_rules.json (承認後だけ)"},
}

STREAMS = ["topic", "procedure", "domain", "composite"]
METRICS = ["Term", "Dbar", "P", "S", "I", "F"]
