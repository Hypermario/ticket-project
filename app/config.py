"""Application settings, technical reference section 3.

Every value is overridable through environment variables; the defaults are
the ones fixed by the technical reference. Only LiteLLM aliases are used
here; provider routing lives in litellm/config.yaml.
"""

from __future__ import annotations

from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # LiteLLM gateway (OpenAI-compatible endpoint)
    litellm_base_url: str = "http://litellm:4000/v1"
    litellm_api_key: str = ""
    model_name: str = "mistral-5-nano"  # LiteLLM generation alias
    embedding_model: str = "titan-embed"  # embeddings alias
    embedding_dim: int = 1024  # must equal the dimensions passed at call time

    # docling-serve
    docling_serve_url: str = "http://docling-serve:5001"
    ingest_to_format: str = "md"
    ingest_chunking_max_tokens: int = 256  # technical reference 4.2
    ingest_chunking_merge_peers: bool = True
    ingest_section_min_level: int = 2  # level 1 is the document title
    ingest_section_max_level: int = 3
    ingest_block_max_chars: int = 3000  # synthetic blocks, see app/ingest/sections.py
    ingest_fts_config: str = "french"
    ingest_embedding_batch_size: int = 64
    ingest_contextual_prefix: bool = True
    ingest_contextual_prefix_model: str = "haiku"
    ingest_contextual_prefix_max_chunks: int = 2000
    ingest_max_concurrent_prefixes: int = 8

    # Generation fan-out
    max_concurrent_modules: int = 4
    writer_request_limit: int = 100  # Cap for the writer's small tool-call steps
    consolidator_request_limit: int = 200  # Cap for consolidation tool-call steps

    # Run persistence: every run is saved once, audited from disk afterwards
    runs_dir: Path = Path("runs")

    # Persistence and workspace (later phases)
    database_url: str = "postgresql+asyncpg://app:app@db:5432/tickets"
    specs_dir: Path = Path("/data/specs")


settings = Settings()
