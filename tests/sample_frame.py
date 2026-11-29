"""Small test frame (inches): a main hoop, two rear braces, a diagonal and a
cross bar.  Used by tests and as the CLI demo project."""
from tubefab_core.dies import DieLibrary, default_dies
from tubefab_core.tube import Tube
from tubefab_core.project import Project, Settings
from tubefab_core.units import mm


def P(x, y, z):
    return (mm(x), mm(y), mm(z))


def sample_project(**settings):
    lib = DieLibrary(default_dies())
    t175, t15 = (mm(1.75), mm(0.120)), (mm(1.5), mm(0.120))
    tubes = [
        Tube("MH", [P(-20, 0, 0), P(-20, 0, 40), P(20, 0, 40), P(20, 0, 0)], *t175,
             die_ids=["rd-1.750x6.0"], material="DOM 1020", name="Main hoop"),
        Tube("RL", [P(-10, 0, 40), P(-10, -30, 0)], *t15, name="Rear brace L"),
        Tube("RR", [P(10, 0, 40), P(10, -30, 0)], *t15, name="Rear brace R"),
        Tube("DG", [P(-20, 0, 10), P(20, 0, 30)], *t15, name="Hoop diagonal"),
        Tube("XB", [P(-10, -15, 20), P(10, -15, 20)], *t15, name="Rear cross bar"),
    ]
    s = Settings(job_name="Sample frame", **settings)
    return Project(tubes=tubes, lib=lib, settings=s)
