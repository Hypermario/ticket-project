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


class RunStore:
    """Filesystem layout: {runs_dir}/{timestamp}_{fingerprint12}/
    request.json, spec.md, sections.json, plan.json, drafts/{module}.json,
    result.json, error.json."""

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

    def save_request(self, filename: str, fingerprint: str, model_alias: str) -> None:
        meta = RunMeta(
            filename=filename,
            fingerprint=fingerprint,
            model_alias=model_alias,
            started_at=datetime.now(timezone.utc).isoformat(),
        )
        self._write("request.json", meta.model_dump_json(indent=2))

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
        self._write("result.json", result.model_dump_json(indent=2))

    def save_error(self, stage: str, exc: Exception) -> None:
        error = RunError(stage=stage, error=str(exc))
        self._write("error.json", error.model_dump_json(indent=2))

    def _write(self, name: str, payload: str) -> None:
        (self.dir / name).write_text(payload, encoding="utf-8")

    def elapsed_s(self) -> float:
        return time.monotonic() - self._started
