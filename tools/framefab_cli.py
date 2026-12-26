"""FrameFab without Fusion: shop files from a saved project.

    python tools/framefab_cli.py job.framefab.json -o out
    python tools/framefab_cli.py --demo -o out
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "FrameFab"))
from framefab_core.frame import Frame, solve          # noqa: E402
from framefab_core.outputs import export_all          # noqa: E402
from framefab_core.sample import sample_frame         # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("project", nargs="?")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("-o", "--out", default="framefab_out")
    a = ap.parse_args(argv)
    if a.demo:
        fr = sample_frame()
    elif a.project:
        with open(a.project, encoding="utf-8") as f:
            fr = Frame.from_dict(json.load(f))
    else:
        ap.error("give a project file or --demo")
    sol = solve(fr)
    for i in sol.issues:
        print(i)
    for k, p in export_all(sol, a.out).items():
        print(f"{k:10s} {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
