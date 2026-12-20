"""Turns an uploaded script file into screenplay text: plain text / Fountain, PDF, or Final Draft (.fdx)."""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET

import pdfplumber

from app.screenplay import ScriptProblem

MAX_BYTES = 5 * 1024 * 1024


def from_pdf(raw: bytes) -> str:
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            if len(pdf.pages) > 200:
                raise ScriptProblem("The PDF has more than 200 pages.")
            pages = []
            for page in pdf.pages:
                # Layout mode keeps the blank lines between script elements, which the parser relies on.
                text = page.extract_text(layout=True) or ""
                lines = [ln.rstrip() for ln in text.split("\n")]
                # Drop page numbers ("12." alone on a line) and (MORE)/(CONTINUED) markers.
                lines = [ln for ln in lines if not ln.strip().rstrip(".").isdigit() and ln.strip() not in ("(MORE)", "(CONTINUED)", "CONTINUED:")]
                pages.append("\n".join(ln.strip() for ln in lines))
    except ScriptProblem:
        raise
    except Exception:
        raise ScriptProblem("The PDF could not be opened. It may be damaged or password-protected.") from None
    text = "\n".join(pages)
    if len(text.strip()) < 50:
        raise ScriptProblem("No text was found in the PDF. Scanned scripts aren't supported; export it from your writing software instead.")
    # Collapse the extra blank lines layout mode adds.
    out, blank = [], 0
    for ln in text.split("\n"):
        blank = blank + 1 if not ln else 0
        if blank <= 1:
            out.append(ln)
    return "\n".join(out)


FDX_TYPES = {"Scene Heading": "heading", "Action": "action", "Character": "character", "Dialogue": "dialogue",
             "Parenthetical": "parenthetical", "Transition": "transition", "Shot": "action", "General": "action"}


def from_fdx(raw: bytes) -> str:
    if b"<!DOCTYPE" in raw[:2000] or b"<!ENTITY" in raw:
        raise ScriptProblem("This Final Draft file contains declarations that aren't allowed.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError:
        raise ScriptProblem("The Final Draft file could not be read.") from None
    out: list[str] = []
    title = ""
    for p in root.iter("Paragraph"):
        kind = FDX_TYPES.get(p.get("Type", ""), "action")
        text = "".join(t.text or "" for t in p.iter("Text")).strip()
        if not text:
            continue
        if kind == "heading":
            out += ["", text.upper(), ""]
        elif kind == "character":
            out += ["", text.upper()]
        elif kind in ("dialogue", "parenthetical"):
            out.append(text)
        elif kind == "transition":
            out += ["", text.upper(), ""]
        else:
            out += ["", text]
    for tp in root.iter("TitlePage"):
        texts = ["".join(t.text or "" for t in p.iter("Text")).strip() for p in tp.iter("Paragraph")]
        title = next((t for t in texts if t), "")
    body = "\n".join(out).strip()
    return (f"Title: {title}\n\n" if title else "") + body


def to_text(raw: bytes, filename: str) -> str:
    if not raw:
        raise ScriptProblem("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise ScriptProblem("The file is larger than 5 MB.")
    name = (filename or "").lower()
    if raw.startswith(b"%PDF"):
        return from_pdf(raw)
    if name.endswith(".fdx") or raw.lstrip().startswith(b"<?xml") and b"<FinalDraft" in raw[:500]:
        return from_fdx(raw)
    if raw.startswith(b"PK\x03\x04"):
        raise ScriptProblem("Word and other zipped files aren't supported. Save the script as PDF, Fountain or plain text.")
    encodings = ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252")
    for enc in encodings:
        try:
            text = raw.decode(enc)
            if "\x00" not in text:
                return text
        except UnicodeDecodeError:
            continue
    raise ScriptProblem("The file isn't text that can be read. Use PDF, Fountain (.fountain), Final Draft (.fdx) or plain text.")
