import os, re, math, subprocess
import pytest
from tubefab_core.project import solve
from tubefab_core.exporter import export_all
from tubefab_core.nesting import nest
from sample_frame import sample_project


def test_nesting_ffd():
    parts = [("a", "s", 3000), ("b", "s", 2500), ("c", "s", 3000), ("d", "s", 500)]
    sticks, un = nest(parts, 6096, 2.4, 6.35)
    assert not un
    assert sum(len(s.parts) for s in sticks) == 4
    for s in sticks:
        assert s.used_mm <= s.length_mm
        for (t0, a0, l0), (t1, a1, l1) in zip(s.parts, s.parts[1:]):
            assert a1 >= a0 + l0 + 2.4 - 1e-9          # kerf respected
    assert len(sticks) == 2


def test_export_all_files_valid(tmp_path):
    sol = solve(sample_project(tabs=True))
    files = export_all(sol, str(tmp_path))
    from pypdf import PdfReader
    pk = PdfReader(files["packet"])
    assert len(pk.pages) >= 6
    text = "".join(p.extract_text() for p in pk.pages)
    assert "MH" in text and "Bend table" in text
    wr = PdfReader(files["wraps_pdf"])
    for p in wr.pages:
        assert float(p.mediabox.width) == 792 and float(p.mediabox.height) == 612
    import ezdxf
    for k in ("wraps_dxf_in", "wraps_dxf_mm", "blanks_dxf_in", "blanks_dxf_mm"):
        doc = ezdxf.readfile(files[k])
        assert len(doc.modelspace()) > 0
    # DXF in mm: band width of DG END A equals pi * OD
    doc = ezdxf.readfile(files["wraps_dxf_mm"])
    closed = [e for e in doc.modelspace().query("POLYLINE") if e.is_closed and e.dxf.layer == "REF"]
    widths = sorted({round(max(v.dxf.location[0] for v in e.vertices) -
                           min(v.dxf.location[0] for v in e.vertices), 2) for e in closed})
    assert round(math.pi * 38.1, 2) in widths
    g = open(files["gcode_1"]).read()
    lines = g.splitlines()
    assert lines.count("M3") == lines.count("M5") > 0 and lines[-1] == "M30"
    html = open(files["guide"], encoding="utf-8").read()
    assert "<svg" in html and "localStorage" in html and "t-XB" in html


def test_gcode_kerf_and_lead(tmp_path):
    sol = solve(sample_project())
    files = export_all(sol, str(tmp_path))
    g = open(files["gcode_1"]).read().splitlines()
    # first part END A square cut at X = end_trim - kerf/2, lead-in 3 mm further into waste
    i = g.index("( MH END A square )")
    assert g[i + 1].startswith("G0 X") and abs(float(g[i + 1].split()[1][1:]) - (6.35 - 0.75 - 3.0)) < 1e-3


def test_gcode_marks_and_stencil(tmp_path):
    from tubefab_core.gcode import preset, stick_program
    from tubefab_core.nesting import nest, spec_key
    sol = solve(sample_project(tabs=True))
    parts = [(r.tube.id, spec_key(r.tube), r.blank_mm) for r in sol.results.values()]
    sticks, _ = nest(parts, 6096, 2.4, 6.35)
    cfg = preset("Generic rotary A, inverse time (G93)", cut_marks=True)
    text, stats = stick_program(sol, sticks[0], cfg)
    assert "G93" in text and "mark: ID" in text and "mark: outline" in text
    lines = text.splitlines()
    assert lines.count("M7") == lines.count("M9") > 0
    assert stats["minutes"] > 0 and stats["starts"] > 2
    cfg2 = preset("No Z axis (fixed torch height)", id_style="stencil")
    t2, _ = stick_program(sol, sticks[0], cfg2)
    assert not any(l.startswith(("G0 Z", "G1 Z")) for l in t2.splitlines()) and "stencil" in t2
