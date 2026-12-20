"""Continuity checks. Fixed rules on the script, the bible, the shot plan and the prompts; no AI.

Each issue is "fail" (something is wrong) or "warn" (worth a look), names the scene and shot, and has a stable id so the
director can mark it as intended.
"""

from __future__ import annotations

import hashlib
import re

from app.breakdown import OUTFIT, outfits, title_case
from app.screenplay import story_time

NIGHT_WORDS = re.compile(r"\b(moonlight|moonlit|moon|stars|starry|night sky|midnight|darkness|pitch dark)\b", re.I)
DAY_WORDS = re.compile(r"\b(sunlight|sunlit|sunshine|sunny|bright sun|midday|noon|blue sky|morning sun)\b", re.I)
NIGHT_TIMES = {"NIGHT", "EVENING", "DUSK"}
DAY_TIMES = {"DAY", "MORNING", "AFTERNOON", "SUNRISE", "DAWN"}


def _id(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:10]


def story_days(scenes: list[dict]) -> list[int]:
    """Day 1, 2, … : a new day starts when the story goes from night or evening back to daytime."""
    days, day, prev = [], 1, ""
    for t in story_time(scenes):
        if prev in NIGHT_TIMES and t in DAY_TIMES:
            day += 1
        days.append(day)
        prev = t or prev
    return days


def run(script: dict, bible: dict, plan: list[dict], prompts: dict[str, dict]) -> list[dict]:
    scenes = script["scenes"]
    times = story_time(scenes)
    days = story_days(scenes)
    chars = {c["name"]: c for c in bible["characters"]}
    issues: list[dict] = []

    def add(kind, severity, scene, shot, title, detail, *key):
        issues.append({"id": _id(kind, scene, shot, *key), "kind": kind, "severity": severity, "scene": scene,
                       "shot": shot, "title": title, "detail": detail})

    # 1. Wardrobe that changes colour on the same story day. Uses each scene's wardrobe (taken from the script, editable),
    #    so fixing the wardrobe in the app clears the note.
    plans = {p["number"]: p for p in plan}

    def worn(sc: dict, name: str) -> list[tuple[str, str]]:
        w = (plans.get(sc["number"]) or {}).get("wardrobe")
        if w is None:
            return outfits(sc, name)
        return [(m.group(1).lower().replace("gray", "grey"), m.group(2).lower()) for m in OUTFIT.finditer(w.get(name, ""))]

    for name in chars:
        seen: dict[tuple[int, str], tuple[str, int]] = {}
        for sc, day in zip(scenes, days):
            for colour, garment in worn(sc, name):
                prev = seen.get((day, garment))
                if prev and prev[0] != colour:
                    add("wardrobe", "warn", sc["number"], None, f"{title_case(name)}'s {garment} changes colour",
                        f"{colour.capitalize()} {garment} in scene {sc['number']}, but {prev[0]} {garment} in scene {prev[1]}, on the same story day. "
                        "If that's intended, mark it so; otherwise fix the script or this scene's wardrobe.", name, garment, prev[1])
                seen.setdefault((day, garment), (colour, sc["number"]))
                if prev and prev[0] != colour:
                    seen[(day, garment)] = (colour, sc["number"])

    # 1b. A shot that describes a costume differently from the scene's wardrobe ("red raincoat" vs "yellow raincoat").
    for sc in scenes:
        pl = plans.get(sc["number"]) or {}
        wearing = {name: worn(sc, name) for name in sc["cast"]}
        for sh in pl.get("shots", []):
            for m in OUTFIT.finditer(sh["description"]):
                colour, garment = m.group(1).lower().replace("gray", "grey"), m.group(2).lower()
                for name in sh["subjects"] or sc["cast"]:
                    other = next((c for c, g in wearing.get(name, []) if g == garment), None)
                    if other and other != colour:
                        add("shot_wardrobe", "warn", sc["number"], sh["id"], "Shot and wardrobe disagree",
                            f"Shot {sh['id']} says {colour} {garment}, but {title_case(name)} wears a {other} {garment} in this scene.",
                            name, garment, colour)

    # 2. Light that contradicts the time of day, in the action or a shot.
    for sc, t in zip(scenes, times):
        action = "\n".join(ln["text"] for ln in sc["lines"] if ln["type"] == "action")
        for where, text, shot_id in [("the script", action, None)] + [
                (f"shot {sh['id']}", sh["description"], sh["id"]) for sh in next((p["shots"] for p in plan if p["number"] == sc["number"]), [])]:
            if t in DAY_TIMES and (m := NIGHT_WORDS.search(text)):
                add("light", "warn", sc["number"], shot_id, "Night light in a day scene",
                    f"Scene {sc['number']} is set in the {t.lower()}, but {where} mentions “{m.group(0)}”.", m.group(0))
            if t in NIGHT_TIMES and (m := DAY_WORDS.search(text)):
                add("light", "warn", sc["number"], shot_id, "Daylight in a night scene",
                    f"Scene {sc['number']} is set at {t.lower()}, but {where} mentions “{m.group(0)}”.", m.group(0))

    # 3. Shots: people who aren't in the scene, empty scenes.
    for sc in scenes:
        p = next((x for x in plan if x["number"] == sc["number"]), None)
        if not p or not p["shots"]:
            add("no_shots", "warn", sc["number"], None, "No shots planned", f"Scene {sc['number']} has no shots yet.")
            continue
        for sh in p["shots"]:
            extra = [n for n in sh["subjects"] if n not in sc["cast"]]
            if extra:
                add("cast", "fail", sc["number"], sh["id"], "Character not in this scene",
                    f"Shot {sh['id']} shows {', '.join(title_case(n) for n in extra)}, who isn't in scene {sc['number']}.", *extra)

    # 4. Bible gaps that make prompts vague.
    in_shots = {n for p in plan for sh in p["shots"] for n in sh["subjects"]}
    for c in bible["characters"]:
        if c["name"] in in_shots and not c.get("description"):
            add("no_look", "warn", None, None, f"{title_case(c['name'])} has no description",
                f"Without one, image prompts can't keep {title_case(c['name'])} looking the same from shot to shot.", c["name"])
    used_locations = {sc["location"] for sc in scenes}
    for loc in bible["locations"]:
        if loc["name"] in used_locations and not loc.get("description"):
            add("no_place", "warn", None, None, f"{title_case(loc['name'])} has no description",
                "Without one, every shot there will be imagined differently.", loc["name"])

    # 5. Props the script doesn't mention.
    for prop in bible["props"]:
        if prop.get("found") is False:
            add("prop", "fail", None, None, f"“{prop['name']}” isn't in the script",
                "This prop was suggested but the script never mentions it. Remove it, or add it to the script.", prop["name"])

    # 6. Hand-written prompts that drop a character's description.
    for p in plan:
        for sh in p["shots"]:
            pr = prompts.get(sh["id"])
            if not pr or not pr["custom"]:
                continue
            for n in sh["subjects"]:
                desc = (chars.get(n) or {}).get("description")
                if desc and desc.rstrip(". ").lower() not in pr["image"].lower():
                    add("custom_prompt", "warn", p["number"], sh["id"], "Edited prompt leaves out a description",
                        f"The edited prompt for shot {sh['id']} doesn't include {title_case(n)}'s bible description, so they may look different here.", n)
    return issues
