"""Combine criteria into a final score. Pure functions: no I/O, fully deterministic.

score    = sum(weight * value) / sum(weight of criteria that could be evaluated) * 100
coverage = evaluated weight / weight of every criterion that applies to this method

Criteria without data are excluded from the average (and listed as missing) rather than
counted as zero; coverage tells the reader how much of the picture the score is based on.
"""

from dataclasses import dataclass, field
from typing import Literal

from app.models.enums import AIStatus, Qualification, ScoringMethod
from app.schemas.scoring import (
    AI_CRITERIA,
    CriterionName,
    CriterionResult,
    CriterionStatus,
    ScoringConfig,
)
from app.services.scoring import rules
from app.services.scoring.ai_assessment import LEVEL_VALUES, HolisticScore, LeadAssessment
from app.services.scoring.facts import LeadFacts

INJECTION_SIGNAL = "The record contains instructions aimed at AI tools; they were ignored."
_MAX_LIST = 8


@dataclass(frozen=True)
class AIOutcome:
    """What happened to the AI part of a hybrid score."""

    status: AIStatus
    assessment: LeadAssessment | None = None
    # Error code when the AI part failed, e.g. "llm_not_configured".
    error: str | None = None
    guard_flagged: bool = False


@dataclass(frozen=True)
class ScoreResult:
    method: ScoringMethod
    score: int
    qualification: Qualification
    coverage: float | None
    breakdown: list[CriterionResult]
    reasoning: str
    positive_signals: list[str]
    negative_signals: list[str]
    missing_information: list[str]
    recommended_action: str
    ai_status: AIStatus
    ai_error: str | None = None


@dataclass
class _Draft:
    criterion: CriterionName
    source: Literal["rules", "ai"]
    status: CriterionStatus
    value: float | None
    weight: int
    rationale: str
    evidence: list[str] = field(default_factory=list)


def qualify(score: int, config: ScoringConfig) -> Qualification:
    if score >= config.thresholds.high:
        return Qualification.HIGH
    if score >= config.thresholds.medium:
        return Qualification.MEDIUM
    return Qualification.LOW


def _dedupe(items: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for item in items:
        key = item.strip()
        if key and key.lower() not in {k.lower() for k in seen}:
            seen[key] = None
    return list(seen)[:_MAX_LIST]


def _rule_drafts(facts: LeadFacts, config: ScoringConfig) -> tuple[list[_Draft], list[str]]:
    weights = config.weights
    outcomes: list[tuple[CriterionName, rules.RuleOutcome | None]] = [
        ("industry_fit", rules.industry_fit(facts, config)),
        ("company_size", rules.company_size(facts, config)),
        ("title_relevance", rules.title_relevance(facts, config)),
        ("purchasing_power", rules.purchasing_power(facts, config)),
        ("geography", rules.geography(facts, config)),
    ]
    drafts, missing = [], []
    for name, outcome in outcomes:
        weight = getattr(weights, name)
        if outcome is None:
            drafts.append(
                _Draft(
                    name, "rules", "not_applicable", None, weight, "No target markets configured."
                )
            )
            continue
        status: CriterionStatus = "scored" if outcome.value is not None else "missing_data"
        drafts.append(_Draft(name, "rules", status, outcome.value, weight, outcome.rationale))
        if outcome.missing:
            missing.append(outcome.missing)
    return drafts, missing


def _ai_drafts(ai: AIOutcome, config: ScoringConfig) -> tuple[list[_Draft], list[str]]:
    drafts, missing = [], []
    for name in AI_CRITERIA:
        weight = getattr(config.weights, name)
        if ai.assessment is None:
            reason = f"AI analysis unavailable ({ai.error or 'not run'})."
            drafts.append(_Draft(name, "ai", "ai_unavailable", None, weight, reason))
            continue
        rubric = getattr(ai.assessment, name)
        label = name.replace("_", " ")
        if rubric.level == "unknown":
            drafts.append(
                _Draft(name, "ai", "missing_data", None, weight, rubric.rationale, rubric.evidence)
            )
            missing.append(f"Evidence about {label}")
        else:
            drafts.append(
                _Draft(
                    name,
                    "ai",
                    "scored",
                    LEVEL_VALUES[rubric.level],
                    weight,
                    f"{rubric.level.capitalize()} {label}: {rubric.rationale}",
                    rubric.evidence,
                )
            )
    return drafts, missing


def _finalise(drafts: list[_Draft]) -> tuple[int, float | None, list[CriterionResult]]:
    scored = [d for d in drafts if d.status == "scored" and d.weight > 0]
    scored_weight = sum(d.weight for d in scored)
    applicable_weight = sum(d.weight for d in drafts if d.status != "not_applicable")
    raw = (
        sum(d.weight * (d.value or 0.0) for d in scored) / scored_weight * 100
        if scored_weight
        else 0.0
    )
    results = [
        CriterionResult(
            criterion=d.criterion,
            source=d.source,
            status=d.status,
            value=d.value,
            weight=d.weight,
            contribution=(
                round(d.weight * (d.value or 0.0) / scored_weight * 100, 2) if d in scored else 0.0
            ),
            rationale=d.rationale,
            evidence=d.evidence,
        )
        for d in drafts
    ]
    coverage = round(scored_weight / applicable_weight, 3) if applicable_weight else None
    return round(raw), coverage, results


def recommended_action(
    qualification: Qualification, *, flagged: bool, missing: list[str], ai_fallback: bool
) -> str:
    """Deterministic next step, so the same score always leads to the same advice."""
    if qualification == Qualification.HIGH:
        action = "Generate personalized outreach."
    elif qualification == Qualification.MEDIUM:
        action = (
            f"Research to fill the gaps ({missing[0].lower()}), then decide on outreach."
            if missing
            else "Nurture with a product introduction."
        )
    else:
        action = "Deprioritise for now; revisit if the company's situation changes."
    if flagged:
        action = (
            "Review this record's text before any outreach (it contains embedded instructions). "
            + action
        )
    if ai_fallback:
        action += " Re-score once AI analysis is available."
    return action


def _reasoning(
    score: int,
    qualification: Qualification,
    results: list[CriterionResult],
    summary: str | None,
    coverage: float | None,
) -> str:
    # A weight of zero means the user switched the criterion off: it neither explains the
    # score nor appears as a signal.
    scored = [r for r in results if r.status == "scored" and r.weight > 0]
    if not scored:
        return "Not enough data to score this lead."
    # Strengths and weaknesses are reported separately so a low score never opens with
    # its best criterion as if that explained the result.
    strengths = sorted(
        (r for r in scored if (r.value or 0.0) >= 0.5), key=lambda r: r.contribution, reverse=True
    )[:2]
    weaknesses = sorted(
        (r for r in scored if (r.value or 0.0) < 0.5), key=lambda r: r.value or 0.0
    )[:2]
    parts = [f"{score}/100 ({qualification.value})."]
    if strengths:
        parts.append("Strengths: " + " ".join(r.rationale for r in strengths))
    if weaknesses:
        parts.append("Weaknesses: " + " ".join(r.rationale for r in weaknesses))
    if summary:
        parts.append(f"AI assessment: {summary}")
    if coverage is not None and coverage < 1:
        parts.append(f"Based on {coverage:.0%} of the weighted criteria; the rest lacked data.")
    return " ".join(parts)


def score_lead(
    facts: LeadFacts, config: ScoringConfig, *, method: ScoringMethod, ai: AIOutcome | None = None
) -> ScoreResult:
    """Score with rules only (method=rules) or rules plus AI rubric (method=hybrid)."""
    if method == ScoringMethod.AI:
        raise ValueError("Use score_holistic for the AI-only method")
    ai = ai or AIOutcome(status=AIStatus.NOT_USED)

    drafts, missing = _rule_drafts(facts, config)
    if method == ScoringMethod.HYBRID:
        ai_drafts, ai_missing = _ai_drafts(ai, config)
        drafts += ai_drafts
        missing += ai_missing
    else:
        drafts += [
            _Draft(
                name,
                "ai",
                "not_applicable",
                None,
                getattr(config.weights, name),
                "Rules-only scoring.",
            )
            for name in AI_CRITERIA
        ]

    score, coverage, results = _finalise(drafts)
    qualification = qualify(score, config)
    assessment = ai.assessment
    flagged = ai.guard_flagged or bool(assessment and assessment.contains_embedded_instructions)

    counted_rules = [
        r for r in results if r.source == "rules" and r.status == "scored" and r.weight > 0
    ]
    positive = [r.rationale for r in counted_rules if (r.value or 0) >= 0.75]
    negative = [r.rationale for r in counted_rules if (r.value or 0) <= 0.25]
    if assessment:
        positive += assessment.positive_signals
        negative += assessment.negative_signals
        missing += assessment.missing_information
    if flagged:
        negative.insert(0, INJECTION_SIGNAL)

    ai_fallback = method == ScoringMethod.HYBRID and ai.status != AIStatus.OK
    missing = _dedupe(missing)
    return ScoreResult(
        method=method,
        score=score,
        qualification=qualification,
        coverage=coverage,
        breakdown=results,
        reasoning=_reasoning(
            score, qualification, results, assessment.summary if assessment else None, coverage
        ),
        positive_signals=_dedupe(positive),
        negative_signals=_dedupe(negative),
        missing_information=missing,
        recommended_action=recommended_action(
            qualification, flagged=flagged, missing=missing, ai_fallback=ai_fallback
        ),
        ai_status=ai.status,
        ai_error=ai.error,
    )


def score_holistic(
    holistic: HolisticScore, config: ScoringConfig, *, guard_flagged: bool
) -> ScoreResult:
    """AI-only baseline: the model's own number, with our thresholds applied."""
    qualification = qualify(holistic.score, config)
    flagged = guard_flagged or holistic.contains_embedded_instructions
    negative = list(holistic.negative_signals)
    if flagged:
        negative.insert(0, INJECTION_SIGNAL)
    missing = _dedupe(holistic.missing_information)
    return ScoreResult(
        method=ScoringMethod.AI,
        score=holistic.score,
        qualification=qualification,
        coverage=None,
        breakdown=[],
        reasoning=f"{holistic.score}/100 ({qualification.value}). {holistic.reasoning}",
        positive_signals=_dedupe(holistic.positive_signals),
        negative_signals=_dedupe(negative),
        missing_information=missing,
        recommended_action=recommended_action(
            qualification, flagged=flagged, missing=missing, ai_fallback=False
        ),
        ai_status=AIStatus.OK,
    )
