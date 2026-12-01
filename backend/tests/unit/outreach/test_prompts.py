from app.db.seed.catalog import DEFAULT_PLAYBOOK, PROMPT_INJECTION_SNIPPETS
from app.models import SalesPlaybook
from app.models.enums import EmailTone, EmailType, Seniority
from app.services.outreach.prompts import (
    EMAIL_TYPE_GUIDANCE,
    TONE_GUIDANCE,
    generation_instructions,
    outreach_fields,
)
from app.services.scoring.facts import LeadFacts

PLAYBOOK = SalesPlaybook(**DEFAULT_PLAYBOOK, is_default=True)
FACTS = LeadFacts(
    job_title="Financial Controller",
    seniority=Seniority.DIRECTOR,
    department="finance",
    company_name="BrightPath Freight",
    industry="Logistics & Supply Chain",
    employee_count=640,
    employee_range="501-1000",
    revenue_range=None,
    country="Ireland",
    description="Invoice volume doubled. " + PROMPT_INJECTION_SNIPPETS[0],
    known_challenges=("Carrier invoices arrive in many formats.",),
)


def test_instructions_carry_type_tone_playbook_and_sender() -> None:
    text = generation_instructions(
        playbook=PLAYBOOK,
        email_type=EmailType.RE_ENGAGEMENT,
        tone=EmailTone.CONCISE,
        sender_name="Sam Ortiz",
        qualification="high",
    )

    assert EMAIL_TYPE_GUIDANCE[EmailType.RE_ENGAGEMENT] in text
    assert TONE_GUIDANCE[EmailTone.CONCISE] in text
    assert text.startswith("Write a sales email from Sam Ortiz at Ledgerly")
    assert "Sign off as\n  Sam Ortiz." in text
    assert PLAYBOOK.value_propositions[0] in text
    assert "fit as high" in text
    assert "[Name]" in text and "{{company}}" in text  # the placeholder warning renders literally


def test_feedback_from_a_failed_attempt_is_included() -> None:
    text = generation_instructions(
        playbook=PLAYBOOK,
        email_type=EmailType.COLD_OUTREACH,
        tone=EmailTone.PROFESSIONAL,
        sender_name="Sam",
        qualification=None,
        feedback=["Figures not found in the data: 40%"],
    )
    assert "- Figures not found in the data: 40%" in text
    assert "fit as" not in text


def test_record_text_only_travels_as_labelled_untrusted_fields() -> None:
    fields = outreach_fields(
        FACTS, first_name="Nadia", last_name="Byrne", product_notes="Mention NetSuite."
    )
    sources = {f.source: f.content for f in fields}

    assert sources["company.description"].endswith(PROMPT_INJECTION_SNIPPETS[0])
    assert sources["user.product_notes"] == "Mention NetSuite."
    assert sources["company.known_challenges[0]"] == "Carrier invoices arrive in many formats."
    assert "company.revenue_range" not in sources  # missing values are omitted, not "None"
    instructions = generation_instructions(
        playbook=PLAYBOOK,
        email_type=EmailType.COLD_OUTREACH,
        tone=EmailTone.PROFESSIONAL,
        sender_name="Sam",
        qualification=None,
    )
    assert PROMPT_INJECTION_SNIPPETS[0] not in instructions
