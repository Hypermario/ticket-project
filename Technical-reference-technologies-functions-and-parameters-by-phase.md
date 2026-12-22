# Technical reference: technologies, functions and parameters, by phase

Companion document to the global architecture. It carries the exact values to use, the reference signatures, and the point in the plan where each brick intervenes. It is written to be consumed by a coding agent: each section states what to implement, with which parameters, and what to verify before considering the step validated. The code excerpts are reference skeletons: the exact harness signatures (0.x, changing API) are verified against the pinned versions' documentation before coding.

## 1. Versions and pins

| Brick | Version or image | Rule |
|---|---|---|
| Python | 3.12 | python:3.12-slim |
| pydantic-ai | >= 2.75.0, exact pin in lock | Changelog read at every bump, systematic staging |
| pydantic-ai-harness | >= 0.75.0, exact pin in lock | 0.x: API may change between minor versions, documented deprecations |
| fastapi, uvicorn, httpx, sqlalchemy, asyncpg | latest stable, pinned in lock | |
| pgvector (Python client) | latest stable | Vector type for SQLAlchemy |
| pgtask | 0.4.0 | No PostgreSQL extension |
| PostgreSQL | 17, pgvector/pgvector:pg17 image | vector extension, HNSW and GIN indexes |
| docling-serve | ghcr.io/docling-project/docling-serve, pinned tag | The pinned tag determines the DS_MARKER constant and the form field names |
| pgtask / durable harness | see pydantic.dev/docs/ai/capabilities/durable_execution/overview/ | pgtask listed as a supported backend |

API dependencies: fastapi, uvicorn, pydantic-ai, pydantic-ai-harness, pgtask, asyncpg, sqlalchemy, pgvector, httpx, pydantic-settings. Web dependencies: streamlit, httpx, pydantic. Nothing else. No docling Python library on the API side.

## 2. Models and the LiteLLM gateway

### 2.1 Gateway configuration (LiteLLM config.yaml)

```yaml
model_list:
  - model_name: mistral-5-nano             # current default alias
    litellm_params:
      model: mistral/mistral-5-nano
      api_key: os.environ/MISTRAL_API_KEY
  - model_name: sonnet                     # Bedrock alternative
    litellm_params:
      model: bedrock/anthropic.claude-sonnet-4-5-20250929-v1:0
      aws_region_name: os.environ/AWS_REGION
  - model_name: haiku
    litellm_params:
      model: bedrock/anthropic.claude-haiku-4-5-20251001-v1:0
      aws_region_name: os.environ/AWS_REGION
  - model_name: titan-embed
    litellm_params:
      model: bedrock/amazon.titan-embed-text-v2:0
      aws_region_name: os.environ/AWS_REGION
```

Rules:

- Application code only sees LiteLLM aliases. The current default is `mistral-5-nano`; `sonnet`, `haiku`, and `titan-embed` remain available. Provider routing lives in the gateway configuration.
- Claude Sonnet 4.5 is in Legacy status on Bedrock, shutdown announced April 8, 2027. The migration will consist of changing the sonnet alias target in this file, nothing else. Put the deadline on the P1 calendar.
- Claude Haiku 4.5 is active. Context window of both models: 200,000 tokens.
- Verify the availability of both IDs in the chosen Bedrock region before the first run.

### 2.2 Model assignment per usage

| Point in the plan | Model | Call parameters | Role |
|---|---|---|---|
| Phase 0, context prefixes | haiku | max_tokens=80, low temperature (0.0 to 0.2) | Contextual retrieval: short context per chunk |
| Phase 1, planner | mistral-5-nano | structured output, usage_limits requests_limit=20 | Module decomposition |
| Phase 2, module_writer | mistral-5-nano | sequential tool calls, requests_limit=100 per module | Epic and story writing per module |
| Phase 3, consolidator | mistral-5-nano | sequential tool calls, request_limit=200 | Merge, deduplication, ambiguities |
| Phase 3, SubAgent reviews | haiku | budget per delegation | Spot checks with isolated context |
| Phase 4, clarification resume | mistral-5-nano | same as consolidator | Revision after human answers |
| /ask endpoint (chat) | haiku | mandatory cited answer | Q&A on spec and corpus |
| Embeddings (all ingestion phases) | titan-embed | dimensions=1024, normalize=true | Vector index |
| Rerank (P1, or P0 if exposed) | via LiteLLM /rerank | top_n=8 over 20 candidates | Reordering of hybrid candidates |

### 2.3 Embeddings: Titan Text Embeddings V2

| Parameter | Value | Why |
|---|---|---|
| model | amazon.titan-embed-text-v2:0 | Imposed model |
| dimensions | 1024 | Must be passed explicitly on every call. Titan V2 accepts 256, 512, 1024; default 1024 |
| normalize | true | Normalization supported by V2, consistent with cosine distance |
| Input window | 8192 tokens | No chunk in the pipeline should come near it |
| EMBEDDING_DIM (vector column) | 1024 | Must strictly equal the dimensions passed at call time. Any mismatch = PostgreSQL insert error |
| embedding_batch_size | 64 | Bedrock throttles embeddings by RPM, not tokens per minute: batches reduce request count |

Verification point: confirm the gateway forwards the dimensions parameter to the Bedrock model (test: call the embeddings endpoint with dimensions=1024 and check len(embedding)==1024 before any database insert).

## 3. Application configuration (environment variables)

| Variable | Default value | Usage |
|---|---|---|
| LITELLM_BASE_URL | http://litellm:4000/v1 | OpenAI-compatible endpoint |
| LITELLM_API_KEY | secret | Gateway |
| MODEL_NAME | mistral-5-nano | Generation alias |
| EMBEDDING_MODEL | titan-embed | Embeddings alias |
| EMBEDDING_DIM | 1024 | Must match dimensions |
| DOCLING_SERVE_URL | http://docling-serve:5001 | Conversion |
| INGEST_TO_FORMAT | md | docling-serve format |
| INGEST_CHUNKING_MAX_TOKENS | 256 | See 4.2 |
| INGEST_CHUNKING_MERGE_PEERS | true | Merge of small neighboring chunks |
| INGEST_SECTION_MIN_LEVEL | 2 | Level 1 is the document title |
| INGEST_SECTION_MAX_LEVEL | 3 | Sections usable by the planner |
| INGEST_FTS_CONFIG | french | tsvector config |
| INGEST_EMBEDDING_BATCH_SIZE | 64 | Embedding batches |
| INGEST_CONTEXTUAL_PREFIX | true | Contextual retrieval enabled (unconstrained budget) |
| INGEST_CONTEXTUAL_PREFIX_MODEL | haiku | Prefix alias |
| INGEST_CONTEXTUAL_PREFIX_MAX_CHUNKS | 2000 | Cap per document |
| INGEST_MAX_CONCURRENT_PREFIXES | 8 | Prefix semaphore |
| MAX_CONCURRENT_MODULES | 4 | Fan-out semaphore, controlled Bedrock pressure |
| WRITER_REQUEST_LIMIT | 100 | Per-module cap for the writer's sequential tool calls |
| CONSOLIDATOR_REQUEST_LIMIT | 200 | Cap for the consolidator's sequential tool calls |
| DATABASE_URL | postgresql+asyncpg://app:...@db:5432/tickets | Async SQLAlchemy |
| SPECS_DIR | /data/specs | Agent workspace |

## 4. Phase 0: ingestion (deterministic, a single LLM call)

The complete reference code exists (phase0-ingestion canvas). This section fixes the parameters and the corrections to apply to it.

### 4.1 docling-serve, conversion call

POST {DOCLING_SERVE_URL}/v1/convert/file, multipart:

| Form field | Value | Note |
|---|---|---|
| files | streamed UploadFile | Never loaded entirely into memory |
| to_formats | md | |
| chunking_max_tokens | 256 | See 4.2 |
| chunking_merge_peers | true | |

Response: multipart/mixed containing document.md with DS chunk markers. Constant to verify against the pinned version:

```python
DS_MARKER = "<!---===DS-MARKER===--->"
```

Retries: 2 attempts, backoff 1.5s x (attempt+1). httpx timeout 600s.

### 4.2 Important correction: chunking_max_tokens

The docling-serve chunking tokenizer is all-MiniLM-L6-v2, whose limit is 256 tokens (docling.org measurements). Docling's rule for RAG is to align the token limit with the effective capacity of the chunking tokenizer: docling-core resolves max_tokens from the tokenizer when not set, and an explicit value above its capacity is an inconsistent configuration. The value 1024 used in early tests worked (counting does not truncate) but produces chunks whose size is counted in a unit unrelated to the real window, and a coarse granularity for retrieval.

Decision: INGEST_CHUNKING_MAX_TOKENS=256. Verification protocol for the coding agent: ingest the test spec with 256 then with 1024, measure the chunk size distribution (min, median, max in tokens and characters), and verify that 256 produces chunks usable by hybrid search. If the docling-serve instance rejects 256, inspect the server-side automatic resolution and document the effective retained value.

### 4.3 Sections and stable identifiers

- Sections: markdown headings between level 2 and 3. A level-L section extends to the next heading of level <= L; deeper sub-headings are attached.
- section_id = sha256(file fingerprint + "/" + heading path), truncated to 12 characters. Frozen at ingestion, independent of the docling-serve version. Re-parsing the same file reproduces the same IDs.
- Workspace: /data/specs/{job_id}/ with toc.json, sections/{section_id}.md (front matter: section_id, heading, level, path), full.md for debugging.

### 4.4 Contextual retrieval (correction to apply to the existing code)

Two changes compared to the initial skeleton:

1. The full-text index must index the context prefix in addition to the content (contextual BM25, Anthropic's method):

```python
"tsv": func.to_tsvector(
    settings.fts_config,
    func.coalesce(chunks_tbl.c.context_prefix, "") + " " + chunks_tbl.c.content,
),
```

2. The embedding indexes prefix + content: already the case in the skeleton (to_embed = prefix + content), keep it.

Prefix parameters:

| Parameter | Value |
|---|---|
| Model | haiku |
| max_tokens | 80 |
| System prompt | Summarize in one or two sentences where the chunk sits in the document and what it covers; do not repeat the chunk content |
| Concurrency | Semaphore(8) |
| Cap | 2000 chunks per document; beyond that, nullable column without prefix |
| Replayability | The prefix is an updated column, not a dependency: a chunk without a prefix remains indexable |

### 4.5 Persistence and indexes

- Tables: documents, sections, chunks (see global architecture, section 5). embedding vector(1024) column, tsv tsvector.
- Indexes: HNSW (embedding vector_cosine_ops), GIN (tsv), btree on sections.document_id and chunks.document_id.
- Transactional indexing per document: a document is visible to search_context only after the full commit of its chunks. Re-ingesting the same fingerprint = clean replacement (delete then insert in the same transaction).
- Asymmetric failure: failed spec = job failure; failed context document = report, job continues.
- Post-conditions before switching to generating status: non-empty table of contents, all section files written, chunk count consistent with chunking, complete workspace.

## 5. Phase 1: planner

```python
planner = Agent(
    model,                          # OpenAIChatModel(MODEL_NAME, openai_client=LiteLLM client)
    output_type=ModulePlanList,
    system_prompt=PLANNER_PROMPT,   # coherent modules, exhaustive coverage, no shared sections
    capabilities=[
        FileSystem(tools=["read", "list", "search"]),
        LocalWorkspace(spec_dir),
    ],
    usage_limits=UsageLimits(requests_limit=20),
)

result = await durable_run(planner, toc_prompt(job), task_key=f"job:{job.id}:plan")
plan: ModulePlanList = result.output
```

- Input: table of contents and short summaries, never the full text. Sampling possible via read/list.
- Immediate code check: partition invariant (union of ModulePlanList sections == exact table of contents, no duplicate, no gap). Failure: retry with the partition error message in context, cap of 3 attempts, then clean job failure.
- After success: plan written to PostgresPlanStore, one step per module, dependencies from ModulePlanList.dependances.
- ModulePlanList.dependances can move from tuples to a Pydantic model (from_module_id, to_module_id, reason): open decision, non-blocking.

## 6. Phase 2: module_writer fan-out

```python
module_writer = Agent(
    model,
    output_type=ModuleDraft,
    system_prompt=WRITER_PROMPT,     # Epic/US format, Gherkin, mandatory source_ref
    capabilities=[
        FileSystem(tools=["read", "search"]),
        LocalWorkspace(spec_dir),
    ],
    tools={"search_context": search_context_tool},
    usage_limits=UsageLimits(requests_limit=30),
)

async def generate_module(mod: Module) -> ModuleDraft:
    result = await durable_run(
        module_writer, module_prompt(job, mod),
        task_key=f"job:{job.id}:module:{mod.module_id}",
    )
    check_traceability(result.output, mod)   # source_ref invariant, in code
    return result.output

sem = asyncio.Semaphore(settings.MAX_CONCURRENT_MODULES)   # 4 by default
drafts = await asyncio.gather(*[one(m) for m in plan.modules], return_exceptions=True)
```

- MVP prototype deviation (2026-12-21): the writer uses sequential `start_epic`, `add_story`, and `add_ambiguity` tools and returns the accumulated `WriterDeps.draft()`; `WRITER_REQUEST_LIMIT` defaults to 100. The single-output skeleton above is the earlier target shape.
- One run per module, durable key per module: a crash at module 7 of 40 does not regenerate the first six.
- Each run sees only its module's sections. Isolation test on Langfuse traces (prompt volume per run).
- Dependency ordering: if dependances justify it, plan the order in the fan-out and pass the relevant Epics to the dependent module.
- Module failure: 3 attempts, module marked failed in the plan, fan-out continues, report at consolidation.

### 6.1 search_context: RRF hybrid search (SQL reference)

```sql
WITH vec AS (
  SELECT c.id, ROW_NUMBER() OVER (ORDER BY c.embedding <=> :query_vec) AS r
  FROM chunks c JOIN documents d ON d.id = c.document_id
  WHERE d.kind = ANY(:kinds)
),
fts AS (
  SELECT c.id, ROW_NUMBER() OVER (ORDER BY ts_rank(c.tsv, q.query) DESC) AS r
  FROM chunks c, plainto_tsquery(:config, :query_text) q.query
  JOIN documents d ON d.id = c.document_id
  WHERE d.kind = ANY(:kinds) AND c.tsv @@ q.query
)
SELECT v.id,
       COALESCE(1.0 / (60 + v.r), 0.0) + COALESCE(1.0 / (60 + f.r), 0.0) AS rrf
FROM vec v FULL JOIN fts f ON f.id = v.id
ORDER BY rrf DESC
LIMIT :top_k
```

- RRF k = 60, top_k = 8 by default. kinds filters on spec, contexte, or both.
- The query vector is produced by titan-embed with dimensions=1024 (same model, same dimensions as ingestion).
- Tool signature: search_context(query: str, kinds: list[str], top_k: int = 8) -> list[ChunkHit], ChunkHit carrying content, section_id, section_path. The tool is not a coverage tool: coverage comes from the traversal.
- Rerank (P1, or P0 if the gateway already exposes it): POST {LITELLM_BASE_URL}/rerank, Cohere format, query + documents (the 20 best RRF candidates), top_n=8. The reranker replaces the RRF ordering for the final list, not for candidate selection.

## 7. Phase 3: consolidator

```python
consolidator = Agent(
    model,
    output_type=TicketDraft,
    system_prompt=CONSOLIDATOR_PROMPT,
    capabilities=[
        Planning(PostgresPlanStore(dsn)),   # plan readout, per-module status
        ToolBudgets(max_calls=40),
        SubAgents(include_self=False),      # spot reviews, haiku model per delegation
    ],
    tools={"search_context": search_context_tool},
)

result = await durable_run(consolidator, consolidate_prompt(job, drafts), task_key=f"job:{job.id}:consolidate")
```

- Input: the ModuleDrafts, not the spec. Merge of redundant Epics, story attachment, prioritized ambiguity compilation.
- MVP prototype deviation (2026-12-22): the consolidator uses sequential `start_epic`, `add_story`, and `add_ambiguity` tools and returns the accumulated `ConsolidatorDeps.draft()`; `CONSOLIDATOR_REQUEST_LIMIT` defaults to 200. The single-output skeleton above is the earlier target shape.
- search_context: cross-cutting checks (a rule cited in three modules, inter-module consistency).
- SubAgents: targeted review of a merged Epic, isolated context, haiku model.

## 8. Phase 4: clarification (AskUser)

```python
# run paused with DeferredToolRequests (1 to 10 questions), API side: clarification status
# human answers received:

from pydantic_ai.tools import DeferredToolResults

result = await durable_run(
    consolidator,
    resume_prompt(job, deferred_requests, answers),
    task_key=f"job:{job.id}:clarify",
)
```

Wiring rules, non-negotiable:

- AskUser(answerer=None): the run pauses, questions are exposed by the API.
- The resume is a new run with its own run_id. Correlation is by conversation_id. Never reuse the paused run's run_id.
- HandleDeferredToolCalls bridges the POST /jobs/{id}/clarifications endpoint and the run; it may carry a resume token.
- Up to 2 clarification rounds. The remainder is written into the draft and flagged in the review state.

## 9. CSV export (deterministic, outside the agent)

```python
async def export_csv(job_id: str) -> ExportResult:
    tickets = await repo.validated_included_tickets(job_id)   # database read, never LLM arguments
    fingerprint = sha256(canonical(tickets))
    if await repo.fingerprint_exists(job_id, fingerprint) and not force:
        return existing_export(job_id, fingerprint)
    # rows: Epics first, then attached stories
    # columns: Issue Type, Summary, Description (Gherkin criteria included),
    #          Epic Name (Epics), Epic Link and Parent (stories, both emitted),
    #          Priority, Labels, Story Points
```

- UTF-8 encoding with BOM, quoted fields, line breaks preserved in Description.
- sha256 fingerprint of the canonicalized included tickets: in the filename and in the exports table. The UI flags any already-generated export with the same fingerprint.
- POST /jobs/{id}/export idempotent, GET /exports/{id}/csv for download.

## 10. Durable execution

| Element | Value |
|---|---|
| Backend | pgtask 0.4.0, same PostgreSQL, separate schema |
| Interface | single durable_run(agent, prompt, task_key), two implementations: pgtask, fallback by idempotent replay from job state |
| task_key keys | job:{id}:plan, job:{id}:module:{module_id}, job:{id}:consolidate, job:{id}:clarify |
| Crash resume | reread the plan store, identify modules not done, rerun only their runs, then consolidation |
| Dormancy | a run awaiting clarification costs one database row, survives redeployments |

## 11. Observability (Langfuse)

- Instrumentation: wrapped OpenAI client or OpenTelemetry, already configured in production.
- Traces serve the acceptance tests: prompt volume per run (isolation), tool calls, costs.
- P1: datasets from real runs (annotation queues), prompt experiments in CI/CD, LLM-as-judge on ticket quality.

## 12. Mandatory verifications before and during implementation

The coding agent must validate each point, in this order, and record the result:

1. Harness signatures against the pinned version: FileSystem, LocalWorkspace, Planning, PostgresPlanStore, SubAgents, AskUser, ToolBudgets, UsageLimits, durable_run/pgtask wiring, HandleDeferredToolCalls. Sources: pydantic.dev/docs/ai/harness/ and capability pages.
2. docling-serve form fields against the pinned instance: to_formats, chunking_max_tokens, chunking_merge_peers. A wrong field name is silently ignored by some servers: verify the response actually contains the chunk markers.
3. DS_MARKER constant against the delimiters of the docling-core version embedded in the pinned server.
4. INGEST_CHUNKING_MAX_TOKENS: measurement protocol 4.2 (256 vs 1024).
5. Titan V2 dimensions forwarded by the gateway: len(embedding)==1024 on a real call, and strict equality with the column's EMBEDDING_DIM.
6. Bedrock model IDs active in the chosen region (sonnet and haiku).
7. /rerank availability on the gateway: if exposed, activate rerank from P0 (top_n=8 over 20 candidates); otherwise schedule for P1.
8. pgvector/pgvector:pg17: vector extension, vector_cosine_ops opclass for HNSW, GIN index on tsvector.

## 13. Acceptance tests

1. Partition: 3-module test spec, union of sections exactly equal to the table of contents, no duplicated or orphan section.
2. Isolation: a module's run contains only its sections (Langfuse traces, prompt volume).
3. Resume: kill the process during module 7, relaunch, only modules not done are regenerated.
4. Clarification: run paused on AskUser, answers posted, resume by conversation_id with distinct run_id, revised draft consistent.
5. Budget: an ambiguous module exceeding requests_limit fails cleanly, the report is produced, the fan-out is not blocked.
6. Traceability: every UserStory in the final draft has a source_ref existing in the spec (code check, outside the LLM).
7. Hybrid retrieval: an exact identifier from the spec (technical reference, requirement code) is found by full text, not by vector-only search.
8. Contextual retrieval: on a sample of test queries, the top-8 retrieval rate with prefixes is measured and compared to the index without prefixes; any regression cancels the change.

## 14. Implementation order and iteration loop

Order:

1. Schemas and partition invariants with fixtures (no LLM). Tests 1 and 6 as pure checks.
2. Full phase 0: ingestion, embeddings, prefixes, indexes. Tests 7 and 8 on the real index.
3. Phase 1 planner with TestModel, then mistral-5-nano on the test spec. Test 1.
4. Phase 2 fan-out on one module, then N with Semaphore. Tests 2 and 5.
5. Phase 3 consolidation without AskUser.
6. Phase 4 clarification, HandleDeferredToolCalls wiring and conversation_id. Test 4.
7. Durability: task_key per module. Test 3.
8. CSV export and fingerprint.
9. Streamlit frontend (both screens), pyright strict in CI on both repositories.

Iteration loop for the coding agent: implement the step, run the associated acceptance tests, fix, re-run until green, then move to the next step. Tests 1, 6 and 7 are deterministic and must remain runnable without an LLM (fixtures). Tests 2, 4, 5 require the gateway: run them with TestModel when possible, with real models otherwise. Any divergence between this document and the pinned versions' documentation is resolved in favor of the documentation, with a dated note in this file.

## 15. References

- Harness and capabilities: https://pydantic.dev/docs/ai/harness/
- Planning and plan stores: https://pydantic.dev/docs/ai/harness/planning/
- FileSystem: https://pydantic.dev/docs/ai/harness/filesystem/
- SubAgents: https://pydantic.dev/docs/ai/harness/subagents/
- AskUser: https://pydantic.dev/docs/ai/harness/ask-user/
- ToolBudgets: https://pydantic.dev/docs/ai/harness/tool-budgets/
- Deferred tools and DeferredToolResults: https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/
- HandleDeferredToolCalls: https://pydantic.dev/docs/ai/capabilities/handle-deferred-tool-calls/
- Durable execution (pgtask): https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/
- Contextual retrieval (Anthropic): https://www.anthropic.com/research/contextual-retrieval
- Docling, RAG guide, tokenizer limits: https://docling.org/rag/
- docling-core, HybridChunker: https://github.com/docling-project/docling-core/blob/main/docling_core/transforms/chunker/hybrid_chunker.py
- docling-serve: https://github.com/docling-project/docling-serve
- Titan Text Embeddings V2: https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.html
- Titan V2, dimensions and normalization: https://aws.amazon.com/blogs/machine-learning/get-started-with-amazon-titan-text-embeddings-v2-a-new-state-of-the-art-embeddings-model-on-amazon-bedrock/
- LiteLLM /rerank (Cohere format, Bedrock rerank): https://docs.litellm.ai/docs/rerank
- LiteLLM Proxy: https://docs.litellm.ai/docs/proxy/user_keys
- pgtask: https://pypi.org/project/pgtask/
- Claude deprecations (per-platform schedules): https://platform.claude.com/docs/en/about-claude/model-deprecations

## 16. Dated verification notes (2026-12-02)

Verification pass executed against the pinned versions (pydantic-ai 2.77.0,
pydantic-ai-harness 0.77.0, pgtask 0.4.0, docling-serve v1.41.0,
pgvector/pgvector:pg17 = pgvector 0.8.7 on PostgreSQL 17.12), by documentation
reading, package introspection and live container probes. Per section 14, the
pinned versions' documentation wins over this document; the corrections below
apply from now on.

### 16.1 Harness signatures (section 12, item 1)

Verified by importing and introspecting pydantic-ai 2.77.0 and
pydantic-ai-harness 0.77.0. Divergences found, documentation wins:

- `FileSystem(tools=["read", "list", "search"])` (sections 5 and 6): invalid
  tool names. Valid names, from FILE_SYSTEM_TOOL_NAMES: `read_file`,
  `write_file`, `edit_file`, `list_directory`, `search_files`, `find_files`,
  `create_directory`, `file_info`, `list_files`, `grep` (the last two
  ripgrep-backed). Planner: `FileSystem(tools=["read_file", "list_directory",
  "search_files"])`; module_writer: `FileSystem(tools=["read_file",
  "search_files"])`.
- `Planning(PostgresPlanStore(dsn))` (section 7): no connection-string
  convenience. `PostgresPlanStore(pool: asyncpg.Pool, *, session=..., table=...)`
  takes a caller-owned asyncpg pool, and Planning takes it as a keyword:
  `Planning(store=PostgresPlanStore(pool))`.
- `ToolBudgets(max_calls=40)` (section 7): no such parameter. Signature:
  `ToolBudgets(per_tool=..., total=..., refuse_repeats=...)`. Use
  `ToolBudgets(total=40)`.
- `UsageLimits(requests_limit=...)` (sections 5, 6): the field is
  `request_limit` (`UsageLimits(request_limit=20)`), verified against
  pydantic_ai.usage.UsageLimits.
- `durable_run(agent, prompt, task_key)` (sections 5, 6, 8, 10): no such
  function in the pinned docs or API. Durable execution is a capability:
  `PGTaskDurability` from `pydantic_ai_harness.pgtask` (install extra
  `pydantic-ai-harness[pgtask]`), attached to the Agent; runs are ordinary
  agent runs under that capability. The `task_key` correlation
  (job:{id}:plan, job:{id}:module:{module_id}, ...) becomes an application-side
  concern: our single `durable_run(agent, prompt, task_key)` wrapper survives
  as our own interface (architecture section 6), implemented over
  PGTaskDurability, with the job state fallback unchanged.
- `SubAgents(include_self=False)` (section 7): the parameter exists (default
  False), but a bare `SubAgents(include_self=False)` yields an empty roster;
  delegation requires `SubAgents(agents=[SubAgent(reviewer_agent)])`.
- `from pydantic_ai.tools import DeferredToolResults` (section 8): correct and
  verified; also exported at `pydantic_ai` top level.
- `Agent(..., usage_limits=...)` (sections 5, 6): in 2.77 the Agent
  constructor has no `usage_limits` parameter; it is a per-run argument:
  `agent.run(prompt, usage_limits=UsageLimits(request_limit=20))`.
- `AskUser(answerer=None)` pausing the run with DeferredToolRequests:
  verified, unchanged.
- `HandleDeferredToolCalls(handler)`: verified at
  `pydantic_ai.capabilities.HandleDeferredToolCalls`; the handler may take the
  two-argument (ctx, requests) or three-argument token form; the token form
  records the answer in the durable engine (use it for the clarification
  resume, section 8).

### 16.2 docling-serve v1.41.0 (section 12, items 2, 3, 4)

Live probe against ghcr.io/docling-project/docling-serve:v1.41.0 on a
synthetic French .docx test spec (6 chapters, 18 level-3 sections,
~10k words):

- Chunking moved to dedicated endpoints: `/v1/chunk/hybrid/file` (also
  /async, /source variants). On `/v1/convert/file`, the flat fields
  `chunking_max_tokens` / `chunking_merge_peers` are silently ignored
  (verified: identical output with and without them) and no chunked output is
  produced. The ingestion client must therefore call `/v1/chunk/hybrid/file`,
  which takes `convert_`-prefixed conversion options (excluding to_formats)
  and `chunking_`-prefixed chunking options: `chunking_max_tokens` and
  `chunking_merge_peers` are the correct form field names there, verified
  accepted (HTTP 200 with distinct outputs for 256 / 1024 / merge off).
- DS_MARKER: v1.41.0 does NOT emit `<!---===DS-MARKER===--->` anywhere. The
  chunk response is structured JSON (ChunkDocumentResponse): one entry per
  chunk with `text` (chunk with structural context: headings included),
  `raw_text`, `num_tokens`, `headings`, `captions`, `doc_items`,
  `page_numbers`, `metadata`. The phase-0 skeleton's marker-splitting approach
  is obsolete for the pinned tag: chunks arrive per-item, no multipart parsing,
  no marker constant to maintain. The section attachment for each chunk can be
  derived from its `headings` (the section path) instead of line offsets.
- chunking_max_tokens=256 (section 4.2 correction) verified empirically:
  256 -> 81 chunks, num_tokens min 107 / median 239 / max 256 (the chunker
  respects the all-MiniLM-L6-v2 limit exactly); 1024 -> 25 chunks, median 867
  tokens (a unit beyond the tokenizer's window, 4x coarser granularity);
  merge_peers=false at 256 -> 151 undersized chunks (median 135). 256 with
  merge_peers=true produces chunks usable by hybrid search. INGEST_CHUNKING_
  MAX_TOKENS=256 confirmed.

### 16.3 Models and gateway (section 12, items 5, 6, 7)

Blocked in this environment (no AWS credentials, no production gateway):

- Item 5: LiteLLM documentation confirms `dimensions` is a supported
  additional OpenAI param for bedrock/amazon.titan-embed-text-v2:0 (forwarded
  to the model). The runtime check (len(embedding) == 1024 on a real call,
  strict equality with EMBEDDING_DIM) remains mandatory before any database
  insert, at first gateway access.
- Item 6: Bedrock model IDs (sonnet, haiku targets) must be verified in the
  chosen region at first run.
- Item 7: /rerank availability on the production gateway must be probed at
  first access; the LiteLLM proxy exposes the /rerank endpoint (Cohere format)
  and a Bedrock rerank model would be the target. Default remains P1 unless
  the probe succeeds.

### 16.4 pgvector (section 12, item 8)

Verified live: pgvector/pgvector:pg17 ships PostgreSQL 17.12 and pgvector
0.8.7; CREATE EXTENSION vector, vector(1024) columns, HNSW index with
vector_cosine_ops, GIN index on tsvector, GIN functional index on
to_tsvector('french', coalesce(context_prefix, '') || ' ' || content) all
created and used; cosine `<=>` search and plainto_tsquery('french', ...)
exact-identifier full-text both return hits. Acceptance test 7's mechanism is
available as specified.

### 16.5 Section parsing (section 4), 2026-12-02

Observed on `examples/ticket-generator-spec.docx` (python-docx template:
Title + Heading 1 + Heading 2): docling-serve v1.41.0 emits Title -> `#`,
Heading 1 -> `##`, Heading 2 -> `###`. The "title -> ##" shift noted on
the French test spec came from a document whose title was a Heading 1
paragraph; the mapping is document-dependent, check the TOC. Content before
the first section-level heading (the title preamble) belongs to no section.

Rule change (supersedes "a level-L section extends to the next heading of
level <= L"): a section also ends at the next heading that is itself a
section (deeper level within the configured range), and a heading with no
body text before its first section-level child is not a section. With
levels 2-3 the old rule duplicated every subsection's text inside its
chapter section (21.6k chars of sections for an 11.4k spec, sent twice to
the writers) and turned heading-only chapters into sections the partition
had to cover. Level-4+ sub-headings outside the range stay attached.

Run artifacts since the same date: `usage.json` (attempts, requests, input
and output tokens per stage: plan, module:<id>, consolidate, saved after
every model call) and `duration_s` written back into `request.json` when the
run ends, including on failure.
### 16.6 Section parsing fallback, 2026-12-03

Real specifications frequently have no usable outline: converted without
Word heading styles they produce no heading at all, and docling does not
preserve the Word levels one-to-one. `parse_sections` therefore degrades
instead of failing, by default and without a flag:

1. headings between `INGEST_SECTION_MIN_LEVEL` and
   `INGEST_SECTION_MAX_LEVEL`;
2. failing that, headings at any level between 1 and 6 (an outline that is
   entirely Heading 1, or entirely Heading 4, still has a structure);
3. failing that, synthetic blocks named `Part N`, obtained by packing
   paragraphs (and cutting over-long paragraphs at a sentence end) up to
   `INGEST_BLOCK_MAX_CHARS` (default 3000 characters).

Section ids keep the same scheme in all three cases
(sha256 of fingerprint + "/" + heading path, 12 chars), so re-parsing
reproduces the ids of synthetic blocks too, and the partition and
traceability invariants hold unchanged: the blocks tile the document, so
their union is still the whole table of contents. The pipeline now raises
`no sections found` only for an empty conversion, not for a spec without
headings. `INGEST_SECTION_MIN_LEVEL` / `_MAX_LEVEL` no longer decide whether
a document can be ingested at all, only how fine the first pass is.
