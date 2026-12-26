# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""Page writer shared by the shop PDFs: headings, paragraphs, tables (inches and mm)."""
from .pdfwriter import LETTER, text_width
from .units import inch

M = 40.0  # page margin, pt


def L2(v_mm, primary="in"):
    """Table cell, both units: '12.500 / 317.5'."""
    if primary == "in":
        return f"{inch(v_mm):.3f} / {v_mm:.1f}"
    return f"{v_mm:.1f} / {inch(v_mm):.3f}"


class Writer:
    def __init__(self, pdf, title, primary):
        self.pdf, self.title, self.primary = pdf, title, primary
        self.p = None
        self.y = 0
        self.pageno = 0

    def new_page(self, heading=None):
        self.p = self.pdf.page(LETTER)
        self.pageno += 1
        W_, H_ = LETTER
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, H_ - M + 10, self.title, 8)
        self.p.text(W_ - M, H_ - M + 10, f"page {self.pageno}", 8, align="right")
        self.p.stroke_rgb(0, 0, 0); self.p.width(0.5)
        self.p.line(M, H_ - M + 6, W_ - M, H_ - M + 6)
        self.y = H_ - M - 8
        if heading:
            self.h1(heading)

    def need(self, h):
        if self.y - h < M:
            self.new_page()

    def h1(self, s):
        self.need(24)
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, self.y - 14, s, 14, bold=True)
        self.y -= 24

    def h2(self, s):
        self.need(18)
        self.p.fill_rgb(0, 0, 0)
        self.p.text(M, self.y - 10, s, 10.5, bold=True)
        self.y -= 16

    def para(self, s, size=8, bold=False, color=(0, 0, 0)):
        maxw = LETTER[0] - 2 * M
        words, line = s.split(" "), ""
        lines = []
        for w in words:
            t = (line + " " + w).strip()
            if text_width(t, size, bold) > maxw and line:
                lines.append(line); line = w
            else:
                line = t
        if line:
            lines.append(line)
        for ln in lines:
            self.need(size + 3)
            self.p.fill_rgb(*color)
            self.p.text(M, self.y - size, ln, size, bold)
            self.y -= size + 2.5
        self.y -= 2

    def table(self, cols, rows, size=7.0, widths=None, cell_color=None):
        """cols: list of (header, rel_width, align).  cell_color(col, value) -> rgb or None."""
        tw = LETTER[0] - 2 * M
        tot = sum(c[1] for c in cols)
        ws = [tw * c[1] / tot for c in cols]
        rh = size + 5

        def header():
            self.need(rh * 2)
            self.p.fill_rgb(0.88, 0.9, 0.94)
            self.p.rect(M, self.y - rh, tw, rh, fill=True, stroke=False)
            self.p.fill_rgb(0, 0, 0)
            x = M
            for (h, _, al), w in zip(cols, ws):
                self._cell(x, w, h, size, al, True)
                x += w
            self.y -= rh

        header()
        for i, r in enumerate(rows):
            if self.y - rh < M:
                self.new_page(); header()
            if i % 2:
                self.p.fill_rgb(0.96, 0.96, 0.96)
                self.p.rect(M, self.y - rh, tw, rh, fill=True, stroke=False)
            self.p.fill_rgb(0, 0, 0)
            x = M
            for ci, ((h, _, al), w, v) in enumerate(zip(cols, ws, r)):
                col = cell_color(ci, v) if cell_color else None
                self.p.fill_rgb(*(col or (0, 0, 0)))
                self._cell(x, w, str(v), size, al, bool(col))
                x += w
            self.p.fill_rgb(0, 0, 0)
            self.y -= rh
        self.p.stroke_rgb(0.6, 0.6, 0.6); self.p.width(0.4)
        self.p.line(M, self.y, M + tw, self.y)
        self.y -= 6

    def _cell(self, x, w, s, size, al, bold):
        while s and text_width(s, size, bold) > w - 4:
            s = s[:-1]
        yy = self.y - size - 1.5
        if al == "right":
            self.p.text(x + w - 2, yy, s, size, bold, "right")
        elif al == "center":
            self.p.text(x + w / 2, yy, s, size, bold, "center")
        else:
            self.p.text(x + 2, yy, s, size, bold)
