from __future__ import annotations


def test_search_is_scoped_by_team(runtime):
    repo = runtime.repository
    teams = {
        team: {r["doc_id"] for r in repo.search(team, "annual leave meal allowance holidays office hours", 20)}
        for team in ("general", "hr", "finance")
    }
    assert teams["general"] <= {"all-handbook", "all-office-holiday-list"}
    assert "hr-leave-policy" in teams["hr"] and "finance-expense-policy" not in teams["hr"]
    assert "finance-expense-policy" in teams["finance"] and "hr-leave-policy" not in teams["finance"]
    assert repo.search("unknown-team", "annual leave", 5) == []
    assert [s["doc_id"] for s in repo.list_sources("general")] == ["all-handbook", "all-office-holiday-list"]
    leave = [s for s in repo.list_sources("hr") if s["doc_id"] == "hr-leave-policy"]
    assert [s["version"] for s in leave] == ["2.0"]


def test_restricted_and_missing_look_identical(runtime):
    repo = runtime.repository
    restricted = repo.get_section("general", "hr-leave-policy", "annual-leave")
    missing = repo.get_section("general", "no-such-doc", "annual-leave")
    assert restricted is None and missing is None
    assert repo.get_section("hr", "hr-leave-policy", "annual-leave")["text"].startswith("Full-time")
    assert repo.search("general", "paid annual leave days", 5) == [] or all(
        r["doc_id"].startswith("all-") for r in repo.search("general", "paid annual leave days", 5)
    )
