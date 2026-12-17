"""呼び先: 本物のモデルは既定で作らない・agent-sdk はキーを空にしてログインで動く・記録と再生が一致する。
本物のモデルはここでは一度も呼ばない (偽の call_fn を使う)。"""
import hashlib
import os

import pytest

from evo import conventions as C
from evo import paths, providers, runner, tasks


def test_real_providers_refused_by_default():
    for name in ("agent-sdk", "anthropic"):
        with pytest.raises(RuntimeError):
            providers.get_provider(name)


def test_anthropic_needs_env_even_with_allow():
    old = os.environ.pop("EVO_ALLOW_ANTHROPIC", None)
    try:
        with pytest.raises(RuntimeError):
            providers.get_provider("anthropic", allow_model=True)
    finally:
        if old is not None:
            os.environ["EVO_ALLOW_ANTHROPIC"] = old


def test_agent_sdk_uses_login_and_opus_high():
    src = open(os.path.join(paths.KIT_ROOT, "evo", "providers.py"), encoding="utf-8").read()
    assert '"ANTHROPIC_API_KEY": ""' in src
    assert providers.DEFAULT_MODEL == "claude-opus-5-5" and providers.DEFAULT_EFFORT == "high"
    p = providers.get_provider("agent-sdk", allow_model=True)       # 作るだけ (呼ばない)
    assert p.is_model and p.model == "claude-opus-5-5"


def test_unknown_provider():
    with pytest.raises(ValueError):
        providers.get_provider("gpt")


def test_parse_json_takes_last_object():
    assert providers.parse_json('考え… {"a": 1} 最後は {"value": 5}') == {"value": 5}
    assert providers.parse_json("答えられません") is None


def test_prompts_carry_context_text():
    t = tasks.get(tasks.blocks("topic")[0]["task_ids"][0])
    ctx = {"conv": {}, "system_extra": "## 共有の戦略\n- X", "user_extra": "## 似た過去の経験\n- Y", "info": {}}
    s, u = providers.solve_prompt(t, ctx)
    assert "共有の戦略" in s and "似た過去の経験" in u and t["text"] in u and "ホオズキ技研" in s
    s2, u2 = providers.reflect_prompt(t, ctx, {"value": 1}, {"ok": False, "expected": {"value": 2}})
    assert "tax_excl" in u2 and "期待された答え" in u2


def _fake(system, user):
    """偽のモデル (決定的): プロンプトのハッシュで答えを変える。"""
    h = int(hashlib.sha256((system + user).encode()).hexdigest()[:4], 16)
    if "振り返り" in system:
        return '{"set": {"basis": "tax_excl", "period": "fiscal_april", "bogus": "x"}, "lesson": "…"}'
    return '{"value": %d}' % (h % 3)


def test_reflection_output_is_limited_to_vocabulary():
    p = providers.TextModelProvider(_fake, "fake")
    t = tasks.get(tasks.blocks("topic")[0]["task_ids"][0])
    assert p.reflect(t, providers.empty_ctx(), {"value": 0}, {"ok": False, "expected": {"value": 1}}) == \
        {"basis": "tax_excl", "period": "fiscal_april"}


def test_record_then_replay_reproduces_run(tmp_path):
    rec = str(tmp_path / "calls.jsonl")
    kw = dict(limit=5, holdout_n=2, sub=5, only=["T1", "T2"])
    a = runner.run("gepa", "topic", providers.TextModelProvider(_fake, "fake", record=rec), **kw)
    rp = providers.get_provider("replay", replay_from=rec, replay_strict=True)
    b = runner.run("gepa", "topic", rp, **kw)
    assert a["A"] == b["A"] and a["metrics"] == b["metrics"] and rp.misses == 0 and rp.hits > 0


def test_replay_falls_back_to_mock_when_missing(tmp_path):
    rp = providers.get_provider("replay", replay_from=str(tmp_path / "none.jsonl"), eps=0.0)
    t = tasks.get(tasks.blocks("topic")[0]["task_ids"][0])
    ans = rp.solve(t, providers.empty_ctx())
    assert rp.misses == 1 and C.same(ans, C.solve(t["domain"], t["payload"], C.apply(t["domain"], {})))
    strict = providers.get_provider("replay", replay_from=str(tmp_path / "none.jsonl"), replay_strict=True)
    with pytest.raises(LookupError):
        strict.solve(t, providers.empty_ctx())


def test_replay_serves_repeated_prompt_in_recorded_order(tmp_path):
    """本物のモデルは同じプロンプトに違う答えを返すことがある。再生は記録した順に返す (2026-11-13)。"""
    import json
    rec = tmp_path / "calls.jsonl"
    t = tasks.get(tasks.blocks("topic")[0]["task_ids"][0])
    s, u = providers.solve_prompt(t, providers.empty_ctx())
    k = providers.call_key(s, u)
    rec.write_text("".join(json.dumps({"key": k, "kind": "solve", "text": '{"value": %d}' % v}) + "\n" for v in (1, 2)),
                   encoding="utf-8")
    rp = providers.get_provider("replay", replay_from=str(rec), replay_strict=True)
    got = [rp.solve(t, providers.empty_ctx())["value"] for _ in range(3)]
    assert got == [1, 2, 2] and rp.overruns == 1 and rp.misses == 0
