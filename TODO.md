# TODO

Roadmap from MVP to the full architecture (global architecture + technical
reference). Done items stay as a record; planned items are in priority
order. Deviations taken for the MVP are recorded here too.

## Done

- [x] Verification checklist, technical reference section 12 items 1-8
      (results and dated notes in section 16).
- [x] Schemas + partition/traceability invariants, acceptance tests 1 and 6,
      deterministic, no LLM.
- [x] Monorepo; single synchronous route POST /generate (.docx -> tickets).
- [x] Sections ingestion: docling-serve v1.41.0 /v1/convert/file (JSON
      md_content), markdown -> stable section ids (sha256 of fingerprint +
      heading path).
- [x] Section parsing degrades instead of failing, by default (technical
      reference 16.6): configured heading levels, then any heading level 1-6,
      then synthetic "Part N" blocks of INGEST_BLOCK_MAX_CHARS characters.
      A spec converted without Word heading styles is planned instead of
      rejected with "no sections found"; the blocks tile the document, so
      partition and traceability are unchanged.
- [x] Pipeline: planner (ModulePlanList, partition-checked, 3 attempts) ->
      writer fan-out (Semaphore, traceability-checked, failed modules do not
      block) -> consolidator (tool-call accumulation, full-TOC traceability
      check).
- [x] Run persistence (credits rule): every run saved progressively to
      RUNS_DIR (binded ./runs): request, spec.md, sections, plan,
      drafts/{module}.json, result.json, error.json with the failing stage.
      The response carries run_dir. Audit from disk, never by re-running.
- [x] Local testing on the personal Mistral account through the LiteLLM
      aliases (sonnet -> mistral-large-2512); invariants green on every
      archived run. Record corrected 2026-12-03: this entry used to claim an
      e2e run of 7 sections / 7 modules / 35 epics / 110 stories, which
      nothing in ./runs supports. What is archived: 2026-12-02, 33 sections
      -> 24 epics / 86 stories and 25 epics / 94 stories (before the
      section-dedup fix), then 24 sections -> 22 epics / 63 stories (after
      it); 2026-12-03, 22 epics / 54 stories twice, plus two runs that died
      at the fan-out before it was made fault-tolerant.

## Next: ticket quality

- [ ] Keep development conventions out of the tickets. Three prompt
      revisions did not stop section 9.2 (Python 3.12, strict typing,
      Pydantic AI only, gateway aliases) from becoming P1 stories, nor the
      audit rule of 9.3 from inventing a "prevent duplicate runs" feature
      (runs/20261203T093920032Z_8bc1ee855ebe and
      runs/20261203T094307956Z_8bc1ee855ebe). Fix it in the schema,
      not in the prose: add `constraints: list[str]` to ModuleDraft and
      TicketDraft, have the writer park non-product rules there instead of
      in `stories`, and display them beside the ambiguities in the web UI.
      The sections stay in the plan, so the partition invariant (union =
      table of contents) is untouched and those sentences still reach the
      product owner.

## Next: persistence

- [ ] PostgreSQL via SQLAlchemy async + pgvector (re-add sqlalchemy,
      asyncpg, pgvector to the lock; the compose db service is ready).
- [ ] Tables: documents, sections, jobs, drafts, clarifications, tickets,
      exports (global architecture section 5).
- [ ] Chunks and two-index RAG: /v1/chunk/hybrid/file (structured chunks,
      num_tokens, headings; no DS markers on v1.41.0), embedding vector(1024)
      via titan-embed (dimensions=1024, normalize=true), contextual prefixes
      (haiku, max_tokens=80, Semaphore(8), cap 2000), HNSW cosine + GIN
      tsvector over context_prefix + content (contextual BM25), RRF hybrid
      search (k=60, top_k=8).
- [ ] Jobs and asynchronous route: POST returns a job id, GET /jobs/{id} for
      status (replaces the synchronous MVP route when the pipeline gets long
      enough to need it).
- [ ] Acceptance tests 7 (exact identifier found by full text) and 8
      (contextual retrieval measured against no-prefix baseline).

## Later: hardening (architecture P1)

- [ ] Durable runs: PGTaskDurability (pydantic-ai-harness[pgtask]), our
      durable_run(agent, prompt, task_key) wrapper, task_key per phase
      (job:{id}:plan, job:{id}:module:{module_id}, job:{id}:consolidate),
      fallback by idempotent replay from job state. Acceptance test 3.
- [ ] Clarification loop: AskUser(answerer=None), run paused on
      DeferredToolRequests, resume as a new run correlated by
      conversation_id (never reuse the paused run_id), endpoint
      POST /jobs/{id}/clarifications, max 2 rounds. Acceptance test 4.
- [ ] Plan store: Planning(store=PostgresPlanStore(asyncpg pool)) for the
      module progress board and crash resume.
- [ ] Agents read sections through LocalWorkspace + FileSystem (bounded
      read access, per-section markdown files) instead of inline prompts,
      when specs get too large for prompt-only input. Acceptance test 2.
- [ ] ToolBudgets(total=40) on the consolidator's future search_context tool;
      acceptance test 5.
- [ ] CSV export: deterministic, read from the database by job_id (never LLM
      arguments), UTF-8 BOM, Epic Name / Epic Link / Parent columns,
      sha256 fingerprint idempotence.
- [ ] Live Jira connector behind requires_approval, dry run then push.
- [ ] Rerank via LiteLLM /rerank (top_n=8 over 20 RRF candidates), if the
      gateway exposes it.
- [ ] Langfuse tracing (already configured in production).

## Frontend

- [ ] P0 throwaway Streamlit (upload, generation result grid, ambiguity
      display) or jump directly to P2 React via AG-UI with types generated
      from openapi.json.

## Watch

- [ ] Bedrock verification (technical reference section 12, items 5 and 6)
      still pending: no AWS access in the test environment. Local testing
      runs on a personal Mistral account through the same LiteLLM aliases
      (sonnet -> mistral-large-2512, haiku -> mistral-small-2603,
      titan-embed -> mistral-embed, all verified live 2026-12-02;
      mistral-embed returns exactly 1024 dimensions). Swapping to Bedrock
      is a litellm/config.yaml change only.
- [ ] Generation model (Claude Sonnet 4.5) is Legacy on Bedrock, shutdown
      announced 2027-04-08: migrate the `sonnet` alias target before then
      (gateway config change only).
- [ ] pydantic-ai releases weekly: read the changelog at every bump, test in
      staging before landing a new pin.
