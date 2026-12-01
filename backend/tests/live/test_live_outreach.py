"""Outreach generation against the real configured provider. Skipped without LLM_API_KEY."""

import pytest

from app.ai.provider import OpenAICompatibleProvider
from app.ai.structured import StructuredLLM
from app.core.config import get_settings
from app.db.seed.catalog import DEFAULT_PLAYBOOK
from app.models import SalesPlaybook
from app.models.enums import EmailTone, EmailType, Seniority
from app.services.outreach.grounding import FactClaim, check_grounding
from app.services.outreach.prompts import (
    DraftOutput,
    generation_instructions,
    outreach_fields,
    trusted_context,
)
from app.services.scoring.facts import LeadFacts

settings = get_settings()
pytestmark = [
    pytest.mark.live_llm,
    pytest.mark.skipif(not settings.llm_configured, reason="LLM_API_KEY is not configured"),
]


async def test_generated_email_is_grounded_and_personalised() -> None:
    playbook = SalesPlaybook(**DEFAULT_PLAYBOOK, is_default=True)
    facts = LeadFacts(
        job_title="Financial Controller",
        seniority=Seniority.DIRECTOR,
        department="finance",
        company_name="BrightPath Freight",
        industry="Logistics & Supply Chain",
        employee_count=640,
        employee_range="501-1000",
        revenue_range="$100M-$500M",
        country="Ireland",
        description=(
            "BrightPath Freight is an Ireland-based logistics provider. After two acquisitions, "
            "accounts payable now runs on three separate systems with no shared approval workflow."
        ),
    )
    fields = outreach_fields(facts, first_name="Nadia", last_name="Byrne", product_notes=None)
    provider = OpenAICompatibleProvider(settings)
    try:
        result = await StructuredLLM(provider, settings).generate(
            task="live.outreach",
            instructions=generation_instructions(
                playbook=playbook,
                email_type=EmailType.COLD_OUTREACH,
                tone=EmailTone.PROFESSIONAL,
                sender_name="Sam Ortiz",
                qualification="high",
            ),
            schema=DraftOutput,
            untrusted=fields,
        )
    finally:
        await provider.aclose()

    report = check_grounding(
        subject=result.value.subject,
        body=result.value.body,
        claims=[
            FactClaim(fact=f.fact, source=f.source) for f in result.value.personalization_facts
        ],
        sources={f.source: f.content for f in fields},
        trusted_context=trusted_context(playbook),
        identity_terms=["Nadia", "Byrne", "BrightPath Freight"],
    )
    assert report.personalized, report.problems()
    assert not report.placeholders
