"""Image and video prompts for each shot, written by fixed code from the bible and the shot plan.

Continuity comes from construction: every prompt quotes the same bible description of each character and location, word for
word, so a change to the bible changes every prompt that uses it. Nothing here calls a model.
"""

from __future__ import annotations

from app.breakdown import title_case

LIGHT = {
    "DAY": "daylight", "NIGHT": "night, lit by practical lights", "MORNING": "soft morning light",
    "AFTERNOON": "afternoon light", "EVENING": "warm evening light", "DUSK": "dusk, blue hour", "DAWN": "dawn light",
    "SUNSET": "golden sunset light", "SUNRISE": "sunrise light",
}
DEFAULT_STYLE = {"look": "cinematic still, 35mm film, natural colour, shallow depth of field", "aspect": "2.39:1"}
ASPECTS = ["2.39:1", "1.85:1", "16:9", "4:3", "1:1", "9:16"]


def person(char: dict, wardrobe: str | None) -> str:
    bits = [title_case(char["name"])]
    if char.get("description"):
        bits.append(char["description"].rstrip(". "))
    wear = wardrobe or char.get("wardrobe")
    if wear:
        bits.append("wearing " + wear.rstrip(". ").removeprefix("wearing ").removeprefix("Wearing "))
    return ", ".join(bits)


def setting(scene: dict, location: dict | None, time: str) -> str:
    where = title_case(scene["location"])
    if location and location.get("description"):
        where += f" ({location['description'].rstrip('. ')})"
    side = {"INT": "interior", "EXT": "exterior", "INT/EXT": "interior and exterior"}.get(scene["int_ext"], "")
    return ", ".join(filter(None, [where, side, LIGHT.get(time, "")]))


def subjects_text(shot: dict, chars: dict, wardrobe: dict) -> str:
    people = [person(chars[n], wardrobe.get(n)) for n in shot["subjects"] if n in chars]
    unknown = [title_case(n) for n in shot["subjects"] if n not in chars]
    return "; ".join(people + unknown)


def build(shot: dict, scene: dict, time: str, bible: dict, scene_plan: dict, style: dict) -> dict:
    chars = {c["name"]: c for c in bible["characters"]}
    loc = next((l for l in bible["locations"] if l["name"] == scene["location"]), None)
    props = [p for p in bible["props"] if scene["number"] in p["scenes"] and p["name"].lower() in shot["description"].lower()]
    who = subjects_text(shot, chars, scene_plan.get("wardrobe") or {})
    where = setting(scene, loc, time)
    things = "; ".join(f"{p['name']}" + (f" ({p['description'].rstrip('. ')})" if p.get("description") else "") for p in props)
    desc = shot["description"].strip().rstrip(".") + "." if shot["description"].strip() else ""
    look = (style.get("look") or DEFAULT_STYLE["look"]).strip().rstrip(".")
    aspect = style.get("aspect") or DEFAULT_STYLE["aspect"]

    image = " ".join(filter(None, [
        f"{shot['size']} shot, {shot['angle'].lower()}.",
        desc,
        f"Characters: {who}." if who else "",
        f"Props: {things}." if things else "",
        f"Setting: {where}.",
        f"{look[:1].upper() + look[1:]}, aspect ratio {aspect}.",
        "Keep each character's appearance exactly as described. No text, captions or watermarks.",
    ]))
    video = " ".join(filter(None, [
        f"{shot['duration']}-second shot. Camera: {shot['movement'].lower()}, {shot['size'].lower()}, {shot['angle'].lower()}.",
        f"Action: {desc}" if desc else "",
        f"Characters: {who}." if who else "",
        f"Props: {things}." if things else "",
        f"Setting: {where}.",
        f"Look: {look}, aspect ratio {aspect}. No text on screen.",
    ]))
    if shot.get("prompt_override"):
        image = shot["prompt_override"]
    return {"image": image, "video": video, "custom": bool(shot.get("prompt_override"))}
