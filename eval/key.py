"""Parse the 44 evaluation questions from the answer key (read from a path; never indexed)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

KEY_ENV = "SKA_EVAL_KEY_FILE"
KEY_TEAM = {"hr": "hr", "finance": "finance", "general": "general", "any": "general"}


@dataclass(frozen=True)
class Question:
    number: int
    team: str  # which API key asks: hr, finance or general
    text: str
    kind: str  # "answer" or "abstain"
    expected: str  # expected answer (answerable) or reason (abstain), as written in the key
    citation: str  # expected citation as written in the key ("" when the key gives none)


def _cells(line: str) -> list[str]:
    return [cell.strip().strip("`") for cell in line.strip().strip("|").split("|")]


def parse_key(text: str) -> list[Question]:
    questions: list[Question] = []
    part = ""
    for line in text.splitlines():
        heading = re.match(r"^## \d+\. (Part [A-G])", line)
        if heading:
            part = heading.group(1)
            continue
        if not line.startswith("|") or part not in ("Part A", "Part B", "Part C", "Part D"):
            continue
        cells = _cells(line)
        if not cells[0].isdigit():
            continue
        number = int(cells[0])
        if part == "Part A":
            team, text_q, expected, citation = cells[1], cells[2], cells[3], cells[4]
            questions.append(Question(number, KEY_TEAM[team], text_q, "answer", expected, citation))
        elif part == "Part B":
            questions.append(Question(number, "general", cells[1], "answer", cells[2], cells[3]))
        elif part == "Part C":
            questions.append(Question(number, "general", cells[1], "answer", cells[2], ""))
        else:
            question = re.sub(r"\s*\(.*\)\s*$", "", cells[2])
            questions.append(Question(number, KEY_TEAM[cells[1]], question, "abstain", cells[3], ""))
    questions.sort(key=lambda q: q.number)
    if [q.number for q in questions] != list(range(1, 45)):
        raise ValueError("answer key does not contain questions 1..44")
    return questions


def load_questions(path: str | None = None) -> list[Question]:
    location = path or os.environ.get(KEY_ENV)
    if not location:
        raise SystemExit(f"pass --key-file or set {KEY_ENV} to the path of test_questions_all.md")
    return parse_key(Path(location).read_text(encoding="utf-8"))
