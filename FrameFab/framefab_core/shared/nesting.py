# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""1-D stock layout (first-fit decreasing) per tube spec.

Each stick: end trim, then parts separated by saw kerf + spacing.  Parts of
different OD / wall / material never share a stick.
"""
from dataclasses import dataclass, field


@dataclass
class Stick:
    spec: tuple
    length_mm: float
    parts: list = field(default_factory=list)   # [(tube_id, start_mm, length_mm)]
    used_mm: float = 0.0

    @property
    def drop_mm(self):
        return self.length_mm - self.used_mm


def spec_key(tube):
    return (round(tube.od_mm, 3), round(tube.wall_mm, 3), tube.material)


def nest(parts, stock_length_mm, kerf_mm, end_trim_mm, spacing_mm=0.0, on_hand=None):
    """parts: list of (tube_id, spec, length_mm).  on_hand: optional
    {spec: [stick lengths]} used before new full sticks.
    Returns (sticks, unplaced)."""
    by_spec = {}
    for tid, spec, L in parts:
        by_spec.setdefault(spec, []).append((tid, L))
    sticks, unplaced = [], []
    for spec, items in by_spec.items():
        items.sort(key=lambda x: -x[1])
        pool = [Stick(spec, L, used_mm=end_trim_mm) for L in (on_hand or {}).get(spec, [])]
        pool.sort(key=lambda s: s.length_mm)
        open_sticks = list(pool)
        for tid, L in items:
            placed = False
            for s in open_sticks:
                gap = (kerf_mm + spacing_mm) if s.parts else 0.0
                if s.used_mm + gap + L <= s.length_mm + 1e-6:
                    start = s.used_mm + gap
                    s.parts.append((tid, start, L))
                    s.used_mm = start + L
                    placed = True
                    break
            if not placed:
                if end_trim_mm + L > stock_length_mm + 1e-6:
                    unplaced.append((tid, L))
                    continue
                s = Stick(spec, stock_length_mm, used_mm=end_trim_mm)
                s.parts.append((tid, end_trim_mm, L))
                s.used_mm = end_trim_mm + L
                open_sticks.append(s)
        sticks.extend(s for s in open_sticks if s.parts)
    return sticks, unplaced
