"""CLI: python -m app.keys issue --team hr | revoke --id ID | list"""

from __future__ import annotations

import argparse
import os
import sys

from app.auth import KEY_TEAMS, KeyStore


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.keys")
    parser.add_argument("--store", default=os.environ.get("SKA_KEYS_PATH", "var/keys.json"))
    sub = parser.add_subparsers(dest="command", required=True)
    issue = sub.add_parser("issue", help="issue a key and print it to stdout once")
    issue.add_argument("--team", required=True, choices=KEY_TEAMS)
    revoke = sub.add_parser("revoke", help="revoke a key by id or by key file")
    revoke.add_argument("--id")
    revoke.add_argument("--key-file")
    sub.add_parser("list", help="list key ids (never the keys)")
    args = parser.parse_args(argv)
    store = KeyStore(args.store)

    if args.command == "issue":
        _, raw_key = store.issue(args.team)
        print(raw_key)
        return 0
    if args.command == "revoke":
        raw_key = None
        if args.key_file:
            with open(args.key_file, encoding="utf-8") as handle:
                raw_key = handle.read().strip()
        if not (args.id or raw_key):
            parser.error("revoke needs --id or --key-file")
        if store.revoke(key_id=args.id, raw_key=raw_key):
            print("revoked")
            return 0
        print("no matching active key", file=sys.stderr)
        return 1
    for entry in store.list():
        print(f"{entry['id']} {entry['team']} revoked={entry['revoked']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
