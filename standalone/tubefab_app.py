"""TubeFab standalone - auto cage from a scan, without Fusion.

    pythonw tubefab_app.py           (or the TubeFab shortcut)

Opens TubeFab in its own app window (Microsoft Edge / Chrome "app mode": no tabs, no address
bar, its own profile - your normal browser is not used).  If neither is installed it falls
back to the default browser.  The UI talks to a small server on this computer only
(127.0.0.1); nothing is sent over the internet.  Closing the window stops TubeFab.

Security: the server binds to loopback only, checks the Host header (stops DNS-rebinding
pages from reaching it) and requires a per-run random token on every API call (stops other
web pages in the same browser from driving it).
"""
import base64
import io
import json
import os
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
import zipfile
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs


def _base_dir():
    """Folder holding web/ and TubeFab/ (also inside a PyInstaller bundle)."""
    if getattr(sys, "frozen", False):
        return getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


BASE = _base_dir()
for cand in (os.path.join(BASE, "TubeFab"), os.path.join(BASE, "..", "TubeFab")):
    if os.path.isdir(os.path.join(cand, "tubefab_core")):
        sys.path.insert(0, os.path.abspath(cand))
        break

from tubefab_core import autocage_job as J          # noqa: E402
from tubefab_core import scanio                      # noqa: E402
from tubefab_core.version import __version__         # noqa: E402

WEB = os.path.join(BASE, "web")
MAX_UPLOAD = 1024 * 1024 * 1024          # 1 GB scan files
DISPLAY_POINTS = 80000
IDLE_EXIT_S = 90                         # no heartbeat from the page for this long -> quit


def docs_dir():
    home = os.path.expanduser("~")
    d = os.path.join(home, "Documents")
    return os.path.join(d if os.path.isdir(d) else home, "TubeFab")


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.pts = None              # scan points, mm
        self.raw_path = None
        self.info = None
        self.job = None              # {"id", "msgs", "done", "error", "result", "preview"}
        self.res = None              # last full CageResult
        self.res_preview = None
        self.lib = None
        self.last_beat = time.time()
        self.seen_beat = False
        self.last_export = None


S = State()
TOKEN = secrets.token_urlsafe(24)
ALLOWED_HOSTS = set()


def _lib():
    if S.lib is None:
        S.lib = J.load_lib()
    return S.lib


def _display_points(pts):
    """Thinned points, int16 offsets in mm from the bbox centre, base64 (compact for the page)."""
    sel = scanio.thin(pts, DISPLAY_POINTS)
    lo, hi = scanio.bbox(sel)
    c = [(lo[i] + hi[i]) / 2 for i in range(3)]
    buf = io.BytesIO()
    for p in sel:
        buf.write(struct.pack("<3h", *(max(-32767, min(32767, int(round(p[i] - c[i])))) for i in range(3))))
    return {"center": c, "n": len(sel), "data": base64.b64encode(buf.getvalue()).decode("ascii")}


def _auto_orient():
    up, fwd, notes = scanio.auto_orient(S.pts)
    return {"up": list(up), "forward": list(fwd), "notes": notes}


def _scan_payload():
    return {"info": S.info, "points": _display_points(S.pts), "orient": _auto_orient()}


def _frame(d):
    up, fwd = J.resolve_axes(d, S.pts)
    fi = J.frame_info(S.pts, up, fwd)
    return {"up": list(up), "forward": list(fwd), "length_mm": fi["f1"] - fi["f0"],
            "f0": fi["f0"], "side": list(fi["side"]), "s_mid": fi["s_mid"], "h0": fi["h0"], "h1": fi["h1"],
            "width_mm": fi["width"], "height_mm": fi["h1"] - fi["h0"]}


def _floor(d):
    p = d.get("point")
    if not (isinstance(p, list) and len(p) == 3):
        raise ValueError("pick a point on the floor")
    n, rms, count = scanio.fit_plane(S.pts, tuple(float(c) for c in p), float(d.get("radius") or 150.0),
                                     all_pts=S.pts)
    return {"up": list(n), "rms_mm": round(rms, 2), "points": count}


def _start_job(d, preview):
    if S.pts is None:
        raise ValueError("open a scan first")
    if S.job and not S.job["done"]:
        raise ValueError("a cage is already being generated")
    o = J.options(d, S.pts)
    if preview:
        o.structural = False
    job = {"id": secrets.token_hex(4), "msgs": [], "done": False, "error": None, "result": None,
           "preview": preview, "t0": time.time()}
    o.progress = lambda m: job["msgs"].append(m)
    S.job = job

    def work():
        try:
            lib = _lib()
            res = J.run(S.pts, o, lib)
            out = J.to_jsonable(res, lib)
            out["preview"] = preview
            out["seconds"] = round(time.time() - job["t0"], 1)
            if preview:
                S.res_preview = res
            else:
                S.res = res
            job["result"] = out
        except Exception as e:
            job["error"] = f"{type(e).__name__}: {e}"
            job["trace"] = traceback.format_exc()
        job["done"] = True
    threading.Thread(target=work, name="TubeFabJob", daemon=True).start()
    return {"id": job["id"]}


def _export(d):
    res = S.res or S.res_preview
    if res is None:
        raise ValueError("generate a cage first")
    name = "".join(ch for ch in (d.get("job_name") or "Auto cage") if ch.isalnum() or ch in " -_").strip() \
        or "Auto cage"
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    out = os.path.join(docs_dir(), f"{name.replace(' ', '_')}_{stamp}")
    files = J.export(res, _lib(), out, job_name=name, gcode=bool(d.get("gcode", True)), scan_info=S.info)
    S.last_export = out
    return {"folder": out, "files": sorted(os.path.relpath(p, out) for p in files.values()),
            "preview_only": res is not S.res}


def _zip_last():
    if not S.last_export:
        raise ValueError("export first")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _, names in os.walk(S.last_export):
            for n in names:
                p = os.path.join(root, n)
                z.write(p, os.path.relpath(p, S.last_export))
    return buf.getvalue(), os.path.basename(S.last_export) + ".zip"


def open_folder(path):
    if sys.platform.startswith("win"):
        os.startfile(path)                              # noqa: S606 (local folder we created)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


class Handler(BaseHTTPRequestHandler):
    server_version = "TubeFab"
    sys_version = ""

    def log_message(self, fmt, *args):         # quiet console
        pass

    # ---- helpers
    def _host_ok(self):
        return (self.headers.get("Host") or "") in ALLOWED_HOSTS

    def _send(self, code, body, ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode("utf-8")
        elif isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        if ctype.startswith("text/html"):
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                             "connect-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def _authed(self, qs=None):
        t = self.headers.get("X-TubeFab-Token") or (qs or {}).get("t", [None])[0]
        return t is not None and secrets.compare_digest(str(t), TOKEN)

    def _json_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 10 * 1024 * 1024:
            raise ValueError("request too large")
        return json.loads(self.rfile.read(n) or b"{}")

    # ---- routes
    def do_GET(self):
        if not self._host_ok():
            return self._err(403, "bad host")
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._static("index.html")
        if u.path.startswith("/static/"):
            return self._static(u.path[len("/static/"):])
        if not self._authed(qs):
            return self._err(401, "missing or bad token")
        try:
            if u.path == "/api/meta":
                return self._send(200, {"version": __version__, "purposes": J.purposes(), "levels": J.levels(),
                                        "axes": list(scanio.AXES), "units": list(scanio.MM_PER),
                                        "exts": list(scanio.EXTS), "export_dir": docs_dir(),
                                        "materials": ["Auto (per rulebook)", "DOM 1020", "4130 chromoly",
                                                      "E355", "Docol R8"]})
            if u.path == "/api/settings":
                return self._send(200, load_settings())
            if u.path == "/api/job":
                j = S.job
                if not j:
                    return self._send(200, {"none": True})
                return self._send(200, {"id": j["id"], "done": j["done"], "error": j["error"],
                                        "msgs": j["msgs"][-6:], "result": j["result"] if j["done"] else None,
                                        "elapsed": round(time.time() - j["t0"], 1)})
            if u.path == "/api/export.zip":
                data, name = _zip_last()
                return self._send(200, data, "application/zip",
                                  {"Content-Disposition": f'attachment; filename="{name}"'})
            return self._err(404, "not found")
        except Exception as e:
            return self._err(400, str(e))

    def do_POST(self):
        if not self._host_ok():
            return self._err(403, "bad host")
        u = urlparse(self.path)
        if not self._authed():
            return self._err(401, "missing or bad token")
        try:
            if u.path == "/api/settings":
                save_settings(self._json_body())
                return self._send(200, {"ok": True})
            if u.path == "/api/beat":
                S.last_beat, S.seen_beat = time.time(), True
                return self._send(200, {"ok": True})
            if u.path == "/api/scan":
                return self._upload()
            if u.path == "/api/units":
                d = self._json_body()
                if not S.raw_path:
                    raise ValueError("open a scan first")
                S.pts, S.info = J.load_scan(S.raw_path, d.get("unit") or "auto")
                S.res = S.res_preview = None
                return self._send(200, _scan_payload())
            if u.path == "/api/frame":
                if S.pts is None:
                    raise ValueError("open a scan first")
                return self._send(200, _frame(self._json_body()))
            if u.path == "/api/orient/auto":
                if S.pts is None:
                    raise ValueError("open a scan first")
                return self._send(200, _auto_orient())
            if u.path == "/api/orient/floor":
                if S.pts is None:
                    raise ValueError("open a scan first")
                return self._send(200, _floor(self._json_body()))
            if u.path == "/api/generate":
                d = self._json_body()
                return self._send(200, _start_job(d.get("options") or {}, bool(d.get("preview"))))
            if u.path == "/api/export":
                return self._send(200, _export(self._json_body()))
            if u.path == "/api/open_folder":
                if S.last_export:
                    open_folder(S.last_export)
                return self._send(200, {"ok": True})
            if u.path == "/api/quit":
                self._send(200, {"ok": True})
                threading.Thread(target=_shutdown, daemon=True).start()
                return None
            return self._err(404, "not found")
        except Exception as e:
            return self._err(400, str(e))

    def _upload(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_UPLOAD:
            raise ValueError("scan file is empty or larger than 1 GB")
        name = os.path.basename(self.headers.get("X-Filename") or "scan.stl")
        ext = os.path.splitext(name)[1].lower()
        if ext not in scanio.EXTS:
            raise ValueError(f"unsupported scan type '{ext}' - use {', '.join(scanio.EXTS)}")
        tmpdir = tempfile.mkdtemp(prefix="tubefab_")
        path = os.path.join(tmpdir, "scan" + ext)
        left = n
        with open(path, "wb") as f:
            while left:
                chunk = self.rfile.read(min(left, 1 << 20))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        if S.raw_path:
            shutil.rmtree(os.path.dirname(S.raw_path), ignore_errors=True)
        S.raw_path = path
        S.pts, S.info = J.load_scan(path, "auto")
        S.info["file"] = name
        S.res = S.res_preview = None
        return self._send(200, _scan_payload())

    def _static(self, rel):
        p = os.path.normpath(os.path.join(WEB, rel))
        if not p.startswith(os.path.normpath(WEB) + os.sep) or not os.path.isfile(p):
            return self._err(404, "not found")
        ctype = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                 ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml",
                 ".png": "image/png", ".ico": "image/x-icon"}.get(os.path.splitext(p)[1], "application/octet-stream")
        with open(p, "rb") as f:
            self._send(200, f.read(), ctype)


SETTINGS_KEYS = {"pack", "level", "weight", "wunit", "drv", "seats", "gap", "mat",
                 "stock", "job", "struct"}


def _settings_path():
    return os.path.join(data_dir(), "settings.json")


def load_settings():
    try:
        with open(_settings_path(), encoding="utf-8") as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if k in SETTINGS_KEYS} if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(d):
    if not isinstance(d, dict):
        raise ValueError("settings must be an object")
    clean = {k: v for k, v in d.items() if k in SETTINGS_KEYS and isinstance(v, (str, int, float, bool))
             and len(str(v)) < 200}
    os.makedirs(data_dir(), exist_ok=True)
    tmp = _settings_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=1)
    os.replace(tmp, _settings_path())


SERVER = {}


def _shutdown():
    time.sleep(0.3)
    srv = SERVER.get("srv")
    if srv:
        srv.shutdown()


def _idle_watch():
    while True:
        time.sleep(5)
        busy = S.job is not None and not S.job["done"]
        if S.seen_beat and not busy and time.time() - S.last_beat > IDLE_EXIT_S:
            _shutdown()
            return


def free_port(preferred=8765):
    for port in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", port))
            p = s.getsockname()[1]
            s.close()
            return p
        except OSError:
            s.close()
    raise RuntimeError("no free port")


def data_dir():
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        return os.path.join(base, "TubeFab")
    return os.path.join(os.path.expanduser("~"), ".tubefab")


def find_app_window_browser():
    """A Chromium browser that can show a plain app window (Edge ships with Windows 10/11)."""
    cands = []
    if sys.platform.startswith("win"):
        for env in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            base = os.environ.get(env)
            if base:
                cands += [os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe"),
                          os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")]
    elif sys.platform == "darwin":
        cands += ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                  "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    else:
        for n in ("microsoft-edge", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            w = shutil.which(n)
            if w:
                cands.append(w)
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def open_window(url):
    """Open the UI in an app window.  Returns the window process (or None)."""
    exe = find_app_window_browser()
    if not exe:
        webbrowser.open(url)
        return None
    profile = os.path.join(data_dir(), "window")
    os.makedirs(profile, exist_ok=True)
    # private mode: Edge would otherwise sign the window's profile into the Windows account and
    # offer to sync it.  Settings are kept by the server instead (settings.json).
    private = "--incognito" if "chrome" in os.path.basename(exe).lower() else "--inprivate"
    args = [exe, private, f"--app={url}", f"--user-data-dir={profile}", "--window-size=1480,940",
            "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--disable-sync",
            "--disable-features=Translate,msEdgeSidebarV2,msHubApps"]
    flags = 0x08000000 if sys.platform.startswith("win") else 0         # CREATE_NO_WINDOW
    return subprocess.Popen(args, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _window_watch(proc):
    """Stop when the app window closes.  If the window process hands off to an already
    running one and exits at once, fall back to the page heartbeat."""
    t0 = time.time()
    proc.wait()
    if time.time() - t0 > 4:
        _shutdown()


def _fatal(msg):
    """No console under pythonw: log the error and show a Windows message box."""
    try:
        os.makedirs(data_dir(), exist_ok=True)
        with open(os.path.join(data_dir(), "tubefab.log"), "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\n{msg}\n")
    except OSError:
        pass
    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, "TubeFab could not start:\n\n" + msg[-1500:], "TubeFab", 0x10)
            return
        except Exception:
            pass
    sys.stderr and print(msg, file=sys.stderr)


def main(argv=None):
    try:
        return _main(argv)
    except SystemExit:
        raise
    except Exception:
        _fatal(traceback.format_exc())
        return 1


def _main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="TubeFab standalone")
    ap.add_argument("--port", type=int, default=0, help="port (default: 8765 or any free one)")
    ap.add_argument("--no-browser", action="store_true", help="do not open a window (server only)")
    ap.add_argument("--browser", action="store_true", help="use the default browser instead of an app window")
    a = ap.parse_args(argv)
    port = a.port or free_port()
    ALLOWED_HOSTS.update({f"127.0.0.1:{port}", f"localhost:{port}"})
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    srv.daemon_threads = True
    SERVER["srv"] = srv
    url = f"http://127.0.0.1:{port}/?t={TOKEN}"
    print(f"TubeFab {__version__} standalone running at\n  {url}\n"
          "Close the TubeFab window (or press Quit) to stop.", flush=True)
    threading.Thread(target=_idle_watch, daemon=True).start()
    if not a.no_browser:
        if a.browser:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        else:
            proc = open_window(url)
            if proc is not None:
                threading.Thread(target=_window_watch, args=(proc,), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        if S.raw_path:
            shutil.rmtree(os.path.dirname(S.raw_path), ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
