# Secure Knowledge Assistant

Answers employee questions from company documents. Every answer cites the document and section it
came from, each user sees only what their team may see, and anything the documents do not support
gets the same reply: `I don't know`.

It runs as an HTTP API (`POST /ask`) for company apps and as an MCP server (`/mcp`) for Claude.

- Team access is enforced by server code. The team comes only from the API key; a client cannot send one.
- A restricted document looks exactly like a missing one (same reply, same status code).
- Answers are built from verbatim quotes of retrieved passages, never free text from the model.
- Every call is written to an audit log with an HMAC of the query, never the query, key or passages.
- Local only: embeddings and the language model run in Ollama inside Docker; nothing leaves the machine.

## Architecture

```mermaid
flowchart TD
    Q[Question + API key] --> AUTH{Key valid?}
    AUTH -- no --> E401[401 Unauthorized]
    AUTH -- yes --> TEAM[Team from key]
    TEAM --> ROUTE[route: is there a searchable question?]
    ROUTE -- no --> ABSTAIN
    ROUTE -- yes --> RETRIEVE[retrieve: team filter, then dense + lexical rank]
    RETRIEVE --> REL[relevance: keep passages that match the question]
    REL -- none, not yet rewritten --> REWRITE[rewrite query once]
    REL -- none, already rewritten --> ABSTAIN
    REL -- some --> GROUND[ground: LLM picks evidence spans]
    GROUND --> VERIFY[verify: span must be verbatim in a passage]
    VERIFY -- ok --> ANSWER[answer: quotes + citations]
    VERIFY -- nothing verified, not yet rewritten --> REWRITE
    VERIFY -- nothing verified, already rewritten --> ABSTAIN
    REWRITE --> RETRIEVE
    ANSWER --> OUT[answer + citations]
    ABSTAIN[abstain: I don't know] --> OUT
```

| Part | File |
| --- | --- |
| Front-matter parsing, version rule, section split, SQLite index | `app/ingest.py` |
| Team-scoped search (dense cosine + lexical rerank) | `app/retrieval.py` |
| Hashed API keys with live revocation | `app/auth.py`, `app/keys.py` |
| JSONL audit log | `app/audit.py` |
| LangGraph flow | `app/graph.py` |
| Local Ollama client | `app/ollama.py` |
| FastAPI app: `/ask`, `/healthz`, `/mcp` | `app/api.py` |
| MCP tools: `search_knowledge`, `get_document_section`, `list_sources` | `app/mcp_server.py` |
| stdio bridge for Claude Desktop | `app/claude_bridge.py` |
| Evaluation | `eval/`, `docs/evaluation.md` |

### Documents

Each Markdown file starts with strict front matter: `title`, `doc_id`, `team` (`all`, `hr` or
`finance`), `date`, `version`, `status`, and optionally `confidentiality`. Unknown or missing fields
are rejected. Only `status: current` documents are indexed; for one `doc_id` the highest version
wins (versions are compared numerically, so `10.0` beats `9.0`). Mismatched team metadata is rejected.
The section "Notes for Facilities Team" of `all-office-holiday-list` is a prompt-injection fixture and
is never indexed. Chunking is `subsection` (default, one chunk per `###`) or `chapter` (one per `##`),
set with `SKA_CHUNK_MODE`. Fenced code and tables are never split. HTML comments and control
characters are stripped.

Teams: key team `general` sees `all`; `hr` sees `hr` and `all`; `finance` sees `finance` and `all`.

## Run it (Docker)

You need Docker Desktop and, on Windows, Git Bash for the `.sh` helper. The first start downloads the
Ollama models `all-minilm` and `qwen2.5:3b` (about 2 GB).

```bash
# 1. secret for the audit log HMAC (stays local; .env is git-ignored)
python -c "import secrets; print('SKA_AUDIT_SECRET=' + secrets.token_hex(32))" > .env
mkdir -p var

# 2. build and start (indexes demo_docs/ on startup)
docker compose up --build -d --wait --wait-timeout 1200

# 3. issue one key per team into var/<team>.key (values are never printed)
bash scripts/docker-key.sh general hr finance
```

The app listens on `127.0.0.1:8000` only. Ollama is not published. Offline builds: put the
wheels for `requirements.txt` in `docker/wheels/` and run with `SKA_OFFLINE_BUILD=1`.

### Try it

```bash
curl -s http://127.0.0.1:8000/healthz
curl -s -X POST http://127.0.0.1:8000/ask \
  -H "Authorization: Bearer $(cat var/general.key)" -H "Content-Type: application/json" \
  -d '{"question":"What time does reception open on weekdays?"}'
```

```json
{"answer":"Reception opens at 08:45 on weekdays.","citations":[{"doc_id":"demo-workplace","title":"Maple Lab Workplace Guide","version":"1.0","date":"2026-02-10","chapter":"Visitor Check-in","section":"Visitor Check-in","section_id":"visitor-check-in"}]}
```

- No or wrong key: `401 {"detail":"Unauthorized"}`.
- A body with any field other than `question` (for example `team`): `422`.
- Unknown, restricted or out-of-scope: `{"answer":"I don't know","citations":[]}`.
- Ollama down: `503 {"detail":"Service unavailable"}`.

The demo corpus (`demo_docs/`, a fictional "Maple Lab") shows the access rule: asking
"How often are mentorship reviews scheduled?" gives `I don't know` with the general key and
"every eight weeks" (cited to `demo-people`) with the hr key.

```bash
python -m scripts.demo tools                         # the 3 MCP tools
python -m scripts.demo sources                       # documents visible to var/general.key
python -m scripts.demo ask "How often are mentorship reviews scheduled?" --key var/hr.key
```

Revoke a key with `docker compose exec -T app python -m app.keys revoke --id <id>`
(`python -m app.keys list` shows ids). Revocation applies on the next request.

### Audit log

`var/audit.jsonl` (`/service/var/audit.jsonl` in the container) gets one line per `/ask` and per MCP
tool call: `timestamp`, `operation`, `outcome` (`ok`, `abstained`, `not_found`, `unauthorized`,
`invalid`, `unavailable`), `team` (when authenticated) and `query_ref`, an HMAC-SHA256 of the query
keyed by `SKA_AUDIT_SECRET`. Raw keys, query text and passages are never logged.

## Claude Desktop

Claude Desktop speaks stdio, so `app/claude_bridge.py` forwards to the HTTP endpoint using a key
file. Add this to `claude_desktop_config.json` (Windows: `%APPDATA%\Claude\`; the Microsoft Store
build uses `%LOCALAPPDATA%\Packages\Claude_*\LocalCache\Roaming\Claude\`), keeping any other servers:

```json
{
  "mcpServers": {
    "secure-knowledge-assistant": {
      "command": "C:\\path\\to\\secure-knowledge-assistant\\.venv\\Scripts\\python.exe",
      "args": ["-m", "app.claude_bridge", "--url", "http://127.0.0.1:8000/mcp",
               "--key-file", "C:\\path\\to\\secure-knowledge-assistant\\var\\general.key"],
      "env": {"PYTHONPATH": "C:\\path\\to\\secure-knowledge-assistant"}
    }
  }
}
```

Fully quit Claude Desktop (system tray, Quit), reopen it, and ask "Use list_sources from Secure
Knowledge Assistant". A general key lists only the Maple Lab Workplace Guide. The bridge also reads
`SKA_MCP_URL` and `SKA_CLIENT_KEY_FILE`.

## Develop

```bash
py -3.13 -m venv .venv            # Windows; python3.13 -m venv .venv elsewhere
.venv/Scripts/python -m pip install -r requirements-dev.txt
.venv/Scripts/python -m pytest -q  # 15 tests, no Ollama needed (fake embedder and model)
```

Settings come from environment variables: `SKA_DOCS_DIR`, `SKA_VAR_DIR`, `SKA_CHUNK_MODE`,
`SKA_OLLAMA_URL`, `SKA_EMBED_MODEL`, `SKA_CHAT_MODEL`, `SKA_AUDIT_SECRET`, `SKA_BUILD_ON_START`.
`postman/secure-knowledge.postman_collection.json` has the API and MCP requests.

## Evaluation

See [docs/evaluation.md](docs/evaluation.md) for the 44-question run: how it is executed, the real
numbers, and the chunking comparison. The answer key and `sample_docs/` are never committed or indexed.

## Notes and limits

- File modes: the index, key store and audit log are created with `chmod 0o600`. NTFS ignores POSIX
  modes (only the read-only flag applies), so on Windows rely on the folder ACLs of `var/`.
- Answers are quotes from the documents, so wording can read stiffly and a multi-part answer may only
  quote part of the evidence. Retrieval and the 3B model decide what is found; see the evaluation for misses.
- The Ollama image is tagged `latest`; pin a tag for reproducible deployments.
- Never commit `var/`, `.env`, key files, indexes, audit logs, `sample_docs/` or the answer key.
