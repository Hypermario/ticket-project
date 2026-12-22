"""Small Streamlit frontend: generate tickets, or browse saved runs.

Thin HTTP client, no business logic (architecture section 10). Two tabs:
Generate (upload .docx -> POST /generate -> the consolidated draft) and
Saved runs (reads RUNS_DIR, mounted read-only: results are audited from
disk, never by re-running the pipeline).
"""

from __future__ import annotations

import os
from pathlib import Path

import httpx
import streamlit as st
from pydantic import TypeAdapter

from web.models import GenerateResponse, RunError, RunMeta

st.set_page_config(page_title="Ticket generator", layout="wide")

API_BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
RUNS_DIR = Path(os.environ.get("RUNS_DIR", "runs"))
DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

response_adapter: TypeAdapter[GenerateResponse] = TypeAdapter(GenerateResponse)
error_adapter: TypeAdapter[RunError] = TypeAdapter(RunError)
meta_adapter: TypeAdapter[RunMeta] = TypeAdapter(RunMeta)


def render_specification(markdown: str) -> None:
    if markdown:
        with st.expander("Specification markdown", expanded=False):
            st.markdown(markdown)


def render(result: GenerateResponse) -> None:
    """Same rendering for a fresh run and a saved one."""
    story_count = sum(len(e.stories) for e in result.draft.epics)
    cols = st.columns(4)
    cols[0].metric("Epics", len(result.draft.epics))
    cols[1].metric("Stories", story_count)
    cols[2].metric("Sections", len(result.sections))
    cols[3].metric("Modules", len(result.modules))
    st.caption(f"fingerprint `{result.fingerprint[:12]}` | run saved at `{result.run_dir}`")

    for warning in result.warnings:
        st.warning(warning)
    if result.failed_modules:
        st.error("Failed modules (left out of the draft): " + ", ".join(result.failed_modules))

    for epic in result.draft.epics:
        with st.expander(f"{epic.title} — {len(epic.stories)} stories", expanded=False):
            if epic.description:
                st.write(epic.description)
            for criterion in epic.acceptance:
                st.markdown(f"- {criterion}")
            for story in epic.stories:
                st.markdown(f"**{story.title}**")
                st.caption("source: " + ", ".join(f"`{r}`" for r in story.source_ref))
                if story.description:
                    st.write(story.description)
                for criterion in story.acceptance:
                    st.markdown(f"    - {criterion}")

    if result.draft.ambiguities:
        st.subheader("Ambiguities")
        for ambiguity in result.draft.ambiguities:
            st.markdown(f"- {ambiguity.question}")


tab_generate, tab_saved = st.tabs(["Generate", "Saved runs"])

with tab_generate:
    uploaded = st.file_uploader("Specification (.docx only)", type=["docx"])
    if uploaded is not None and st.button("Generate tickets", type="primary"):
        with st.spinner("Pipeline: conversion -> plan -> module fan-out -> consolidation."):
            try:
                resp = httpx.post(
                    f"{API_BASE_URL}/generate",
                    files={"spec": (uploaded.name, uploaded.getvalue(), DOCX_MIME)},
                    timeout=900.0,
                )
            except httpx.HTTPError as exc:
                st.error(f"API unreachable ({API_BASE_URL}): {exc}")
            else:
                if resp.status_code == 200:
                    result = response_adapter.validate_json(resp.text)
                    render_specification(
                        "\n\n".join(section.markdown for section in result.sections)
                    )
                    render(result)
                else:
                    st.error(f"{resp.status_code}: {resp.text[:500]}")

with tab_saved:
    runs = sorted(
        (d for d in RUNS_DIR.iterdir() if d.is_dir()), reverse=True
    ) if RUNS_DIR.is_dir() else []
    if not runs:
        st.info(f"No saved runs in {RUNS_DIR} yet. Runs appear here right after generation.")
    else:
        chosen = st.selectbox("Run", runs, format_func=lambda d: d.name)
        meta_path = chosen / "request.json"
        if meta_path.exists():
            meta = meta_adapter.validate_json(meta_path.read_text())
            st.caption(
                f"{meta.filename} | alias {meta.model_alias} | {meta.started_at}"
            )
        spec_path = chosen / "spec.md"
        if spec_path.exists():
            render_specification(spec_path.read_text(encoding="utf-8"))
        error_path = chosen / "error.json"
        if error_path.exists():
            failure = error_adapter.validate_json(error_path.read_text())
            st.error(f"Failed at stage **{failure.stage}**: {failure.error}")
        result_path = chosen / "result.json"
        if result_path.exists():
            render(response_adapter.validate_json(result_path.read_text()))
        else:
            artifacts = sorted(p.name for p in chosen.iterdir())
            st.warning(f"No result.json in this run (partial run). Artifacts: {artifacts}")
