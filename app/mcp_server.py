"""MCP tools: search_knowledge, get_document_section, list_sources.

The caller's team is read from a context variable that the HTTP layer sets from the API key.
Tools never accept a team argument.
"""

from __future__ import annotations

import contextvars
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings

from app.ollama import UnavailableError
from app.runtime import Runtime

TOOL_NAMES = ("search_knowledge", "get_document_section", "list_sources")
MAX_QUERY_CHARS = 1000
MAX_LIMIT = 10

current_team: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_team", default=None)

_SEARCH_FIELDS = ("doc_id", "title", "version", "date", "chapter", "section", "section_id", "text", "score")
_SECTION_FIELDS = ("doc_id", "title", "version", "date", "chapter", "section", "section_id", "text")


def build_mcp(runtime: Runtime) -> FastMCP:
    mcp = FastMCP(
        "Secure Knowledge Assistant",
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*", "http://[::1]:*"],
        ),
    )
    audit = runtime.audit
    repository = runtime.repository

    def team() -> str:
        value = current_team.get()
        if value is None:
            raise ToolError("Unauthorized")
        return value

    @mcp.tool()
    def search_knowledge(query: str, limit: int = 5) -> dict[str, Any]:
        """Search the knowledge base for passages the caller's team may see."""
        who = team()
        if not query.strip() or len(query) > MAX_QUERY_CHARS:
            audit.record("search_knowledge", "invalid", who, query=None)
            return {"results": []}
        try:
            found = repository.search(who, query, max(1, min(limit, MAX_LIMIT)))
        except UnavailableError as exc:
            audit.record("search_knowledge", "unavailable", who, query)
            raise ToolError("Service unavailable") from exc
        results = [{k: item[k] for k in _SEARCH_FIELDS} for item in found if item["lexical"] > 0 or item["dense"] >= 0.6]
        audit.record("search_knowledge", "ok" if results else "not_found", who, query)
        return {"results": results}

    @mcp.tool()
    def get_document_section(doc_id: str, section_id: str) -> dict[str, Any]:
        """Fetch one section of a document by doc_id and section_id."""
        who = team()
        found = repository.get_section(who, doc_id[:200], section_id[:200])
        audit.record("get_document_section", "ok" if found else "not_found", who, f"{doc_id}/{section_id}")
        return {"section": {k: found[k] for k in _SECTION_FIELDS} if found else None}

    @mcp.tool()
    def list_sources() -> dict[str, Any]:
        """List the documents the caller's team may see."""
        who = team()
        sources = repository.list_sources(who)
        audit.record("list_sources", "ok", who)
        return {"sources": sources}

    mcp.streamable_http_app()  # creates the session manager used by the HTTP route
    return mcp
