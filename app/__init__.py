"""FastAPI application: ticket generator API.

Phases, per the technical reference implementation order:
  1. Schemas and partition invariants (no LLM)         [this iteration]
  2. Phase 0 ingestion (docling-serve, pgvector)       [app/ingest]
  3. Planner, module_writer fan-out, consolidator      [app/agent]
  4. Clarification (AskUser) and CSV export
"""
