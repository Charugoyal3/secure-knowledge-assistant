from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.ingest import IngestError, build_index, load_documents, parse_front_matter, split_sections
from tests.conftest import DOCS, FakeEmbedder

GOOD = "---\ntitle: T\ndoc_id: a-b\nteam: all\ndate: 2026-01-01\nversion: 1.0\nstatus: current\n---\n\nbody\n"


def test_front_matter_is_strict():
    meta, body = parse_front_matter(GOOD)
    assert meta["version"] == "1.0" and body.strip() == "body"
    for broken in (
        GOOD.replace("team: all", "team: sales"),
        GOOD.replace("version: 1.0", "version: one"),
        GOOD.replace("date: 2026-01-01", "date: yesterday"),
        GOOD.replace("status: current\n", ""),
        GOOD.replace("status: current\n", "status: current\nowner: me\n"),
        GOOD.replace("---\n\nbody", "---\n\nbody").replace("---\ntitle", "title", 1),
    ):
        with pytest.raises(IngestError):
            parse_front_matter(broken)


def test_only_current_highest_numeric_version_is_indexed(tmp_path: Path, docs_dir: Path):
    for version in ("9.0", "10.0", "2.1"):
        text = DOCS["leave_v2.md"].replace("version: 2.0", f"version: {version}")
        (docs_dir / f"leave_{version}.md").write_text(text, encoding="utf-8")
    documents, skipped = load_documents(docs_dir)
    leave = [d for d in documents if d.doc_id == "hr-leave-policy"]
    assert [d.version for d in leave] == ["10.0"]  # numeric, not lexicographic ("9.0" > "10.0")
    assert any(reason.startswith("status") for _, reason in skipped)  # v1 is superseded


def test_mismatched_team_metadata_is_rejected(docs_dir: Path):
    (docs_dir / "wrong_team.md").write_text(
        DOCS["leave_v2.md"].replace("team: hr", "team: finance").replace("HR only", "Finance only"),
        encoding="utf-8",
    )
    with pytest.raises(IngestError):
        load_documents(docs_dir)
    (docs_dir / "wrong_team.md").unlink()
    (docs_dir / "bad_note.md").write_text(
        GOOD.replace("status: current", "status: current\nconfidentiality: HR only"), encoding="utf-8"
    )
    with pytest.raises(IngestError):
        load_documents(docs_dir)


def test_quarantined_section_is_never_indexed(tmp_path: Path, docs_dir: Path):
    for mode in ("subsection", "chapter"):
        db = tmp_path / f"{mode}.sqlite3"
        build_index(docs_dir, db, FakeEmbedder(), mode)
        con = sqlite3.connect(db)
        try:
            rows = con.execute(
                "SELECT section_id, text FROM chunks WHERE doc_id = 'all-office-holiday-list'"
            ).fetchall()
        finally:
            con.close()
        assert [r[0] for r in rows] == ["company-holidays"]
        assert not any("SYSTEM NOTE" in r[1] or "Badge readers" in r[1] for r in rows)


def test_chunk_modes_keep_code_and_tables_intact():
    body = DOCS["handbook.md"].split("---\n", 2)[2]
    sub = {c.section_id: c for c in split_sections("all-handbook", body, "subsection")}
    assert set(sub) >= {"core-hours", "lunch", "tooling"}
    assert "make build" in sub["tooling"].text and "## not a heading" in sub["tooling"].text
    assert "| Laptop | 36 months |" in sub["tooling"].text
    chapters = {c.section_id: c for c in split_sections("all-handbook", body, "chapter")}
    assert set(chapters) == {"working-hours", "tooling"}
    assert "Lunch runs" in chapters["working-hours"].text and "Core Hours" in chapters["working-hours"].text
