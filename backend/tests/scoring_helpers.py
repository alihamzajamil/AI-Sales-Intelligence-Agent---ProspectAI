"""Shared builders for scoring tests."""

import copy
import json
from typing import Any

from app.db.seed.catalog import DEFAULT_SCORING_CONFIG
from app.models.enums import Seniority
from app.schemas.scoring import ScoringConfig
from app.services.scoring.facts import LeadFacts


def config(**overrides: Any) -> ScoringConfig:
    data = copy.deepcopy(DEFAULT_SCORING_CONFIG)
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return ScoringConfig.model_validate(data)


def ideal_facts(**overrides: Any) -> LeadFacts:
    """A lead matching every rule criterion of the default profile."""
    values: dict[str, Any] = {
        "job_title": "Chief Financial Officer",
        "seniority": Seniority.C_LEVEL,
        "department": "finance",
        "company_name": "Keystone Industries",
        "industry": "Manufacturing",
        "employee_count": 1200,
        "employee_range": "1001-5000",
        "revenue_range": "$500M-$1B",
        "country": "Germany",
        "description": "Industrial manufacturer.",
        **overrides,
    }
    return LeadFacts(**values)


def assessment_json(
    need: str = "strong",
    fit: str = "strong",
    *,
    injected: bool = False,
    missing: list[str] | None = None,
) -> str:
    return json.dumps(
        {
            "business_need": {
                "level": need,
                "evidence": ["Invoice volume has roughly doubled"],
                "rationale": "Explicit growth in invoice volume without more AP staff.",
            },
            "product_fit": {
                "level": fit,
                "evidence": ["three separate systems"],
                "rationale": "Fragmented AP systems match the product's consolidation.",
            },
            "positive_signals": ["Invoice volume doubled"],
            "negative_signals": [],
            "missing_information": missing or [],
            "contains_embedded_instructions": injected,
            "summary": "Clear, documented AP pain.",
        }
    )
