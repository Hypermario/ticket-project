"""Frontend contract tests: web/models.py mirrors app.agent.schemas, no drift.

The frontend validates every API response through its own duplicated
models (architecture section 10); this test makes sure the duplication
does not silently diverge from the API contract.
"""

from __future__ import annotations

import json

from pydantic import TypeAdapter

from app.agent import schemas as api
from web import models as web

SHARED_MODELS = (
    "Section",
    "UserStory",
    "Epic",
    "Ambiguity",
    "TicketDraft",
    "GenerateResponse",
)


def test_frontend_models_match_api_contract() -> None:
    for name in SHARED_MODELS:
        api_model = getattr(api, name)
        web_model = getattr(web, name)
        assert set(api_model.model_fields) == set(web_model.model_fields), (
            f"{name} drifted between app and web models"
        )


def test_response_json_parses_in_frontend_models() -> None:
    payload = {
        "fingerprint": "f" * 64,
        "sections": [
            {
                "section_id": "s1",
                "heading": "Auth",
                "level": 2,
                "path": ["Auth"],
                "ordinal": 0,
                "char_count": 10,
                "markdown": "## Auth",
            }
        ],
        "modules": ["m1"],
        "failed_modules": [],
        "warnings": [],
        "draft": {
            "epics": [
                {
                    "epic_ref": "e1",
                    "title": "Authentication",
                    "description": "",
                    "acceptance": [],
                    "source_ref": ["s1"],
                    "stories": [
                        {
                            "title": "Log in",
                            "description": "",
                            "acceptance": ["Given x When y Then z"],
                            "source_ref": ["s1"],
                            "priority": "High",
                            "points": 3,
                        }
                    ],
                }
            ],
            "ambiguities": [{"question": "Which channels?", "context": ""}],
        },
        "run_dir": "/data/runs/demo",
    }
    adapter: TypeAdapter[web.GenerateResponse] = TypeAdapter(web.GenerateResponse)
    result = adapter.validate_json(json.dumps(payload))
    assert result.draft.epics[0].stories[0].source_ref == ["s1"]
    assert result.run_dir == "/data/runs/demo"
