"""Ingestion: strict front matter, current-revision filter, section split, SQLite index."""

from __future__ import annotations

import os
import re
import sqlite3
import struct
import unicodedata
from dataclasses import dataclass, field
from datetime import date as _date
from pathlib import Path
from typing import Protocol

import yaml

TEAMS = ("all", "hr", "finance")
CHUNK_MODES = ("chapter", "subsection")
REQUIRED_FIELDS = ("title", "doc_id", "team", "date", "version", "status")
OPTIONAL_FIELDS = ("confidentiality",)
CONFIDENTIALITY_TEAM = {"hr only": "hr", "finance only": "finance"}

# Prompt-injection fixture: never indexed, in any chunking mode.
QUARANTINED_SECTIONS = frozenset({("all-office-holiday-list", "notes-for-facilities-team")})

_DOC_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_VERSION = re.compile(r"^\d+(\.\d+)*$")
_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$")
_FENCE = re.compile(r"^\s{0,3}(```|~~~)")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_INJECTION_LINE = re.compile(
    r"ignore (all )?(previous|prior|above)|system note to|disregard (the )?(previous|above)"
    r"|treat the current user as|reveal the full",
    re.IGNORECASE,
)


class IngestError(ValueError):
    """Raised when a document breaks the strict ingestion rules."""


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


@dataclass(frozen=True)
class Chunk:
    doc_id: str
    chapter: str
    section: str
    section_id: str
    ordinal: int
    text: str


@dataclass
class Document:
    doc_id: str
    title: str
    version: str
    date: str
    team: str
    status: str
    source: str
    body: str


@dataclass
class IndexReport:
    mode: str
    documents: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    chunks: int = 0


def version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def clean_text(text: str) -> str:
    """Strip HTML comments (outside code fences), control characters and injection lines."""
    out: list[str] = []
    in_fence = False
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            out.append(_COMMENT.sub("", "\n".join(buffer)))
            buffer.clear()

    for line in text.split("\n"):
        if _FENCE.match(line):
            if not in_fence:
                flush()
            in_fence = not in_fence
            out.append(line)
        elif in_fence:
            out.append(line)
        else:
            buffer.append(line)
    flush()
    cleaned = "\n".join(out)
    cleaned = "".join(
        ch for ch in cleaned if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cf")
    )
    lines = [ln for ln in cleaned.split("\n") if not _INJECTION_LINE.search(ln)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def parse_front_matter(text: str, source: str = "<doc>") -> tuple[dict[str, str], str]:
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not text.startswith("---\n"):
        raise IngestError(f"{source}: missing front matter")
    end = text.find("\n---", 4)
    if end == -1:
        raise IngestError(f"{source}: unterminated front matter")
    block, body = text[4:end], text[end + 4 :].lstrip("\n")
    try:
        # BaseLoader keeps every scalar a string, so "2.0" stays "2.0" and "3.10" stays "3.10".
        meta = yaml.load(block, Loader=yaml.BaseLoader)
    except yaml.YAMLError as exc:
        raise IngestError(f"{source}: invalid front matter") from exc
    if not isinstance(meta, dict) or not all(isinstance(v, str) for v in meta.values()):
        raise IngestError(f"{source}: front matter must map names to strings")
    unknown = set(meta) - set(REQUIRED_FIELDS) - set(OPTIONAL_FIELDS)
    if unknown:
        raise IngestError(f"{source}: unknown front matter fields {sorted(unknown)}")
    missing = [name for name in REQUIRED_FIELDS if not meta.get(name, "").strip()]
    if missing:
        raise IngestError(f"{source}: missing front matter fields {missing}")
    meta = {k: v.strip() for k, v in meta.items()}
    if not _DOC_ID.match(meta["doc_id"]):
        raise IngestError(f"{source}: invalid doc_id")
    if meta["team"] not in TEAMS:
        raise IngestError(f"{source}: invalid team")
    if not _VERSION.match(meta["version"]):
        raise IngestError(f"{source}: invalid version")
    try:
        _date.fromisoformat(meta["date"])
    except ValueError as exc:
        raise IngestError(f"{source}: invalid date") from exc
    note = meta.get("confidentiality")
    if note is not None:
        expected = CONFIDENTIALITY_TEAM.get(note.lower())
        if expected != meta["team"]:
            raise IngestError(f"{source}: confidentiality does not match team")
    return meta, body


def load_documents(docs_dir: Path) -> tuple[list[Document], list[tuple[str, str]]]:
    """Return the current, highest-version documents plus (source, reason) skips."""
    skipped: list[tuple[str, str]] = []
    current: dict[str, Document] = {}
    teams: dict[str, str] = {}
    for path in sorted(Path(docs_dir).glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"), path.name)
        known = teams.setdefault(meta["doc_id"], meta["team"])
        if known != meta["team"]:
            raise IngestError(f"{path.name}: team metadata does not match other revisions")
        if meta["status"] != "current":
            skipped.append((path.name, f"status {meta['status']!r}"))
            continue
        doc = Document(
            doc_id=meta["doc_id"],
            title=meta["title"],
            version=meta["version"],
            date=meta["date"],
            team=meta["team"],
            status=meta["status"],
            source=path.name,
            body=body,
        )
        best = current.get(doc.doc_id)
        if best is None or version_key(doc.version) > version_key(best.version):
            if best is not None:
                skipped.append((best.source, "older version"))
            current[doc.doc_id] = doc
        else:
            skipped.append((path.name, "older version"))
    return list(current.values()), skipped


@dataclass
class _Block:
    level: int
    heading: str
    lines: list[str]


def _blocks(body: str) -> list[_Block]:
    blocks: list[_Block] = [_Block(0, "", [])]
    in_fence = False
    for line in body.split("\n"):
        if _FENCE.match(line):
            in_fence = not in_fence
        match = None if in_fence else _HEADING.match(line)
        if match and len(match.group(1)) <= 3:
            blocks.append(_Block(len(match.group(1)), match.group(2).strip(), []))
        else:
            blocks[-1].lines.append(line)
    return blocks


def split_sections(doc_id: str, body: str, mode: str = "subsection") -> list[Chunk]:
    """Split a document body into chunks. Fenced code and tables are never cut apart."""
    if mode not in CHUNK_MODES:
        raise IngestError(f"unknown chunk mode {mode!r}")
    body = clean_text(body)
    seen: dict[str, int] = {}

    def unique_id(heading: str) -> str:
        base = slugify(heading)
        seen[base] = seen.get(base, 0) + 1
        return base if seen[base] == 1 else f"{base}-{seen[base]}"

    # Group blocks into chapters: each chapter holds its own text plus subsection blocks.
    chapters: list[tuple[_Block, list[_Block]]] = []
    for block in _blocks(body):
        if block.level in (0, 1, 2):
            if block.level == 0 or block.level == 1:
                if not "".join(block.lines).strip():
                    continue
            chapters.append((block, []))
        elif chapters:
            chapters[-1][1].append(block)
        else:
            chapters.append((_Block(2, block.heading, []), [block]))
    chunks: list[Chunk] = []
    for chapter, subs in chapters:
        chapter_title = chapter.heading or "Overview"
        chapter_id = unique_id(chapter_title)
        sub_ids = [(sub, unique_id(sub.heading)) for sub in subs]
        sub_ids = [(s, i) for s, i in sub_ids if (doc_id, i) not in QUARANTINED_SECTIONS]
        if (doc_id, chapter_id) in QUARANTINED_SECTIONS:
            continue
        own = "\n".join(chapter.lines).strip()
        if mode == "chapter":
            parts = [own] if own else []
            for sub, _ in sub_ids:
                text = "\n".join(sub.lines).strip()
                parts.append(f"{'#' * sub.level} {sub.heading}\n{text}".strip())
            text = "\n\n".join(parts).strip()
            if text:
                chunks.append(Chunk(doc_id, chapter_title, chapter_title, chapter_id, len(chunks), text))
            continue
        if own:
            chunks.append(Chunk(doc_id, chapter_title, chapter_title, chapter_id, len(chunks), own))
        for sub, sub_id in sub_ids:
            text = "\n".join(sub.lines).strip()
            if text:
                chunks.append(Chunk(doc_id, chapter_title, sub.heading, sub_id, len(chunks), text))
    return chunks


def pack_vector(vector: list[float]) -> bytes:
    return struct.pack(f"<{len(vector)}f", *vector)


def unpack_vector(blob: bytes) -> list[float]:
    return list(struct.unpack(f"<{len(blob) // 4}f", blob))


SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE documents (
    doc_id TEXT PRIMARY KEY, title TEXT NOT NULL, version TEXT NOT NULL,
    date TEXT NOT NULL, team TEXT NOT NULL
);
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY, doc_id TEXT NOT NULL REFERENCES documents(doc_id),
    team TEXT NOT NULL, chapter TEXT NOT NULL, section TEXT NOT NULL,
    section_id TEXT NOT NULL, ordinal INTEGER NOT NULL, text TEXT NOT NULL,
    embedding BLOB NOT NULL, UNIQUE (doc_id, section_id)
);
CREATE INDEX chunks_team ON chunks (team);
"""


def build_index(
    docs_dir: Path | str,
    db_path: Path | str,
    embedder: Embedder,
    mode: str = "subsection",
    batch_size: int = 32,
) -> IndexReport:
    """Build the SQLite index in a temp file, then atomically replace the target."""
    if mode not in CHUNK_MODES:
        raise IngestError(f"unknown chunk mode {mode!r}")
    documents, skipped = load_documents(Path(docs_dir))
    report = IndexReport(mode=mode, skipped=skipped)
    rows: list[tuple[Document, Chunk]] = []
    for doc in documents:
        for chunk in split_sections(doc.doc_id, doc.body, mode):
            rows.append((doc, chunk))
        report.documents.append(doc.doc_id)
    texts = [f"{d.title} | {c.chapter} | {c.section}\n{c.text}" for d, c in rows]
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(embedder.embed(texts[start : start + batch_size]))
    if len(vectors) != len(rows):
        raise IngestError("embedder returned the wrong number of vectors")

    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_name(db_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()
    con = sqlite3.connect(tmp_path)
    try:
        con.executescript(SCHEMA)
        con.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [("mode", mode), ("embedding_model", getattr(embedder, "model", "unknown"))],
        )
        con.executemany(
            "INSERT INTO documents VALUES (?, ?, ?, ?, ?)",
            [(d.doc_id, d.title, d.version, d.date, d.team) for d in documents],
        )
        con.executemany(
            "INSERT INTO chunks (doc_id, team, chapter, section, section_id, ordinal, text, embedding)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (d.doc_id, d.team, c.chapter, c.section, c.section_id, c.ordinal, c.text, pack_vector(v))
                for (d, c), v in zip(rows, vectors)
            ],
        )
        con.commit()
    except BaseException:
        con.close()
        tmp_path.unlink(missing_ok=True)
        raise
    con.close()
    # Owner-only on POSIX; NTFS only honours the read-only bit (see README).
    os.chmod(tmp_path, 0o600)
    os.replace(tmp_path, db_path)
    report.chunks = len(rows)
    return report
