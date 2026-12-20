"""Exports: a printable production pack (HTML), a shot list (CSV) and everything as JSON."""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime
from html import escape

from app.breakdown import title_case

STRIP = {("INT", "DAY"): "#FFFFFF", ("EXT", "DAY"): "#F7E37A", ("INT", "NIGHT"): "#8FB4E8", ("EXT", "NIGHT"): "#9ED39B"}


def strip_colour(int_ext: str, time: str) -> str:
    """Stripboard colours, as on a production board: INT day white, EXT day yellow, INT night blue, EXT night green."""
    night = time in ("NIGHT", "EVENING", "DUSK")
    side = "EXT" if int_ext.startswith("EXT") else "INT"
    return STRIP[(side, "NIGHT" if night else "DAY")]


def _safe(v):
    # Spreadsheet formula injection: a cell starting with = + - @ would run as a formula.
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def shot_list_csv(p: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["scene", "heading", "shot", "size", "angle", "movement", "characters", "description", "seconds", "image_prompt", "video_prompt"])
    scenes = {s["number"]: s for s in p["script"]["scenes"]}
    for pl in p["plan"]:
        for sh in pl["shots"]:
            pr = p["prompts"].get(sh["id"], {})
            w.writerow([_safe(x) for x in [pl["number"], scenes[pl["number"]]["heading"], sh["id"], sh["size"], sh["angle"], sh["movement"],
                                           ", ".join(title_case(n) for n in sh["subjects"]), sh["description"], sh["duration"],
                                           pr.get("image", ""), pr.get("video", "")]])
    return out.getvalue()


def as_json(p: dict) -> str:
    keep = {k: p[k] for k in ("title", "script", "bible", "plan", "style", "prompts")}
    keep["continuity"] = [i for i in p["issues"] if not i["dismissed"]]
    keep["exported"] = datetime.now().isoformat(timespec="seconds")
    return json.dumps(keep, ensure_ascii=False, indent=2)


def pack_html(p: dict) -> str:
    e = escape
    scenes = p["script"]["scenes"]
    plans = {x["number"]: x for x in p["plan"]}
    total_secs = sum(sh["duration"] for x in p["plan"] for sh in x["shots"])
    open_issues = [i for i in p["issues"] if not i["dismissed"]]
    h = [f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(p['title'])}: production pack</title>
<style>
body{{font:14px/1.5 system-ui,"Segoe UI",sans-serif;color:#1d1f24;max-width:900px;margin:2rem auto;padding:0 1.2rem}}
h1{{font-size:2rem;margin:0 0 .2rem}} h2{{font-size:1.25rem;margin:2.2rem 0 .6rem;border-bottom:2px solid #1d1f24;padding-bottom:.25rem}}
h3{{font-size:1rem;margin:1.4rem 0 .4rem}} .muted{{color:#5f6470}} table{{width:100%;border-collapse:collapse;margin:.4rem 0}}
td,th{{border:1px solid #cfd3da;padding:.35rem .5rem;text-align:left;vertical-align:top}} th{{background:#f1f3f6;font-size:.85rem}}
.strip td:first-child{{width:2.2rem;text-align:center;font-weight:700}} .prompt{{font-size:.85rem;background:#f6f7f9;padding:.5rem .6rem;border-left:3px solid #9aa1ad;margin:.3rem 0}}
.scene{{break-inside:avoid-page}} .issue{{color:#9b2c2c}} @media print{{body{{margin:0}} h2{{break-after:avoid}}}}
</style></head><body>
<h1>{e(p['title'])}</h1>
<p class="muted">Production pack · {len(scenes)} scenes · {p['script']['pages']} pages · {sum(len(x['shots']) for x in p['plan'])} shots · about {round(total_secs / 60, 1)} minutes of shots · exported {datetime.now().strftime('%d %b %Y')}</p>
<p class="muted">Look: {e(p['style']['look'])} · aspect ratio {e(p['style']['aspect'])} · {sum(1 for x in p['plan'] if x.get('locked'))} of {len(scenes)} scenes approved</p>"""]
    if open_issues:
        h.append("<h2>Open continuity notes</h2><ul>")
        for i in open_issues:
            where = f"Scene {i['scene']}" + (f", shot {i['shot']}" if i["shot"] else "") if i["scene"] else "Bible"
            h.append(f"<li class='issue'><strong>{e(i['title'])}</strong> ({e(where)}): {e(i['detail'])}</li>")
        h.append("</ul>")
    h.append("<h2>Stripboard</h2><table class='strip'><tr><th>#</th><th>Scene</th><th>Cast</th><th>Length</th></tr>")
    for sc, t in zip(scenes, p["times"]):
        h.append(f"<tr style='background:{strip_colour(sc['int_ext'], t)}'><td>{sc['number']}</td><td>{e(sc['heading'])}</td>"
                 f"<td>{e(', '.join(title_case(n) for n in sc['cast']))}</td><td>{sc['eighths']}/8 page</td></tr>")
    h.append("</table><h2>Production bible</h2><h3>Characters</h3><table><tr><th>Name</th><th>Look</th><th>Wardrobe</th><th>Scenes</th></tr>")
    for c in p["bible"]["characters"]:
        h.append(f"<tr><td>{e(title_case(c['name']))}</td><td>{e(c['description'])}</td><td>{e(c['wardrobe'])}</td><td>{e(', '.join(map(str, c['scenes'])))}</td></tr>")
    h.append("</table><h3>Locations</h3><table><tr><th>Location</th><th>Description</th><th>Scenes</th></tr>")
    for loc in p["bible"]["locations"]:
        h.append(f"<tr><td>{e(title_case(loc['name']))}</td><td>{e(loc['description'])}</td><td>{e(', '.join(map(str, loc['scenes'])))}</td></tr>")
    h.append("</table><h3>Props</h3><table><tr><th>Prop</th><th>Description</th><th>Scenes</th></tr>")
    for pr in p["bible"]["props"]:
        h.append(f"<tr><td>{e(pr['name'])}</td><td>{e(pr['description'])}</td><td>{e(', '.join(map(str, pr['scenes'])))}</td></tr>")
    h.append("</table><h2>Scenes and shots</h2>")
    for sc in scenes:
        pl = plans.get(sc["number"], {"shots": []})
        h.append(f"<div class='scene'><h3>{sc['number']}. {e(sc['heading'])}{' · approved' if pl.get('locked') else ''}</h3>")
        if pl.get("summary"):
            h.append(f"<p>{e(pl['summary'])}" + (f" <span class='muted'>Mood: {e(pl['mood'])}</span>" if pl.get("mood") else "") + "</p>")
        for sh in pl["shots"]:
            pr = p["prompts"].get(sh["id"], {})
            h.append(f"<p><strong>{e(sh['id'])} · {e(sh['size'])}, {e(sh['angle'].lower())}, {e(sh['movement'].lower())}, {sh['duration']}s</strong><br>{e(sh['description'])}</p>"
                     f"<div class='prompt'><strong>Image:</strong> {e(pr.get('image', ''))}</div><div class='prompt'><strong>Video:</strong> {e(pr.get('video', ''))}</div>")
        h.append("</div>")
    h.append("</body></html>")
    return "\n".join(h)
