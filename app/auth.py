"""API keys: only SHA-256 digests are stored; the team is looked up from the key."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path

KEY_TEAMS = ("general", "hr", "finance")


def digest(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


class KeyStore:
    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8")).get("keys", [])
        except FileNotFoundError:
            return []

    def _write(self, keys: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"keys": keys}, indent=2), encoding="utf-8")
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)

    def issue(self, team: str) -> tuple[str, str]:
        """Create a key for a team. Returns (key_id, raw_key); the raw key is never stored."""
        if team not in KEY_TEAMS:
            raise ValueError(f"team must be one of {KEY_TEAMS}")
        raw_key = "ska_" + secrets.token_urlsafe(32)
        key_id = digest(raw_key)[:12]
        entry = {
            "id": key_id,
            "digest": digest(raw_key),
            "team": team,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "revoked": False,
        }
        with self._lock:
            self._write([*self._read(), entry])
        return key_id, raw_key

    def revoke(self, key_id: str | None = None, raw_key: str | None = None) -> bool:
        target = key_id or (digest(raw_key)[:12] if raw_key else None)
        with self._lock:
            keys = self._read()
            hit = False
            for entry in keys:
                if entry["id"] == target and not entry["revoked"]:
                    entry["revoked"] = True
                    hit = True
            if hit:
                self._write(keys)
        return hit

    def team_for(self, raw_key: str | None) -> str | None:
        """Return the team for a valid, unrevoked key, else None. The file is read on every call
        so revocation takes effect immediately."""
        if not raw_key:
            return None
        candidate = digest(raw_key)
        team = None
        for entry in self._read():
            if hmac.compare_digest(entry["digest"], candidate) and not entry["revoked"]:
                team = entry["team"]
        return team

    def list(self) -> list[dict]:
        return [
            {k: e[k] for k in ("id", "team", "created", "revoked")} for e in self._read()
        ]
