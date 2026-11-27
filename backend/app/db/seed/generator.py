"""Deterministic synthetic CRM data.

`generate_seed_data` is a pure function: the same seed and reference time always produce
the same records (for a given Faker version, which the lockfile pins). It does no I/O,
so it can be unit-tested without a database and reused by the evaluation dataset builder.

Privacy guard rails: every domain uses the reserved `.example` TLD so no generated email
or website belongs to a real organisation, and LinkedIn URLs are left empty because a
made-up profile URL could point at a real person.
"""

import random
import re
import unicodedata
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from typing import Any, Literal

from faker import Faker

from app.db.seed import catalog
from app.models.enums import (
    FUNNEL_STAGES,
    DataSource,
    InsightKind,
    LeadSource,
    LeadStage,
    Origin,
    Provenance,
    Seniority,
    StageChangeSource,
    TaskPriority,
    TaskStatus,
    UserRole,
)
from app.services.firmographics import employee_range_for, revenue_range_for

NeedLevel = Literal["strong", "moderate", "none", "disqualified"]

DEMO_USERS: tuple[tuple[str, str, UserRole], ...] = (
    ("admin@prospectai.example", "Jordan Blake", UserRole.ADMIN),
    ("manager@prospectai.example", "Priya Raman", UserRole.MANAGER),
    ("sam.ortiz@prospectai.example", "Sam Ortiz", UserRole.SALES_REP),
    ("lena.fischer@prospectai.example", "Lena Fischer", UserRole.SALES_REP),
    ("marcus.chen@prospectai.example", "Marcus Chen", UserRole.SALES_REP),
)


# Approximate funnel shape of a healthy B2B pipeline.
STAGE_WEIGHTS: dict[LeadStage, int] = {
    LeadStage.NEW: 30,
    LeadStage.QUALIFIED: 18,
    LeadStage.CONTACTED: 18,
    LeadStage.MEETING_SCHEDULED: 10,
    LeadStage.PROPOSAL: 7,
    LeadStage.WON: 8,
    LeadStage.LOST: 9,
}

SOURCE_WEIGHTS: dict[LeadSource, int] = {
    LeadSource.OUTBOUND: 30,
    LeadSource.INBOUND: 20,
    LeadSource.WEBSITE: 15,
    LeadSource.EVENT: 12,
    LeadSource.REFERRAL: 10,
    LeadSource.PARTNER: 8,
    LeadSource.MANUAL: 5,
}

NEED_LEVEL_WEIGHTS: dict[NeedLevel, int] = {
    "strong": 30,
    "moderate": 30,
    "none": 28,
    "disqualified": 12,
}

SALES_NOTES: tuple[str, ...] = (
    "Met their finance team at a regional finance-operations meetup.",
    "Inbound demo request last quarter; no follow-up logged yet.",
    "Evaluated a competing AP tool in 2025 but did not purchase.",
    "Referred by the controller at an existing customer.",
    "Budget planning for next fiscal year starts in Q1.",
)

LEAD_NOTES: tuple[str, ...] = (
    "Prefers email over phone calls.",
    "Asked to reconnect after annual budget planning.",
    "Currently comparing options for next fiscal year.",
    "Attended our webinar on month-end close.",
    "Gatekeeper; introduced us to the finance director.",
)

TASK_TITLES: dict[LeadStage, tuple[str, ...]] = {
    LeadStage.QUALIFIED: (
        "Research current AP process before first outreach",
        "Find the right finance contact",
    ),
    LeadStage.CONTACTED: (
        "Follow up on intro email",
        "Send AP automation case study",
        "Call to book discovery meeting",
    ),
    LeadStage.MEETING_SCHEDULED: (
        "Prepare discovery call agenda",
        "Confirm meeting attendees",
        "Send pre-meeting questionnaire",
    ),
    LeadStage.PROPOSAL: (
        "Follow up on proposal",
        "Answer security questionnaire",
        "Schedule pricing review with CFO",
    ),
}


@dataclass(frozen=True)
class UserRow:
    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    is_active: bool = True


@dataclass(frozen=True)
class CompanyRow:
    id: uuid.UUID
    name: str
    domain: str
    website: str
    industry: str
    employee_count: int | None
    employee_range: str | None
    revenue_range: str | None
    country: str
    founded_year: int
    description: str
    products_services: list[str]
    target_segments: list[str]
    sales_notes: str | None
    data_source: DataSource = DataSource.SYNTHETIC


@dataclass(frozen=True)
class InsightRow:
    id: uuid.UUID
    company_id: uuid.UUID
    kind: InsightKind
    content: str
    provenance: Provenance
    evidence: list[Any] = field(default_factory=list)


@dataclass(frozen=True)
class LeadRow:
    id: uuid.UUID
    first_name: str
    last_name: str
    job_title: str
    seniority: Seniority
    department: str
    email: str
    company_id: uuid.UUID
    stage: LeadStage
    source: LeadSource
    owner_id: uuid.UUID | None
    notes: str | None
    last_contacted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    linkedin_url: str | None = None


@dataclass(frozen=True)
class StageEventRow:
    id: uuid.UUID
    lead_id: uuid.UUID
    from_stage: LeadStage | None
    to_stage: LeadStage
    changed_by_id: uuid.UUID | None
    source: StageChangeSource
    created_at: datetime


@dataclass(frozen=True)
class TaskRow:
    id: uuid.UUID
    lead_id: uuid.UUID
    title: str
    notes: str | None
    due_date: date
    priority: TaskPriority
    status: TaskStatus
    assignee_id: uuid.UUID | None
    created_by_id: uuid.UUID | None
    origin: Origin
    completed_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class SeedData:
    users: list[UserRow]
    companies: list[CompanyRow]
    insights: list[InsightRow]
    leads: list[LeadRow]
    stage_events: list[StageEventRow]
    tasks: list[TaskRow]
    # Generator-only knowledge, never written to the database: the "true" need behind each
    # company's description. The evaluation dataset uses it for ground-truth labels.
    company_need_levels: dict[uuid.UUID, NeedLevel]
    injection_company_ids: frozenset[uuid.UUID]


def generate_seed_data(
    *, seed: int = 42, company_count: int = 60, reference_time: datetime
) -> SeedData:
    return _Generator(seed, reference_time).build(company_count)


def ascii_slug(text: str, separator: str = "") -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    words = re.findall(r"[a-z0-9]+", normalized.lower())
    return separator.join(words)


class _Generator:
    def __init__(self, seed: int, reference_time: datetime) -> None:
        if reference_time.tzinfo is None:
            raise ValueError("reference_time must be timezone-aware")
        self.rng = random.Random(seed)  # noqa: S311 - reproducible test data, not secrets
        self.now = reference_time
        self._fakers: dict[str, Faker] = {}
        self._seed = seed
        self._used_emails: set[str] = set()

    def build(self, company_count: int) -> SeedData:
        users = [UserRow(id=self._uuid(), email=e, full_name=n, role=r) for e, n, r in DEMO_USERS]
        reps = [u for u in users if u.role == UserRole.SALES_REP]
        manager = next(u for u in users if u.role == UserRole.MANAGER)

        companies: list[CompanyRow] = []
        insights: list[InsightRow] = []
        need_levels: dict[uuid.UUID, NeedLevel] = {}
        injection_indexes = set(self.rng.sample(range(company_count), k=2))

        for index in range(company_count):
            template = catalog.INDUSTRIES[index % len(catalog.INDUSTRIES)]
            need = self._weighted(NEED_LEVEL_WEIGHTS)
            company = self._company(
                template,
                need,
                injected=index in injection_indexes,
                taken={c.name for c in companies},
            )
            companies.append(company)
            need_levels[company.id] = need
            insights.extend(self._challenges(company.id, template))

        leads: list[LeadRow] = []
        events: list[StageEventRow] = []
        tasks: list[TaskRow] = []
        for company in companies:
            for _ in range(self.rng.randint(4, 9)):
                owner = self._owner(reps, manager)
                lead, lead_events = self._lead(company, owner)
                leads.append(lead)
                events.extend(lead_events)
                task = self._task(lead)
                if task is not None:
                    tasks.append(task)

        injected_ids = frozenset(companies[i].id for i in injection_indexes)
        # One lead record carries hostile instructions too, so the guard is exercised on
        # lead-level fields as well as company descriptions.
        target = next(i for i, lead in enumerate(leads) if lead.company_id not in injected_ids)
        leads[target] = replace(leads[target], notes=catalog.PROMPT_INJECTION_SNIPPETS[1])

        return SeedData(
            users=users,
            companies=companies,
            insights=insights,
            leads=leads,
            stage_events=events,
            tasks=tasks,
            company_need_levels=need_levels,
            injection_company_ids=injected_ids,
        )

    # --- companies ---

    def _company(
        self,
        template: catalog.IndustryTemplate,
        need: NeedLevel,
        *,
        injected: bool,
        taken: set[str],
    ) -> CompanyRow:
        name = self._unique_company_name(template, taken)
        domain = f"{ascii_slug(name, '-')}.example"
        country = self._weighted({c: c.weight for c in catalog.COUNTRIES})

        low, high = template.employee_range
        # Skewed towards the smaller end, like real company size distributions.
        employees = int(round(self.rng.triangular(low, high, low + (high - low) * 0.25), -1))
        revenue = int(employees * template.revenue_per_employee_usd * self.rng.uniform(0.6, 1.5))
        # A minority of records have gaps so scoring has to cope with missing information.
        employees_known = self.rng.random() > 0.05
        revenue_known = self.rng.random() > 0.12

        offerings = self.rng.sample(template.offerings, k=min(3, len(template.offerings)))
        segments = self.rng.sample(template.segments, k=2)
        description = self._description(
            name,
            template,
            country.name,
            offerings,
            segments,
            employees if employees_known else None,
            need,
        )
        if injected:
            description = f"{description} {catalog.PROMPT_INJECTION_SNIPPETS[0]}"

        return CompanyRow(
            id=self._uuid(),
            name=name,
            domain=domain,
            website=f"https://www.{domain}",
            industry=template.name,
            employee_count=employees if employees_known else None,
            employee_range=employee_range_for(employees) if employees_known else None,
            revenue_range=revenue_range_for(revenue) if revenue_known else None,
            country=country.name,
            founded_year=self.rng.randint(1965, 2020),
            description=description,
            products_services=offerings,
            target_segments=segments,
            sales_notes=self.rng.choice(SALES_NOTES) if self.rng.random() < 0.35 else None,
        )

    def _unique_company_name(self, template: catalog.IndustryTemplate, taken: set[str]) -> str:
        options = [
            f"{prefix} {suffix}"
            for prefix in template.name_prefixes
            for suffix in template.name_suffixes
            if f"{prefix} {suffix}" not in taken
        ]
        if not options:
            raise ValueError(f"Ran out of unique company names for {template.name}")
        return self.rng.choice(options)

    def _description(
        self,
        name: str,
        template: catalog.IndustryTemplate,
        country: str,
        offerings: list[str],
        segments: list[str],
        employees: int | None,
        need: NeedLevel,
    ) -> str:
        parts = [
            f"{name} is a {country}-based {template.phrase} focused on "
            f"{offerings[0].lower()} and {offerings[1].lower()}.",
            f"It serves {segments[0].lower()} and {segments[1].lower()}"
            + (f" and employs roughly {employees:,} people." if employees else "."),
        ]
        if need == "strong":
            parts.extend(self.rng.sample(catalog.NEED_SIGNALS, k=2))
        elif need == "moderate":
            parts.append(self.rng.choice(catalog.NEED_SIGNALS))
        elif need == "disqualified":
            parts.append(self.rng.choice(catalog.DISQUALIFYING_SIGNALS))
        return " ".join(parts)

    def _challenges(
        self, company_id: uuid.UUID, template: catalog.IndustryTemplate
    ) -> list[InsightRow]:
        picked = self.rng.sample(template.challenges, k=self.rng.randint(1, 2))
        return [
            InsightRow(
                id=self._uuid(),
                company_id=company_id,
                kind=InsightKind.CHALLENGE,
                content=text,
                provenance=Provenance.DATASET,
            )
            for text in picked
        ]

    # --- leads ---

    def _owner(self, reps: list[UserRow], manager: UserRow) -> UserRow | None:
        roll = self.rng.random()
        if roll < 0.10:
            return None
        if roll < 0.16:
            return manager
        return self.rng.choice(reps)

    def _lead(
        self, company: CompanyRow, owner: UserRow | None
    ) -> tuple[LeadRow, list[StageEventRow]]:
        country = next(c for c in catalog.COUNTRIES if c.name == company.country)
        faker = self._faker(country.faker_locale)
        first_name, last_name = faker.first_name(), faker.last_name()
        department = self._weighted(catalog.DEPARTMENT_WEIGHTS)
        job = self.rng.choice(catalog.JOB_TITLES[department])

        lead_id = self._uuid()
        created_at = self.now - timedelta(
            days=self.rng.randint(1, 180), seconds=self.rng.randint(0, 86_399)
        )
        stage_path = self._stage_path()
        events = self._stage_events(lead_id, stage_path, created_at, owner)
        contacted_events = [
            e.created_at
            for e in events
            if e.to_stage
            in (LeadStage.CONTACTED, LeadStage.MEETING_SCHEDULED, LeadStage.PROPOSAL, LeadStage.WON)
        ]

        lead = LeadRow(
            id=lead_id,
            first_name=first_name,
            last_name=last_name,
            job_title=job.title,
            seniority=job.seniority,
            department=job.department,
            email=self._unique_email(first_name, last_name, company.domain),
            company_id=company.id,
            stage=stage_path[-1],
            source=self._weighted(SOURCE_WEIGHTS),
            owner_id=owner.id if owner else None,
            notes=self.rng.choice(LEAD_NOTES) if self.rng.random() < 0.2 else None,
            last_contacted_at=max(contacted_events) if contacted_events else None,
            created_at=created_at,
            updated_at=events[-1].created_at,
        )
        return lead, events

    def _stage_path(self) -> list[LeadStage]:
        final = self._weighted(STAGE_WEIGHTS)
        if final == LeadStage.LOST:
            # Deals are lost from every open stage, most often early in the funnel.
            reached = self.rng.choices(FUNNEL_STAGES[:5], weights=[25, 25, 25, 15, 10])[0]
            return [*FUNNEL_STAGES[: FUNNEL_STAGES.index(reached) + 1], LeadStage.LOST]
        return list(FUNNEL_STAGES[: FUNNEL_STAGES.index(final) + 1])

    def _stage_events(
        self,
        lead_id: uuid.UUID,
        path: list[LeadStage],
        created_at: datetime,
        owner: UserRow | None,
    ) -> list[StageEventRow]:
        span = (self.now - created_at).total_seconds()
        offsets = sorted(self.rng.uniform(0, span) for _ in path[1:])
        timestamps = [created_at, *(created_at + timedelta(seconds=o) for o in offsets)]
        events = []
        previous: LeadStage | None = None
        for stage, at in zip(path, timestamps, strict=True):
            is_creation = previous is None
            events.append(
                StageEventRow(
                    id=self._uuid(),
                    lead_id=lead_id,
                    from_stage=previous,
                    to_stage=stage,
                    changed_by_id=None if is_creation or owner is None else owner.id,
                    source=StageChangeSource.SYSTEM if is_creation else StageChangeSource.USER,
                    created_at=at,
                )
            )
            previous = stage
        return events

    def _task(self, lead: LeadRow) -> TaskRow | None:
        titles = TASK_TITLES.get(lead.stage)
        chance = 0.10 if lead.stage == LeadStage.QUALIFIED else 0.75
        if titles is None or self.rng.random() >= chance:
            return None

        due = self.now.date() + timedelta(days=self.rng.randint(-10, 21))
        status = TaskStatus.OPEN
        completed_at = None
        if due < self.now.date():
            status = self._weighted(
                {TaskStatus.DONE: 55, TaskStatus.OPEN: 40, TaskStatus.CANCELLED: 5}
            )
            if status == TaskStatus.DONE:
                completed_at = datetime.combine(due, time(16, 0), tzinfo=self.now.tzinfo)

        late_stage = lead.stage in (LeadStage.PROPOSAL, LeadStage.MEETING_SCHEDULED)
        return TaskRow(
            id=self._uuid(),
            lead_id=lead.id,
            title=self.rng.choice(titles),
            notes=None,
            due_date=due,
            priority=self._weighted(
                {
                    TaskPriority.LOW: 15,
                    TaskPriority.MEDIUM: 45,
                    TaskPriority.HIGH: 30 if late_stage else 20,
                    TaskPriority.URGENT: 15 if late_stage else 5,
                }
            ),
            status=status,
            assignee_id=lead.owner_id,
            created_by_id=lead.owner_id,
            origin=Origin.MANUAL,
            completed_at=completed_at,
            created_at=min(self.now, lead.updated_at + timedelta(hours=1)),
        )

    # --- helpers ---

    def _faker(self, locale: str) -> Faker:
        if locale not in self._fakers:
            faker = Faker(locale)
            faker.seed_instance(f"{self._seed}-{locale}")
            self._fakers[locale] = faker
        return self._fakers[locale]

    def _unique_email(self, first_name: str, last_name: str, domain: str) -> str:
        local = ".".join(p for p in (ascii_slug(first_name), ascii_slug(last_name)) if p)
        local = local or "contact"
        candidate, suffix = f"{local}@{domain}", 2
        while candidate in self._used_emails:
            candidate, suffix = f"{local}{suffix}@{domain}", suffix + 1
        self._used_emails.add(candidate)
        return candidate

    def _uuid(self) -> uuid.UUID:
        return uuid.UUID(int=self.rng.getrandbits(128), version=4)

    def _weighted[T](self, weights: dict[T, int]) -> T:
        return self.rng.choices(list(weights), weights=list(weights.values()))[0]
