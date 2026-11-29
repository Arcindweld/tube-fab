"""Scale drawings in millimetres, laid out onto 1:1 PDF pages (with tiling)
or written to DXF.

A Drawing is a list of primitives in mm.  ``layout_full_scale`` packs
drawings onto landscape Letter pages at exactly 1:1; drawings wider or taller
than the printable area are split into overlapping tiles with alignment
crosses so they can be taped together.
"""
from .pdfwriter import PDF, LETTER_LAND, PT_PER_MM, text_width
from .dxfwriter import DXF

BLACK = (0, 0, 0)
BLUE = (0.05, 0.3, 0.85)
RED = (0.85, 0.1, 0.1)
GREY = (0.55, 0.55, 0.55)
AMBER = (0.9, 0.55, 0.0)
GREEN = (0.1, 0.55, 0.2)


class Drawing:
    def __init__(self, title=""):
        self.title = title
        self.items = []

    def poly(self, pts, color=BLACK, width=0.35, dash=None, closed=False, layer="CUT"):
        self.items.append(("poly", list(pts), color, width, dash, closed, layer))

    def line(self, p1, p2, **kw):
        self.poly([p1, p2], **kw)

    def text(self, x, y, s, size_pt=8, color=BLACK, align="left", bold=False, layer="TEXT"):
        self.items.append(("text", x, y, s, size_pt, color, align, bold, layer))

    def bbox(self):
        xs, ys = [], []
        for it in self.items:
            if it[0] == "poly":
                xs += [p[0] for p in it[1]]; ys += [p[1] for p in it[1]]
            else:
                x, y, s, size = it[1], it[2], it[3], it[4]
                w = text_width(s, size) / PT_PER_MM
                xa = x - w / 2 if it[6] == "center" else (x - w if it[6] == "right" else x)
                xs += [xa, xa + w]; ys += [y, y + size / PT_PER_MM]
        if not xs:
            return (0, 0, 0, 0)
        return min(xs), min(ys), max(xs), max(ys)


def _draw_items(page, d, ox, oy, clip=None):
    """Draw drawing d with its mm origin at page point (ox, oy)."""
    if clip:
        page.save(); page.clip_rect(*clip)
    for it in d.items:
        if it[0] == "poly":
            _, pts, col, w, dash, closed, _l = it
            page.stroke_rgb(*col); page.width(w * PT_PER_MM)
            page.dash(*(dash if dash else (None, None)))
            page.polyline([(ox + x * PT_PER_MM, oy + y * PT_PER_MM) for x, y in pts], closed)
        else:
            _, x, y, s, size, col, align, bold, _l = it
            page.fill_rgb(*col)
            page.text(ox + x * PT_PER_MM, oy + y * PT_PER_MM, s, size, bold, align)
    page.dash(None, None)
    if clip:
        page.restore()


def scale_bar(page, x, y):
    """4 in and 100 mm check bars (exact) - measure after printing."""
    page.stroke_rgb(0, 0, 0); page.fill_rgb(0, 0, 0); page.width(0.6)
    L = 4 * 72.0
    page.line(x, y, x + L, y)
    for i in range(5):
        page.line(x + i * 72, y, x + i * 72, y + (6 if i in (0, 4) else 4))
        page.text(x + i * 72, y + 7, f"{i}", 6, align="center")
    page.text(x + L + 4, y - 1, "4.000 in - must measure exactly 4 in", 6.5, bold=True)
    y2 = y - 18
    Lm = 100 * PT_PER_MM
    page.line(x, y2, x + Lm, y2)
    for i in range(11):
        page.line(x + i * 10 * PT_PER_MM, y2, x + i * 10 * PT_PER_MM, y2 + (6 if i in (0, 10) else 3))
    page.text(x, y2 + 7, "0", 6, align="center")
    page.text(x + Lm, y2 + 7, "100", 6, align="center")
    page.text(x + Lm + 4, y2 - 1, "100 mm - must measure exactly 100 mm", 6.5, bold=True)


def layout_full_scale(drawings, title, header_note, margin_pt=36.0, gap_mm=6.0,
                      overlap_mm=12.7):
    pdf = PDF(title)
    W, H = LETTER_LAND
    top_reserved = 64.0         # header + scale bars
    avail_w = (W - 2 * margin_pt) / PT_PER_MM
    avail_h = (H - 2 * margin_pt - top_reserved) / PT_PER_MM
    pages = []                   # list of [ (drawing, ox_mm, oy_mm, clip_mm or None, label) ]
    cur, cur_y = [], avail_h
    for d in drawings:
        x0, y0, x1, y1 = d.bbox()
        dw, dh = x1 - x0, y1 - y0
        if dw <= avail_w and dh <= avail_h:
            if dh > cur_y:
                pages.append(cur); cur, cur_y = [], avail_h
            cur.append((d, -x0, cur_y - dh - y0, None, ""))
            cur_y -= dh + gap_mm
            continue
        # tile: step = avail - overlap
        sx = avail_w - overlap_mm; sy = avail_h - overlap_mm
        nx = max(1, int((dw - overlap_mm) // sx + (1 if (dw - overlap_mm) % sx > 1e-6 else 0)))
        ny = max(1, int((dh - overlap_mm) // sy + (1 if (dh - overlap_mm) % sy > 1e-6 else 0)))
        if cur:
            pages.append(cur); cur, cur_y = [], avail_h
        for iy in range(ny):
            for ix in range(nx):
                cx0 = x0 + ix * sx; cy0 = y0 + iy * sy
                cw = min(avail_w, x1 - cx0); ch = min(avail_h, y1 - cy0)
                label = f"{d.title}: tile {iy * nx + ix + 1} of {nx * ny} (row {iy + 1}, col {ix + 1}) " \
                        f"- overlap {overlap_mm:.1f} mm, align the + marks"
                pages.append([(d, -cx0, avail_h - ch - cy0, (cx0, cy0, cw, ch), label)])
    if cur:
        pages.append(cur)
    n = len(pages)
    for pi, items in enumerate(pages, start=1):
        p = pdf.page(LETTER_LAND)
        p.fill_rgb(0, 0, 0)
        p.text(margin_pt, H - margin_pt + 8, f"{title}", 10, bold=True)
        p.text(W - margin_pt, H - margin_pt + 8, f"Sheet {pi} of {n}", 9, align="right")
        p.text(margin_pt, H - margin_pt - 4, header_note, 7)
        scale_bar(p, margin_pt, H - margin_pt - 26)
        base_x, base_y = margin_pt, margin_pt
        for d, ox, oy, clip, label in items:
            if clip:
                cx0, cy0, cw, ch = clip
                cpx = base_x + (cx0 + ox) * PT_PER_MM
                cpy = base_y + (cy0 + oy) * PT_PER_MM
                _draw_items(p, d, base_x + ox * PT_PER_MM, base_y + oy * PT_PER_MM,
                            clip=(cpx, cpy, cw * PT_PER_MM, ch * PT_PER_MM))
                p.stroke_rgb(*GREY); p.width(0.4); p.dash(3, 2)
                p.rect(cpx, cpy, cw * PT_PER_MM, ch * PT_PER_MM)
                p.dash(None, None)
                _tile_crosses(p, d, ox, oy, clip, base_x, base_y, overlap_mm)
                p.fill_rgb(0, 0, 0)
                p.text(margin_pt, margin_pt - 14, label, 7)
            else:
                _draw_items(p, d, base_x + ox * PT_PER_MM, base_y + oy * PT_PER_MM)
    return pdf


def _tile_crosses(p, d, ox, oy, clip, bx, by, ov):
    """Alignment crosses at a fixed 25 mm grid inside the overlap bands."""
    cx0, cy0, cw, ch = clip
    p.stroke_rgb(0, 0, 0); p.width(0.5)
    g = 25.0
    import math
    xs = [cx0 + ov / 2, cx0 + cw - ov / 2]
    ys = [math.floor(cy0 / g) * g + k * g for k in range(int(ch / g) + 3)]
    for x in xs:
        for y in ys:
            if cy0 + 2 <= y <= cy0 + ch - 2:
                px = bx + (x + ox) * PT_PER_MM; py = by + (y + oy) * PT_PER_MM
                p.line(px - 6, py, px + 6, py); p.line(px, py - 6, px, py + 6)


def drawings_to_dxf(drawings, units="mm", gap_mm=15.0):
    """All drawings in one DXF, stacked vertically, true size."""
    k = 1.0 if units == "mm" else 1 / 25.4
    dxf = DXF(units)
    y_off = 0.0
    for d in drawings:
        x0, y0, x1, y1 = d.bbox()
        dy = y_off - y0
        for it in d.items:
            if it[0] == "poly":
                _, pts, col, w, dash, closed, layer = it
                dxf.polyline([((x - x0) * k, (y + dy) * k) for x, y in pts], closed, layer)
            else:
                _, x, y, s, size, col, align, bold, layer = it
                hmm = size / PT_PER_MM * 0.7
                w = text_width(s, size) / PT_PER_MM
                xa = x - w / 2 if align == "center" else (x - w if align == "right" else x)
                dxf.text(((xa - x0) * k, (y + dy) * k), s, hmm * k, layer)
        y_off += (y1 - y0) + gap_mm
    dxf.layer("CUT", 1); dxf.layer("SCRIBE", 5); dxf.layer("TEXT", 7)
    dxf.layer("REF", 8); dxf.layer("SLOT", 1)
    return dxf
