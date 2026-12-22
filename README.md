# Ticket generator

Voluminous .docx specifications in, Jira-ready Epics and User Stories out.
Monorepo, MVP shape: one synchronous route, start and receive the result.

```
POST /generate   (multipart, field: spec, .docx only)
  -> sections (docling-serve conversion, stable section ids)
  -> planner: ModulePlanList (partition-checked in code)
  -> module_writer fan-out: one run per module (traceability-checked)
  -> consolidator: TicketDraft (tool calls, full-TOC traceability check)
  -> JSON response: consolidated draft + sections + warnings
```

The writer and consolidator accumulate their drafts through sequential
`start_epic`, `add_story`, and `add_ambiguity` tool calls instead of one large
JSON answer. `WRITER_REQUEST_LIMIT` caps model requests per module (default
100); `CONSOLIDATOR_REQUEST_LIMIT` caps consolidation requests (default 200).

No database, no polling, no status endpoint. See AGENTS.md for the working
rules and TODO.md for the roadmap (persistence, RAG, clarification loop,
durable runs, export, frontend).

## Stack

Python 3.12, FastAPI, Pydantic AI + pydantic-ai-harness (pinned in
`uv.lock`), docling-serve v1.41.0 via HTTP, models behind LiteLLM aliases.
The default generation alias is `mistral-5-nano`; provider routing lives in
`litellm/config.yaml`.

## Development

```
uv sync --all-groups --frozen
uv run pytest -q      # deterministic tests, no LLM, no services
uv run pyright        # strict, zero errors

docker compose up -d  # docling-serve + api + web (+ pgvector db, unused yet)
docker compose --profile dev up -d   # + local LiteLLM gateway
```

Then open the Streamlit frontend at http://localhost:8501:

- **Generate** tab: upload a .docx, run the pipeline, see the Epics,
  stories, acceptance criteria and ambiguities.
- **Saved runs** tab: browse every past run from `./runs` (bind-mounted
  read-only) — results are audited from disk, never regenerated.

All host ports are bound to 127.0.0.1: the unauthenticated API sits behind
your reverse proxy or SSH tunnel, not on the network.

The gateway profile needs `MISTRAL_API_KEY` in `.env` (gitignored) and
working credentials on the host; the production deployment points
`LITELLM_BASE_URL` at the existing gateway instead.
