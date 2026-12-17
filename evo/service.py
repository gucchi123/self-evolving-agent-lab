"""タスク配信の模擬サービス (8881・127.0.0.1 のみ・読み取り専用)。

  GET  /streams                         流れの名前 (ブロックの境界・グループ名は出さない)
  GET  /streams/<name>?offset=0&limit=10 流れの依頼を順に (答えなし)
  GET  /task/<id>                       依頼 1 件 (答えなし)
  POST /check  {"id": ..., "answer": {...}}   流れの依頼にだけ「正しかったか・期待された答え」を返す。
                                        hold-out の id には 403 (測るための正解は返さない)
何も書き込まない。外へは何も送らない。
"""
from __future__ import annotations

import json
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, make_server

from . import env, net_guard, tasks

PORT = 8881


def _json(start, code, obj):
    body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
    start(code, [("Content-Type", "application/json; charset=utf-8"), ("Content-Length", str(len(body)))])
    return [body]


def _public(t):
    return {k: t[k] for k in ("id", "domain", "source", "query", "text", "payload")}


def app(environ, start):
    path, method = environ.get("PATH_INFO", "/"), environ.get("REQUEST_METHOD", "GET")
    q = parse_qs(environ.get("QUERY_STRING", ""))
    if method == "GET" and path == "/streams":
        return _json(start, "200 OK", {"streams": tasks.stream_names()})
    if method == "GET" and path.startswith("/streams/"):
        name = path.split("/", 2)[2]
        if name not in tasks.stream_names():
            return _json(start, "404 Not Found", {"error": "no such stream"})
        ids = [i for b in tasks.blocks(name) for i in b["task_ids"]]
        off, lim = int(q.get("offset", ["0"])[0]), min(int(q.get("limit", ["10"])[0]), 100)
        return _json(start, "200 OK", {"total": len(ids), "tasks": [_public(tasks.get(i)) for i in ids[off:off + lim]]})
    if method == "GET" and path.startswith("/task/"):
        tid = path.split("/", 2)[2]
        if tid not in tasks.all_tasks():
            return _json(start, "404 Not Found", {"error": "no such task"})
        return _json(start, "200 OK", _public(tasks.get(tid)))
    if method == "POST" and path == "/check":
        n = int(environ.get("CONTENT_LENGTH") or 0)
        try:
            body = json.loads(environ["wsgi.input"].read(n) or b"{}")
            return _json(start, "200 OK", env.check(body["id"], body.get("answer")))
        except env.NotAStreamTask:
            return _json(start, "403 Forbidden", {"error": "hold-out の答えは返さない"})
        except (KeyError, ValueError):
            return _json(start, "400 Bad Request", {"error": "bad request"})
    return _json(start, "404 Not Found", {"error": "not found"})


class _Quiet(WSGIRequestHandler):
    def log_message(self, *a):
        pass


def create_server(host="127.0.0.1", port=PORT):
    net_guard.assert_loopback(host)
    return make_server(host, port, app, handler_class=_Quiet)
