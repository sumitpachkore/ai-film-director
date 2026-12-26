# AI Film Director

[![tests](https://github.com/sumitpachkore/ai-film-director/actions/workflows/tests.yml/badge.svg)](https://github.com/sumitpachkore/ai-film-director/actions/workflows/tests.yml)

[![Watch the 37-second demo](docs/demo.jpg)](https://black-signal-portfolio.vercel.app/work/ai-film-director-demo.mp4)

**[Watch the 37-second demo](https://black-signal-portfolio.vercel.app/work/ai-film-director-demo.mp4)** (no sound, captions on screen). It turns the sample script into scenes, storyboards and prompts, and flags a raincoat that changes colour. Waiting for the AI is sped up. [Case study](https://black-signal-portfolio.vercel.app/work/ai-film-director)

Turn a screenplay into a production plan you can shoot from, or feed to an image or video generator.

Upload a script and you get:

- **A stripboard.** Every scene as a strip, coloured the way production boards are: interior day white, exterior day yellow,
  interior night blue, exterior night green. Each strip shows the cast, the length in eighths of a page and the scene's status.
- **A production bible.** One description for each character, location and prop.
- **A shot list.** Size, angle, movement, length and what's on screen for every shot. All of it is editable.
- **Image and video prompts for every shot.** These are built from the bible, so every prompt describes a character with the
  same words. Edit a description once and every prompt that uses it changes.
- **Continuity notes.** Examples: a raincoat that turns from yellow to red on the same story day, moonlight in a day scene,
  a character in a shot who isn't in the scene.
- **Exports.** A printable production pack, a shot list as CSV, and everything as JSON.

The app doesn't generate images or video. It writes the plan and the prompts; you copy a prompt into the generator you use.

## How it works

```
script (PDF, .fdx, Fountain, text)
  → parser (fixed rules): scenes, headings, INT/EXT, time of day, cast, dialogue, page eighths
  → breakdown: Gemini writes the bible and proposes shots as JSON
       → grounding: the model can't add characters or locations, shots only use the scene's cast,
         props the script never mentions are flagged
       → without a key, or if the model fails: a simpler breakdown from fixed rules
  → prompts (fixed code): bible descriptions quoted word for word + shot + location + time-of-day light + the film's look
  → continuity checks (fixed rules)
  → you review, edit and approve each scene (approved scenes are kept when you break the script down again)
  → exports
```

The model only writes descriptions and shot ideas. The parser, prompts and continuity checks are fixed code, and the tests
cover them.

**Continuity checks**

| Check | Example |
|---|---|
| Wardrobe changes colour on the same story day | Yellow raincoat in scene 1, red raincoat in scene 4 |
| A shot describes a costume differently from the scene's wardrobe | Wardrobe says yellow, shot 4-2 says red |
| Light contradicts the time of day | "Moonlight" in a DAY scene |
| A character in a shot isn't in the scene | Arjun in a shot of scene 4 |
| A character or location has no description | Prompts can't keep them consistent |
| A prop the script never mentions | Suggested but not in the script |
| A hand-written prompt leaves out a character's description | The character may look different in that shot |

A new story day starts when the script goes from night back to day. `CONTINUOUS` and `LATER` scenes take the time of the scene
before them. A note can be marked as intended when the change is on purpose.

## Run it

Python 3.11 or newer.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # macOS / Linux
pip install -r requirements-dev.txt
uvicorn app.main:app --port 8030
```

Open http://localhost:8030 and choose **Try the sample script**.

AI is optional. Without a key the app still parses the script, builds a simpler breakdown and checks continuity; character
and location descriptions are left for you to fill in. To turn AI on, create a `.env` file next to this README:

```
GEMINI_API_KEY=your-key
```

Get a key at https://aistudio.google.com/apikey. To use an OpenAI-compatible API instead, set `OPENAI_API_KEY` (and
`OPENAI_BASE_URL` for a self-hosted server). Check the key with `python -m app.llm`. It prints the model's reply, not the key.

Run the tests:

```bash
pytest
```

They make no network calls. The AI tests use a fake model that tries to invent a character, a location and a prop, and check
that the app removes or flags them.

## Deploy it

The repository has a `Dockerfile`:

```bash
docker build -t ai-film-director .
docker run -p 8000:8000 -v film:/data -e GEMINI_API_KEY=your-key ai-film-director
```

- **Use a paid AI key for unreleased scripts.** On Google's free Gemini tier, Google may use what it receives to improve its
  products.
- **Give it a persistent disk** mounted at `/data`. Without one, projects disappear when the container restarts.
- **Serve it over HTTPS** and run one instance (SQLite storage, in-memory rate limits).
- Set the key as a secret in the host's dashboard, never in the image or the repository.

| Setting | Default | What it does |
|---|---|---|
| `GEMINI_API_KEY` / `OPENAI_API_KEY` | none | Turns on the AI breakdown. |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | Model name. |
| `DATA_DIR` | `./data` (`/data` in Docker) | Where the database is stored. |
| `PROJECT_TTL_DAYS` | `7` | Projects are deleted this long after their last change. |
| `MAX_PROJECTS_PER_WORKSPACE` | `20` | Most scripts one browser can keep at once. |
| `AI_RUNS_PER_MINUTE` | `4` | Breakdowns allowed per minute from one address. |
| `SHOW_API_DOCS` | `1` (`0` in Docker) | Show the developer API pages at `/api/docs`. |
| `PORT` | `8000` | Port inside the container. |

Health check: `GET /api/health` returns `{"ok": true}`.

## Privacy and limits

- Each browser gets a random workspace id; scripts are only listed, shown and exported within it. There are no accounts.
- Projects are deleted 7 days after the last change, or when the user deletes them.
- With a key, the script's text is sent to the model. The **Privacy** link in the app says so.
- Strict Content-Security-Policy, `nosniff`, `no-referrer`, HSTS over HTTPS. Final Draft files with XML entity declarations
  are refused.
- Scripts up to 5 MB, 300,000 characters and 200 scenes. The AI writes shots for the first 48 scenes; later scenes get the
  simpler rules-based plan. Scanned (image-only) PDFs aren't read.

## Sample script

`samples/monsoon_shutter.fountain` is a short original script written for this project: six scenes around Lonavala station in
the monsoon. It contains a deliberate continuity slip (Meera's raincoat is yellow in scene 1 and red in scene 4, on the same
day) so the continuity check has something to find.

## Layout

```
app/
  screenplay.py   parser: Fountain / plain text, headings, cast, dialogue, eighths, story time
  imports.py      PDF, Final Draft (.fdx) and text files to screenplay text
  breakdown.py    bible and shot plan: AI with grounding, or fixed rules
  prompts.py      image and video prompts from the bible
  continuity.py   continuity checks
  store.py        SQLite projects per browser workspace, edits, approvals, expiry
  export.py       production pack (HTML), shot list (CSV), JSON
  main.py         FastAPI routes and security headers
  llm.py          Gemini or OpenAI-compatible calls; keys only from the environment
static/           the web app (plain HTML, CSS and JavaScript)
samples/          the sample script
tests/            pytest
```
