"""FrameFab commands (Design workspace, Solid tab, FrameFab panel)."""
import math
import os
import traceback

import adsk.core
import adsk.fusion

from . import model as M
from ..framefab_core import outputs as O
from ..framefab_core.frame import ANCHORS, DENSITY, Member, corner_key, solve
from ..framefab_core.profiles import library, rect_tube, round_tube
from ..framefab_core.sample import sample_frame

HANDLERS = []
PANEL_ID = "FrameFabPanel"
RES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")
RULE_NAMES = {"Miter": "miter", "Butt, first member runs through": "butt1", "Butt, second member runs through": "butt2"}


def ui():
    return adsk.core.Application.get().userInterface


def _abort(args):
    """Roll the command back so a failed build leaves the design as it was."""
    try:
        args.executeFailed = True
    except Exception:
        pass                                    # not an execute event


def _safe(fn):
    def run(args):
        try:
            fn(args)
        except (ValueError, RuntimeError) as e:
            _abort(args)
            ui().messageBox(str(e), "FrameFab")
        except Exception:
            _abort(args)
            ui().messageBox("FrameFab error:\n" + traceback.format_exc(), "FrameFab")
    return run


def _handler(base):
    class H(base):
        def __init__(self, fn):
            super().__init__()
            self.fn = _safe(fn)

        def notify(self, args):
            self.fn(args)
    return H


_Created = _handler(adsk.core.CommandCreatedEventHandler)
_Exec = _handler(adsk.core.CommandEventHandler)
_Changed = _handler(adsk.core.InputChangedEventHandler)


def _hook(cmd, execute, changed=None):
    h = _Exec(execute); cmd.execute.add(h); HANDLERS.append(h)
    if changed:
        c = _Changed(changed); cmd.inputChanged.add(c); HANDLERS.append(c)


def _drop(inp, id_, name, items, selected=None):
    dd = inp.addDropDownCommandInput(id_, name, adsk.core.DropDownStyles.TextListDropDownStyle)
    _fill(dd, items, selected)
    return dd


def _fill(dd, items, selected=None):
    dd.listItems.clear()
    items = list(items)
    for it in items:
        dd.listItems.add(it, it == (selected if selected in items else items[0]), "")


def _picked(inp, id_):
    s = inp.itemById(id_).selectedItem
    return s.name if s else None


def _len(inp, id_, name, mm):
    return inp.addValueInput(id_, name, "in", adsk.core.ValueInput.createByReal(mm / 10))


def _mm(inp, id_):
    return inp.itemById(id_).value * 10


def _need_frame():
    fr = M.load_frame()
    if not fr.members:
        raise ValueError("There's no FrameFab frame in this design yet. Start with New Frame.")
    return fr


def _tell(title, sol, extra=""):
    w = [str(i) for i in sol.issues]
    ui().messageBox((extra + "\n\n" if extra else "") + ("\n".join(w[:25]) if w else "No problems found."), title)


def _section_inputs(inp, fr):
    lib = library(fr.custom_profiles)
    fams = sorted({p.family for p in lib.values()})
    fam = "Square tube (inch)"
    _drop(inp, "family", "Section type", fams, fam)
    _drop(inp, "size", "Size", [p.name for p in lib.values() if p.family == fam], "2 x 2 x 0.120 in")
    return lib


def _section(inp, lib):
    fam, size = _picked(inp, "family"), _picked(inp, "size")
    return next(p for p in lib.values() if p.family == fam and p.name == size)


def frame_created(args):
    inp = args.command.commandInputs
    fr = M.load_frame()
    s = inp.addSelectionInput("lines", "Lines", "Sketch lines or straight edges. First picked has priority.")
    s.addSelectionFilter("SketchLines"); s.addSelectionFilter("LinearEdges")
    s.setSelectionLimits(1, 0)
    lib = _section_inputs(inp, fr)
    _drop(inp, "mat", "Material", DENSITY)
    _drop(inp, "corner", "Corners", RULE_NAMES)
    _drop(inp, "anchor", "Line runs through", ANCHORS, "Centre")
    inp.addValueInput("rot", "Turn the section", "deg", adsk.core.ValueInput.createByString("0 deg"))
    _len(inp, "gap", "Weld gap (whole frame)", fr.settings.weld_gap_mm)
    inp.addStringValueInput("group", "Group name", "")
    inp.addTextBoxCommandInput("help", "", "Lines should meet at their ends or end on another line. Earlier groups "
                               "keep priority: later members are trimmed to them.", 3, True)

    def changed(a):
        if a.input.id == "family":
            _fill(inp.itemById("size"), [p.name for p in lib.values() if p.family == _picked(inp, "family")])

    def execute(a):
        fr2 = M.load_frame()
        lost = M.refresh_lines(fr2)
        p = _section(inp, lib)
        have = {m.token for m in fr2.members}
        sel, n = inp.itemById("lines"), 0
        for k in range(sel.selectionCount):
            e = sel.selection(k).entity
            if e.entityToken in have:
                continue
            a0, a1 = M.line_ends(e)
            fr2.members.append(Member(M.next_id(fr2), a0, a1, p.id, _picked(inp, "mat"), inp.itemById("group").value,
                                      math.degrees(inp.itemById("rot").value), _picked(inp, "anchor"),
                                      RULE_NAMES[_picked(inp, "corner")], e.entityToken))
            n += 1
        if not n:
            raise ValueError("Those lines already have members. Use Edit Members to change them.")
        fr2.settings.weld_gap_mm = _mm(inp, "gap")
        sol = M.build(fr2)
        _tell("FrameFab", sol, f"Added {n} members, {len(sol.pieces)} different pieces in the frame."
              + (f"\nLines not found, old positions kept: {', '.join(lost)}" if lost else ""))

    _hook(args.command, execute, changed)


def _pick_members(inp, low=1, high=0):
    s = inp.addSelectionInput("bodies", "Members", "Pick members in the model")
    s.addSelectionFilter("SolidBodies")
    s.setSelectionLimits(low, high)


def _members(inp):
    s = inp.itemById("bodies")
    out = []
    for k in range(s.selectionCount):
        i = M.member_of(s.selection(k).entity)
        if i not in out:
            out.append(i)
    return out


def edit_created(args):
    fr = _need_frame()
    inp = args.command.commandInputs
    _pick_members(inp)
    inp.addBoolValueInput("resize", "Change the section", True, "", False)
    lib = _section_inputs(inp, fr)
    inp.addBoolValueInput("place", "Change position and corners", True, "", False)
    _drop(inp, "anchor", "Line runs through", ANCHORS, "Centre")
    inp.addValueInput("rot", "Turn the section", "deg", adsk.core.ValueInput.createByString("0 deg"))
    _drop(inp, "corner", "Corners", RULE_NAMES)
    _drop(inp, "order", "Cut priority", ["Leave as is", "Move first", "Move last"])
    inp.addBoolValueInput("delete", "Delete these members", True, "", False)

    def changed(a):
        if a.input.id == "family":
            _fill(inp.itemById("size"), [p.name for p in lib.values() if p.family == _picked(inp, "family")])

    def execute(a):
        fr2 = M.load_frame()
        M.refresh_lines(fr2)
        ids = _members(inp)
        mine = [m for m in fr2.members if m.id in ids]
        rest = [m for m in fr2.members if m.id not in ids]
        if inp.itemById("delete").value:
            if not rest:
                raise ValueError("That would delete the whole frame. Delete the Frame component instead.")
            fr2.members = rest
            fr2.caps = [c for c in fr2.caps if c["member"] not in ids]
            fr2.corners = {k: v for k, v in fr2.corners.items() if not set(k.split("|")) & set(ids)}
        else:
            for m in mine:
                if inp.itemById("resize").value:
                    m.profile = _section(inp, lib).id
                if inp.itemById("place").value:
                    m.anchor, m.rot_deg = _picked(inp, "anchor"), math.degrees(inp.itemById("rot").value)
                    m.corner = RULE_NAMES[_picked(inp, "corner")]
            o = _picked(inp, "order")
            if o == "Move first":
                fr2.members = mine + rest
            elif o == "Move last":
                fr2.members = rest + mine
        _tell("FrameFab", M.build(fr2), "Frame rebuilt.")

    _hook(args.command, execute, changed)


def corner_created(args):
    _need_frame()
    inp = args.command.commandInputs
    _pick_members(inp, 2, 2)
    _drop(inp, "rule", "This corner", ["Same as the group", "Miter", "First picked runs through",
                                       "Second picked runs through"])

    def execute(a):
        fr = M.load_frame()
        M.refresh_lines(fr)
        ids = _members(inp)
        if len(ids) != 2:
            raise ValueError("Pick two different members.")
        r, key = _picked(inp, "rule"), corner_key(*ids)
        order = [m.id for m in fr.members]
        first = order.index(ids[0]) < order.index(ids[1])
        fr.corners.pop(key, None)
        if r == "Miter":
            fr.corners[key] = "miter"
        elif r != "Same as the group":
            fr.corners[key] = "butt1" if (r == "First picked runs through") == first else "butt2"
        sol = M.build(fr)
        if not any(ids[1] in [h[0] for h in sol.ends[ids[0], e].hosts] or ids[0] in [h[0] for h in sol.ends[ids[1], e].hosts]
                   for e in "AB"):
            raise ValueError("Those two members don't share a corner, so nothing changed there.")
        _tell("FrameFab", sol, "Corner updated.")

    _hook(args.command, execute)


def cap_created(args):
    _need_frame()
    inp = args.command.commandInputs
    _pick_members(inp)
    _len(inp, "t", "Thickness", 3.175)
    _drop(inp, "style", "Style", ["Over the end", "Inside the tube"])
    _len(inp, "inset", "Set back from the edge, all round", 1.5875)
    inp.addBoolValueInput("remove", "Remove caps from these members", True, "", False)

    def execute(a):
        fr = M.load_frame()
        M.refresh_lines(fr)
        ids = _members(inp)
        fr.caps = [c for c in fr.caps if c["member"] not in ids]
        n = 0
        if not inp.itemById("remove").value:
            sol = solve(fr)
            for i in ids:
                for e in "AB":
                    end = sol.ends[i, e]
                    if end.kind == "square" and not end.hosts and sol.geo[i].prof.kind in ("rect", "round"):
                        fr.caps.append({"member": i, "end": e, "t_mm": _mm(inp, "t"), "inset_mm": _mm(inp, "inset"),
                                        "style": "inside" if _picked(inp, "style").startswith("Inside") else "over"})
                        n += 1
            if not n:
                raise ValueError("None of those members has an open, square tube end.")
        _tell("FrameFab", M.build(fr), f"{n} caps placed." if n else "Caps removed.")

    _hook(args.command, execute)


def update_created(args):
    _need_frame()

    def execute(a):
        fr = M.load_frame()
        lost = M.refresh_lines(fr)
        _tell("FrameFab", M.build(fr), "Frame rebuilt from its lines."
              + (f"\nLines not found, old positions kept: {', '.join(lost)}" if lost else ""))
    _hook(args.command, execute)
    args.command.isAutoExecute = True


def size_created(args):
    inp = args.command.commandInputs
    _drop(inp, "kind", "Type", ["Rectangular tube or bar", "Round tube or bar"])
    _drop(inp, "unit", "Units", ["in", "mm"])
    for id_, name, v in (("w", "Width or OD", 2.0), ("h", "Height (rectangular)", 2.0), ("t", "Wall (0 = solid)", 0.12),
                         ("r", "Outside corner radius (-1 = 2 x wall)", -1.0)):
        inp.addValueInput(id_, name, "", adsk.core.ValueInput.createByReal(v))

    def execute(a):
        v = {k: inp.itemById(k).value for k in "whtr"}
        u = _picked(inp, "unit")
        p = rect_tube(v["w"], v["h"], v["t"], u, None if v["r"] < 0 else v["r"]) if \
            _picked(inp, "kind").startswith("Rect") else round_tube(v["w"], v["t"], u)
        fr = M.load_frame()
        fr.custom_profiles = [d for d in fr.custom_profiles if d["id"] != p.id] + [p.to_dict()]
        M.save_frame(fr)
        ui().messageBox(f"Added {p.name} under {p.family}. It's saved with this design.", "FrameFab")
    _hook(args.command, execute)


def export_created(args):
    fr = _need_frame()
    st = fr.settings
    inp = args.command.commandInputs
    inp.addStringValueInput("job", "Job name", st.job_name)
    _drop(inp, "units", "Main units (both are shown)", ["in", "mm"], st.units)
    _len(inp, "stock", "Stock length", st.stock_length_mm)
    _len(inp, "kerf", "Saw kerf", st.kerf_mm)
    _len(inp, "trim", "Squaring cut per stick", st.end_trim_mm)
    inp.addBoolValueInput("step", "STEP file for each item", True, "", True)

    def execute(a):
        fr2 = M.load_frame()
        s = fr2.settings
        s.job_name = inp.itemById("job").value.strip() or "Untitled"
        s.units, s.stock_length_mm, s.kerf_mm, s.end_trim_mm = _picked(inp, "units"), _mm(inp, "stock"), \
            _mm(inp, "kerf"), _mm(inp, "trim")
        sol = solve(fr2)
        dlg = ui().createFolderDialog()
        dlg.title = "FrameFab - where to save the shop files"
        if dlg.showDialog() != adsk.core.DialogResults.DialogOK:
            return
        M.save_frame(fr2)
        files = list(O.export_all(sol, dlg.folder).values())
        note = ""
        if inp.itemById("step").value:
            try:
                files += M.export_step(sol, dlg.folder, O.safe)
            except RuntimeError as e:
                note = f"\nSTEP files were not written: {e}"
        _tell("FrameFab", sol, f"Wrote {len(files)} files to {dlg.folder}{note}")
    _hook(args.command, execute)


def _point(entity):
    if isinstance(entity, adsk.fusion.SketchPoint):
        p = entity.worldGeometry
    elif isinstance(entity, (adsk.fusion.BRepVertex, adsk.fusion.ConstructionPoint)):
        p = entity.geometry
    else:
        raise ValueError("Pick sketch points, vertices or construction points.")
    return (p.x * 10, p.y * 10, p.z * 10)


DIRS = {"Down": (0, 0, -1), "Up": (0, 0, 1), "+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0)}


def check_created(args):
    from ..framefab_core.analysis import Loads, MATERIALS, run
    from ..framefab_core import checkreport as CR
    fr = _need_frame()
    inp = args.command.commandInputs
    s = inp.addSelectionInput("bodies", "Members carrying the payload", "Pick members (optional)")
    s.addSelectionFilter("SolidBodies")
    s.setSelectionLimits(0, 0)
    num = lambda id_, name, v: inp.addValueInput(id_, name, "", adsk.core.ValueInput.createByReal(v))
    num("payload", "Payload", 0.0)
    _drop(inp, "mass_unit", "Payload units", ["lb", "kg"])
    p = inp.addSelectionInput("points", "Point loads at", "Sketch points or vertices (optional)")
    for f in ("SketchPoints", "Vertices", "ConstructionPoints"):
        p.addSelectionFilter(f)
    p.setSelectionLimits(0, 0)
    num("force", "Each point load", 0.0)
    _drop(inp, "force_unit", "Force units", ["lbf", "N"])
    _drop(inp, "force_dir", "Point load direction", DIRS)
    num("push", "Side push, % of the vertical load", 0.0)
    _drop(inp, "push_dir", "Side push direction", ["+X", "-X", "+Y", "-Y"])
    _drop(inp, "supports", "Supports", ["Lowest points, fixed", "Lowest points, pinned", "Picked points, fixed",
                                        "Picked points, pinned"])
    q = inp.addSelectionInput("support_pts", "Support points", "For picked supports")
    for f in ("SketchPoints", "Vertices", "ConstructionPoints"):
        q.addSelectionFilter(f)
    q.setSelectionLimits(0, 0)
    num("sf", "Safety factor on yield", 1.5)
    inp.addBoolValueInput("selfweight", "Include the frame's own weight", True, "", True)
    mats = sorted({m.material for m in fr.members})
    for k, m in enumerate(mats):
        num(f"fy{k}", f"Yield of {m}, ksi", MATERIALS.get(m, MATERIALS["A500 steel tube"])["Fy"] / CR.MPA_PER_KSI)
    inp.addBoolValueInput("pdf", "Save the report PDF", True, "", True)

    def pts(id_):
        sel = inp.itemById(id_)
        return [_point(sel.selection(k).entity) for k in range(sel.selectionCount)]

    def execute(a):
        fr2 = M.load_frame()
        M.refresh_lines(fr2)
        sol = solve(fr2)
        kg = inp.itemById("payload").value * (0.45359237 if _picked(inp, "mass_unit") == "lb" else 1.0)
        f = inp.itemById("force").value * (CR.N_PER_LBF if _picked(inp, "force_unit") == "lbf" else 1.0)
        d = DIRS[_picked(inp, "force_dir")]
        sup = _picked(inp, "supports")
        picked = sup.startswith("Picked")
        loads = Loads(payload_kg=kg, payload_members=_members(inp), side_push_pct=inp.itemById("push").value,
                      side_dir=DIRS[_picked(inp, "push_dir")], self_weight=inp.itemById("selfweight").value,
                      point_loads=[{"at": x, "force_N": tuple(f * c for c in d)} for x in pts("points")] if f else [],
                      supports="custom" if picked else "auto",
                      support_type="fixed" if sup.endswith("fixed") else "pinned",
                      custom_supports=[{"at": x, "type": "fixed" if sup.endswith("fixed") else "pinned"}
                                       for x in pts("support_pts")],
                      safety_factor=inp.itemById("sf").value,
                      yield_mpa={m: inp.itemById(f"fy{k}").value * CR.MPA_PER_KSI for k, m in enumerate(mats)})
        if kg and not loads.payload_members:
            raise ValueError("Pick the members the payload sits on.")
        if picked and not loads.custom_supports:
            raise ValueError("Pick the support points, or use the lowest points.")
        c = run(sol, loads)
        msg = CR.summary(c, fr2.settings.units)
        if not c.errors:
            bad = sorted((r for r in c.members.values() if r.util > 1), key=lambda r: -r.util)
            if bad:
                msg += "\n\nOver the limit (selected in the model): " + ", ".join(f"{r.id} {r.util * 100:.0f} %" for r in bad)
                _select_members([r.id for r in bad])
        if inp.itemById("pdf").value and not c.errors:
            dlg = ui().createFolderDialog()
            dlg.title = "FrameFab - where to save the frame check"
            if dlg.showDialog() == adsk.core.DialogResults.DialogOK:
                path = os.path.join(dlg.folder, O.safe(fr2.settings.job_name) + "_frame_check.pdf")
                CR.build(c, path, fr2.settings.job_name, fr2.settings.units)
                msg += f"\n\nSaved {path}"
        ui().messageBox(msg, "FrameFab frame check")
    _hook(args.command, execute)


def _select_members(ids):
    sel = ui().activeSelections
    sel.clear()
    for occ in M.frame_occurrences()[0].childOccurrences:
        a = occ.component.attributes.itemByName(M.GROUP, "member")
        if a and a.value in ids and occ.bRepBodies.count:
            sel.add(occ.bRepBodies.item(0))


def selftest_created(args):
    def execute(a):
        root = M.design().rootComponent
        if root.occurrences.count or root.bRepBodies.count:
            raise ValueError("Open a new, empty design first. The self-test builds a sample table in it.")
        sol = M.build(sample_frame())
        rows, bad = M.model_report(sol), []
        for i, err, loose, cope, n in rows:
            if n != 1:
                bad.append(f"{i}: {n} bodies, should be 1")
            if not cope and abs(err) > 0.05:
                bad.append(f"{i}: volume is off by {err:+.2f} %")
            if cope and abs(err) > 3:
                bad.append(f"{i}: coped, volume is off by {err:+.1f} %")
            if loose:
                bad.append(f"{i}: sketch not fully constrained: {', '.join(loose)}")
        if len(rows) != len(sol.order):
            bad.append(f"{len(rows)} of {len(sol.order)} members were built")
        from ..framefab_core.analysis import Loads, run
        c = run(sol, Loads(payload_kg=300, payload_members=["M01", "M02", "M03", "M04"]))
        if c.errors or not c.passed:
            bad.append("the frame check on the sample didn't pass: " + "; ".join(c.errors))
        ui().messageBox("PASSED. All 15 members match the calculated sizes, every sketch is fully constrained, and "
                        "the frame check runs."
                        if not bad else "FAILED:\n" + "\n".join(bad[:30]) + "\n\nSend a screenshot of this to Claude.",
                        "FrameFab self-test")
    _hook(args.command, execute)
    args.command.isAutoExecute = True


COMMANDS = [
    ("FrameFab_New", "New Frame", "Members along sketch lines, cut to fit each other", "frame", frame_created),
    ("FrameFab_Edit", "Edit Members", "Section, position, priority or delete", "edit", edit_created),
    ("FrameFab_Corner", "Change a Corner", "Miter or butt for one corner", "corner", corner_created),
    ("FrameFab_Cap", "End Caps", "Close open tube ends", "cap", cap_created),
    ("FrameFab_Update", "Update Frame", "Rebuild after moving the sketch lines", "frame", update_created),
    ("FrameFab_Size", "Add a Size", "Your own tube or bar size", "edit", size_created),
    ("FrameFab_Check", "Frame Check", "Loads, stress, sag and buckling", "check", check_created),
    ("FrameFab_Export", "Cut List and Shop Files", "PDF, CSV, stock plan, cap DXF and STEP", "export", export_created),
    ("FrameFab_Test", "Self-Test", "Build a sample in an empty design and check it", "edit", selftest_created),
]


def start():
    u = ui()
    tab = u.workspaces.itemById("FusionSolidEnvironment").toolbarTabs.itemById("SolidTab")
    panel = tab.toolbarPanels.itemById(PANEL_ID) or tab.toolbarPanels.add(PANEL_ID, "FrameFab")
    for cid, name, tip, icon, fn in COMMANDS:
        for old in (panel.controls.itemById(cid), u.commandDefinitions.itemById(cid)):
            if old:
                old.deleteMe()                 # left from an earlier run
        cd = u.commandDefinitions.addButtonDefinition(cid, name, tip, os.path.join(RES, icon))
        h = _Created(fn)
        cd.commandCreated.add(h)
        HANDLERS.append(h)
        panel.controls.addCommand(cd).isPromoted = cid in ("FrameFab_New", "FrameFab_Check", "FrameFab_Export")


def stop():
    u = ui()
    tab = u.workspaces.itemById("FusionSolidEnvironment").toolbarTabs.itemById("SolidTab")
    panel = tab.toolbarPanels.itemById(PANEL_ID)
    for cid, *_ in COMMANDS:
        for x in ((panel.controls.itemById(cid) if panel else None), u.commandDefinitions.itemById(cid)):
            if x:
                x.deleteMe()
    if panel:
        panel.deleteMe()
    HANDLERS.clear()
