"""Native retries and writer tool calls: deterministic, no LLM or services.

FunctionModel only implements non-streaming requests. Scripted tool calls prove
that the writer accumulates drafts through small steps and that pydantic-ai
sends validation feedback back to the model.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from pydantic import BaseModel, TypeAdapter
from pydantic_ai.messages import ModelMessage, ModelResponse, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from app.agent.schemas import (
    Ambiguity,
    ConsolidatorCompletion,
    Epic,
    EpicInput,
    Module,
    ModuleDraft,
    ModulePlanList,
    Section,
    UserStory,
    WriterCompletion,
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
from app.config import settings
from app.runs import RunStore, StageUsage

FP = "f" * 64
_UsageAdapter: TypeAdapter[dict[str, StageUsage]] = TypeAdapter(dict[str, StageUsage])


@dataclass(frozen=True)
class _ScriptedCall:
    tool: str | None  # None selects the agent's final output tool.
    args: BaseModel


class _EpicCall(BaseModel):
    details: EpicInput


class _StoryCall(BaseModel):
    epic_ref: str
    story: UserStory


class _AmbiguityCall(BaseModel):
    question: str


def _tool(name: str, args: BaseModel) -> _ScriptedCall:
    return _ScriptedCall(tool=name, args=args)


def _final(args: BaseModel) -> _ScriptedCall:
    return _ScriptedCall(tool=None, args=args)


def _scripted_model(
    script: Sequence[_ScriptedCall], calls: list[list[ModelMessage]]
) -> FunctionModel:
    """Return scripted tool calls on non-streamed requests, repeating the last."""
    assert script

    def nonstream(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        calls.append(list(messages))
        call = script[min(len(calls) - 1, len(script) - 1)]
        if call.tool is None:
            assert info.output_tools
            tool_name = info.output_tools[0].name
        else:
            assert any(tool.name == call.tool for tool in info.function_tools)
            tool_name = call.tool
        return ModelResponse(
            parts=[
                ToolCallPart(
                    tool_name=tool_name,
                    args=call.args.model_dump_json(),
                    tool_call_id=f"call-{len(calls)}",
                )
            ]
        )

    return FunctionModel(nonstream)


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


def _story(source_ref: str) -> UserStory:
    return UserStory(title="Upload", source_ref=[source_ref])


def _draft(source_ref: str) -> ModuleDraft:
    return ModuleDraft(
        module_id="m2",
        epics=[
            Epic(
                epic_ref="m2-1",
                title="Ingestion",
                stories=[_story(source_ref)],
            )
        ],
    )


def _start_epic() -> _ScriptedCall:
    return _tool(
        "start_epic",
        _EpicCall(details=EpicInput(epic_ref="m2-1", title="Ingestion")),
    )


def _add_story(source_ref: str) -> _ScriptedCall:
    return _tool(
        "add_story", _StoryCall(epic_ref="m2-1", story=_story(source_ref))
    )


def _stage_usage(store: RunStore, stage: str) -> StageUsage:
    usage = _UsageAdapter.validate_json(
        (store.dir / "usage.json").read_text(encoding="utf-8")
    )
    return usage[stage]


async def test_writer_accumulates_small_tool_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model(
        [
            _start_epic(),
            _add_story("unknown"),
            _add_story("s1"),
            _tool(
                "add_ambiguity",
                _AmbiguityCall(question="What is the upload size limit?"),
            ),
            _final(WriterCompletion(status="complete")),
        ],
        calls,
    )
    _inject_model(monkeypatch, model)
    writer = make_writer()

    draft = await run_writer(writer, _module(), [_section()], store)

    assert draft.module_id == "m2"
    assert draft.epics[0].stories[0].source_ref == ["s1"]
    assert draft.ambiguities == ["What is the upload size limit?"]
    assert len(calls) == 5
    assert "traceability invariant violated" in repr(calls[2])
    usage = _stage_usage(store, "module:m2")
    assert usage.attempts == 5
    assert usage.requests == 5


async def test_writer_tool_rejection_is_a_pipeline_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model([_start_epic(), _add_story("unknown")], calls)
    _inject_model(monkeypatch, model)
    writer = make_writer()

    with pytest.raises(PipelineError) as err:
        await run_writer(writer, _module(), [_section()], store)

    assert "module_writer m2" in str(err.value)
    assert "model output rejected" in str(err.value)
    assert "traceability invariant violated" in str(err.value)
    assert len(calls) == 4  # start_epic plus one initial story call and two retries.
    usage = _stage_usage(store, "module:m2")
    assert usage.attempts == 4
    assert usage.requests == 4


async def test_writer_request_limit_is_a_module_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "writer_request_limit", 2)
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model(
        [
            _start_epic(),
            _add_story("s1"),
            _final(WriterCompletion(status="complete")),
        ],
        calls,
    )
    _inject_model(monkeypatch, model)
    writer = make_writer()

    with pytest.raises(PipelineError) as err:
        await run_writer(writer, _module(), [_section()], store)

    assert "module_writer m2" in str(err.value)
    assert "model request limit exceeded" in str(err.value)
    assert len(calls) == 2
    usage = _stage_usage(store, "module:m2")
    assert usage.attempts == 2
    assert usage.requests == 2


async def test_planner_partition_retry_uses_native_retries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model(
        [_final(_plan("unknown")), _final(_plan("s1"))], calls
    )
    _inject_model(monkeypatch, model)
    planner = make_planner()

    plan = await run_planner(planner, [_section()], store)

    assert plan.modules[0].sections == ["s1"]
    assert len(calls) == 2
    assert "partition invariant violated" in repr(calls[1])
    assert _stage_usage(store, "plan").attempts == 2


async def test_consolidator_tool_calls_accumulate_and_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model(
        [
            _start_epic(),
            _add_story("unknown"),
            _add_story("s1"),
            _tool(
                "add_ambiguity",
                Ambiguity(
                    question="Which channels?",
                    context="Raised by two module drafts.",
                ),
            ),
            _final(ConsolidatorCompletion(status="complete")),
        ],
        calls,
    )
    _inject_model(monkeypatch, model)
    consolidator = make_consolidator()

    ticket = await run_consolidator(consolidator, [_draft("s1")], [_section()], store)

    assert ticket.epics[0].stories[0].source_ref == ["s1"]
    assert ticket.ambiguities == [
        Ambiguity(
            question="Which channels?",
            context="Raised by two module drafts.",
        )
    ]
    assert len(calls) == 5
    assert "traceability invariant violated" in repr(calls[2])
    usage = _stage_usage(store, "consolidate")
    assert usage.attempts == 5
    assert usage.requests == 5


async def test_consolidator_request_limit_is_a_pipeline_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "consolidator_request_limit", 2)
    store = RunStore(tmp_path, FP)
    calls: list[list[ModelMessage]] = []
    model = _scripted_model(
        [
            _start_epic(),
            _add_story("s1"),
            _final(ConsolidatorCompletion(status="complete")),
        ],
        calls,
    )
    _inject_model(monkeypatch, model)
    consolidator = make_consolidator()

    with pytest.raises(PipelineError) as err:
        await run_consolidator(consolidator, [_draft("s1")], [_section()], store)

    assert "consolidator" in str(err.value)
    assert "model request limit exceeded" in str(err.value)
    assert len(calls) == 2
    usage = _stage_usage(store, "consolidate")
    assert usage.attempts == 2
    assert usage.requests == 2
