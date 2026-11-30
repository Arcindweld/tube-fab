# PyInstaller spec for the TubeFab standalone app.
#   pyinstaller --noconfirm standalone/tubefab_app.spec     (run from the repo root)
# Output: dist/TubeFab/ (Windows/Linux folder app), dist/TubeFab.app (macOS).
# One-folder build: starts fast and trips fewer antivirus heuristics than one-file.
import os
import sys
from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
sys.path.insert(0, os.path.join(ROOT, "TubeFab"))
from tubefab_core.version import __version__          # noqa: E402

a = Analysis(
    [os.path.join(ROOT, "standalone", "tubefab_app.py")],
    pathex=[os.path.join(ROOT, "TubeFab")],
    datas=[(os.path.join(ROOT, "standalone", "web"), "web")],
    hiddenimports=collect_submodules("tubefab_core"),
    excludes=["tkinter", "unittest", "pydoc", "adsk", "PIL", "numpy"],
    noarchive=False,
)
pyz = PYZ(a.pure)
icon = os.path.join(ROOT, "standalone", "web", "icon.ico" if sys.platform.startswith("win") else "icon.png")
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="TubeFab",
    console=sys.platform.startswith("win") or sys.platform.startswith("linux"),   # status window
    icon=icon if sys.platform != "linux" else None,
    version=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name="TubeFab")
if sys.platform == "darwin":
    app = BUNDLE(
        coll,
        name="TubeFab.app",
        icon=icon,
        bundle_identifier="com.arcindustrieswelding.tubefab",
        info_plist={"CFBundleShortVersionString": __version__, "CFBundleVersion": __version__,
                    "NSHighResolutionCapable": True, "LSMinimumSystemVersion": "11.0"},
    )
