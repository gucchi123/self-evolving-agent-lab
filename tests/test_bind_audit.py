"""127.0.0.1 だけに bind する・ポート 8880/8881・監査ログのハッシュの鎖。"""
import json

import pytest

from evo import cli, console, net_guard, providers, runner, service
from evo.audit import AuditChain


def test_loopback_accepted_and_others_rejected():
    for h in ("127.0.0.1", "::1", "localhost"):
        assert net_guard.assert_loopback(h) == h
    for h in ("0.0.0.0", "10.0.0.5", "192.168.1.2", ""):
        with pytest.raises(SystemExit):
            net_guard.assert_loopback(h)


def test_servers_refuse_non_loopback():
    for mod in (console, service):
        with pytest.raises(SystemExit):
            mod.create_server("0.0.0.0", 0)


def test_servers_bind_loopback_and_ports():
    assert console.PORT == 8880 and service.PORT == 8881
    for mod in (console, service):
        srv = mod.create_server("127.0.0.1", 0)
        try:
            assert srv.server_address[0] == "127.0.0.1"
        finally:
            srv.server_close()


def test_console_page_renders():
    html = console.page()
    assert "ホオズキ技研" in html and "<h1>" in html


def test_console_is_read_only():
    out = {}
    body = b"".join(console.app({"REQUEST_METHOD": "POST", "PATH_INFO": "/"}, lambda s, h: out.update(s=s)))
    assert out["s"].startswith("405") and body


def test_audit_chain_detects_tampering():
    ch = AuditChain()
    for i in range(3):
        ch.append("gepa", "strategy.rewrite", {"i": i}, ts=i)
    assert ch.verify()
    ch.entries[1]["data"]["i"] = 99
    assert not ch.verify()


def test_run_audit_saved_and_verified(tmp_path):
    r = runner.run("metaharness", "topic", providers.MockProvider(0), limit=10, holdout_n=4, sub=5,
                   workdir=str(tmp_path / "w"))
    assert r["audit_ok"] and r["audit_entries"] > 0
    p = cli.save_audit(r)
    assert cli.main(["verify-audit", p]) == 0
    lines = open(p, encoding="utf-8").read().splitlines()
    e = json.loads(lines[0])
    e["data"]["val_after"] = 999
    lines[0] = json.dumps(e, ensure_ascii=False)
    open(p, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    assert cli.main(["verify-audit", p]) == 1
