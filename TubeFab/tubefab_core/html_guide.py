"""Offline HTML shop guide: one self-contained file with job prep, a card per
tube (drawing, ends, bend table, marks, steps), assembly steps and a progress
checklist saved in the browser (works offline, phone-friendly)."""
import html
import json
import math

from .units import inch, fmt_len
from . import marks as MK

CSS = """
*{box-sizing:border-box}body{font:15px/1.45 system-ui,Segoe UI,Arial,sans-serif;margin:0;color:#1b1f24;background:#f4f5f7}
header{background:#1b1f24;color:#fff;padding:14px 18px;position:sticky;top:0;z-index:2}
header h1{font-size:18px;margin:0}header small{opacity:.75}
nav{display:flex;gap:6px;flex-wrap:wrap;margin-top:8px}nav a{color:#fff;background:#3a414b;padding:4px 9px;border-radius:4px;text-decoration:none;font-size:13px}
main{max-width:1000px;margin:auto;padding:12px}
section{background:#fff;border-radius:8px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 2px #0002}
h2{font-size:17px;margin:0 0 8px}h3{font-size:15px;margin:12px 0 6px}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{border-bottom:1px solid #e3e5e8;padding:4px 6px;text-align:left}
th{background:#eef1f5}td.n{text-align:right;font-variant-numeric:tabular-nums}
.warn{color:#a35a00}.err{color:#b00020}.ok{color:#1d7a35}
.check{display:flex;gap:8px;align-items:flex-start;padding:6px 0;border-bottom:1px dashed #e3e5e8}
.check input{width:20px;height:20px;margin-top:2px}.done{opacity:.55;text-decoration:line-through}
svg{width:100%;height:auto;background:#fbfbfc;border:1px solid #e3e5e8;border-radius:4px}
.prog{height:8px;background:#e3e5e8;border-radius:4px;overflow:hidden}.prog div{height:100%;background:#1d7a35;width:0}
@media(max-width:600px){table{font-size:12px}th,td{padding:3px}}
@media print{header{position:static}nav,.prog{display:none}}
"""

JS = """
const KEY='tubefab:'+document.body.dataset.job;
let st={};try{st=JSON.parse(localStorage.getItem(KEY)||'{}')}catch(e){}
function save(){try{localStorage.setItem(KEY,JSON.stringify(st))}catch(e){}}
function upd(){const all=[...document.querySelectorAll('.check input')];const d=all.filter(c=>c.checked).length;
document.querySelectorAll('.prog div').forEach(p=>p.style.width=(all.length?100*d/all.length:0)+'%');
document.getElementById('pct').textContent=d+' / '+all.length+' done'}
document.querySelectorAll('.check input').forEach(c=>{c.checked=!!st[c.id];c.parentElement.classList.toggle('done',c.checked);
c.addEventListener('change',()=>{st[c.id]=c.checked;c.parentElement.classList.toggle('done',c.checked);save();upd()})});
document.querySelectorAll('textarea[data-k]').forEach(t=>{t.value=st[t.dataset.k]||'';t.addEventListener('input',()=>{st[t.dataset.k]=t.value;save()})});
upd();
"""


def _e(s):
    return html.escape(str(s))


def _L(v, u):
    return f"{inch(v):.3f} in / {v:.1f} mm" if u == "in" else f"{v:.1f} mm / {inch(v):.3f} in"


def _svg_blank(res, w=960, h=170):
    """Developed blank schematic (station left->right, theta bottom->top)."""
    L = max(res.blank_mm, 1.0)
    pad = 24
    sx = (w - 2 * pad) / L
    sy = (h - 2 * pad) / (2 * math.pi)
    X = lambda st: pad + st * sx
    Y = lambda th: h - pad - (th % (2 * math.pi)) * sy
    dev = MK.developed_marks(res)
    parts = [f'<svg viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">',
             f'<rect x="{X(0):.1f}" y="{pad}" width="{L * sx:.1f}" height="{h - 2 * pad}" fill="#fff" stroke="#bbb"/>']
    for b in res.geom.bends:
        x0, x1 = X(b.stock_start - res.z_a), X(b.stock_end - res.z_a)
        parts.append(f'<rect x="{x0:.1f}" y="{pad}" width="{x1 - x0:.1f}" height="{h - 2 * pad}" fill="#f2b13322"/>')
        parts.append(f'<text x="{(x0 + x1) / 2:.1f}" y="{pad - 6}" font-size="11" text-anchor="middle" fill="#a35a00">B{b.index} {math.degrees(b.angle):.1f}&#176;</text>')
    colors = {"cutpath": "#1a56db", "outline": "#1d7a35", "bend": "#a35a00", "clamp": "#7a3db8",
              "datum": "#1a56db", "feature": "#b00020"}
    for layer, col in colors.items():
        for pl in dev.get(layer, []):
            pts = sorted(pl, key=lambda p: p[1] % (2 * math.pi)) if layer == "cutpath" else pl
            d = " ".join(f"{X(s):.1f},{Y(t):.1f}" for s, t in pts)
            parts.append(f'<polyline points="{d}" fill="none" stroke="{col}" stroke-width="1.4"/>')
    for t, lbl in ((0, "T0"), (math.pi / 2, "T90"), (math.pi, "T180"), (1.5 * math.pi, "T270")):
        parts.append(f'<text x="4" y="{Y(t) + 4:.1f}" font-size="10" fill="#555">{lbl}</text>')
    parts.append(f'<text x="{X(0):.1f}" y="{h - 6}" font-size="11">END A</text>'
                 f'<text x="{X(L):.1f}" y="{h - 6}" font-size="11" text-anchor="end">END B</text></svg>')
    return "".join(parts)


def build_guide(sol, sticks=None, path=None):
    st = sol.project.settings
    u = st.units
    res = [sol.results[t] for t in sol.order]
    job = st.job_name
    h = [f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
         f'<title>{_e(job)} - shop guide</title><style>{CSS}</style></head><body data-job="{_e(job)}">']
    h.append(f'<header><h1>{_e(job)} - shop guide</h1><small>TubeFab - lengths {"in / mm" if u == "in" else "mm / in"} - '
             f'<span id="pct"></span></small><div class="prog"><div></div></div><nav>'
             '<a href="#prep">Prep</a><a href="#cut">Cut list</a>'
             + "".join(f'<a href="#t-{_e(r.tube.id)}">{_e(r.tube.id)}</a>' for r in res)
             + '<a href="#asm">Assembly</a><a href="#notes">Notes</a></nav></header><main>')
    # prep
    h.append('<section id="prep"><h2>Job preparation</h2>')
    for i, s in enumerate([
        "Print the 1:1 wrap PDF at 100 % and check the 4 in and 100 mm bars.",
        "Confirm die calibration (springback, CLR) for every die used.",
        "Pull stock per the cut list / stock layout.",
        "Scribe a full-length T0 line on every blank before bending."], 1):
        h.append(f'<label class="check"><input type="checkbox" id="prep{i}"><span>{_e(s)}</span></label>')
    errs = [i for i in sol.issues if i.severity == "error"]
    warns = [i for i in sol.issues if i.severity == "warning"]
    if errs or warns:
        h.append("<h3>Design check</h3><ul>")
        for i in errs + warns:
            h.append(f'<li class="{"err" if i.severity == "error" else "warn"}">{_e(i.tube_id)} {_e(i.code)}: {_e(i.message)}</li>')
        h.append("</ul>")
    h.append("</section>")
    # cut list
    h.append('<section id="cut"><h2>Cut list</h2><table><tr><th>Tube</th><th>Name</th><th>Blank</th><th>OD x wall</th>'
             '<th>END A</th><th>END B</th><th>Bends</th><th>Step</th></tr>')
    for r in res:
        h.append(f'<tr><td>{_e(r.tube.id)}</td><td>{_e(r.tube.name)}</td><td class="n">{_L(r.blank_mm, u)}</td>'
                 f'<td>{inch(r.tube.od_mm):.3f} x {inch(r.tube.wall_mm):.3f}</td><td>{_e(r.cut_a.kind)}</td>'
                 f'<td>{_e(r.cut_b.kind)}</td><td>{len(r.geom.bends)}</td><td>{r.step}</td></tr>')
    h.append("</table>")
    if sticks:
        h.append("<h3>Stock layout</h3><table><tr><th>Stick</th><th>Parts</th><th>Drop</th></tr>")
        for i, s in enumerate(sticks, 1):
            h.append(f'<tr><td>{i}</td><td>{", ".join(_e(p[0]) for p in s.parts)}</td><td class="n">{_L(s.drop_mm, u)}</td></tr>')
        h.append("</table>")
    h.append("</section>")
    # tubes
    for r in res:
        t = r.tube
        tid = _e(t.id)
        h.append(f'<section id="t-{tid}"><h2>{tid} {_e(t.name)}</h2>'
                 f'<p><b>Blank {_L(r.blank_mm, u)}</b> - {inch(t.od_mm):.3f} x {inch(t.wall_mm):.3f} in {_e(t.material)} - step {r.step}</p>')
        h.append(_svg_blank(r))
        h.append("<h3>Ends</h3><table><tr><th>End</th><th>Cut</th><th>Depth</th><th>Notcher</th></tr>")
        for c in (r.cut_a, r.cut_b):
            n = c.notcher
            notch = (f'{inch(n["hole_saw_mm"]):.3f}" saw, {n["included_deg"]:.1f}&#176;, offset {_L(n["offset_mm"], u)}' if n else "-")
            h.append(f'<tr><td>END {c.end}</td><td>{_e(c.kind)} {_e("+".join(c.hosts))}</td>'
                     f'<td class="n">{_L(c.depth_mm, u) if c.kind != "square" else "-"}</td><td>{notch}</td></tr>')
        h.append("</table>")
        if r.rows:
            h.append(f'<h3>Bends - feed {_e(r.feed)}</h3><table><tr><th>#</th><th>Feed</th><th>Rotate</th><th>Angle</th>'
                     '<th>Set to</th><th>CLR</th><th>Clamp face</th></tr>')
            for b in r.rows:
                rot = "0 (datum)" if b.seq == 1 else f'{abs(b.rotate_deg):.1f} {"CW" if b.rotate_deg >= 0 else "CCW"}'
                h.append(f'<tr><td>B{b.bend}</td><td class="n">{_L(b.feed_mm, u)}</td><td>{rot}</td>'
                         f'<td class="n">{b.angle_deg:.1f}</td><td class="n">{b.set_deg:.1f}</td>'
                         f'<td class="n">{_L(b.clr_mm, u)}</td><td class="n">{_L(b.clamp_face_from_lead_mm, u)}</td></tr>')
            h.append("</table>")
        steps = [f"Saw to {fmt_len(r.blank_mm, u)}, deburr, scribe T0."]
        if r.rows:
            steps += ["Mark bend starts from the table.", f"Bend feeding {r.feed}; check each finished angle."]
        for c in (r.cut_a, r.cut_b):
            if c.kind != "square":
                steps.append(f"END {c.end}: template {t.id}-{c.end} (or notcher), cut, deburr.")
        if r.landings:
            steps.append("Mark landing outlines for: " + ", ".join(L["branch"] for L in r.landings))
        h.append("<h3>Steps</h3>")
        for i, s in enumerate(steps, 1):
            h.append(f'<label class="check"><input type="checkbox" id="{tid}-s{i}"><span>{_e(s)}</span></label>')
        h.append(f'<textarea data-k="note-{tid}" rows="2" style="width:100%" placeholder="Notes for {tid}"></textarea></section>')
    # assembly
    h.append('<section id="asm"><h2>Assembly</h2>')
    steps = {}
    for r in res:
        steps.setdefault(r.step, []).append(r)
    for k in sorted(steps):
        names = ", ".join(r.tube.id for r in steps[k])
        lands = []
        for r in steps[k]:
            for c in (r.cut_a, r.cut_b):
                if c.hosts:
                    lands.append(f"{r.tube.id} END {c.end} to {'+'.join(c.hosts)}")
        txt = f"Step {k}: fit {names}" + (f" ({'; '.join(lands)})" if lands else " (base)")
        h.append(f'<label class="check"><input type="checkbox" id="asm{k}"><span>{_e(txt)}</span></label>')
    h.append('</section><section id="notes"><h2>Notes</h2><textarea data-k="job-notes" rows="5" style="width:100%"></textarea></section>')
    h.append(f"</main><script>{JS}</script></body></html>")
    out = "".join(h)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(out)
    return out
