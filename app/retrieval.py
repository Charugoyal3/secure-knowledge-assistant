"""Team-scoped retrieval over the SQLite index (dense cosine + lexical rerank)."""

from __future__ import annotations

import math
import re
import sqlite3
from pathlib import Path
from typing import Any

from app.ingest import Embedder, clean_text, unpack_vector

# The team comes only from the server-side key; this map is the whole access policy.
VISIBLE_TEAMS: dict[str, tuple[str, ...]] = {
    "general": ("all",),
    "hr": ("hr", "all"),
    "finance": ("finance", "all"),
}

DENSE_WEIGHT = 0.5
LEXICAL_WEIGHT = 0.5

_TOKEN = re.compile(r"[a-z0-9]+")
STOPWORDS = frozenset(
    "a an and are as at be been by can could do does did for from has have how i if in into is it its "
    "me my of on or our should so than that the their then there these they this to was we were what "
    "when where which who whom why will with would you your".split()
)


def stem(token: str) -> str:
    for suffix in ("ing", "ed", "es", "s", "ly"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            return token[: -len(suffix)]
    return token


def content_terms(text: str) -> list[str]:
    return [stem(t) for t in _TOKEN.findall(text.lower()) if t not in STOPWORDS]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Repository:
    def __init__(self, db_path: Path | str, embedder: Embedder) -> None:
        self.db_path = Path(db_path)
        self.embedder = embedder

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(self.db_path)
        con.row_factory = sqlite3.Row
        return con

    @staticmethod
    def _teams(team: str) -> tuple[str, ...]:
        return VISIBLE_TEAMS.get(team, ())

    def list_sources(self, team: str) -> list[dict[str, Any]]:
        teams = self._teams(team)
        if not teams:
            return []
        marks = ",".join("?" * len(teams))
        with self._open() as con:
            rows = con.execute(
                f"SELECT d.doc_id, d.title, d.version, d.date, d.team,"
                f" (SELECT COUNT(*) FROM chunks c WHERE c.doc_id = d.doc_id) AS sections"
                f" FROM documents d WHERE d.team IN ({marks}) ORDER BY d.doc_id",
                teams,
            ).fetchall()
        return [dict(row) for row in rows]

    def get_section(self, team: str, doc_id: str, section_id: str) -> dict[str, Any] | None:
        teams = self._teams(team)
        if not teams:
            return None
        marks = ",".join("?" * len(teams))
        with self._open() as con:
            row = con.execute(
                f"SELECT c.*, d.title, d.version, d.date FROM chunks c JOIN documents d USING (doc_id)"
                f" WHERE c.team IN ({marks}) AND c.doc_id = ? AND c.section_id = ?",
                (*teams, doc_id, section_id),
            ).fetchone()
        return self._result(row) if row else None

    def search(self, team: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        teams = self._teams(team)
        terms = list(dict.fromkeys(content_terms(query)))
        if not teams or not query.strip():
            return []
        marks = ",".join("?" * len(teams))
        # Filter by team in SQL: restricted rows are never loaded, embedded-compared or scored.
        with self._open() as con:
            rows = con.execute(
                f"SELECT c.*, d.title, d.version, d.date FROM chunks c JOIN documents d USING (doc_id)"
                f" WHERE c.team IN ({marks})",
                teams,
            ).fetchall()
        if not rows:
            return []
        query_vector = self.embedder.embed([query])[0]
        term_sets = [set(content_terms(f"{r['title']} {r['section']} {r['text']}")) for r in rows]
        idf = {
            t: math.log(1 + len(rows) / (1 + sum(1 for s in term_sets if t in s))) for t in terms
        }
        total = sum(idf.values()) or 1.0
        results = []
        for row, tset in zip(rows, term_sets):
            dense = max(0.0, cosine(query_vector, unpack_vector(row["embedding"])))
            lexical = sum(idf[t] for t in terms if t in tset) / total
            item = self._result(row)
            item.update(
                dense=round(dense, 4),
                lexical=round(lexical, 4),
                score=round(DENSE_WEIGHT * dense + LEXICAL_WEIGHT * lexical, 4),
            )
            results.append(item)
        results.sort(key=lambda r: (-r["score"], r["doc_id"], r["section_id"]))
        return results[: max(1, limit)]

    def _open(self):
        return _Closing(self._connect())

    @staticmethod
    def _result(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "doc_id": row["doc_id"],
            "title": row["title"],
            "version": row["version"],
            "date": row["date"],
            "chapter": row["chapter"],
            "section": row["section"],
            "section_id": row["section_id"],
            "text": clean_text(row["text"]),
        }


class _Closing:
    """Context manager that really closes the sqlite connection (needed for os.replace on Windows)."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con

    def __enter__(self) -> sqlite3.Connection:
        return self.con

    def __exit__(self, *exc: object) -> None:
        self.con.close()
