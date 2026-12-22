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
from dataclasses import dataclass, field

from fastapi import UploadFile
from pydantic_ai import Agent, ModelRetry, RunContext
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.usage import RunUsage, UsageLimits

from app.agent import prompts
from app.agent.invariants import (
    PartitionError,
    TraceabilityError,
    check_partition,
    check_story_traceability,
    check_traceability,
)
from app.agent.models import make_model
from app.agent.schemas import (
    Ambiguity,
    ConsolidatorCompletion,
    Epic,
    EpicInput,
    GenerateResponse,
    Module,
    ModuleDraft,
    ModulePlanList,
    Section,
    TicketDraft,
    UserStory,
    WriterCompletion,
)
from app.config import settings
from app.ingest.convert import DoclingServeClient
from app.ingest.sections import parse_sections
from app.runs import RunStore

MAX_OUTPUT_RETRIES = 2  # One initial attempt plus two retries.


class PipelineError(RuntimeError):
    """Clean pipeline failure, safe to return as an HTTP detail."""


@dataclass(frozen=True)
class PlannerDeps:
    sections: tuple[Section, ...]


@dataclass
class ConsolidatorDeps:
    section_ids: tuple[str, ...]
    epics: list[Epic] = field(default_factory=list[Epic])
    ambiguities: list[Ambiguity] = field(default_factory=list[Ambiguity])

    def draft(self) -> TicketDraft:
        return TicketDraft(epics=self.epics, ambiguities=self.ambiguities)


@dataclass
class WriterDeps:
    module: Module
    epics: list[Epic] = field(default_factory=list[Epic])
    ambiguities: list[str] = field(default_factory=list[str])

    def draft(self) -> ModuleDraft:
        return ModuleDraft(
            module_id=self.module.module_id,
            epics=self.epics,
            ambiguities=self.ambiguities,
        )


def _output_rejection(stage: str, exc: UnexpectedModelBehavior) -> PipelineError:
    reason = exc.__cause__ or exc
    return PipelineError(f"{stage}: model output rejected: {reason}")


def make_planner() -> Agent[PlannerDeps, ModulePlanList]:
    planner = Agent(
        make_model(settings.model_name),
        output_type=ModulePlanList,
        deps_type=PlannerDeps,
        system_prompt=prompts.PLANNER_SYSTEM,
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


def make_writer() -> Agent[WriterDeps, WriterCompletion]:
    writer = Agent(
        make_model(settings.model_name),
        output_type=WriterCompletion,
        deps_type=WriterDeps,
        system_prompt=prompts.WRITER_SYSTEM,
        retries=MAX_OUTPUT_RETRIES,
    )

    @writer.tool(sequential=True)
    def start_epic(ctx: RunContext[WriterDeps], details: EpicInput) -> str:
        """Start an Epic with metadata only; attach stories with add_story."""
        if any(epic.epic_ref == details.epic_ref for epic in ctx.deps.epics):
            raise ModelRetry(
                f"Epic {details.epic_ref!r} already exists; use add_story or a new epic_ref."
            )
        ctx.deps.epics.append(
            Epic(
                epic_ref=details.epic_ref,
                title=details.title,
                description=details.description,
                acceptance=details.acceptance,
                source_ref=details.source_ref,
            )
        )
        return f"Started Epic {details.epic_ref}; continue with add_story."

    @writer.tool(sequential=True)
    def add_story(ctx: RunContext[WriterDeps], epic_ref: str, story: UserStory) -> str:
        """Attach one UserStory to an existing Epic."""
        epic = next(
            (epic for epic in ctx.deps.epics if epic.epic_ref == epic_ref), None
        )
        if epic is None:
            raise ModelRetry(f"Unknown epic_ref {epic_ref!r}; call start_epic first.")
        if any(existing.title == story.title for existing in epic.stories):
            raise ModelRetry(
                f"Story {story.title!r} already exists in {epic_ref}; do not duplicate it."
            )
        try:
            check_story_traceability(story, ctx.deps.module.sections)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        epic.stories.append(story)
        return f"Added story {story.title!r} to {epic_ref}."

    @writer.tool(sequential=True)
    def add_ambiguity(ctx: RunContext[WriterDeps], question: str) -> str:
        """Record one implementation question left open by the sections."""
        if not question.strip():
            raise ModelRetry("Ambiguity question must not be empty.")
        if question not in ctx.deps.ambiguities:
            ctx.deps.ambiguities.append(question)
        return "Ambiguity recorded."

    @writer.output_validator
    def validate_completion(
        ctx: RunContext[WriterDeps], completion: WriterCompletion
    ) -> WriterCompletion:
        try:
            check_traceability(ctx.deps.draft(), ctx.deps.module.sections)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        return completion

    return writer


def make_consolidator() -> Agent[ConsolidatorDeps, ConsolidatorCompletion]:
    consolidator = Agent(
        make_model(settings.model_name),
        output_type=ConsolidatorCompletion,
        deps_type=ConsolidatorDeps,
        system_prompt=prompts.CONSOLIDATOR_SYSTEM,
        retries=MAX_OUTPUT_RETRIES,
    )

    @consolidator.tool(sequential=True)
    def start_epic(ctx: RunContext[ConsolidatorDeps], details: EpicInput) -> str:
        """Start a surviving Epic with merged metadata; attach stories separately."""
        if any(epic.epic_ref == details.epic_ref for epic in ctx.deps.epics):
            raise ModelRetry(
                f"Epic {details.epic_ref!r} already exists; use add_story or a new epic_ref."
            )
        ctx.deps.epics.append(
            Epic(
                epic_ref=details.epic_ref,
                title=details.title,
                description=details.description,
                acceptance=details.acceptance,
                source_ref=details.source_ref,
            )
        )
        return f"Started Epic {details.epic_ref}; continue with add_story."

    @consolidator.tool(sequential=True)
    def add_story(
        ctx: RunContext[ConsolidatorDeps], epic_ref: str, story: UserStory
    ) -> str:
        """Attach one distinct UserStory to a surviving Epic."""
        epic = next(
            (epic for epic in ctx.deps.epics if epic.epic_ref == epic_ref), None
        )
        if epic is None:
            raise ModelRetry(f"Unknown epic_ref {epic_ref!r}; call start_epic first.")
        if any(existing.title == story.title for existing in epic.stories):
            raise ModelRetry(
                f"Story {story.title!r} already exists in {epic_ref}; do not duplicate it."
            )
        try:
            check_story_traceability(story, ctx.deps.section_ids)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        epic.stories.append(story)
        return f"Added story {story.title!r} to {epic_ref}."

    @consolidator.tool(sequential=True)
    def add_ambiguity(
        ctx: RunContext[ConsolidatorDeps], question: str, context: str = ""
    ) -> str:
        """Record one merged ambiguity with its consolidation context."""
        if not question.strip():
            raise ModelRetry("Ambiguity question must not be empty.")
        if not any(existing.question == question for existing in ctx.deps.ambiguities):
            ctx.deps.ambiguities.append(Ambiguity(question=question, context=context))
        return "Ambiguity recorded."

    @consolidator.output_validator
    def validate_completion(
        ctx: RunContext[ConsolidatorDeps], completion: ConsolidatorCompletion
    ) -> ConsolidatorCompletion:
        try:
            check_traceability(ctx.deps.draft(), ctx.deps.section_ids)
        except TraceabilityError as exc:
            raise ModelRetry(str(exc)) from exc
        return completion

    return consolidator


async def run_planner(
    planner: Agent[PlannerDeps, ModulePlanList],
    sections: list[Section],
    store: RunStore,
) -> ModulePlanList:
    """Run the planner; partition failures use ModelRetry."""
    usage = RunUsage()
    try:
        result = await planner.run(
            prompts.toc_prompt(sections),
            deps=PlannerDeps(tuple(sections)),
            usage_limits=UsageLimits(request_limit=20),
            usage=usage,
        )
        return result.output
    except UnexpectedModelBehavior as exc:
        raise _output_rejection("planner", exc) from exc
    finally:
        store.record_usage("plan", usage)


async def run_writer(
    writer: Agent[WriterDeps, WriterCompletion],
    module: Module,
    sections: list[Section],
    store: RunStore,
) -> ModuleDraft:
    """Accumulate one module through small tool calls."""
    by_id = {s.section_id: s for s in sections}
    module_sections = [by_id[sid] for sid in module.sections if sid in by_id]
    deps = WriterDeps(module=module)
    usage = RunUsage()
    try:
        await writer.run(
            prompts.writer_prompt(module, module_sections),
            deps=deps,
            usage_limits=UsageLimits(request_limit=settings.writer_request_limit),
            usage=usage,
        )
        return deps.draft()
    except UsageLimitExceeded as exc:
        raise PipelineError(
            f"module_writer {module.module_id}: model request limit exceeded: {exc}"
        ) from exc
    except UnexpectedModelBehavior as exc:
        raise _output_rejection(f"module_writer {module.module_id}", exc) from exc
    finally:
        store.record_usage(f"module:{module.module_id}", usage)


async def run_consolidator(
    consolidator: Agent[ConsolidatorDeps, ConsolidatorCompletion],
    drafts: list[ModuleDraft],
    sections: list[Section],
    store: RunStore,
) -> TicketDraft:
    """Accumulate one consolidated draft through small tool calls."""
    drafts_json = [d.model_dump_json() for d in drafts]
    deps = ConsolidatorDeps(
        section_ids=tuple(s.section_id for s in sections)
    )
    usage = RunUsage()
    try:
        await consolidator.run(
            prompts.consolidator_prompt(drafts_json),
            deps=deps,
            usage_limits=UsageLimits(
                request_limit=settings.consolidator_request_limit
            ),
            usage=usage,
        )
        return deps.draft()
    except UsageLimitExceeded as exc:
        raise PipelineError(f"consolidator: model request limit exceeded: {exc}") from exc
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
