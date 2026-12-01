"""Standalone app server: loopback-only security (token, Host header, static path) and the
scan -> preview -> export round trip over HTTP."""
import http.client
import json
import os
import sys
import threading
import time

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "standalone"))
sys.path.insert(0, HERE)


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    import tubefab_app as A
    os.environ["APPDATA"] = str(tmp_path_factory.mktemp("appdata"))      # own die library
    home = tmp_path_factory.mktemp("home")
    A.docs_dir = lambda: str(home / "TubeFab")
    port = A.free_port(0)
    A.ALLOWED_HOSTS.update({f"127.0.0.1:{port}"})
    from http.server import ThreadingHTTPServer
    srv = ThreadingHTTPServer(("127.0.0.1", port), A.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield A, port
    srv.shutdown()


def req(port, method, path, body=None, token=None, host=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    h = {"Host": host or f"127.0.0.1:{port}"}
    if token:
        h["X-TubeFab-Token"] = token
    h.update(headers or {})
    c.request(method, path, body=body, headers=h)
    r = c.getresponse()
    data = r.read()
    return r.status, data


def test_security(app):
    A, port = app
    assert req(port, "GET", "/")[0] == 200
    assert req(port, "GET", "/api/meta")[0] == 401
    assert req(port, "GET", "/api/meta", token="wrong")[0] == 401
    assert req(port, "GET", "/api/meta", token=A.TOKEN, host="attacker.example:80")[0] == 403
    assert req(port, "GET", "/static/../tubefab_app.py")[0] == 404
    assert req(port, "POST", "/api/quit", b"{}")[0] == 401
    s, d = req(port, "GET", "/api/meta", token=A.TOKEN)
    assert s == 200 and json.loads(d)["purposes"]


def test_round_trip(app):
    A, port = app
    from synthetic_cabin import cabin_points
    from tubefab_core import scanio
    pts = cabin_points(25.0)
    body = "".join(f"{x} {y} {z}\n" for x, y, z in pts).encode()
    s, d = req(port, "POST", "/api/scan", body, A.TOKEN, headers={"X-Filename": "cab.xyz"})
    assert s == 200, d
    scan = json.loads(d)
    assert scan["info"]["unit"] == "mm"
    o = scan["orient"]
    assert max(abs(a - b) for a, b in zip(o["up"], (0, 0, 1))) < 0.01
    assert max(abs(a - b) for a, b in zip(o["forward"], (0, 1, 0))) < 0.01
    s, d = req(port, "POST", "/api/orient/floor", json.dumps({"point": [-300, 400, 0]}).encode(), A.TOKEN)
    assert s == 200 and json.loads(d)["up"][2] > 0.999
    s, d = req(port, "POST", "/api/frame", json.dumps({"up": o["up"], "forward": o["forward"]}).encode(), A.TOKEN)
    assert s == 200 and abs(json.loads(d)["length_mm"] - 3000) < 50
    s, d = req(port, "POST", "/api/generate", json.dumps(
        {"options": {"pack": "scca-tt-2026-bar", "level": "rollbar", "weight": 2800, "station_mm": 750},
         "preview": True}).encode(), A.TOKEN)
    assert s == 200, d
    for _ in range(120):
        s, d = req(port, "GET", "/api/job", token=A.TOKEN)
        j = json.loads(d)
        if j["done"]:
            break
        time.sleep(0.5)
    assert j["done"] and not j["error"], j
    assert j["result"]["tubes"]
    s, d = req(port, "POST", "/api/export", json.dumps({"job_name": "T", "gcode": False}).encode(), A.TOKEN)
    assert s == 200, d
    e = json.loads(d)
    assert any(f.endswith("_shop_packet.pdf") for f in e["files"])
    s, d = req(port, "GET", "/api/export.zip", token=A.TOKEN)
    assert s == 200 and d[:2] == b"PK"
    s, d = req(port, "POST", "/api/scan", b"x", A.TOKEN, headers={"X-Filename": "evil.exe"})
    assert s == 400


def test_settings_round_trip(app, tmp_path, monkeypatch):
    A, port = app
    monkeypatch.setattr(A, "data_dir", lambda: str(tmp_path))
    body = json.dumps({"pack": "nhra-2026-cage", "weight": "3100", "struct": False, "evil": "x" * 10}).encode()
    assert req(port, "POST", "/api/settings", body, A.TOKEN)[0] == 200
    s, d = req(port, "GET", "/api/settings", token=A.TOKEN)
    got = json.loads(d)
    assert got == {"pack": "nhra-2026-cage", "weight": "3100", "struct": False}
