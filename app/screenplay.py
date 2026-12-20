"""Reads a screenplay into scenes. Fixed rules only, no AI.

Understands the standard layout (and Fountain, the plain-text screenplay format):
- scene headings: INT./EXT./INT./EXT./I/E. LOCATION - TIME, or a line starting with "." (forced heading);
- character cues: a line in capitals followed by dialogue, with optional (V.O.), (O.S.), (CONT'D);
- parentheticals in brackets under a cue; transitions such as CUT TO: and FADE OUT.
A title page (Title:, Credit:, Author: … lines before the first blank line) is read for the title.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

HEADING = re.compile(r"^(?:\.(?!\.)|(INT\.?/EXT\.?|EXT\.?/INT\.?|I/E\.?|INT\.?|EXT\.?|EST\.?)\s+)(.+)$", re.I)
TIMES = ["CONTINUOUS", "MOMENTS LATER", "LATER", "SAME TIME", "SAME", "MORNING", "AFTERNOON", "EVENING",
         "SUNRISE", "SUNSET", "DAWN", "DUSK", "NIGHT", "DAY"]
CUE = re.compile(r"^([A-Z][A-Z0-9 .'\-]{0,40}?)\s*(\((?:V\.O\.|O\.S\.|O\.C\.|CONT'D|CONT’D|OFF|PRE-LAP)\))?\s*(\^)?$")
TRANSITION = re.compile(r"^(?:[A-Z ]+ TO:|FADE (?:IN|OUT)[.:]?|FADE TO BLACK\.?|CUT TO BLACK\.?|THE END\.?|>.*)$")
NOT_NAMES = {"FADE IN", "FADE OUT", "THE END", "CONTINUED", "MORE", "INTERCUT", "BACK TO SCENE", "LATER", "SUPER", "TITLE",
             "FLASHBACK", "END FLASHBACK", "MONTAGE", "END MONTAGE", "INSERT", "CLOSE ON", "ANGLE ON", "POV"}
# A character's first appearance: name in capitals, usually with an age, "MEERA (28)".
INTRO = re.compile(r"\b([A-Z][A-Z'\-]+(?: [A-Z][A-Z'\-]+)?) \((?:\d{1,2}s?|[a-z ]+)\)")
MAX_CHARS = 300_000
MAX_SCENES = 200


class ScriptProblem(ValueError):
    """Shown to the user as-is."""


@dataclass
class Scene:
    number: int
    heading: str
    int_ext: str          # INT, EXT, INT/EXT or ""
    location: str
    time: str             # DAY, NIGHT, CONTINUOUS, … or ""
    lines: list[dict] = field(default_factory=list)   # {"type": action|character|dialogue|parenthetical|transition, "text": …}
    cast: list[str] = field(default_factory=list)     # speaking characters, in order of first line

    @property
    def text(self) -> str:
        return "\n".join(ln["text"] for ln in self.lines)

    @property
    def action(self) -> str:
        return "\n".join(ln["text"] for ln in self.lines if ln["type"] == "action")

    def to_dict(self) -> dict:
        return {"number": self.number, "heading": self.heading, "int_ext": self.int_ext, "location": self.location,
                "time": self.time, "lines": self.lines, "cast": self.cast, "eighths": eighths(self)}


@dataclass
class Script:
    title: str
    scenes: list[Scene]
    dialogue_lines: dict[str, int]

    def to_dict(self) -> dict:
        return {"title": self.title, "scenes": [s.to_dict() for s in self.scenes], "dialogue_lines": self.dialogue_lines,
                "pages": round(sum(eighths(s) for s in self.scenes) / 8, 1)}


def eighths(scene: Scene) -> int:
    """Scene length in eighths of a page, as on a breakdown sheet (about 55 lines to a page)."""
    lines = 2 + sum(2 if ln["type"] in ("action", "character") else 1 for ln in scene.lines)
    return max(1, round(lines / 55 * 8))


def split_heading(rest: str, prefix: str | None) -> tuple[str, str, str]:
    """'LONAVALA STATION - PLATFORM - DAY' → (INT/EXT, location, time)."""
    rest = re.sub(r"\s*#[^#]*#\s*$", "", rest).strip()  # Fountain scene numbers
    int_ext = ""
    if prefix:
        p = prefix.upper().rstrip(".")
        int_ext = {"I/E": "INT/EXT", "EXT./INT": "INT/EXT", "INT./EXT": "INT/EXT", "INT/EXT": "INT/EXT", "EXT/INT": "INT/EXT", "EST": "EXT"}.get(p, p)
    parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", rest) if p.strip()]
    time = ""
    if len(parts) > 1 and parts[-1].upper() in TIMES:
        time = parts.pop().upper()
    return int_ext, " - ".join(parts).upper(), time


def normalise(raw: str) -> str:
    text = raw.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").replace("\ufeff", "")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)      # Fountain boneyard
    text = re.sub(r"\[\[.*?\]\]", "", text, flags=re.S)    # Fountain notes
    return text


def parse(raw: str) -> Script:
    if not raw or not raw.strip():
        raise ScriptProblem("The script is empty.")
    if len(raw) > MAX_CHARS:
        raise ScriptProblem("The script is too long. Up to about 150 pages are supported.")
    lines = normalise(raw).split("\n")

    # Title page
    title = ""
    if lines and re.match(r"^\s*(Title|Credit|Author|Authors|Source|Draft date|Contact|Notes)\s*:", lines[0], re.I):
        i = 0
        while i < len(lines) and lines[i].strip():
            m = re.match(r"^\s*Title\s*:\s*(.*)$", lines[i], re.I)
            if m:
                title = m.group(1).strip().strip("_*")
            i += 1
        lines = lines[i:]

    scenes: list[Scene] = []
    current: Scene | None = None
    dialogue_lines: dict[str, int] = {}
    speaker: str | None = None
    prev_blank = True

    def ensure_scene() -> Scene:
        nonlocal current
        if current is None:
            current = Scene(1, "", "", "OPENING", "")
            scenes.append(current)
        return current

    for idx, line in enumerate(lines):
        s = line.strip()
        if not s:
            speaker = None
            prev_blank = True
            continue
        next_line = lines[idx + 1].strip() if idx + 1 < len(lines) else ""

        m = HEADING.match(s)
        if prev_blank and m and (s.startswith(".") or s.split()[0].upper().rstrip(".") in {"INT", "EXT", "INT./EXT", "EXT./INT", "INT/EXT", "EXT/INT", "I/E", "EST"}):
            int_ext, location, time = split_heading(m.group(2), m.group(1))
            current = Scene(len(scenes) + 1, s.lstrip(".").strip().upper(), int_ext, location or "UNKNOWN", time)
            scenes.append(current)
            if len(scenes) > MAX_SCENES:
                raise ScriptProblem(f"The script has more than {MAX_SCENES} scenes.")
            speaker = None
            prev_blank = False
            continue

        if prev_blank and TRANSITION.match(s) and s.upper() == s:
            ensure_scene().lines.append({"type": "transition", "text": s.lstrip(">").strip()})
            prev_blank = False
            continue

        cue = CUE.match(s) if (prev_blank and next_line and s.upper() == s and not s.endswith(":")) else None
        forced = prev_blank and s.startswith("@") and next_line
        if cue or forced:
            name = (s[1:] if forced else cue.group(1)).strip().upper()
            name = re.sub(r"\s*\(.*?\)\s*", "", name).strip()
            if name and name not in NOT_NAMES and len(name.split()) <= 4:
                sc = ensure_scene()
                sc.lines.append({"type": "character", "text": s.lstrip("@").strip()})
                if name not in sc.cast:
                    sc.cast.append(name)
                speaker = name
                prev_blank = False
                continue

        sc = ensure_scene()
        if speaker:
            if s.startswith("(") and s.endswith(")"):
                sc.lines.append({"type": "parenthetical", "text": s})
            else:
                sc.lines.append({"type": "dialogue", "text": s})
                dialogue_lines[speaker] = dialogue_lines.get(speaker, 0) + 1
        else:
            sc.lines.append({"type": "action", "text": s.lstrip("!")})
        prev_blank = False

    # An opening "scene" holding only FADE IN: is not a scene.
    if scenes and not scenes[0].heading and all(ln["type"] == "transition" for ln in scenes[0].lines) and len(scenes) > 1:
        scenes.pop(0)
        for n, sc in enumerate(scenes, 1):
            sc.number = n
    if not scenes or not any(sc.heading for sc in scenes):
        raise ScriptProblem("No scene headings were found. Each scene should start with a line such as “INT. KITCHEN - NIGHT”.")

    # Cast: who speaks, plus every known character named in the action ("Meera walks…").
    known = set(dialogue_lines)
    for sc in scenes:
        known.update(m.group(1).strip() for m in INTRO.finditer(sc.action))
    known = {k for k in known if k not in NOT_NAMES}
    for sc in scenes:
        low = sc.action.lower()
        for name in sorted(known):
            if name not in sc.cast and re.search(rf"\b{re.escape(name.lower())}(?:'s)?\b", low):
                sc.cast.append(name)
    return Script(title or "Untitled script", scenes, dialogue_lines)


def story_time(scenes: list[dict]) -> list[str]:
    """The effective time of day of each scene: CONTINUOUS, LATER and so on take the time of the scene before."""
    out, last = [], ""
    for sc in scenes:
        t = sc["time"]
        if t in ("", "CONTINUOUS", "MOMENTS LATER", "LATER", "SAME", "SAME TIME"):
            out.append(last)
        else:
            out.append(t)
            last = t
    return out
