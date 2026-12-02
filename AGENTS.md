# AGENTS.md

Ticket generator: voluminous .docx specifications in, Jira-ready Epics and
User Stories out. Monorepo, MVP shape.

## The MVP rule

Keep the implementation simple across code and pipeline. It is an MVP:

- One synchronous route, `POST /generate`: upload the .docx, wait, receive
  the consolidated tickets. No job, no polling, no status endpoint.
- No database, no RAG, no clarification round, no export yet. Everything
  on the roadmap lives in TODO.md, not in the code.
- When in doubt between the architecture documents and a simpler design
  that satisfies the route contract, take the simpler design and record
  the deviation in TODO.md.

## Credits: never spend a run to look at a result

Model calls cost real money on a personal account. Top-priority rule:

- Every pipeline run is persisted to `RUNS_DIR` (compose binds `./runs`),
  progressively: request, spec markdown, sections, plan, one JSON per
  module draft, final result, and `error.json` with the failing stage.
- Audit, debug and replay from the saved run on disk. Never re-run the
  pipeline to answer a question a saved run can answer.
- When you must run the pipeline, say so first and why the saved runs are
  not enough.

The two structural invariants are NOT optional simplification targets:

- Partition: the union of the planner's module sections is exactly the
  table of contents (no duplicate, no gap, no orphan).
- Traceability: every UserStory cites a `source_ref` that exists in the
  spec.

Both are enforced in code (`app/agent/invariants.py`), outside the LLM, and
are verified in the acceptance tests. Never trust the model for them.

## Hard constraints

- Python 3.12. pyright strict in CI, no `Any`.
- pydantic at every boundary: LLM outputs, docling-serve responses, API
  responses all go through pydantic models.
- Pydantic AI and pydantic-ai-harness only (pinned `>= 2.75.0` /
  `>= 0.75.0` in `uv.lock`). No LangChain, no Deep Agents, no Strands.
- Model IDs never appear in application code. Only the LiteLLM aliases
  (`sonnet`, `haiku`, `titan-embed`), configured in `litellm/config.yaml`.
  Migrating a model or provider is a gateway config change, never a code
  change. Current targets: Mistral (personal account) for testing;
  Bedrock (commented block in the config) for the final MVP.
- The `.env` file carries `MISTRAL_API_KEY` for the local gateway; it is
  gitignored and must never be committed.
- docling-serve via HTTP only. The docling Python library must not be a
  dependency. Only .docx accepted, reject everything else explicitly.
- The pinned instance is docling-serve v1.41.0: conversion answers JSON
  with `document.md_content`; chunking lives on `/v1/chunk/hybrid/file`
  and returns structured chunks (no DS markers). See the technical
  reference, section 16. Beware the heading-level shift: the converted
  markdown does not preserve the Word outline one-to-one (observed
  title -> `##`, Heading 1 -> `###`, Heading 2 -> `####`). Which levels
  become sections is therefore document-dependent: tune
  `INGEST_SECTION_MIN_LEVEL` / `INGEST_SECTION_MAX_LEVEL` per document
  and check the resulting TOC before trusting the pipeline output.

## Layout

```
app/
  main.py            FastAPI app: /healthz, POST /generate
  pipeline.py        The whole pipeline, one call: convert -> sections ->
                     planner -> writer fan-out -> consolidator
  config.py          Settings (env vars, technical reference section 3)
  agent/
    schemas.py       Section, Module, ModulePlanList, UserStory, Epic,
                     ModuleDraft, TicketDraft, GenerateResponse
    invariants.py    Partition and traceability checks (pure code)
    models.py        LiteLLM-alias model factory
    prompts.py       System prompts and prompt builders
  ingest/
    convert.py       docling-serve client (.docx -> markdown)
    sections.py      Markdown -> stable sections (TOC + content)
tests/               Deterministic acceptance tests (no LLM, no gateway)
litellm/config.yaml  Gateway aliases (sonnet, haiku, titan-embed)
compose.yaml         db, docling-serve, api, dev-profile litellm
```

## Commands

```
uv sync --frozen        # exact pins from uv.lock
uv run pytest -q        # deterministic tests, no services needed
uv run pyright          # strict, zero-error policy
docker compose up -d    # db, docling-serve, api
docker compose --profile dev up -d   # + LiteLLM gateway (needs AWS_REGION,
                                     #   AWS credentials on the host)
curl -F spec=@spec.docx localhost:8000/generate
```

## Conventions

- Verify against the pinned versions' documentation before using any
  pydantic-ai / harness signature; the API is young and moves. Where the
  documentation diverges from the older project documents, the
  documentation wins and a dated note goes into the technical reference
  (section 16).
- Known divergences already recorded there: `UsageLimits(request_limit=...)`
  (not requests_limit) passed per run, not per Agent; `ToolBudgets(total=...)`
  (not max_calls); `PostgresPlanStore(pool)`; FileSystem tool names are
  `read_file`, `list_directory`, `search_files`, ...; durable execution is
  the `PGTaskDurability` capability (no `durable_run()` function exists).
- Keep the fan-out: one agent run per module, `asyncio.Semaphore` for
  concurrency. Never simplify it into a single mega-prompt, even if the
  spec fits in the window: the invariants and isolation are the point.
- Commits: concise imperative subject; no emoji; no license headers.
