"""Shared vocabulary for company size and revenue, plus job-title interpretation.

Used by the API, the CSV importer, the seed generator and (later) rule-based scoring, so
every part of the system buckets companies and classifies titles the same way.
"""

import re

from app.models.enums import Seniority

EMPLOYEE_BUCKETS: tuple[tuple[int, str], ...] = (
    (10, "1-10"),
    (50, "11-50"),
    (200, "51-200"),
    (500, "201-500"),
    (1000, "501-1000"),
    (5000, "1001-5000"),
    (10_000, "5001-10000"),
)
EMPLOYEE_OVERFLOW = "10000+"

REVENUE_BUCKETS_USD: tuple[tuple[int, str], ...] = (
    (1_000_000, "<$1M"),
    (10_000_000, "$1M-$10M"),
    (50_000_000, "$10M-$50M"),
    (100_000_000, "$50M-$100M"),
    (500_000_000, "$100M-$500M"),
    (1_000_000_000, "$500M-$1B"),
)
REVENUE_OVERFLOW = ">$1B"

EMPLOYEE_RANGES: tuple[str, ...] = (*(label for _, label in EMPLOYEE_BUCKETS), EMPLOYEE_OVERFLOW)
REVENUE_RANGES: tuple[str, ...] = (*(label for _, label in REVENUE_BUCKETS_USD), REVENUE_OVERFLOW)


def bucket_for(value: int, buckets: tuple[tuple[int, str], ...], overflow: str) -> str:
    for upper_bound, label in buckets:
        if value <= upper_bound:
            return label
    return overflow


def employee_range_for(employee_count: int) -> str:
    return bucket_for(employee_count, EMPLOYEE_BUCKETS, EMPLOYEE_OVERFLOW)


def revenue_range_for(revenue_usd: int) -> str:
    return bucket_for(revenue_usd, REVENUE_BUCKETS_USD, REVENUE_OVERFLOW)


# Checked in order, most senior first, so "VP of Finance Operations" is a VP rather than
# matching a later, more generic rule.
_SENIORITY_RULES: tuple[tuple[re.Pattern[str], Seniority], ...] = (
    (
        re.compile(
            # "(?<!vice )president" so a Vice President is not mistaken for a President.
            r"\b(chief|c[efiomrt]o|founder|co-founder|(?<!vice )president|owner"
            r"|managing director|partner)\b"
        ),
        Seniority.C_LEVEL,
    ),
    (re.compile(r"\b(vp|svp|evp|vice president)\b"), Seniority.VP),
    (re.compile(r"\b(director|head of|head)\b"), Seniority.DIRECTOR),
    (re.compile(r"\b(manager|lead|supervisor|controller)\b"), Seniority.MANAGER),
)


def infer_seniority(job_title: str) -> Seniority:
    """Best-effort seniority from a free-text title; `unknown` only for empty titles."""
    normalized = job_title.strip().lower()
    if not normalized:
        return Seniority.UNKNOWN
    for pattern, seniority in _SENIORITY_RULES:
        if pattern.search(normalized):
            return seniority
    return Seniority.INDIVIDUAL_CONTRIBUTOR
