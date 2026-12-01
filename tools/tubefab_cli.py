"""Standalone TubeFab (no Fusion needed).

    python tools/tubefab_cli.py project.tubefab.json  -o out_folder
    python tools/tubefab_cli.py --demo -o out_folder      # sample frame
    python tools/tubefab_cli.py autocage scan.stl --purpose fd-pro-2026 --weight 2800 -o out
    python tools/tubefab_cli.py autocage --list            # purposes / rulebooks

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


def autocage_main(argv):
    from tubefab_core import autocage_job as J
    ap = argparse.ArgumentParser(prog="tubefab_cli.py autocage",
                                 description="Generate, size and check a cage that fits a scan, then "
                                             "write the shop files (no Fusion needed).")
    ap.add_argument("scan", nargs="?", help="scan file: " + ", ".join(J.scanio.EXTS))
    ap.add_argument("-o", "--out", default="tubefab_autocage")
    ap.add_argument("--list", action="store_true", help="list purposes (rulebooks) and exit")
    ap.add_argument("--purpose", default="fia-253-8-2020", help="rulebook id (see --list)")
    ap.add_argument("--level", default="cage", choices=J.levels())
    ap.add_argument("--weight", type=float, help="vehicle weight (needed by most rulebooks)")
    ap.add_argument("--kg", action="store_true", help="weight is in kg (default lb)")
    ap.add_argument("--units", default="auto", choices=["auto", "mm", "cm", "m", "in"],
                    help="scan units (default: guessed from the size)")
    ap.add_argument("--up", default="+Z", choices=["auto"] + list(J.scanio.AXES),
                    help="up axis of the scan, or 'auto' to level it to the floor and guess the front")
    ap.add_argument("--forward", default="auto", choices=["auto"] + list(J.scanio.AXES))
    ap.add_argument("--driver", default="left", choices=["left", "right"])
    ap.add_argument("--station", type=float, help="main hoop station, mm forward of the scan's rear "
                                                  "(default: estimated)")
    ap.add_argument("--main-point", type=float, nargs=3, metavar=("X", "Y", "Z"),
                    help="a point at the B-pillar (scan units after conversion = mm)")
    ap.add_argument("--helmet", type=float, nargs=3, metavar=("X", "Y", "Z"), help="seated helmet centre, mm")
    ap.add_argument("--gap", type=float, default=12.7, help="air gap to the scan, mm (default 12.7)")
    ap.add_argument("--seats", type=int, default=1)
    ap.add_argument("--stock", default="in", choices=["in", "mm"])
    ap.add_argument("--no-structure", action="store_true", help="skip the load-case pushover sizing")
    ap.add_argument("--no-gcode", action="store_true")
    ap.add_argument("--dies", help="die library JSON (default: the shared TubeFab library)")
    a = ap.parse_args(argv)
    if a.list:
        for p in J.purposes():
            print(f"{p['id']:22s} {p['label']}  ({p['confidence']})")
        return 0
    if not a.scan:
        ap.error("give a scan file")
    print(f"Reading {a.scan} ...", flush=True)
    pts, info = J.load_scan(a.scan, a.units)
    sx, sy, sz = info["size_mm"]
    print(f"  {info['points']:,} points, units {info['unit']} (guess {info['unit_guess']}), "
          f"size {sx:.0f} x {sy:.0f} x {sz:.0f} mm", flush=True)
    d = {"pack": a.purpose, "level": a.level, "weight": a.weight, "weight_unit": "kg" if a.kg else "lb",
         "gap_mm": a.gap, "up": a.up, "forward": a.forward, "driver_side": a.driver,
         "station_mm": a.station, "main_point": a.main_point, "helmet": a.helmet, "seats": a.seats,
         "stock": a.stock, "structural": not a.no_structure}
    o = J.options(d, pts)
    o.progress = lambda m: print("  " + m, flush=True)
    lib = J.load_lib(a.dies)
    res = J.run(pts, o, lib)
    print(res.summary())
    files = J.export(res, lib, a.out, gcode=not a.no_gcode, scan_info=info)
    print(f"\nWrote {len(files)} files to {os.path.abspath(a.out)}")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["autocage"]:
        return autocage_main(argv[1:])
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
