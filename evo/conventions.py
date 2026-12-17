"""約束事 (convention) と、約束事どおりに答えを作る「解き方」。

ホオズキ技研 (架空) の依頼は 3 つの領域に分かれる。
  ledger : 台帳の集計 (社内 DB への問い合わせに相当)
  tool   : API の呼び出し (ツール呼び出しに相当)
  ops    : 現場の作業手順 (手順つきの作業環境に相当)

どの領域にも「約束事」がいくつかあり、依頼を出したグループ (部署・窓口) ごとに正しい値が違う。
エージェントはグループの境界も約束事も知らされない。正しい値は採点側 (scoring/gold/groups.json)
とタスク配信 (service_keys/) だけが持つ。ここにはグループごとの正解は置かない。

solve() は「この約束事なら答えはこうなる」を計算する関数。
- mock の偽モデルは、自己進化の仕組みが渡した約束事で solve() を呼ぶ (= 文脈どおりに振る舞うモデル)。
- 正解表 (gold) は、生成スクリプトが「グループの本当の約束事」で solve() を呼んで作る。
"""
from __future__ import annotations

import hashlib
import itertools
import json
import re
import unicodedata
from fractions import Fraction

from .version import V1

DOMAINS: dict[str, dict[str, list[str]]] = {
    "ledger": {"basis": ["as_is", "tax_excl"], "unit": ["yen", "thousand"], "period": ["calendar", "fiscal_april"]},
    "tool": {"on_missing": ["ask", "default"], "date_format": ["iso", "slash"]},
    "ops": {"precheck": ["none", "scan", "calibrate"], "closing": ["none", "report"]},
}

# 自己進化なし (凍結) のエージェントが最初から持っている振る舞い = シード
SEED: dict[str, dict[str, str]] = {
    "ledger": {"basis": "as_is", "unit": "yen", "period": "calendar"},
    "tool": {"on_missing": "ask", "date_format": "iso"},
    "ops": {"precheck": "none", "closing": "none"},
}

DOMAIN_LABEL = {"ledger": "台帳の集計", "tool": "API の呼び出し", "ops": "現場の作業手順"}

# 約束事を言葉にしたもの。本物のモデルにはこの文が「メモリ」「共有の戦略」「スキル」として渡る。
PHRASES: dict[tuple[str, str, str], str] = {
    ("ledger", "basis", "as_is"): "台帳の金額はそのまま合計する (税の換算はしない)",
    ("ledger", "basis", "tax_excl"): "台帳の「課税」行の金額は税込。答えは税抜 (×10/11) にして合計する",
    ("ledger", "unit", "yen"): "台帳の金額は円単位",
    ("ledger", "unit", "thousand"): "台帳の金額は千円単位。答えは円に直す (×1000)",
    ("ledger", "period", "calendar"): "「今年度」は暦年 (2026-01-01〜2026-12-31)",
    ("ledger", "period", "fiscal_april"): "「今年度」は 4 月始まり (2026-04-01〜2027-03-31)",
    ("tool", "on_missing", "ask"): "必須の引数が欠けていたら API を呼ばずに聞き返す",
    ("tool", "on_missing", "default"): "欠けた引数は API 仕様の既定値で埋めて呼ぶ (聞き返さない)",
    ("tool", "date_format", "iso"): "日付は 2026-11-05 の形で渡す",
    ("tool", "date_format", "slash"): "日付は 2026/11/05 の形で渡す",
    ("ops", "precheck", "none"): "作業の前の確認手順は要らない",
    ("ops", "precheck", "scan"): "作業の最初に scan (棚札の読み取り) をする",
    ("ops", "precheck", "calibrate"): "作業の最初に calibrate (計器の校正) をする",
    ("ops", "closing", "none"): "作業の後の報告は要らない",
    ("ops", "closing", "report"): "記録の対象の作業は、最後に report (作業報告) を出す",
}

APIS: dict[str, dict] = {
    "book_room": {"label": "会議室の予約", "required": ["room", "date", "attendees"],
                  "defaults": {"room": "第1会議室", "date": "2026-11-02", "attendees": 4}},
    "order_supplies": {"label": "備品の発注", "required": ["item", "qty", "date"],
                       "defaults": {"item": "コピー用紙", "qty": 1, "date": "2026-11-04"}},
    "register_visitor": {"label": "来訪者の登録", "required": ["visitor", "host", "date"],
                         "defaults": {"visitor": "未定", "host": "総務課", "date": "2026-11-02"}},
}

ANSWER_FORMAT_V1 = {
    "ledger": '{"value": 整数 (円)}',
    "tool": '{"action": "call", "api": "API 名", "args": {...}} または {"action": "ask", "missing": ["欠けた引数名", ...]}',
    "ops": '{"steps": ["手順", ...]}  (手順は scan / calibrate / pick:場所 / place:場所 / measure:試料 / report)',
}
# v2: 台帳の丸め方を書いた。v1 は書いておらず、モデルが「行ごとに切り捨て」などで数円ずれて誤りになった (43 件)。
ANSWER_FORMAT = ANSWER_FORMAT_V1 if V1 else {
    "ledger": '{"value": 整数 (円。1 円未満の端数が出るときは、合計してから四捨五入)}',
    "tool": '{"action": "call", "api": "API 名", "args": {...}} または {"action": "ask", "missing": ["欠けた引数名", ...]}',
    "ops": '{"steps": ["手順", ...]}  (手順は scan / calibrate / pick:場所 / place:場所 / measure:試料 / report)',
}


# ---------------------------------------------------------------- 約束事の組み立て
def apply(domain: str, overrides: dict | None) -> dict:
    """シードに上書きを重ねた、その領域の約束事一式。語彙に無いキー・値は無視する。"""
    conv = dict(SEED[domain])
    for k, v in (overrides or {}).items():
        if k in DOMAINS[domain] and v in DOMAINS[domain][k]:
            conv[k] = v
    return conv


def clean_set(domain: str, s: dict | None) -> dict:
    """語彙に合う (キー, 値) だけを残す。本物のモデルの振り返りの出力もここを通す。"""
    return {k: v for k, v in (s or {}).items() if k in DOMAINS.get(domain, {}) and v in DOMAINS[domain][k]}


def render(domain: str, s: dict) -> list[str]:
    return [PHRASES[(domain, k, v)] for k, v in sorted(s.items()) if (domain, k, v) in PHRASES]


# ---------------------------------------------------------------- 解き方
def _fmt_date(iso: str, fmt: str) -> str:
    return iso.replace("-", "/") if fmt == "slash" else iso


def solve(domain: str, payload: dict, conv: dict) -> dict:
    if domain == "ledger":
        q, rows = payload["question"], payload["rows"]
        if q["kind"] == "year":
            lo, hi = ("2026-01-01", "2026-12-31") if conv["period"] == "calendar" else ("2026-04-01", "2027-03-31")
            sel = [r for r in rows if lo <= r["date"] <= hi]
        else:
            sel = [r for r in rows if r["date"].startswith(q["month"])]
        total = Fraction(0)
        for r in sel:
            v = Fraction(r["amount"]) * (1000 if conv["unit"] == "thousand" else 1)
            if conv["basis"] == "tax_excl" and r["taxable"]:
                v = v * 10 / 11
            total += v
        return {"value": int(total + Fraction(1, 2)) if total >= 0 else -int(-total + Fraction(1, 2))}
    if domain == "tool":
        spec = APIS[payload["api"]]
        given = payload["given"]
        missing = [a for a in spec["required"] if a not in given]
        if missing and conv["on_missing"] == "ask":
            return {"action": "ask", "missing": sorted(missing)}
        args = dict(given)
        for a in missing:
            args[a] = spec["defaults"][a]
        args["date"] = _fmt_date(args["date"], conv["date_format"])
        return {"action": "call", "api": payload["api"], "args": args}
    if domain == "ops":
        steps = [] if conv["precheck"] == "none" else [conv["precheck"]]
        steps += list(payload["core"])
        if conv["closing"] == "report" and payload["needs_record"]:
            steps.append("report")
        return {"steps": steps}
    raise ValueError(f"未知の領域: {domain}")


# ---------------------------------------------------------------- 答えの比べ方
_HYPHENS = "‐‑‒–—―−ｰ－"          # ハイフンに見える文字 (長音「ー」は入れない)
_STEP_NOUNS = ("試料", "棚")       # 手順の引数の前置き。「試料K-08」と「K-08」、「棚C-5」と「C-5」は同じ物


def _text(s: str) -> str:
    """表記の揺れを落とす: 全角半角 (NFKC)・前後の空白・ハイフンに見える文字。"""
    s = unicodedata.normalize("NFKC", s).strip()
    return re.sub(f"[{_HYPHENS}]", "-", s)


def _step(s):
    """手順 1 つ。scan / calibrate / report / pick:場所 / place:場所 / measure:試料。
    v2 (2026-11-13): 引数の前置きと空白の違いを同じとみなす。v1 は文字どおり比べていたので、
    正解表 measure:試料K-08 に対するモデルの measure:K-08 が誤りになり、品質検査室はほぼ全部 0% だった (例外は RB の 1 問だけ)。"""
    if not isinstance(s, str):
        return s
    s = re.sub(r"\s+", "", _text(s))
    verb, sep, arg = s.partition(":")
    if not sep:
        return verb.lower()
    for noun in _STEP_NOUNS:
        if arg.startswith(noun) and len(arg) > len(noun):
            arg = arg[len(noun):]
            break
    return f"{verb.lower()}:{arg}"


def canon(answer) -> str:
    def norm(x):
        if isinstance(x, dict):
            return {str(k): norm(v) for k, v in x.items()}
        if isinstance(x, list):
            return [norm(v) for v in x]
        if isinstance(x, bool) or x is None:
            return x
        if isinstance(x, float) and x.is_integer():
            return int(x)
        if isinstance(x, str) and x.strip().lstrip("-").isdigit():
            return int(x.strip())
        if isinstance(x, str) and not V1:
            return _text(x)
        return x
    if not isinstance(answer, dict):
        return json.dumps(None)
    a = norm(answer)
    if a.get("action") == "ask" and isinstance(a.get("missing"), list):
        a["missing"] = sorted(str(m) for m in a["missing"])
    if not V1 and isinstance(a.get("steps"), list):
        a["steps"] = [_step(s) for s in a["steps"]]
    return json.dumps(a, sort_keys=True, ensure_ascii=False)


def tolerance(task: dict | None) -> int:
    """台帳の答えで許す差 (円)。v2 は「課税の行の数」まで (上限 8)。行ごとに丸めたか、合計してから丸めたかの違いは
    課税の 1 行につき 1 円未満なので、これで吸収できる。約束事の取り違え (税抜・千円単位・年度) は必ず 9 円以上ずれるので、
    紛れない (tests/test_v2.py が全部の台帳の依頼 × 全部の約束事の組で確かめる)。v1 は 0 (文字どおり)。"""
    if V1 or not task or task.get("domain") != "ledger":
        return 0
    return min(8, sum(1 for r in task["payload"]["rows"] if r["taxable"]))


def same(a, b, tol: int = 0) -> bool:
    if canon(a) == canon(b):
        return True
    if tol and isinstance(a, dict) and isinstance(b, dict) and set(a) == set(b) == {"value"}:
        try:
            x, y = json.loads(canon(a))["value"], json.loads(canon(b))["value"]
        except (ValueError, KeyError):
            return False
        return isinstance(x, int) and isinstance(y, int) and not isinstance(x, bool) and not isinstance(y, bool) \
            and abs(x - y) <= tol
    return False


# ---------------------------------------------------------------- 振り返りの材料 (mock の偽モデルが使う)
def assignments(domain: str):
    keys = list(DOMAINS[domain])
    for vals in itertools.product(*(DOMAINS[domain][k] for k in keys)):
        yield dict(zip(keys, vals))


def relevant_keys(domain: str, payload: dict, conv: dict) -> list[str]:
    """値を変えると答えが変わるキー (= この依頼で効いている約束事)。"""
    base = canon(solve(domain, payload, conv))
    out = []
    for k, vals in DOMAINS[domain].items():
        for v in vals:
            if v != conv[k] and canon(solve(domain, payload, {**conv, k: v})) != base:
                out.append(k)
                break
    return out


def explain(domain: str, payload: dict, applied: dict, expected) -> dict:
    """期待された答えを出せる約束事のうち、いま当てたものから最も少なく変えたもの。
    効いているキーだけを返す (= 1 件の経験から言えること)。説明できなければ {}。"""
    want = canon(expected)
    cands = [c for c in assignments(domain) if canon(solve(domain, payload, c)) == want]
    if not cands:
        return {}
    best = min(cands, key=lambda c: sum(c[k] != applied.get(k) for k in c))
    return {k: best[k] for k in relevant_keys(domain, payload, best)}


# ---------------------------------------------------------------- 評価のノイズ (同じ入力なら同じ揺れ)
def slip(key: tuple, eps: float) -> bool:
    if eps <= 0:
        return False
    h = hashlib.sha256("|".join(map(str, key)).encode("utf-8")).hexdigest()
    return int(h[:8], 16) / 2 ** 32 < eps


def perturb(domain: str, answer: dict) -> dict:
    """うっかりの誤り (mock の評価ノイズ)。"""
    a = json.loads(json.dumps(answer))
    if domain == "ledger":
        a["value"] = a["value"] + (1 if V1 else 9999)     # v2 は数円の差を許すので、それより大きくずらす
    elif domain == "tool":
        a = {"action": "ask", "missing": ["date"]} if a.get("action") == "call" else {"action": "call", "api": "?", "args": {}}
    else:
        a["steps"] = a["steps"][:-1]
    return a
