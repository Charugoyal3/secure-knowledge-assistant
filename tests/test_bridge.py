from __future__ import annotations

import io
import json

import httpx

from app.claude_bridge import run


def test_bridge_forwards_messages_with_the_key_file(tmp_path, monkeypatch):
    key_file = tmp_path / "general.key"
    key_file.write_text("ska_test_key\n", encoding="utf-8")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        message = json.loads(request.content)
        if "id" not in message:
            return httpx.Response(202)
        if request.headers["authorization"] != "Bearer ska_test_key":
            return httpx.Response(401, json={"detail": "Unauthorized"})
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": message["id"], "result": {"ok": True}})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real_client(transport=transport, **kw))
    lines = [
        {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]
    stdin = io.StringIO("\n".join(json.dumps(m) for m in lines) + "\nnot json\n")
    stdout = io.StringIO()
    run("http://127.0.0.1:8000/mcp", str(key_file), stdin, stdout)
    assert [json.loads(line) for line in stdout.getvalue().splitlines()] == [
        {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
    ]
    assert len(seen) == 2
    key_file.write_text("revoked\n", encoding="utf-8")  # the key file is re-read on every message
    stdout = io.StringIO()
    run("http://127.0.0.1:8000/mcp", str(key_file), io.StringIO(json.dumps(lines[0]) + "\n"), stdout)
    assert json.loads(stdout.getvalue())["error"]["message"] == "Unauthorized"
