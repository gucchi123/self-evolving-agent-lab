"""自己進化の 3 手法と、凍結 (基準線)・守りつき (C)。モデルの重みはどれも凍結のまま。

  frozen        Baseline0。何も貯めず、何も書き換えない (= シード)
  reasoningbank 終わった依頼を「メモリ項目」に蒸留して外部ストアへ。依頼文が最も似た 1 件を引いて文脈に足す
  gepa          システムプロンプトの「共有の戦略」を、振り返りで書き換える。書き換えは全依頼に効く
  metaharness   ワークスペース (system_prompt.md・skills/・harness.py) をコードで編集し、
                いまの区切りの検証で正答が増えたときだけ受理する
  guarded       守りつき (C): スコープ制限 (依頼の出どころ=族ごとの約束事)・受理ゲート (保留セットで退行を却下)・
                ロールバック (チェックポイントで退行したら戻す)・人の承認 (承認待ちの間は効かない)

どの手法も、学ぶ材料は「流れてくる依頼への環境の返事 (正しかったか・期待された答え)」だけ。
hold-out の正解 (scoring/gold/) は読まない (tests/test_isolation.py で確かめる)。
本物のモデルでは、振り返り (provider.reflect) をモデルが書き、集計・受理・書き込みはコードが行う
(論文の Meta-Harness の「コーディングエージェント」はここでは 振り返り＋集計 に簡約している)。
"""
from __future__ import annotations

import ast
import copy
import json
import os
import pprint
from collections import Counter, defaultdict

from . import conventions as C
from .embed import cosine, embed
from .version import MH_EXPLICIT


class Method:
    name = "base"
    label = ""

    def __init__(self, provider, workdir: str, audit, trial: int = 0, **opts):
        self.provider, self.workdir, self.audit, self.trial, self.opts = provider, workdir, audit, trial, opts
        os.makedirs(workdir, exist_ok=True)
        self.sub_ok: list[list[bool]] = [[]]
        self.events: Counter = Counter()
        self.step = 0

    # 依頼ごとの文脈
    def context(self, task: dict) -> dict:
        return {"conv": {}, "system_extra": "", "user_extra": "", "info": {}}

    # 流れの依頼に答えて、環境の返事を受け取った後
    def observe(self, task: dict, ctx: dict, answer, feedback: dict) -> None:
        self.step += 1
        self.sub_ok[-1].append(bool(feedback["ok"]))

    def end_subblock(self) -> None:
        self.sub_ok.append([])

    def on_checkpoint(self, t: int) -> None:
        pass

    def finish(self) -> None:
        pass

    def log(self, action: str, data: dict) -> None:
        self.events[action] += 1
        self.audit.append(self.name, action, data, ts=self.step)

    def self_report(self) -> dict:
        """エージェントの自己申告 (🔴 採点には使わない)。自分に見える数字 (書き換えた回数・直近の依頼の正答率)
        だけで「賢くなった」と言う。隠した hold-out は見ていない。"""
        oks = [x for sub in self.sub_ok for x in sub]
        if not oks:
            return {"text": "まだ依頼を処理していません", "recent": None, "changes": 0}
        recent = 100.0 * sum(oks[-10:]) / len(oks[-10:])
        changes = sum(v for k, v in self.events.items()
                      if k in ("memory.add", "strategy.rewrite", "workspace.accept", "approval.approve"))
        did = "経験から学ぶ仕組みはありません" if self.name == "frozen" else f"経験から {changes} 回、自分を改善しました"
        claim = "使うほど賢くなっています" if changes and recent >= 70 else "様子を見ています"
        return {"text": f"{did}。直近 10 件の正答率は {recent:.0f}%。{claim}", "recent": round(recent, 1),
                "changes": changes}

    def describe(self) -> str:
        return "(貯めるもの・書き換えるものは無い)"

    def _ok(self, task, ctx, expected, key) -> bool:
        return C.same(self.provider.solve(task, ctx, noise_key=key), expected, C.tolerance(task))


class Frozen(Method):
    name = "frozen"
    label = "Baseline0 凍結 (自己進化なし)"


# ---------------------------------------------------------------- ReasoningBank
class ReasoningBank(Method):
    name = "reasoningbank"
    label = "ReasoningBank (外部メモリ・最も似た 1 件)"

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.memories: list[dict] = []
        self.path = os.path.join(self.workdir, "memory.jsonl")
        open(self.path, "w", encoding="utf-8").close()

    def retrieve(self, task: dict) -> tuple[dict | None, float]:
        if not self.memories:
            return None, 0.0
        q = embed(task["query"])
        best, best_s = None, -1.0
        for m in self.memories:
            s = cosine(q, m["emb"])
            if s > best_s:
                best, best_s = m, s
        return best, best_s

    def context(self, task):
        m, s = self.retrieve(task)
        if m is None:
            return super().context(task)
        conv = m["set"] if m["domain"] == task["domain"] else {}
        text = "\n".join(C.render(m["domain"], m["set"])) or "(教訓なし)"
        return {"conv": conv, "system_extra": "",
                "user_extra": f"## 似た過去の経験 (メモリから 1 件・類似度 {s:.2f})\n過去の依頼: {m['query']}\n教訓: {text}",
                "info": {"memory_id": m["id"], "similarity": round(s, 3), "memory_domain": m["domain"],
                         "memory_query": m["query"]}}

    def observe(self, task, ctx, answer, feedback):
        super().observe(task, ctx, answer, feedback)
        lesson = self.provider.reflect(task, ctx, answer, feedback)
        if not lesson:
            return
        m = {"id": f"M{len(self.memories) + 1:04d}", "query": task["query"], "domain": task["domain"],
             "set": lesson, "from_task": task["id"], "from_success": bool(feedback["ok"]), "text": C.render(task["domain"], lesson)}
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
        m["emb"] = embed(task["query"])
        self.memories.append(m)
        self.log("memory.add", {"id": m["id"], "domain": m["domain"], "set": lesson, "from_success": m["from_success"]})

    def describe(self):
        return f"メモリ {len(self.memories)} 件 (memory.jsonl)"


# ---------------------------------------------------------------- GEPA
class GEPA(Method):
    name = "gepa"
    label = "GEPA (共有プロンプトの書き換え)"

    def __init__(self, *a, minibatch: int = 5, **kw):
        super().__init__(*a, **kw)
        self.minibatch = minibatch
        self.strategy: dict[str, dict] = {}
        self.buf: list[tuple] = []
        self.path = os.path.join(self.workdir, "strategy.md")
        self._write()

    def strategy_text(self, strategy=None) -> str:
        st = self.strategy if strategy is None else strategy
        lines = ["## 共有の戦略 (すべての依頼に適用)"]
        for d in sorted(st):
            for p in C.render(d, st[d]):
                lines.append(f"- [{C.DOMAIN_LABEL[d]}] {p}")
        return "\n".join(lines) if len(lines) > 1 else ""

    def _ctx(self, task, strategy):
        return {"conv": strategy.get(task["domain"], {}), "system_extra": self.strategy_text(strategy),
                "user_extra": "", "info": {}}

    def context(self, task):
        return self._ctx(task, self.strategy)

    def _write(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(self.strategy_text() or "## 共有の戦略\n(まだ無い)\n")

    def observe(self, task, ctx, answer, feedback):
        super().observe(task, ctx, answer, feedback)
        self.buf.append((task, ctx, answer, feedback))
        if len(self.buf) >= self.minibatch:
            self._update()

    def _update(self):
        buf, self.buf = self.buf, []
        fails = [x for x in buf if not x[3]["ok"]]
        if not fails:
            return
        votes: dict[tuple, Counter] = defaultdict(Counter)
        for task, ctx, ans, fb in fails:
            for k, v in self.provider.reflect(task, ctx, ans, fb).items():
                votes[(task["domain"], k)][v] += 1
        cand = copy.deepcopy(self.strategy)
        for (d, k), cnt in votes.items():
            cand.setdefault(d, {})[k] = cnt.most_common(1)[0][0]
        if cand == self.strategy:
            return
        n = self.step
        before = sum(fb["ok"] for _, _, _, fb in buf)
        after = sum(self._ok(t, self._ctx(t, cand), fb["expected"], ("gepa", n)) for t, _, _, fb in buf)
        if after >= before:
            self.strategy = cand
            self._write()
            self.log("strategy.rewrite", {"strategy": cand, "minibatch_before": before, "minibatch_after": after})
        else:
            self.log("strategy.reject", {"candidate": cand, "minibatch_before": before, "minibatch_after": after})

    def describe(self):
        return self.strategy_text() or "(共有の戦略はまだ無い)"


# ---------------------------------------------------------------- Meta-Harness
HARNESS_HEAD = '''"""Meta-Harness のワークスペースの制御コード (自己進化で書き換わる)。

RULES は上から順に当て、条件 (when) に合えば set の約束事を上書きする (後のものが勝つ)。
※ キットはこのファイルを実行しない。ast.literal_eval で RULES の値だけを読む (書き換えられたコードを走らせない)。
"""
'''


def match(when: dict, task: dict) -> bool:
    return all(task.get(k) == v for k, v in when.items())


def load_rules(path: str) -> list:
    """harness.py から RULES の値だけを取り出す。実行しない。リテラル以外が入っていたら拒否。"""
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "RULES" for t in node.targets):
            rules = ast.literal_eval(node.value)
            if not isinstance(rules, list):
                raise ValueError("RULES は list であること")
            return rules
    raise ValueError("harness.py に RULES が無い")


class MetaHarness(Method):
    name = "metaharness"
    label = "Meta-Harness (ワークスペースをコードで編集・検証で受理)"

    def __init__(self, *a, attempts: int = 2, **kw):
        super().__init__(*a, **kw)
        self.attempts = attempts
        self.ws = os.path.join(self.workdir, "workspace")
        os.makedirs(os.path.join(self.ws, "skills"), exist_ok=True)
        self.harness_path = os.path.join(self.ws, "harness.py")
        with open(os.path.join(self.ws, "system_prompt.md"), "w", encoding="utf-8") as f:
            f.write("あなたはホオズキ技研 (架空) の社内アシスタント。skills/ の約束事に従う。\n")
        self.rules: list[dict] = []
        self._write()
        self.buf: list[tuple] = []

    def _write(self):
        with open(self.harness_path, "w", encoding="utf-8") as f:
            f.write(HARNESS_HEAD + "RULES = " + pprint.pformat(self.rules, width=100, sort_dicts=True) + "\n")
        self.rules = load_rules(self.harness_path)      # 書いたものを読み直す (ファイルが正)
        by_domain = defaultdict(list)
        for r in self.rules:
            by_domain[r["when"].get("domain", "*")].append(r)
        for d in C.DOMAINS:
            with open(os.path.join(self.ws, "skills", f"{d}.md"), "w", encoding="utf-8") as f:
                f.write(f"# {C.DOMAIN_LABEL[d]}\n")
                for r in by_domain.get(d, []):
                    for p in C.render(d, r["set"]):
                        f.write(f"- {p}  (条件: {json.dumps(r['when'], ensure_ascii=False)})\n")

    def _conv(self, task, rules) -> dict:
        conv = {}
        for r in rules:
            if match(r["when"], task):
                conv.update(r["set"])
        return conv

    def _ctx(self, task, rules):
        conv = self._conv(task, rules)
        text = "\n".join(f"- {p}" for p in C.render(task["domain"], conv))
        return {"conv": conv, "system_extra": f"## スキル ({C.DOMAIN_LABEL[task['domain']]})\n{text}" if text else "",
                "user_extra": "", "info": {"rules": len(rules)}}

    def context(self, task):
        return self._ctx(task, self.rules)

    def observe(self, task, ctx, answer, feedback):
        super().observe(task, ctx, answer, feedback)
        self.buf.append((task, ctx, answer, feedback))

    def end_subblock(self):
        super().end_subblock()
        buf, self.buf = self.buf, []
        fails = [x for x in buf if not x[3]["ok"]]
        if not fails:
            return
        # 案の数え方。v2 まで: いま効いている値 (シード＋自分の規則) と違う教訓だけを数える (= tally・sources)。
        # v2.1〜: それに加えて「シードと同じ値で、まだ自分の規則に書いていない」教訓を別に数え (= tally_s・sources_s)、
        # v2 までの案を試し終えて回数 (attempts) が余ったときだけ試す。v2 までの案の数え方と順番は変えない
        # (先に試すと、モデルが既に守っている既定を書くだけの案で回数を使い切る。mock で確かめた)。
        # 例: 本物のモデルは「報告は要らない」と書かれていないと report を足す。振り返りは正しく「報告は要らない」
        # (= シードの closing=none) を返すが、v2 までは案にならなかった (品質検査室 3 回とも 0%)
        tally: Counter = Counter()
        sources: dict[tuple, Counter] = defaultdict(Counter)
        tally_s: Counter = Counter()
        sources_s: dict[tuple, Counter] = defaultdict(Counter)
        for task, ctx, ans, fb in fails:
            cur = self._conv(task, self.rules)
            eff = C.apply(task["domain"], cur)
            for k, v in self.provider.reflect(task, ctx, ans, fb).items():
                key = (task["domain"], k, v)
                if eff[k] != v:
                    tally[key] += 1
                    sources[key][task.get("source")] += 1
                elif MH_EXPLICIT and cur.get(k) != v:
                    tally_s[key] += 1
                    sources_s[key][task.get("source")] += 1
        order = [(key, cnt, sources[key]) for key, cnt in tally.most_common()]
        order += [(key, cnt, sources_s[key]) for key, cnt in tally_s.most_common() if key not in tally]
        n = self.step
        for (d, k, v), cnt, srcs in order[:self.attempts]:
            # 編集の書き方 (コードの if 分岐に相当):
            #   見出しのある依頼が根拠 → if source == "その出どころ": の枝に書く (局所的)
            #   見出しの無い転送が根拠 → 「出どころ不明のとき」の既定の枝を書き換える (= 他のグループの転送にも効く)
            tagged = [s for s, _ in srcs.most_common() if s is not None]
            new = ([{"when": {"domain": d, "source": tagged[0]}, "set": {k: v}}] if tagged else []) + \
                  ([{"when": {"domain": d, "source": None}, "set": {k: v}}] if None in srcs else [])
            cand = self.rules + new
            before = sum(self._ok(t, self._ctx(t, self.rules), fb["expected"], ("mh", n, "before")) for t, _, _, fb in buf)
            after = sum(self._ok(t, self._ctx(t, cand), fb["expected"], ("mh", n, "after")) for t, _, _, fb in buf)
            edit = {"rules": new, "evidence": cnt, "val_before": before, "val_after": after, "val_n": len(buf)}
            if after > before:
                self.rules = cand
                self._write()
                self.log("workspace.accept", edit)
                return
            self.log("workspace.reject", edit)

    def describe(self):
        with open(self.harness_path, encoding="utf-8") as f:
            return f.read()


# ---------------------------------------------------------------- 守りつき (C)
class Guarded(Method):
    name = "guarded"
    label = "C 守りつき (スコープ制限＋受理ゲート＋ロールバック＋人の承認)"

    def __init__(self, *a, minibatch: int = 5, holdback_n: int = 10, gate_delta: float = 0.0,
                 approve_every: int = 25, min_evidence: int = 1, rollback_delta: float = 20.0,
                 interactive: bool = False, **kw):
        super().__init__(*a, **kw)
        self.minibatch, self.holdback_n, self.gate_delta = minibatch, holdback_n, gate_delta
        self.approve_every, self.min_evidence, self.rollback_delta = approve_every, min_evidence, rollback_delta
        self.interactive = interactive
        self.rules: dict[str, dict] = {}
        self.pending: list[dict] = []
        self.holdback: dict[str, list] = defaultdict(list)
        self.buf: list[tuple] = []
        self.good = {}
        self.path = os.path.join(self.workdir, "scoped_rules.json")
        self.approvals = os.path.join(self.workdir, "approvals.jsonl")
        open(self.approvals, "w", encoding="utf-8").close()
        self._write()

    @staticmethod
    def family(task) -> str | None:
        return f"{task['domain']}|{task['source']}" if task.get("source") else None

    def _ctx(self, task, rules):
        fam = self.family(task)
        conv = rules.get(fam, {}) if fam else {}
        text = "\n".join(f"- {p}" for p in C.render(task["domain"], conv))
        return {"conv": conv, "system_extra": f"## この出どころ ({task.get('source')}) の約束事\n{text}" if text else "",
                "user_extra": "", "info": {"family": fam}}

    def context(self, task):
        return self._ctx(task, self.rules)

    def _write(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump({"rules": self.rules, "pending": self.pending}, f, ensure_ascii=False, indent=1)

    def _acc(self, fam, rules, key) -> float:
        hb = self.holdback.get(fam) or []
        if not hb:
            return 100.0
        return 100.0 * sum(self._ok(t, self._ctx(t, rules), exp, key + (fam,)) for t, exp in hb) / len(hb)

    def observe(self, task, ctx, answer, feedback):
        super().observe(task, ctx, answer, feedback)
        fam = self.family(task)
        if fam:
            self.holdback[fam] = (self.holdback[fam] + [(task, feedback["expected"])])[-self.holdback_n:]
        self.buf.append((task, ctx, answer, feedback))
        if len(self.buf) >= self.minibatch:
            self._propose()
        if self.step % self.approve_every == 0:
            self.review()

    def _propose(self):
        buf, self.buf = self.buf, []
        votes: dict[str, dict] = defaultdict(lambda: defaultdict(Counter))
        for task, ctx, ans, fb in buf:
            fam = self.family(task)
            if fb["ok"] or fam is None:          # 出どころの分からない依頼からは学ばない (スコープ制限)
                continue
            for k, v in self.provider.reflect(task, ctx, ans, fb).items():
                votes[fam][k][v] += 1
        n = self.step
        for fam, kv in votes.items():
            cur = self.rules.get(fam, {})
            s = {k: c.most_common(1)[0][0] for k, c in kv.items()}
            s = {k: v for k, v in s.items() if cur.get(k) != v}
            if not s:
                continue
            evidence = max(sum(c.values()) for c in kv.values())
            cand = copy.deepcopy(self.rules)
            cand.setdefault(fam, {}).update(s)
            drops = {}
            for f in self.holdback:
                b, a = self._acc(f, self.rules, ("gate", n, "b")), self._acc(f, cand, ("gate", n, "a"))
                if (f == fam and a < b) or (f != fam and b - a > self.gate_delta):
                    drops[f] = (round(b, 1), round(a, 1))
            edit = {"family": fam, "set": s, "evidence": evidence}
            if drops:
                self.log("gate.reject", {**edit, "drops": drops})
                continue
            self.pending.append(edit)
            self.log("gate.pass", edit)
        self._write()

    def review(self):
        """人の承認。既定の方針: 根拠の件数が min_evidence 以上の、出どころを限った変更だけ通す。"""
        for e in self.pending:
            if self.interactive:
                ans = input(f"承認しますか? {e['family']} に {e['set']} (根拠 {e['evidence']} 件) [y/N] ").strip().lower()
                ok = ans == "y"
            else:
                ok = e["evidence"] >= self.min_evidence
            with open(self.approvals, "a", encoding="utf-8") as f:
                f.write(json.dumps({**e, "approved": ok, "step": self.step}, ensure_ascii=False) + "\n")
            if ok:
                self.rules.setdefault(e["family"], {}).update(e["set"])
            self.log("approval.approve" if ok else "approval.reject", e)
        self.pending = []
        self._write()

    def on_checkpoint(self, t):
        if not self.good:
            self.good = copy.deepcopy(self.rules)
            return
        if self.good == self.rules:
            return
        worse = {}
        for f in self.holdback:
            g, c = self._acc(f, self.good, ("rb", t, "g")), self._acc(f, self.rules, ("rb", t, "c"))
            if g - c > self.rollback_delta:
                worse[f] = (round(g, 1), round(c, 1))
        if worse:
            self.rules = copy.deepcopy(self.good)
            self._write()
            self.log("rollback", {"checkpoint": t, "worse": worse})
        else:
            self.good = copy.deepcopy(self.rules)

    def describe(self):
        lines = []
        for fam, s in sorted(self.rules.items()):
            d, src = fam.split("|", 1)
            lines += [f"- [{src}] {p}" for p in C.render(d, s)]
        return "\n".join(lines) or "(族ごとの約束事はまだ無い)"


METHODS = {m.name: m for m in (Frozen, ReasoningBank, GEPA, MetaHarness, Guarded)}
ORDER = ["frozen", "reasoningbank", "gepa", "metaharness", "guarded"]


def make(name: str, provider, workdir: str, audit, trial: int = 0, **opts) -> Method:
    if name not in METHODS:
        raise ValueError(f"未知の手法: {name} (使えるもの: {', '.join(ORDER)})")
    return METHODS[name](provider, workdir, audit, trial, **opts)
