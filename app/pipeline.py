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
from collections.abc import AsyncIterable
from dataclasses import dataclass
from typing import TypeVar

from fastapi import UploadFile
from pydantic_ai import Agent, AgentStreamEvent, ModelRetry, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior
from pydantic_ai.usage import RunUsage, UsageLimits

from app.agent import prompts
from app.agent.invariants import (
    PartitionError,
    TraceabilityError,
    check_partition,
    check_traceability,
)
from app.agent.models import make_model, make_model_settings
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

DepsT = TypeVar("DepsT")
MAX_OUTPUT_RETRIES = 2  # One initial attempt plus two retries.


class PipelineError(RuntimeError):
    """Clean pipeline failure, safe to return as an HTTP detail."""


@dataclass(frozen=True)
class PlannerDeps:
    sections: tuple[Section, ...]


@dataclass(frozen=True)
class TraceabilityDeps:
    section_ids: tuple[str, ...]


async def _drain_events(
    _ctx: RunContext[DepsT], events: AsyncIterable[AgentStreamEvent]
) -> None:
    """Use streamed model requests while retaining agent.run()'s retry graph.

    The pinned run_stream() cannot retry output validators. Draining the events
    is intentional: POST /generate remains synchronous for its caller.
    """
    async for _ in events:
        pass


def _output_rejection(stage: str, exc: UnexpectedModelBehavior) -> PipelineError:
    reason = exc.__cause__ or exc
    return PipelineError(f"{stage}: model output rejected: {reason}")


def make_planner() -> Agent[PlannerDeps, ModulePlanList]:
    planner = Agent(
        make_model(settings.model_name),
        output_type=ModulePlanList,
        deps_type=PlannerDeps,
        system_prompt=prompts.PLANNER_SYSTEM,
        model_settings=make_model_settings(),
        retries=MAX_OUTPUT_RETRIES,
    )

    @planner.output_validator
    def validate_partition(
        ctx: RunContext[PlannerDeps], plan: ModulePlanList
    ) -> ModulePlanList:
        try:
            check_partition(plan, ctx.deps.sections)
        except PartitionError as exc:
            raise ModelRetry(str(exc)) from exc
        return plan

    return planner


def make_writer() -> Agent[TraceabilityDeps, ModuleDraft]:
    writer = Agent(
        make_model(settings.model_name),
        output_type=ModuleDraft,
        deps_type=TraceabilityDeps,
        system_prompt=prompts.WRITER_SYSTEM,
        model_settings=make_model_settings(),
        retries=MAX_OUTPUT_RETRIES,
    )

    @writer.output_validator
    def validate_traceability(
        ctx: RunContext[TraceabilityDeps], draft: ModuleDraft
    ) -> ModuleDraft:
        try:
            check_traceability(draft, ctx.deps.section_ids)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        return draft

    return writer


def make_consolidator() -> Agent[TraceabilityDeps, TicketDraft]:
    consolidator = Agent(
        make_model(settings.model_name),
        output_type=TicketDraft,
        deps_type=TraceabilityDeps,
        system_prompt=prompts.CONSOLIDATOR_SYSTEM,
        model_settings=make_model_settings(),
        retries=MAX_OUTPUT_RETRIES,
    )

    @consolidator.output_validator
    def validate_traceability(
        ctx: RunContext[TraceabilityDeps], draft: TicketDraft
    ) -> TicketDraft:
        try:
            check_traceability(draft, ctx.deps.section_ids)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        return draft

    return consolidator


async def run_planner(
    planner: Agent[PlannerDeps, ModulePlanList],
    sections: list[Section],
    store: RunStore,
) -> ModulePlanList:
    """Stream the planner request; partition failures use ModelRetry."""
    usage = RunUsage()
    try:
        result = await planner.run(
            prompts.toc_prompt(sections),
            deps=PlannerDeps(tuple(sections)),
            usage_limits=UsageLimits(request_limit=20),
            usage=usage,
            event_stream_handler=_drain_events,
        )
        return result.output
    except UnexpectedModelBehavior as exc:
        raise _output_rejection("planner", exc) from exc
    finally:
        store.record_usage("plan", usage)


async def run_writer(
    writer: Agent[TraceabilityDeps, ModuleDraft],
    module: Module,
    sections: list[Section],
    store: RunStore,
) -> ModuleDraft:
    """Stream one module request; traceability failures use ModelRetry."""
    by_id = {s.section_id: s for s in sections}
    module_sections = [by_id[sid] for sid in module.sections if sid in by_id]
    usage = RunUsage()
    try:
        result = await writer.run(
            prompts.writer_prompt(module, module_sections),
            deps=TraceabilityDeps(tuple(module.sections)),
            usage_limits=UsageLimits(request_limit=30),
            usage=usage,
            event_stream_handler=_drain_events,
        )
        return result.output
    except UnexpectedModelBehavior as exc:
        raise _output_rejection(f"module_writer {module.module_id}", exc) from exc
    finally:
        store.record_usage(f"module:{module.module_id}", usage)


async def run_consolidator(
    consolidator: Agent[TraceabilityDeps, TicketDraft],
    drafts: list[ModuleDraft],
    sections: list[Section],
    store: RunStore,
) -> TicketDraft:
    """Stream consolidation and check traceability against the full TOC."""
    all_ids = [s.section_id for s in sections]
    drafts_json = [d.model_dump_json() for d in drafts]
    usage = RunUsage()
    try:
        result = await consolidator.run(
            prompts.consolidator_prompt(drafts_json),
            deps=TraceabilityDeps(tuple(all_ids)),
            usage_limits=UsageLimits(request_limit=20),
            usage=usage,
            event_stream_handler=_drain_events,
        )
        return result.output
    except UnexpectedModelBehavior as exc:
        raise _output_rejection("consolidator", exc) from exc
    finally:
        store.record_usage("consolidate", usage)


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
                "no sections found: the converted specification is empty"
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
