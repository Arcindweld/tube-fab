"""Build the TubeFab release downloads into dist/.

    python tools/build_release.py              # add-in zip + standalone source zip
    python tools/build_release.py --app-dir dist/TubeFab --platform Windows
                                               # also zip a PyInstaller build

Outputs (VERSION from tubefab_core/version.py, checked against TubeFab.manifest):
  dist/TubeFab-VERSION-Fusion-AddIn.zip         TubeFab/ + Windows and Mac install scripts
  dist/TubeFab-VERSION-Standalone-Python.zip    run with any Python 3.9+ (no packages needed)
  dist/TubeFab-VERSION-Standalone-PLATFORM.zip  the packaged app (when --app-dir is given)
  dist/SHA256SUMS.txt                           checksums of everything above
"""
import argparse
import hashlib
import json
import os
import sys
import zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "TubeFab"))
from tubefab_core.version import __version__ as VERSION        # noqa: E402

SKIP_DIRS = {"__pycache__", ".pytest_cache", ".git"}
SKIP_EXT = {".pyc", ".pyo"}


def _walk(src):
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for f in sorted(files):
            if os.path.splitext(f)[1] not in SKIP_EXT:
                yield os.path.join(root, f)


def _add_tree(z, src, arc_root):
    for p in _walk(src):
        _add(z, p, os.path.join(arc_root, os.path.relpath(p, src)))


def _add(z, path, arc, executable=False):
    info = zipfile.ZipInfo.from_file(path, arc.replace(os.sep, "/"))
    info.compress_type = zipfile.ZIP_DEFLATED
    mode = 0o755 if executable or os.access(path, os.X_OK) else 0o644
    info.external_attr = (0o100000 | mode) << 16           # keeps .command / binaries executable
    with open(path, "rb") as f:
        z.writestr(info, f.read())


def _text(z, arc, text, executable=False):
    info = zipfile.ZipInfo(arc)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = (0o100000 | (0o755 if executable else 0o644)) << 16
    z.writestr(info, text)


def check_version():
    with open(os.path.join(ROOT, "TubeFab", "TubeFab.manifest"), encoding="utf-8") as f:
        mv = json.load(f)["version"]
    if mv != VERSION:
        raise SystemExit(f"version mismatch: tubefab_core/version.py {VERSION} vs TubeFab.manifest {mv}")


def readme_addin():
    return f"""TubeFab {VERSION} - Fusion add-in
==================================

INSTALL
  Windows: double-click  "Install TubeFab for Fusion.cmd"
  Mac:     double-click  "Install TubeFab for Fusion.command"
           (if macOS blocks it: right-click > Open > Open)

  Then start (or restart) Fusion.  TubeFab loads by itself: look for the TUBEFAB panel on the
  Design > Solid tab.  Start with TUBEFAB > Auto Cage from Scan.

  No admin rights are needed; it installs for your user only.  To remove it, run
  "Uninstall TubeFab".  Your die library (Windows %APPDATA%\\TubeFab, Mac ~/TubeFab) is kept.

MANUAL INSTALL
  Copy the TubeFab folder into Fusion's add-ins folder:
    Windows: %APPDATA%\\Autodesk\\Autodesk Fusion 360\\API\\AddIns\\TubeFab
    Mac:     ~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/AddIns/TubeFab
  then Utilities > Add-Ins > Scripts and Add-Ins > TubeFab > Run.

Everything runs on your computer.  No internet connection or account is needed.

LIMITS
  The structural check is a screening and sizing tool, not an approved homologation calculation
  or a crash simulation.  The rulebook check measures the model against the rulebook numbers;
  the scrutineer / technical inspector has the final word.  Build to the current rulebook.
"""


def readme_python():
    return f"""TubeFab {VERSION} - standalone (Python)
=======================================

Runs the TubeFab auto-cage app without Fusion, on any computer with Python 3.9 or newer
(python.org).  No extra packages are needed.

START
  Windows: double-click  run_tubefab.cmd
  Mac:     double-click  run_tubefab.command   (right-click > Open the first time)
  Linux:   ./run_tubefab.sh

  Your browser opens the app.  Open a scan (STL, OBJ, PLY, XYZ, PTS, CSV), choose what the car
  is for, slide the main hoop to the B-pillar and press Generate cage.  Export writes the shop
  packet, 1:1 wraps, DXF, G-code, the rulebook report, a tube STL and a .tubefab.json you can open
  in Fusion with TubeFab > Import Project.

COMMAND LINE (no browser)
  python tools/tubefab_cli.py autocage scan.stl --purpose fd-pro-2026 --weight 2800 -o out
  python tools/tubefab_cli.py autocage --list
"""


def build_addin(dist):
    p = os.path.join(dist, f"TubeFab-{VERSION}-Fusion-AddIn.zip")
    with zipfile.ZipFile(p, "w") as z:
        top = f"TubeFab-{VERSION}-Fusion-AddIn/"
        _add_tree(z, os.path.join(ROOT, "TubeFab"), top + "TubeFab")
        w = os.path.join(ROOT, "installer", "windows")
        m = os.path.join(ROOT, "installer", "mac")
        for name in ("Install TubeFab for Fusion.cmd", "Uninstall TubeFab.cmd", "install.ps1"):
            _add(z, os.path.join(w, name), top + name)
        for name in ("Install TubeFab for Fusion.command", "Uninstall TubeFab.command"):
            _add(z, os.path.join(m, name), top + name, executable=True)
        _text(z, top + "README.txt", readme_addin())
        _license(z, top)
    return p


def build_python(dist):
    p = os.path.join(dist, f"TubeFab-{VERSION}-Standalone-Python.zip")
    with zipfile.ZipFile(p, "w") as z:
        top = f"TubeFab-{VERSION}-Standalone-Python/"
        _add_tree(z, os.path.join(ROOT, "TubeFab", "tubefab_core"), top + "TubeFab/tubefab_core")
        _add_tree(z, os.path.join(ROOT, "standalone", "web"), top + "web")
        _add(z, os.path.join(ROOT, "standalone", "tubefab_app.py"), top + "tubefab_app.py")
        _add(z, os.path.join(ROOT, "tools", "tubefab_cli.py"), top + "tools/tubefab_cli.py")
        _text(z, top + "run_tubefab.cmd",
              "@echo off\r\ncd /d \"%~dp0\"\r\nwhere py >nul 2>nul && (py -3 tubefab_app.py) || "
              "(python tubefab_app.py)\r\nif errorlevel 1 pause\r\n")
        _text(z, top + "run_tubefab.command",
              "#!/bin/bash\ncd \"$(dirname \"$0\")\"\nexec python3 tubefab_app.py\n", executable=True)
        _text(z, top + "run_tubefab.sh",
              "#!/bin/sh\ncd \"$(dirname \"$0\")\"\nexec python3 tubefab_app.py \"$@\"\n", executable=True)
        _text(z, top + "README.txt", readme_python())
        _license(z, top)
    return p


def build_app(dist, app_dir, platform):
    p = os.path.join(dist, f"TubeFab-{VERSION}-Standalone-{platform}.zip")
    with zipfile.ZipFile(p, "w") as z:
        name = os.path.basename(os.path.normpath(app_dir))
        _add_tree(z, app_dir, name)
        _license(z, "")
    return p


def _license(z, top):
    lic = os.path.join(ROOT, "LICENSE")
    if os.path.exists(lic):
        _add(z, lic, top + "LICENSE.txt")


def sums(dist, paths):
    out = os.path.join(dist, "SHA256SUMS.txt")
    lines = []
    for p in sorted(paths):
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        lines.append(f"{h.hexdigest()}  {os.path.basename(p)}")
    with open(out, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--dist", default=os.path.join(ROOT, "dist"))
    ap.add_argument("--app-dir", help="PyInstaller output to zip (dist/TubeFab or dist/TubeFab.app)")
    ap.add_argument("--platform", help="label for the app zip: Windows, macOS, Linux")
    ap.add_argument("--only-app", action="store_true", help="only zip --app-dir")
    a = ap.parse_args()
    check_version()
    os.makedirs(a.dist, exist_ok=True)
    made = []
    if not a.only_app:
        made += [build_addin(a.dist), build_python(a.dist)]
    if a.app_dir:
        made.append(build_app(a.dist, a.app_dir, a.platform or sys.platform))
    sums(a.dist, made)
    for p in made:
        print(f"{os.path.getsize(p) / 1e6:7.2f} MB  {p}")
    print("VERSION", VERSION)


if __name__ == "__main__":
    main()
