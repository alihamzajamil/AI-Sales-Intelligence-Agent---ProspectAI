from dataclasses import dataclass, field

from app.models import Company, CompanyInsight, Lead
from app.models.enums import Provenance, Seniority


@dataclass(frozen=True)
class LeadFacts:
    """Everything scoring may look at, as plain data.

    Decoupled from the ORM so the same scorer runs on database records and on the
    evaluation dataset. Only dataset-provided information is included: AI-generated
    insights are left out so one model's inferences can't compound into the next score.
    """

    job_title: str
    seniority: Seniority
    department: str | None
    company_name: str
    industry: str | None
    employee_count: int | None
    employee_range: str | None
    revenue_range: str | None
    country: str | None
    description: str | None = None
    products_services: tuple[str, ...] = ()
    target_segments: tuple[str, ...] = ()
    sales_notes: str | None = None
    lead_notes: str | None = None
    known_challenges: tuple[str, ...] = field(default_factory=tuple)


def facts_from_records(
    lead: Lead, company: Company, insights: list[CompanyInsight] | None = None
) -> LeadFacts:
    return LeadFacts(
        job_title=lead.job_title,
        seniority=lead.seniority,
        department=lead.department,
        company_name=company.name,
        industry=company.industry,
        employee_count=company.employee_count,
        employee_range=company.employee_range,
        revenue_range=company.revenue_range,
        country=company.country,
        description=company.description,
        products_services=tuple(company.products_services or ()),
        target_segments=tuple(company.target_segments or ()),
        sales_notes=company.sales_notes,
        lead_notes=lead.notes,
        known_challenges=tuple(
            i.content for i in (insights or []) if i.provenance == Provenance.DATASET
        ),
    )
