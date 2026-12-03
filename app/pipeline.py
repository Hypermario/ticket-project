"""The MVP pipeline, one synchronous call: .docx -> TicketDraft.

  upload -> docling-serve (markdown) -> sections -> planner (ModulePlanList,
  partition-checked) -> module_writer per module (fan-out, traceability-
  checked) -> consolidator (TicketDraft, traceability-checked).

Simple by design: no database, no durable runs, no RAG, no clarification
round (ambiguities are compiled into the draft, not asked). Those live on
the roadmap (TODO.md). The two structural guarantees from the architecture
stay, because they are cheap and they are the point of the fan-out.
"""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import Sequence

from fastapi import UploadFile
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.messages import ModelMessage
from pydantic_ai.usage import RunUsage, UsageLimits

from app.agent import prompts
from app.agent.invariants import (
    PartitionError,
    TraceabilityError,
    check_partition,
    check_traceability,
)
from app.agent.models import make_model
from app.agent.schemas import (
    GenerateResponse,
    Module,
    ModuleDraft,
    ModulePlanList,
    Section,
    TicketDraft,
)
from app.config import settings
from app.ingest.convert import DoclingServeClient
from app.ingest.sections import parse_sections
from app.runs import RunStore

MAX_ATTEMPTS = 3


class PipelineError(RuntimeError):
    """Clean pipeline failure, safe to return as an HTTP detail."""


def make_planner() -> Agent[None, ModulePlanList]:
    return Agent(
        make_model(settings.model_name),
        output_type=ModulePlanList,
        system_prompt=prompts.PLANNER_SYSTEM,
    )


def make_writer() -> Agent[None, ModuleDraft]:
    return Agent(
        make_model(settings.model_name),
        output_type=ModuleDraft,
        system_prompt=prompts.WRITER_SYSTEM,
    )


def make_consolidator() -> Agent[None, TicketDraft]:
    return Agent(
        make_model(settings.model_name),
        output_type=TicketDraft,
        system_prompt=prompts.CONSOLIDATOR_SYSTEM,
    )


async def run_planner(
    planner: Agent[None, ModulePlanList], sections: list[Section], store: RunStore
) -> ModulePlanList:
    """Planner with the partition invariant enforced in code, retry capped."""
    history: Sequence[ModelMessage] | None = None
    prompt = prompts.toc_prompt(sections)
    error = "unknown"
    for _attempt in range(MAX_ATTEMPTS):
        usage = RunUsage()
        try:
            result = await planner.run(
                prompt,
                message_history=history,
                usage_limits=UsageLimits(request_limit=20),
                usage=usage,
            )
        except UnexpectedModelBehavior as exc:
            raise PipelineError(f"planner: model output rejected: {exc}") from exc
        finally:
            store.record_usage("plan", usage)
        try:
            check_partition(result.output, sections)
            return result.output
        except PartitionError as exc:
            error = str(exc)
            history = result.all_messages()
            prompt = prompts.partition_retry_prompt(sections, error)
    raise PipelineError(
        f"planner: partition invariant violated after {MAX_ATTEMPTS} attempts: {error}"
    )


async def run_writer(
    writer: Agent[None, ModuleDraft],
    module: Module,
    sections: list[Section],
    store: RunStore,
) -> ModuleDraft:
    """module_writer for one module, traceability enforced in code."""
    by_id = {s.section_id: s for s in sections}
    module_sections = [by_id[sid] for sid in module.sections if sid in by_id]
    history: Sequence[ModelMessage] | None = None
    prompt = prompts.writer_prompt(module, module_sections)
    error = "unknown"
    for _attempt in range(MAX_ATTEMPTS):
        usage = RunUsage()
        try:
            result = await writer.run(
                prompt,
                message_history=history,
                usage_limits=UsageLimits(request_limit=30),
                usage=usage,
            )
        except UnexpectedModelBehavior as exc:
            raise PipelineError(
                f"module_writer {module.module_id}: model output rejected: {exc}"
            ) from exc
        finally:
            store.record_usage(f"module:{module.module_id}", usage)
        try:
            check_traceability(result.output, module.sections)
            return result.output
        except TraceabilityError as exc:
            error = str(exc)
            history = result.all_messages()
            prompt = prompts.traceability_retry_prompt(module.sections, error)
    raise PipelineError(
        f"module_writer {module.module_id}: traceability violated after "
        f"{MAX_ATTEMPTS} attempts: {error}"
    )


async def run_consolidator(
    consolidator: Agent[None, TicketDraft],
    drafts: list[ModuleDraft],
    sections: list[Section],
    store: RunStore,
) -> TicketDraft:
    """Consolidation with the final traceability check against the full TOC."""
    all_ids = [s.section_id for s in sections]
    drafts_json = [d.model_dump_json() for d in drafts]
    history: Sequence[ModelMessage] | None = None
    prompt = prompts.consolidator_prompt(drafts_json)
    error = "unknown"
    for _attempt in range(MAX_ATTEMPTS):
        usage = RunUsage()
        try:
            result = await consolidator.run(
                prompt,
                message_history=history,
                usage_limits=UsageLimits(request_limit=20),
                usage=usage,
            )
        except UnexpectedModelBehavior as exc:
            raise PipelineError(
                f"consolidator: model output rejected: {exc}"
            ) from exc
        finally:
            store.record_usage("consolidate", usage)
        try:
            check_traceability(result.output, all_ids)
            return result.output
        except TraceabilityError as exc:
            error = str(exc)
            history = result.all_messages()
            prompt = prompts.consolidate_retry_prompt(error)
    raise PipelineError(
        f"consolidator: traceability violated after {MAX_ATTEMPTS} attempts: {error}"
    )


def _fingerprint(spec: UploadFile) -> str:
    h = hashlib.sha256()
    spec.file.seek(0)
    while block := spec.file.read(1024 * 1024):
        h.update(block)
    spec.file.seek(0)
    return h.hexdigest()


def validate_docx(spec: UploadFile) -> None:
    name = (spec.filename or "").lower()
    if not name.endswith(".docx"):
        raise PipelineError(
            f"format not allowed ({spec.filename or 'unnamed'}): only .docx is accepted"
        )


async def generate(spec: UploadFile) -> GenerateResponse:
    """The whole pipeline, start to result, in one call.

    Everything is saved to the run store as it happens (RUNS_DIR): the
    converted markdown, the sections, the plan, each module draft, the
    final result, and the stage that failed if anything fails. Debug and
    audit from the saved run, never by re-running the pipeline.
    """
    validate_docx(spec)
    fingerprint = _fingerprint(spec)

    store = RunStore(settings.runs_dir, fingerprint)
    store.save_request(
        filename=spec.filename or "?",
        fingerprint=fingerprint,
        model_alias=settings.model_name,
    )
    stage = "convert"
    try:
        markdown = await DoclingServeClient().convert(spec)
        store.save_markdown(markdown)

        stage = "sections"
        sections = parse_sections(markdown, fingerprint)
        store.save_sections(sections)
        if not sections:
            raise PipelineError(
                "no sections found: the specification has no headings between "
                f"levels {settings.ingest_section_min_level} and "
                f"{settings.ingest_section_max_level}"
            )

        stage = "plan"
        plan = await run_planner(make_planner(), sections, store)
        store.save_plan(plan)

        stage = "modules"
        warnings: list[str] = []
        failed_modules: list[str] = []
        sem = asyncio.Semaphore(settings.max_concurrent_modules)
        writer = make_writer()

        async def one_module(module: Module) -> ModuleDraft | None:
            async with sem:
                try:
                    draft = await run_writer(writer, module, sections, store)
                    store.save_draft(draft)
                    return draft
                except PipelineError as exc:
                    failed_modules.append(module.module_id)
                    warnings.append(str(exc))
                    return None

        drafts = [
            d
            for d in await asyncio.gather(*(one_module(m) for m in plan.modules))
            if d is not None
        ]
        if not drafts:
            raise PipelineError(f"all module_writer runs failed: {'; '.join(warnings)}")

        stage = "consolidate"
        draft = await run_consolidator(make_consolidator(), drafts, sections, store)
    except Exception as exc:
        store.save_error(stage, exc)
        raise

    if failed_modules:
        warnings.append(
            "modules left out of the consolidation: " + ", ".join(failed_modules)
        )
    result = GenerateResponse(
        fingerprint=fingerprint,
        sections=sections,
        modules=[m.module_id for m in plan.modules],
        failed_modules=failed_modules,
        warnings=warnings,
        draft=draft,
        run_dir=str(store.dir),
    )
    store.save_result(result)
    return result
