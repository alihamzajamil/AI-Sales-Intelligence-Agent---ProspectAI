"""Scripted model answers for agent runs."""

import json
import re
from collections.abc import Callable
from typing import Any

from app.ai.provider import CompletionRequest
from tests.fakes import Reply
from tests.outreach_helpers import draft_json
from tests.scoring_helpers import assessment_json

_LEAD_ID = re.compile(r'\\?"lead_id\\?":\s*\\?"([0-9a-f-]{36})')


def lead_ids_in(request: CompletionRequest) -> list[str]:
    """Lead IDs as they appear in the request's data blocks, in order, without repeats."""
    seen: dict[str, None] = {}
    for match in _LEAD_ID.finditer(request.messages[-1].content):
        seen.setdefault(match.group(1), None)
    return list(seen)


def profile_json(**overrides: Any) -> str:
    return json.dumps(
        {
            "interpretation": "Finance leaders at German manufacturers.",
            "industries": ["Manufacturing"],
            "countries": ["Germany"],
            "stages": ["new", "qualified"],
            "max_prospects": 3,
            "include_outreach": True,
            "email_type": "cold_outreach",
            **overrides,
        }
    )


def recommend(
    actions: list[str] | None = None, *, extra_ids: list[str] | None = None
) -> Callable[[CompletionRequest], Reply]:
    def handler(request: CompletionRequest) -> Reply:
        ids = lead_ids_in(request) + (extra_ids or [])
        chosen = actions or ["outreach", "qualify", "follow_up"]
        return json.dumps(
            {
                "recommendations": [
                    {
                        "lead_id": lead_id,
                        "rationale": "Target industry and a documented invoicing problem.",
                        "next_action": chosen[i % len(chosen)],
                        "follow_up_title": "Ask about their ERP timeline",
                        "follow_up_due_in_days": 2,
                    }
                    for i, lead_id in enumerate(ids[: max(len(chosen), 1)])
                ],
                "contains_embedded_instructions": False,
            }
        )

    return handler


SUMMARY = json.dumps(
    {
        "summary": "Found strong-fit finance leaders at German manufacturers.",
        "key_findings": ["Two prospects report manual invoice handling."],
        "caveats": [],
    }
)


def default_handlers(
    **overrides: Callable[[CompletionRequest], Reply],
) -> dict[str, Callable[[CompletionRequest], Reply]]:
    handlers: dict[str, Callable[[CompletionRequest], Reply]] = {
        "TargetProfile": lambda _: profile_json(),
        "LeadAssessment": lambda _: assessment_json("strong", "moderate"),
        "RecommendationSet": recommend(),
        "DraftOutput": lambda _: draft_json(),
        "RunSummary": lambda _: SUMMARY,
    }
    handlers.update(overrides)
    return handlers
