"""Fusion commands: Import Bend Data (XYZ / LRA / YBC) and Weld Estimate."""
import os

import adsk.core

from . import fusion_io as F
from .commands import _dropdown, _hook, _len, _mm, _report, _sel, load_lib, ui
from ..tubefab_core import benddata as BD
from ..tubefab_core import weldest as W
from ..tubefab_core.dies import MATERIAL_DENSITY_G_CC
from ..tubefab_core.project import solve
from ..tubefab_core.tube import Tube, TubeGeometry

KINDS = {"From the header row": "auto", "XYZ corner points": "xyz", "LRA (length, rotation, angle)": "lra",
         "YBC": "ybc"}


def bends_created(args):
    inp = args.command.commandInputs
    lib = load_lib()
    inp.addTextBoxCommandInput("text", "Rows (blank = pick a file)", "", 8, False)
    _dropdown(inp, "kind", "Type", list(KINDS), "From the header row")
    _dropdown(inp, "units", "Units (if the header doesn't say)", ["in", "mm"], F.load_settings().units)
    names = [d.name for d in lib.dies.values()]
    default = lib.dies[lib.default_id].name if lib.default_id in lib.dies else names[0]
    d0 = next(d for d in lib.dies.values() if d.name == default)
    _dropdown(inp, "die", "Die", names, default)
    _len(inp, "wall", "Wall", d0.wall_mm or 3.05)
    _dropdown(inp, "mat", "Material", list(MATERIAL_DENSITY_G_CC), d0.material)
    inp.addBoolValueInput("flip", "Reverse the rotation direction", True, "", False)
    inp.addTextBoxCommandInput("help", "", "LRA: L is the straight before each bend, A the finished angle, and "
                               "the last row is the final straight. LRA tubes start at the origin along X. "
                               "Leave a blank line between tubes.", 4, True)

    def changed(a):
        if a.input.id == "die":
            d = next(x for x in load_lib().dies.values() if x.name == _sel(inp, "die"))
            if d.wall_mm:
                inp.itemById("wall").value = d.wall_mm / 10.0

    def execute(a):
        lib2 = load_lib()
        die = next(x for x in lib2.dies.values() if x.name == _sel(inp, "die"))
        text = inp.itemById("text").text
        if not text.strip():
            dlg = ui().createFileDialog()
            dlg.title = "TubeFab - bend data"
            dlg.filter = "Bend data (*.csv;*.txt;*.tsv);;All files (*.*)"
            if dlg.showOpen() != adsk.core.DialogResults.DialogOK:
                return
            with open(dlg.filename, encoding="utf-8-sig") as f:
                text = f.read()
        try:
            imps = BD.parse(text, KINDS[_sel(inp, "kind")], _sel(inp, "units"), die.clr_mm,
                            inp.itemById("flip").value)
        except ValueError as e:
            ui().messageBox(str(e), "TubeFab - bend data")
            return
        wall, mat = _mm(inp, "wall"), _sel(inp, "mat")
        make = lambda tid, i: Tube(tid, i.points, die.od_mm, wall, die_ids=[die.id], material=mat, name=i.name)
        # check every tube before anything is built, so a bad row leaves the design untouched
        bad = [f"{i.name or 'tube ' + str(n)}: {x.message}" for n, i in enumerate(imps, 1)
               for x in TubeGeometry(make("T", i), lib2).issues if x.severity == "error"]
        if bad:
            ui().messageBox("Nothing was built:\n" + "\n".join(bad[:20]), "TubeFab - bend data")
            return
        made, issues, notes = [], [], []
        for i in imps:
            tid = F.next_tube_id()
            _, geom = F.build_tube(make(tid, i), lib2)
            made.append(tid + (f" ({i.name})" if i.name else ""))
            issues += geom.issues
            notes += i.warnings + BD.radius_warnings(i, die)
        _report("TubeFab - bend data", issues, "\n".join(["Built: " + ", ".join(made)] + notes))

    _hook(args.command, execute, changed)


def weld_created(args):
    inp = args.command.commandInputs
    s = W.WeldSettings.from_dict(F.load_settings().weld)
    real = lambda id_, name, v: inp.addValueInput(id_, name, "", adsk.core.ValueInput.createByReal(v))
    _dropdown(inp, "process", "Process", list(W.PROCESSES), s.process)
    real("leg_factor", "Fillet leg / thinner wall", s.leg_factor)
    real("travel_ipm", "Travel, in/min per pass (25.4 mm/min each)", s.value("travel_ipm"))
    real("arc_pct", "Arc on, % of welding time", s.value("arc_share") * 100)
    real("fitup_min", "Fit and tack, min per joint", s.fitup_min)
    real("gas_cfh", "Gas, cfh (0.472 L/min each)", s.value("gas_cfh"))
    real("purge_cfh", "Purge gas, cfh", s.purge_cfh)
    real("rate_per_h", "Shop rate, $/h (0 = no price)", s.rate_per_h)
    real("filler_per_lb", "Filler, $/lb", s.filler_per_lb)
    real("gas_per_cuft", "Gas, $/cu ft", s.gas_per_cuft)
    inp.addBoolValueInput("save", "Save CSV and PDF", True, "", True)

    def changed(a):
        if a.input.id == "process":
            p = W.PROCESSES[_sel(inp, "process")]
            inp.itemById("travel_ipm").value = p["travel_ipm"]
            inp.itemById("arc_pct").value = p["arc_share"] * 100
            inp.itemById("gas_cfh").value = p["gas_cfh"]

    def execute(a):
        proj = F.current_project(load_lib())
        if not proj.tubes:
            ui().messageBox("There are no TubeFab tubes in this design yet.", "TubeFab - weld estimate")
            return
        s2 = W.WeldSettings.from_dict(proj.settings.weld)
        s2.process = _sel(inp, "process")
        s2.efficiency = None
        s2.arc_share = inp.itemById("arc_pct").value / 100
        for k in ("leg_factor", "travel_ipm", "fitup_min", "gas_cfh", "purge_cfh", "rate_per_h",
                  "filler_per_lb", "gas_per_cuft"):
            setattr(s2, k, inp.itemById(k).value)
        try:
            est = W.estimate(solve(proj), s2)
        except ValueError as e:
            ui().messageBox(str(e), "TubeFab - weld estimate")
            return
        proj.settings.weld = s2.to_dict()
        F.save_settings(proj.settings)
        msg = W.summary(est) + "\n\nAssumed: " + W.assumptions(est) + "\n\n" + "\n".join(est.notes[:15])
        if inp.itemById("save").value:
            dlg = ui().createFolderDialog()
            dlg.title = "TubeFab - where to save the weld estimate"
            if dlg.showDialog() == adsk.core.DialogResults.DialogOK:
                from ..tubefab_core.exporter import _safe
                stem = os.path.join(dlg.folder, _safe(proj.settings.job_name) + "_weld_estimate")
                with open(stem + ".csv", "w", encoding="utf-8", newline="") as f:
                    f.write(W.to_csv(est))
                W.build_pdf(est, stem + ".pdf", proj.settings.job_name, proj.settings.units)
                msg += f"\n\nSaved to {dlg.folder}"
        ui().messageBox(msg, "TubeFab - weld estimate")

    _hook(args.command, execute, changed)


SHOP_COMMANDS = [
    ("TubeFab_Bends", "Import Bend Data", "Tubes from XYZ points or LRA / YBC rows", "tube", bends_created),
    ("TubeFab_Weld", "Weld Estimate", "Weld length, filler, gas, time and cost", "export", weld_created),
]
