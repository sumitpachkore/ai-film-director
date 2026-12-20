"use strict";
/* AI Film Director web app. Plain JS, no build step. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const title = (s) => String(s || "").toLowerCase().replace(/(^|\s)(\S)/g, (m, a, b) => a + b.toUpperCase());
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

const ICON = {
  copy: '<svg viewBox="0 0 16 16" aria-hidden="true"><rect x="5" y="5" width="9" height="9" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="M11 5V3.5A1.5 1.5 0 0 0 9.5 2h-6A1.5 1.5 0 0 0 2 3.5v6A1.5 1.5 0 0 0 3.5 11H5" fill="none" stroke="currentColor" stroke-width="1.6"/></svg>',
  up: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 13V3M3.5 7.5 8 3l4.5 4.5" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>',
  down: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 3v10M3.5 8.5 8 13l4.5-4.5" fill="none" stroke="currentColor" stroke-width="1.8"/></svg>',
  trash: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 4h11M6 4V2.5h4V4M4 4l.7 9.5h6.6L12 4" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
  check: '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="m3 8.5 3.2 3L13 4.5" fill="none" stroke="currentColor" stroke-width="2.2"/></svg>',
  done: '<svg viewBox="0 0 48 48" aria-hidden="true"><circle cx="24" cy="24" r="21" fill="none" stroke="currentColor" stroke-width="3"/><path d="m14 25 7 7 13-15" fill="none" stroke="currentColor" stroke-width="3.5"/></svg>',
  place: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 18s6-5.5 6-10a6 6 0 0 0-12 0c0 4.5 6 10 6 10z" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="10" cy="8" r="2.2" fill="currentColor"/></svg>',
  prop: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3 7.5 10 4l7 3.5v6L10 17l-7-3.5z M3 7.5 10 11l7-3.5M10 11v6" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round"/></svg>',
};
const GLYPH = { needs_review: "!", check: "", locked: ICON.check, ready: "" };

/* ---------- workspace and API ---------- */
function workspace() {
  let w = localStorage.getItem("film.workspace");
  if (!w || !/^[A-Za-z0-9_-]{16,64}$/.test(w)) {
    const b = new Uint8Array(18);
    crypto.getRandomValues(b);
    w = btoa(String.fromCharCode(...b)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    localStorage.setItem("film.workspace", w);
  }
  return w;
}
const WS = workspace();

async function api(path, opts = {}) {
  const headers = { "X-Workspace": WS, ...(opts.json !== undefined ? { "Content-Type": "application/json" } : {}) };
  let res;
  try {
    res = await fetch(path, { method: opts.method || "GET", headers, body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.body });
  } catch {
    throw new Error("Can't reach the server. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const d = data.detail;
    throw new Error(typeof d === "string" ? d : res.status === 413 ? "That file is too large." : "Something went wrong. Try again.");
  }
  return data;
}

function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  $("#toasts").append(t);
  setTimeout(() => t.remove(), err ? 6000 : 2800);
}

function ask(heading, text, okLabel, danger = false) {
  const d = $("#confirm");
  $("#confirm-title").textContent = heading;
  $("#confirm-text").textContent = text;
  const ok = $("#confirm-ok");
  ok.textContent = okLabel;
  ok.className = "btn " + (danger ? "danger" : "primary");
  d.returnValue = "";
  d.showModal();
  return new Promise((r) => d.addEventListener("close", () => r(d.returnValue === "ok"), { once: true }));
}

async function copy(text, label) {
  try {
    await navigator.clipboard.writeText(text);
    toast(`${label} copied.`);
  } catch {
    toast("Couldn't copy. Select the text and copy it instead.", true);
  }
}

/* ---------- state ---------- */
const S = { p: null, scene: 1, tab: "scene", dirty: false, status: { ai: true, ttl_days: 7 }, lastHash: "" };
const NIGHT = new Set(["NIGHT", "EVENING", "DUSK"]);
const stripClass = (intExt, t) => `${intExt.startsWith("EXT") ? "ext" : "int"}-${NIGHT.has(t) ? "night" : "day"}`;
const STATUS_TEXT = { ready: "Ready", check: "Worth a look", needs_review: "Needs fixing", locked: "Approved" };
const aspectNum = (a) => { const [w, h] = String(a || "2.39:1").split(":").map(Number); return w && h ? w / h : 2.39; };
const timeAgo = (t) => {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return plural(Math.floor(s / 86400), "day") + " ago";
};
const eighths = (n) => { const p = Math.floor(n / 8), r = n % 8; return p ? `${p}${r ? ` ${r}/8` : ""} page${p > 1 || r ? "s" : ""}` : `${r}/8 page`; };

/* ---------- routing ---------- */
// #/   #/p/{id}/scene/{n}   #/p/{id}/bible   #/p/{id}/continuity   #/p/{id}/settings
function parseHash() {
  const m = location.hash.match(/^#\/p\/([A-Za-z0-9_-]{16})(?:\/(scene|bible|continuity|settings)(?:\/(\d+))?)?/);
  return m ? { id: m[1], tab: m[2] || "scene", scene: m[3] ? +m[3] : null } : { id: null };
}
const go = (h) => { if (location.hash !== h) location.hash = h; else route(); };

async function route() {
  if (S.dirty && S.lastHash && location.hash !== S.lastHash) {
    const target = location.hash;
    history.replaceState(null, "", S.lastHash);
    const leave = await ask("Leave without saving?", "Your changes to this scene haven't been saved.", "Discard changes", true);
    if (!leave) return;
    setDirty(false);
    history.replaceState(null, "", target);
  }
  const r = parseHash();
  S.lastHash = location.hash;
  if (!r.id) return showHome();
  try {
    if (!S.p || S.p.id !== r.id) S.p = await api(`/api/projects/${r.id}`);
  } catch (e) {
    toast(e.message, true);
    history.replaceState(null, "", "#/");
    S.lastHash = "#/";
    return showHome();
  }
  if (r.tab !== S.tab || (r.scene && r.scene !== S.scene)) window.scrollTo(0, 0);
  S.tab = r.tab;
  if (r.scene && S.p.script.scenes.some((s) => s.number === r.scene)) S.scene = r.scene;
  if (!S.p.script.scenes.some((s) => s.number === S.scene)) S.scene = S.p.script.scenes[0].number;
  showProject();
}
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });

/* ---------- home ---------- */
async function showHome() {
  S.p = null;
  document.body.classList.add("is-home");
  $("#home").hidden = false;
  $("#project").hidden = true;
  $("#project-bar").hidden = true;
  $("#export-wrap").hidden = true;
  $("#all-link").hidden = true;
  document.title = "AI Film Director";
  try {
    const list = await api("/api/projects");
    $("#recent").hidden = !list.length;
    $("#recent-list").innerHTML = list.map((p) => `<li><a href="#/p/${p.id}/scene">
      <span class="r-title">${esc(p.title)}</span><span class="r-when">${timeAgo(p.updated)}</span>
      <span class="mini" aria-hidden="true">${(p.strips || []).map((c) => `<i class="${c}"></i>`).join("")}</span>
      <span class="r-meta">${plural(p.scene_count, "scene")}, ${plural(p.shot_count, "shot")}, ${p.locked} approved</span></a></li>`).join("");
  } catch (e) {
    toast(e.message, true);
  }
}

const WORKING = ["Reading the script…", "Writing the production bible…", "Planning the shots…", "Writing prompts…"];
function working(on, text) {
  $("#working").hidden = !on;
  if (text) $("#working-text").textContent = text;
}
async function create(promise) {
  const msg = $("#start-msg");
  msg.textContent = "";
  msg.classList.remove("err");
  $("#start").classList.add("busy");
  working(true, WORKING[0]);
  let i = 0;
  const timer = setInterval(() => { i = Math.min(i + 1, WORKING.length - 1); $("#working-text").textContent = WORKING[i]; }, 2600);
  try {
    const p = await promise();
    S.p = p;
    $("#paste").value = "";
    $("#paste-go").disabled = true;
    go(`#/p/${p.id}/scene/${p.script.scenes[0].number}`);
  } catch (e) {
    msg.textContent = e.message;
    msg.classList.add("err");
  } finally {
    clearInterval(timer);
    working(false);
    $("#start").classList.remove("busy");
  }
}
function upload(file) {
  if (!file) return;
  if (file.size > 5 * 1024 * 1024) {
    $("#start-msg").textContent = "That file is larger than 5 MB.";
    $("#start-msg").classList.add("err");
    return;
  }
  const fd = new FormData();
  fd.append("file", file);
  create(() => api("/api/projects", { method: "POST", body: fd }));
}
$("#file").addEventListener("change", (e) => { upload(e.target.files[0]); e.target.value = ""; });
$("#paste").addEventListener("input", (e) => { $("#paste-go").disabled = e.target.value.trim().length < 20; });
$("#start").addEventListener("submit", (e) => {
  e.preventDefault();
  if ($("#paste").value.trim().length >= 20) create(() => api("/api/projects/text", { method: "POST", json: { text: $("#paste").value } }));
});
$("#paste-wrap").addEventListener("toggle", (e) => { if (e.target.open) $("#paste").focus(); });
$("#sample").addEventListener("click", () => create(() => api("/api/projects/sample", { method: "POST" })));
const slate = $("#start");
let dragDepth = 0;
document.addEventListener("dragenter", (e) => { if (!$("#home").hidden) { e.preventDefault(); dragDepth++; slate.classList.add("over"); } });
document.addEventListener("dragover", (e) => { if (!$("#home").hidden) e.preventDefault(); });
document.addEventListener("dragleave", () => { if (--dragDepth <= 0) { dragDepth = 0; slate.classList.remove("over"); } });
document.addEventListener("drop", (e) => {
  e.preventDefault();
  dragDepth = 0;
  slate.classList.remove("over");
  if (!$("#home").hidden && e.dataTransfer?.files?.length) upload(e.dataTransfer.files[0]);
});

/* ---------- project ---------- */
function setProject(p) {
  S.p = p;
  showProject();
}

function showProject() {
  const p = S.p;
  document.body.classList.remove("is-home");
  $("#home").hidden = true;
  $("#project").hidden = false;
  $("#project-bar").hidden = false;
  $("#export-wrap").hidden = false;
  $("#all-link").hidden = false;
  $("#project").style.setProperty("--ar", aspectNum(p.style.aspect).toFixed(3));
  $("#p-title").textContent = p.title;
  const mins = Math.round(p.plan.reduce((a, x) => a + x.shots.reduce((b, s) => b + s.duration, 0), 0) / 6) / 10;
  $("#p-meta").textContent = `${plural(p.scene_count, "scene")}, ${plural(p.shot_count, "shot")}, about ${mins} min`;
  document.title = `${p.title}: AI Film Director`;
  const w = encodeURIComponent(WS);
  $("#ex-pack").href = `/api/projects/${p.id}/export/pack?w=${w}`;
  $("#ex-csv").href = `/api/projects/${p.id}/export/csv?w=${w}`;
  $("#ex-json").href = `/api/projects/${p.id}/export/json?w=${w}`;
  renderStrips();
  $$(".tabs a").forEach((a) => {
    const t = a.dataset.tab;
    a.href = `#/p/${p.id}/${t}${t === "scene" ? "/" + S.scene : ""}`;
    a.setAttribute("aria-selected", String(t === S.tab));
  });
  const open = p.issues.filter((i) => !i.dismissed);
  $("#issue-count").textContent = open.length || "";
  $("#issue-count").classList.toggle("has", open.some((i) => i.severity === "fail"));
  const notes = [...p.notes];
  if (p.made_by === "rules" && !p.notes.length) notes.push("Character and location descriptions are empty. Add them in the Bible so every prompt describes them the same way.");
  $("#notes").innerHTML = notes.map((n) => `<p class="note">${esc(n)}</p>`).join("");
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${S.tab}`));
  ({ scene: renderScene, bible: renderBible, continuity: renderContinuity, settings: renderSettings })[S.tab]();
}

function renderStrips() {
  const p = S.p;
  $("#board-meta").textContent = `${p.locked} of ${p.scene_count} approved`;
  $("#progress-bar").style.width = `${(100 * p.locked) / p.scene_count}%`;
  $("#strips").innerHTML = p.script.scenes.map((sc, i) => {
    const st = p.status[sc.number];
    const shots = (p.plan.find((x) => x.number === sc.number) || { shots: [] }).shots.length;
    const current = S.tab === "scene" && sc.number === S.scene;
    const glyph = GLYPH[st] !== "" ? `<span class="glyph ${st}">${GLYPH[st]}</span>` : st === "check" ? `<span class="glyph check"></span>` : "";
    return `<li><a class="strip ${stripClass(sc.int_ext, p.times[i])}" href="#/p/${p.id}/scene/${sc.number}" ${current ? 'aria-current="true"' : ""}
      aria-label="Scene ${sc.number}, ${esc(sc.heading)}, ${STATUS_TEXT[st]}, ${plural(shots, "shot")}">
      <span class="n">${sc.number}</span>
      <span class="mid"><span class="loc">${esc(title(sc.location))}</span><span class="cast">${esc(sc.cast.map(title).join(", ") || "No cast")}</span></span>
      <span class="side">${glyph}<span>${sc.eighths}/8</span></span></a></li>`;
  }).join("");
  const cur = $(".strip[aria-current]");
  const ol = $("#strips");
  if (cur && ol.scrollWidth > ol.clientWidth) ol.scrollLeft = Math.max(0, cur.parentElement.offsetLeft - 12);
}

/* ---------- storyboard sketch ---------- */
function frameSVG(shot, ar) {
  // A rough composition sketch: how big the people are in the frame, by shot size.
  const H = 100, W = Math.round(H * ar), c = W / 2;
  const n = Math.max(1, Math.min(4, shot.subjects.length));
  const g = [];
  const ink = "#1D1F24", line = "#A3A9B4";
  const fig = (x, y, r, full) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${ink}"/><rect x="${x - r * 1.55}" y="${y + r * 1.15}" width="${r * 3.1}" height="${full ? r * 5.2 : r * 8}" rx="${r * 0.9}" fill="${ink}"/>`;
  const row = (r, y, full) => {
    const gap = Math.max(r * 4.2, 18);
    const start = c - ((n - 1) * gap) / 2;
    for (let i = 0; i < n; i++) g.push(fig(start + i * gap, y, r, full));
  };
  const ground = (y) => g.push(`<path d="M0 ${y}H${W}" stroke="${line}" stroke-width="1.5"/>`);
  const hills = () => g.push(`<path d="M0 62 Q${W * 0.17} 40 ${W * 0.33} 56 T${W * 0.67} 50 T${W} 58" fill="none" stroke="${line}" stroke-width="1.5"/>`);
  const s = shot.size;
  if (s === "Insert") {
    g.push(`<rect x="${c - 32}" y="29" width="64" height="42" rx="3" fill="none" stroke="${ink}" stroke-width="3"/><path d="M${c - 21} 51h42" stroke="${ink}" stroke-width="3"/>`);
  } else if (!shot.subjects.length) {
    hills(); ground(74);
    if (s !== "Extreme wide" && s !== "Wide") g.push(`<rect x="${c - 20}" y="38" width="40" height="36" fill="none" stroke="#6B717C" stroke-width="2"/>`);
  } else if (s === "Extreme wide") { hills(); ground(74); row(2.4, 62, true); }
  else if (s === "Wide") { ground(80); row(4, 54, true); }
  else if (s === "Full") { ground(92); row(7, 26, true); }
  else if (s === "Medium wide") row(9, 32, false);
  else if (s === "Two-shot") row(12, 36, false);
  else if (s === "Medium") row(14, 36, false);
  else if (s === "Medium close-up") row(19, 40, false);
  else if (s === "Close-up") row(28, 50, false);
  else if (s === "Extreme close-up") g.push(`<circle cx="${c}" cy="60" r="70" fill="${ink}"/><circle cx="${c - 24}" cy="44" r="7" fill="#F1F3F6"/><circle cx="${c + 24}" cy="44" r="7" fill="#F1F3F6"/>`);
  else if (s === "Over-the-shoulder") { g.push(fig(W * 0.63, 38, 13, false)); g.push(`<ellipse cx="${W * 0.19}" cy="96" rx="${W * 0.24}" ry="58" fill="#4A4F59"/>`); }
  else if (s === "POV") {
    row(10, 40, false);
    g.push(`<path d="M0 0H${W}V${H}H0Z M${c - W * 0.45} 50a${W * 0.45} 47 0 1 0 ${W * 0.9} 0a${W * 0.45} 47 0 1 0 -${W * 0.9} 0" fill="${ink}" fill-rule="evenodd" opacity=".2"/>`);
  } else row(14, 36, false);
  if (shot.angle === "Low angle" || shot.angle === "High angle") {
    const y = shot.angle === "Low angle" ? 8 : 92;
    g.push(`<path d="M${W - 14} ${y + (y < 50 ? 10 : -10)}V${y}m-4 ${y < 50 ? 4 : -4} 4 ${y < 50 ? -4 : 4} 4 ${y < 50 ? 4 : -4}" fill="none" stroke="#6B717C" stroke-width="1.5"/>`);
  }
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${g.join("")}</svg>`;
}

/* ---------- scene ---------- */
function markScript(text, terms) {
  let html = esc(text);
  for (const t of terms) {
    if (!t) continue;
    const re = new RegExp(`\\b(${esc(t).replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})\\b`, "gi");
    html = html.replace(re, "<mark>$1</mark>");
  }
  return html;
}

const curScene = () => S.p.script.scenes.find((s) => s.number === S.scene);
const curPlan = () => S.p.plan.find((x) => x.number === S.scene);

function renderScene() {
  const p = S.p;
  const idx = p.script.scenes.findIndex((s) => s.number === S.scene);
  const sc = p.script.scenes[idx];
  const pl = curPlan();
  const st = p.status[sc.number];
  const t = p.times[idx];
  const prev = p.script.scenes[idx - 1], next = p.script.scenes[idx + 1];
  for (const [el, s] of [[$("#prev-scene"), prev], [$("#next-scene"), next]]) {
    el.href = s ? `#/p/${p.id}/scene/${s.number}` : "#";
    el.setAttribute("aria-disabled", String(!s));
    el.title = s ? `Scene ${s.number}` : "";
  }
  $("#s-slug").textContent = `${sc.number}. ${sc.heading}`;
  const when = t && t !== sc.time ? `${t.toLowerCase()}, ` : "";
  $("#s-meta").textContent = `${eighths(sc.eighths)}, ${when}story day ${p.days[idx]}${sc.cast.length ? `, ${sc.cast.map(title).join(", ")}` : ""}`;
  const status = $("#s-status");
  status.className = "status " + st;
  status.textContent = STATUS_TEXT[st];
  $("#lock").textContent = pl.locked ? "Reopen scene" : "Approve scene";
  $("#lock").className = "btn " + (pl.locked ? "" : "primary");

  $("#s-issues").innerHTML = p.issues.filter((i) => i.scene === sc.number && !i.dismissed).map((i) => issueHTML(i, false)).join("");

  const props = p.bible.props.filter((x) => x.scenes.includes(sc.number)).map((x) => x.name);
  $("#s-page").innerHTML = `<p class="heading">${esc(sc.heading)}</p>` + sc.lines.map((l) => `<p class="${l.type}">${markScript(l.text, props)}</p>`).join("");

  $("#s-summary").value = pl.summary || "";
  $("#s-mood").value = pl.mood || "";
  $("#sn-preview").textContent = [pl.summary, pl.mood].filter(Boolean).join(". ") || "Summary, mood and wardrobe";
  $("#s-wardrobe").innerHTML = sc.cast.map((n) => {
    const c = p.bible.characters.find((x) => x.name === n);
    return `<label>${esc(title(n))}'s wardrobe<input data-who="${esc(n)}" value="${esc(pl.wardrobe?.[n] || "")}" placeholder="${esc(c?.wardrobe || "As in the bible")}" maxlength="200"></label>`;
  }).join("");
  $("#shots").innerHTML = pl.shots.map((sh) => shotHTML(sh, sc)).join("");
  updateRuntime();
  setDirty(false);
  const locked = !!pl.locked;
  $$("#scene-form input, #scene-form textarea, #add-shot").forEach((el) => (el.disabled = locked));
  $$(".edit-btn").forEach((el) => (el.hidden = locked));
}

function opts(list, v) {
  return list.map((o) => `<option${o === v ? " selected" : ""}>${esc(o)}</option>`).join("");
}

function shotHTML(sh, sc) {
  const p = S.p;
  const flagged = p.issues.some((i) => i.shot === sh.id && !i.dismissed);
  const strays = sh.subjects.filter((n) => !sc.cast.includes(n));
  const who = [...sc.cast, ...strays].map((n) => `<label><input type="checkbox" name="who" value="${esc(n)}"${sh.subjects.includes(n) ? " checked" : ""}>${esc(title(n))}${strays.includes(n) ? " (not in scene)" : ""}</label>`).join("");
  const isNew = sh.id.startsWith("new");
  return `<li class="shot${flagged ? " flagged" : ""}" data-id="${esc(sh.id)}">
    <div class="frame">${frameSVG(sh, aspectNum(p.style.aspect))}
      <span class="tag">${isNew ? "New" : esc(sh.id)}</span><span class="dur">${sh.duration}s</span>
      ${sh.movement !== "Static" ? `<span class="move-tag">${esc(sh.movement)}</span>` : ""}
      <button type="button" class="btn small edit-btn" aria-label="Edit shot ${esc(sh.id)}">Edit</button></div>
    <div class="shot-info">
      <p class="spec">${esc(sh.size)}, ${esc(sh.angle.toLowerCase())}</p>
      <p class="desc">${esc(sh.description)}</p>
      <p class="chips">${sh.subjects.map((n) => `<span class="chip${sc.cast.includes(n) ? "" : " bad"}">${esc(title(n))}</span>`).join("")}</p>
      <div class="shot-actions">
        <button type="button" class="btn small copy-btn" data-copy="image" ${isNew ? "disabled" : ""}>${ICON.copy}Image prompt</button>
        <button type="button" class="btn small copy-btn" data-copy="video" ${isNew ? "disabled" : ""}>${ICON.copy}Video</button>
        ${isNew ? "" : `<button type="button" class="link-btn view-prompts">${sh.prompt_override ? "Your prompt" : "View"}</button>`}
      </div>
    </div>
    <div class="shot-edit" hidden>
      <div class="shot-grid">
        <label>Size<select name="size">${opts(p.choices.sizes, sh.size)}</select></label>
        <label>Angle<select name="angle">${opts(p.choices.angles, sh.angle)}</select></label>
        <label>Camera<select name="movement">${opts(p.choices.moves, sh.movement)}</select></label>
        <label>Seconds<input name="duration" type="number" min="1" max="30" value="${sh.duration}"></label>
      </div>
      <label>What we see<textarea name="description" maxlength="500">${esc(sh.description)}</textarea></label>
      ${who ? `<fieldset class="who"><legend>In shot</legend>${who}</fieldset>` : ""}
      <label class="own"${sh.prompt_override ? "" : " hidden"}>Your image prompt <textarea name="prompt_override" maxlength="2000" placeholder="Leave empty to use the generated prompt">${esc(sh.prompt_override || "")}</textarea></label>
      <div class="edit-foot">
        <button type="button" class="icon-btn" data-move="-1" aria-label="Move earlier" title="Move earlier">${ICON.up}</button>
        <button type="button" class="icon-btn" data-move="1" aria-label="Move later" title="Move later">${ICON.down}</button>
        <button type="button" class="icon-btn" data-remove aria-label="Remove shot" title="Remove shot">${ICON.trash}</button>
        <span class="spacer"></span>
        <button type="button" class="btn small primary done-btn">Done</button>
      </div>
    </div></li>`;
}

function readShot(li) {
  return {
    id: li.dataset.id.startsWith("new") ? "" : li.dataset.id,
    size: $("[name=size]", li).value,
    angle: $("[name=angle]", li).value,
    movement: $("[name=movement]", li).value,
    duration: Math.max(1, Math.min(30, +$("[name=duration]", li).value || 4)),
    description: $("[name=description]", li).value,
    subjects: $$("[name=who]:checked", li).map((c) => c.value),
    prompt_override: $("[name=prompt_override]", li).value.trim() || null,
  };
}
const collectShots = () => $$("#shots .shot").map(readShot);

function refreshShotView(li) {
  const sh = readShot(li);
  const sc = curScene();
  $(".frame svg", li).outerHTML = frameSVG(sh, aspectNum(S.p.style.aspect));
  $(".dur", li).textContent = `${sh.duration}s`;
  const mv = $(".move-tag", li);
  if (sh.movement === "Static") mv?.remove();
  else if (mv) mv.textContent = sh.movement;
  else $(".dur", li).insertAdjacentHTML("afterend", `<span class="move-tag">${esc(sh.movement)}</span>`);
  $(".spec", li).textContent = `${sh.size}, ${sh.angle.toLowerCase()}`;
  $(".desc", li).textContent = sh.description;
  $(".chips", li).innerHTML = sh.subjects.map((n) => `<span class="chip${sc.cast.includes(n) ? "" : " bad"}">${esc(title(n))}</span>`).join("");
}

function updateRuntime() {
  const shots = $$("#shots .shot").map(readShot);
  $("#s-runtime").textContent = `${plural(shots.length, "shot")}, ${shots.reduce((a, s) => a + s.duration, 0)} seconds`;
}

function setDirty(on) {
  S.dirty = on;
  $("#savebar").hidden = !on;
  if (on) $("#savebar-text").textContent = `Unsaved changes in scene ${S.scene}`;
}

function openEdit(li, on) {
  li.classList.toggle("editing", on);
  $(".shot-edit", li).hidden = !on;
  $(".shot-info", li).hidden = on;
  $(".edit-btn", li).hidden = on;
  if (on) $("[name=description]", li).focus();
  else refreshShotView(li);
}

$("#scene-form").addEventListener("input", (e) => {
  setDirty(true);
  const li = e.target.closest(".shot");
  if (li && ["size", "angle", "movement", "who", "duration"].includes(e.target.name)) refreshShotView(li);
  updateRuntime();
});
$("#scene-form").addEventListener("submit", (e) => e.preventDefault());

$("#shots").addEventListener("click", (e) => {
  const li = e.target.closest(".shot");
  const b = e.target.closest("button");
  if (!li || !b) return;
  if (b.classList.contains("edit-btn")) openEdit(li, true);
  else if (b.classList.contains("done-btn")) { openEdit(li, false); b.blur(); }
  else if (b.dataset.copy) {
    const text = S.p.prompts[li.dataset.id]?.[b.dataset.copy];
    if (text) copy(text, b.dataset.copy === "image" ? "Image prompt" : "Video prompt");
  } else if (b.classList.contains("view-prompts")) openPrompts(li.dataset.id);
  else if (b.dataset.move) {
    const sib = +b.dataset.move < 0 ? li.previousElementSibling : li.nextElementSibling;
    if (!sib) return;
    +b.dataset.move < 0 ? sib.before(li) : sib.after(li);
    b.focus();
    setDirty(true);
  } else if ("remove" in b.dataset) {
    li.remove();
    setDirty(true);
    updateRuntime();
    toast("Shot removed. Save the scene to keep the change.");
  }
});

let newCount = 0;
$("#add-shot").addEventListener("click", () => {
  const sh = { id: `new${++newCount}`, size: "Medium", angle: "Eye level", movement: "Static", duration: 4, description: "", subjects: [], prompt_override: null };
  $("#shots").insertAdjacentHTML("beforeend", shotHTML(sh, curScene()));
  const li = $("#shots").lastElementChild;
  openEdit(li, true);
  li.scrollIntoView({ block: "center", behavior: "smooth" });
  setDirty(true);
  updateRuntime();
});

async function saveScene(extra = {}) {
  const wardrobe = {};
  $$("#s-wardrobe input").forEach((i) => { if (i.value.trim()) wardrobe[i.dataset.who] = i.value.trim(); });
  const body = { summary: $("#s-summary").value, mood: $("#s-mood").value, wardrobe, shots: collectShots(), ...extra };
  const p = await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: body });
  setDirty(false);
  setProject(p);
  return p;
}
$("#save").addEventListener("click", async () => {
  $("#save").disabled = true;
  try {
    const p = await saveScene();
    const open = p.issues.filter((i) => i.scene === S.scene && !i.dismissed).length;
    toast(open ? `Saved. ${plural(open, "continuity note")} for this scene.` : "Saved.");
  } catch (err) {
    toast(err.message, true);
  } finally {
    $("#save").disabled = false;
  }
});
$("#discard").addEventListener("click", () => { setDirty(false); renderScene(); toast("Changes discarded."); });
document.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s" && S.dirty) { e.preventDefault(); $("#save").click(); }
});

$("#lock").addEventListener("click", async () => {
  const pl = curPlan();
  try {
    if (pl.locked) {
      setProject(await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: { locked: false } }));
      toast(`Scene ${S.scene} reopened.`);
      return;
    }
    const p = S.dirty ? await saveScene({ locked: true }) : (setProject(await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: { locked: true } })), S.p);
    const next = p.script.scenes.find((s) => s.number > S.scene && !p.plan.find((x) => x.number === s.number)?.locked);
    toast(next ? `Scene ${S.scene} approved. Here's scene ${next.number}.` : p.locked === p.scene_count ? "Every scene is approved." : `Scene ${S.scene} approved.`);
    if (next) go(`#/p/${p.id}/scene/${next.number}`);
  } catch (e) {
    toast(e.message, true);
  }
});

/* ---------- prompts dialog ---------- */
let promptShot = null;
function openPrompts(id) {
  const pr = S.p.prompts[id];
  if (!pr) return;
  promptShot = id;
  $("#pd-title").textContent = `Shot ${id}`;
  $("#pd-image").textContent = pr.image;
  $("#pd-video").textContent = pr.video;
  $("#pd-custom").hidden = !pr.custom;
  $("#pd-own").hidden = !!curPlan()?.locked;
  $("#pd-own").textContent = pr.custom ? "Change my prompt" : "Write my own image prompt";
  $("#prompt-dialog").showModal();
}
$("#prompt-dialog").addEventListener("click", (e) => {
  const b = e.target.closest("[data-copy]");
  if (b && promptShot) copy(S.p.prompts[promptShot][b.dataset.copy], b.dataset.copy === "image" ? "Image prompt" : "Video prompt");
});
$("#pd-own").addEventListener("click", () => {
  $("#prompt-dialog").close();
  const li = $$("#shots .shot").find((x) => x.dataset.id === promptShot);
  if (!li) return;
  openEdit(li, true);
  const own = $(".own", li);
  own.hidden = false;
  const ta = $("textarea", own);
  if (!ta.value) ta.value = S.p.prompts[promptShot].image;
  ta.focus();
  setDirty(true);
});

/* ---------- continuity ---------- */
function issueHTML(i, withLink = true) {
  const glyph = `<span class="glyph ${i.dismissed ? "locked" : i.severity === "fail" ? "needs_review" : "check"}">${i.dismissed ? ICON.check : i.severity === "fail" ? "!" : ""}</span>`;
  const go = withLink ? (i.scene ? `<a class="btn small" href="#/p/${S.p.id}/scene/${i.scene}">Scene ${i.scene}</a>` : `<a class="btn small" href="#/p/${S.p.id}/bible">Open bible</a>`) : "";
  return `<div class="issue${i.dismissed ? " done" : ""}">${glyph}
    <div><h3>${esc(i.title)}</h3><p>${esc(i.detail)}</p></div>
    <div class="issue-actions">${go}<button type="button" class="btn small" data-issue="${esc(i.id)}" data-on="${i.dismissed ? 0 : 1}">${i.dismissed ? "Reopen" : "It's intended"}</button></div></div>`;
}
function renderContinuity() {
  const open = S.p.issues.filter((i) => !i.dismissed).sort((a, b) => (a.severity === b.severity ? (a.scene || 0) - (b.scene || 0) : a.severity === "fail" ? -1 : 1));
  const done = S.p.issues.filter((i) => i.dismissed);
  $("#c-open").innerHTML = open.length ? open.map((i) => issueHTML(i)).join("")
    : `<div class="empty-state">${ICON.done}<h3>No continuity notes</h3><p>Wardrobe, light and cast line up across every scene.</p></div>`;
  $("#c-done-wrap").hidden = !done.length;
  $("#c-done-sum").textContent = `Marked as intended (${done.length})`;
  $("#c-done").innerHTML = done.map((i) => issueHTML(i)).join("");
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-issue]");
  if (!b) return;
  b.disabled = true;
  try {
    const on = b.dataset.on === "1";
    if (S.dirty) await saveScene();
    setProject(await api(`/api/projects/${S.p.id}/issues/${b.dataset.issue}`, { method: "POST", json: { dismissed: on } }));
    toast(on ? "Marked as intended." : "Reopened.");
  } catch (err) {
    b.disabled = false;
    toast(err.message, true);
  }
});

/* ---------- bible ---------- */
function entryHTML(kind, x) {
  const name = kind === "props" ? x.name : title(x.name);
  const src = { ai: "Written from the script", rules: "From the script", edited: "Edited by you" }[x.source] || "";
  const missing = kind !== "props" && !x.description;
  const initials = name.split(/\s+/).map((w) => w[0]).join("").slice(0, 2).toUpperCase();
  const avatar = kind === "characters" ? `<span class="avatar">${esc(initials)}</span>` : `<span class="avatar ${kind === "locations" ? "loc" : "prop"}">${kind === "locations" ? ICON.place : ICON.prop}</span>`;
  const links = x.scenes.map((n) => `<a href="#/p/${S.p.id}/scene/${n}" aria-label="Scene ${n}">${n}</a>`).join("");
  return `<form class="entry${missing ? " missing" : ""}" data-kind="${kind}" data-id="${esc(x.id)}" autocomplete="off">
    <header>${avatar}<div><h3>${esc(name)}</h3><div class="scene-links">${links}</div></div></header>
    ${x.found === false ? '<p class="warn-line">The script never mentions this prop.</p>' : ""}
    <label>${kind === "characters" ? "Look" : "Description"}<textarea name="description" maxlength="${kind === "props" ? 300 : 400}" placeholder="${kind === "characters" ? "Age, build, face, hair" : kind === "locations" ? "Materials, colours, light" : "What it looks like"}">${esc(x.description)}</textarea></label>
    ${kind === "characters" ? `<label>Usual wardrobe<input name="wardrobe" maxlength="200" value="${esc(x.wardrobe)}"></label>` : ""}
    <div class="entry-foot"><span class="src">${src}</span><span>
      ${kind === "props" ? `<button type="button" class="link-btn" data-del-prop="${esc(x.id)}">Remove</button> ` : ""}
      <button type="submit" class="btn small primary" hidden>Save</button></span></div>
  </form>`;
}
function renderBible() {
  const b = S.p.bible;
  for (const k of ["characters", "locations", "props"]) {
    $(`#n-${k}`).textContent = b[k].length;
    $(`#b-${k}`).innerHTML = b[k].map((x) => entryHTML(k, x)).join("");
  }
}
$("#view-bible").addEventListener("input", (e) => {
  const f = e.target.closest(".entry");
  if (f) $("button[type=submit]", f).hidden = false;
});
$("#view-bible").addEventListener("submit", async (e) => {
  const f = e.target.closest(".entry");
  if (!f) return;
  e.preventDefault();
  const json = { description: f.description.value };
  if (f.wardrobe) json.wardrobe = f.wardrobe.value;
  try {
    setProject(await api(`/api/projects/${S.p.id}/bible/${f.dataset.kind}/${encodeURIComponent(f.dataset.id)}`, { method: "PUT", json }));
    toast("Saved. Every prompt that uses it is updated.");
  } catch (err) {
    toast(err.message, true);
  }
});
$("#view-bible").addEventListener("click", async (e) => {
  const b = e.target.closest("[data-del-prop]");
  if (!b) return;
  if (!(await ask("Remove this prop?", "It's taken out of the bible and out of every prompt.", "Remove prop", true))) return;
  try {
    setProject(await api(`/api/projects/${S.p.id}/bible/props/${encodeURIComponent(b.dataset.delProp)}`, { method: "DELETE" }));
    toast("Prop removed.");
  } catch (err) {
    toast(err.message, true);
  }
});
$("#add-prop").addEventListener("submit", async (e) => {
  e.preventDefault();
  const f = e.target;
  const scenes = f.scenes.value.split(/[^0-9]+/).filter(Boolean).map(Number);
  try {
    setProject(await api(`/api/projects/${S.p.id}/bible/props`, { method: "POST", json: { name: f.name.value, description: f.description.value, scenes } }));
    f.reset();
    toast("Prop added.");
  } catch (err) {
    toast(err.message, true);
  }
});

/* ---------- settings ---------- */
const PRESETS = [
  ["Natural 35mm", "cinematic still, 35mm film, natural colour, shallow depth of field"],
  ["Black and white", "black and white 35mm film still, high contrast, fine grain"],
  ["Warm vintage", "1970s film still, warm faded colour, soft grain, gentle halation"],
  ["Neon noir", "night-time neo-noir still, neon reflections, deep shadows, anamorphic lens"],
  ["Documentary", "handheld documentary still, available light, muted colour, 16mm grain"],
];
function renderSettings() {
  $("#l-title").value = S.p.title;
  $("#l-look").value = S.p.style.look;
  $("#l-msg").textContent = "";
  markPreset();
  $("#presets").innerHTML = PRESETS.map(([n, v]) => `<button type="button" class="preset" data-look="${esc(v)}" aria-pressed="${v === S.p.style.look}">${esc(n)}</button>`).join("");
  $("#l-aspects").innerHTML = S.p.choices.aspects.map((a) => `<label class="aspect"><input type="radio" name="aspect" value="${esc(a)}"${a === S.p.style.aspect ? " checked" : ""}><span class="shape" data-ar="${aspectNum(a)}"></span>${esc(a)}</label>`).join("");
  $$("#l-aspects .shape").forEach((el) => {
    const ar = +el.dataset.ar;
    el.style.setProperty("aspect-ratio", String(ar));
    if (ar < 1) el.style.setProperty("width", `${46 * ar}px`);
  });
}
function markPreset() {
  $$("#presets .preset").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.look === $("#l-look").value.trim())));
}
$("#presets").addEventListener("click", (e) => {
  const b = e.target.closest(".preset");
  if (!b) return;
  $("#l-look").value = b.dataset.look;
  markPreset();
});
$("#l-look").addEventListener("input", markPreset);
$("#look-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    const aspect = $("#l-aspects input:checked")?.value;
    setProject(await api(`/api/projects/${S.p.id}/style`, { method: "PUT", json: { title: $("#l-title").value, look: $("#l-look").value, aspect } }));
    toast("Settings saved. Every prompt uses the new look.");
  } catch (err) {
    $("#l-msg").textContent = err.message;
  }
});
$("#rebuild").addEventListener("click", async () => {
  const locked = S.p.locked;
  if (!(await ask("Break the script down again?", `The bible and every shot are replaced${locked ? `, except in ${plural(locked, "approved scene")}` : ""}. Your other edits are lost.`, "Break it down again", true))) return;
  working(true, "Breaking the script down again…");
  try {
    setProject(await api(`/api/projects/${S.p.id}/rebuild`, { method: "POST" }));
    toast("New breakdown ready.");
  } catch (err) {
    toast(err.message, true);
  } finally {
    working(false);
  }
});
$("#delete").addEventListener("click", async () => {
  if (!(await ask("Delete this production?", "The script, its bible and every shot are deleted from the server. This can't be undone.", "Delete production", true))) return;
  try {
    await api(`/api/projects/${S.p.id}`, { method: "DELETE" });
    setDirty(false);
    toast("Production deleted.");
    go("#/");
  } catch (err) {
    toast(err.message, true);
  }
});

/* ---------- export menu, privacy ---------- */
const exBtn = $("#export-btn"), exMenu = $("#export-menu");
const closeMenu = () => { exMenu.hidden = true; exBtn.setAttribute("aria-expanded", "false"); };
exBtn.addEventListener("click", () => {
  const open = exMenu.hidden;
  exMenu.hidden = !open;
  exBtn.setAttribute("aria-expanded", String(open));
  if (open) $("a", exMenu).focus();
});
document.addEventListener("click", (e) => { if (!e.target.closest(".menu-wrap")) closeMenu(); });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !exMenu.hidden) { closeMenu(); exBtn.focus(); } });
exMenu.addEventListener("click", (e) => {
  if (S.dirty && e.target.closest("a")) toast("Unsaved changes aren't in the export. Save the scene first.", true);
  closeMenu();
});
$("#privacy-open").addEventListener("click", () => $("#privacy").showModal());

/* ---------- start ---------- */
(async () => {
  try {
    S.status = await api("/api/status");
  } catch { /* keep defaults */ }
  const days = Math.round(S.status.ttl_days);
  $("#ttl-note").textContent = `Productions are deleted ${plural(days, "day")} after your last change.`;
  $$(".ttl").forEach((el) => (el.textContent = plural(days, "day")));
  if (!S.status.ai) $("#privacy-ai").textContent = "The breakdown is made on this server. Your script isn't sent to any AI service.";
  route();
})();
