"""Acceptance test 1 (technical reference section 13):

Partition: 3-module test spec, union of the sections exactly equal to the
table of contents, no duplicated or orphan section.

Pure check, no LLM, no database, no gateway.
"""

from __future__ import annotations

import pytest

from app.agent.invariants import PartitionError, check_partition
from app.agent.schemas import Module, ModuleDependency, ModulePlanList, Section
from tests.conftest import AUTH_SECTIONS, ORDER_SECTIONS, REPORT_SECTIONS


def three_module_plan(
    auth: list[str] = AUTH_SECTIONS,
    order: list[str] = ORDER_SECTIONS,
    report: list[str] = REPORT_SECTIONS,
) -> ModulePlanList:
    return ModulePlanList(
        modules=[
            Module(module_id="m-auth", title="Authentication", sections=auth),
            Module(module_id="m-order", title="Orders", sections=order),
            Module(module_id="m-report", title="Reporting", sections=report),
        ],
        dependances=[
            ModuleDependency(
                from_module_id="m-report", to_module_id="m-auth", reason="sessions"
            )
        ],
    )


def test_acceptance_1_exact_cover(toc: list[Section]) -> None:
    """The happy path: union of the 3 modules is exactly the TOC."""
    check_partition(three_module_plan(), toc)


def test_acceptance_1_missing_section_fails(toc: list[Section]) -> None:
    """A silent omission by the model is impossible by construction."""
    gap = three_module_plan(report=REPORT_SECTIONS[:2])
    with pytest.raises(PartitionError) as exc_info:
        check_partition(gap, toc)
    assert exc_info.value.missing == ["s-report-03"]


def test_acceptance_1_duplicated_section_fails(toc: list[Section]) -> None:
    """Two modules claiming the same section violate the partition."""
    overlap = three_module_plan(order=ORDER_SECTIONS + [AUTH_SECTIONS[0]])
    with pytest.raises(PartitionError) as exc_info:
        check_partition(overlap, toc)
    assert exc_info.value.duplicates == [AUTH_SECTIONS[0]]


def test_acceptance_1_orphan_section_fails(toc: list[Section]) -> None:
    """A section outside the TOC (hallucinated id) is rejected."""
    invented = three_module_plan(auth=AUTH_SECTIONS + ["s-hallucinated"])
    with pytest.raises(PartitionError) as exc_info:
        check_partition(invented, toc)
    assert exc_info.value.orphans == ["s-hallucinated"]


def test_partition_error_message_is_llm_readable(toc: list[Section]) -> None:
    """The failure message goes back into the retry context: it must name
    the offending sections in plain words."""
    bad = three_module_plan(auth=AUTH_SECTIONS[:2], report=["s-report-01", "s-nope"])
    with pytest.raises(PartitionError) as exc_info:
        check_partition(bad, toc)
    message = str(exc_info.value)
    assert "s-auth-03" in message
    assert "s-nope" in message
    assert "s-report-02" in message


def test_empty_plan_rejected(toc: list[Section]) -> None:
    """The schema itself refuses an empty module list."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ModulePlanList(modules=[], dependances=[])
