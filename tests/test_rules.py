"""Rulebook packs and the compliance engine."""
import json
import os
import tempfile

import pytest

from sample_cage import cage_project, EXPECTED_ROLES
from tubefab_core.rules import evaluate, report_text, PACKS
from tubefab_core.rules.engine import material_class
from tubefab_core.rules.packs import MILD_DOM, ALLOY_4130, DOCOL, MILD_SEAMLESS, MILD_ERW
from tubefab_core.project import Project, solve
from tubefab_core.exporter import export_all
from tubefab_core.units import mm


def by_id(rep):
    return {c.id: c for c in rep.checks}


def test_every_pack_runs_and_is_documented():
    for pid, p in PACKS.items():
        for k in ("body", "title", "edition", "source", "confidence", "units", "sizes"):
            assert p.get(k), (pid, k)
        assert p["source"].startswith("https://")
        rep = evaluate(cage_project(pack=pid))
        assert rep.verdict in ("MEETS", "INCOMPLETE", "NOT COMPLIANT")
        assert 0 <= rep.score <= 100
        for c in rep.checks:
            assert c.ref, (pid, c.id)
            assert c.status in ("PASS", "FAIL", "WARN", "CHECK", "INFO", "NA")


def test_auto_roles():
    rep = evaluate(cage_project())
    got = {m["id"]: m["role"] for m in rep.members}
    assert got == EXPECTED_ROLES
    assert all(m["auto"] for m in rep.members)


def test_user_role_overrides_auto():
    rep = evaluate(cage_project(roles={"HB": "seat_brace"}))
    m = {x["id"]: x for x in rep.members}
    assert m["HB"]["role"] == "seat_brace" and not m["HB"]["auto"]


def test_material_classes():
    assert material_class("DOM 1020") == MILD_DOM
    assert material_class("4130 chromoly") == ALLOY_4130
    assert material_class("25CrMo4") == ALLOY_4130
    assert material_class("Docol R8") == DOCOL
    assert material_class("E355") == MILD_SEAMLESS
    assert material_class("HREW 1020") == MILD_ERW
    assert material_class("6061-T6 aluminium") == "non_steel"


def test_fia_material_and_geometry():
    rep = evaluate(cage_project())
    c = by_id(rep)
    assert c["material"].status == "FAIL"            # DOM is not seamless (253-8.3.3)
    assert "ARA, SCCA and NASA accept DOM" in c["material"].note
    rep2 = evaluate(cage_project(material="E355"))
    c2 = by_id(rep2)
    assert c2["material"].status == "PASS"
    # 1.75 x 0.120 main hoop passes as the 1.75 x 0.095 imperial equivalent of 45 x 2.5
    assert c2["size_MH"].status == "PASS"
    assert c2["bend_clr"].status == "PASS"           # 6.0 in CLR on 1.75 in = 3.43 D
    assert c2["vert_MH"].status == "PASS"
    assert c2["dgu_DG"].status == "PASS"             # 25 mm from the backstay junction
    assert c2["dgl_DG"].status == "PASS"             # 76 mm from the foot
    assert c2["feet"].measured == "6" and c2["feet"].status == "PASS"
    assert c2["req_bs_diag"].status == "FAIL"        # homologated 2026 -> backstay diagonal
    assert c2["je_RB"].status == "PASS"              # roof bar ends on the rail junctions
    assert c2["door_h_driver"].status == "PASS"
    # year gating: a 2015 car does not need the 253-20 backstay diagonal
    rep3 = evaluate(cage_project(material="E355", homologation_year=2015))
    assert by_id(rep3)["req_bs_diag"].status == "NA"


def test_fia_small_main_hoop_fails():
    rep = evaluate(cage_project(material="E355", big=(1.5, 0.120)))
    assert by_id(rep)["size_MH"].status == "FAIL"


def test_formula_drift_specifics():
    rep = evaluate(cage_project(pack="fd-pro-2026"))
    c = by_id(rep)
    assert c["material"].status == "PASS"            # DOM allowed
    assert c["feet"].status == "FAIL"                # 8 points required
    assert c["bst_BL"].status == "FAIL"              # 7 in below the top > 6 in
    assert c["door_h_driver"].status == "FAIL"       # upper bar must be >= half the door height
    assert c["door_v_driver"].status == "FAIL"       # parallel bars need 2 verticals
    assert c["od_DG"].status == "FAIL"               # diagonal = roll bar diameter
    assert c["size_DG"].status == "PASS"             # 1.5 x .120 >= 1.5 x .095
    assert c["req_intr"].status == "FAIL"


def test_scca_weight_table_and_missing_weight():
    rep = evaluate(cage_project(pack="scca-tt-2026-cage", weight_lb=2800, big=(1.5, 0.095),
                                small=(1.5, 0.095)))
    c = by_id(rep)
    assert c["size_MH"].status == "FAIL"             # 2,700 lb and up needs 1.5 x .120 etc.
    rep = evaluate(cage_project(pack="scca-tt-2026-cage", weight_lb=2600, big=(1.5, 0.095),
                                small=(1.5, 0.095)))
    assert by_id(rep)["size_MH"].status == "PASS"
    rep = evaluate(cage_project(pack="scca-tt-2026-cage", weight_lb=None))
    assert by_id(rep)["size_MH"].status == "CHECK"
    # optional elements may be any size: door bars and dash bar are not size-checked
    assert "size_DB" not in by_id(rep)


def test_nasa_bend_overflow_bumps_size():
    # 2600 lb: 1.5 x .120 or 1.75 x .095 - a main hoop with > 4 bends needs the next class (1.75 x .120)
    p = cage_project(pack="nasa-ccr-2024", weight_lb=2600, big=(1.75, 0.095))
    assert by_id(evaluate(p))["size_MH"].status == "PASS"
    mh = next(t for t in p.tubes if t.id == "MH")
    mh.points = [(mm(-24), 0, 0), (mm(-24), 0, mm(30)), (mm(-22), 0, mm(38)), (mm(-18), 0, mm(44)),
                 (mm(18), 0, mm(44)), (mm(22), 0, mm(38)), (mm(24), 0, mm(30)), (mm(24), 0, 0)]
    mh.die_ids = ["rd-1.750x5.5"]
    rep = evaluate(p)
    c = by_id(rep)
    assert c["bl_MH"].status == "FAIL"
    assert c["size_MH"].status == "FAIL" and "next weight class" in c["size_MH"].note


def test_aorc_secondary_one_size_smaller():
    rep = evaluate(cage_project(pack="aorc-2026", weight_lb=2600))
    c = by_id(rep)
    assert "1.750 x 0.095" in c["size_MH"].required
    assert "1.500 x 0.120" in c["size_HB"].required          # blue tube: one size smaller
    assert c["size_HB"].status == "PASS"
    assert c["hc1"].status == "FAIL"                         # 3 in helmet clearance


def test_homologated_route():
    rep = evaluate(cage_project(route="homologated", material="25CrMo4"))
    c = by_id(rep)
    assert c["material"].status == "PASS"           # alloy allowed on the homologated route
    assert c["sizes"].status == "INFO"
    assert c["cl_homol_form"].status == "CHECK"


def test_checklist_confirmation_and_verdict():
    p = cage_project(material="E355", homologation_year=2015)
    rep = evaluate(p)
    assert rep.verdict in ("INCOMPLETE", "NOT COMPLIANT")
    p.rules["confirmed"] = {c.id[3:]: True for c in rep.checks if c.id.startswith("cl_")}
    rep2 = evaluate(p)
    assert all(c.status == "PASS" for c in rep2.checks if c.id.startswith("cl_"))
    assert rep2.compliance_pct > rep.compliance_pct


def test_ghost_bars_for_missing_members():
    p = cage_project(material="E355")
    p.tubes = [t for t in p.tubes if t.id not in ("DG", "BL", "BR")]
    rep = evaluate(p)
    labels = [g["label"] for g in rep.ghosts]
    assert "main hoop diagonal" in labels
    assert labels.count("backstay (40 deg)") == 2


def test_helmet_and_occupant_rules():
    rep = evaluate(cage_project(pack="nhra-2026-rollbar"))
    c = by_id(rep)
    assert c["hb1"].status == "PASS"           # helmet back 0.1 in in front of the hoop (<= 6 in)
    assert c["ht1"].status in ("WARN", "FAIL")  # 1.2 in above the helmet < 3 in (or within 1 in of roof)
    rep = evaluate(cage_project(pack="scca-tt-2026-cage", open_car=True))
    assert "ht1" in by_id(rep) and "hl1" in by_id(rep)


def test_project_json_roundtrip_keeps_roles_and_rules():
    p = cage_project(roles={"HB": "harness_bar"})
    q = Project.from_json(p.to_json())
    assert q.rules["pack"] == "fia-253-8-2020"
    assert next(t for t in q.tubes if t.id == "HB").role == "harness_bar"


def test_report_outputs_and_packet_page():
    p = cage_project(material="E355")
    rep = evaluate(p)
    txt = report_text(rep)
    assert "VERDICT" in txt and "253-8.3.3" in txt and " in / " in txt
    json.dumps(rep.to_dict())
    with tempfile.TemporaryDirectory() as d:
        files = export_all(solve(p), d, write_gcode=False)
        for k in ("rulebook_pdf", "rulebook_txt", "rulebook_json", "packet"):
            assert os.path.getsize(files[k]) > 500, k
        with open(files["rulebook_pdf"], "rb") as f:
            assert f.read(5) == b"%PDF-"


@pytest.mark.parametrize("pid", sorted(PACKS))
def test_pack_values_in_range(pid):
    p = PACKS[pid]
    k = 25.4 if p["units"] == "in" else 1.0
    for r in p["sizes"]:
        for od, wall in r["alts"] + r.get("equiv", []):
            assert 20 <= od * k <= 60 and 1.0 <= wall * k <= 4.0, (pid, od, wall)
