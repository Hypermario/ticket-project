"""Run persistence: every pipeline run is saved to disk, once and for all.

Model calls cost money: once a run is saved it can be inspected, audited
and replayed from the artifacts without ever re-running the pipeline.
The store is progressive (request, markdown, sections, plan, each module
draft, then the final result): a failed run still leaves everything that
happened before the failure.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, TypeAdapter
from pydantic_ai.usage import RunUsage

from app.agent.schemas import GenerateResponse, ModuleDraft, ModulePlanList, Section

_SectionsAdapter: TypeAdapter[list[Section]] = TypeAdapter(list[Section])
_DraftsAdapter: TypeAdapter[list[ModuleDraft]] = TypeAdapter(list[ModuleDraft])


class RunMeta(BaseModel):
    """What was run, with which alias, and how long it took."""

    filename: str
    fingerprint: str
    model_alias: str
    started_at: str
    duration_s: float | None = None


class RunError(BaseModel):
    """The stage that failed and why."""

    stage: str
    error: str


class StageUsage(BaseModel):
    """Model calls of one pipeline stage (plan, module:<id>, consolidate):
    attempts and token counts, summed over the retries."""

    attempts: int = 0
    requests: int = 0
    input_tokens: int = 0
    output_tokens: int = 0


_UsageAdapter: TypeAdapter[dict[str, StageUsage]] = TypeAdapter(dict[str, StageUsage])


class RunStore:
    """Filesystem layout: {runs_dir}/{timestamp}_{fingerprint12}/
    request.json, spec.md, sections.json, plan.json, drafts/{module}.json,
    usage.json, result.json, error.json."""

    def __init__(self, root: Path, fingerprint: str) -> None:
        now = datetime.now(timezone.utc)
        stamp = now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"
        base = root / f"{stamp}_{fingerprint[:12]}"
        self.dir = base
        suffix = 1
        while self.dir.exists():
            suffix += 1
            self.dir = root / f"{base.name}_{suffix}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self._started = time.monotonic()
        self._meta: RunMeta | None = None
        self._usage: dict[str, StageUsage] = {}

    def save_request(self, filename: str, fingerprint: str, model_alias: str) -> None:
        self._meta = RunMeta(
            filename=filename,
            fingerprint=fingerprint,
            model_alias=model_alias,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        self._write_request()

    def record_usage(
        self, stage: str, usage: RunUsage, *, attempts: int = 1
    ) -> None:
        """Save one agent run's accumulated usage, including native retries.

        Attempts are explicit because a transport failure can happen before
        RunUsage records a request.
        """
        total = self._usage.setdefault(stage, StageUsage())
        total.attempts += attempts
        total.requests += usage.requests
        total.input_tokens += usage.input_tokens
        total.output_tokens += usage.output_tokens
        self._write("usage.json", _UsageAdapter.dump_json(self._usage, indent=2).decode())

    def save_markdown(self, markdown: str) -> None:
        (self.dir / "spec.md").write_text(markdown, encoding="utf-8")

    def save_sections(self, sections: list[Section]) -> None:
        self._write("sections.json", _SectionsAdapter.dump_json(sections, indent=2).decode())

    def save_plan(self, plan: ModulePlanList) -> None:
        self._write("plan.json", plan.model_dump_json(indent=2))

    def save_draft(self, draft: ModuleDraft) -> None:
        drafts = self.dir / "drafts"
        drafts.mkdir(exist_ok=True)
        (drafts / f"{draft.module_id}.json").write_text(
            draft.model_dump_json(indent=2), encoding="utf-8"
        )

    def save_result(self, result: GenerateResponse) -> None:
        self._close()
        self._write("result.json", result.model_dump_json(indent=2))

    def save_error(self, stage: str, exc: Exception) -> None:
        self._close()
        error = RunError(stage=stage, error=str(exc))
        self._write("error.json", error.model_dump_json(indent=2))

    def _close(self) -> None:
        """The run is over: write the duration back into request.json."""
        if self._meta is None:
            return
        self._meta.duration_s = round(time.monotonic() - self._started, 3)
        self._write_request()

    def _write_request(self) -> None:
        if self._meta is not None:
            self._write("request.json", self._meta.model_dump_json(indent=2))

    def _write(self, name: str, payload: str) -> None:
        (self.dir / name).write_text(payload, encoding="utf-8")
