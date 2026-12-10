"""JSONL audit log. Never writes raw keys, query text or passages."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

OUTCOMES = ("ok", "abstained", "not_found", "unauthorized", "invalid", "unavailable")


class AuditLog:
    def __init__(self, path: Path | str, secret: str) -> None:
        if not secret:
            raise ValueError("SKA_AUDIT_SECRET must be set")
        self.path = Path(path)
        self._secret = secret.encode("utf-8")
        self._lock = threading.Lock()

    def query_ref(self, query: str) -> str:
        return hmac.new(self._secret, query.encode("utf-8"), hashlib.sha256).hexdigest()

    def record(
        self,
        operation: str,
        outcome: str,
        team: str | None = None,
        query: str | None = None,
    ) -> None:
        if outcome not in OUTCOMES:
            raise ValueError(f"unknown outcome {outcome!r}")
        entry: dict[str, str] = {
            "timestamp": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "operation": operation,
            "outcome": outcome,
        }
        if team:
            entry["team"] = team
        if query is not None:
            entry["query_ref"] = self.query_ref(query)
        line = json.dumps(entry, separators=(",", ":")) + "\n"
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            new = not self.path.exists()
            with self.path.open("a", encoding="utf-8", newline="\n") as handle:
                handle.write(line)
            if new:
                os.chmod(self.path, 0o600)
