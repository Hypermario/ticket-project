"""Pipeline failure handling: deterministic, no LLM, no services.

A writer whose structured output is rejected must not take the run down:
the fan-out is designed to lose one module, not the whole request
(because of the cost of the plan and of the other module runs).
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import UnexpectedModelBehavior

from app.agent.schemas import Module, ModuleDraft, Section
from app.pipeline import PipelineError, run_writer
from app.runs import RunStore

FP = "f" * 64


class _RejectingWriter:
    """Agent stand-in whose structured output never validates."""

    async def run(self, *_args: object, **_kwargs: object) -> object:
        raise UnexpectedModelBehavior("Exceeded maximum output retries (1)")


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


async def test_writer_output_rejection_is_a_pipeline_error(tmp_path: Path) -> None:
    store = RunStore(tmp_path, FP)
    module = Module(module_id="m2", title="Ingestion", sections=["s1"])
    writer = cast("Agent[None, ModuleDraft]", _RejectingWriter())

    with pytest.raises(PipelineError) as err:
        await run_writer(writer, module, [_section()], store)

    assert "module_writer m2" in str(err.value)
    assert "model output rejected" in str(err.value)


async def test_rejected_writer_still_reports_its_attempt(tmp_path: Path) -> None:
    store = RunStore(tmp_path, FP)
    module = Module(module_id="m2", title="Ingestion", sections=["s1"])
    writer = cast("Agent[None, ModuleDraft]", _RejectingWriter())

    with pytest.raises(PipelineError):
        await run_writer(writer, module, [_section()], store)

    usage = (store.dir / "usage.json").read_text(encoding="utf-8")
    assert '"module:m2"' in usage
    assert '"attempts": 1' in usage
