/* Minimal WebGL viewer for TubeFab: scan points, shaded tubes, dashed ghost bars and the
   main-hoop station plane.  No libraries.  World units are mm; the scene is shifted to the scan
   centre and rotated so the chosen "up" axis points up on screen. */
"use strict";

const Viewer = (() => {
  const M = {
    ident() { return [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,0,1]; },
    mul(a, b) {                     // column-major 4x4: a * b
      const o = new Array(16);
      for (let c = 0; c < 4; c++) for (let r = 0; r < 4; r++) {
        let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + r] * b[c * 4 + k]; o[c * 4 + r] = s;
      }
      return o;
    },
    persp(fov, asp, n, f) {
      const t = 1 / Math.tan(fov / 2);
      return [t / asp,0,0,0, 0,t,0,0, 0,0,(f + n) / (n - f),-1, 0,0,2 * f * n / (n - f),0];
    },
    rotX(a) { const c = Math.cos(a), s = Math.sin(a); return [1,0,0,0, 0,c,s,0, 0,-s,c,0, 0,0,0,1]; },
    rotY(a) { const c = Math.cos(a), s = Math.sin(a); return [c,0,-s,0, 0,1,0,0, s,0,c,0, 0,0,0,1]; },
    trans(x, y, z) { return [1,0,0,0, 0,1,0,0, 0,0,1,0, x,y,z,1]; },
  };
  const V = {
    sub: (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]],
    add: (a, b) => [a[0] + b[0], a[1] + b[1], a[2] + b[2]],
    mul: (a, s) => [a[0] * s, a[1] * s, a[2] * s],
    dot: (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2],
    cross: (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]],
    unit(a) { const n = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / n, a[1] / n, a[2] / n]; },
  };

  let gl, canvas, progPts, progMesh, progLine;
  let center = [0, 0, 0], basis = M.ident(), radius = 2000;
  let yaw = -0.7, pitch = 0.35, dist = 5000, pan = [0, 0];
  let pts = null, tubes = [], ghosts = null, plane = null;
  let guides = null, frontLabel = null, clickHandler = null, seeThrough = false;

  function shader(type, src) {
    const s = gl.createShader(type); gl.shaderSource(s, src); gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
    return s;
  }
  function program(vs, fs) {
    const p = gl.createProgram();
    gl.attachShader(p, shader(gl.VERTEX_SHADER, vs)); gl.attachShader(p, shader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    return p;
  }

  function init(c) {
    canvas = c;
    gl = canvas.getContext("webgl", { antialias: true, alpha: false });
    if (!gl) throw new Error("WebGL is not available in this browser");
    progPts = program(
      `attribute vec3 p; uniform mat4 mvp; uniform float sz; uniform float h0; uniform float h1; uniform vec3 up;
       varying float t;
       void main(){ gl_Position = mvp*vec4(p,1.0); gl_PointSize = sz; t = clamp((dot(p,up)-h0)/(h1-h0),0.0,1.0); }`,
      `precision mediump float; varying float t; uniform float alpha;
       void main(){ gl_FragColor = vec4(mix(vec3(0.30,0.33,0.36), vec3(0.72,0.76,0.80), t), alpha); }`);
    progMesh = program(
      `attribute vec3 p; attribute vec3 n; uniform mat4 mvp; uniform mat4 rot; varying vec3 vn;
       void main(){ gl_Position = mvp*vec4(p,1.0); vn = (rot*vec4(n,0.0)).xyz; }`,
      `precision mediump float; varying vec3 vn; uniform vec4 col;
       void main(){ vec3 l = normalize(vec3(0.4,0.7,0.6)); float d = abs(dot(normalize(vn), l));
         gl_FragColor = vec4(col.rgb*(0.30+0.75*d), col.a); }`);
    progLine = program(
      `attribute vec3 p; uniform mat4 mvp; void main(){ gl_Position = mvp*vec4(p,1.0); }`,
      `precision mediump float; uniform vec4 col; void main(){ gl_FragColor = col; }`);
    gl.enable(gl.DEPTH_TEST);
    bindMouse();
    window.addEventListener("resize", draw);
    draw();
  }

  /* --- data ----------------------------------------------------------- */
  function setUp(up, fwd) {
    // rows of the basis: screen X = right, Y = up, Z = -forward (camera looks at +forward by default)
    const u = V.unit(up), f = V.unit(fwd), r = V.cross(f, u);
    basis = [r[0], u[0], -f[0], 0, r[1], u[1], -f[1], 0, r[2], u[2], -f[2], 0, 0, 0, 0, 1];
    basis.up = u; basis.fwd = f; basis.right = r;
    heightRange();
    buildGuides();
    draw();
  }

  /* floor grid (250 mm squares) at the scan's floor level and a FRONT arrow, both in the
     vehicle frame, so a correctly oriented scan sits flat on the grid with the arrow
     pointing at the windscreen */
  function buildGuides() {
    if (!pts || !basis.up) { guides = null; return; }
    const u = basis.up, f = basis.fwd, r = basis.right, P = pts.raw;
    const fs = [], rs = [], hs = [];
    for (let i = 0; i < pts.n; i += 5) {
      const x = P[3*i], y = P[3*i+1], z = P[3*i+2];
      fs.push(x*f[0] + y*f[1] + z*f[2]); rs.push(x*r[0] + y*r[1] + z*r[2]); hs.push(x*u[0] + y*u[1] + z*u[2]);
    }
    const q = (a, t) => { a.sort((m, n) => m - n); return a[Math.floor(t * (a.length - 1))]; };
    const f0 = q(fs, 0.01), f1 = q(fs, 0.99), r0 = q(rs, 0.01), r1 = q(rs, 0.99), h0 = q(hs, 0.02);
    const W = (a, b, h) => [f[0]*a + r[0]*b + u[0]*h, f[1]*a + r[1]*b + u[1]*h, f[2]*a + r[2]*b + u[2]*h];
    const step = 250, g = [];
    const fa = Math.floor(f0 / step) * step - step, fb = Math.ceil(f1 / step) * step + step;
    const ra = Math.floor(r0 / step) * step - step, rb = Math.ceil(r1 / step) * step + step;
    for (let a = fa; a <= fb + 1; a += step) g.push(...W(a, ra, h0), ...W(a, rb, h0));
    for (let b = ra; b <= rb + 1; b += step) g.push(...W(fa, b, h0), ...W(fb, b, h0));
    const tipF = fb + 350, base = (f0 + f1) / 2, hw = 120;
    const arrow = [...W(base, 0, h0), ...W(tipF, 0, h0),
                   ...W(tipF, 0, h0), ...W(tipF - 220, -hw, h0),
                   ...W(tipF, 0, h0), ...W(tipF - 220, hw, h0)];
    const up = [...W(base, 0, h0), ...W(base, 0, h0 + 300)];
    if (!guides) guides = { gb: gl.createBuffer(), ab: gl.createBuffer(), ub: gl.createBuffer() };
    gl.bindBuffer(gl.ARRAY_BUFFER, guides.gb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(g), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, guides.ab); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(arrow), gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, guides.ub); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(up), gl.STATIC_DRAW);
    guides.gn = g.length / 3; guides.tip = W(tipF + 40, 0, h0);
  }

  function setLabel(el) { frontLabel = el; }
  function onClick(fn) { clickHandler = fn; }

  /* screen point (client coords) -> nearest visible scan point in scan coordinates */
  function setSeeThrough(on) { seeThrough = !!on; draw(); }

  /* lowest=true: of the points under the cursor take the lowest along "up" (the floor,
     seen through the roof); otherwise the one nearest the camera */
  function pick(cx, cy, radiusPx = 9, lowest = false) {
    if (!pts) return null;
    const rect = canvas.getBoundingClientRect(), x = cx - rect.left, y = cy - rect.top;
    const W = rect.width, H = rect.height, m = mats().mvp, P = pts.raw;
    let best = null, bestZ = Infinity;
    for (let i = 0; i < pts.n; i++) {
      const px = P[3*i], py = P[3*i+1], pz = P[3*i+2];
      const cw = m[3]*px + m[7]*py + m[11]*pz + m[15];
      if (cw <= 0) continue;
      const sx = ((m[0]*px + m[4]*py + m[8]*pz + m[12]) / cw + 1) / 2 * W;
      const sy = (1 - (m[1]*px + m[5]*py + m[9]*pz + m[13]) / cw) / 2 * H;
      if (Math.abs(sx - x) > radiusPx || Math.abs(sy - y) > radiusPx) continue;
      const z = lowest && basis.up ? px*basis.up[0] + py*basis.up[1] + pz*basis.up[2]
                               : (m[2]*px + m[6]*py + m[10]*pz + m[14]) / cw;
      if (z < bestZ) { bestZ = z; best = [px + center[0], py + center[1], pz + center[2]]; }
    }
    return best;
  }

  const VIEWS = { iso: [-0.7, 0.35], front: [Math.PI, 0.05], side: [Math.PI / 2, 0.05], top: [0, Math.PI / 2 - 0.001], rear: [0, 0.05] };
  function view(name) { const v = VIEWS[name] || VIEWS.iso; yaw = v[0]; pitch = v[1]; pan = [0, 0]; dist = radius * 2.6; draw(); }

  function setPoints(data, n, c) {
    center = c;
    const raw = atob(data), buf = new ArrayBuffer(raw.length), u8 = new Uint8Array(buf);
    for (let i = 0; i < raw.length; i++) u8[i] = raw.charCodeAt(i);
    const i16 = new Int16Array(buf), f = new Float32Array(n * 3);
    let r2 = 0;
    for (let i = 0; i < n * 3; i++) f[i] = i16[i];
    for (let i = 0; i < n; i++) r2 = Math.max(r2, f[3 * i] ** 2 + f[3 * i + 1] ** 2 + f[3 * i + 2] ** 2);
    radius = Math.sqrt(r2) || 2000;
    pts = { buf: gl.createBuffer(), n, h: [-radius, radius] };
    gl.bindBuffer(gl.ARRAY_BUFFER, pts.buf); gl.bufferData(gl.ARRAY_BUFFER, f, gl.STATIC_DRAW);
    pts.raw = f;
    tubes = []; ghosts = null; plane = null;
    buildGuides();
    fit();
  }

  function heightRange() {
    if (!pts || !basis.up) return;
    let lo = 1e9, hi = -1e9; const u = basis.up, f = pts.raw;
    for (let i = 0; i < pts.n; i += 7) { const h = f[3*i]*u[0] + f[3*i+1]*u[1] + f[3*i+2]*u[2]; lo = Math.min(lo, h); hi = Math.max(hi, h); }
    pts.h = [lo, hi];
  }

  function tubeMesh(cl, rad, sides) {
    const P = cl.map(p => V.sub(p, center)); const pos = [], nor = [];
    if (P.length < 2) return { pos, nor };
    const T = P.map((p, i) => V.unit(V.sub(P[Math.min(P.length - 1, i + 1)], P[Math.max(0, i - 1)])));
    let n = V.unit(V.cross(T[0], Math.abs(T[0][2]) < 0.9 ? [0, 0, 1] : [1, 0, 0]));
    const rings = [];
    for (let i = 0; i < P.length; i++) {
      if (i) n = V.unit(V.sub(n, V.mul(T[i], V.dot(n, T[i]))));
      const b = V.cross(T[i], n), ring = [];
      for (let k = 0; k < sides; k++) {
        const a = 2 * Math.PI * k / sides, d = V.add(V.mul(n, Math.cos(a)), V.mul(b, Math.sin(a)));
        ring.push([V.add(P[i], V.mul(d, rad)), d]);
      }
      rings.push(ring);
    }
    for (let i = 0; i < rings.length - 1; i++) for (let k = 0; k < sides; k++) {
      const k2 = (k + 1) % sides, q = [rings[i][k], rings[i + 1][k], rings[i + 1][k2], rings[i][k], rings[i + 1][k2], rings[i][k2]];
      for (const [p, d] of q) { pos.push(...p); nor.push(...d); }
    }
    return { pos, nor };
  }

  function setTubes(list, gapTarget) {
    for (const t of tubes) { gl.deleteBuffer(t.pb); gl.deleteBuffer(t.nb); }
    tubes = list.map(t => {
      const m = tubeMesh(t.pts, t.od / 2, 14);
      const pb = gl.createBuffer(), nb = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, pb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(m.pos), gl.STATIC_DRAW);
      gl.bindBuffer(gl.ARRAY_BUFFER, nb); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(m.nor), gl.STATIC_DRAW);
      const g = t.gap == null ? 99 : t.gap;
      const col = g < 0 ? [1, 0.23, 0.23, 1] : g < gapTarget - 1.0 ? [1, 0.69, 0.13, 1] : [0, 1, 0.1, 1];
      return { pb, nb, n: m.pos.length / 3, col, id: t.id };
    });
    draw();
  }

  function setGhosts(list) {
    const v = [];
    for (const g of list || []) {
      const a = V.sub(g.pts[0], center), b = V.sub(g.pts[1], center), L = Math.hypot(...V.sub(b, a));
      const n = Math.max(1, Math.floor(L / 40));
      for (let i = 0; i < n; i += 2) {
        const t0 = i / n, t1 = Math.min(1, (i + 1) / n);
        v.push(...V.add(a, V.mul(V.sub(b, a), t0)), ...V.add(a, V.mul(V.sub(b, a), t1)));
      }
    }
    ghosts = v.length ? { buf: gl.createBuffer(), n: v.length / 3 } : null;
    if (ghosts) { gl.bindBuffer(gl.ARRAY_BUFFER, ghosts.buf); gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(v), gl.STATIC_DRAW); }
    draw();
  }

  function setPlane(fr, station) {
    if (!fr) { plane = null; draw(); return; }
    const f = fr.f0 + station, s = fr.side, u = fr.up, w = fr.forward;
    const hw = 0.55 * Math.max(600, Math.abs(fr.h1 - fr.h0) * 1.3), s0 = fr.s_mid;
    const corner = (ds, h) => V.sub([w[0]*f + s[0]*(s0+ds) + u[0]*h, w[1]*f + s[1]*(s0+ds) + u[1]*h, w[2]*f + s[2]*(s0+ds) + u[2]*h], center);
    const a = corner(-hw * 1.2, fr.h0 - 20), b = corner(hw * 1.2, fr.h0 - 20), c = corner(hw * 1.2, fr.h1 + 60), d = corner(-hw * 1.2, fr.h1 + 60);
    plane = { tri: new Float32Array([...a, ...b, ...c, ...a, ...c, ...d]), edge: new Float32Array([...a, ...b, ...b, ...c, ...c, ...d, ...d, ...a]) };
    if (!plane.tb) { plane.tb = gl.createBuffer(); plane.eb = gl.createBuffer(); }
    gl.bindBuffer(gl.ARRAY_BUFFER, plane.tb); gl.bufferData(gl.ARRAY_BUFFER, plane.tri, gl.STATIC_DRAW);
    gl.bindBuffer(gl.ARRAY_BUFFER, plane.eb); gl.bufferData(gl.ARRAY_BUFFER, plane.edge, gl.STATIC_DRAW);
    draw();
  }

  /* --- camera / draw -------------------------------------------------- */
  function fit() { dist = radius * 2.6; pan = [0, 0]; heightRange(); draw(); }

  function mats() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    const P = M.persp(0.75, w / Math.max(1, h), Math.max(5, dist / 200), dist + radius * 6);
    const R = M.mul(M.rotX(pitch), M.rotY(yaw));
    const view = M.mul(M.trans(pan[0], pan[1], -dist), R);
    const model = basis;
    return { mvp: M.mul(P, M.mul(view, model)), rot: M.mul(R, model) };
  }

  let pending = false;
  function draw() {
    if (!gl || pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      const dpr = window.devicePixelRatio || 1, w = Math.floor(canvas.clientWidth * dpr), h = Math.floor(canvas.clientHeight * dpr);
      if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
      gl.viewport(0, 0, w, h);
      gl.clearColor(0.086, 0.094, 0.102, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      const { mvp, rot } = mats();
      if (tubes.length) {
        gl.useProgram(progMesh);
        gl.uniformMatrix4fv(gl.getUniformLocation(progMesh, "mvp"), false, mvp);
        gl.uniformMatrix4fv(gl.getUniformLocation(progMesh, "rot"), false, rot);
        for (const t of tubes) {
          gl.uniform4fv(gl.getUniformLocation(progMesh, "col"), t.col);
          attr(progMesh, "p", t.pb); attr(progMesh, "n", t.nb);
          gl.drawArrays(gl.TRIANGLES, 0, t.n);
        }
        gl.disableVertexAttribArray(gl.getAttribLocation(progMesh, "n"));
      }
      if (pts) {
        gl.useProgram(progPts);
        gl.uniformMatrix4fv(gl.getUniformLocation(progPts, "mvp"), false, mvp);
        gl.uniform1f(gl.getUniformLocation(progPts, "sz"), Math.max(1.5, 2.2 * dpr * Math.min(1.6, 5000 / dist)));
        gl.uniform1f(gl.getUniformLocation(progPts, "h0"), pts.h[0]);
        gl.uniform1f(gl.getUniformLocation(progPts, "h1"), pts.h[1]);
        gl.uniform3fv(gl.getUniformLocation(progPts, "up"), basis.up || [0, 0, 1]);
        const thin = tubes.length || seeThrough;
        gl.uniform1f(gl.getUniformLocation(progPts, "alpha"), thin ? 0.28 : 1.0);
        attr(progPts, "p", pts.buf);
        if (thin) {        // scan see-through once there are tubes (like the add-in)
          gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
        }
        gl.drawArrays(gl.POINTS, 0, pts.n);
        gl.depthMask(true); gl.disable(gl.BLEND);
      }
      gl.useProgram(progLine);
      gl.uniformMatrix4fv(gl.getUniformLocation(progLine, "mvp"), false, mvp);
      if (guides) {
        gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0.6, 0.65, 0.7, 0.28]);
        attr(progLine, "p", guides.gb); gl.drawArrays(gl.LINES, 0, guides.gn);
        gl.disable(gl.BLEND);
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0, 1, 0.1, 1]);
        attr(progLine, "p", guides.ab); gl.drawArrays(gl.LINES, 0, 6);
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0.4, 0.75, 1, 1]);
        attr(progLine, "p", guides.ub); gl.drawArrays(gl.LINES, 0, 2);
      }
      if (frontLabel) {
        let shown = false;
        if (guides && guides.tip) {
          const t = guides.tip, cw = mvp[3]*t[0] + mvp[7]*t[1] + mvp[11]*t[2] + mvp[15];
          if (cw > 0) {
            const sx = ((mvp[0]*t[0] + mvp[4]*t[1] + mvp[8]*t[2] + mvp[12]) / cw + 1) / 2 * canvas.clientWidth;
            const sy = (1 - (mvp[1]*t[0] + mvp[5]*t[1] + mvp[9]*t[2] + mvp[13]) / cw) / 2 * canvas.clientHeight;
            const W = canvas.clientWidth, H = canvas.clientHeight;
            if (sx > 24 && sx < W - 24 && sy > 12 && sy < H - 12) {
              frontLabel.style.left = sx + "px"; frontLabel.style.top = sy + "px"; shown = true;
            }
          }
        }
        frontLabel.style.display = shown ? "block" : "none";
      }
      if (ghosts) {
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0.55, 1, 0.85, 1]);
        attr(progLine, "p", ghosts.buf); gl.drawArrays(gl.LINES, 0, ghosts.n);
      }
      if (plane) {
        gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false);
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0, 1, 0.1, 0.13]);
        attr(progLine, "p", plane.tb); gl.drawArrays(gl.TRIANGLES, 0, 6);
        gl.uniform4fv(gl.getUniformLocation(progLine, "col"), [0, 1, 0.1, 0.9]);
        attr(progLine, "p", plane.eb); gl.drawArrays(gl.LINES, 0, 8);
        gl.depthMask(true); gl.disable(gl.BLEND);
      }
    });
  }

  function attr(prog, name, buf) {
    const loc = gl.getAttribLocation(prog, name);
    gl.bindBuffer(gl.ARRAY_BUFFER, buf); gl.enableVertexAttribArray(loc);
    gl.vertexAttribPointer(loc, 3, gl.FLOAT, false, 0, 0);
  }

  function bindMouse() {
    let drag = null;
    canvas.addEventListener("contextmenu", e => e.preventDefault());
    let down = null;
    canvas.addEventListener("mousedown", e => { drag = { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey || e.button === 1 }; down = { x: e.clientX, y: e.clientY, b: e.button }; canvas.style.cursor = "grabbing"; });
    window.addEventListener("mouseup", e => {
      drag = null; canvas.style.cursor = "";
      if (down && down.b === 0 && Math.abs(e.clientX - down.x) + Math.abs(e.clientY - down.y) < 5 && clickHandler) clickHandler(e.clientX, e.clientY);
      down = null;
    });
    window.addEventListener("mousemove", e => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y; drag.x = e.clientX; drag.y = e.clientY;
      if (drag.pan) { const k = dist / canvas.clientHeight * 0.83; pan[0] += dx * k; pan[1] -= dy * k; }
      else { yaw += dx * 0.008; pitch = Math.max(-1.5, Math.min(1.5, pitch + dy * 0.008)); }
      draw();
    });
    canvas.addEventListener("wheel", e => { e.preventDefault(); dist *= Math.exp(e.deltaY * 0.0012); dist = Math.max(radius * 0.15, Math.min(radius * 12, dist)); draw(); }, { passive: false });
  }

  return { init, setUp, setPoints, setTubes, setGhosts, setPlane, fit, draw, view, pick, onClick, setLabel, setSeeThrough };
})();
