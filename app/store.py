"""Projects (one script each) in SQLite: the parsed script, bible, shot plan, style and review state.

Each browser gets a random workspace id; projects are only listed, shown and exported within it.
Projects are deleted PROJECT_TTL_DAYS after they were last changed (default 7).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from pathlib import Path

from app import breakdown, continuity, prompts
from app.breakdown import ANGLES, MOVES, SIZES, slug
from app.screenplay import parse, story_time

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv("DATA_DIR") or ROOT / "data")
TTL_DAYS = float(os.getenv("PROJECT_TTL_DAYS", "7"))
MAX_PER_WORKSPACE = int(os.getenv("MAX_PROJECTS_PER_WORKSPACE", "20"))
WORKSPACE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
PROJECT_ID = re.compile(r"^[A-Za-z0-9_-]{16}$")
JSON_COLS = ("script", "bible", "plan", "style", "dismissed", "notes", "history")


class NotFound(LookupError):
    pass


class LimitReached(ValueError):
    pass


def _con() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DATA / "film.db", timeout=10)
    con.row_factory = sqlite3.Row
    con.execute(
        """CREATE TABLE IF NOT EXISTS projects (
            id TEXT PRIMARY KEY, workspace TEXT NOT NULL, title TEXT NOT NULL, source TEXT NOT NULL,
            created REAL NOT NULL, updated REAL NOT NULL, made_by TEXT NOT NULL,
            script TEXT NOT NULL, bible TEXT NOT NULL, plan TEXT NOT NULL, style TEXT NOT NULL,
            dismissed TEXT NOT NULL, notes TEXT NOT NULL, history TEXT NOT NULL)"""
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_ws ON projects(workspace, updated)")
    return con


def _row(r) -> dict:
    d = dict(r)
    for c in JSON_COLS:
        d[c] = json.loads(d[c])
    return d


def check_workspace(ws: str | None) -> str:
    if not ws or not WORKSPACE.match(ws):
        raise NotFound("Missing or invalid workspace.")
    return ws


def cleanup(now: float | None = None) -> None:
    cutoff = (now or time.time()) - TTL_DAYS * 86400
    with _con() as con:
        con.execute("DELETE FROM projects WHERE updated < ?", (cutoff,))


# ---------- derived views ----------
def derive(p: dict) -> dict:
    """Prompts, continuity issues and scene status, computed fresh from the stored project."""
    scenes = p["script"]["scenes"]
    times = story_time(scenes)
    plans = {x["number"]: x for x in p["plan"]}
    prs = {}
    for sc, t in zip(scenes, times):
        pl = plans.get(sc["number"]) or {"shots": [], "wardrobe": {}}
        for sh in pl["shots"]:
            prs[sh["id"]] = prompts.build(sh, sc, t, p["bible"], pl, p["style"])
    all_issues = continuity.run(p["script"], p["bible"], p["plan"], prs)
    dismissed = set(p["dismissed"])
    for i in all_issues:
        i["dismissed"] = i["id"] in dismissed
    open_issues = [i for i in all_issues if not i["dismissed"]]
    status = {}
    for sc in scenes:
        pl = plans.get(sc["number"]) or {}
        mine = [i for i in open_issues if i["scene"] == sc["number"]]
        status[sc["number"]] = "locked" if pl.get("locked") else "needs_review" if any(i["severity"] == "fail" for i in mine) else \
            "check" if mine else "ready"
    return {"prompts": prs, "issues": all_issues, "status": status, "times": times, "days": continuity.story_days(scenes)}


def public(p: dict, full: bool = True) -> dict:
    d = {k: p[k] for k in ("id", "title", "source", "made_by", "created", "updated")}
    d["scene_count"] = len(p["script"]["scenes"])
    d["pages"] = p["script"]["pages"]
    d["shot_count"] = sum(len(x["shots"]) for x in p["plan"])
    d["locked"] = sum(1 for x in p["plan"] if x.get("locked"))
    d["expires"] = p["updated"] + TTL_DAYS * 86400
    # Stripboard colours for each scene, for the small board in the production list.
    scenes = p["script"]["scenes"]
    d["strips"] = [f"{'ext' if sc['int_ext'].startswith('EXT') else 'int'}-{'night' if t in ('NIGHT', 'EVENING', 'DUSK') else 'day'}"
                   for sc, t in zip(scenes, story_time(scenes))]
    if full:
        der = derive(p)
        d.update({k: p[k] for k in ("script", "bible", "plan", "style", "notes", "history")})
        d.update(der)
        d["choices"] = {"sizes": SIZES, "angles": ANGLES, "moves": MOVES, "aspects": prompts.ASPECTS}
    return d


# ---------- operations ----------
def create(ws: str, text: str, source: str, use_ai: bool = True) -> dict:
    check_workspace(ws)
    cleanup()
    with _con() as con:
        n = con.execute("SELECT COUNT(*) FROM projects WHERE workspace = ?", (ws,)).fetchone()[0]
    if n >= MAX_PER_WORKSPACE:
        raise LimitReached(f"You have {n} projects, the most kept at once. Delete one first.")
    script = parse(text).to_dict()  # raises ScriptProblem
    bible, plan, made_by, notes = breakdown.build(script, use_ai=use_ai)
    now = time.time()
    p = {"id": secrets.token_urlsafe(12), "workspace": ws, "title": script["title"][:120], "source": source[:120],
         "created": now, "updated": now, "made_by": made_by, "script": script, "bible": bible, "plan": plan,
         "style": dict(prompts.DEFAULT_STYLE), "dismissed": [], "notes": notes,
         "history": [{"at": now, "what": "Script read and broken down" + (" with AI." if made_by == "ai" else ".")}]}
    with _con() as con:
        con.execute(f"INSERT INTO projects ({', '.join(p)}) VALUES ({', '.join('?' for _ in p)})",
                    [json.dumps(v) if k in JSON_COLS else v for k, v in p.items()])
    return public(p)


def _get(con, ws: str, pid: str) -> dict:
    check_workspace(ws)
    if not PROJECT_ID.match(pid or ""):
        raise NotFound("Project not found.")
    r = con.execute("SELECT * FROM projects WHERE id = ? AND workspace = ?", (pid, ws)).fetchone()
    if not r:
        raise NotFound("Project not found. It may have expired or been deleted.")
    return _row(r)


def _save(con, p: dict, what: str | None = None) -> dict:
    p["updated"] = time.time()
    if what:
        p["history"].append({"at": p["updated"], "what": what})
        p["history"] = p["history"][-100:]
    con.execute("UPDATE projects SET title=?, updated=?, made_by=?, bible=?, plan=?, style=?, dismissed=?, notes=?, history=? WHERE id=?",
                (p["title"], p["updated"], p["made_by"], json.dumps(p["bible"]), json.dumps(p["plan"]), json.dumps(p["style"]),
                 json.dumps(p["dismissed"]), json.dumps(p["notes"]), json.dumps(p["history"]), p["id"]))
    return public(p)


def get(ws: str, pid: str) -> dict:
    with _con() as con:
        return public(_get(con, ws, pid))


def raw(ws: str, pid: str) -> dict:
    with _con() as con:
        return _get(con, ws, pid)


def list_projects(ws: str) -> list[dict]:
    check_workspace(ws)
    with _con() as con:
        rows = con.execute("SELECT * FROM projects WHERE workspace = ? ORDER BY updated DESC", (ws,)).fetchall()
    return [public(_row(r), full=False) for r in rows]


def _clean(s, limit: int) -> str:
    return re.sub(r"\s+", " ", str(s or "")).strip()[:limit]


def update_entry(ws: str, pid: str, kind: str, item_id: str, values: dict) -> dict:
    """Edit a character, location or prop in the bible. Every prompt that uses it changes with it."""
    if kind not in ("characters", "locations", "props"):
        raise ValueError("Unknown bible section.")
    with _con() as con:
        p = _get(con, ws, pid)
        item = next((x for x in p["bible"][kind] if x["id"] == item_id), None)
        if not item:
            raise NotFound("That entry isn't in the bible.")
        for field, limit in (("description", 400), ("wardrobe", 200)):
            if field in values and (field != "wardrobe" or kind == "characters"):
                item[field] = _clean(values[field], limit)
        if kind == "props" and "scenes" in values:
            nums = {sc["number"] for sc in p["script"]["scenes"]}
            item["scenes"] = sorted({int(n) for n in values["scenes"] if str(n).isdigit() and int(n) in nums})
        item["source"] = "edited"
        return _save(con, p, f"Edited {item['name'].title() if kind != 'props' else item['name']}.")


def add_prop(ws: str, pid: str, name: str, description: str, scenes: list) -> dict:
    with _con() as con:
        p = _get(con, ws, pid)
        name = _clean(name, 60)
        if not name:
            raise ValueError("Give the prop a name.")
        if any(x["id"] == slug(name) for x in p["bible"]["props"]):
            raise ValueError("There is already a prop with that name.")
        nums = {sc["number"] for sc in p["script"]["scenes"]}
        texts = {sc["number"]: "\n".join(ln["text"] for ln in sc["lines"]) for sc in p["script"]["scenes"]}
        chosen = sorted({int(n) for n in scenes if str(n).isdigit() and int(n) in nums})
        found = any(breakdown.mentioned(name, texts[n]) for n in chosen) if chosen else any(breakdown.mentioned(name, t) for t in texts.values())
        p["bible"]["props"].append({"id": slug(name), "name": name, "description": _clean(description, 300), "scenes": chosen,
                                    "source": "edited", "found": True if found else None})
        return _save(con, p, f"Added the prop {name}.")


def delete_prop(ws: str, pid: str, item_id: str) -> dict:
    with _con() as con:
        p = _get(con, ws, pid)
        before = len(p["bible"]["props"])
        p["bible"]["props"] = [x for x in p["bible"]["props"] if x["id"] != item_id]
        if len(p["bible"]["props"]) == before:
            raise NotFound("That prop isn't in the bible.")
        return _save(con, p, "Removed a prop.")


def update_scene(ws: str, pid: str, number: int, values: dict) -> dict:
    with _con() as con:
        p = _get(con, ws, pid)
        scene = next((s for s in p["script"]["scenes"] if s["number"] == number), None)
        pl = next((x for x in p["plan"] if x["number"] == number), None)
        if not scene or not pl:
            raise NotFound("Scene not found.")
        what = []
        if "summary" in values:
            pl["summary"] = _clean(values["summary"], 300)
        if "mood" in values:
            pl["mood"] = _clean(values["mood"], 60)
        if "wardrobe" in values and isinstance(values["wardrobe"], dict):
            pl["wardrobe"] = {k: _clean(v, 200) for k, v in values["wardrobe"].items() if k in scene["cast"] and _clean(v, 200)}
        if "shots" in values and isinstance(values["shots"], list):
            old = {sh["id"]: sh for sh in pl["shots"]}
            shots = []
            used = set()
            for raw_shot in values["shots"][:40]:
                if not isinstance(raw_shot, dict):
                    continue
                sid = str(raw_shot.get("id") or "")
                if sid not in old or sid in used:
                    k = 1
                    while f"{number}-{k}" in old or f"{number}-{k}" in used:
                        k += 1
                    sid = f"{number}-{k}"
                used.add(sid)
                prev = old.get(sid, {})
                try:
                    dur = max(1, min(30, int(float(raw_shot.get("duration") or 4))))
                except (TypeError, ValueError):
                    dur = 4
                shot = {"id": sid,
                        "size": raw_shot.get("size") if raw_shot.get("size") in SIZES else "Medium",
                        "angle": raw_shot.get("angle") if raw_shot.get("angle") in ANGLES else "Eye level",
                        "movement": raw_shot.get("movement") if raw_shot.get("movement") in MOVES else "Static",
                        "subjects": [str(n).upper()[:60] for n in (raw_shot.get("subjects") or [])][:6],
                        "description": _clean(raw_shot.get("description"), 500), "duration": dur,
                        "prompt_override": _clean(raw_shot.get("prompt_override"), 2000) or None}
                changed = any(prev.get(k) != shot[k] for k in ("size", "angle", "movement", "subjects", "description", "duration", "prompt_override"))
                shot["source"] = "edited" if changed or not prev else prev.get("source", "edited")
                shots.append(shot)
            pl["shots"] = shots
            what.append("shots")
        if "locked" in values:
            pl["locked"] = bool(values["locked"])
            what.append("locked" if pl["locked"] else "unlocked")
        label = f"Scene {number}: " + (", ".join(what) if what else "edited") + "."
        return _save(con, p, label)


def update_style(ws: str, pid: str, look: str | None, aspect: str | None, title: str | None) -> dict:
    with _con() as con:
        p = _get(con, ws, pid)
        if look is not None:
            p["style"]["look"] = _clean(look, 300) or prompts.DEFAULT_STYLE["look"]
        if aspect is not None:
            if aspect not in prompts.ASPECTS:
                raise ValueError("Unknown aspect ratio.")
            p["style"]["aspect"] = aspect
        if title is not None and _clean(title, 120):
            p["title"] = _clean(title, 120)
        return _save(con, p, "Changed the look.")


def dismiss(ws: str, pid: str, issue_id: str, on: bool) -> dict:
    with _con() as con:
        p = _get(con, ws, pid)
        if not re.fullmatch(r"[0-9a-f]{10}", issue_id):
            raise NotFound("Issue not found.")
        s = set(p["dismissed"])
        s.add(issue_id) if on else s.discard(issue_id)
        p["dismissed"] = sorted(s)
        return _save(con, p, "Marked a continuity note as intended." if on else "Reopened a continuity note.")


def rebuild(ws: str, pid: str) -> dict:
    """Run the breakdown again. Replaces the bible and every shot; locked scenes keep their shots."""
    with _con() as con:
        p = _get(con, ws, pid)
    bible, plan, made_by, notes = breakdown.build(p["script"], use_ai=True)
    keep = {x["number"]: x for x in p["plan"] if x.get("locked")}
    p["plan"] = [keep.get(x["number"], x) for x in plan]
    p["bible"], p["made_by"], p["notes"] = bible, made_by, notes
    with _con() as con:
        return _save(con, p, "Broke the script down again" + (" with AI." if made_by == "ai" else "."))


def delete(ws: str, pid: str) -> None:
    with _con() as con:
        _get(con, ws, pid)
        con.execute("DELETE FROM projects WHERE id = ?", (pid,))
