"""Copy the engine modules every add-in shares from TubeFab into the others.

Edit them in TubeFab/tubefab_core only, then run this.  A test fails if a copy
is out of date.  Each add-in ships its own copy, so it installs on its own.
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
MODULES = ("vec", "units", "pdfwriter", "dxfwriter", "nesting", "report")
TARGETS = ("FrameFab/framefab_core/shared",)
NOTE = "# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.\n"


def main(check=False):
    stale = []
    for t in TARGETS:
        d = os.path.join(ROOT, t)
        for m in MODULES:
            with open(os.path.join(ROOT, "TubeFab", "tubefab_core", m + ".py"), encoding="utf-8") as f:
                want = NOTE + f.read()
            p = os.path.join(d, m + ".py")
            have = open(p, encoding="utf-8").read() if os.path.exists(p) else None
            if have != want:
                stale.append(os.path.relpath(p, ROOT))
                if not check:
                    with open(p, "w", encoding="utf-8") as f:
                        f.write(want)
    return stale


if __name__ == "__main__":
    s = main("--check" in sys.argv)
    print("\n".join(s) or "up to date")
    sys.exit(1 if s and "--check" in sys.argv else 0)
