"""Tests: parser, breakdown and grounding, prompts, continuity, imports, storage and the API. No network calls."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import breakdown, continuity, export, imports, llm, prompts, store
from app.screenplay import ScriptProblem, parse, story_time

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = (ROOT / "samples" / "monsoon_shutter.fountain").read_text(encoding="utf-8")
WS = "test_workspace_000001"
H = {"X-Workspace": WS}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DATA", tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from app import main
    main._hits.clear()


@pytest.fixture
def client():
    from app.main import app
    return TestClient(app)


@pytest.fixture
def script():
    return parse(SAMPLE).to_dict()


def derived(script, bible, plan, style=None):
    times = story_time(script["scenes"])
    prs = {}
    for sc, pl, t in zip(script["scenes"], plan, times):
        for sh in pl["shots"]:
            prs[sh["id"]] = prompts.build(sh, sc, t, bible, pl, style or {})
    return prs, continuity.run(script, bible, plan, prs)


# ---------------- parser ----------------
def test_parses_sample(script):
    assert script["title"] == "Monsoon Shutter"
    assert [s["number"] for s in script["scenes"]] == [1, 2, 3, 4, 5, 6]
    s1 = script["scenes"][0]
    assert (s1["int_ext"], s1["location"], s1["time"]) == ("EXT", "LONAVALA STATION - PLATFORM", "DAY")
    assert s1["cast"] == ["RAVI", "MEERA"]
    assert script["scenes"][3]["cast"] == ["MEERA"]


def test_continuous_inherits_time(script):
    assert script["scenes"][2]["time"] == "CONTINUOUS"
    assert story_time(script["scenes"])[2] == "DAY"


def test_dialogue_and_line_types(script):
    types = {ln["type"] for s in script["scenes"] for ln in s["lines"]}
    assert {"action", "character", "dialogue"} <= types
    assert sum(1 for s in script["scenes"] for ln in s["lines"] if ln["type"] == "character") == 13


def test_eighths_and_pages(script):
    assert all(s["eighths"] >= 1 for s in script["scenes"])
    assert script["pages"] > 1


def test_plain_heading_without_period():
    sc = parse("INT KITCHEN - NIGHT\n\nASHA stirs a pot.\n\nASHA\nYou're late.\n").to_dict()["scenes"]
    assert sc[0]["location"] == "KITCHEN" and sc[0]["time"] == "NIGHT" and sc[0]["cast"] == ["ASHA"]


def test_no_scenes_is_a_clear_error():
    with pytest.raises(ScriptProblem):
        parse("Just some notes about a film idea, no scene headings at all.")


def test_boneyard_and_notes_are_ignored():
    sc = parse("INT. ROOM - DAY\n\n/* cut this */Ana waits. [[remember the clock]]\n").to_dict()["scenes"][0]
    text = " ".join(ln["text"] for ln in sc["lines"])
    assert "cut this" not in text and "remember" not in text and "Ana waits." in text


# ---------------- rules breakdown ----------------
def test_rules_bible(script):
    bible = breakdown.rules_bible(script)
    names = {c["name"]: c for c in bible["characters"]}
    assert set(names) == {"RAVI", "MEERA", "ARJUN"}
    assert names["MEERA"]["wardrobe"] == "yellow raincoat"
    assert "28" in names["MEERA"]["description"]
    assert {p["name"] for p in bible["props"]} >= {"Ticket", "Kettle", "Tin Box", "Rolleiflex"}
    assert {l["name"] for l in bible["locations"]} == {"LONAVALA STATION - PLATFORM", "ARJUN'S TEA STALL", "BHUSHI DAM ROAD", "STATION WAITING ROOM"}


def test_rules_shots_use_only_scene_cast(script):
    bible, plan, made_by, notes = breakdown.build(script, use_ai=False)
    assert made_by == "rules"
    for sc, pl in zip(script["scenes"], plan):
        assert pl["shots"], sc["number"]
        for sh in pl["shots"]:
            assert set(sh["subjects"]) <= set(sc["cast"])
            assert sh["size"] in breakdown.SIZES


def test_establishing_shot_only_for_new_location(script):
    _, plan, _, _ = breakdown.build(script, use_ai=False)
    est = [pl["number"] for pl in plan if pl["shots"][0]["description"].startswith("Establishing")]
    assert est == [1, 2, 4, 5]  # scenes 3 and 6 return to places already established


def test_scene_wardrobe_from_script(script):
    _, plan, _, _ = breakdown.build(script, use_ai=False)
    assert plan[0]["wardrobe"]["MEERA"] == "yellow raincoat"
    assert plan[3]["wardrobe"]["MEERA"] == "red raincoat"


def test_outfit_not_guessed_when_sentence_has_two_people():
    sc = parse("INT. ROOM - DAY\n\nANA and BEN arrive, one in a green coat.\n\nANA\nHi.\n\nBEN\nHi.\n").to_dict()["scenes"][0]
    assert breakdown.outfits(sc, "ANA") == []


# ---------------- AI breakdown, with a fake model ----------------
def fake_model(monkeypatch, bible_reply, plan_reply):
    monkeypatch.setattr(llm, "provider", lambda: "gemini")
    replies = iter([bible_reply] + [plan_reply] * 10)
    monkeypatch.setattr(llm, "call_json", lambda system, text, file=None: next(replies))


def test_ai_cannot_add_characters_and_props_are_grounded(script, monkeypatch):
    fake_model(monkeypatch, {
        "characters": [{"name": "Meera", "description": "Woman, 28, short curly hair", "wardrobe": "yellow raincoat"},
                       {"name": "VILLAIN", "description": "invented"}],
        "locations": [{"name": "bhushi dam road", "description": "Misty road"}, {"name": "MOON BASE", "description": "x"}],
        "props": [{"name": "Rolleiflex", "description": "Twin-lens camera", "scenes": [3]},
                  {"name": "Golden pistol", "description": "invented", "scenes": [2]}],
    }, {"scenes": []})
    bible, plan, made_by, _ = breakdown.build(script)
    assert made_by == "ai"
    names = [c["name"] for c in bible["characters"]]
    assert "VILLAIN" not in names
    assert next(c for c in bible["characters"] if c["name"] == "MEERA")["description"] == "Woman, 28, short curly hair"
    assert "MOON BASE" not in [l["name"] for l in bible["locations"]]
    props = {p["name"]: p for p in bible["props"]}
    assert props["Rolleiflex"]["found"] is True and 3 in props["Rolleiflex"]["scenes"]
    assert props["Golden pistol"]["found"] is False


def test_ai_shots_are_normalised(script, monkeypatch):
    fake_model(monkeypatch, {"characters": [], "locations": [], "props": []}, {"scenes": [
        {"number": 1, "summary": "Arrival", "mood": "wet", "shots": [
            {"size": "close up", "angle": "LOW ANGLE", "movement": "slow dolly in", "subjects": ["meera"], "description": "Meera.", "duration": "99"},
            {"size": "weird", "angle": "?", "movement": "?", "subjects": ["ARJUN"], "description": "Arjun waves.", "duration": None}]}]})
    _, plan, _, _ = breakdown.build(script)
    a, b = plan[0]["shots"]
    assert (a["size"], a["angle"], a["movement"], a["subjects"], a["duration"]) == ("Close-up", "Low angle", "Dolly in", ["MEERA"], 30)
    assert (b["size"], b["duration"]) == ("Medium", 4)


def test_ai_failure_falls_back_to_rules(script, monkeypatch):
    monkeypatch.setattr(llm, "provider", lambda: "gemini")

    def boom(*a, **k):
        raise RuntimeError("quota")
    monkeypatch.setattr(llm, "call_json", boom)
    bible, plan, made_by, notes = breakdown.build(script)
    assert made_by == "rules" and notes and all(pl["shots"] for pl in plan)


# ---------------- prompts ----------------
def test_prompt_quotes_bible_and_scene_wardrobe(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    meera = next(c for c in bible["characters"] if c["name"] == "MEERA")
    meera["description"] = "Woman, 28, short curly hair, silver nose ring"
    prs, _ = derived(script, bible, plan, {"look": "16mm grain", "aspect": "4:3"})
    shot = next(sh for sh in plan[3]["shots"] if "MEERA" in sh["subjects"])
    p = prs[shot["id"]]
    assert "Woman, 28, short curly hair, silver nose ring" in p["image"]
    assert "red raincoat" in p["image"]
    assert "16mm grain" in p["image"] and "4:3" in p["image"]
    assert "exterior, daylight" in p["image"]
    assert p["video"].startswith(f"{shot['duration']}-second shot")


def test_night_lighting_in_prompt(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    prs, _ = derived(script, bible, plan)
    assert "night, lit by practical lights" in prs[plan[4]["shots"][0]["id"]]["image"]


def test_prompt_override(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    plan[0]["shots"][0]["prompt_override"] = "My own prompt"
    prs, _ = derived(script, bible, plan)
    assert prs[plan[0]["shots"][0]["id"]] == {**prs[plan[0]["shots"][0]["id"]], "image": "My own prompt", "custom": True}


# ---------------- continuity ----------------
def kinds(issues):
    return [i["kind"] for i in issues]


def test_catches_raincoat_colour_change(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    _, issues = derived(script, bible, plan)
    w = [i for i in issues if i["kind"] == "wardrobe"]
    assert len(w) == 1 and w[0]["scene"] == 4
    assert "yellow raincoat in scene 1" in w[0]["detail"] and w[0]["detail"].startswith("Red raincoat in scene 4")


def test_fixing_scene_wardrobe_clears_it_but_flags_the_shot(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    plan[3]["wardrobe"]["MEERA"] = "yellow raincoat"
    _, issues = derived(script, bible, plan)
    assert "wardrobe" not in kinds(issues)
    assert "shot_wardrobe" in kinds(issues)  # a shot description still says "red raincoat"


def test_no_change_across_days():
    text = ("INT. ROOM - DAY\n\nANA (30) walks in, in a red coat.\n\nANA\nMorning.\n\n"
            "INT. ROOM - NIGHT\n\nANA sleeps.\n\nANA\nNight.\n\n"
            "INT. ROOM - DAY\n\nANA wears a blue coat now.\n\nANA\nNew day.\n")
    s = parse(text).to_dict()
    assert continuity.story_days(s["scenes"]) == [1, 1, 2]
    bible, plan, _, _ = breakdown.build(s, use_ai=False)
    _, issues = derived(s, bible, plan)
    assert "wardrobe" not in kinds(issues)


def test_light_contradiction():
    s = parse("EXT. FIELD - DAY\n\nMoonlight on the grass. ANA (20) runs.\n\nANA\nWait!\n").to_dict()
    bible, plan, _, _ = breakdown.build(s, use_ai=False)
    _, issues = derived(s, bible, plan)
    assert any(i["kind"] == "light" and "moonlight" in i["detail"].lower() for i in issues)


def test_character_not_in_scene(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    plan[3]["shots"].append({"id": "4-9", "size": "Close-up", "angle": "Eye level", "movement": "Static", "subjects": ["ARJUN"],
                             "description": "Arjun.", "duration": 3, "prompt_override": None})
    _, issues = derived(script, bible, plan)
    cast = [i for i in issues if i["kind"] == "cast"]
    assert cast and cast[0]["severity"] == "fail" and cast[0]["shot"] == "4-9"


def test_missing_descriptions_and_invented_prop(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    bible["characters"][0]["description"] = ""
    bible["props"].append({"id": "x", "name": "Golden pistol", "description": "", "scenes": [], "found": False})
    _, issues = derived(script, bible, plan)
    assert {"no_look", "no_place", "prop"} <= set(kinds(issues))


def test_override_dropping_description(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    for c in bible["characters"]:
        c["description"] = f"{c['name']} look"
    sh = next(s for s in plan[0]["shots"] if s["subjects"])
    sh["prompt_override"] = "Just a nice picture"
    _, issues = derived(script, bible, plan)
    assert any(i["kind"] == "custom_prompt" and i["shot"] == sh["id"] for i in issues)


def test_issue_ids_are_stable(script):
    bible, plan, _, _ = breakdown.build(script, use_ai=False)
    a = [i["id"] for i in derived(script, bible, plan)[1]]
    b = [i["id"] for i in derived(script, bible, plan)[1]]
    assert a == b and len(set(a)) == len(a)


# ---------------- imports ----------------
def test_import_text_encodings():
    assert "INT." in imports.to_text("INT. ROOM - DAY\n\nCafé.".encode("utf-8-sig"), "a.txt")
    assert "Café" in imports.to_text("INT. ROOM - DAY\n\nCafé.".encode("utf-16"), "a.txt")
    assert "Café" in imports.to_text("INT. ROOM - DAY\n\nCafé.".encode("cp1252"), "a.txt")


def test_import_rejects_bad_files():
    for raw, name in [(b"", "a.txt"), (b"PK\x03\x04zip", "a.docx"), (b"x" * (imports.MAX_BYTES + 1), "a.txt")]:
        with pytest.raises(ScriptProblem):
            imports.to_text(raw, name)


def test_import_fdx():
    fdx = b"""<?xml version="1.0" encoding="UTF-8"?><FinalDraft DocumentType="Script"><Content>
    <Paragraph Type="Scene Heading"><Text>INT. OFFICE - NIGHT</Text></Paragraph>
    <Paragraph Type="Action"><Text>LENA (40) types.</Text></Paragraph>
    <Paragraph Type="Character"><Text>LENA</Text></Paragraph>
    <Paragraph Type="Dialogue"><Text>Done.</Text></Paragraph></Content></FinalDraft>"""
    s = parse(imports.to_text(fdx, "s.fdx")).to_dict()
    assert s["scenes"][0]["location"] == "OFFICE" and s["scenes"][0]["cast"] == ["LENA"]


def test_import_fdx_rejects_entities():
    with pytest.raises(ScriptProblem):
        imports.to_text(b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "b">]><FinalDraft/>', "s.fdx")


def test_import_pdf(tmp_path):
    fpdf = pytest.importorskip("fpdf")
    pdf = fpdf.FPDF()
    pdf.add_page()
    pdf.set_font("Courier", size=12)
    for line in ["INT. GARAGE - NIGHT", "", "OMAR (35) fixes a bike.", "", "OMAR", "Almost there.", "", "1."]:
        pdf.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
    raw = bytes(pdf.output())
    s = parse(imports.to_text(raw, "s.pdf")).to_dict()
    assert s["scenes"][0]["location"] == "GARAGE" and s["scenes"][0]["cast"] == ["OMAR"]


# ---------------- export ----------------
def test_csv_neutralises_formulas(script):
    p = store.create(WS, SAMPLE, "t", use_ai=False)
    raw = store.raw(WS, p["id"])
    raw["plan"][0]["shots"][0]["description"] = "=HYPERLINK(\"http://x\")"
    full = store.public(raw)
    rows = list(csv.reader(io.StringIO(export.shot_list_csv(full))))
    assert rows[0][0] == "scene" and rows[1][7].startswith("'=")


def test_strip_colours():
    assert export.strip_colour("INT", "DAY") == "#FFFFFF"
    assert export.strip_colour("EXT", "DAY") == "#F7E37A"
    assert export.strip_colour("INT", "NIGHT") == "#8FB4E8"
    assert export.strip_colour("EXT", "EVENING") == "#9ED39B"


# ---------------- API ----------------
def make(client):
    r = client.post("/api/projects/sample", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def test_health_and_status(client):
    assert client.get("/api/health").json() == {"ok": True}
    assert client.get("/api/status").json()["ai"] is False


def test_security_headers(client):
    r = client.get("/")
    assert "default-src 'self'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff"


def test_workspace_required(client):
    assert client.get("/api/projects").status_code == 400
    assert client.get("/api/projects", headers={"X-Workspace": "short"}).status_code == 400


def test_create_from_sample_text_and_file(client):
    p = make(client)
    assert p["made_by"] == "rules" and p["scene_count"] == 6 and p["shot_count"] > 0
    assert p["status"]["4"] == "check"
    r = client.post("/api/projects/text", headers=H, json={"text": "INT. ROOM - DAY\n\nANA (20) waits.\n\nANA\nHello?\n"})
    assert r.status_code == 200 and r.json()["scene_count"] == 1
    r = client.post("/api/projects", headers=H, files={"file": ("s.fountain", SAMPLE.encode(), "text/plain")})
    assert r.status_code == 200 and r.json()["title"] == "Monsoon Shutter"
    assert len(client.get("/api/projects", headers=H).json()) == 3


def test_bad_script_is_400(client):
    r = client.post("/api/projects/text", headers=H, json={"text": "no scenes here at all, just words"})
    assert r.status_code == 400 and "scene" in r.json()["detail"].lower()


def test_workspaces_are_separate(client):
    p = make(client)
    other = {"X-Workspace": "another_workspace_0001"}
    assert client.get(f"/api/projects/{p['id']}", headers=other).status_code == 404
    assert client.get("/api/projects", headers=other).json() == []
    assert client.get(f"/api/projects/{p['id']}/export/csv?w=another_workspace_0001").status_code == 404


def test_edit_bible_updates_prompts(client):
    p = make(client)
    meera = next(c for c in p["bible"]["characters"] if c["name"] == "MEERA")
    r = client.put(f"/api/projects/{p['id']}/bible/characters/{meera['id']}", headers=H,
                   json={"description": "Woman, 28, short curly hair, silver nose ring"})
    d = r.json()
    with_meera = [sh["id"] for pl in d["plan"] for sh in pl["shots"] if "MEERA" in sh["subjects"]]
    assert with_meera and all("silver nose ring" in d["prompts"][s]["image"] for s in with_meera)
    assert next(c for c in d["bible"]["characters"] if c["name"] == "MEERA")["source"] == "edited"


def test_edit_scene_shots_and_lock(client):
    p = make(client)
    pl = p["plan"][3]
    shots = pl["shots"] + [{"size": "Close-up", "angle": "Low angle", "movement": "Static", "subjects": ["ARJUN"],
                            "description": "Arjun appears.", "duration": 3}]
    d = client.put(f"/api/projects/{p['id']}/scenes/4", headers=H, json={"shots": shots, "wardrobe": {"MEERA": "yellow raincoat"}}).json()
    new = d["plan"][3]["shots"][-1]
    assert new["id"] == f"4-{len(shots)}" and new["source"] == "edited"
    assert d["status"]["4"] == "needs_review"  # Arjun isn't in scene 4
    assert not [i for i in d["issues"] if i["kind"] == "wardrobe"]
    d = client.put(f"/api/projects/{p['id']}/scenes/4", headers=H, json={"locked": True}).json()
    assert d["status"]["4"] == "locked" and d["locked"] == 1


def test_bad_shot_values_are_cleaned(client):
    p = make(client)
    d = client.put(f"/api/projects/{p['id']}/scenes/1", headers=H, json={"shots": [
        {"id": "1-1", "size": "<script>", "angle": "x", "movement": "y", "subjects": ["meera"], "description": "  a\n\nb ", "duration": 500}]}).json()
    sh = d["plan"][0]["shots"][0]
    assert (sh["size"], sh["angle"], sh["movement"], sh["subjects"], sh["description"], sh["duration"]) == \
        ("Medium", "Eye level", "Static", ["MEERA"], "a b", 30)


def test_dismiss_issue(client):
    p = make(client)
    iid = next(i["id"] for i in p["issues"] if i["kind"] == "wardrobe")
    d = client.post(f"/api/projects/{p['id']}/issues/{iid}", headers=H, json={"dismissed": True}).json()
    assert next(i for i in d["issues"] if i["id"] == iid)["dismissed"] is True
    assert d["status"]["4"] == "ready"
    assert client.post(f"/api/projects/{p['id']}/issues/nothex", headers=H, json={}).status_code == 404


def test_props_add_and_delete(client):
    p = make(client)
    d = client.post(f"/api/projects/{p['id']}/bible/props", headers=H, json={"name": "Umbrella", "scenes": [4]}).json()
    assert next(x for x in d["bible"]["props"] if x["name"] == "Umbrella")["found"] is True
    d = client.post(f"/api/projects/{p['id']}/bible/props", headers=H, json={"name": "Laser sword", "scenes": [1]}).json()
    assert next(x for x in d["bible"]["props"] if x["name"] == "Laser sword")["found"] is None
    assert client.post(f"/api/projects/{p['id']}/bible/props", headers=H, json={"name": "Umbrella"}).status_code == 400
    d = client.delete(f"/api/projects/{p['id']}/bible/props/umbrella", headers=H).json()
    assert "Umbrella" not in [x["name"] for x in d["bible"]["props"]]


def test_style(client):
    p = make(client)
    d = client.put(f"/api/projects/{p['id']}/style", headers=H, json={"look": "Black and white, 16mm", "aspect": "4:3", "title": "Rain"}).json()
    assert d["title"] == "Rain" and all("Black and white, 16mm" in x["image"] for x in d["prompts"].values())
    assert client.put(f"/api/projects/{p['id']}/style", headers=H, json={"aspect": "7:1"}).status_code == 400


def test_rebuild_keeps_locked_scenes(client):
    p = make(client)
    client.put(f"/api/projects/{p['id']}/scenes/2", headers=H, json={"summary": "My summary", "locked": True})
    client.put(f"/api/projects/{p['id']}/scenes/3", headers=H, json={"summary": "Lost summary"})
    d = client.post(f"/api/projects/{p['id']}/rebuild", headers=H).json()
    assert d["plan"][1]["summary"] == "My summary" and d["plan"][2]["summary"] != "Lost summary"


def test_exports(client):
    p = make(client)
    pack = client.get(f"/api/projects/{p['id']}/export/pack?w={WS}")
    assert pack.status_code == 200 and "Stripboard" in pack.text and "Monsoon Shutter" in pack.text
    assert pack.headers["content-security-policy"].startswith("default-src 'none'")
    c = client.get(f"/api/projects/{p['id']}/export/csv?w={WS}")
    assert c.status_code == 200 and "attachment" in c.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(c.text.lstrip("\ufeff"))))
    assert len(rows) == p["shot_count"] + 1
    j = client.get(f"/api/projects/{p['id']}/export/json?w={WS}").json()
    assert j["title"] == "Monsoon Shutter" and j["prompts"]
    assert client.get(f"/api/projects/{p['id']}/export/zip?w={WS}").status_code == 404


def test_pack_escapes_html(client):
    p = make(client)
    client.put(f"/api/projects/{p['id']}/style", headers=H, json={"title": "<img src=x onerror=alert(1)>"})
    pack = client.get(f"/api/projects/{p['id']}/export/pack?w={WS}").text
    assert "<img src=x" not in pack and "&lt;img" in pack


def test_delete(client):
    p = make(client)
    assert client.delete(f"/api/projects/{p['id']}", headers=H).json() == {"deleted": True}
    assert client.get(f"/api/projects/{p['id']}", headers=H).status_code == 404


def test_project_limit(client, monkeypatch):
    monkeypatch.setattr(store, "MAX_PER_WORKSPACE", 2)
    make(client)
    make(client)
    r = client.post("/api/projects/sample", headers=H)
    assert r.status_code == 400 and "Delete one" in r.json()["detail"]


def test_old_projects_expire(client):
    p = make(client)
    import time
    store.cleanup(now=time.time() + store.TTL_DAYS * 86400 + 60)
    assert client.get(f"/api/projects/{p['id']}", headers=H).status_code == 404


def test_rate_limit(client, monkeypatch):
    from app import main
    monkeypatch.setattr(main, "AI_PER_MINUTE", 2)
    make(client)
    make(client)
    assert client.post("/api/projects/sample", headers=H).status_code == 429


def test_upload_too_large(client):
    r = client.post("/api/projects", headers=H, files={"file": ("big.txt", b"x" * (imports.MAX_BYTES + 10), "text/plain")})
    assert r.status_code == 400 and "5 MB" in r.json()["detail"]
