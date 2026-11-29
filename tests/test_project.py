import math
import pytest
from tubefab_core.project import solve
from tubefab_core.units import inch, mm
from sample_frame import sample_project


def test_sample_frame_solves():
    sol = solve(sample_project())
    assert sol.order[0] == "MH"
    assert sol.order.index("XB") > sol.order.index("RL")
    r = sol.results
    assert r["RL"].cut_a.kind == "cope" and r["RL"].cut_a.hosts == ["MH"]
    assert r["RL"].cut_b.kind == "square"
    assert r["DG"].cut_a.kind == "cope" and r["DG"].cut_b.kind == "cope"
    assert set(r["XB"].cut_a.hosts + r["XB"].cut_b.hosts) == {"RL", "RR"}
    # hoop: 2 bends, 6" CLR on a 1.75 die; legs 40, top 40
    mh = r["MH"]
    assert len(mh.rows) == 2
    T = 6.0
    exp = (40 - T) + (40 - 2 * T) + (40 - T) + 2 * (6.0 * math.pi / 2)
    assert inch(mh.geom.stock_length) == pytest.approx(exp)
    # landings recorded on hosts
    assert {L["branch"] for L in mh.landings} == {"RL", "RR", "DG"}
    errors = [i for i in sol.issues if i.severity == "error"]
    assert not errors, errors


def test_diagonal_blank_is_shorter_than_centreline():
    sol = solve(sample_project())
    dg = sol.results["DG"]
    cl = math.hypot(40, 20)
    assert inch(dg.blank_mm) < cl                     # copes remove length at both ends
    assert inch(dg.blank_mm) > cl - 1.75              # but not more than ~ host OD
