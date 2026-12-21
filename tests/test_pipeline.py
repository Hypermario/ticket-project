"""Streaming and native output retries: deterministic, no LLM or services.

FunctionModel fails the test if the non-streaming transport is used. The
first streamed output violates an invariant and the next one corrects it,
proving that pydantic-ai sends the validator feedback back to the model.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from pathlib import Path

import pytest
from pydantic import BaseModel, TypeAdapter
from pydantic_ai.messages import ModelMessage, ModelResponse
from pydantic_ai.models.function import (
    AgentInfo,
    DeltaToolCall,
    DeltaToolCalls,
    FunctionModel,
)

from app.agent.schemas import (
    Epic,
    Module,
    ModuleDraft,
    ModulePlanList,
    Section,
    TicketDraft,
    UserStory,
)
from app.pipeline import (
    PipelineError,
    make_consolidator,
    make_planner,
    make_writer,
    run_consolidator,
    run_planner,
    run_writer,
)
from app.runs import RunStore, StageUsage

FP = "f" * 64
_UsageAdapter: TypeAdapter[dict[str, StageUsage]] = TypeAdapter(dict[str, StageUsage])


def _streaming_model(
    outputs: Sequence[BaseModel], calls: list[list[ModelMessage]]
) -> FunctionModel:
    """Return each structured output on a streamed request, repeating the last."""
    assert outputs

    def nonstream(_messages: list[ModelMessage], _info: AgentInfo) -> ModelResponse:
        raise AssertionError("the non-streaming transport must not be used")

    async def stream(
        messages: list[ModelMessage], info: AgentInfo
    ) -> AsyncIterator[DeltaToolCalls]:
        calls.append(list(messages))
        assert info.model_settings is not None
        headers = info.model_settings.get("extra_headers", {})
        assert headers.get("x-litellm-keepalive-seconds") == "15"
        output = outputs[min(len(calls) - 1, len(outputs) - 1)]
        assert info.output_tools
        yield {
            0: DeltaToolCall(
                name=info.output_tools[0].name,
                json_args=output.model_dump_json(),
                tool_call_id=f"call-{len(calls)}",
            )
        }

    return FunctionModel(nonstream, stream_function=stream)


def _inject_model(monkeypatch: pytest.MonkeyPatch, model: FunctionModel) -> None:
    def make_test_model(_alias: str) -> FunctionModel:
        return model

    monkeypatch.setattr("app.pipeline.make_model", make_test_model)


def _section() -> Section:
    return Section(
        section_id="s1",
        heading="1.1 Upload",
        level=3,
        path=["1", "1.1"],
        ordinal=0,
        char_count=12,
        markdown="### 1.1 Upload\n\nTexte.\n",
    )


def _module() -> Module:
    return Module(module_id="m2", title="Ingestion", sections=["s1"])


def _plan(section_id: str) -> ModulePlanList:
    return ModulePlanList(
        modules=[Module(module_id="m2", title="Ingestion", sections=[section_id])]
    )


def _draft(source_ref: str) -> ModuleDraft:
    return ModuleDraft(
        module_id="m2",
        epics=[
            Epic(
                epic_ref="m2-1",
                title="Ingestion",
                stories=[UserStory(title="Upload", source_ref=[source_ref])],
            )
        ],
    )


def _ticket(source_ref: str) -> TicketDraft:
    return TicketDraft(epics=_draft(source_ref).epics)


def _stage_usage(store: RunStore, stage: str) -> StageUsage:
    usage = _UsageAdapter.validate_json(
        (store.dir / "usage.json").read_text(encoding="utf-8")
    )
    return usage[stage]


async def test_writer_retries_invalid_output_over_streaming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _streaming_model([_draft("unknown"), _draft("s1")], calls)
    _inject_model(monkeypatch, model)
    writer = make_writer()

    draft = await run_writer(writer, _module(), [_section()], store)

    assert draft.epics[0].stories[0].source_ref == ["s1"]
    assert len(calls) == 2
    assert "traceability invariant violated" in repr(calls[1])
    usage = _stage_usage(store, "module:m2")
    assert usage.attempts == 2
    assert usage.requests == 2


async def test_writer_output_rejection_is_a_pipeline_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _streaming_model([_draft("unknown")], calls)
    _inject_model(monkeypatch, model)
    writer = make_writer()

    with pytest.raises(PipelineError) as err:
        await run_writer(writer, _module(), [_section()], store)

    assert "module_writer m2" in str(err.value)
    assert "model output rejected" in str(err.value)
    assert "traceability invariant violated" in str(err.value)
    assert len(calls) == 3  # One initial attempt plus two native retries.
    usage = _stage_usage(store, "module:m2")
    assert usage.attempts == 3
    assert usage.requests == 3


async def test_planner_partition_retry_uses_streaming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _streaming_model([_plan("unknown"), _plan("s1")], calls)
    _inject_model(monkeypatch, model)
    planner = make_planner()

    plan = await run_planner(planner, [_section()], store)

    assert plan.modules[0].sections == ["s1"]
    assert len(calls) == 2
    assert "partition invariant violated" in repr(calls[1])
    assert _stage_usage(store, "plan").attempts == 2


async def test_consolidator_traceability_retry_uses_streaming(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _streaming_model([_ticket("unknown"), _ticket("s1")], calls)
    _inject_model(monkeypatch, model)
    consolidator = make_consolidator()

    ticket = await run_consolidator(consolidator, [_draft("s1")], [_section()], store)

    assert ticket.epics[0].stories[0].source_ref == ["s1"]
    assert len(calls) == 2
    assert "traceability invariant violated" in repr(calls[1])
    assert _stage_usage(store, "consolidate").attempts == 2
