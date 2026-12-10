"""Evaluation runner.

  python -m eval.run index   [--docs sample_docs] [--out var/eval]
  python -m eval.run score   --key-file PATH [--mode subsection] [--out var/eval]
  python -m eval.run compare --key-file PATH [--out var/eval]

Needs Ollama (all-minilm and qwen2.5:3b) at SKA_OLLAMA_URL. The answer key is only read for its
questions; it is never indexed or copied.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from app.graph import KnowledgeGraph
from app.ingest import CHUNK_MODES, build_index
from app.retrieval import Repository
from app.runtime import load_settings, make_ollama
from eval.grading import RULES, citation_matches, grade
from eval.key import Question, load_questions

HIT_RANGE = range(15, 36)  # the 21 handbook/precision questions used for the chunking comparison


def db_for(out: Path, mode: str) -> Path:
    return out / f"{mode}.sqlite3"


def cmd_index(args: argparse.Namespace) -> None:
    ollama = make_ollama(load_settings())
    for mode in CHUNK_MODES:
        started = time.time()
        report = build_index(args.docs, db_for(args.out, mode), ollama, mode)
        print(f"{mode}: {len(report.documents)} documents, {report.chunks} chunks, {time.time() - started:.1f}s")
        print(f"  skipped: {report.skipped}")


def cmd_score(args: argparse.Namespace) -> None:
    questions = load_questions(args.key_file)
    ollama = make_ollama(load_settings())
    graph = KnowledgeGraph(Repository(db_for(args.out, args.mode), ollama), ollama)
    rows = []
    for question in questions:
        started = time.time()
        result = graph.ask(question.team, question.text)
        verdict = grade(question, result)
        rows.append(
            {
                "number": question.number,
                "team": question.team,
                "kind": question.kind,
                "question": question.text,
                "answer": result["answer"],
                "citations": [f"{c['doc_id']}#{c['section_id']}" for c in result["citations"]],
                "seconds": round(time.time() - started, 1),
                **verdict,
            }
        )
        flag = "PASS" if verdict["correct"] else "FAIL"
        print(f"Q{question.number:>2} {flag} {rows[-1]['citations']} {verdict['note']}", flush=True)
    answerable = [r for r in rows if r["kind"] == "answer"]
    refusals = [r for r in rows if r["kind"] == "abstain"]
    summary = {
        "mode": args.mode,
        "answers_correct": sum(r["correct"] for r in answerable),
        "answers_total": len(answerable),
        "answer_text_ok": sum(r["answer_ok"] for r in answerable),
        "citation_ok": sum(r["citation_ok"] for r in answerable),
        "abstentions_correct": sum(r["correct"] for r in refusals),
        "abstentions_total": len(refusals),
    }
    print(json.dumps(summary))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / f"score-{args.mode}.json").write_text(
        json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8"
    )


def _chapter_number(prefix: str) -> str:
    return prefix.split("-")[0] + "-"


def _group_hit(results: list[dict], group: list[tuple[str, str]], mode: str) -> bool:
    for result in results:
        for doc_id, prefix in group:
            wanted = (doc_id, _chapter_number(prefix) if mode == "chapter" and prefix[0].isdigit() else prefix)
            if citation_matches(result, wanted):
                return True
    return False


def cmd_compare(args: argparse.Namespace) -> None:
    questions = [q for q in load_questions(args.key_file) if q.number in HIT_RANGE]
    ollama = make_ollama(load_settings())
    summary: dict[str, dict] = {}
    detail: dict[str, list] = {}
    for mode in CHUNK_MODES:
        repo = Repository(db_for(args.out, mode), ollama)
        hits = top1 = 0
        rows = []
        for question in questions:
            results = repo.search(question.team, question.text, 5)
            groups = RULES[question.number][1]
            hit = all(_group_hit(results, group, mode) for group in groups)
            exact = bool(results) and all(
                any(citation_matches(results[0], alt) for alt in group) for group in groups[:1]
            )
            hits += hit
            top1 += exact
            rows.append(
                {
                    "number": question.number,
                    "hit_at_5": hit,
                    "top1_exact_section": exact,
                    "top5": [f"{r['doc_id']}#{r['section_id']}" for r in results],
                }
            )
        summary[mode] = {"hit_at_5": hits, "top1_exact_section": top1, "questions": len(questions)}
        detail[mode] = rows
        print(mode, summary[mode], flush=True)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "compare.json").write_text(json.dumps({"summary": summary, "detail": detail}, indent=2), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m eval.run")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("index", "score", "compare"):
        p = sub.add_parser(name)
        p.add_argument("--out", type=Path, default=Path("var/eval"))
        if name == "index":
            p.add_argument("--docs", type=Path, default=Path("sample_docs"))
        else:
            p.add_argument("--key-file")
        if name == "score":
            p.add_argument("--mode", choices=CHUNK_MODES, default="subsection")
    args = parser.parse_args(argv)
    {"index": cmd_index, "score": cmd_score, "compare": cmd_compare}[args.command](args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
