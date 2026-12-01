"""Deterministic criteria computed from dataset fields.

Each rule returns a value in [0, 1] with a human-readable rationale, or `None` when the
data it needs is missing. Missing data is never treated as a zero: it is excluded from
the weighted average and reported, so a sparse record isn't silently punished.
"""

import re
from dataclasses import dataclass

from app.models.enums import Seniority
from app.schemas.scoring import ScoringConfig
from app.services.scoring.facts import LeadFacts


@dataclass(frozen=True)
class RuleOutcome:
    value: float | None
    rationale: str
    # What would be needed to evaluate this criterion, when `value` is None.
    missing: str | None = None


# How much a buyer at each level can drive a purchase on their own.
_AUTHORITY: dict[Seniority, float] = {
    Seniority.C_LEVEL: 1.0,
    Seniority.VP: 0.9,
    Seniority.DIRECTOR: 0.8,
    Seniority.MANAGER: 0.6,
    Seniority.INDIVIDUAL_CONTRIBUTOR: 0.3,
    Seniority.UNKNOWN: 0.3,
}

# Budget headroom by revenue band; bands match app.services.firmographics.
_REVENUE_CAPACITY: dict[str, float] = {
    "<$1M": 0.1,
    "$1M-$10M": 0.3,
    "$10M-$50M": 0.55,
    "$50M-$100M": 0.75,
    "$100M-$500M": 0.9,
    "$500M-$1B": 1.0,
    ">$1B": 1.0,
}

_RANGE_BOUNDS = re.compile(r"^(\d+)-(\d+)$")


def _normalise(term: str) -> str:
    return " ".join(term.lower().split())


def industry_fit(facts: LeadFacts, config: ScoringConfig) -> RuleOutcome:
    if not facts.industry:
        return RuleOutcome(None, "Industry is not recorded.", missing="Company industry")
    industry = _normalise(facts.industry)
    if industry in {_normalise(i) for i in config.target_industries}:
        return RuleOutcome(1.0, f"{facts.industry} is a target industry.")
    if industry in {_normalise(i) for i in config.adjacent_industries}:
        return RuleOutcome(0.5, f"{facts.industry} is adjacent to the target industries.")
    return RuleOutcome(0.0, f"{facts.industry} is outside the target industries.")


def _estimated_headcount(facts: LeadFacts) -> int | None:
    if facts.employee_count is not None:
        return facts.employee_count
    if facts.employee_range:
        match = _RANGE_BOUNDS.match(facts.employee_range)
        if match:
            # The midpoint of a recorded band is a fair estimate for a fit check.
            return (int(match.group(1)) + int(match.group(2))) // 2
        if facts.employee_range.endswith("+"):
            return int(facts.employee_range.rstrip("+")) * 3 // 2
    return None


def company_size(facts: LeadFacts, config: ScoringConfig) -> RuleOutcome:
    headcount = _estimated_headcount(facts)
    if headcount is None:
        return RuleOutcome(None, "Company size is not recorded.", missing="Employee count")
    low, high = config.employee_range.min, config.employee_range.max
    label = (
        f"{headcount:,} employees" if facts.employee_count else f"{facts.employee_range} employees"
    )
    if low <= headcount <= high:
        return RuleOutcome(1.0, f"{label} is within the target range ({low:,}-{high:,}).")
    # Fit decays with distance from the range and reaches zero at a quarter of the
    # minimum (or four times the maximum): 150 people is close to a 200 minimum, 20 isn't.
    ratio = headcount / low if headcount < low else high / headcount
    value = max(0.0, (ratio - 0.25) / 0.75)
    direction = "below" if headcount < low else "above"
    return RuleOutcome(
        round(value, 3), f"{label} is {direction} the target range ({low:,}-{high:,})."
    )


def title_relevance(facts: LeadFacts, config: ScoringConfig) -> RuleOutcome:
    title = _normalise(facts.job_title)
    keyword_hit = next((k for k in config.target_title_keywords if _normalise(k) in title), None)
    department_hit = bool(facts.department) and _normalise(facts.department or "") in {
        _normalise(d) for d in config.target_departments
    }
    function_match = keyword_hit is not None or department_hit

    seniority_value = _AUTHORITY[facts.seniority]
    if facts.seniority not in config.target_seniorities:
        seniority_value *= 0.5
    # Function matters more than rank: a finance analyst is a better contact for a
    # finance product than a sales VP.
    value = 0.6 * float(function_match) + 0.4 * seniority_value

    if function_match:
        reason = f"'{facts.job_title}' works in a target function"
    else:
        reason = f"'{facts.job_title}' is outside the target functions"
    seniority_label = facts.seniority.value.replace("_", " ")
    in_target = "a target" if facts.seniority in config.target_seniorities else "not a target"
    return RuleOutcome(round(value, 3), f"{reason}; {seniority_label} is {in_target} seniority.")


def purchasing_power(facts: LeadFacts, config: ScoringConfig) -> RuleOutcome:
    capacity = _REVENUE_CAPACITY.get(facts.revenue_range or "")
    if capacity is None:
        return RuleOutcome(
            None,
            "Revenue is not recorded, so budget can't be judged.",
            missing="Company revenue range",
        )
    authority = _AUTHORITY[facts.seniority]
    value = 0.6 * capacity + 0.4 * authority
    return RuleOutcome(
        round(value, 3),
        f"Revenue {facts.revenue_range}; contact seniority: "
        f"{facts.seniority.value.replace('_', ' ')}.",
    )


def geography(facts: LeadFacts, config: ScoringConfig) -> RuleOutcome | None:
    """None (rather than an outcome) when the profile has no target markets at all."""
    if not config.target_countries:
        return None
    if not facts.country:
        return RuleOutcome(None, "Country is not recorded.", missing="Company country")
    if _normalise(facts.country) in {_normalise(c) for c in config.target_countries}:
        return RuleOutcome(1.0, f"{facts.country} is a target market.")
    return RuleOutcome(0.0, f"{facts.country} is outside the target markets.")
