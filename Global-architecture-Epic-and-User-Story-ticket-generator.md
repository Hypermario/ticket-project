# Global architecture: Epic and User Story ticket generator

Consolidated architecture document. It incorporates the previous plans (architecture, generation, phase 0) and the December 2026 review decisions: Claude models via Bedrock behind the LiteLLM gateway, Titan V2 embeddings, contextual retrieval, structural justification of the decomposition. The companion document "Technical reference" carries the exact parameters, signatures and sequencing; this one carries the overview and the decisions.

## 1. Purpose and scope

A tool that turns voluminous specifications (.docx) into Epics and User Stories, with human clarification, editing, and export to Jira. MVP scope (P0): full pipeline parse → generation → clarification → editing → CSV export in Jira import format (manual import). The live Jira connector is planned for P1, the React frontend for P2.

Fixed constraints:

- Orchestration: Pydantic AI (>= 2.75.0) and pydantic-ai-harness (>= 0.75.0) only. No dependency on LangChain, Deep Agents or Strands Agents for this feature.
- Parsing and chunking: docling-serve via API only, no docling Python library in the API. Only .docx accepted.
- Models: production LiteLLM gateway (OpenAI-compatible endpoint). Generation on Claude via Amazon Bedrock, embeddings on Titan Text Embeddings V2.
- Two separate repositories (api, web), no monorepo. No authentication at MVP. LLM budget unconstrained.
- Strong typing: pydantic at every boundary, pyright strict in CI, no Any allowed.
- Observability: Langfuse, already configured in production.

## 2. Structural decisions and their rationale

1. Programmatic fan-out, no mega-agent. Three agents with distinct roles: planner (module decomposition), module_writer (one run per module), consolidator (merge and clarification). The module list is deterministic; running it in an LLM loop would only add risk.
2. The architecture's superiority over full-context is structural, not retrieval. Four guarantees that a single 200,000-token prompt does not provide:
   - The partition invariant is verified in code: the union of the modules' sections is exactly the table of contents. Silent omission by the model is impossible by construction, and detectable.
   - Each module_writer works on a small context: mid-sequence degradation, measured at 20 to 50% on long contexts, is neutralized by the fan-out instead of being suffered.
   - Per-ticket source_ref traceability is a product of the hierarchical traversal.
   - Parallelism and durable resume per module: a crash restarts the affected module, not a full-context read.
   Consequence: never simplify the fan-out on the grounds that a spec fits in the window. The RAG layer is the only one whose value depends on spec size; the fan-out and the invariants are unconditional.
3. Coverage by hierarchical traversal, RAG as a complement. The spec is processed by systematic traversal of its structure (section tree), never by retrieval alone: a section never retrieved is a requirement without a ticket, with no alert. The two-index RAG serves the clarification chat, the agent's cross-cutting validation, and duplicate detection against the existing corpus.
4. The export never trusts the LLM. The CSV is a deterministic API operation that reads validated tickets from the database by job_id. The model cannot alter what a human has validated. The same rule will apply unchanged to the live Jira connector in P1.
5. Idempotence everywhere. section_id = hash of (file fingerprint + heading path), frozen at ingestion. Export fingerprint against double import. task_key per job and per module for durable execution.
6. Strict version pin on pydantic-ai and pydantic-ai-harness: weekly release cadence, reproducibility first. The harness is 0.x: every version bump is tested in staging, the changelog is read at every pin.
7. Models behind LiteLLM aliases. The model ID never appears in application code, only in the gateway config. The current generation model (Claude Sonnet 4.5) is in Legacy status on Bedrock with shutdown announced for April 8, 2027: migrating to its successor must be a config change, not a code change.

## 3. Overview

```mermaid
flowchart TD
  user["User"] --> web["Streamlit (throwaway)"]
  web -->|"REST + polling"| api["FastAPI"]
  api -->|"convert + chunk"| ds["docling-serve (.docx only)"]
  api -->|"jobs, sections, chunks, tickets, exports"| db[("PostgreSQL 17 + pgvector")]
  api -->|"durable runs (pgtask)"| db
  api -->|"agent runs"| agent["Pydantic AI agent module + harness"]
  agent -->|"LLM tool calls"| litellm["LiteLLM Proxy"]
  litellm -->|"generation"| bedrock["Claude via Amazon Bedrock"]
  litellm -->|"embeddings, prefixes, rerank"| bedrock
  api -->|"validated export"| csv["Jira-format CSV (manual import)"]
```

One native harness mechanism carries the clarification need at MVP: AskUser (run interruption, deferred questions, resume via a new correlated run). The requires_approval gate will be required by the live Jira connector in P1. Durable execution relies on pgtask in the same PostgreSQL.

## 4. Services and deployment

| Service | Role | Notes |
|---|---|---|
| web | Streamlit, two screens | Thin HTTP client, no business logic |
| api | FastAPI + Pydantic AI + harness | The FastAPI process hosts the agent, no separate worker at MVP |
| docling-serve | .docx conversion + HybridChunking via API | Dedicated service, structural OOXML backend, no models, small memory footprint |
| db | PostgreSQL 17 (pgvector/pgvector:pg17 image) | App schema (documents, sections, chunks, jobs, drafts, clarifications, tickets, exports) + pgtask tables |
| litellm | LLM gateway | Production: LITELLM_BASE_URL points to it. Local service in dev profile only |

No Redis, no Celery, no queue at MVP: long tasks go through BackgroundTasks and frontend polling. Runs awaiting human validation sleep in the pgtask durable state, not in memory.

Two separate repositories: api and web live independently. In local dev, the compose build contexts ./api and ./web point to the two side-by-side clones; in production, each repository publishes its image and the compose references the published tags.

## 5. Data model

| Table | Key fields | Role |
|---|---|---|
| documents | id, kind (spec, contexte), filename, fingerprint, markdown_path, parsed_metadata | Converted source files. The context corpus is shared across jobs |
| sections | id (stable section_id), document_id, ordinal, heading, level, path, markdown_path, char_count, flags | Table of contents frozen at ingestion; basis of the partition invariants and traceability |
| chunks | id, document_id, ordinal, content, context_prefix, section_id, section_path, embedding vector(1024), tsv tsvector | HybridChunker chunks of all documents, LLM context prefixes, HNSW vector index and GIN full-text index |
| jobs | id, status, run_id, error, created_at, updated_at | Workflow state machine |
| drafts | id, job_id, version, payload JSONB | TicketDraft snapshots, versioned |
| clarifications | id, job_id, question, answer, answered_at | Ambiguity points, human answers |
| tickets | id, job_id, epic_ref, type, title, description, acceptance JSONB, priority, points, include | Tickets extracted from the draft, editable row by row |
| exports | id, job_id, fingerprint, result JSONB | CSV export traceability, basis of the live connector in P1 |

Job states: created, parsing, generating, clarification, review, exporting, done, failed. The job's run_id is the Pydantic AI durable run identifier. The pgtask tables live in the same PostgreSQL, separate schema.

Sharing rule: context documents are indexed once at corpus level and reused by all jobs. The spec is indexed as a complement (cross-cutting searches), its coverage being guaranteed by the hierarchical traversal, not by retrieval.

Agent schemas (app/agent/schemas.py), shared between LLM output, SQLAlchemy models and API responses: Section, Module, ModulePlanList, UserStory, Epic, ModuleDraft, TicketDraft. Assumed duplication on the frontend side (web/models.py), validated by TypeAdapter at every network boundary.

## 6. Agents and orchestration

```mermaid
flowchart TD
  fastapi["FastAPI (code orchestration)"] -->|"durable run"| planner["Planner, output ModulePlanList"]
  fastapi -->|"fan-out asyncio.gather + Semaphore"| writers["N x module_writer, one run per module"]
  fastapi -->|"durable run"| consolidator["Consolidator, output TicketDraft"]
  planner -->|"persisted plan"| planstore[("PostgresPlanStore")]
  consolidator -->|"cross-cutting search"| rag["search_context, two indexes"]
  consolidator -->|"AskUser, 1 to 10 questions"| human["Human wait"]
  planner --> workspace["Workspace + FileSystem (spec markdown)"]
  writers --> workspace
```

Harness capabilities used:

- FileSystem + LocalWorkspace: bounded read access to the spec workspace (read, list, search), confinement to root_dir. Agents read the per-section markdown, never the full spec.
- Planning + PostgresPlanStore: the module plan persists across runs and resumes. It is the job's progress board and the completeness criterion.
- ToolBudgets and UsageLimits: per-run anti-loop guard, independent of cost.
- AskUser (answerer=None): the consolidator asks its questions inside the deferred run. The resume is a new run correlated by conversation_id, never a reuse of the paused run_id. Wiring via HandleDeferredToolCalls.
- SubAgents: reserved for spot reviews during consolidation (isolated context, budget per delegation). Module generation remains a programmatic fan-out.
- Durable execution: StepPersistence via pgtask, behind the single durable_run interface with a fallback (idempotent replay from job state). If pgtask fails, one class changes, not the application.

## 7. Spec processing and RAG

Three-pass pipeline:

1. Plan: table of contents extracted from the Docling tree, passed to the planner to build the module list. Partition invariant verified in code immediately after the run.
2. Generation: one module_writer run per module, module sections as input, ModuleDraft as output. Traceability invariant verified in code. Module failure: three attempts, then the module is marked failed, the fan-out continues, report at consolidation.
3. Consolidation: Epic merge, duplicate and dependency detection, ambiguity compilation, assisted by search_context on both indexes.

RAG, two indexes in the same PostgreSQL:

- Context corpus: primary use (generation enrichment, duplicate detection against existing material).
- Spec chunks: complementary use (cross-cutting searches, inter-module consistency, chat).
- Ingestion: full contextual retrieval. Each chunk carries an LLM-written context prefix (50 to 100 tokens), concatenated before embedding AND before full-text indexing (contextual embeddings and contextual BM25). Measured retrieval failure reduction: 49%, up to 67% with reranking (Anthropic, contextual retrieval).
- Hybrid search in a single SQL query: vector scoring (cosine, HNSW) + full text (tsvector, GIN), RRF fusion. Exact identifiers pass BM25, never vector-only.
- Reranking of top candidates via the LiteLLM /rerank endpoint (Cohere format), planned for P1, activatable from P0 if the gateway already exposes it.
- Agent side: retrieval as a tool. The agent calls search_context when it needs to, refines its query based on results, can re-read the full section of a found chunk, within a harness-bounded tour budget.
- Guardrail: an empty retrieval response is never proof that a section says nothing. It is an alert that triggers a re-read, not a conclusion.

## 8. Human loop

End-to-end sequence:

```mermaid
sequenceDiagram
  participant U as User
  participant S as Streamlit
  participant A as FastAPI
  participant D as Pydantic AI Agent
  U->>S: Uploads spec + context documents
  S->>A: POST /documents
  A->>A: docling-serve, sections, chunks, embeddings
  U->>S: Creates the job
  S->>A: POST /jobs
  A->>D: plan, module fan-out, consolidation
  D-->>A: AskUser, ambiguities detected
  A-->>S: clarification status + questions
  U->>S: Answers the ambiguity points
  S->>A: POST /jobs/{id}/clarifications
  A->>D: deferred run resume
  D-->>A: final draft validated against schema
  A-->>S: review status + ticket grid
  U->>S: Edits, excludes, includes tickets
  S->>A: PATCH /tickets/{id}
  U->>S: Launches the export
  S->>A: POST /jobs/{id}/export
  A-->>S: CSV + fingerprint
  U->>S: Imports the CSV into Jira manually
```

Up to two clarification rounds; the remaining ambiguities are written into the draft and flagged in the review state. Editing always goes through the database (PATCH), the grid remains a display artifact. The export reads included tickets from the database, generates a UTF-8 CSV with BOM (the Jira import assistant otherwise misinterprets accents), both Epic Name / Epic Link / Parent columns emitted, sha256 fingerprint in the filename and in the table.

## 9. API contract

| Method | Endpoint | Role |
|---|---|---|
| POST | /documents | Multipart upload (.docx), docling-serve conversion, RAG ingestion, returns sections |
| POST | /ask | Natural-language question on the spec or corpus, answer cited by section path |
| POST | /jobs | Job creation (spec, context documents, options), run_id initialized |
| GET | /jobs/{id} | Status, progress, error if any |
| GET | /jobs/{id}/draft | Latest TicketDraft |
| GET | /jobs/{id}/clarifications | Pending questions |
| POST | /jobs/{id}/clarifications | Answers, deferred run resume |
| PATCH | /tickets/{id} | Ticket edit |
| PATCH | /jobs/{id}/draft | Global edits (priorities, attachment) |
| POST | /jobs/{id}/export | CSV generation, idempotent by fingerprint |
| GET | /exports/{id}/csv | Download, fingerprint in the name |
| GET | /exports/{id} | Export metadata, prior identical exports |

Constraints for the future React: stateless endpoints (the job is the central resource), pure JSON, progress by polling. The React migration will add the AG-UI event channel (interrupt/resume, progress) without changing these semantics. No authentication at MVP; to reintroduce before any sharing, decision endpoints first.

## 10. Frontend

P0: throwaway Streamlit, two screens. Screen 1: multi-file upload, job creation, clarification questions. Screen 2: st.data_editor as editing grid (title, priority, points, inclusion), type column frozen, st.chat_message for clarification, CSV export with fingerprint displayed and duplicate-export warning. The frontend holds only the session token and the current job ID.

Typing: duplicated pydantic schemas (web/models.py), propagated in the same PR as any contract change, TypeAdapter validation on every incoming response, PATCH requests built from models, never from the raw dataframe. Web dependencies: streamlit, httpx, pydantic. P2: React via the AG-UI adapter, TypeScript types generated from openapi.json.

## 11. Observability

Langfuse, already configured in production: Pydantic AI run traces (wrapped OpenAI client or OpenTelemetry), costs, tool calls. The traces also serve the acceptance tests (per-run context isolation, prompt volume). In P1: datasets fed from real runs via annotation queues, prompt experiments in CI/CD, LLM-as-judge on ticket quality. Native alternative available: Logfire, one line of config, no design change.

## 12. Phasing

P0, MVP: full pipeline, single PostgreSQL database (app + pgtask + pgvector), Streamlit frontend, contextual retrieval at ingestion, RRF hybrid search, CSV export. Rerank optional if the gateway exposes it.

P1, hardening: live Jira connector (jira_create tool behind requires_approval, database read by job_id, mapping locked at job creation, dry run then transactional push), reranker on hybrid search candidates if not done in P0, Langfuse evaluations, archived pgtask record cleanup, Atlassian MCP server for read-only Confluence, docling-serve batch in a separate worker if specs grow, controlled pydantic-ai and harness version bumps, migration of the generation model alias before the announced Bedrock shutdown (April 8, 2027).

P2, React: React frontend via the AG-UI adapter, types generated from openapi.json, rich editing components, live conversational clarification.

## 13. Risks and watchpoints

- Generation model Legacy on Bedrock: shutdown announced April 8, 2027. The LiteLLM alias makes the migration painless; the date must go on the P1 calendar.
- Jira mapping (P1): epic name, parent field and priorities are project-dependent. Systematic dry run, created keys logged as they go for clean resume.
- Double import (MVP): the CSV has no protection on the Jira side. The fingerprint is the only guard; the UI must surface it before every import.
- pgtask, the least battle-tested brick: single durable_run interface, two implementations (pgtask, idempotent replay from job state). Re-evaluate DBOS or Temporal without changing application code if dormant-run volume grows.
- pydantic-ai release cadence: weekly, breaking notes at every version. Strict pin, changelog read, systematic staging.
- Anti-loop guard: tour cap per job, independent of cost. An agent looping on clarifications is a quality bug; the cap turns it into a clean, measurable failure.
- Formats: .docx only, input validation, explicit rejection. If PDFs return: OCR, dedicated route, associated model resources (docling-serve then goes to ~4 GB RAM and a model cache volume).
- Never trust LLM arguments for export or Jira writes: the job_id → database read pattern must appear in the acceptance tests.

## 14. References

- Pydantic AI Harness: https://pydantic.dev/docs/ai/harness/
- Harness, Planning: https://pydantic.dev/docs/ai/harness/planning/
- Harness, FileSystem: https://pydantic.dev/docs/ai/harness/filesystem/
- Harness, Subagents: https://pydantic.dev/docs/ai/harness/subagents/
- Harness, AskUser: https://pydantic.dev/docs/ai/harness/ask-user/
- Harness, ToolBudgets: https://pydantic.dev/docs/ai/harness/tool-budgets/
- Deferred tools: https://pydantic.dev/docs/ai/tools-toolsets/deferred-tools/
- HandleDeferredToolCalls: https://pydantic.dev/docs/ai/capabilities/handle-deferred-tool-calls/
- Durable execution: https://pydantic.dev/docs/ai/capabilities/durable_execution/overview/
- Contextual retrieval (Anthropic): https://www.anthropic.com/research/contextual-retrieval
- Docling, RAG and chunking guide: https://docling.org/rag/
- docling-serve: https://github.com/docling-project/docling-serve
- Titan Text Embeddings V2 (AWS): https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-amazon-titan-text-embeddings-v2.html
- LiteLLM, /rerank: https://docs.litellm.ai/docs/rerank
- LiteLLM Proxy: https://docs.litellm.ai/docs/proxy/user_keys
- pgtask: https://pypi.org/project/pgtask/
- Claude deprecations: https://platform.claude.com/docs/en/about-claude/model-deprecations