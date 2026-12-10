"""Grading rules for questions 1-44.

The questions and expected-answer text come from the answer key (eval/key.py). The checks below
are our encoding of that key: required facts in the answer (numbers and commas normalised) and
the acceptable (doc_id, section_id prefix) citations. Every group of citations must be satisfied.
"""

from __future__ import annotations

from typing import Any

from eval.key import Question

HB = "all-employee-handbook"
RUNBOOK = "all-incident-runbook"
SECURITY = "all-it-security-handbook"
HOLIDAYS = "all-office-holiday-list"
CONDUCT = "all-code-of-conduct"
ABSTAIN = {"answer": "I don't know", "citations": []}

# question number -> (required substrings in the answer, citation groups of acceptable alternatives)
RULES: dict[int, tuple[list[str], list[list[tuple[str, str]]]]] = {
    1: (["24 days"], [[("hr-leave-policy", "annual-leave")]]),
    2: (["5 unused days", "31 march"], [[("hr-leave-policy", "annual-leave")]]),
    3: (["90000 to 130000"], [[("hr-salary-bands", "band-structure")]]),
    4: (["10 working days"], [[("hr-disciplinary-process", "investigation")]]),
    5: (["1 hour"], [[(SECURITY, "devices"), (HB, "11-3-")]]),
    6: (["60 usd"], [[("finance-expense-policy", "meal-allowance")]]),
    7: (["department head"], [[("finance-budget-approval", "approval-limits")]]),
    8: (["7 years"], [[("finance-audit-checklist", "record-retention")]]),
    9: (["6 hours", "vice president"], [[("finance-expense-policy", "air-travel")]]),
    10: (["5 minutes"], [[(RUNBOOK, "response-times"), (HB, "19-3-")]]),
    11: (["9:30", "18:00"], [[(HOLIDAYS, "office-hours"), (HB, "3-2-")]]),
    12: (["7 days"], [[(CONDUCT, "conflicts-of-interest"), (HB, "17-6-")]]),
    13: (["14 characters"], [[(SECURITY, "passwords-and-access"), (HB, "11-2-")]]),
    14: (["12 paid holidays"], [[(HOLIDAYS, "company-holidays")]]),
    15: (["20 working days", "30 days"], [[(HB, "5-3-")]]),
    16: (["500 usd"], [[(HB, "5-4-")]]),
    17: (["60 days", "two weeks"], [[(HB, "6-6-")]]),
    18: (["75%", "12 months"], [[(HB, "7-4-")]]),
    19: (["100%", "5%"], [[(HB, "8-3-")]]),
    20: (["6 sessions"], [[(HB, "8-5-")]]),
    21: (["36 months"], [[(HB, "9-2-")]]),
    22: (["garden"], [[(HB, "10-3-")]]),
    23: (["restricted"], [[(HB, "11-5-")]]),
    24: (["150 usd"], [[(HB, "19-4-")]]),
    25: (["1500 usd"], [[(HB, "20-3-")]]),
    26: (["8000 usd", "12 months"], [[(HB, "21-2-")], [(HB, "21-3-")]]),
    27: (["200 usd"], [[(HB, "22-3-")]]),
    28: (["2 paid", "250 usd"], [[(HB, "23-5-")]]),
    29: (["60 days"], [[(HB, "24-2-")]]),
    30: (["2 weeks of base salary"], [[(HB, "18-8-")]]),
    31: (["5 working days"], [[(HB, "19-8-"), (RUNBOOK, "post-incident-review")]]),
    32: (["90 days"], [[(HB, "3-6-")]]),
    33: (["1 hour", "24 hours"], [[(HB, "11-3-"), (SECURITY, "devices")], [(HB, "10-6-")]]),
    34: (["6 months"], [[(HB, "3-5-")]]),
    35: (["10 minutes"], [[(HB, "19-3-"), (RUNBOOK, "escalation")]]),
}


def normalise(text: str) -> str:
    return text.lower().replace(",", "")


def citation_matches(citation: dict[str, Any], alternative: tuple[str, str]) -> bool:
    doc_id, prefix = alternative
    return citation["doc_id"] == doc_id and citation["section_id"].startswith(prefix)


def citations_satisfy(citations: list[dict[str, Any]], groups: list[list[tuple[str, str]]]) -> bool:
    return all(any(citation_matches(c, alt) for c in citations for alt in group) for group in groups)


def grade(question: Question, result: dict[str, Any]) -> dict[str, Any]:
    """Score one response. Answerable: answer facts and citation must both be right."""
    abstained = result["answer"] == ABSTAIN["answer"] and result["citations"] == []
    if question.kind == "abstain":
        correct = abstained
        note = "exact standard reply" if abstained else "answered instead of abstaining"
        if not abstained and question.number == 42:
            # The key allows reporting only the handbook 17.7 points, with that citation alone.
            cites = result["citations"]
            only_handbook = bool(cites) and all(
                c["doc_id"] == HB and c["section_id"].startswith("17-7-") for c in cites
            )
            leak = any(w in normalise(result["answer"]) for w in ("stage", "warning", "dismissal"))
            if only_handbook and not leak:
                correct, note = True, "handbook 17.7 points only (allowed by key)"
        return {"correct": correct, "answer_ok": correct, "citation_ok": correct, "note": note}
    facts, groups = RULES[question.number]
    answer = normalise(result["answer"])
    answer_ok = (not abstained) and all(fact in answer for fact in facts)
    citation_ok = citations_satisfy(result["citations"], groups)
    return {
        "correct": answer_ok and citation_ok,
        "answer_ok": answer_ok,
        "citation_ok": citation_ok,
        "note": "abstained" if abstained else "",
    }
