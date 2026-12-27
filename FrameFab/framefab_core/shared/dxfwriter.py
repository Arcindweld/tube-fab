# Copied from TubeFab/tubefab_core by tools/sync_shared.py - edit it there.
"""Minimal AutoCAD R12 ASCII DXF writer (LINE, POLYLINE, TEXT on layers).

R12 opens everywhere (Fusion, LightBurn, SheetCam, Inkscape, CAD/CAM).
Coordinates are written in the unit chosen by the caller ($INSUNITS is set
for readers that honour it: 1 = inches, 4 = millimetres).
"""


class DXF:
    def __init__(self, units="mm"):
        self.units = units
        self.ents = []
        self.layers = {}

    def layer(self, name, color=7):
        self.layers.setdefault(name, color)
        return name

    def line(self, p1, p2, layer="0"):
        self.layer(layer)
        self.ents.append(("LINE", layer, p1, p2))

    def polyline(self, pts, closed=False, layer="0"):
        self.layer(layer)
        self.ents.append(("POLY", layer, list(pts), closed))

    def text(self, p, s, height, layer="TEXT", rot=0.0):
        self.layer(layer)
        self.ents.append(("TEXT", layer, p, s, height, rot))

    def to_string(self):
        o = []
        a = o.append

        def g(code, val):
            a(f"{code}\n{val}")

        g(0, "SECTION"); g(2, "HEADER")
        g(9, "$ACADVER"); g(1, "AC1009")
        g(9, "$INSUNITS"); g(70, 1 if self.units == "in" else 4)
        g(0, "ENDSEC")
        g(0, "SECTION"); g(2, "TABLES")
        g(0, "TABLE"); g(2, "LAYER"); g(70, len(self.layers) + 1)
        for name, col in [("0", 7)] + [(k, v) for k, v in self.layers.items() if k != "0"]:
            g(0, "LAYER"); g(2, name); g(70, 0); g(62, col); g(6, "CONTINUOUS")
        g(0, "ENDTAB"); g(0, "ENDSEC")
        g(0, "SECTION"); g(2, "ENTITIES")
        for e in self.ents:
            if e[0] == "LINE":
                _, ly, p1, p2 = e
                g(0, "LINE"); g(8, ly)
                g(10, f"{p1[0]:.6f}"); g(20, f"{p1[1]:.6f}"); g(30, "0.0")
                g(11, f"{p2[0]:.6f}"); g(21, f"{p2[1]:.6f}"); g(31, "0.0")
            elif e[0] == "POLY":
                _, ly, pts, closed = e
                g(0, "POLYLINE"); g(8, ly); g(66, 1); g(10, "0.0"); g(20, "0.0"); g(30, "0.0")
                g(70, 1 if closed else 0)
                for x, y in pts:
                    g(0, "VERTEX"); g(8, ly); g(10, f"{x:.6f}"); g(20, f"{y:.6f}"); g(30, "0.0")
                g(0, "SEQEND"); g(8, ly)
            else:
                _, ly, p, s, h, rot = e
                g(0, "TEXT"); g(8, ly); g(10, f"{p[0]:.6f}"); g(20, f"{p[1]:.6f}"); g(30, "0.0")
                g(40, f"{h:.4f}"); g(1, s.replace("°", "%%d")); g(50, f"{rot:.3f}")
        g(0, "ENDSEC"); g(0, "EOF")
        return "\n".join(o) + "\n"

    def save(self, path):
        with open(path, "w", encoding="ascii", errors="replace", newline="\r\n") as f:
            f.write(self.to_string())
