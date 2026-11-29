"""Bend schedules (YBC / LRA), set angles, clamp positions and blank marks.

Rotary-draw convention used here
--------------------------------
* The LEADING end goes into the die first.  Feeding A>B: END A leads.
* The clamp block holds the straight on the leading side of each bend, so
  that straight must be >= die clamp length; the last straight (trailing side)
  must be >= die min tail.
* FEED (Y/L) for bend 1 is measured from the leading blank end to the bend
  start mark; for later bends it is the straight from the previous bend's end
  tangent to this bend's start tangent.
* ROTATE (B/R) is the tube rotation about its own axis between bends.
  Positive = turn the tube CLOCKWISE as seen standing at the trailing end
  looking toward the die; negative = counter-clockwise.  Bend 1 is the
  datum (0).  (Verified by re-simulating the bender in tests.)
* ANGLE (C/A) is the finished (released) angle; SET TO adds springback.
"""
import math
from dataclasses import dataclass

from .vec import signed_angle


@dataclass
class BendRow:
    seq: int              # order on the bender (1..n)
    bend: int             # bend number counted from END A
    feed_mm: float
    rotate_deg: float
    angle_deg: float
    set_deg: float
    clr_mm: float
    arc_mm: float
    straight_after_mm: float
    start_from_lead_mm: float
    end_from_lead_mm: float
    clamp_face_from_lead_mm: float
    die_id: str
    die_name: str
    grip_ok: bool
    grip_short_mm: float


def _rotation_list(insides_in, insides_out, axes):
    """Rotation before each bend (deg).  insides_* in traversal order; axes[j]
    is the straight axis between bend j and bend j+1 (traversal direction)."""
    rots = [0.0]
    for j in range(1, len(insides_in)):
        r = signed_angle(insides_out[j - 1], insides_in[j], axes[j])
        rots.append(math.degrees(r))
    return rots


def _wrap180(a):
    a = (a + 180.0) % 360.0 - 180.0
    return 180.0 if abs(a + 180.0) < 1e-9 else a


def schedule(geom, lib, feed="A>B", z_a=0.0, z_b=None):
    """Bend schedule.  z_a / z_b: stock stations of the physical blank ends
    (long points of the end cuts).  Default: centreline end points."""
    if z_b is None:
        z_b = geom.stock_length
    bends = geom.bends
    st = geom.straights
    if feed == "A>B":
        order = list(range(len(bends)))
        ins_in = [bends[i].inside_in for i in order]
        ins_out = [bends[i].inside_out for i in order]
        axes = [None] + [st[i].d for i in order[1:]]
        lead = lambda s: s - z_a
    else:
        order = list(reversed(range(len(bends))))
        ins_in = [bends[i].inside_out for i in order]
        ins_out = [bends[i].inside_in for i in order]
        axes = [None] + [-st[i + 1].d for i in order[1:]]
        lead = lambda s: z_b - s
    rots = _rotation_list(ins_in, ins_out, axes)
    rows = []
    prev_end = 0.0
    for seq, (bi, rot) in enumerate(zip(order, rots), start=1):
        b = bends[bi]
        die = lib.get(b.die_id)
        s0, s1 = lead(b.stock_start), lead(b.stock_end)
        start, end = min(s0, s1), max(s0, s1)
        feed_len = start - prev_end
        if feed == "A>B":
            after = (bends[bi + 1].stock_start - b.stock_end) if bi + 1 < len(bends) \
                else (z_b - b.stock_end)
        else:
            after = (b.stock_start - bends[bi - 1].stock_end) if bi > 0 \
                else (b.stock_start - z_a)
        need = die.clamp_len_mm if seq == 1 else die.min_between
        short = max(0.0, need - feed_len) if die.kind == "bender" else 0.0
        if seq > 1:
            rot = _wrap180(rot + die.rotation_offset_deg)
        ang = math.degrees(b.angle)
        rows.append(BendRow(seq=seq, bend=b.index, feed_mm=feed_len, rotate_deg=rot,
                            angle_deg=ang, set_deg=die.set_angle_deg(ang),
                            clr_mm=b.radius, arc_mm=b.arc_stock, straight_after_mm=after,
                            start_from_lead_mm=start, end_from_lead_mm=end,
                            clamp_face_from_lead_mm=start - die.clamp_len_mm,
                            die_id=die.id, die_name=die.name, grip_ok=short <= 1e-6,
                            grip_short_mm=short))
        prev_end = end
    return rows


def tail_check(geom, lib, rows):
    """Trailing straight vs die min tail.  Returns shortfall in mm (0 = ok)."""
    if not rows:
        return 0.0
    die = lib.get(rows[-1].die_id)
    return max(0.0, die.min_tail_mm - rows[-1].straight_after_mm)


def choose_feed(geom, lib, z_a=0.0, z_b=None):
    """Pick the feed direction needing the least extra grip stock."""
    best = None
    for f in ("A>B", "B>A"):
        rows = schedule(geom, lib, f, z_a, z_b)
        short = sum(r.grip_short_mm for r in rows) + tail_check(geom, lib, rows)
        if best is None or short < best[1] - 1e-6:
            best = (f, short, rows)
    return best


def bend_marks(geom, z_a=0.0):
    """Marks to scribe on the straight blank, stations from the END A blank end.
    Ticks sit on the INSIDE of each bend.  Returns list of dicts."""
    marks = []
    for i, b in enumerate(geom.bends):
        th_in = geom.theta_of(i, b.inside_in)
        marks.append({"label": f"B{b.index} START", "station": b.stock_start - z_a,
                      "theta": th_in, "bend": b.index})
        marks.append({"label": f"B{b.index} END", "station": b.stock_end - z_a,
                      "theta": th_in, "bend": b.index})
    return marks


def mandrel_pieces(geom):
    """For supplier mandrel elbows: list of straight pieces and elbows (A->B),
    with the clocking between consecutive elbows."""
    pieces = []
    bends = geom.bends
    ins_in = [b.inside_in for b in bends]
    ins_out = [b.inside_out for b in bends]
    axes = [None] + [geom.straights[i].d for i in range(1, len(bends))]
    rots = _rotation_list(ins_in, ins_out, axes) if bends else []
    for j, s in enumerate(geom.straights):
        pieces.append({"kind": "straight", "label": f"S{j}", "length_mm": s.length})
        if j < len(bends):
            b = bends[j]
            pieces.append({"kind": "elbow", "label": f"E{b.index}",
                           "angle_deg": math.degrees(b.angle), "clr_mm": b.radius,
                           "arc_mm": b.arc_cl, "clock_deg": rots[j]})
    return pieces
