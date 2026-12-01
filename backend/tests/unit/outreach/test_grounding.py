import pytest

from app.services.outreach.grounding import (
    MAX_RECOMMENDED_WORDS,
    FactClaim,
    GroundingReport,
    check_grounding,
)

SOURCES = {
    "lead.first_name": "Nadia",
    "lead.job_title": "Financial Controller",
    "company.name": "BrightPath Freight",
    "company.description": (
        "BrightPath Freight is an Ireland-based logistics provider. Invoice volume has roughly "
        "doubled since 2024 while the AP team has stayed the same size."
    ),
    "lead.notes": "Attended our webinar on month-end close.",
}
TRUSTED = "Ledgerly automates accounts payable. Typical customers process 2,000+ invoices a month."
IDENTITY = ["Nadia", "BrightPath Freight"]
GOOD_BODY = (
    "Hi Nadia, I noticed invoice volume at BrightPath has roughly doubled since 2024 while "
    "your AP team stayed the same size. Ledgerly helps absorb that. Worth a 15-minute call?"
)
NEED_CLAIM = FactClaim(
    fact="Invoice volume roughly doubled since 2024 with the same AP team",
    source="company.description",
)


def _check(
    body: str = GOOD_BODY,
    claims: list[FactClaim] | None = None,
    subject: str = "Invoice growth at BrightPath",
) -> GroundingReport:
    return check_grounding(
        subject=subject,
        body=body,
        claims=claims if claims is not None else [NEED_CLAIM],
        sources=SOURCES,
        trusted_context=TRUSTED,
        identity_terms=IDENTITY,
    )


def test_a_paraphrased_fact_from_the_record_is_grounded_and_personal() -> None:
    report = _check()

    assert report.grounded and report.personalized
    assert report.fact_checks[0].supported and report.fact_checks[0].used_in_body
    assert report.warnings == []


def test_name_company_and_title_alone_are_not_personalisation() -> None:
    body = (
        "Hi Nadia, as Financial Controller at BrightPath Freight you care about efficiency. Chat?"
    )
    report = _check(
        body,
        [
            FactClaim(fact="Nadia is the Financial Controller", source="lead.job_title"),
            FactClaim(fact="BrightPath Freight", source="company.name"),
        ],
    )

    assert report.grounded  # nothing false was said ...
    assert not report.personalized  # ... but nothing specific either
    assert report.problems()[0].startswith("The email isn't personalised")


def test_invented_facts_are_unsupported() -> None:
    report = _check(
        "Congrats on opening 12 new depots, Nadia!",
        [FactClaim(fact="BrightPath opened 12 new depots", source="company.description")],
    )

    assert not report.grounded
    assert report.fact_checks[0].supported is False
    assert report.fact_checks[0].note == "Not found in the cited source."


def test_citing_a_source_that_was_not_provided_is_unsupported() -> None:
    report = _check(
        claims=[NEED_CLAIM, FactClaim(fact="They use SAP", source="company.tech_stack")]
    )

    sap = report.fact_checks[1]
    assert (sap.supported, sap.note) == (False, "Cited a source that wasn't provided.")
    assert not report.grounded


def test_a_true_fact_with_a_changed_number_is_unsupported() -> None:
    report = _check(
        claims=[
            FactClaim(
                fact="Invoice volume roughly doubled since 2023", source="company.description"
            )
        ]
    )
    assert not report.fact_checks[0].supported


def test_facts_listed_but_not_used_are_reported() -> None:
    report = _check(
        claims=[
            NEED_CLAIM,
            FactClaim(fact="Attended our webinar on month-end close", source="lead.notes"),
        ]
    )

    assert report.grounded
    assert report.fact_checks[1].used_in_body is False
    assert any("not used in the email" in w for w in report.warnings)


@pytest.mark.parametrize(
    ("body", "invented"),
    [
        (GOOD_BODY + " Clients cut AP costs by 40%.", ["40%"]),
        (GOOD_BODY + " We saved Acme $250,000 last year.", ["$250,000"]),
        (GOOD_BODY + " Over 300 companies trust us.", ["300"]),
    ],
)
def test_invented_figures_are_flagged(body: str, invented: list[str]) -> None:
    report = _check(body)
    assert report.unverified_figures == invented
    assert not report.grounded


def test_figures_from_the_record_playbook_and_meeting_lengths_are_fine() -> None:
    body = GOOD_BODY + " Teams processing 2,000+ invoices a month see the most benefit. 30 minutes?"
    assert _check(body).unverified_figures == []


@pytest.mark.parametrize("placeholder", ["[First Name]", "{{company}}", "<COMPANY>", "TBD"])
def test_placeholders_are_flagged(placeholder: str) -> None:
    report = _check(GOOD_BODY.replace("Nadia", placeholder))
    assert placeholder in report.placeholders
    assert not report.grounded


def test_long_emails_get_a_length_warning() -> None:
    long_body = GOOD_BODY + " More context." * 80
    report = _check(long_body)
    assert report.word_count > MAX_RECOMMENDED_WORDS
    assert any("aim for under" in w for w in report.warnings)
