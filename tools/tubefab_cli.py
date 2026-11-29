"""Standalone TubeFab (no Fusion needed).

    python tools/tubefab_cli.py project.tubefab.json  -o out_folder
    python tools/tubefab_cli.py --demo -o out_folder      # sample frame

Reads a project JSON (written by the Fusion add-in's export, or by hand) and
writes the shop packet, 1:1 wraps, DXFs and rotary G-code.
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "TubeFab"))

from tubefab_core.project import Project, solve          # noqa: E402
from tubefab_core.exporter import export_all              # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("project", nargs="?", help="project .tubefab.json")
    ap.add_argument("-o", "--out", default="tubefab_out")
    ap.add_argument("--demo", action="store_true", help="use the built-in sample frame")
    ap.add_argument("--tabs", action="store_true", help="add tab-and-slot joinery")
    ap.add_argument("--no-gcode", action="store_true")
    a = ap.parse_args(argv)
    if a.demo:
        sys.path.insert(0, os.path.join(HERE, "..", "tests"))
        from sample_frame import sample_project
        proj = sample_project()
    elif a.project:
        with open(a.project, encoding="utf-8") as f:
            proj = Project.from_json(f.read())
    else:
        ap.error("give a project file or --demo")
    if a.tabs:
        proj.settings.tabs = True
    sol = solve(proj)
    files = export_all(sol, a.out, write_gcode=not a.no_gcode)
    for i in sol.issues:
        print(i)
    for k, v in files.items():
        print(f"{k:14s} {v}")


if __name__ == "__main__":
    main()
