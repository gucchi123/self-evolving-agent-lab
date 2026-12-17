"""コンソール (8880・127.0.0.1 のみ・読み取り専用)。experiment/results/*.json を表と P–S 平面で見せる。"""
from __future__ import annotations

import html
import json
import os
from wsgiref.simple_server import WSGIRequestHandler, make_server

from . import net_guard, paths

PORT = 8880
MARK = {"frozen": ("凍結", "#888"), "reasoningbank": ("ReasoningBank", "#2a7"), "gepa": ("GEPA", "#d63"),
        "metaharness": ("Meta-Harness", "#36c"), "guarded": ("守りつき C", "#a3a")}


def _results():
    out = []
    if os.path.isdir(paths.RESULTS_DIR):
        for fn in sorted(os.listdir(paths.RESULTS_DIR)):
            if fn.endswith(".json"):
                try:
                    with open(os.path.join(paths.RESULTS_DIR, fn), encoding="utf-8") as f:
                        d = json.load(f)
                except (OSError, ValueError):
                    continue
                if isinstance(d, dict) and "table" in d:
                    out.append((fn, d))
    return out


def svg_plane(table: dict, w=420, h=300) -> str:
    pts = {m: (r["avg"]["P"], r["avg"]["S"]) for m, r in table.items()}
    xs, ys = [p[0] for p in pts.values()] + [0], [p[1] for p in pts.values()] + [0]
    x0, x1, y0, y1 = min(xs) - 5, max(xs) + 5, min(ys) - 5, max(ys) + 5
    X = lambda x: 40 + (x - x0) / (x1 - x0) * (w - 60)
    Y = lambda y: 20 + (y1 - y) / (y1 - y0) * (h - 50)
    s = [f'<svg width="{w}" height="{h}" xmlns="http://www.w3.org/2000/svg" font-size="12">',
         f'<line x1="{X(x0)}" y1="{Y(0)}" x2="{X(x1)}" y2="{Y(0)}" stroke="#ccc"/>',
         f'<line x1="{X(0)}" y1="{Y(y0)}" x2="{X(0)}" y2="{Y(y1)}" stroke="#ccc"/>',
         f'<text x="{w - 120}" y="{h - 8}">可塑性 P →</text><text x="4" y="14">↑ 安定性 S</text>']
    for m, (x, y) in pts.items():
        name, col = MARK.get(m, (m, "#000"))
        s.append(f'<circle cx="{X(x):.1f}" cy="{Y(y):.1f}" r="6" fill="{col}"/>'
                 f'<text x="{X(x) + 8:.1f}" y="{Y(y) + 4:.1f}">{html.escape(name)} ({x:+.1f}, {y:+.1f})</text>')
    s.append("</svg>")
    return "".join(s)


def page() -> str:
    parts = ["<!doctype html><meta charset='utf-8'><title>evolving-agent-mock</title>",
             "<style>body{font-family:sans-serif;margin:24px;max-width:960px}td,th{padding:4px 10px;border-bottom:1px solid #eee;text-align:right}"
             "td:first-child,th:first-child{text-align:left}</style>",
             "<h1>自己進化エージェントの安定性と可塑性 (ホオズキ技研・架空)</h1>",
             "<p>採点は隠した hold-out の正解表とコード。AI の自己申告は使わない。mock の数字は仕組みを見るためのもの。</p>"]
    res = _results()
    if not res:
        parts.append("<p>結果がまだありません。<code>python -m evo compare</code> または "
                     "<code>python -m experiment.harness smoke</code> を実行してください。</p>")
    for fn, d in res:
        parts.append(f"<h2>{html.escape(fn)} <small>(provider={html.escape(str(d.get('provider')))}・試行 {d.get('trials')})</small></h2>")
        parts.append("<table><tr><th>条件</th><th>Term.</th><th>Δ̄</th><th>P</th><th>S</th><th>I</th><th>F</th></tr>")
        for m, r in d["table"].items():
            a = r["avg"]
            parts.append(f"<tr><td>{html.escape(r['label'])}</td>" +
                         "".join(f"<td>{a[k]:+.1f}</td>" for k in ("Term", "Dbar", "P", "S", "I", "F")) + "</tr>")
        parts.append("</table>" + svg_plane(d["table"]))
    return "".join(parts)


def app(environ, start):
    if environ.get("REQUEST_METHOD", "GET") != "GET":
        start("405 Method Not Allowed", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"read only"]
    body = page().encode("utf-8")
    start("200 OK", [("Content-Type", "text/html; charset=utf-8"), ("Content-Length", str(len(body)))])
    return [body]


class _Quiet(WSGIRequestHandler):
    def log_message(self, *a):
        pass


def create_server(host="127.0.0.1", port=PORT):
    net_guard.assert_loopback(host)
    return make_server(host, port, app, handler_class=_Quiet)
