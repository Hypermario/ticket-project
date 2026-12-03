"""RunStore: deterministic persistence tests. No LLM, no services.

The point of the store: once a run is saved, it is audited from disk,
never by re-running the pipeline.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import TypeAdapter

from app.agent.schemas import GenerateResponse, ModuleDraft, ModulePlanList, TicketDraft
from app.runs import RunError, RunMeta, RunStore

FP = "f" * 64

MODULES_JSON = """
{"modules": [{"module_id": "m1", "title": "Auth", "description": "", "sections": ["s1"]}],
 "dependances": []}
""".strip()

DRAFT_JSON = """
{"module_id": "m1", "epics": [], "ambiguities": []}
""".strip()

RESPONSE_JSON = """
{"fingerprint": "%s", "sections": [], "modules": ["m1"], "failed_modules": [],
 "warnings": [], "draft": {"epics": [], "ambiguities": []}, "run_dir": ""}
""" % FP


def make_store(root: Path) -> RunStore:
    store = RunStore(root, FP)
    store.save_request(filename="spec.docx", fingerprint=FP, model_alias="sonnet")
    return store


def test_run_dir_layout_and_roundtrip(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save_markdown("# Title\\n\\ncontent")
    store.save_sections([])
    store.save_plan(ModulePlanList.model_validate_json(MODULES_JSON))
    store.save_draft(ModuleDraft.model_validate_json(DRAFT_JSON))
    store.save_result(GenerateResponse.model_validate_json(RESPONSE_JSON))

    assert len(list(tmp_path.iterdir())) == 1
    run_dir = next(tmp_path.iterdir())
    assert store.dir == run_dir
    for name in ("request.json", "spec.md", "sections.json", "plan.json", "result.json"):
        assert (run_dir / name).exists(), name
    assert (run_dir / "drafts" / "m1.json").exists()

    # artifacts parse back through the same schemas
    meta = RunMeta.model_validate_json((run_dir / "request.json").read_text())
    assert meta.filename == "spec.docx" and meta.model_alias == "sonnet"
    plan = ModulePlanList.model_validate_json((run_dir / "plan.json").read_text())
    assert plan.modules[0].module_id == "m1"
    draft = ModuleDraft.model_validate_json((run_dir / "drafts" / "m1.json").read_text())
    assert draft.module_id == "m1"
    result = GenerateResponse.model_validate_json((run_dir / "result.json").read_text())
    assert result.fingerprint == FP
    assert (run_dir / "spec.md").read_text().startswith("# Title")


def test_error_saved_with_stage(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    store.save_error("plan", RuntimeError("partition violated"))
    error = RunError.model_validate_json((store.dir / "error.json").read_text())
    assert error.stage == "plan"
    assert "partition" in error.error
    # the duration is written back even on a failed run
    meta = RunMeta.model_validate_json((store.dir / "request.json").read_text())
    assert meta.duration_s is not None and meta.duration_s >= 0


def test_usage_summed_per_stage_and_saved(tmp_path: Path) -> None:
    from pydantic_ai.usage import RunUsage

    from app.runs import StageUsage

    store = make_store(tmp_path)
    # a retry: two model calls for the planner, one for a module writer
    store.record_usage("plan", RunUsage(requests=2, input_tokens=100, output_tokens=50))
    store.record_usage("plan", RunUsage(requests=1, input_tokens=10, output_tokens=5))
    store.record_usage("module:m1", RunUsage(input_tokens=20, output_tokens=10))

    adapter: TypeAdapter[dict[str, StageUsage]] = TypeAdapter(dict[str, StageUsage])
    usage = adapter.validate_json((store.dir / "usage.json").read_text())
    assert usage["plan"] == StageUsage(
        attempts=2, requests=3, input_tokens=110, output_tokens=55
    )
    assert usage["module:m1"] == StageUsage(
        attempts=1, requests=0, input_tokens=20, output_tokens=10
    )


def test_same_fingerprint_twice_two_run_dirs(tmp_path: Path) -> None:
    first = RunStore(tmp_path, FP)
    second = RunStore(tmp_path, FP)
    assert first.dir != second.dir
    assert len(list(tmp_path.iterdir())) == 2


def test_sections_roundtrip(tmp_path: Path) -> None:
    from app.agent.schemas import Section

    store = make_store(tmp_path)
    sections = [
        Section(
            section_id="s1",
            heading="H",
            level=2,
            path=["H"],
            ordinal=0,
            char_count=10,
            markdown="## H",
        )
    ]
    store.save_sections(sections)
    adapter: TypeAdapter[list[Section]] = TypeAdapter(list[Section])
    loaded = adapter.validate_json((store.dir / "sections.json").read_text())
    assert loaded == sections


def test_result_carries_run_dir(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    result = GenerateResponse(
        fingerprint=FP,
        sections=[],
        modules=["m1"],
        failed_modules=[],
        warnings=[],
        draft=TicketDraft(),
        run_dir=str(store.dir),
    )
    store.save_result(result)
    loaded = GenerateResponse.model_validate_json((store.dir / "result.json").read_text())
    assert loaded.run_dir == str(store.dir)
