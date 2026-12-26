"""Sample table frame: the demo, and what the Fusion self-test builds."""
from .frame import Frame, Member, Settings
from .shared.units import mm


def sample_frame():
    L, W, H = mm(48), mm(24), mm(34)
    sq, br = "rt-2x2x0.12in", "rt-1x1x0.12in"
    c = [(0, 0, H), (L, 0, H), (L, W, H), (0, W, H)]
    ms = [Member(f"M{k + 1:02d}", c[k], c[(k + 1) % 4], sq, group="Top") for k in range(4)]
    ms += [Member(f"M{k + 5:02d}", c[k], (c[k][0], c[k][1], 0), sq, group="Legs") for k in range(4)]
    z = mm(8)
    ms += [Member("M09", (0, 0, z), (0, W, z), sq, group="Shelf"), Member("M10", (L, 0, z), (L, W, z), sq, group="Shelf"),
           Member("M11", (0, W / 2, z), (L, W / 2, z), sq, group="Shelf"),
           Member("M12", (0, 0, mm(24)), (mm(10), 0, H), br, group="Braces"),
           Member("M13", (L, 0, mm(24)), (L - mm(10), 0, H), br, group="Braces"),
           Member("M14", (mm(12), 0, H), (mm(12), W, H), "ro-1.5x0.12in", "DOM steel", group="Braces"),
           Member("M15", (mm(12), W / 2, H), (mm(36), W / 2, H), "ro-1.5x0.12in", "DOM steel", group="Braces")]
    caps = [{"member": f"M{k:02d}", "end": "B", "t_mm": mm(.125), "style": "over", "inset_mm": mm(.0625)} for k in range(5, 9)]
    return Frame(ms, Settings(job_name="Sample table"), caps=caps)
