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


def test_gcode_kerf_and_lead(tmp_path):
    sol = solve(sample_project())
    files = export_all(sol, str(tmp_path))
    g = open(files["gcode_1"]).read().splitlines()
    # first part END A square cut at X = end_trim - kerf/2, lead-in 3 mm further into waste
    i = g.index("( MH END A square )")
    assert g[i + 1].startswith("G0 X") and abs(float(g[i + 1].split()[1][1:]) - (6.35 - 0.75 - 3.0)) < 1e-3
