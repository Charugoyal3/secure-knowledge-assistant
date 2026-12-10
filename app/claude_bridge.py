"""stdio-to-HTTP bridge so Claude Desktop can use the HTTP MCP endpoint.

Reads newline-delimited JSON-RPC from stdin, POSTs each message to the MCP URL with the API key
read from a key file (re-read per message, so rotation and revocation apply immediately) and
writes responses to stdout. Nothing else is ever written to stdout.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, TextIO

import httpx

DEFAULT_URL = "http://127.0.0.1:8000/mcp"


def _error(message_id: Any, text: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": message_id, "error": {"code": -32000, "message": text}}


def _parse_body(response: httpx.Response) -> list[dict[str, Any]]:
    if "text/event-stream" in response.headers.get("content-type", ""):
        events = [
            line[5:].strip() for line in response.text.splitlines() if line.startswith("data:")
        ]
        return [json.loads(event) for event in events if event]
    return [response.json()] if response.content else []


def forward(client: httpx.Client, url: str, key_file: str, message: dict[str, Any]) -> list[dict[str, Any]]:
    """Forward one JSON-RPC message; return the messages to write back."""
    message_id = message.get("id")
    try:
        with open(key_file, encoding="utf-8") as handle:
            key = handle.read().strip()
    except OSError:
        return [_error(message_id, "Key file could not be read")] if message_id is not None else []
    try:
        response = client.post(
            url,
            json=message,
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json, text/event-stream",
            },
        )
    except httpx.HTTPError:
        return [_error(message_id, "Knowledge service is unreachable")] if message_id is not None else []
    if response.status_code == 401:
        return [_error(message_id, "Unauthorized")] if message_id is not None else []
    if response.status_code >= 400:
        return [_error(message_id, f"Service error {response.status_code}")] if message_id is not None else []
    try:
        return _parse_body(response)
    except ValueError:
        return [_error(message_id, "Malformed response")] if message_id is not None else []


def run(url: str, key_file: str, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
    with httpx.Client(timeout=120.0, trust_env=False) as client:
        for line in stdin:
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            for reply in forward(client, url, key_file, message):
                stdout.write(json.dumps(reply, separators=(",", ":")) + "\n")
                stdout.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.claude_bridge")
    parser.add_argument("--url", default=os.environ.get("SKA_MCP_URL", DEFAULT_URL))
    parser.add_argument("--key-file", default=os.environ.get("SKA_CLIENT_KEY_FILE"))
    args = parser.parse_args(argv)
    if not args.key_file:
        parser.error("--key-file or SKA_CLIENT_KEY_FILE is required")
    run(args.url, args.key_file)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
