import pytest

from app.models.enums import Seniority
from app.services.firmographics import employee_range_for, infer_seniority, revenue_range_for


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Chief Financial Officer", Seniority.C_LEVEL),
        ("CFO", Seniority.C_LEVEL),
        ("Co-Founder & CEO", Seniority.C_LEVEL),
        ("Managing Director", Seniority.C_LEVEL),
        ("VP of Finance Operations", Seniority.VP),
        ("Senior Vice President, Procurement", Seniority.VP),
        ("President", Seniority.C_LEVEL),
        ("SVP & Chief Revenue Officer", Seniority.C_LEVEL),
        ("Head of Accounts Payable", Seniority.DIRECTOR),
        ("Finance Director", Seniority.DIRECTOR),
        ("Financial Controller", Seniority.MANAGER),
        ("AP Team Lead", Seniority.MANAGER),
        ("Senior Accountant", Seniority.INDIVIDUAL_CONTRIBUTOR),
        ("   ", Seniority.UNKNOWN),
    ],
)
def test_infer_seniority(title: str, expected: Seniority) -> None:
    assert infer_seniority(title) == expected


def test_title_words_are_matched_whole_not_as_substrings() -> None:
    # "director" must not be found inside "directory", nor "cto" inside "doctor".
    assert infer_seniority("Directory Services Specialist") == Seniority.INDIVIDUAL_CONTRIBUTOR
    assert infer_seniority("Doctor of Physiotherapy") == Seniority.INDIVIDUAL_CONTRIBUTOR


@pytest.mark.parametrize(
    ("count", "expected"),
    [(1, "1-10"), (10, "1-10"), (11, "11-50"), (5000, "1001-5000"), (10_001, "10000+")],
)
def test_employee_range_boundaries(count: int, expected: str) -> None:
    assert employee_range_for(count) == expected


def test_revenue_range_overflow() -> None:
    assert revenue_range_for(2_000_000_000) == ">$1B"
    assert revenue_range_for(5_000_000) == "$1M-$10M"
