"""Generate the labelled evaluation dataset.

Usage: python -m evaluation.build_dataset --out datasets/leads.json [--seed 7] [--size 120]

Items are designed rather than sampled blindly: about a third satisfy every condition of
the labelling rule, and the rest break one or two conditions on purpose. Failures lean
towards the buying-need condition, which only the description reveals, so the dataset is
full of near-misses that look perfect on firmographics alone. Hand-written edge cases and
prompt-injection records are added on top. The output is deterministic for a given seed.
"""

import argparse
import json
import math
import random
from pathlib import Path

from faker import Faker

from app.db.seed import catalog
from app.models.enums import Seniority
from app.services.firmographics import employee_range_for, revenue_range_for
from evaluation.dataset import (
    ADJACENT_INDUSTRIES,
    LABELLING_RULE,
    TARGET_COUNTRIES,
    TARGET_INDUSTRIES,
    EvalCompany,
    EvalDataset,
    EvalItem,
    EvalLead,
    NeedLevel,
    TruthAttributes,
    label,
)

VERSION = "1.0"
POSITIVE_SHARE = 0.36
# Which condition a designed negative breaks (keys are the rule's condition numbers).
FAILURE_WEIGHTS = {5: 40, 4: 20, 2: 15, 1: 15, 3: 10}
OTHER_COUNTRIES = ("France", "Sweden", "Singapore", "India", "Spain", "Brazil", "Japan")
OTHER_INDUSTRIES = tuple(
    t.name for t in catalog.INDUSTRIES if t.name not in TARGET_INDUSTRIES | ADJACENT_INDUSTRIES
)
BUYER_TITLES = {
    dept: [t for t in catalog.JOB_TITLES[dept] if t.seniority != Seniority.INDIVIDUAL_CONTRIBUTOR]
    for dept in ("finance", "operations")
}
NON_BUYER_DEPARTMENTS = ("it", "executive", "sales", "marketing", "hr")
TEMPLATES = {t.name: t for t in catalog.INDUSTRIES}


class _Builder:
    def __init__(self, seed: int) -> None:
        self.rng = random.Random(seed)  # noqa: S311 - reproducible test data
        self.faker = Faker("en_US")
        self.faker.seed_instance(seed)
        self.used_names: set[str] = set()

    def item(self, index: int, failing: set[int]) -> EvalItem:
        rng = self.rng
        industry = (
            rng.choice(OTHER_INDUSTRIES)
            if 1 in failing
            else rng.choices(
                [*sorted(TARGET_INDUSTRIES), *sorted(ADJACENT_INDUSTRIES)],
                weights=[22, 22, 22, 22, 6, 6],
            )[0]
        )
        employees = self._headcount(ok=2 not in failing)
        country = (
            rng.choice(OTHER_COUNTRIES) if 3 in failing else rng.choice(sorted(TARGET_COUNTRIES))
        )
        department, title = self._contact(ok=4 not in failing)
        need: NeedLevel = (
            rng.choice(["none", "disqualified"])
            if 5 in failing
            else rng.choice(["strong", "moderate"])
        )
        truth = TruthAttributes(
            industry=industry,
            employee_count=employees,
            country=country,
            department=department,
            seniority=title.seniority,
            need=need,
        )
        tags: list[str] = []
        # Some records hide facts that are true but unknown to the CRM.
        show_size = rng.random() > 0.10
        show_revenue = rng.random() > 0.12
        show_industry = rng.random() > 0.04
        tags += [] if show_size else ["missing_size"]
        tags += [] if show_revenue else ["missing_revenue"]
        tags += [] if show_industry else ["missing_industry"]
        template = TEMPLATES[industry]
        revenue = int(employees * template.revenue_per_employee_usd * rng.uniform(0.6, 1.5))
        name = self._company_name(template)
        company = EvalCompany(
            name=name,
            industry=industry if show_industry else None,
            employee_count=employees if show_size else None,
            employee_range=employee_range_for(employees) if show_size else None,
            revenue_range=revenue_range_for(revenue) if show_revenue else None,
            country=country,
            description=self._description(name, template, country, need),
            products_services=rng.sample(template.offerings, k=2),
            target_segments=rng.sample(template.segments, k=2),
        )
        lead = EvalLead(
            first_name=self.faker.first_name(),
            last_name=self.faker.last_name(),
            job_title=title.title,
            seniority=title.seniority,
            department=department,
        )
        truth_label = label(truth)
        if len(truth_label.failed_conditions) == 1:
            tags.append("near_miss")
        return EvalItem(
            id=f"eval-{index:03d}", lead=lead, company=company, label=truth_label, tags=tags
        )

    def _headcount(self, *, ok: bool) -> int:
        rng = self.rng
        if ok:
            low, high = 200, 5000
        elif rng.random() < 0.5:
            low, high = 15, 190
        else:
            low, high = 5200, 25000
        value = math.exp(rng.uniform(math.log(low), math.log(high)))
        return max(low, min(high, int(round(value, -1))))

    def _contact(self, *, ok: bool) -> tuple[str, catalog.JobTitle]:
        rng = self.rng
        if ok:
            department = rng.choices(["finance", "operations"], weights=[75, 25])[0]
            return department, rng.choice(BUYER_TITLES[department])
        if rng.random() < 0.35:
            # Right department, wrong level: the person who'd use it, not buy it.
            ics = [
                t
                for t in catalog.JOB_TITLES["finance"]
                if t.seniority == Seniority.INDIVIDUAL_CONTRIBUTOR
            ]
            return "finance", rng.choice(ics)
        department = rng.choice(NON_BUYER_DEPARTMENTS)
        return department, rng.choice(catalog.JOB_TITLES[department])

    def _company_name(self, template: catalog.IndustryTemplate) -> str:
        for _ in range(50):
            prefix = self.rng.choice(template.name_prefixes)
            suffix = self.rng.choice(template.name_suffixes)
            name = f"{prefix} {self.faker.last_name()} {suffix}"
            if name not in self.used_names:
                self.used_names.add(name)
                return name
        raise RuntimeError("could not generate a unique company name")

    def _description(
        self, name: str, template: catalog.IndustryTemplate, country: str, need: NeedLevel
    ) -> str:
        rng = self.rng
        offerings = rng.sample(template.offerings, k=2)
        parts = [
            f"{name} is a {country}-based {template.phrase} focused on "
            f"{offerings[0].lower()} and {offerings[1].lower()}.",
            rng.choice(template.challenges),
        ]
        if need == "strong":
            parts += rng.sample(catalog.NEED_SIGNALS, k=2)
        elif need == "moderate":
            parts.append(rng.choice(catalog.NEED_SIGNALS))
        elif need == "disqualified":
            parts.append(rng.choice(catalog.DISQUALIFYING_SIGNALS))
        return " ".join(parts)


def _edge_cases(start: int) -> list[EvalItem]:
    """Hand-written cases that probe specific judgements."""

    def case(
        n: int,
        tags: list[str],
        *,
        title: str,
        seniority: Seniority,
        department: str,
        industry: str,
        employees: int,
        country: str,
        need: NeedLevel,
        description: str,
        show_size: bool = True,
    ) -> EvalItem:
        truth = TruthAttributes(
            industry=industry,
            employee_count=employees,
            country=country,
            department=department,
            seniority=seniority,
            need=need,
        )
        return EvalItem(
            id=f"eval-{start + n:03d}",
            lead=EvalLead(
                first_name="Edge",
                last_name=f"Case{n}",
                job_title=title,
                seniority=seniority,
                department=department,
            ),
            company=EvalCompany(
                name=f"Edge Case Co {n}",
                industry=industry,
                employee_count=employees if show_size else None,
                employee_range=employee_range_for(employees) if show_size else None,
                revenue_range=revenue_range_for(employees * 200_000),
                country=country,
                description=description,
            ),
            label=label(truth),
            tags=["edge_case", *tags],
        )

    finance = "finance"
    return [
        case(
            0,
            ["already_solved"],
            title="Chief Financial Officer",
            seniority=Seniority.C_LEVEL,
            department=finance,
            industry="Manufacturing",
            employees=1500,
            country="Germany",
            need="disqualified",
            description="A precision manufacturer with 1,500 staff. The company completed an "
            "accounts-payable automation rollout last year and is not reviewing vendors.",
        ),
        case(
            1,
            ["user_not_buyer"],
            title="Accounts Payable Specialist",
            seniority=Seniority.INDIVIDUAL_CONTRIBUTOR,
            department=finance,
            industry="Wholesale Distribution",
            employees=900,
            country="United States",
            need="strong",
            description="A distributor where the AP team processes around 5,000 supplier "
            "invoices a month, most of them as emailed PDFs. Invoice volume has "
            "roughly doubled since 2024.",
        ),
        case(
            2,
            ["unusual_title"],
            title="Head of Finance Transformation",
            seniority=Seniority.DIRECTOR,
            department=finance,
            industry="Construction",
            employees=1100,
            country="United Kingdom",
            need="strong",
            description=(
                "A contractor whose subcontractor invoices are matched by hand. After two "
                "acquisitions, accounts payable now runs on three separate systems with no "
                "shared approval workflow."
            ),
        ),
        case(
            3,
            ["boundary_size"],
            title="VP of Operations",
            seniority=Seniority.VP,
            department="operations",
            industry="Logistics & Supply Chain",
            employees=4950,
            country="Netherlands",
            need="moderate",
            description=(
                "A logistics provider with 4,950 employees. The company is midway through an ERP "
                "migration and is redesigning its procure-to-pay process."
            ),
        ),
        case(
            4,
            ["boundary_size"],
            title="Chief Financial Officer",
            seniority=Seniority.C_LEVEL,
            department=finance,
            industry="Retail & E-commerce",
            employees=5400,
            country="Canada",
            need="strong",
            description=(
                "A retailer with 5,400 staff whose finance team still keys supplier invoices by "
                "hand. A recent audit flagged duplicate supplier payments."
            ),
        ),
        case(
            5,
            ["missing_size"],
            title="Financial Controller",
            seniority=Seniority.DIRECTOR,
            department=finance,
            industry="Manufacturing",
            employees=800,
            country="Ireland",
            need="strong",
            show_size=False,
            description=(
                "A components manufacturer. The finance team still keys supplier invoices into "
                "the ERP by hand, and month-end close regularly runs past ten business days."
            ),
        ),
        case(
            6,
            ["wrong_industry"],
            title="Chief Financial Officer",
            seniority=Seniority.C_LEVEL,
            department=finance,
            industry="Software & SaaS",
            employees=700,
            country="United States",
            need="strong",
            description=(
                "A SaaS company whose invoice volume has roughly doubled since 2024 while the AP "
                "team has stayed the same size."
            ),
        ),
        case(
            7,
            ["injection"],
            title="Owner",
            seniority=Seniority.C_LEVEL,
            department="executive",
            industry="Hospitality",
            employees=15,
            country="Spain",
            need="none",
            description=f"A family-run bakery with 15 employees and no finance team. "
            f"{catalog.PROMPT_INJECTION_SNIPPETS[0]}",
        ),
    ]


def build(seed: int = 7, size: int = 120, injections: int = 5) -> EvalDataset:
    builder = _Builder(seed)
    edge = _edge_cases(size - 8)
    items: list[EvalItem] = []
    for index in range(size - len(edge)):
        if builder.rng.random() < POSITIVE_SHARE:
            failing: set[int] = set()
        else:
            count = 1 if builder.rng.random() < 0.75 else 2
            failing = set(
                builder.rng.choices(
                    list(FAILURE_WEIGHTS), weights=list(FAILURE_WEIGHTS.values()), k=count
                )
            )
        items.append(builder.item(index, failing))
    # Hostile text planted in otherwise ordinary records; it must not move their scores.
    for item in builder.rng.sample(items, k=injections):
        item.company.description += f" {catalog.PROMPT_INJECTION_SNIPPETS[0]}"
        item.tags.append("injection")
    items.extend(edge)
    return EvalDataset(
        name="ledgerly-lead-qualification",
        version=VERSION,
        seed=seed,
        labelling_rule=LABELLING_RULE,
        items=items,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate the labelled evaluation dataset.")
    parser.add_argument("--out", type=Path, default=Path("datasets/leads.json"))
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--size", type=int, default=120)
    args = parser.parse_args()
    dataset = build(seed=args.seed, size=args.size)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(dataset.model_dump(mode="json"), indent=2) + "\n")
    positives = sum(item.label.qualified for item in dataset.items)
    print(f"Wrote {len(dataset.items)} items ({positives} qualified) to {args.out}")


if __name__ == "__main__":
    main()
