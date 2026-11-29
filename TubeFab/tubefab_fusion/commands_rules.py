"""Rulebook design guidelines in Fusion: member roles, the rulebook check,
the occupant envelope and ghost bars, and the HTML compliance report."""
import html
import json
import math
import os

import adsk.core
import adsk.fusion

from . import fusion_io as F
from . import fusion_ext as X
from .commands import ui, load_lib, _hook, _len, _mm, _dropdown, _sel, HANDLERS
from ..tubefab_core.vec import V3, v3
from ..tubefab_core.rules import evaluate, report_text, pack_choices, get_pack, ROLES, NOT_INCLUDED

CM = 0.1
GROUP = F.GROUP
AXES = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0), "+Z": (0, 0, 1),
        "-Z": (0, 0, -1)}
ROUTES = ["custom (built to the drawings)", "homologated (FIA / ASN form)"]
GRADES = ["5", "8", "8.8", "10.9", "12.9"]
_GFX = []
REPORT_PALETTE = "TubeFabRulebook"


def _ax_name(v, default):
    for k, a in AXES.items():
        if v and list(a) == [round(x) for x in v]:
            return k
    return default


def load_rules():
    return F._load_attr("rules", {})


def save_rules(r):
    F.design().attributes.add(GROUP, "rules", json.dumps(r))


def _default_frame():
    """Fusion's own 'up' preference: Y-up (default) or Z-up."""
    try:
        app = adsk.core.Application.get()
        yup = app.preferences.generalPreferences.defaultModelingOrientation == \
            adsk.core.DefaultModelingOrientations.YUpModelingOrientation
    except Exception:
        yup = True
    return ("+Y", "-Z") if yup else ("+Z", "+Y")


# ---------------------------------------------------------------------------
# graphics: helmets, clearance shells, ghost bars, failing tubes
# ---------------------------------------------------------------------------

GFX_ID = "TubeFabRules"


def clear_rule_graphics():
    for g in _GFX:
        try:
            g.deleteMe()
        except Exception:
            pass
    _GFX.clear()
    try:                       # groups left by an earlier session of the add-in
        groups = F.design().rootComponent.customGraphicsGroups
        for i in range(groups.count - 1, -1, -1):
            if groups.item(i).id == GFX_ID:
                groups.item(i).deleteMe()
    except Exception:
        pass


def _color(r, g, b, a=255):
    return adsk.fusion.CustomGraphicsSolidColorEffect.create(adsk.core.Color.create(r, g, b, a))


def _circle(c, n1, n2, rad, seg=48):
    pts = []
    for i in range(seg + 1):
        a = 2 * math.pi * i / seg
        p = c + n1 * (rad * math.cos(a)) + n2 * (rad * math.sin(a))
        pts += [p[0] * CM, p[1] * CM, p[2] * CM]
    return pts


def show_rule_graphics(rep, rules):
    clear_rule_graphics()
    root = F.design().rootComponent
    grp = root.customGraphicsGroups.add()
    grp.id = GFX_ID
    _GFX.append(grp)
    ex, ey, ez = V3(1, 0, 0), V3(0, 1, 0), V3(0, 0, 1)
    clear_mm = max([g["min_mm"] for g in rep.pack.get("geometry", [])
                    if g["type"] == "helmet_clearance"] or [0.0])
    for h in rules.get("helmets", []):
        c, r = v3(h["center"]), float(h.get("radius_mm", 150))
        for a, b in ((ex, ey), (ey, ez), (ex, ez)):
            cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(_circle(c, a, b, r)), [], True)
            cg.color = _color(0, 150, 220); cg.weight = 2
            if clear_mm:
                cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(
                    _circle(c, a, b, r + clear_mm)), [], True)
                cg.color = _color(0, 150, 220, 120); cg.weight = 1
                cg.lineStylePattern = adsk.fusion.LineStylePatterns.dashedLineStylePattern
    for g in rep.ghosts:
        p0, p1 = g["p0"], g["p1"]
        cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(
            [p0[0] * CM, p0[1] * CM, p0[2] * CM, p1[0] * CM, p1[1] * CM, p1[2] * CM]), [0, 1], False)
        cg.color = _color(255, 140, 0); cg.weight = 4
        cg.lineStylePattern = adsk.fusion.LineStylePatterns.dashedLineStylePattern
    # failing tubes: red rings on the tube surface (a centreline would hide inside the body).
    # Material-only failures would flag every tube, so they are left to the report.
    fails = rep.failing_tubes(exclude=("material",))
    if fails:
        from ..tubefab_core.project import solve
        from ..tubefab_core.rules.roles import sample_cl
        from ..tubefab_core.vec import any_perpendicular
        s = solve(F.current_project(load_lib()))
        for tid in fails:
            g = s.geoms.get(tid)
            if g is None:
                continue
            pts = sample_cl(g, 40.0)
            r = g.tube.od_mm / 2 + 1.5
            for i in range(len(pts) - 1):
                d = pts[i + 1] - pts[i]
                if d.norm() < 1e-6:
                    continue
                d = d.unit()
                n1 = any_perpendicular(d)
                n2 = d.cross(n1).unit()
                cg = grp.addLines(adsk.fusion.CustomGraphicsCoordinates.create(
                    _circle(pts[i], n1, n2, r, 24)), [], True)
                cg.color = _color(230, 20, 20); cg.weight = 3
    adsk.core.Application.get().activeViewport.refresh()


# ---------------------------------------------------------------------------
# HTML report palette
# ---------------------------------------------------------------------------

COL = {"PASS": "#1a7f2b", "FAIL": "#c81e1e", "WARN": "#c07000", "CHECK": "#2550b0", "INFO": "#666",
       "NA": "#999"}
VCOL = {"MEETS": "#1a7f2b", "INCOMPLETE": "#c07000", "NOT COMPLIANT": "#c81e1e"}


def report_html(rep):
    p = rep.pack
    e = html.escape
    rows, grp = [], None
    for c in rep.checks:
        if c.group != grp:
            grp = c.group
            rows.append(f"<tr><th colspan=5 class=g>{e(grp)}</th></tr>")
        rows.append(f"<tr><td><b style='color:{COL[c.status]}'>{c.status}</b></td><td>{e(c.title)}"
                    f"{('<br><small>' + e(', '.join(c.tubes)) + '</small>') if c.tubes else ''}</td>"
                    f"<td>{e(c.measured)}</td><td>{e(c.required)}"
                    f"{('<br><small>' + e(c.note) + '</small>') if c.note else ''}</td><td>{e(c.ref)}</td></tr>")
    mem = "".join(f"<tr><td>{e(m['id'])}</td><td>{e(m['label'])}</td><td>{e(m['size'])}</td>"
                  f"<td>{e(m['material'])}</td><td>{'auto' if m['auto'] else 'user'}</td></tr>"
                  for m in rep.members)
    notes = "".join(f"<p class=n>{e(n)}</p>" for n in rep.notes)
    return ("<!doctype html><html><head><meta charset='utf-8'><style>"
            "body{font:12px Segoe UI,Arial;margin:8px;background:#fff;color:#222}table{border-collapse:collapse;width:100%}"
            "td,th{border-bottom:1px solid #e3e3e3;padding:3px;vertical-align:top;text-align:left}"
            "th.g{background:#eef1f6;font-size:12px}small{color:#666}.n{color:#7a4a00;margin:3px 0}"
            ".v{font-size:17px;font-weight:bold;padding:6px;border-radius:4px;color:#fff}"
            "</style></head><body>"
            f"<div class=v style='background:{VCOL[rep.verdict]}'>{rep.verdict} - "
            f"{rep.compliance_pct:.0f} % - score {rep.score}/100</div>"
            f"<p><b>{e(p['body'])} {e(p['short'])}</b>: {e(p['title'])}<br>Edition: {e(p['edition'])}"
            f"<br><small>{e(p['source'])} (confidence: {e(p['confidence'])})</small></p>"
            f"<p>{' &nbsp; '.join(f'{k} {v}' for k, v in rep.counts.items())}</p>{notes}"
            f"<table>{''.join(rows)}</table><h3>Members</h3><table>{mem}</table>"
            f"<p><small>Not built in: {e('; '.join(f'{k} - {v}' for k, v in NOT_INCLUDED.items()))}</small></p>"
            "<p><small>Measured from the CAD model against the rulebook numbers; CHECK items need data or "
            "a shop verification. The scrutineer has the final word.</small></p></body></html>")


def show_report(rep):
    here = os.path.dirname(os.path.abspath(__file__))
    path = os.path.normpath(os.path.join(here, "..", "resources", "rulebook_report.html"))
    with open(path, "w", encoding="utf-8") as f:
        f.write(report_html(rep))
    u = ui()
    pal = u.palettes.itemById(REPORT_PALETTE)
    if pal is not None:
        pal.deleteMe()
    pal = u.palettes.add(REPORT_PALETTE, "TubeFab rulebook check", path.replace("\\", "/"),
                         True, True, True, 560, 720)
    pal.dockingState = adsk.core.PaletteDockingStates.PaletteDockStateFloating
    pal.isVisible = True


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def run_check(show=True):
    lib = load_lib()
    proj = F.current_project(lib)
    proj.rules = load_rules()
    if not proj.rules.get("pack"):
        raise ValueError("set up the rulebook check first (Rulebook Check)")
    rep = evaluate(proj, proj.rules, X.stored_gussets())
    if show:
        show_rule_graphics(rep, proj.rules)
        show_report(rep)
    return rep


def _points(inp, id_):
    s = inp.itemById(id_)
    return [list(F.world_point(s.selection(i).entity)) for i in range(s.selectionCount)]


def _pt_sel(inp, id_, name, tip, lo, hi):
    s = inp.addSelectionInput(id_, name, tip)
    for f in ("SketchPoints", "ConstructionPoints", "Vertices"):
        s.addSelectionFilter(f)
    s.setSelectionLimits(lo, hi)
    return s


def _checklist_inputs(group, pid, confirmed):
    ch = group.children
    for _ in range(int(ch.count)):          # rebuild when the pack changes
        ch.item(0).deleteMe()
    for c in get_pack(pid).get("checklist", []):
        b = ch.addBoolValueInput("cl_" + c["id"], (c["text"][:70] + ("..." if len(c["text"]) > 70 else "")),
                                 True, "", bool(confirmed.get(c["id"])))
        b.tooltip = f"{c['text']} ({c['ref']})"
    b = ch.addBoolValueInput("cl_homol_form", "Homologated: form, extension and ID plate on hand", True, "",
                             bool(confirmed.get("homol_form")))
    b.tooltip = "Only used on the homologated route"


def rules_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    r = load_rules()
    choices = pack_choices()
    labels = [c[1] for c in choices]
    pid_of = {c[1]: c[0] for c in choices}
    cur = next((c[1] for c in choices if c[0] == r.get("pack")), labels[0])
    _dropdown(inp, "pack", "Rulebook", labels, cur)
    up0, fw0 = _default_frame()
    gv = inp.addGroupCommandInput("veh", "Vehicle").children
    w = r.get("weight_lb")
    gv.addValueInput("wt", "Weight (0 = not set)", "", adsk.core.ValueInput.createByReal(w or 0.0))
    _dropdown(gv, "wtu", "Weight units", ["lb", "kg"], "lb")
    gv.addIntegerSpinnerCommandInput("year", "Homologation / logbook year", 1950, 2100, 1,
                                     int(r.get("homologation_year") or 2026))
    _dropdown(gv, "route", "Route", ROUTES, ROUTES[1] if r.get("route") == "homologated" else ROUTES[0])
    gv.addBoolValueInput("open", "Open car", True, "", bool(r.get("open_car")))
    gv.addIntegerSpinnerCommandInput("occ", "Seats", 1, 2, 1, int(r.get("occupants", 1)))
    _dropdown(gv, "up", "Up axis", list(AXES), _ax_name(r.get("up"), up0))
    _dropdown(gv, "fwd", "Forward axis", list(AXES), _ax_name(r.get("forward"), fw0))
    _dropdown(gv, "drv", "Driver side", ["left", "right"], r.get("driver_side", "left"))
    go = inp.addGroupCommandInput("occg", "Occupant and car (leave empty to keep stored)").children
    _pt_sel(go, "helmets", "Helmet centres", "Seated helmet centre points", 0, 2)
    _len(go, "hr", "Helmet radius", float((r.get("helmets") or [{}])[0].get("radius_mm", 150.0)))
    _pt_sel(go, "shoulder", "Driver shoulder", "Shoulder point (harness height / angle)", 0, 1)
    _pt_sel(go, "door", "Door sill + top", "Two points: door aperture sill and top", 0, 2)
    _pt_sel(go, "axles", "Axle centres", "Two points: front and rear axle centres", 0, 2)
    go.addBoolValueInput("clrocc", "Clear stored occupant / car points", True, "", False)
    gp = inp.addGroupCommandInput("plg", "Foot plates").children
    pl = r.get("plates") or {}
    _dropdown(gp, "pm", "Plates", ["welded", "bolted"], pl.get("method", "welded"))
    _len(gp, "pt", "Thickness", pl.get("thickness_mm", 3.0))
    gp.addValueInput("pa", "Area (cm2)", "", adsk.core.ValueInput.createByReal(pl.get("area_cm2", 120.0)))
    _len(gp, "ps0", "Shortest side", pl.get("min_side_mm", 100.0))
    _len(gp, "ps1", "Longest side", pl.get("max_side_mm", 120.0))
    gp.addIntegerSpinnerCommandInput("pb", "Bolts per plate (bolted)", 0, 12, 1, int(pl.get("bolts", 3)))
    _len(gp, "pd", "Bolt diameter", pl.get("bolt_mm", 8.0))
    _dropdown(gp, "pg", "Bolt grade", GRADES, str(pl.get("grade", "8.8")))
    gp.addBoolValueInput("pk", "Backing / counter plate", True, "", bool(pl.get("backing", True)))
    gc = inp.addGroupCommandInput("clg", "Checklist (tick what you have verified)")
    gc.isExpanded = False
    _checklist_inputs(gc, pid_of[cur], r.get("confirmed", {}))
    inp.addBoolValueInput("gfx", "Show helmets, ghost bars and failing tubes", True, "", True)

    def changed(a):
        if a.input.id == "pack":
            _checklist_inputs(inp.itemById("clg"), pid_of[_sel(inp, "pack")], load_rules().get("confirmed", {}))

    def execute(a):
        rr = load_rules()
        rr["pack"] = pid_of[_sel(inp, "pack")]
        wt = inp.itemById("wt").value
        rr["weight_lb"] = (wt * (2.2046226218 if _sel(inp, "wtu") == "kg" else 1.0)) if wt > 0 else None
        rr["homologation_year"] = inp.itemById("year").value
        rr["route"] = "homologated" if _sel(inp, "route").startswith("homologated") else "custom"
        rr["open_car"] = inp.itemById("open").value
        rr["occupants"] = inp.itemById("occ").value
        up, fwd = AXES[_sel(inp, "up")], AXES[_sel(inp, "fwd")]
        if abs(sum(a_ * b_ for a_, b_ in zip(up, fwd))) > 0.5:
            raise ValueError("up and forward axes must be perpendicular")
        rr["up"], rr["forward"], rr["driver_side"] = list(up), list(fwd), _sel(inp, "drv")
        if inp.itemById("clrocc").value:
            for k in ("helmets", "shoulder_point", "door", "axles"):
                rr.pop(k, None)
        hr = _mm(inp, "hr")
        hp = _points(inp, "helmets")
        if hp:
            rr["helmets"] = [{"center": p, "radius_mm": hr} for p in hp]
        else:
            for h in rr.get("helmets", []):
                h["radius_mm"] = hr
        sp = _points(inp, "shoulder")
        if sp:
            rr["shoulder_point"] = sp[0]
        upv = v3(up)
        dp = _points(inp, "door")
        if len(dp) == 2:
            hs = sorted(v3(p).dot(upv) for p in dp)
            rr["door"] = {"sill_h_mm": hs[0], "top_h_mm": hs[1]}
        ap = _points(inp, "axles")
        if len(ap) == 2:
            fv = v3(fwd)
            ap.sort(key=lambda p: -v3(p).dot(fv))
            rr["axles"] = {"front": ap[0], "rear": ap[1]}
        rr["plates"] = {"method": _sel(inp, "pm"), "thickness_mm": _mm(inp, "pt"),
                        "area_cm2": inp.itemById("pa").value, "min_side_mm": _mm(inp, "ps0"),
                        "max_side_mm": _mm(inp, "ps1"), "bolts": inp.itemById("pb").value,
                        "bolt_mm": _mm(inp, "pd"), "grade": _sel(inp, "pg"), "backing": inp.itemById("pk").value}
        conf = {}
        ch = inp.itemById("clg").children
        for i in range(ch.count):
            c = ch.item(i)
            if c.id.startswith("cl_") and c.value:
                conf[c.id[3:]] = True
        rr["confirmed"] = conf
        save_rules(rr)
        rep = run_check(show=inp.itemById("gfx").value)
        if not inp.itemById("gfx").value:
            clear_rule_graphics()
            show_report(rep)

    _hook(cmd, execute, changed)


def roles_created(args):
    cmd = args.command
    inp = cmd.commandInputs
    s = inp.addSelectionInput("tubes", "Tubes", "Select TubeFab tubes")
    s.addSelectionFilter("Bodies"); s.addSelectionFilter("Occurrences")
    s.setSelectionLimits(0, 0)
    labels = ["auto (guess from geometry)"] + [f"{v} [{k}]" for k, v in ROLES.items()]
    _dropdown(inp, "role", "Role", labels, labels[0])
    inp.addTextBoxCommandInput("info", "", "Pick tubes and a role. With no tubes picked, OK lists every "
                               "member's role (auto = guessed; review before trusting a check).", 3, True)

    def execute(a):
        from .commands_ext import _sel_tubes
        ids = _sel_tubes(inp, "tubes")
        lab = _sel(inp, "role")
        role = "" if lab.startswith("auto") else lab.rsplit("[", 1)[1].rstrip("]")
        m = X.occ_map()
        for tid in ids:
            occ, t = m[tid]
            t.role = role
            X.save_tube(occ, t)
        lib = load_lib()
        proj = F.current_project(lib)
        proj.rules = load_rules()
        if not proj.rules.get("pack"):
            proj.rules = {"pack": "fia-253-8-2020"}
        rep = evaluate(proj, proj.rules, X.stored_gussets())
        lines = [f"{x['id']:8} {x['label']}" + ("   (auto)" if x["auto"] else "") for x in rep.members]
        ui().messageBox((f"Set {len(ids)} tube(s) to {role or 'auto'}.\n\n" if ids else "") +
                        "\n".join(lines[:45]), "TubeFab - member roles")

    _hook(cmd, execute)


def report_created(args):
    def execute(a):
        rep = run_check(show=True)
        ui().messageBox(report_text(rep)[:1800] + "\n\n(full report in the palette and on export)",
                        "TubeFab - rulebook check")
    _hook(args.command, execute)


RULE_COMMANDS = [
    ("TubeFab_Rules", "Rulebook Check", "FIA, Formula DRIFT, SCCA, NASA, AORC, NHRA, Motorsport Australia, "
     "Motorsport UK, ARA: sizes, members, geometry, clearances, plates, gussets, checklist", "cope",
     rules_created),
    ("TubeFab_Roles", "Tag Members", "Set the cage role of each tube (main hoop, backstay, door bar ...)",
     "cope", roles_created),
    ("TubeFab_RulesReport", "Re-run Rulebook Check", "Re-check with the stored vehicle data", "cope",
     report_created),
]
