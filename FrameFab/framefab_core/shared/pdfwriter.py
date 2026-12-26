# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""Minimal dependency-free vector PDF writer (lines, polygons, text).

Units are PDF points (1/72 in) with the origin at the bottom-left of the
page.  Pages are written with no scaling, so geometry drawn at 72 pt/in
prints at true size when the user prints at 100 % / "actual size".
"""
import zlib

PT_PER_IN = 72.0
PT_PER_MM = 72.0 / 25.4
LETTER = (612.0, 792.0)
LETTER_LAND = (792.0, 612.0)

_HELV = [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278,
         556, 556, 556, 556, 556, 556, 556, 556, 556, 556, 278, 278, 584, 584, 584, 556,
         1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667, 556, 833, 722, 778,
         667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556,
         333, 556, 556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556,
         556, 556, 333, 500, 278, 556, 500, 722, 500, 500, 500, 334, 260, 334, 584]


def text_width(s, size, bold=False):
    w = 0
    for ch in s:
        o = ord(ch)
        w += _HELV[o - 32] if 32 <= o <= 126 else (400 if ch == "°" else 556)
    return w * size / 1000.0 * (1.06 if bold else 1.0)


def _esc(s):
    b = s.encode("cp1252", errors="replace")
    out = bytearray()
    for c in b:
        if c in (0x28, 0x29, 0x5C):
            out += b"\\" + bytes([c])
        elif c < 32 or c > 126:
            out += b"\\%03o" % c
        else:
            out.append(c)
    return out.decode("latin-1")


def _n(v):
    s = f"{v:.3f}".rstrip("0").rstrip(".")
    return s if s not in ("-0", "") else "0"


class Page:
    def __init__(self, size=LETTER):
        self.w, self.h = size
        self.ops = []

    # state -------------------------------------------------------------
    def stroke_rgb(self, r, g, b):
        self.ops.append(f"{_n(r)} {_n(g)} {_n(b)} RG")

    def fill_rgb(self, r, g, b):
        self.ops.append(f"{_n(r)} {_n(g)} {_n(b)} rg")

    def width(self, w):
        self.ops.append(f"{_n(w)} w")

    def dash(self, on=None, off=None):
        self.ops.append(f"[{_n(on)} {_n(off)}] 0 d" if on else "[] 0 d")

    def save(self):
        self.ops.append("q")

    def restore(self):
        self.ops.append("Q")

    def clip_rect(self, x, y, w, h):
        self.ops.append(f"{_n(x)} {_n(y)} {_n(w)} {_n(h)} re W n")

    # shapes ------------------------------------------------------------
    def line(self, x1, y1, x2, y2):
        self.ops.append(f"{_n(x1)} {_n(y1)} m {_n(x2)} {_n(y2)} l S")

    def polyline(self, pts, closed=False, fill=False):
        if len(pts) < 2:
            return
        seg = [f"{_n(pts[0][0])} {_n(pts[0][1])} m"]
        seg += [f"{_n(x)} {_n(y)} l" for x, y in pts[1:]]
        if closed:
            seg.append("h")
        seg.append("b" if fill else ("s" if closed else "S"))
        self.ops.append(" ".join(seg))

    def rect(self, x, y, w, h, fill=False, stroke=True):
        op = "B" if (fill and stroke) else ("f" if fill else "S")
        self.ops.append(f"{_n(x)} {_n(y)} {_n(w)} {_n(h)} re {op}")

    def text(self, x, y, s, size=9, bold=False, align="left", rot=0):
        if align == "center":
            x -= text_width(s, size, bold) / 2
        elif align == "right":
            x -= text_width(s, size, bold)
        font = "F2" if bold else "F1"
        if rot:
            import math
            c, sn = math.cos(math.radians(rot)), math.sin(math.radians(rot))
            tm = f"{_n(c)} {_n(sn)} {_n(-sn)} {_n(c)} {_n(x)} {_n(y)} Tm"
        else:
            tm = f"1 0 0 1 {_n(x)} {_n(y)} Tm"
        self.ops.append(f"BT /{font} {_n(size)} Tf {tm} ({_esc(s)}) Tj ET")


class PDF:
    def __init__(self, title="TubeFab"):
        self.pages = []
        self.title = title

    def page(self, size=LETTER):
        p = Page(size)
        self.pages.append(p)
        return p

    def to_bytes(self):
        objs = []

        def add(b):
            objs.append(b)
            return len(objs)

        f1 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
        f2 = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
        pages_id = len(objs) + 1 + 2 * len(self.pages) + 1
        kids = []
        for p in self.pages:
            data = zlib.compress("\n".join(p.ops).encode("latin-1"))
            cid = add(b"<< /Length %d /Filter /FlateDecode >>\nstream\n" % len(data) + data
                      + b"\nendstream")
            pid = add((f"<< /Type /Page /Parent {pages_id} 0 R /MediaBox [0 0 {_n(p.w)} {_n(p.h)}] "
                       f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R >> >> "
                       f"/Contents {cid} 0 R >>").encode())
            kids.append(pid)
        info = add(f"<< /Title ({_esc(self.title)}) /Producer (Arc Industries fab tools) >>".encode("latin-1"))
        pid = add((f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] "
                   f"/Count {len(kids)} >>").encode())
        assert pid == pages_id
        cat = add(f"<< /Type /Catalog /Pages {pages_id} 0 R "
                  f"/ViewerPreferences << /PrintScaling /None >> >>".encode())
        out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
        offs = []
        for i, b in enumerate(objs, start=1):
            offs.append(len(out))
            out += b"%d 0 obj\n" % i + b + b"\nendobj\n"
        x = len(out)
        out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
        for o in offs:
            out += b"%010d 00000 n \n" % o
        out += (b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n"
                % (len(objs) + 1, cat, info, x))
        return bytes(out)

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.to_bytes())
