import pytest
from pydantic import ValidationError

from app.models.enums import Seniority
from app.schemas.scoring import ScoringConfig
from app.services.scoring import rules
from tests.scoring_helpers import config, ideal_facts

# --- configuration ---


def test_default_profile_is_valid() -> None:
    assert config().weights.geography == 5


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"thresholds": {"high": 40, "medium": 60}}, "lower than thresholds.high"),
        ({"employee_range": {"min": 5000, "max": 200}}, "must not exceed"),
        (
            {
                "weights": {
                    k: 0
                    for k in (
                        "industry_fit",
                        "company_size",
                        "title_relevance",
                        "purchasing_power",
                        "geography",
                        "business_need",
                        "product_fit",
                    )
                }
            },
            "at least one criterion",
        ),
        ({"target_departments": [], "target_title_keywords": []}, "target_departments"),
        ({"target_industries": []}, "target_industries"),
        ({"target_seniorities": ["emperor"]}, "target_seniorities"),
        ({"unexpected_setting": True}, "unexpected_setting"),
    ],
)
def test_invalid_configurations_are_rejected(overrides: dict[str, object], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        config(**overrides)


def test_geography_weight_is_optional_for_older_profiles() -> None:
    data = config().model_dump()
    del data["weights"]["geography"]
    assert ScoringConfig.model_validate(data).weights.geography == 0


# --- industry ---


@pytest.mark.parametrize(
    ("industry", "value"),
    [
        ("Manufacturing", 1.0),
        ("  manufacturing ", 1.0),
        ("Construction", 0.5),
        ("Hospitality", 0.0),
    ],
)
def test_industry_fit(industry: str, value: float) -> None:
    assert rules.industry_fit(ideal_facts(industry=industry), config()).value == value


def test_missing_industry_is_reported_not_scored_as_zero() -> None:
    outcome = rules.industry_fit(ideal_facts(industry=None), config())
    assert outcome.value is None
    assert outcome.missing == "Company industry"


# --- company size ---


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (200, 1.0),  # range bounds are inclusive
        (5000, 1.0),
        (150, 0.667),  # just under the minimum: still a reasonable fit
        (50, 0.0),  # a quarter of the minimum
        (10_000, 0.333),
        (20_000, 0.0),
    ],
)
def test_company_size_decays_outside_the_target_range(count: int, expected: float) -> None:
    assert rules.company_size(ideal_facts(employee_count=count), config()).value == expected


def test_company_size_falls_back_to_the_recorded_range() -> None:
    facts = ideal_facts(employee_count=None, employee_range="201-500")
    outcome = rules.company_size(facts, config())
    assert outcome.value == 1.0
    assert "201-500" in outcome.rationale


def test_unknown_company_size() -> None:
    outcome = rules.company_size(ideal_facts(employee_count=None, employee_range=None), config())
    assert (outcome.value, outcome.missing) == (None, "Employee count")


# --- title relevance ---


@pytest.mark.parametrize(
    ("title", "seniority", "department", "expected"),
    [
        ("Chief Financial Officer", Seniority.C_LEVEL, "finance", 1.0),
        ("Accounts Payable Manager", Seniority.MANAGER, "finance", 0.84),
        ("Accounts Payable Specialist", Seniority.INDIVIDUAL_CONTRIBUTOR, "finance", 0.66),
        ("Chief Executive Officer", Seniority.C_LEVEL, "executive", 0.4),
        ("Recruiter", Seniority.INDIVIDUAL_CONTRIBUTOR, "hr", 0.06),
    ],
)
def test_title_relevance_weighs_function_over_rank(
    title: str, seniority: Seniority, department: str, expected: float
) -> None:
    facts = ideal_facts(job_title=title, seniority=seniority, department=department)
    assert rules.title_relevance(facts, config()).value == expected


def test_title_keywords_match_without_a_department() -> None:
    facts = ideal_facts(
        job_title="Group Financial Controller", seniority=Seniority.MANAGER, department=None
    )
    assert rules.title_relevance(facts, config()).value == pytest.approx(0.84)


# --- purchasing power ---


def test_purchasing_power_combines_budget_and_authority() -> None:
    big_cfo = rules.purchasing_power(ideal_facts(revenue_range=">$1B"), config())
    small_ic = rules.purchasing_power(
        ideal_facts(revenue_range="<$1M", seniority=Seniority.INDIVIDUAL_CONTRIBUTOR), config()
    )
    assert big_cfo.value == 1.0
    assert small_ic.value == pytest.approx(0.18)


def test_unknown_revenue_is_missing() -> None:
    outcome = rules.purchasing_power(ideal_facts(revenue_range=None), config())
    assert (outcome.value, outcome.missing) == (None, "Company revenue range")


# --- geography ---


def test_geography() -> None:
    assert rules.geography(ideal_facts(country="Germany"), config()).value == 1.0  # type: ignore[union-attr]
    assert rules.geography(ideal_facts(country="Brazil"), config()).value == 0.0  # type: ignore[union-attr]
    assert rules.geography(ideal_facts(country=None), config()).missing == "Company country"  # type: ignore[union-attr]


def test_geography_is_not_applicable_without_target_markets() -> None:
    assert rules.geography(ideal_facts(country="Brazil"), config(target_countries=[])) is None
