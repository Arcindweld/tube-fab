/* TubeFab standalone UI.  Talks only to the local TubeFab server (same origin). */
"use strict";

const TOKEN = new URLSearchParams(location.search).get("t") || "";
const $ = id => document.getElementById(id);
const MM_IN = 25.4;
let META = null, FRAME = null, SCAN = null, BUSY = false, HAVE_CAGE = false;
let ORIENT = null;            // { up, fwd } unit vectors in scan coordinates
let PICKING = false;

async function api(path, body, raw) {
  const opt = { method: (body === undefined && !raw) ? "GET" : "POST", headers: { "X-TubeFab-Token": TOKEN } };
  if (raw) { opt.body = raw.data; opt.headers["X-Filename"] = raw.name; opt.headers["Content-Type"] = "application/octet-stream"; }
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers["Content-Type"] = "application/json"; }
  const r = await fetch(path, opt);
  const j = await r.json().catch(() => ({ error: `HTTP ${r.status}` }));
  if (!r.ok || j.error) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

const fmt = (mm, d = 1) => `${(mm / MM_IN).toFixed(d === 0 ? 1 : 2)} in / ${mm.toFixed(d === 0 ? 0 : 1)} mm`;
function status(msg, bad) { const s = $("status"); s.textContent = msg; s.style.color = bad ? "var(--red)" : ""; }
function opt(sel, items, val) {
  sel.innerHTML = "";
  for (const it of items) {
    const o = document.createElement("option");
    o.value = it.value ?? it; o.textContent = it.label ?? it; sel.appendChild(o);
  }
  if (val !== undefined) sel.value = val;
}

async function boot() {
  if (!TOKEN) { status("Open TubeFab from the app, not by typing the address.", true); return; }
  try { Viewer.init($("view")); } catch (e) { status("3D view unavailable: " + e.message, true); }
  META = await api("/api/meta");
  $("ver").textContent = "v" + META.version;
  $("expdir").textContent = META.export_dir;
  opt($("pack"), META.purposes.map(p => ({ value: p.id, label: p.label + (p.confidence === "partial" ? " (partial)" : "") })), "fd-pro-2026");
  opt($("unit"), [{ value: "auto", label: "auto" }].concat(META.units.map(u => ({ value: u, label: u }))));
  opt($("mat"), META.materials);
  await restore();
  wire();
  setInterval(() => api("/api/beat", {}).catch(() => status("TubeFab has stopped - start it again.", true)), 15000);
  api("/api/beat", {}).catch(() => {});
}

/* settings persist between runs (kept by TubeFab in its own settings file) */
const KEEP = ["pack", "level", "weight", "wunit", "drv", "seats", "gap", "mat", "stock", "job"];
function save() {
  const o = {}; for (const k of KEEP) o[k] = $(k).value; o.struct = $("struct").checked;
  api("/api/settings", o).catch(() => {});
}
async function restore() {
  try {
    const o = await api("/api/settings");
    for (const k of KEEP) if (o[k] != null && $(k)) $(k).value = o[k];
    if (o.struct != null) $("struct").checked = !!o.struct;
  } catch (e) {}
}

function wire() {
  const drop = $("drop");
  $("file").addEventListener("change", e => e.target.files[0] && loadFile(e.target.files[0]));
  drop.addEventListener("dragover", e => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", e => { e.preventDefault(); drop.classList.remove("over"); if (e.dataTransfer.files[0]) loadFile(e.dataTransfer.files[0]); });
  $("unit").addEventListener("change", async () => { await withBusy("Converting units", async () => showScan(await api("/api/units", { unit: $("unit").value }))); });
  $("o-auto").addEventListener("click", autoOrient);
  $("o-floor").addEventListener("click", () => setPicking(!PICKING));
  $("pickcancel").addEventListener("click", e => { e.preventDefault(); setPicking(false); });
  $("o-flipf").addEventListener("click", () => { setOrient(ORIENT.up, neg(ORIENT.fwd), true); });
  $("o-flipu").addEventListener("click", () => { setOrient(neg(ORIENT.up), ORIENT.fwd); });
  for (const b of document.querySelectorAll("table.rot button")) {
    b.addEventListener("click", () => { const [ax, deg] = b.dataset.r.split(","); rotateOrient(ax, +deg); });
  }
  for (const b of document.querySelectorAll(".orow.views button")) b.addEventListener("click", () => Viewer.view(b.dataset.v));
  Viewer.setLabel($("frontlabel"));
  Viewer.onClick(floorClick);
  document.addEventListener("keydown", e => { if (e.key === "Escape" && PICKING) setPicking(false); });
  for (const k of KEEP) $(k).addEventListener("change", save);
  $("struct").addEventListener("change", save);
  $("station").addEventListener("input", stationMoved);
  $("preview").addEventListener("click", () => generate(true));
  $("generate").addEventListener("click", () => generate(false));
  $("export").addEventListener("click", doExport);
  $("fit").addEventListener("click", e => { e.preventDefault(); Viewer.fit(); });
  $("about").addEventListener("click", e => { e.preventDefault(); $("modal").classList.remove("hidden"); });
  $("closemodal").addEventListener("click", () => $("modal").classList.add("hidden"));
  $("quit").addEventListener("click", async () => {
    try { await api("/api/quit", {}); } catch (e) {}
    window.close();                       // app windows opened by TubeFab can close themselves
    document.body.innerHTML = "<p style='padding:40px'>TubeFab has stopped. You can close this window.</p>";
  });
}

async function withBusy(msg, fn) {
  if (BUSY) return;
  BUSY = true; buttons();
  $("progress").classList.remove("hidden"); $("progmsg").textContent = msg; status(msg + "...");
  try { await fn(); status("Ready."); }
  catch (e) { status(e.message, true); alertBox(e.message); }
  finally { BUSY = false; buttons(); $("progress").classList.add("hidden"); }
}
function alertBox(m) { $("progmsg").textContent = m; }
function buttons() {
  const ok = !!SCAN && !BUSY;
  $("preview").disabled = !ok; $("generate").disabled = !ok; $("station").disabled = !SCAN;
  $("export").disabled = BUSY || !HAVE_CAGE;
}

async function loadFile(f) {
  const ext = "." + f.name.split(".").pop().toLowerCase();
  if (!META.exts.includes(ext)) { status(`Unsupported file ${ext} - use ${META.exts.join(", ")}`, true); return; }
  await withBusy(`Reading ${f.name} (${(f.size / 1048576).toFixed(1)} MB)`, async () => {
    const data = await f.arrayBuffer();
    showScan(await api("/api/scan", undefined, { data, name: f.name }));
  });
}

function showScan(s) {
  SCAN = s; HAVE_CAGE = false;
  $("empty").classList.add("hidden"); $("results").classList.add("hidden"); $("exportbox").classList.add("hidden");
  $("legend").classList.add("hidden");
  const i = s.info, sz = i.size_mm;
  $("scaninfo").innerHTML = `<b>${esc(i.file)}</b><br>${i.points.toLocaleString()} points &middot; units <b>${i.unit}</b>` +
    (i.unit !== i.unit_guess ? ` (guess ${i.unit_guess})` : " (guessed from size)") +
    `<br><span id="dims">-</span>`;
  $("scaninfo").classList.remove("hidden"); $("unitrow").classList.remove("hidden");
  $("dropmsg").innerHTML = `Open a different scan<br><small>${META.exts.join(" ")}</small>`;
  Viewer.setPoints(s.points.data, s.points.n, s.points.center);
  Viewer.setTubes([], 12.7); Viewer.setGhosts([]);
  $("orientbox").classList.remove("hidden");
  ORIENT = orthonormal(s.orient.up, s.orient.forward);
  Viewer.setUp(ORIENT.up, ORIENT.fwd);
  Viewer.view("iso");
  showOrientNote(s.orient.notes, "Auto oriented: levelled to the floor. Check the arrow points to the front.");
  buttons();
  refreshFrame(true);
}

/* ---- orientation ------------------------------------------------------------------ */
const dot = (a, b) => a[0]*b[0] + a[1]*b[1] + a[2]*b[2];
const neg = a => [-a[0], -a[1], -a[2]];
const cross = (a, b) => [a[1]*b[2] - a[2]*b[1], a[2]*b[0] - a[0]*b[2], a[0]*b[1] - a[1]*b[0]];
const unit = a => { const n = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0]/n, a[1]/n, a[2]/n]; };
function rotv(v, k, deg) {                 // Rodrigues: rotate v about unit axis k
  const t = deg * Math.PI / 180, c = Math.cos(t), s = Math.sin(t), kv = cross(k, v), d = dot(k, v);
  return [0, 1, 2].map(i => v[i]*c + kv[i]*s + k[i]*d*(1 - c));
}
function orthonormal(up, fwd) {
  const u = unit(up), f = unit([0, 1, 2].map(i => fwd[i] - u[i] * dot(fwd, u)));
  return { up: u, fwd: f };
}
/* the buttons turn the SCAN: rotate the vehicle frame the opposite way about its own axis */
function rotateOrient(ax, deg) {
  if (!ORIENT) return;
  const { up, fwd } = ORIENT, right = unit(cross(fwd, up));
  const k = ax === "yaw" ? up : ax === "pitch" ? right : fwd;
  setOrient(rotv(up, k, -deg), rotv(fwd, k, -deg), ax === "yaw" && Math.abs(deg) === 180);
}
let frameTimer = null;
function setOrient(up, fwd, flippedLength) {
  ORIENT = orthonormal(up, fwd);
  Viewer.setUp(ORIENT.up, ORIENT.fwd);
  if (HAVE_CAGE) markStale();
  const st = $("station");
  const frac = st.max > 0 ? +st.value / +st.max : 0.42;
  clearTimeout(frameTimer);
  frameTimer = setTimeout(() => refreshFrame(false, flippedLength ? 1 - frac : frac), 120);
}
function markStale() {
  HAVE_CAGE = false;
  Viewer.setTubes([], 12.7); Viewer.setGhosts([]);
  $("results").classList.add("hidden"); $("exportbox").classList.add("hidden"); $("legend").classList.add("hidden");
  status("Orientation changed - generate the cage again.");
  buttons();
}
async function autoOrient() {
  try {
    const o = await api("/api/orient/auto", {});
    showOrientNote(o.notes, "Auto oriented: levelled to the floor.");
    setOrient(o.up, o.forward);
  } catch (e) { status(e.message, true); }
}
function showOrientNote(notes, ok) {
  const n = $("orientnote");
  n.innerHTML = notes && notes.length ? "<b style='color:var(--amber)'>Check:</b> " + notes.map(esc).join("<br>")
                                      : esc(ok);
  n.classList.remove("hidden");
}
function setPicking(on) {
  PICKING = on && !!SCAN;
  $("o-floor").classList.toggle("active", PICKING);
  $("pickhint").classList.toggle("hidden", !PICKING);
  $("viewwrap").classList.toggle("picking", PICKING);
  Viewer.setSeeThrough(PICKING);
  if (PICKING) Viewer.view("top");
}
async function floorClick(x, y) {
  if (!PICKING) return;
  const p = Viewer.pick(x, y, 9, true);
  if (!p) { status("No scan point there - click right on the floor.", true); return; }
  setPicking(false);
  try {
    const r = await api("/api/orient/floor", { point: p });
    // keep the current heading: project forward onto the new floor plane
    setOrient(r.up, ORIENT.fwd);
    showOrientNote([], `Levelled to the floor you picked (flat to ${r.rms_mm.toFixed(1)} mm RMS over ${r.points} points).`);
  } catch (e) { status(e.message, true); }
}

async function refreshFrame(resetStation, frac) {
  if (!SCAN || !ORIENT) return;
  try {
    FRAME = await api("/api/frame", { up: ORIENT.up, forward: ORIENT.fwd });
  } catch (e) { status(e.message, true); return; }
  const st = $("station");
  st.max = Math.round(FRAME.length_mm);
  const L = FRAME.length_mm, Wd = FRAME.width_mm, Hh = FRAME.height_mm;
  if ($("dims")) $("dims").innerHTML =
    `Length &times; width &times; height:<br>${(L / MM_IN).toFixed(1)} &times; ${(Wd / MM_IN).toFixed(1)} &times; ${(Hh / MM_IN).toFixed(1)} in` +
    ` &nbsp;(${L.toFixed(0)} &times; ${Wd.toFixed(0)} &times; ${Hh.toFixed(0)} mm)` +
    `<br><span class="muted">A car cabin is roughly 120 &times; 55 &times; 45 in. Very different? Check the scan units or the orientation.</span>`;
  if (resetStation) st.value = Math.round(0.42 * FRAME.length_mm);
  else if (frac !== undefined) st.value = Math.round(Math.min(1, Math.max(0, frac)) * FRAME.length_mm);
  stationMoved();
}

function stationMoved() {
  if (!FRAME) return;
  const v = +$("station").value;
  $("stationval").textContent = `${fmt(v, 0)} forward of the scan's rear`;
  Viewer.setPlane(FRAME, v);
}

function options() {
  return {
    pack: $("pack").value, level: $("level").value, weight: +$("weight").value || null, weight_unit: $("wunit").value,
    gap_mm: (+$("gap").value || 0) * MM_IN, up: ORIENT.up, forward: ORIENT.fwd, driver_side: $("drv").value,
    station_mm: +$("station").value, seats: +$("seats").value, material: $("mat").value,
    stock: $("stock").value, structural: $("struct").checked,
  };
}

async function generate(preview) {
  await withBusy(preview ? "Previewing the cage (no structural sizing)" : "Generating, sizing and checking the cage", async () => {
    await api("/api/generate", { options: options(), preview });
    for (;;) {
      await new Promise(r => setTimeout(r, 700));
      const j = await api("/api/job");
      if (j.msgs && j.msgs.length) $("progmsg").textContent = `${j.msgs[j.msgs.length - 1]}  (${j.elapsed} s)`;
      if (j.done) {
        if (j.error) throw new Error(j.error);
        showResult(j.result);
        return;
      }
    }
  });
}

function showResult(r) {
  HAVE_CAGE = true;
  Viewer.setTubes(r.tubes, (+$("gap").value || 0) * MM_IN);
  Viewer.setGhosts(r.ghosts);
  $("legend").classList.remove("hidden");
  $("results").classList.remove("hidden"); $("exportbox").classList.remove("hidden");
  const v = $("verdict"), c = r.counts || {};
  const cls = r.verdict === "MEETS" ? "ok" : r.verdict === "NOT COMPLIANT" ? "bad" : "inc";
  v.className = cls;
  v.innerHTML = `${esc(r.verdict || "-")} &middot; ${r.compliance_pct ?? "-"} % &middot; score ${r.score ?? "-"}` +
    `<small>PASS ${c.PASS || 0} &nbsp; FAIL ${c.FAIL || 0} &nbsp; WARN ${c.WARN || 0} &nbsp; CHECK ${c.CHECK || 0}` +
    (c.CHECK ? " &nbsp;(CHECK = items the inspector confirms: welds, padding, plates...)" : "") + `</small>` +
    (r.preview ? `<small>Preview: tubes are not structurally sized yet - press Generate cage.</small>` : "") +
    `<small>${r.tubes.length} tubes &middot; ${r.seconds} s</small>`;
  let h = "";
  if (r.structure_ok !== null && r.structure_ok !== undefined) {
    for (const k of r.cases) h += `<div class="case"><span>${esc(k.title)}<br><span class="muted">` +
      `${(k.load_N / 1000).toFixed(1)} kN (${(k.load_N / 4.448).toFixed(0)} lbf), deflection ${fmt(k.deflection_mm)} (limit ${fmt(k.limit_mm)})</span></span>` +
      `<b class="${k.ok ? "ok" : "no"}">${k.ok ? "PASS" : "FAIL"}</b></div>`;
  }
  for (const f of r.fails) h += `<div class="case"><span>${esc(f.title)}<br><span class="muted">${esc(String(f.measured))} (need ${esc(String(f.required))})</span></span><b class="no">FAIL</b></div>`;
  $("cases").innerHTML = h;
  $("summary").textContent = r.summary;
  $("exported").classList.add("hidden");
  buttons();
}

async function doExport() {
  await withBusy("Writing the shop files", async () => {
    const r = await api("/api/export", { job_name: $("job").value, gcode: $("gcode").checked });
    const e = $("exported");
    e.innerHTML = `${r.preview_only ? "<b style='color:var(--amber)'>From the preview (not structurally sized).</b><br>" : ""}` +
      `Saved ${r.files.length} files to<br><code>${esc(r.folder)}</code><br>` +
      `<button id="openf">Open folder</button> <button id="zipf">Download .zip</button>`;
    e.classList.remove("hidden"); e.scrollIntoView({ behavior: "smooth", block: "end" });
    $("openf").onclick = () => api("/api/open_folder", {}).catch(err => status(err.message, true));
    $("zipf").onclick = async () => {
      const res = await fetch("/api/export.zip", { headers: { "X-TubeFab-Token": TOKEN } });
      if (!res.ok) { status("zip failed", true); return; }
      const b = await res.blob(), a = document.createElement("a");
      a.href = URL.createObjectURL(b); a.download = (r.folder.split(/[\\/]/).pop() || "tubefab") + ".zip"; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    };
  });
}

function esc(s) { return String(s).replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch])); }

boot().catch(e => status(e.message, true));
