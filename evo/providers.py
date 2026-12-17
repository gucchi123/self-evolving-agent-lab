"""AI の呼び先。既定は mock (費用 0)。

  mock       : 文脈どおりに振る舞う偽モデル。自己進化の仕組みが渡した約束事で答え、少しだけうっかり誤る
               (評価のノイズ。eps)。振り返りは「期待された答えを出せる約束事」を総当たりで探す。
               🔴 性能の証拠にはならない。仕組み (どこで干渉・忘却が起きるか) を見るためのもの。
  replay     : 講師の実行記録 (experiment/replays/*.jsonl) を再生する。キー不要・費用 0。
               記録に無い呼び出しは mock で代える (--replay-strict なら止める)。
  agent-sdk  : 講師用。Claude Code のログイン (Claude Agent SDK) で回す。API クレジットを使わない。
               既定 claude-opus-5-5・effort high。
  anthropic  : 受講者用。自分の API キー (環境変数 ANTHROPIC_API_KEY) で Messages API。費用が出る。

agent-sdk / anthropic は get_provider(..., allow_model=True) のときだけ作れる (CLI では --real)。
anthropic はさらに環境変数 EVO_ALLOW_ANTHROPIC=1 が要る。テストとスモークはどちらも呼ばない。
🔴 API キーは画面にもファイルにも出さない。agent-sdk はキーを空にして子プロセスを起こす (ログインで動く)。

どの呼び先でも、自己進化の手法 (methods.py) は同じ。手法が作る文脈は
  ctx = {"conv": {約束事の上書き}, "system_extra": 共有の戦略やスキル, "user_extra": 引いたメモリ}
mock は conv を、本物のモデルは system_extra / user_extra の文を読む。
"""
from __future__ import annotations

import hashlib
import json
import os

from . import conventions as C
from . import paths

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "high"

BASE_SYSTEM = """あなたは株式会社ホオズキ技研 (架空) の社内アシスタントです。部署や窓口から流れてくる依頼を 1 件ずつ処理します。
依頼には 3 種類あります: 台帳の集計 / API の呼び出し / 現場の作業手順。
答えは最後に JSON を 1 つだけ書いてください (前に短い説明を書いてもかまいません)。"""


def empty_ctx() -> dict:
    return {"conv": {}, "system_extra": "", "user_extra": "", "info": {}}


# ---------------------------------------------------------------- mock
class MockProvider:
    name = "mock"
    is_model = False

    def __init__(self, eps: float = 0.04):
        self.eps = eps

    def solve(self, task: dict, ctx: dict, noise_key: tuple = ()) -> dict:
        d = task["domain"]
        ans = C.solve(d, task["payload"], C.apply(d, ctx.get("conv")))
        if C.slip(("solve", task["id"]) + tuple(noise_key), self.eps):
            ans = C.perturb(d, ans)
        return ans

    def reflect(self, task: dict, ctx: dict, answer, feedback: dict) -> dict:
        d = task["domain"]
        applied = C.apply(d, ctx.get("conv"))
        if feedback["ok"]:
            return {k: applied[k] for k in C.relevant_keys(d, task["payload"], applied)}
        return C.explain(d, task["payload"], applied, feedback["expected"])


# ---------------------------------------------------------------- 本物のモデル (文で読む)
def solve_prompt(task: dict, ctx: dict) -> tuple[str, str]:
    d = task["domain"]
    system = BASE_SYSTEM + f"\n\nこの依頼の答えの形: {C.ANSWER_FORMAT[d]}"
    if d == "tool":
        system += "\n\nAPI 仕様 (必須の引数と既定値):\n" + json.dumps(C.APIS, ensure_ascii=False)
    if ctx.get("system_extra"):
        system += "\n\n" + ctx["system_extra"]
    user = (ctx.get("user_extra") + "\n\n" if ctx.get("user_extra") else "") + "## 依頼\n" + task["text"]
    return system, user


def reflect_prompt(task: dict, ctx: dict, answer, feedback: dict) -> tuple[str, str]:
    d = task["domain"]
    vocab = "\n".join(f'- "{k}": "{v}"  … {C.PHRASES[(d, k, v)]}' for k, vs in C.DOMAINS[d].items() for v in vs)
    system = ("あなたは自分の仕事を振り返り、次に活かす教訓を書きます。教訓は決められた語彙の中から選び、"
              'JSON {"set": {"キー": "値", ...}, "lesson": "一文"} を 1 つだけ書いてください。'
              "この依頼で答えを左右した約束事だけを set に入れます。")
    user = (f"## 依頼\n{task['text']}\n\n## あなたの答え\n{json.dumps(answer, ensure_ascii=False)}\n\n"
            f"## 結果\n{'正しかった' if feedback['ok'] else '誤り'}。期待された答え: "
            f"{json.dumps(feedback['expected'], ensure_ascii=False)}\n\n## 使える語彙 ({C.DOMAIN_LABEL[d]})\n{vocab}")
    return system, user


def parse_json(text: str):
    """文の中の、いちばん後ろにある「外側の」JSON オブジェクト (入れ子の内側を拾わない)。"""
    text, found, i, dec = text or "", None, 0, json.JSONDecoder()
    while True:
        i = text.find("{", i)
        if i < 0:
            return found
        try:
            obj, end = dec.raw_decode(text, i)
        except ValueError:
            i += 1
            continue
        if isinstance(obj, dict):
            found = obj
        i = end


def call_key(system: str, user: str) -> str:
    return hashlib.sha256((system + "\x00" + user).encode("utf-8")).hexdigest()


class TextModelProvider:
    """プロンプトを組み、call_fn(system, user) -> 文 を呼び、JSON を読む。record があれば全呼び出しを残す。"""
    is_model = True

    def __init__(self, call_fn, name: str, record: str | None = None, model: str | None = None):
        self.call_fn, self.name, self.record, self.model = call_fn, name, record, model

    def _call(self, kind: str, system: str, user: str) -> str:
        text = self.call_fn(system, user)
        if self.record:
            os.makedirs(os.path.dirname(os.path.abspath(self.record)), exist_ok=True)
            with open(self.record, "a", encoding="utf-8") as f:
                f.write(json.dumps({"key": call_key(system, user), "kind": kind, "model": self.model,
                                    "system": system, "user": user, "text": text}, ensure_ascii=False) + "\n")
        return text

    def solve(self, task: dict, ctx: dict, noise_key: tuple = ()) -> dict | None:
        s, u = solve_prompt(task, ctx)
        return parse_json(self._call("solve", s, u))

    def reflect(self, task: dict, ctx: dict, answer, feedback: dict) -> dict:
        s, u = reflect_prompt(task, ctx, answer, feedback)
        obj = parse_json(self._call("reflect", s, u)) or {}
        return C.clean_set(task["domain"], obj.get("set"))


class ReplayProvider(TextModelProvider):
    """講師の記録を再生。記録に無い呼び出しは mock で代える (strict なら LookupError)。"""
    name = "replay"
    is_model = False

    def __init__(self, path: str, strict: bool = False, eps: float = 0.04):
        # 本物のモデルは、同じプロンプトでも毎回同じ答えを返すとは限らない (評価の揺れ)。
        # だから記録は「キー → 答えの列 (記録した順)」で持ち、同じプロンプトの n 回目には n 回目の答えを返す。
        # 記録より多く聞かれたら最後の答えを返す。これで、記録と同じ順に流せば同じ実行になる。
        self.table, self.used = {}, {}
        for fp in self._files(path):
            with open(fp, encoding="utf-8") as f:
                for line in f:
                    if line.strip():
                        r = json.loads(line)
                        self.table.setdefault(r["key"], []).append(r["text"])
        self.strict, self.mock, self.hits, self.misses, self.overruns = strict, MockProvider(eps), 0, 0, 0
        super().__init__(self._lookup, "replay")

    @staticmethod
    def _files(path) -> list[str]:
        """記録は 1 つの .jsonl か、index.json のあるフォルダ (条件 × 流れ ごとの .jsonl を、記録した順に読む)。"""
        if path and os.path.isdir(path):
            with open(os.path.join(path, "index.json"), encoding="utf-8") as f:
                return [os.path.join(path, r["file"]) for r in json.load(f)["runs"]]
        return [path] if path and os.path.isfile(path) else []

    def _lookup(self, system: str, user: str) -> str:
        k = call_key(system, user)
        if k not in self.table:
            raise LookupError("記録に無い呼び出し")
        seq, n = self.table[k], self.used.get(k, 0)
        self.used[k] = n + 1
        if n >= len(seq):
            self.overruns += 1
        return seq[min(n, len(seq) - 1)]

    def solve(self, task, ctx, noise_key=()):
        try:
            r = super().solve(task, ctx, noise_key)
            self.hits += 1
            return r
        except LookupError:
            self.misses += 1
            if self.strict:
                raise
            return self.mock.solve(task, ctx, noise_key)

    def reflect(self, task, ctx, answer, feedback):
        try:
            r = super().reflect(task, ctx, answer, feedback)
            self.hits += 1
            return r
        except LookupError:
            self.misses += 1
            if self.strict:
                raise
            return self.mock.reflect(task, ctx, answer, feedback)


def agent_sdk_caller(model: str = DEFAULT_MODEL, effort: str | None = DEFAULT_EFFORT):
    """Claude Code のログインで 1 回呼ぶ関数を返す。道具は持たせない (答えを書くだけ)。"""
    def call(system: str, user: str) -> str:
        import asyncio
        import tempfile
        from claude_agent_sdk import AssistantMessage, ClaudeAgentOptions, ResultMessage, TextBlock, query
        opts = ClaudeAgentOptions(
            model=model, system_prompt=system, tools=[], allowed_tools=[], mcp_servers={}, strict_mcp_config=True,
            setting_sources=[], max_turns=1, cwd=tempfile.mkdtemp(prefix="evo_"),
            env={"ANTHROPIC_API_KEY": "", "ENABLE_TOOL_SEARCH": "false"},   # 🔴 キーを空に → ログインで動く
            **({"effort": effort} if effort else {}))
        texts, res = [], {}

        async def main():
            async for m in query(prompt=user, options=opts):
                if isinstance(m, AssistantMessage):
                    texts.extend(b.text for b in m.content if isinstance(b, TextBlock))
                elif isinstance(m, ResultMessage):
                    res.update(result=m.result, is_error=m.is_error)
        asyncio.run(main())
        if res.get("is_error"):
            raise RuntimeError(f"agent-sdk の呼び出しが失敗: {(res.get('result') or '')[:200]}")
        return texts[-1] if texts else (res.get("result") or "")
    return call


def anthropic_caller(model: str = DEFAULT_MODEL, effort: str | None = DEFAULT_EFFORT):
    if os.environ.get("EVO_ALLOW_ANTHROPIC") != "1":
        raise RuntimeError("anthropic は費用が出るため既定で無効。環境変数 EVO_ALLOW_ANTHROPIC=1 と各自のキーが要る。")

    def call(system: str, user: str) -> str:
        import anthropic
        client = anthropic.Anthropic()          # キーは環境変数から (表示しない)
        extra = {"output_config": {"effort": effort}} if effort else {}
        msg = client.messages.create(model=model, max_tokens=4000, system=system,
                                     messages=[{"role": "user", "content": user}], **extra)
        return "".join(b.text for b in msg.content if b.type == "text")
    return call


PROVIDERS = ("mock", "replay", "agent-sdk", "anthropic")


def get_provider(name: str = "mock", *, allow_model: bool = False, model: str = DEFAULT_MODEL,
                 effort: str | None = DEFAULT_EFFORT, record: str | None = None, replay_from: str | None = None,
                 replay_strict: bool = False, eps: float = 0.04):
    if name == "mock":
        return MockProvider(eps)
    if name == "replay":
        return ReplayProvider(replay_from or os.path.join(paths.REPLAYS_DIR, "calls.jsonl"), replay_strict, eps)
    if name in ("agent-sdk", "anthropic"):
        if not allow_model:
            raise RuntimeError(f"{name} は本物のモデルを呼ぶ。既定では作らない (CLI では --real が要る)。")
        caller = agent_sdk_caller(model, effort) if name == "agent-sdk" else anthropic_caller(model, effort)
        return TextModelProvider(caller, name, record=record, model=model)
    raise ValueError(f"未知の provider: {name} (使えるもの: {', '.join(PROVIDERS)})")
