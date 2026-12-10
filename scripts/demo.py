"""Demo client: python -m scripts.demo {ask,sources,tools} [--key-file var/general.key]"""

from __future__ import annotations

import argparse
import json
import os
import sys

import httpx

BASE_URL = os.environ.get("SKA_BASE_URL", "http://127.0.0.1:8000")
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


def read_key(args: argparse.Namespace) -> str:
    path = args.key or os.environ.get("SKA_CLIENT_KEY_FILE", "var/general.key")
    with open(path, encoding="utf-8") as handle:
        return handle.read().strip()


def mcp_call(client: httpx.Client, key: str, method: str, params: dict | None = None) -> dict:
    response = client.post(
        f"{BASE_URL}/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={**MCP_HEADERS, "Authorization": f"Bearer {key}"},
    )
    response.raise_for_status()
    return response.json()["result"]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m scripts.demo")
    parser.add_argument("command", choices=["ask", "sources", "tools"])
    parser.add_argument("question", nargs="?")
    parser.add_argument("--key", help="path to a key file (default var/general.key)")
    args = parser.parse_args(argv)
    key = read_key(args)
    with httpx.Client(timeout=120.0, trust_env=False) as client:
        if args.command == "ask":
            if not args.question:
                parser.error("ask needs a question")
            response = client.post(
                f"{BASE_URL}/ask",
                json={"question": args.question},
                headers={"Authorization": f"Bearer {key}"},
            )
            print(json.dumps(response.json(), indent=2))
        elif args.command == "tools":
            for tool in mcp_call(client, key, "tools/list")["tools"]:
                print(f"{tool['name']}: {tool['description']}")
        else:
            result = mcp_call(client, key, "tools/call", {"name": "list_sources", "arguments": {}})
            for source in result["structuredContent"]["sources"]:
                print(f"{source['doc_id']}  {source['title']}  v{source['version']}  ({source['team']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
