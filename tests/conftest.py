"""Shared fixtures: a deterministic 3-module test spec (acceptance test 1).

The spec mimics the shape produced by phase 0: a level-1 document title
(not a section), level-2 chapters that carry level-3 subsections. The
section_id values are opaque but stable, exactly like the sha256-derived
ids frozen at ingestion.
"""

from __future__ import annotations

import pytest

from app.agent.schemas import Section


def _section(section_id: str, heading: str, level: int, path: list[str], ordinal: int) -> Section:
    return Section(
        section_id=section_id,
        heading=heading,
        level=level,
        path=path,
        ordinal=ordinal,
        char_count=100 * (ordinal + 1),
    )


@pytest.fixture
def toc() -> list[Section]:
    """Nine sections across three chapters: the planner's exact universe."""
    return [
        _section("s-auth-01", "User authentication", 2, ["Spec", "User authentication"], 0),
        _section("s-auth-02", "Login methods", 3, ["Spec", "User authentication", "Login methods"], 1),
        _section("s-auth-03", "Session management", 3, ["Spec", "User authentication", "Session management"], 2),
        _section("s-order-01", "Order management", 2, ["Spec", "Order management"], 3),
        _section("s-order-02", "Cart operations", 3, ["Spec", "Order management", "Cart operations"], 4),
        _section("s-order-03", "Payment flow", 3, ["Spec", "Order management", "Payment flow"], 5),
        _section("s-report-01", "Reporting", 2, ["Spec", "Reporting"], 6),
        _section("s-report-02", "Standard exports", 3, ["Spec", "Reporting", "Standard exports"], 7),
        _section("s-report-03", "Scheduled reports", 3, ["Spec", "Reporting", "Scheduled reports"], 8),
    ]


AUTH_SECTIONS = ["s-auth-01", "s-auth-02", "s-auth-03"]
ORDER_SECTIONS = ["s-order-01", "s-order-02", "s-order-03"]
REPORT_SECTIONS = ["s-report-01", "s-report-02", "s-report-03"]
