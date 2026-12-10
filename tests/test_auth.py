from __future__ import annotations

import pytest

from app.auth import KeyStore


def test_keystore_stores_digests_and_revokes_live(tmp_path):
    store = KeyStore(tmp_path / "keys.json")
    key_id, raw = store.issue("hr")
    assert store.team_for(raw) == "hr"
    assert raw not in (tmp_path / "keys.json").read_text(encoding="utf-8")
    assert store.team_for("wrong") is None and store.team_for(None) is None and store.team_for("") is None
    # A second KeyStore on the same file sees the revocation straight away.
    assert KeyStore(tmp_path / "keys.json").revoke(key_id=key_id) is True
    assert store.team_for(raw) is None
    with pytest.raises(ValueError):
        store.issue("admin")
