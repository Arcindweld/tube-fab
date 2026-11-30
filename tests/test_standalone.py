"""Standalone (no Fusion) path: scan readers, unit guess, tube mesh, headless auto cage."""
import math
import os
import struct
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "TubeFab"))
sys.path.insert(0, HERE)

from tubefab_core import scanio, autocage_job as J          # noqa: E402
from synthetic_cabin import cabin_points                      # noqa: E402

PTS = [(0.0, 0.0, 0.0), (1000.0, 0.0, 0.0), (0.0, 2500.0, 0.0), (0.0, 0.0, 1200.0), (12.5, -3.25, 7.0)]


def _tris(pts):
    return [(pts[i], pts[(i + 1) % len(pts)], pts[(i + 2) % len(pts)]) for i in range(len(pts))]


def _same(a, b):
    return sorted(tuple(round(c, 3) for c in p) for p in a) == sorted(tuple(round(c, 3) for c in p) for p in b)


def test_stl_binary_and_ascii(tmp_path):
    p = tmp_path / "a.stl"
    scanio.write_stl(str(p), _tris(PTS))
    assert _same(scanio.read_points(str(p)), PTS)
    q = tmp_path / "b.stl"
    with open(q, "w") as f:
        f.write("solid x\n")
        for t in _tris(PTS):
            f.write("facet normal 0 0 1\nouter loop\n")
            for v in t:
                f.write(f"vertex {v[0]} {v[1]} {v[2]}\n")
            f.write("endloop\nendfacet\n")
        f.write("endsolid x\n")
    assert _same(scanio.read_points(str(q)), PTS)


def test_obj_xyz_csv(tmp_path):
    o = tmp_path / "a.obj"
    o.write_text("# c\n" + "".join(f"v {x} {y} {z}\n" for x, y, z in PTS) + "f 1 2 3\n")
    assert _same(scanio.read_points(str(o)), PTS)
    x = tmp_path / "a.xyz"
    x.write_text("X Y Z\n" + "".join(f"{a}\t{b}\t{c}\t255 0 0\n" for a, b, c in PTS))
    assert _same(scanio.read_points(str(x)), PTS)
    c = tmp_path / "a.csv"
    c.write_text("x,y,z\n" + "".join(f"{a},{b},{c_}\n" for a, b, c_ in PTS))
    assert _same(scanio.read_points(str(c)), PTS)


@pytest.mark.parametrize("fmt", ["ascii", "binary_little_endian", "binary_big_endian"])
def test_ply(tmp_path, fmt):
    p = tmp_path / "a.ply"
    head = (f"ply\nformat {fmt} 1.0\ncomment test\nelement vertex {len(PTS)}\nproperty float x\n"
            "property float y\nproperty double z\nproperty uchar red\nelement face 1\n"
            "property list uchar int vertex_indices\nend_header\n").encode()
    with open(p, "wb") as f:
        f.write(head)
        if fmt == "ascii":
            for v in PTS:
                f.write(f"{v[0]} {v[1]} {v[2]} 7\n".encode())
            f.write(b"3 0 1 2\n")
        else:
            e = "<" if "little" in fmt else ">"
            for v in PTS:
                f.write(struct.pack(e + "ffdB", *v, 7))
            f.write(struct.pack(e + "B3i", 3, 0, 1, 2))
    assert _same(scanio.read_points(str(p)), PTS)


def test_unsupported_and_empty(tmp_path):
    p = tmp_path / "a.step"
    p.write_text("x")
    with pytest.raises(scanio.ScanError):
        scanio.read_points(str(p))
    q = tmp_path / "e.xyz"
    q.write_text("no numbers here\n")
    with pytest.raises(scanio.ScanError):
        scanio.read_points(str(q))


@pytest.mark.parametrize("unit", ["mm", "cm", "m", "in"])
def test_guess_units(unit):
    cabin = [(x / scanio.MM_PER[unit], y / scanio.MM_PER[unit], z / scanio.MM_PER[unit])
             for x, y, z in [(0, 0, 0), (1450, 3000, 1180)]]
    assert scanio.guess_units(cabin)[0] == unit


def test_auto_forward():
    pts = [(0, 0, 0), (1400, 3000, 1200)]
    assert scanio.auto_forward(pts, (0, 0, 1)) == "+Y"
    assert scanio.auto_forward([(0, 0, 0), (3000, 1400, 1200)], (0, 0, 1)) == "+X"


def test_tube_mesh_radius_and_no_twist():
    cl = [(0, 0, 0), (0, 0, 500)] + [(200 - 200 * math.cos(a / 20 * math.pi / 2), 0,
                                      500 + 200 * math.sin(a / 20 * math.pi / 2)) for a in range(1, 21)]
    tris = scanio.tube_mesh(cl, 19.05, 16)
    assert len(tris) == 2 * 16 * (len(cl) - 1) + 2 * 16
    # every non-cap vertex is one radius from the nearest centreline point
    for t in tris[: 2 * 16 * (len(cl) - 1)]:
        for v in t:
            d = min(math.dist(v, c) for c in cl)
            assert abs(d - 19.05) < 0.5


def test_headless_autocage(tmp_path):
    pts = cabin_points(20.0)
    stl = tmp_path / "cab.stl"
    scanio.write_stl(str(stl), [(p, (p[0] + 1, p[1], p[2]), (p[0], p[1] + 1, p[2])) for p in pts])
    got, info = J.load_scan(str(stl))
    assert info["unit"] == "mm" and abs(info["size_mm"][1] - 3001) < 2
    o = J.options({"pack": "scca-tt-2026-bar", "level": "rollbar", "weight": 2800, "structural": False,
                   "station_mm": 750}, got)
    lib = J.load_lib(str(tmp_path / "dies.json"))
    res = J.run(got, o, lib)
    assert {"MH", "BSL", "BSR"} <= {t.id for t in res.tubes}
    d = J.to_jsonable(res, lib)
    assert d["tubes"] and d["verdict"]
    files = J.export(res, lib, str(tmp_path / "out"), gcode=False, scan_info=info)
    for k in ("packet", "rulebook_pdf", "tubes_stl", "project", "autocage_report"):
        assert os.path.getsize(files[k]) > 0
