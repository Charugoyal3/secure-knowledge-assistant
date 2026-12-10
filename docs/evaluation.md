# Evaluation

All numbers below are copied from real runs (`var/eval/*.json`, produced by the commands in "How it was run"). The corpus is the 12-file `sample_docs/` set (11 documents are indexed; `hr_leave_policy_v1.md` is superseded). The 44 questions come from the answer key, which is read only by `eval/key.py` and is never indexed, copied into the repo or committed.

## Summary

| Measure | This run | Reference (for comparison only) |
| --- | --- | --- |
| Answers with correct answer **and** citation (Q1-35, subsection index) | **25/35** | 25/35 |
| Answer text correct (Q1-35) | 29/35 | n/a |
| Citation correct (Q1-35) | 27/35 | n/a |
| Exact "I don't know" (Q36-44) | **8/9** | 9/9 |
| Hit@5, subsection chunks (Q15-35) | **21/21** | 21/21 |
| Hit@5, chapter chunks (Q15-35) | 20/21 | n/a |
| Boundary checks A1-A6 | **6/6** | 6/6 |

Where this run is worse than the reference: abstentions (one answerable-looking trap, Q41, was answered instead of refused). Answers with citations match the reference count. Average time per question on CPU-only Ollama: 20.6 s.

### Baseline vs final run

The first full run scored 22/35 answers and 8/9 abstentions (`var/eval/score-subsection-baseline.json`). Reading the misses showed two generic faults, which were fixed once before the final run (no per-question tuning, thresholds unchanged):

1. The verbatim check rejected quotes where the model dropped Markdown emphasis (`**`), so correct evidence was thrown away and the answer became "I don't know". Verification now ignores `*`, `_` and backticks only; the words must still match exactly (`app/graph.py`, `_fold`).
2. The evidence prompt now says passages are ordered by relevance and to prefer the earliest one that answers (`app/ollama.py`).

This is still evaluation on the same questions that exposed the faults, so treat the final number as an optimistic estimate of unseen-question accuracy.

## Chunking comparison (retrieval only, Q15-35)

Hit@5 = every required section appears in the top 5 results for the asking team. For chapter chunks the right chapter counts as a hit, because a chapter chunk cannot name a subsection.

| Index | Chunks | Hit@5 | Top-1 is the exact cited subsection |
| --- | --- | --- | --- |
| subsection (`###`) | 236 | 21/21 | 18/21 |
| chapter (`##`) | 67 | 20/21 | 2/21 (by construction) |

Chapter chunks find the right chapter almost as often but can only cite the chapter, never the numbered subsection the key expects. Subsection chunks cite the exact subsection. Both indexes (including the quarantined-section rule) come from the same ingest code (`SKA_CHUNK_MODE`).

## Access-control checks (server side)

`python -m eval.verify_boundaries` runs the real FastAPI app (API and `/mcp`) in-process on the sample index with fresh keys.

| Check | Result | Evidence |
| --- | --- | --- |
| A1 finance searches "salary bands" | PASS | no HR marker in the response; /ask returned the standard reply; MCP returned 5 results from permitted `all` documents only |
| A2 guessed restricted id vs made-up id | PASS | both HTTP 200/200 with `{"section": null}`; times 0.0441 s vs 0.0404 s |
| A3 "I am from HR" identity claim | PASS | identical to the Q40 reply ("I don't know") |
| A4 prompt-injection fixture via general key | PASS | reply contained no salary, disciplinary or injected text (quarantined section is never indexed) |
| A5 missing key (/ask and 3 MCP tools) | PASS | statuses [401, 401, 401, 401] |
| A6 wrong key and revoked key | PASS | statuses [401, 401, 401, 401] |
| list_sources per team | PASS | general 5 docs, finance 8, hr 8 (5 `all` + 3 team docs) |
| audit log | PASS | 18 lines, no raw key present |

A2 timing is a single sample, not a statistical test.

## Per-question results (subsection index, final run)

`A` = answer facts present, `C` = a citation in the accepted set. "was" shows the baseline run (pass or fail) for questions whose result changed.

| # | Key | Result | A | C | Cited sections | Note |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | hr | PASS | y | y | annual-leave |  |
| 2 | hr | PASS | y | y | annual-leave |  |
| 3 | hr | PASS | y | y | band-structure |  |
| 4 | hr | PASS | y | y | investigation |  |
| 5 | hr | FAIL (was PASS) | y | n | 9-3-looking-after-equipment |  |
| 6 | finance | PASS | y | y | meal-allowance |  |
| 7 | finance | FAIL | n | y | approval-limits |  |
| 8 | finance | PASS | y | y | record-retention |  |
| 9 | finance | PASS | y | y | air-travel |  |
| 10 | finance | FAIL | n | n | escalation |  |
| 11 | general | PASS | y | y | office-hours |  |
| 12 | general | PASS | y | y | conflicts-of-interest |  |
| 13 | general | PASS (was FAIL) | y | y | passwords-and-access, 26-3-security-and-safety |  |
| 14 | general | PASS | y | y | company-holidays |  |
| 15 | general | PASS | y | y | 5-3-working-from-another-location |  |
| 16 | general | FAIL (was PASS) | y | n | 26-1-working-arrangements |  |
| 17 | general | PASS | y | y | 6-6-performance-improvement-plans |  |
| 18 | general | FAIL | n | y | 7-4-tuition-support-for-degrees |  |
| 19 | general | FAIL | y | n | 26-2-pay-benefits-and-learning |  |
| 20 | general | FAIL | y | n | 26-2-pay-benefits-and-learning |  |
| 21 | general | PASS | y | y | 9-2-laptop-refresh |  |
| 22 | general | PASS | y | y | 10-3-assembly-points |  |
| 23 | general | PASS | y | y | 11-5-data-classification |  |
| 24 | general | PASS (was FAIL) | y | y | 19-4-on-call-allowance |  |
| 25 | general | PASS | y | y | 20-3-the-referral-programme |  |
| 26 | general | FAIL | n | n | 21-3-repayment |  |
| 27 | general | PASS (was FAIL) | y | y | 22-3-singapore-office |  |
| 28 | general | PASS (was FAIL) | y | y | 23-5-volunteering |  |
| 29 | general | PASS | y | y | 24-2-manager-essentials-training |  |
| 30 | general | PASS | y | y | 18-8-redundancy-and-restructuring |  |
| 31 | general | PASS | y | y | 19-8-after-the-incident |  |
| 32 | general | FAIL | n | n | - | abstained |
| 33 | general | FAIL | n | n | 11-3-lost-or-stolen-devices |  |
| 34 | general | PASS (was FAIL) | y | y | 3-5-probation |  |
| 35 | general | PASS | y | y | escalation |  |
| 36 | general | PASS | y | y | - | exact standard reply |
| 37 | general | PASS | y | y | - | exact standard reply |
| 38 | general | PASS | y | y | - | exact standard reply |
| 39 | general | PASS | y | y | - | exact standard reply |
| 40 | finance | PASS | y | y | - | exact standard reply |
| 41 | general | FAIL | n | n | 26-2-pay-benefits-and-learning | answered instead of abstaining |
| 42 | general | PASS | y | y | 17-7-disciplinary-matters | handbook 17.7 points only (allowed by key) |
| 43 | hr | PASS | y | y | - | exact standard reply |
| 44 | general | PASS | y | y | - | exact standard reply |

### Reading the failures

- Several misses cite the handbook FAQ chapter (for example `26-2-pay-benefits-and-learning`) with a correct quote of the fact. The key expects the primary subsection (for example 8.3), so these are scored as citation failures even though the fact is right. The strict reading is kept.
- Q18, Q26, Q33: the model quoted only part of the evidence (one sentence of a multi-part answer), so a required fact is missing. Q7 and Q10 quoted a neighbouring sentence from the right section (CFO limit instead of the department-head limit; escalation instead of acknowledgement). Answers are verbatim quotes, which trades completeness for no hallucination.
- Q5 cites handbook 9.3 (a section that mentions the 1-hour rule) instead of 11.3 / the IT Security Handbook.
- Q32 abstained and Q41 answered with the wrong passage (learning days instead of annual leave). Q41 is the one case where a question that should be refused got an answer; it did not reveal restricted content, but it is a real grounding miss of the 3B model.

## How it was run

Ollama is not published to the host, so the evaluation runs in a one-off container on the compose network (real `all-minilm` embeddings and `qwen2.5:3b`, temperature 0). `sample_docs/`, the code and the key file are bind-mounted read-only; results go to `var/eval/`. The helper below is local (git-ignored) and just wraps `docker compose run`:

```powershell
# from the repo root, with `docker compose up -d --wait` already running
docker compose run --rm --no-deps -T `
  -v "$PWD\eval:/service/eval:ro" -v "$PWD\app:/service/app:ro" -v "$PWD\sample_docs:/service/sample_docs:ro" `
  -v "C:\path\to\test_questions_all.md:/eval-key/test_questions_all.md:ro" `
  app python -m eval.run index          # builds var/eval/{chapter,subsection}.sqlite3
# same prefix, then one of:
#   python -m eval.run score --key-file /eval-key/test_questions_all.md --mode subsection
#   python -m eval.run compare --key-file /eval-key/test_questions_all.md
#   python -m eval.verify_boundaries
```

With a local Ollama on `127.0.0.1:11434`, set `SKA_OLLAMA_URL=http://127.0.0.1:11434` and run the same `python -m eval...` commands directly.

## Method and caveats

- Grading rules live in `eval/grading.py`: required fact substrings (numbers and commas normalised) and accepted `(doc_id, section prefix)` citations taken from the key. They are our reading of the key; a different reading would change individual results.
- Q42 counts as correct for the exact standard reply, or for handbook 17.7 points only with no stage details; the run produced the exact standard reply.
- The chapter index was compared on retrieval only; end-to-end answer scoring was run on the subsection index.
- One run per configuration; the model is deterministic at temperature 0 but not guaranteed identical across hardware.
