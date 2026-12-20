"use strict";
/* AI Film Director web app. Plain JS, no build step. */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const title = (s) => String(s || "").toLowerCase().replace(/(^|\s)(\S)/g, (m, a, b) => a + b.toUpperCase());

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
  setTimeout(() => t.remove(), err ? 6000 : 3200);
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

/* ---------- state ---------- */
const S = { p: null, scene: 1, tab: "scene", dirty: false, status: { ai: true, ttl_days: 7 }, lastHash: "" };
const NIGHT = new Set(["NIGHT", "EVENING", "DUSK"]);
const stripClass = (sc, t) => `${sc.int_ext.startsWith("EXT") ? "ext" : "int"}-${NIGHT.has(t) ? "night" : "day"}`;
const STATUS_TEXT = { ready: "Ready", check: "Worth a look", needs_review: "Needs fixing", locked: "Locked" };
const timeAgo = (t) => {
  const s = Date.now() / 1000 - t;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} days ago`;
};
const eighths = (n) => { const p = Math.floor(n / 8), r = n % 8; return p ? `${p}${r ? ` ${r}/8` : ""} page${p > 1 || r ? "s" : ""}` : `${r}/8 page`; };

/* ---------- routing ---------- */
// #/  ·  #/p/{id}/scene/{n}  ·  #/p/{id}/bible  ·  #/p/{id}/continuity  ·  #/p/{id}/look
function parseHash() {
  const m = location.hash.match(/^#\/p\/([A-Za-z0-9_-]{16})(?:\/(scene|bible|continuity|look)(?:\/(\d+))?)?/);
  return m ? { id: m[1], tab: m[2] || "scene", scene: m[3] ? +m[3] : null } : { id: null };
}
const go = (h) => { if (location.hash !== h) location.hash = h; else route(); };

async function route() {
  const r = parseHash();
  if (S.dirty && S.lastHash && location.hash !== S.lastHash) {
    const target = location.hash;
    history.replaceState(null, "", S.lastHash);
    const leave = await ask("Leave without saving?", "Your changes to this scene haven't been saved.", "Discard changes", true);
    if (!leave) return;
    S.dirty = false;
    history.replaceState(null, "", target);
  }
  S.lastHash = location.hash;
  if (!r.id) return showHome();
  try {
    if (!S.p || S.p.id !== r.id) S.p = await api(`/api/projects/${r.id}`);
  } catch (e) {
    toast(e.message, true);
    history.replaceState(null, "", "#/");
    return showHome();
  }
  if (r.tab !== S.tab || (r.scene && r.scene !== S.scene)) window.scrollTo(0, 0);
  S.tab = r.tab;
  S.scene = r.tab === "scene" && r.scene && S.p.script.scenes.some((s) => s.number === r.scene) ? r.scene : (r.tab === "scene" ? S.scene : S.scene);
  if (!S.p.script.scenes.some((s) => s.number === S.scene)) S.scene = S.p.script.scenes[0].number;
  showProject();
}
window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (e) => { if (S.dirty) { e.preventDefault(); e.returnValue = ""; } });

/* ---------- home ---------- */
async function showHome() {
  S.p = null;
  $("#home").hidden = false;
  $("#project").hidden = true;
  $("#project-bar").hidden = true;
  $("#export-wrap").hidden = true;
  document.title = "AI Film Director: from screenplay to shot list";
  try {
    const list = await api("/api/projects");
    $("#recent").hidden = !list.length;
    $("#recent-list").innerHTML = list.map((p) => `<li><a href="#/p/${p.id}/scene">
      <b>${esc(p.title)}</b><span class="when">changed ${timeAgo(p.updated)}</span>
      <span>${p.scene_count} scenes, ${p.shot_count} shots, ${p.locked} locked</span><span class="when">${esc(p.source)}</span></a></li>`).join("");
  } catch (e) {
    toast(e.message, true);
  }
}

const WORKING = ["Reading the script…", "Writing the production bible…", "Planning the shots…", "Writing prompts and checking continuity…"];
async function create(promise) {
  const w = $("#working");
  w.hidden = false;
  $("#start-msg").textContent = "";
  $("#start-msg").classList.remove("err");
  let i = 0;
  $("#working-text").textContent = WORKING[0];
  const timer = setInterval(() => { i = Math.min(i + 1, WORKING.length - 1); $("#working-text").textContent = WORKING[i]; }, 2600);
  try {
    const p = await promise();
    S.p = p;
    $("#paste").value = "";
    $("#paste-go").disabled = true;
    go(`#/p/${p.id}/scene/${p.script.scenes[0].number}`);
  } catch (e) {
    $("#start-msg").textContent = e.message;
    $("#start-msg").classList.add("err");
  } finally {
    clearInterval(timer);
    w.hidden = true;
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
$("#paste-form").addEventListener("submit", (e) => {
  e.preventDefault();
  create(() => api("/api/projects/text", { method: "POST", json: { text: $("#paste").value } }));
});
$("#sample").addEventListener("click", () => create(() => api("/api/projects/sample", { method: "POST" })));
const drop = $("#drop");
["dragenter", "dragover"].forEach((t) => document.addEventListener(t, (e) => { if (!$("#home").hidden) { e.preventDefault(); drop.classList.add("over"); } }));
["dragleave", "drop"].forEach((t) => document.addEventListener(t, (e) => { e.preventDefault(); if (t === "drop" || !e.relatedTarget) drop.classList.remove("over"); }));
document.addEventListener("drop", (e) => { if (!$("#home").hidden && e.dataTransfer?.files?.length) upload(e.dataTransfer.files[0]); });

/* ---------- project ---------- */
function setProject(p) {
  S.p = p;
  showProject();
}

function showProject() {
  const p = S.p;
  $("#home").hidden = true;
  $("#project").hidden = false;
  $("#project-bar").hidden = false;
  $("#export-wrap").hidden = false;
  $("#p-title").textContent = p.title;
  const mins = Math.round(p.plan.reduce((a, x) => a + x.shots.reduce((b, s) => b + s.duration, 0), 0) / 6) / 10;
  $("#p-meta").textContent = `${p.scene_count} scenes, ${p.pages} pages, ${p.shot_count} shots, about ${mins} min`;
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
  const open = p.issues.filter((i) => !i.dismissed).length;
  const fails = p.issues.filter((i) => !i.dismissed && i.severity === "fail").length;
  $("#issue-count").textContent = open || "";
  $("#issue-count").classList.toggle("has", fails > 0);
  const notes = [...p.notes];
  if (p.made_by === "rules" && !p.notes.length) notes.push("This breakdown was made from the script alone, so character and location descriptions are empty. Add them on the Bible tab to make the prompts consistent.");
  $("#notes").innerHTML = notes.map((n) => `<p class="note">${esc(n)}</p>`).join("");
  $$(".view").forEach((v) => (v.hidden = v.id !== `view-${S.tab}`));
  ({ scene: renderScene, bible: renderBible, continuity: renderContinuity, look: renderLook })[S.tab]();
}

function renderStrips() {
  const p = S.p;
  const total = p.script.scenes.reduce((a, s) => a + s.eighths, 0);
  $("#board-meta").textContent = `${p.locked} of ${p.scene_count} locked`;
  $("#strips").innerHTML = p.script.scenes.map((sc, i) => {
    const st = p.status[sc.number];
    const shots = (p.plan.find((x) => x.number === sc.number) || { shots: [] }).shots.length;
    const current = S.tab === "scene" && sc.number === S.scene;
    return `<li><a class="strip ${stripClass(sc, p.times[i])}" href="#/p/${p.id}/scene/${sc.number}" ${current ? 'aria-current="true"' : ""}
      title="${esc(sc.heading)}">
      <span class="n">${sc.number}</span>
      <span class="mid"><span class="loc">${esc(title(sc.location))}</span><span class="cast">${esc(sc.cast.map(title).join(", ") || "No cast")}</span></span>
      <span class="side"><span class="flag ${st}" role="img" aria-label="${STATUS_TEXT[st]}" title="${STATUS_TEXT[st]}"></span>
      <span>${sc.eighths}/8</span><span>${shots} sh</span></span></a></li>`;
  }).join("");
  void total;
  // On narrow screens the strips scroll sideways: bring the open scene into view.
  const cur = $(".strip[aria-current]");
  const ol = $("#strips");
  if (cur && ol.scrollWidth > ol.clientWidth) ol.scrollLeft = Math.max(0, cur.parentElement.offsetLeft - 12);
}

/* ---------- scene ---------- */
function frameSVG(shot) {
  // A rough composition sketch: how big the people are in frame, by shot size.
  const W = 239, H = 100;
  const n = Math.max(1, Math.min(4, shot.subjects.length));
  const g = [];
  const fig = (x, y, r, full) => {
    const bodyH = full ? r * 5.2 : r * 8;
    return `<circle cx="${x}" cy="${y}" r="${r}" fill="#1D1F24"/><rect x="${x - r * 1.55}" y="${y + r * 1.15}" width="${r * 3.1}" height="${bodyH}" rx="${r * 0.9}" fill="#1D1F24"/>`;
  };
  const row = (r, y, full) => {
    const gap = Math.max(r * 4.2, 18);
    const start = W / 2 - ((n - 1) * gap) / 2;
    for (let i = 0; i < n; i++) g.push(fig(start + i * gap, y, r, full));
  };
  const ground = (y) => g.push(`<path d="M0 ${y}H${W}" stroke="#9AA1AD" stroke-width="1.5"/>`);
  const hills = () => g.push(`<path d="M0 62 Q40 40 80 56 T160 50 T239 58" fill="none" stroke="#9AA1AD" stroke-width="1.5"/>`);
  const s = shot.size;
  if (s === "Insert") {
    g.push(`<rect x="88" y="30" width="63" height="42" rx="3" fill="none" stroke="#1D1F24" stroke-width="3"/><path d="M98 52h43" stroke="#1D1F24" stroke-width="3"/>`);
  } else if (!shot.subjects.length) {
    hills(); ground(74);
    if (s !== "Extreme wide" && s !== "Wide") g.push(`<rect x="100" y="38" width="40" height="36" fill="none" stroke="#6B717C" stroke-width="2"/>`);
  } else if (s === "Extreme wide") { hills(); ground(74); row(2.4, 62, true); }
  else if (s === "Wide") { ground(80); row(4, 54, true); }
  else if (s === "Full") { ground(92); row(7, 26, true); }
  else if (s === "Medium wide") { row(9, 32, false); }
  else if (s === "Medium" || s === "Two-shot") { row(s === "Two-shot" ? 12 : 14, 36, false); }
  else if (s === "Medium close-up") { row(19, 40, false); }
  else if (s === "Close-up") { row(28, 50, false); }
  else if (s === "Extreme close-up") { g.push(`<circle cx="${W / 2}" cy="60" r="70" fill="#1D1F24"/><circle cx="96" cy="44" r="7" fill="#F4F5F7"/><circle cx="143" cy="44" r="7" fill="#F4F5F7"/>`); }
  else if (s === "Over-the-shoulder") { g.push(fig(150, 38, 13, false)); g.push(`<ellipse cx="46" cy="96" rx="56" ry="58" fill="#4A4F59"/>`); }
  else if (s === "POV") { row(10, 40, false); g.push(`<rect x="0" y="0" width="${W}" height="${H}" fill="none" stroke="#1D1F24" stroke-width="16" stroke-dasharray="40 159 40 0" opacity=".25"/>`); }
  else row(14, 36, false);
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${g.join("")}</svg>`;
}

function markScript(text, terms) {
  let html = esc(text);
  for (const t of terms) {
    if (!t) continue;
    const re = new RegExp(`\\b(${t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})\\b`, "gi");
    html = html.replace(re, "<mark>$1</mark>");
  }
  return html;
}

function renderScene() {
  const p = S.p;
  const idx = p.script.scenes.findIndex((s) => s.number === S.scene);
  const sc = p.script.scenes[idx];
  const pl = p.plan.find((x) => x.number === sc.number);
  const st = p.status[sc.number];
  const t = p.times[idx];
  $("#s-slug").textContent = `${sc.number}. ${sc.heading}`;
  const speakers = new Set(sc.lines.filter((l) => l.type === "character").map((l) => l.text.replace(/\s*\(.*$/, "").replace(/^@/, "").trim().toUpperCase()));
  $("#s-meta").textContent = `${eighths(sc.eighths)}, story day ${p.days[idx]}${t && t !== sc.time ? `, ${t.toLowerCase()} (continues)` : ""}. ${sc.cast.length ? "Cast: " + sc.cast.map(title).join(", ") : "No cast"}`;
  const status = $("#s-status");
  status.className = "status " + st;
  status.textContent = STATUS_TEXT[st];
  $("#lock").textContent = pl.locked ? "Unlock scene" : "Lock scene";
  $("#lock").title = pl.locked ? "Allow changes to this scene" : "Mark this scene as approved. A new breakdown won't change it.";

  const mine = p.issues.filter((i) => i.scene === sc.number && !i.dismissed);
  $("#s-issues").innerHTML = mine.map(issueHTML).join("");

  const props = p.bible.props.filter((x) => x.scenes.includes(sc.number)).map((x) => x.name);
  const wear = Object.values(pl.wardrobe || {});
  $("#s-page").innerHTML = `<p class="heading">${esc(sc.heading)}</p>` + sc.lines.map((l) => `<p class="${l.type}">${markScript(l.text, [...props, ...wear])}</p>`).join("");

  const f = $("#scene-form");
  f.summary.value = pl.summary || "";
  f.mood.value = pl.mood || "";
  $("#s-wardrobe").hidden = !sc.cast.length;
  $("#s-wardrobe-rows").innerHTML = sc.cast.map((n) => {
    const c = p.bible.characters.find((x) => x.name === n);
    return `<label class="w-row"><span>${esc(title(n))}</span><input data-who="${esc(n)}" value="${esc(pl.wardrobe?.[n] || "")}" placeholder="${esc(c?.wardrobe ? "Default: " + c.wardrobe : "As in the bible")}" maxlength="200"></label>`;
  }).join("");
  $("#shots").innerHTML = pl.shots.map((sh) => shotHTML(sh, sc, speakers)).join("");
  updateRuntime();
  S.dirty = false;
  $("#s-save").disabled = true;
  $("#s-msg").textContent = pl.locked ? "This scene is locked. Unlock it to make changes." : "";
  $$("input, select, textarea, #add-shot, .shot-tools button, .edit-prompt", f).forEach((el) => (el.disabled = !!pl.locked));
}

function options(list, v) {
  return list.map((o) => `<option${o === v ? " selected" : ""}>${esc(o)}</option>`).join("");
}

function shotHTML(sh, sc, speakers) {
  const p = S.p;
  const pr = p.prompts[sh.id] || { image: "", video: "", custom: false };
  const flagged = p.issues.some((i) => i.shot === sh.id && !i.dismissed && i.severity === "fail");
  const who = sc.cast.map((n) => `<label><input type="checkbox" name="who" value="${esc(n)}"${sh.subjects.includes(n) ? " checked" : ""}>${esc(title(n))}${speakers.has(n) ? "" : ""}</label>`).join("");
  const strays = sh.subjects.filter((n) => !sc.cast.includes(n)).map((n) => `<label><input type="checkbox" name="who" value="${esc(n)}" checked>${esc(title(n))} (not in scene)</label>`).join("");
  return `<li class="shot${flagged ? " flagged" : ""}" data-id="${esc(sh.id)}">
    <div><div class="frame">${frameSVG(sh)}</div><span class="shot-id">Shot ${esc(sh.id)}</span></div>
    <div class="shot-body">
      <div class="shot-grid">
        <select name="size" aria-label="Shot size">${options(p.choices.sizes, sh.size)}</select>
        <select name="angle" aria-label="Camera angle">${options(p.choices.angles, sh.angle)}</select>
        <select name="movement" aria-label="Camera movement">${options(p.choices.moves, sh.movement)}</select>
        <input name="duration" type="number" min="1" max="30" value="${sh.duration}" aria-label="Seconds" title="Seconds">
      </div>
      <textarea name="description" aria-label="What we see" maxlength="500">${esc(sh.description)}</textarea>
      <div class="who"><span class="lbl">In shot:</span>${who}${strays}${sc.cast.length ? "" : '<span class="lbl">no cast in this scene</span>'}</div>
      <details class="prompt-box">
        <summary>Prompts${pr.custom ? ' <span class="custom-tag">image prompt edited</span>' : ""}</summary>
        <p class="prompt-text" data-kind="image"><strong>Image</strong>\n${esc(pr.image)}</p>
        <p class="prompt-text" data-kind="video"><strong>Video</strong>\n${esc(pr.video)}</p>
        <div class="prompt-actions">
          <button type="button" class="btn small copy" data-copy="image">Copy image prompt</button>
          <button type="button" class="btn small copy" data-copy="video">Copy video prompt</button>
          <button type="button" class="link-btn edit-prompt">${pr.custom ? "Change edited prompt" : "Write my own image prompt"}</button>
        </div>
        <label class="own" ${sh.prompt_override ? "" : "hidden"}>Your image prompt <small>(replaces the generated one; leave empty to go back)</small>
          <textarea name="prompt_override" maxlength="2000">${esc(sh.prompt_override || "")}</textarea></label>
      </details>
      <div class="prompt-actions shot-foot">
        <span class="shot-tools">
          <button type="button" class="icon-btn" data-move="-1" aria-label="Move shot ${esc(sh.id)} up" title="Move up">↑</button>
          <button type="button" class="icon-btn" data-move="1" aria-label="Move shot ${esc(sh.id)} down" title="Move down">↓</button>
          <button type="button" class="icon-btn" data-remove aria-label="Remove shot ${esc(sh.id)}" title="Remove shot">✕</button>
        </span>
      </div>
    </div></li>`;
}

function collectShots() {
  return $$("#shots .shot").map((li) => ({
    id: li.dataset.id.startsWith("new") ? "" : li.dataset.id,
    size: $("[name=size]", li).value,
    angle: $("[name=angle]", li).value,
    movement: $("[name=movement]", li).value,
    duration: +$("[name=duration]", li).value || 4,
    description: $("[name=description]", li).value,
    subjects: $$("[name=who]:checked", li).map((c) => c.value),
    prompt_override: $("[name=prompt_override]", li).value.trim() || null,
  }));
}

function updateRuntime() {
  const secs = $$("#shots [name=duration]").reduce((a, el) => a + (+el.value || 0), 0);
  const n = $$("#shots .shot").length;
  $("#s-runtime").textContent = `${n} shot${n === 1 ? "" : "s"}, ${secs} seconds`;
}

function markDirty() {
  S.dirty = true;
  $("#s-save").disabled = false;
  $("#s-msg").textContent = "Unsaved changes";
  updateRuntime();
}
$("#scene-form").addEventListener("input", markDirty);
$("#scene-form").addEventListener("change", (e) => {
  const li = e.target.closest(".shot");
  if (li && ["size", "who"].includes(e.target.name)) {
    const i = $$("#shots .shot").indexOf(li);
    $(".frame", li).innerHTML = frameSVG(collectShots()[i]);
  }
});

$("#shots").addEventListener("click", async (e) => {
  const li = e.target.closest(".shot");
  if (!li) return;
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.copy) {
    const text = S.p.prompts[li.dataset.id]?.[b.dataset.copy];
    if (!text) return toast("Save the scene first to get prompts for a new shot.", true);
    try {
      await navigator.clipboard.writeText(text);
      toast(b.dataset.copy === "image" ? "Image prompt copied." : "Video prompt copied.");
    } catch {
      toast("Couldn't copy. Select the prompt text and copy it instead.", true);
    }
  } else if (b.classList.contains("edit-prompt")) {
    const own = $(".own", li);
    own.hidden = false;
    const ta = $("textarea", own);
    if (!ta.value) ta.value = S.p.prompts[li.dataset.id]?.image || "";
    ta.focus();
    markDirty();
  } else if (b.dataset.move) {
    const sib = +b.dataset.move < 0 ? li.previousElementSibling : li.nextElementSibling;
    if (!sib) return;
    +b.dataset.move < 0 ? sib.before(li) : sib.after(li);
    b.focus();
    markDirty();
  } else if ("remove" in b.dataset) {
    li.remove();
    markDirty();
  }
});

let newCount = 0;
$("#add-shot").addEventListener("click", () => {
  const sc = S.p.script.scenes.find((s) => s.number === S.scene);
  const sh = { id: `new${++newCount}`, size: "Medium", angle: "Eye level", movement: "Static", duration: 4, description: "", subjects: [], prompt_override: null };
  $("#shots").insertAdjacentHTML("beforeend", shotHTML(sh, sc, new Set()));
  const li = $("#shots").lastElementChild;
  $(".shot-id", li).textContent = "New shot";
  $(".prompt-box", li).hidden = true;
  $("[name=description]", li).focus();
  markDirty();
});

async function saveScene(extra = {}) {
  const f = $("#scene-form");
  const wardrobe = {};
  $$("#s-wardrobe-rows input").forEach((i) => { if (i.value.trim()) wardrobe[i.dataset.who] = i.value.trim(); });
  const body = { summary: f.summary.value, mood: f.mood.value, wardrobe, shots: collectShots(), ...extra };
  const p = await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: body });
  S.dirty = false;
  setProject(p);
  return p;
}
$("#scene-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("#s-save").disabled = true;
  try {
    const p = await saveScene();
    const open = p.issues.filter((i) => i.scene === S.scene && !i.dismissed).length;
    $("#s-msg").textContent = open ? `Saved. ${open} continuity note${open > 1 ? "s" : ""} for this scene.` : "Saved.";
  } catch (err) {
    $("#s-save").disabled = false;
    $("#s-msg").textContent = err.message;
  }
});
$("#lock").addEventListener("click", async () => {
  const pl = S.p.plan.find((x) => x.number === S.scene);
  try {
    if (pl.locked) {
      setProject(await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: { locked: false } }));
      toast(`Scene ${S.scene} unlocked.`);
    } else {
      const p = S.dirty ? await saveScene({ locked: true }) : (setProject(await api(`/api/projects/${S.p.id}/scenes/${S.scene}`, { method: "PUT", json: { locked: true } })), S.p);
      toast(`Scene ${S.scene} locked.`);
      const next = p.script.scenes.find((s) => s.number > S.scene && !p.plan.find((x) => x.number === s.number)?.locked);
      if (next) go(`#/p/${p.id}/scene/${next.number}`);
    }
  } catch (e) {
    toast(e.message, true);
  }
});

/* ---------- continuity ---------- */
function issueHTML(i) {
  const where = i.scene ? `<a href="#/p/${S.p.id}/scene/${i.scene}">Scene ${i.scene}${i.shot ? `, shot ${esc(i.shot)}` : ""}</a>`
    : `<a href="#/p/${S.p.id}/bible">Bible</a>`;
  return `<div class="issue ${i.severity}${i.dismissed ? " done" : ""}">
    <div><h3>${esc(i.title)}</h3><p>${esc(i.detail)}</p><p class="where">${where}</p></div>
    <div class="issue-actions"><button type="button" class="btn small" data-issue="${esc(i.id)}" data-on="${i.dismissed ? 0 : 1}">${i.dismissed ? "Reopen" : "Mark as intended"}</button></div></div>`;
}
function renderContinuity() {
  const open = S.p.issues.filter((i) => !i.dismissed).sort((a, b) => (a.severity === b.severity ? (a.scene || 0) - (b.scene || 0) : a.severity === "fail" ? -1 : 1));
  const done = S.p.issues.filter((i) => i.dismissed);
  $("#c-open").innerHTML = open.length ? open.map(issueHTML).join("") : `<p class="empty">No continuity notes. Every check passes.</p>`;
  $("#c-done-wrap").hidden = !done.length;
  $("#c-done-sum").textContent = `Marked as intended (${done.length})`;
  $("#c-done").innerHTML = done.map(issueHTML).join("");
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
  const p = S.p;
  const scenes = x.scenes.length ? `Scene${x.scenes.length > 1 ? "s" : ""} ${x.scenes.join(", ")}` : "No scenes";
  const name = kind === "props" ? x.name : title(x.name);
  const src = { ai: "Written by AI from the script", rules: "From the script", edited: "Edited by you" }[x.source] || "";
  const missing = kind !== "props" && !x.description;
  return `<form class="entry${missing ? " missing" : ""}" data-kind="${kind}" data-id="${esc(x.id)}" autocomplete="off">
    <header><h3>${esc(name)}</h3><span class="in">${scenes}</span></header>
    ${x.found === false ? '<p class="warn-line">The script never mentions this prop.</p>' : ""}
    <label>${kind === "characters" ? "Look" : "Description"}<textarea name="description" maxlength="${kind === "props" ? 300 : 400}" placeholder="${kind === "characters" ? "Age, build, face, hair, anything that should stay the same in every shot" : kind === "locations" ? "What the camera sees: materials, colours, light" : "What it looks like"}">${esc(x.description)}</textarea></label>
    ${kind === "characters" ? `<label>Usual wardrobe<input name="wardrobe" maxlength="200" value="${esc(x.wardrobe)}"></label>` : ""}
    <div class="entry-foot"><span class="src">${src}</span><span>
      ${kind === "props" ? `<button type="button" class="link-btn" data-del-prop="${esc(x.id)}">Remove</button> ` : ""}
      <button type="submit" class="btn small" hidden>Save</button></span></div>
  </form>`;
  void p;
}
function renderBible() {
  const b = S.p.bible;
  $("#b-characters").innerHTML = b.characters.map((x) => entryHTML("characters", x)).join("") || `<p class="empty">No characters found.</p>`;
  $("#b-locations").innerHTML = b.locations.map((x) => entryHTML("locations", x)).join("");
  $("#b-props").innerHTML = b.props.map((x) => entryHTML("props", x)).join("") || `<p class="empty">No props yet. Add one below.</p>`;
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
    const uses = Object.keys(S.p.prompts).length;
    toast(`Saved. Prompts updated (${uses} shots checked).`);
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

/* ---------- look ---------- */
function renderLook() {
  $("#l-title").value = S.p.title;
  $("#l-look").value = S.p.style.look;
  $("#l-aspect").innerHTML = options(S.p.choices.aspects, S.p.style.aspect);
  $("#l-msg").textContent = "";
}
$("#look-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    setProject(await api(`/api/projects/${S.p.id}/style`, { method: "PUT", json: { title: $("#l-title").value, look: $("#l-look").value, aspect: $("#l-aspect").value } }));
    $("#l-msg").textContent = "Saved. Every prompt now uses this look.";
  } catch (err) {
    $("#l-msg").textContent = err.message;
  }
});
$("#rebuild").addEventListener("click", async () => {
  const locked = S.p.locked;
  if (!(await ask("Break the script down again?", `The bible and every shot are replaced${locked ? `, except in the ${locked} locked scene${locked > 1 ? "s" : ""}` : ""}. Your other edits are lost.`, "Break it down again", true))) return;
  const w = $("#working");
  w.hidden = false;
  $("#working-text").textContent = "Breaking the script down again…";
  try {
    setProject(await api(`/api/projects/${S.p.id}/rebuild`, { method: "POST" }));
    toast("New breakdown ready.");
  } catch (err) {
    toast(err.message, true);
  } finally {
    w.hidden = true;
  }
});
$("#delete").addEventListener("click", async () => {
  if (!(await ask("Delete this script?", "The project, its bible and every shot are deleted from the server. This can't be undone.", "Delete script", true))) return;
  try {
    await api(`/api/projects/${S.p.id}`, { method: "DELETE" });
    S.dirty = false;
    toast("Script deleted.");
    go("#/");
  } catch (err) {
    toast(err.message, true);
  }
});

/* ---------- export menu, privacy ---------- */
const exBtn = $("#export-btn"), exMenu = $("#export-menu");
exBtn.addEventListener("click", () => {
  const open = exMenu.hidden;
  exMenu.hidden = !open;
  exBtn.setAttribute("aria-expanded", String(open));
  if (open) $("a", exMenu).focus();
});
document.addEventListener("click", (e) => { if (!e.target.closest(".menu-wrap")) { exMenu.hidden = true; exBtn.setAttribute("aria-expanded", "false"); } });
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !exMenu.hidden) { exMenu.hidden = true; exBtn.focus(); } });
exMenu.addEventListener("click", (e) => {
  if (S.dirty && e.target.closest("a")) toast("Unsaved changes in this scene aren't in the export. Save first.", true);
  exMenu.hidden = true;
});
$("#privacy-open").addEventListener("click", () => $("#privacy").showModal());

/* ---------- start ---------- */
(async () => {
  try {
    S.status = await api("/api/status");
  } catch { /* keep defaults */ }
  const days = Math.round(S.status.ttl_days);
  $("#ttl-note").textContent = `Scripts are deleted ${days} day${days === 1 ? "" : "s"} after your last change.`;
  $$(".ttl").forEach((el) => (el.textContent = `${days} day${days === 1 ? "" : "s"}`));
  if (!S.status.ai) $("#privacy-ai").textContent = "The breakdown is made on this server from the script alone. Your script isn't sent to any AI service.";
  route();
})();
