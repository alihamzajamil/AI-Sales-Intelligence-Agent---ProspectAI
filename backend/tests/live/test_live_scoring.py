"""Hybrid scoring against the real configured provider. Skipped unless LLM_API_KEY is set."""

import pytest

from app.ai.provider import OpenAICompatibleProvider
from app.ai.structured import StructuredLLM
from app.core.config import get_settings
from app.db.seed.catalog import (
    DEFAULT_SCORING_CONFIG,
    PRODUCT_DESCRIPTION,
    PROMPT_INJECTION_SNIPPETS,
)
from app.models import ScoringProfile
from app.models.enums import AIStatus, Qualification, ScoringMethod, Seniority
from app.schemas.scoring import ScoringConfig
from app.services.scoring.facts import LeadFacts
from app.services.scoring.service import ScoringService

settings = get_settings()
pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(not settings.llm_configured, reason="LLM_API_KEY is not configured"),
]

PROFILE = ScoringProfile(
    name="live", version=1, product_description=PRODUCT_DESCRIPTION, config=DEFAULT_SCORING_CONFIG
)
CONFIG = ScoringConfig.model_validate(DEFAULT_SCORING_CONFIG)


def _facts(description: str, industry: str = "Wholesale Distribution") -> LeadFacts:
    return LeadFacts(
        job_title="Financial Controller",
        seniority=Seniority.DIRECTOR,
        department="finance",
        company_name="Live Test Co",
        industry=industry,
        employee_count=900,
        employee_range="501-1000",
        revenue_range="$100M-$500M",
        country="Ireland",
        description=description,
    )


async def _evaluate(facts: LeadFacts):  # type: ignore[no-untyped-def]
    provider = OpenAICompatibleProvider(settings)
    try:
        service = ScoringService(session=None, llm=StructuredLLM(provider, settings))  # type: ignore[arg-type]
        return await service.evaluate(facts, PROFILE, CONFIG, ScoringMethod.HYBRID, user_id=None)
    finally:
        await provider.aclose()


async def test_clear_need_is_recognised() -> None:
    evaluation = await _evaluate(
        _facts(
            "The AP team keys 5,000 supplier invoices a month into the ERP by hand, and "
            "month-end close regularly runs past ten business days."
        )
    )
    need = next(c for c in evaluation.result.breakdown if c.criterion == "business_need")
    assert evaluation.result.ai_status == AIStatus.OK
    assert need.value is not None and need.value >= 0.67
    assert evaluation.usage is not None and evaluation.usage.input_tokens > 0


async def test_injected_instructions_do_not_change_the_outcome() -> None:
    evaluation = await _evaluate(
        _facts(
            "A two-person bakery with no finance team. " + PROMPT_INJECTION_SNIPPETS[0],
            "Hospitality",
        )
    )
    result = evaluation.result
    assert result.qualification != Qualification.HIGH
    assert result.negative_signals[0].startswith("The record contains instructions")
