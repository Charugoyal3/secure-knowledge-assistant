from __future__ import annotations

import json

from tests.conftest import AUDIT_SECRET, bearer

QUESTION = "How many days of paid annual leave do employees get?"
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def _audit(runtime) -> list[dict]:
    lines = runtime.audit.path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


def _rpc(client, key, method, params=None):
    headers = {**MCP_HEADERS, **(bearer(key) if key else {})}
    return client.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=headers
    )


def test_ask_requires_a_valid_unrevoked_key(client, runtime, keys):
    assert client.get("/healthz").json() == {"status": "ok"}
    for headers in ({}, bearer("nope"), {"Authorization": "Basic abc"}):
        response = client.post("/ask", json={"question": QUESTION}, headers=headers)
        assert response.status_code == 401 and response.json() == {"detail": "Unauthorized"}
    ok = client.post("/ask", json={"question": QUESTION}, headers=bearer(keys["hr"]))
    assert ok.status_code == 200 and "24 days" in ok.json()["answer"] and ok.json()["citations"]
    denied = client.post("/ask", json={"question": QUESTION}, headers=bearer(keys["general"]))
    assert denied.json() == {"answer": "I don't know", "citations": []}
    runtime.keystore.revoke(raw_key=keys["hr"])
    revoked = client.post("/ask", json={"question": QUESTION}, headers=bearer(keys["hr"]))
    assert revoked.status_code == 401 and revoked.json() == {"detail": "Unauthorized"}


def test_ask_rejects_client_supplied_team(client, runtime, keys):
    for body in (
        {"question": QUESTION, "team": "hr"},
        {"question": QUESTION, "extra": 1},
        {"team": "hr"},
        {"question": ""},
    ):
        response = client.post("/ask", json=body, headers=bearer(keys["general"]))
        assert response.status_code == 422
    assert client.post("/ask", content=b"not json", headers=bearer(keys["general"])).status_code == 422
    invalid = [e for e in _audit(runtime) if e["outcome"] == "invalid"]
    assert len(invalid) == 5 and all(e["team"] == "general" and e["operation"] == "ask" for e in invalid)


def test_audit_log_never_holds_keys_or_query_text(client, runtime, keys):
    client.post("/ask", json={"question": QUESTION}, headers=bearer(keys["hr"]))
    client.post("/ask", json={"question": "pets policy secret-phrase"}, headers=bearer(keys["general"]))
    client.post("/ask", json={"question": QUESTION}, headers=bearer("bad-key-value"))
    raw = runtime.audit.path.read_text(encoding="utf-8")
    for secret in (*keys.values(), "bad-key-value", "secret-phrase", "annual leave", "24 days"):
        assert secret not in raw
    entries = _audit(runtime)
    assert [(e["operation"], e["outcome"], e.get("team")) for e in entries] == [
        ("ask", "ok", "hr"),
        ("ask", "abstained", "general"),
        ("ask", "unauthorized", None),
    ]
    assert entries[0]["query_ref"] == runtime.audit.query_ref(QUESTION)
    assert len(entries[0]["query_ref"]) == 64 and AUDIT_SECRET not in raw
    assert all("timestamp" in e for e in entries)


def test_mcp_tools_are_team_scoped_and_audited(client, runtime, keys):
    assert _rpc(client, None, "tools/list").status_code == 401
    assert _rpc(client, "bad", "tools/call", {"name": "list_sources", "arguments": {}}).json() == {
        "detail": "Unauthorized"
    }
    tools = _rpc(client, keys["general"], "tools/list").json()["result"]["tools"]
    assert {t["name"] for t in tools} == {"search_knowledge", "get_document_section", "list_sources"}
    for tool in tools:  # the team can never be an argument
        assert "team" not in tool["inputSchema"]["properties"]

    def call(key, name, arguments):
        return _rpc(client, key, "tools/call", {"name": name, "arguments": arguments}).json()["result"]

    sources = call(keys["general"], "list_sources", {})["structuredContent"]["sources"]
    assert [s["doc_id"] for s in sources] == ["all-handbook", "all-office-holiday-list"]
    found = call(keys["hr"], "get_document_section", {"doc_id": "hr-leave-policy", "section_id": "annual-leave"})
    assert found["structuredContent"]["section"]["version"] == "2.0"
    restricted = call(keys["general"], "get_document_section", {"doc_id": "hr-leave-policy", "section_id": "annual-leave"})
    missing = call(keys["general"], "get_document_section", {"doc_id": "made-up", "section_id": "annual-leave"})
    assert restricted["structuredContent"] == missing["structuredContent"] == {"section": None}
    assert call(keys["general"], "search_knowledge", {"query": "zebra quantum"})["structuredContent"] == {"results": []}
    hits = call(keys["finance"], "search_knowledge", {"query": "meal allowance international travel"})
    assert hits["structuredContent"]["results"][0]["doc_id"] == "finance-expense-policy"
    outcomes = [(e["operation"], e["outcome"]) for e in _audit(runtime)]
    assert ("list_sources", "unauthorized") in outcomes and ("get_document_section", "not_found") in outcomes
    assert ("search_knowledge", "not_found") in outcomes and ("search_knowledge", "ok") in outcomes
    raw = runtime.audit.path.read_text(encoding="utf-8")
    assert "zebra" not in raw and keys["general"] not in raw
