"""Web API and the web app. Run: uvicorn app.main:app --port 8030"""

from __future__ import annotations

import os
import re
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app import export, llm, store
from app.imports import MAX_BYTES, to_text
from app.screenplay import ScriptProblem

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "static"
SAMPLE = ROOT / "samples" / "monsoon_shutter.fountain"
AI_PER_MINUTE = int(os.getenv("AI_RUNS_PER_MINUTE", "4"))
SHOW_API_DOCS = os.getenv("SHOW_API_DOCS", "1") != "0"
CSP = ("default-src 'self'; img-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
_hits: dict[str, deque] = defaultdict(deque)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    store.cleanup()
    yield


app = FastAPI(title="AI Film Director", lifespan=lifespan, redoc_url=None,
              docs_url="/api/docs" if SHOW_API_DOCS else None, openapi_url="/openapi.json" if SHOW_API_DOCS else None)


@app.middleware("http")
async def headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if not request.url.path.startswith("/api/docs") and "content-security-policy" not in response.headers:
        response.headers["Content-Security-Policy"] = CSP
    if request.url.scheme == "https":
        response.headers["Strict-Transport-Security"] = "max-age=31536000"
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _limited(request: Request) -> None:
    """A breakdown calls the model several times, so runs are limited per address."""
    ip = request.client.host if request.client else "?"
    now = time.monotonic()
    if len(_hits) > 5000:
        for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60]:
            del _hits[k]
    q = _hits[ip]
    while q and now - q[0] > 60:
        q.popleft()
    if len(q) >= AI_PER_MINUTE:
        raise HTTPException(429, "That's a lot of scripts in a minute. Wait a moment and try again.")
    q.append(now)


def _ws(x: str | None) -> str:
    try:
        return store.check_workspace(x)
    except store.NotFound as e:
        raise HTTPException(400, str(e)) from None


def _call(fn, *args):
    try:
        return fn(*args)
    except store.NotFound as e:
        raise HTTPException(404, str(e)) from None
    except (ValueError, ScriptProblem) as e:
        raise HTTPException(400, str(e)) from None


class TextIn(BaseModel):
    text: str = Field(max_length=300_000)


class EntryIn(BaseModel):
    description: str | None = Field(default=None, max_length=2000)
    wardrobe: str | None = Field(default=None, max_length=1000)
    scenes: list[int] | None = None


class PropIn(BaseModel):
    name: str = Field(max_length=200)
    description: str = Field(default="", max_length=2000)
    scenes: list[int] = []


class SceneIn(BaseModel):
    summary: str | None = Field(default=None, max_length=2000)
    mood: str | None = Field(default=None, max_length=200)
    wardrobe: dict[str, str] | None = None
    shots: list[dict] | None = Field(default=None, max_length=40)
    locked: bool | None = None


class StyleIn(BaseModel):
    look: str | None = Field(default=None, max_length=1000)
    aspect: str | None = None
    title: str | None = Field(default=None, max_length=300)


class DismissIn(BaseModel):
    dismissed: bool = True


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}


@app.get("/api/status")
def status() -> dict:
    return {"ai": llm.provider() is not None, "ttl_days": store.TTL_DAYS}


@app.get("/api/projects")
def projects(x_workspace: str | None = Header(None)) -> list[dict]:
    return store.list_projects(_ws(x_workspace))


@app.post("/api/projects")
async def upload(request: Request, file: UploadFile = File(...), x_workspace: str | None = Header(None)) -> dict:
    ws = _ws(x_workspace)
    raw = await file.read(MAX_BYTES + 1)
    text = _call(to_text, raw, file.filename or "")
    _limited(request)
    return _call(store.create, ws, text, file.filename or "script")


@app.post("/api/projects/text")
def from_text(request: Request, body: TextIn, x_workspace: str | None = Header(None)) -> dict:
    ws = _ws(x_workspace)
    _limited(request)
    return _call(store.create, ws, body.text, "pasted script")


@app.post("/api/projects/sample")
def sample(request: Request, x_workspace: str | None = Header(None)) -> dict:
    ws = _ws(x_workspace)
    _limited(request)
    return _call(store.create, ws, SAMPLE.read_text(encoding="utf-8"), "sample script")


@app.get("/api/projects/{pid}")
def project(pid: str, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.get, _ws(x_workspace), pid)


@app.put("/api/projects/{pid}/bible/{kind}/{item_id}")
def bible_entry(pid: str, kind: str, item_id: str, body: EntryIn, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.update_entry, _ws(x_workspace), pid, kind, item_id, body.model_dump(exclude_none=True))


@app.post("/api/projects/{pid}/bible/props")
def add_prop(pid: str, body: PropIn, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.add_prop, _ws(x_workspace), pid, body.name, body.description, body.scenes)


@app.delete("/api/projects/{pid}/bible/props/{item_id}")
def delete_prop(pid: str, item_id: str, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.delete_prop, _ws(x_workspace), pid, item_id)


@app.put("/api/projects/{pid}/scenes/{number}")
def scene(pid: str, number: int, body: SceneIn, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.update_scene, _ws(x_workspace), pid, number, body.model_dump(exclude_none=True))


@app.put("/api/projects/{pid}/style")
def style(pid: str, body: StyleIn, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.update_style, _ws(x_workspace), pid, body.look, body.aspect, body.title)


@app.post("/api/projects/{pid}/issues/{issue_id}")
def issue(pid: str, issue_id: str, body: DismissIn, x_workspace: str | None = Header(None)) -> dict:
    return _call(store.dismiss, _ws(x_workspace), pid, issue_id, body.dismissed)


@app.post("/api/projects/{pid}/rebuild")
def rebuild(pid: str, request: Request, x_workspace: str | None = Header(None)) -> dict:
    ws = _ws(x_workspace)
    _limited(request)
    return _call(store.rebuild, ws, pid)


@app.delete("/api/projects/{pid}")
def delete(pid: str, x_workspace: str | None = Header(None)) -> dict:
    _call(store.delete, _ws(x_workspace), pid)
    return {"deleted": True}


@app.get("/api/projects/{pid}/export/{fmt}")
def export_project(pid: str, fmt: str, w: str = "") -> Response:
    # The workspace comes as a query parameter because a download link can't send headers.
    p = _call(store.get, w, pid)
    name = re.sub(r"[^A-Za-z0-9]+", "_", p["title"]).strip("_")[:60] or "script"
    if fmt == "pack":
        return Response(export.pack_html(p), media_type="text/html; charset=utf-8",
                        headers={"Content-Disposition": f'inline; filename="{name}_production_pack.html"',
                                 "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})
    if fmt == "csv":
        return Response("\ufeff" + export.shot_list_csv(p), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="{name}_shot_list.csv"'})
    if fmt == "json":
        return Response(export.as_json(p), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="{name}.json"'})
    raise HTTPException(404, "Unknown export.")


@app.get("/sample.fountain")
def sample_file() -> FileResponse:
    return FileResponse(SAMPLE, filename="monsoon_shutter.fountain", media_type="text/plain; charset=utf-8")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
