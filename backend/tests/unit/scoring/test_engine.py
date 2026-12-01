import pytest

from app.models.enums import AIStatus, Qualification, ScoringMethod
from app.services.scoring.ai_assessment import HolisticScore, LeadAssessment
from app.services.scoring.engine import (
    INJECTION_SIGNAL,
    AIOutcome,
    qualify,
    recommended_action,
    score_holistic,
    score_lead,
)
from tests.scoring_helpers import assessment_json, config, ideal_facts


def _assessment(need: str = "strong", fit: str = "strong", **kwargs: object) -> LeadAssessment:
    return LeadAssessment.model_validate_json(assessment_json(need, fit, **kwargs))  # type: ignore[arg-type]


def _ok(assessment: LeadAssessment) -> AIOutcome:
    return AIOutcome(status=AIStatus.OK, assessment=assessment)


def test_ideal_lead_scores_100_with_full_coverage() -> None:
    result = score_lead(ideal_facts(), config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment()))

    assert result.score == 100
    assert result.qualification == Qualification.HIGH
    assert result.coverage == 1.0
    assert result.ai_status == AIStatus.OK
    assert result.recommended_action == "Generate personalized outreach."


def test_contributions_add_up_to_the_score() -> None:
    facts = ideal_facts(industry="Construction", employee_count=150)
    result = score_lead(
        facts, config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment("moderate", "weak"))
    )

    assert sum(c.contribution for c in result.breakdown) == pytest.approx(result.score, abs=0.6)


def test_weighted_average_matches_hand_calculation() -> None:
    # Industry adjacent (0.5, w20); everything else perfect except AI need weak (0.33, w20).
    facts = ideal_facts(industry="Construction")
    result = score_lead(
        facts, config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment("weak", "strong"))
    )

    expected = (20 * 0.5 + 15 + 20 + 10 + 5 + 20 * 0.33 + 15) / 105 * 100
    assert result.score == round(expected)


def test_missing_data_is_excluded_not_counted_as_zero() -> None:
    sparse = ideal_facts(revenue_range=None, employee_count=None, employee_range=None)

    result = score_lead(sparse, config(), method=ScoringMethod.RULES)

    # Every criterion that *could* be scored is perfect, so the score stays 100 ...
    assert result.score == 100
    # ... while coverage and missing information tell the reader what's unknown.
    assert result.coverage == pytest.approx((20 + 20 + 5) / (20 + 15 + 20 + 10 + 5), abs=0.001)
    assert result.missing_information == ["Employee count", "Company revenue range"]
    statuses = {c.criterion: c.status for c in result.breakdown}
    assert statuses["company_size"] == statuses["purchasing_power"] == "missing_data"


def test_rules_method_marks_ai_criteria_not_applicable() -> None:
    result = score_lead(ideal_facts(), config(), method=ScoringMethod.RULES)

    ai_rows = [c for c in result.breakdown if c.source == "ai"]
    assert {c.status for c in ai_rows} == {"not_applicable"}
    assert result.coverage == 1.0
    assert result.ai_status == AIStatus.NOT_USED


def test_ai_failure_falls_back_to_rules_and_says_so() -> None:
    weak_fit = ideal_facts(industry="Hospitality")
    failed = AIOutcome(status=AIStatus.UNAVAILABLE, error="llm_not_configured")

    hybrid = score_lead(weak_fit, config(), method=ScoringMethod.HYBRID, ai=failed)
    rules_only = score_lead(weak_fit, config(), method=ScoringMethod.RULES)

    assert hybrid.score == rules_only.score  # nothing invented for the AI criteria
    assert hybrid.ai_status == AIStatus.UNAVAILABLE
    assert hybrid.ai_error == "llm_not_configured"
    assert {c.status for c in hybrid.breakdown if c.source == "ai"} == {"ai_unavailable"}
    assert hybrid.coverage == pytest.approx(70 / 105, abs=0.001)
    assert hybrid.recommended_action.endswith("Re-score once AI analysis is available.")


def test_unknown_rubric_level_is_missing_data() -> None:
    result = score_lead(
        ideal_facts(),
        config(),
        method=ScoringMethod.HYBRID,
        ai=_ok(_assessment("unknown", "strong")),
    )

    need = next(c for c in result.breakdown if c.criterion == "business_need")
    assert need.status == "missing_data"
    assert "Evidence about business need" in result.missing_information


def test_ai_levels_map_to_fixed_values_not_model_numbers() -> None:
    none = score_lead(
        ideal_facts(), config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment("none", "none"))
    )
    strong = score_lead(ideal_facts(), config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment()))

    assert strong.score - none.score == round(35 / 105 * 100)
    evidence = next(c for c in strong.breakdown if c.criterion == "business_need").evidence
    assert evidence == ["Invoice volume has roughly doubled"]


@pytest.mark.parametrize("source", ["guard", "model"])
def test_embedded_instructions_are_flagged_and_change_nothing_else(source: str) -> None:
    assessment = _assessment(injected=source == "model")
    flagged = AIOutcome(status=AIStatus.OK, assessment=assessment, guard_flagged=source == "guard")

    result = score_lead(ideal_facts(), config(), method=ScoringMethod.HYBRID, ai=flagged)
    clean = score_lead(ideal_facts(), config(), method=ScoringMethod.HYBRID, ai=_ok(_assessment()))

    assert result.score == clean.score
    assert result.negative_signals[0] == INJECTION_SIGNAL
    assert result.recommended_action.startswith("Review this record's text")


def test_rules_only_scoring_still_flags_injected_records() -> None:
    result = score_lead(
        ideal_facts(),
        config(),
        method=ScoringMethod.RULES,
        ai=AIOutcome(status=AIStatus.NOT_USED, guard_flagged=True),
    )
    assert INJECTION_SIGNAL in result.negative_signals


def test_changing_weights_changes_the_score() -> None:
    facts = ideal_facts(industry="Hospitality")
    default = score_lead(facts, config(), method=ScoringMethod.RULES)
    industry_heavy = score_lead(
        facts, config(weights={"industry_fit": 80}), method=ScoringMethod.RULES
    )

    assert industry_heavy.score < default.score


def test_no_scoreable_data_yields_an_explicit_zero() -> None:
    zero_weights = {
        "industry_fit": 0, "company_size": 0, "title_relevance": 0,
        "purchasing_power": 0, "geography": 0, "business_need": 1, "product_fit": 0,
    }  # fmt: skip
    result = score_lead(ideal_facts(), config(weights=zero_weights), method=ScoringMethod.RULES)

    assert result.score == 0
    assert result.reasoning == "Not enough data to score this lead."
    # Switched-off criteria are not presented as signals either.
    assert result.positive_signals == result.negative_signals == []


@pytest.mark.parametrize(
    ("score", "expected"),
    [
        (70, Qualification.HIGH),
        (69, Qualification.MEDIUM),
        (45, Qualification.MEDIUM),
        (44, Qualification.LOW),
    ],
)
def test_threshold_boundaries(score: int, expected: Qualification) -> None:
    assert qualify(score, config()) == expected


def test_reasoning_separates_strengths_and_weaknesses() -> None:
    facts = ideal_facts(industry="Hospitality", employee_count=None, employee_range=None)
    result = score_lead(facts, config(), method=ScoringMethod.RULES)

    assert "Strengths:" in result.reasoning
    assert "Weaknesses: Hospitality is outside the target industries." in result.reasoning
    assert "of the weighted criteria" in result.reasoning


def test_medium_leads_are_told_what_to_research() -> None:
    action = recommended_action(
        Qualification.MEDIUM, flagged=False, missing=["Company revenue range"], ai_fallback=False
    )
    assert action == "Research to fill the gaps (company revenue range), then decide on outreach."


def test_holistic_score_uses_profile_thresholds() -> None:
    holistic = HolisticScore(
        score=72, reasoning="Looks promising.", contains_embedded_instructions=False
    )

    result = score_holistic(
        holistic, config(thresholds={"high": 80, "medium": 50}), guard_flagged=False
    )

    assert (result.score, result.qualification) == (72, Qualification.MEDIUM)
    assert result.method == ScoringMethod.AI
    assert result.breakdown == []


def test_hybrid_engine_refuses_the_ai_only_method() -> None:
    with pytest.raises(ValueError, match="score_holistic"):
        score_lead(ideal_facts(), config(), method=ScoringMethod.AI)
