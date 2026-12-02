# Ticket generator

Voluminous .docx specifications in, Jira-ready Epics and User Stories out.
Monorepo, MVP shape: one synchronous route, start and receive the result.

```
POST /generate   (multipart, field: spec, .docx only)
  -> sections (docling-serve conversion, stable section ids)
  -> planner: ModulePlanList (partition-checked in code)
  -> module_writer fan-out: one run per module (traceability-checked)
  -> consolidator: TicketDraft (final traceability check)
  -> JSON response: consolidated draft + sections + warnings
```

No database, no polling, no status endpoint. See AGENTS.md for the working
rules and TODO.md for the roadmap (persistence, RAG, clarification loop,
durable runs, export, frontend).

## Stack

Python 3.12, FastAPI, Pydantic AI + pydantic-ai-harness (pinned in
`uv.lock`), docling-serve v1.41.0 via HTTP, models behind LiteLLM aliases
(`sonnet`, `haiku`, `titan-embed`) — model IDs live in `litellm/config.yaml`,
never in code.

## Development

```
uv sync --frozen
uv run pytest -q      # 16 deterministic tests, no LLM, no services
uv run pyright        # strict, zero errors

docker compose up -d  # docling-serve + api (+ pgvector db, unused yet)
docker compose --profile dev up -d   # + local LiteLLM gateway
curl -F spec=@spec.docx localhost:8000/generate | jq
```

The gateway profile needs `AWS_REGION` and working Bedrock credentials on
the host; the production deployment points `LITELLM_BASE_URL` at the
existing gateway instead.
