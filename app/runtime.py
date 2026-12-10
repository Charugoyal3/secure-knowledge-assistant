"""Wiring: settings from the environment, index build and the shared services."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from app.audit import AuditLog
from app.auth import KeyStore
from app.graph import KnowledgeGraph, Reasoner
from app.ingest import CHUNK_MODES, Embedder, IndexReport, build_index
from app.ollama import OllamaClient
from app.retrieval import Repository


@dataclass(frozen=True)
class Settings:
    docs_dir: Path
    var_dir: Path
    chunk_mode: str
    ollama_url: str
    embed_model: str
    chat_model: str
    audit_secret: str
    build_on_start: bool

    @property
    def db_path(self) -> Path:
        return self.var_dir / "index.sqlite3"

    @property
    def keys_path(self) -> Path:
        return self.var_dir / "keys.json"

    @property
    def audit_path(self) -> Path:
        return self.var_dir / "audit.jsonl"


@dataclass
class Runtime:
    repository: Repository
    keystore: KeyStore
    audit: AuditLog
    graph: KnowledgeGraph


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    mode = env.get("SKA_CHUNK_MODE", "subsection")
    if mode not in CHUNK_MODES:
        raise ValueError(f"SKA_CHUNK_MODE must be one of {CHUNK_MODES}")
    return Settings(
        docs_dir=Path(env.get("SKA_DOCS_DIR", "demo_docs")),
        var_dir=Path(env.get("SKA_VAR_DIR", "var")),
        chunk_mode=mode,
        ollama_url=env.get("SKA_OLLAMA_URL", "http://127.0.0.1:11434"),
        embed_model=env.get("SKA_EMBED_MODEL", "all-minilm"),
        chat_model=env.get("SKA_CHAT_MODEL", "qwen2.5:3b"),
        audit_secret=env.get("SKA_AUDIT_SECRET", ""),
        build_on_start=env.get("SKA_BUILD_ON_START", "1") == "1",
    )


def make_ollama(settings: Settings) -> OllamaClient:
    return OllamaClient(settings.ollama_url, settings.embed_model, settings.chat_model)


def rebuild_index(settings: Settings, embedder: Embedder | None = None) -> IndexReport:
    return build_index(
        settings.docs_dir, settings.db_path, embedder or make_ollama(settings), settings.chunk_mode
    )


def build_runtime(
    settings: Settings,
    embedder: Embedder | None = None,
    reasoner: Reasoner | None = None,
) -> Runtime:
    ollama = None
    if embedder is None or reasoner is None:
        ollama = make_ollama(settings)
    repository = Repository(settings.db_path, embedder or ollama)
    return Runtime(
        repository=repository,
        keystore=KeyStore(settings.keys_path),
        audit=AuditLog(settings.audit_path, settings.audit_secret),
        graph=KnowledgeGraph(repository, reasoner or ollama),
    )
