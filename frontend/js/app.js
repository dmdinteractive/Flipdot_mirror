/**
 * app.js — The FlipDot Mirror page.
 *
 * The settings form is built from the schema the server sends
 * (/api/settings), so adding a setting in backend/settings.py needs no change
 * here. Every edit is saved at once and the running mirror picks it up on
 * its next frame.
 *
 * While the page is visible it polls the camera image (with the panel's crop
 * marked) and the panel view. When the mirror is running the panel view is
 * what the wall is actually showing; when stopped it is a preview that is
 * not sent to the wall. Polling pauses when the tab is hidden, which lets
 * the camera switch off if the mirror isn't running either.
 *
 * HTTP helpers, toasts and DotCanvas are copied from the console's core.js.
 */

const API = window.location.origin;

let CAM = {settings: {}, schema: [], defaults: {}};
let camPreview = null;
let camToken = 0;          // bumps on every (re)start, so stale poll loops exit
let camSaveTimer = null;
let camPending = {};
let RUNNING = false;

// ── HTTP ──────────────────────────────────────────────────────────
async function get(url) {
  try {
    const r = await fetch(API + url);
    return await r.json();
  } catch { return null; }
}

async function post(url, body = {}) {
  try {
    const r = await fetch(API + url, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(body),
    });
    return await r.json();
  } catch {
    toast("Server unreachable", "err");
    return null;
  }
}

// ── Toast ─────────────────────────────────────────────────────────
function toast(msg, type = "") {
  const c = document.getElementById("toasts");
  if (!c) return;
  const el = document.createElement("div");
  el.className = "toast" + (type ? " " + type : "");
  el.textContent = msg;
  c.appendChild(el);
  setTimeout(() => el.remove(), 3000);
}

// ── Dot canvas ────────────────────────────────────────────────────
class DotCanvas {
  constructor(canvas, {dot = 4, gap = 1, glow = true, dividers = false} = {}) {
    this.canvas   = canvas;
    this.ctx      = canvas.getContext("2d");
    this.dot      = dot;
    this.gap      = gap;
    this.glow     = glow;
    this.dividers = dividers;
    this.w = 84;
    this.h = 42;
    this.resize(84, 42);
  }

  resize(w, h) {
    // Compare against the canvas's real pixel size, not a truthiness check on
    // canvas.width — a fresh <canvas> already reports 300, so a truthy test
    // would skip the very first resize and leave the display clipped.
    const step = this.dot + this.gap;
    const cw = w * step + this.gap;
    const ch = h * step + this.gap;
    if (this.canvas.width === cw && this.canvas.height === ch) return;
    this.w = w;
    this.h = h;
    this.canvas.width  = cw;
    this.canvas.height = ch;
  }

  draw(buf) {
    if (!buf || !buf.length) return;
    this.resize(buf[0].length, buf.length);

    const {ctx, dot, gap} = this;
    const step = dot + gap;

    ctx.fillStyle = "#0a0a0a";
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);

    if (this.dividers) {
      ctx.strokeStyle = "#1a1a14";
      ctx.lineWidth = 1;
      for (let c = 28; c < this.w; c += 28) {
        const x = c * step;
        ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, this.canvas.height); ctx.stroke();
      }
      for (let r = 7; r < this.h; r += 7) {
        const y = r * step;
        ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(this.canvas.width, y); ctx.stroke();
      }
    }

    for (let row = 0; row < this.h; row++) {
      const line = buf[row];
      if (!line) continue;
      for (let col = 0; col < this.w; col++) {
        if (line[col]) {
          if (this.glow) {
            ctx.shadowColor = "rgba(240,238,228,0.4)";
            ctx.shadowBlur  = 2;
          }
          ctx.fillStyle = "#f0eee8";
        } else {
          ctx.shadowBlur = 0;
          ctx.fillStyle  = "#141412";
        }
        ctx.fillRect(col * step + gap, row * step + gap, dot, dot);
      }
    }
    ctx.shadowBlur = 0;
  }

  blank() {
    this.draw(Array.from({length: this.h}, () => Array(this.w).fill(0)));
  }
}

// ── settings form ─────────────────────────────────────────────────
function camRenderForm() {
  const host = document.getElementById("cam-form");
  if (!host) return;
  host.innerHTML = CAM.schema.map(sec => `
    <div class="sh-sm">${esc(sec.section.toUpperCase())}</div>
    <div class="cam-fields">${sec.params.map(camField).join("")}</div>`).join("");

  CAM.schema.forEach(sec => sec.params.forEach(p => {
    const inp = document.getElementById("camf-" + p.id);
    if (!inp) return;
    inp.addEventListener("input", () => {
      const v = p.type === "range" ? parseFloat(inp.value) : inp.value;
      const out = document.getElementById("camv-" + p.id);
      if (out) out.textContent = v;
      camSet({[p.id]: v});
      if (p.id === "rotate") showUpsideDown();
    });
  }));
}

function camField(p) {
  const val = CAM.settings[p.id] ?? CAM.defaults[p.id];
  const help = p.help ? `<div class="ed-note cam-help">${esc(p.help)}</div>` : "";
  if (p.type === "select") {
    return `<div class="ff">
      <label class="fl">${esc(p.label.toUpperCase())}</label>
      <select class="fi" id="camf-${p.id}">${p.options.map(([v, l]) =>
        `<option value="${esc(v)}" ${String(v) === String(val) ? "selected" : ""}>${esc(l)}</option>`
      ).join("")}</select>${help}</div>`;
  }
  return `<div class="ff">
    <label class="fl">${esc(p.label.toUpperCase())}
      <span class="rv" id="camv-${p.id}">${val}</span></label>
    <input type="range" id="camf-${p.id}" min="${p.min}" max="${p.max}"
           step="${p.step}" value="${val}">${help}</div>`;
}

function camSet(changes) {
  Object.assign(CAM.settings, changes);
  Object.assign(camPending, changes);
  clearTimeout(camSaveTimer);
  camSaveTimer = setTimeout(async () => {
    const body = camPending;
    camPending = {};
    const r = await post("/api/settings", body);
    if (r?.settings) CAM.settings = r.settings;
  }, 150);
}

// The one-click answer to a camera hung upside down. It is the same setting
// as "Camera Orientation" in the form, so the two always agree.
function toggleUpsideDown() {
  const next = String(CAM.settings.rotate) === "180" ? "0" : "180";
  camSet({rotate: next});
  camRenderForm();
  showUpsideDown();
  toast(next === "180" ? "Camera picture turned upside down" : "Camera picture back to normal", "ok");
}

function showUpsideDown() {
  const b = document.getElementById("btn-upside");
  if (!b) return;
  const on = String(CAM.settings.rotate) === "180";
  b.classList.toggle("btn-solid", on);
  b.classList.toggle("btn-outline", !on);
  b.textContent = on ? "↻ UPSIDE DOWN: ON" : "↻ UPSIDE DOWN";
}

async function camReset() {
  const r = await post("/api/settings/reset");
  if (r?.settings) {
    CAM.settings = r.settings;
    camRenderForm();
    camRenderDeviceInfo();
    showUpsideDown();
    toast("Camera settings reset", "ok");
  }
}


// ── devices ───────────────────────────────────────────────────────
let CAM_DEVICES = [];

async function camScan() {
  const sel = document.getElementById("cam-device");
  if (!sel) return;
  sel.innerHTML = "<option>Scanning…</option>";
  const d = await get("/api/camera/devices");
  CAM_DEVICES = d?.devices || [];
  const cur = CAM.settings.device ?? 0;

  const opts = CAM_DEVICES.map(dev =>
    `<option value="${dev.index}" ${dev.index === cur ? "selected" : ""}>
      ${dev.index} — ${esc(dev.name || "Camera")}</option>`);
  // Keep the saved device selectable even if it's unplugged right now.
  if (!CAM_DEVICES.some(dev => dev.index === cur)) {
    opts.unshift(`<option value="${cur}" selected>${cur} — not found</option>`);
  }
  sel.innerHTML = opts.join("");
  sel.onchange = () => {
    camSet({device: parseInt(sel.value, 10)});
    camRenderDeviceInfo();
  };
  camRenderDeviceInfo(d?.error);
}

function camRenderDeviceInfo(error) {
  const el = document.getElementById("cam-dev-info");
  if (!el) return;
  const dev = CAM_DEVICES.find(x => x.index === CAM.settings.device);
  const rows = [];
  if (dev) {
    if (dev.name)         rows.push(["NAME", dev.name]);
    if (dev.usb_location) rows.push(["USB LOCATION", dev.usb_location]);
    if (dev.vid_pid)      rows.push(["VID:PID", dev.vid_pid]);
    if (!dev.usb_location && dev.unique_id) rows.push(["ID", dev.unique_id]);
    if (dev.width)        rows.push(["NATIVE", dev.width + "×" + dev.height]);
  }
  el.innerHTML = rows.map(([k, v]) =>
    `<div><span>${esc(k)}</span><span>${esc(v)}</span></div>`).join("")
    + (error ? `<div class="src-err">${esc(error)}</div>` : "")
    + (CAM_DEVICES.length > 1
      ? `<div class="ed-note cam-help">Names are matched to numbers by macOS order —
         check the camera image to confirm you picked the right one.</div>` : "");
}

// ── live views ────────────────────────────────────────────────────
function pageActive() { return !document.hidden; }

async function camLoop(tok) {
  while (pageActive() && tok === camToken) {
    const t0 = Date.now();
    const d = await get("/api/camera/preview");
    if (!pageActive() || tok !== camToken) break;
    camShowStatus(d);
    if (d?.success) camPreview.draw(d.bitmap);
    const wait = d?.success ? 200 : 1500;
    await new Promise(r => setTimeout(r, Math.max(0, wait - (Date.now() - t0))));
  }
}

function camSnapLoop(tok) {
  const img = document.getElementById("cam-snapshot");
  const msg = document.getElementById("cam-snapshot-msg");
  const next = (delay) => setTimeout(() => {
    if (!pageActive() || tok !== camToken) return;
    img.src = "/api/camera/snapshot?t=" + Date.now();
  }, delay);
  img.onload = () => { msg.style.display = "none"; img.style.visibility = "visible"; next(300); };
  img.onerror = () => { msg.style.display = "flex"; img.style.visibility = "hidden"; next(2000); };
  next(0);
}

const STATE_TEXT = {
  mirror: "mirroring", idle: "idle animation (nobody there)",
  "no camera": "NO CAMERA on the wall", starting: "starting", preview: "preview only",
};

function camShowStatus(d) {
  const el = document.getElementById("cam-status");
  const msg = document.getElementById("cam-snapshot-msg");
  const lab = document.getElementById("preview-label");
  const st = d?.status || {};
  if (!d) {
    el.innerHTML = `<span class="src-err">Mirror program unreachable</span>`;
    return;
  }
  lab.innerHTML = d.live
    ? `PANEL <span class="sh-note">live — exactly what the wall is showing</span>`
    : `PANEL PREVIEW <span class="sh-note">mirror stopped — not sent to the wall</span>`;
  if (!d.success) {
    el.innerHTML = `<span class="src-err">✕ ${esc(d.error || "No camera")}</span>`;
    if (msg) msg.textContent = st.error ? "No camera — see below" : "Starting camera…";
    return;
  }
  const cam = st.running
    ? `camera ${st.device} · ${st.frame ? st.frame.join("×") : "?"} · ${st.fps} fps`
    : (st.error ? `<span class="src-err">${esc(st.error)}</span>` : "camera starting…");
  const peopleMode = CAM.settings.mode === "people";
  const noModel = peopleMode && d.people && !d.people.ok
    ? `<br><span class="src-err">People mode unavailable, showing Silhouette instead: ${esc(d.people.error)}</span>` : "";
  el.innerHTML = `<span class="src-ok">●</span> ${esc(STATE_TEXT[d.state] || d.state || "")}
    &nbsp;·&nbsp; ${cam} · ${d.present ? "<b>someone there</b>" : (peopleMode ? "nobody there" : "nobody moving")}${noModel}`;

  const fill = document.getElementById("cam-meter");
  const mark = document.getElementById("cam-meter-mark");
  const val  = document.getElementById("cam-presence-val");
  // The meter tops out at 4x the threshold, so the mark sits at a quarter.
  const thr = CAM.settings.presence || 1;
  const full = thr * 4;
  fill.style.width = Math.min(100, d.presence / full * 100) + "%";
  fill.classList.toggle("on", !!d.present);
  mark.style.left = (thr / full * 100) + "%";
  val.textContent = Number(d.presence).toFixed(1) + "%";
  document.getElementById("meter-label").textContent = peopleMode ? "PERSON" : "MOTION";
}

function startLoops() {
  const tok = ++camToken;
  camLoop(tok);
  camSnapLoop(tok);
}

document.addEventListener("visibilitychange", () => { if (pageActive()) startLoops(); });

// ── transport ─────────────────────────────────────────────────────
async function mirrorStart() {
  const r = await post("/api/start");
  if (r?.success) { toast("Mirror on the wall", "ok"); showRunning(r.mirror); }
}

async function mirrorStop() {
  const r = await post("/api/stop");
  if (r?.success) { toast("Mirror stopped — wall cleared", "ok"); showRunning(r.mirror); }
}

function showRunning(m) {
  RUNNING = !!m?.running;
  const el = document.getElementById("run-state");
  el.textContent = RUNNING ? "RUNNING" + (m.fps ? ` · ${m.fps} FPS` : "") : "STOPPED";
  el.classList.toggle("on", RUNNING);
  document.getElementById("sb-mirror").textContent =
    "MIRROR: " + (RUNNING ? (STATE_TEXT[m.state] || m.state).toUpperCase() : "STOPPED");
}

// ── panel connection ──────────────────────────────────────────────
async function scanPorts() {
  const sel = document.getElementById("port-select");
  const ports = await get("/api/ports") || [];
  const st = await get("/api/status");
  const cur = st?.panel?.port;
  const opts = ports.map(p => `<option value="${esc(p.port)}" ${p.port === cur ? "selected" : ""}>
    ${esc(p.port)}${p.description && p.description !== "n/a" ? " — " + esc(p.description) : ""}</option>`);
  if (cur && !ports.some(p => p.port === cur)) {
    opts.unshift(`<option value="${esc(cur)}" selected>${esc(cur)} — not found</option>`);
  }
  sel.innerHTML = opts.join("") || "<option>No serial ports</option>";
}

async function connectPanel() {
  const port = document.getElementById("port-select").value;
  const r = await post("/api/connect", {port});
  if (r?.connected) toast("Panel connected", "ok");
  else toast(r?.error || "Could not connect", "err");
  pollStatus();
}

async function pollStatus() {
  const d = await get("/api/status");
  const ind = document.getElementById("conn-indicator");
  const dot = document.getElementById("conn-dot");
  const lab = document.getElementById("conn-label");
  const err = document.getElementById("panel-err");
  if (!d) {
    lab.textContent = "UNREACHABLE";
    return;
  }
  const p = d.panel;
  ind.classList.toggle("ok", p.connected);
  dot.classList.toggle("on", p.connected);
  lab.textContent = p.connected ? `PANEL ${p.width}×${p.height}` : "PANEL OFFLINE";
  err.textContent = p.connected ? "" : (p.error || "");
  document.getElementById("sb-panel").textContent = p.connected
    ? `PANEL: ${p.port} @ ${p.baud_rate} · MAX ${p.max_fps} FPS`
    : `PANEL: OFFLINE (${p.port})`;
  document.getElementById("sb-version").textContent = "FLIPDOT MIRROR " + d.version;
  showRunning(d.mirror);
}

function tickClock() {
  document.getElementById("hdr-clock").textContent = new Date().toTimeString().slice(0, 8);
}

// ── boot ──────────────────────────────────────────────────────────
async function boot() {
  camPreview = new DotCanvas(document.getElementById("cam-preview"), {dot: 4, gap: 1});
  camPreview.blank();
  const d = await get("/api/settings");
  if (d) { CAM = d; camRenderForm(); showUpsideDown(); }
  camScan();
  scanPorts();
  pollStatus();
  setInterval(pollStatus, 2000);
  setInterval(tickClock, 1000);
  tickClock();
  startLoops();
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, c => (
    {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]
  ));
}

boot();
