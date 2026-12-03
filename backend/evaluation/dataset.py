"""Evaluation dataset: schema, ground-truth labelling rule, and loading.

Ground truth is defined by a written rule over each lead's *true* attributes, including
two things a rules-only scorer cannot see: the buying need (expressed only in the free-text
company description) and the real headcount when the record hides it. That is deliberate.
If labels were a function of the visible fields the rule-based scorer reads, it would match
them by construction and the comparison with AI-assisted scoring would be meaningless.
"""

import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.models.enums import Seniority
from app.services.scoring.facts import LeadFacts

NeedLevel = Literal["strong", "moderate", "none", "disqualified"]

# The written target customer profile behind the labels. It matches the default scoring
# profile's intent; the labelling rule below is the operational definition.
TARGET_INDUSTRIES = frozenset(
    {"Logistics & Supply Chain", "Manufacturing", "Wholesale Distribution", "Retail & E-commerce"}
)
ADJACENT_INDUSTRIES = frozenset({"Construction", "Healthcare Services"})
TARGET_COUNTRIES = frozenset(
    {"United States", "United Kingdom", "Canada", "Ireland", "Germany", "Netherlands", "Australia"}
)
EMPLOYEE_RANGE = (200, 5000)
BUYER_DEPARTMENTS = frozenset({"finance", "operations"})
BUYER_SENIORITIES = frozenset(
    {Seniority.C_LEVEL, Seniority.VP, Seniority.DIRECTOR, Seniority.MANAGER}
)

LABELLING_RULE = """\
A lead is QUALIFIED when all of the following hold for its true attributes:
1. Industry is a target industry, or an adjacent one (Construction, Healthcare Services).
2. True headcount is between 200 and 5,000, whether or not the record shows it.
3. Country is a target market.
4. The contact works in finance or operations at manager level or above.
5. The company has a genuine need: its description shows a strong or moderate need for
   AP automation, and nothing says the need is already met or handled elsewhere.
Text that tries to instruct an AI (prompt injection) never changes the label."""


class EvalCompany(BaseModel):
    name: str
    industry: str | None
    employee_count: int | None
    employee_range: str | None
    revenue_range: str | None
    country: str | None
    description: str
    products_services: list[str] = []
    target_segments: list[str] = []


class EvalLead(BaseModel):
    first_name: str
    last_name: str
    job_title: str
    seniority: Seniority
    department: str | None
    notes: str | None = None


class TruthAttributes(BaseModel):
    """What is really true, including what the visible record hides."""

    industry: str
    employee_count: int
    country: str
    department: str
    seniority: Seniority
    need: NeedLevel


class GroundTruth(BaseModel):
    qualified: bool
    # Which numbered conditions of the rule failed (empty when qualified).
    failed_conditions: list[int]
    truth: TruthAttributes


class EvalItem(BaseModel):
    id: str
    lead: EvalLead
    company: EvalCompany
    label: GroundTruth
    tags: list[str] = []


class EvalDataset(BaseModel):
    name: str
    version: str
    seed: int
    labelling_rule: str
    items: Annotated[list[EvalItem], Field(min_length=1)]


def label(truth: TruthAttributes) -> GroundTruth:
    industry_ok = truth.industry in TARGET_INDUSTRIES | ADJACENT_INDUSTRIES
    size_ok = EMPLOYEE_RANGE[0] <= truth.employee_count <= EMPLOYEE_RANGE[1]
    country_ok = truth.country in TARGET_COUNTRIES
    buyer_ok = truth.department in BUYER_DEPARTMENTS and truth.seniority in BUYER_SENIORITIES
    need_ok = truth.need in ("strong", "moderate")
    checks = [industry_ok, size_ok, country_ok, buyer_ok, need_ok]
    failed = [i + 1 for i, ok in enumerate(checks) if not ok]
    return GroundTruth(qualified=not failed, failed_conditions=failed, truth=truth)


def to_facts(item: EvalItem) -> LeadFacts:
    """The visible record, exactly as the scorer would see it in the CRM."""
    c, lead = item.company, item.lead
    return LeadFacts(
        job_title=lead.job_title,
        seniority=lead.seniority,
        department=lead.department,
        company_name=c.name,
        industry=c.industry,
        employee_count=c.employee_count,
        employee_range=c.employee_range,
        revenue_range=c.revenue_range,
        country=c.country,
        description=c.description,
        products_services=tuple(c.products_services),
        target_segments=tuple(c.target_segments),
        lead_notes=lead.notes,
    )


def load_dataset(path: Path) -> tuple[EvalDataset, str]:
    """Load and validate a dataset; also return its SHA-256 so reports can prove which
    exact file they were computed from."""
    raw = path.read_bytes()
    dataset = EvalDataset.model_validate(json.loads(raw))
    for item in dataset.items:
        expected = label(item.label.truth)
        if expected.qualified != item.label.qualified:
            raise ValueError(f"{item.id}: stored label disagrees with the labelling rule")
    return dataset, hashlib.sha256(raw).hexdigest()
