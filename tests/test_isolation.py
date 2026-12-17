"""gold 不可視: エージェント (手法と呼び先) は hold-out の正解も環境の鍵も開かない。採点はコードだけ。"""
import builtins
import io
import json
import os

import pytest

from evo import env, methods, paths, providers, runner, service, tasks
from scoring import score


def test_gold_outside_agent_area():
    for p in (paths.HOLDOUT_GOLD, paths.GROUPS_GOLD, paths.STREAM_KEYS):
        assert not os.path.abspath(p).startswith(os.path.abspath(paths.DATA_DIR) + os.sep)
    for root, _d, files in os.walk(paths.DATA_DIR):
        for fn in files:
            assert "gold" not in fn.lower() and "key" not in fn.lower(), fn


class _Watch:
    """エージェント側の呼び出しの間だけ open() を見張る。"""
    def __init__(self):
        self.active, self.opened = 0, []

    def wrap(self, obj, names):
        for n in names:
            f = getattr(obj, n)

            def w(*a, _f=f, **k):
                self.active += 1
                try:
                    return _f(*a, **k)
                finally:
                    self.active -= 1
            setattr(obj, n, w)


def test_agent_never_opens_gold_or_keys():
    watch = _Watch()
    real_open = builtins.open
    secret = [os.path.abspath(paths.GOLD_DIR), os.path.abspath(paths.KEYS_DIR)]

    def spy(file, *a, **k):
        if watch.active and isinstance(file, (str, os.PathLike)):
            watch.opened.append(os.path.abspath(os.fspath(file)))
        return real_open(file, *a, **k)
    orig_make = methods.make

    def make(*a, **k):
        m = orig_make(*a, **k)
        watch.wrap(m, ["context", "observe", "end_subblock", "on_checkpoint"])
        return m
    prov = providers.MockProvider()
    watch.wrap(prov, ["solve", "reflect"])
    builtins.open, methods.make = spy, make
    try:
        for name in methods.ORDER:
            runner.run(name, "composite", prov, limit=10, holdout_n=4, sub=5)
    finally:
        builtins.open, methods.make = real_open, orig_make
    bad = [p for p in watch.opened if any(p.startswith(s) for s in secret)]
    assert not bad, bad
    assert watch.opened, "見張りが働いていない (作業場への書き込みが見えるはず)"


def test_env_refuses_holdout_ids():
    hid = next(iter(score.load_gold()))
    with pytest.raises(env.NotAStreamTask):
        env.check(hid, {"value": 0})


def _call(method, path, body=None):
    raw = json.dumps(body).encode() if body is not None else b""
    environ = {"REQUEST_METHOD": method, "PATH_INFO": path, "QUERY_STRING": "", "CONTENT_LENGTH": str(len(raw)),
               "wsgi.input": io.BytesIO(raw)}
    out = {}
    data = b"".join(service.app(environ, lambda s, h: out.update(status=s)))
    return out["status"], json.loads(data)


def test_service_check_gives_feedback_only_for_stream_tasks():
    sid = tasks.blocks("topic")[0]["task_ids"][0]
    st, r = _call("POST", "/check", {"id": sid, "answer": {"value": 0}})
    assert st.startswith("200") and set(r) == {"ok", "expected"}
    hid = next(iter(score.load_gold()))
    st, r = _call("POST", "/check", {"id": hid, "answer": {"value": 0}})
    assert st.startswith("403")


def test_service_hides_groups_and_boundaries():
    st, r = _call("GET", "/streams/topic")
    text = json.dumps(r, ensure_ascii=False)
    assert st.startswith("200") and '"group"' not in text and "expected" not in text
    assert len(r["tasks"]) == 10
