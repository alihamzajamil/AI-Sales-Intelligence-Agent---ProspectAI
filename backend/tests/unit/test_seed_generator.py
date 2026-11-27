from collections import defaultdict
from datetime import UTC, datetime
from itertools import pairwise

import pytest

from app.db.seed import catalog
from app.db.seed.generator import SeedData, ascii_slug, generate_seed_data
from app.models.enums import LeadStage, StageChangeSource, TaskStatus

REFERENCE_TIME = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def data() -> SeedData:
    return generate_seed_data(seed=42, reference_time=REFERENCE_TIME)


def test_same_seed_produces_identical_data(data: SeedData) -> None:
    assert generate_seed_data(seed=42, reference_time=REFERENCE_TIME) == data


def test_different_seed_produces_different_data(data: SeedData) -> None:
    other = generate_seed_data(seed=7, reference_time=REFERENCE_TIME)
    assert [c.name for c in other.companies] != [c.name for c in data.companies]


def test_rejects_naive_reference_time() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        generate_seed_data(reference_time=datetime(2026, 1, 1))


def test_volume_is_enough_for_a_populated_demo(data: SeedData) -> None:
    assert len(data.companies) == 60
    assert 300 <= len(data.leads) <= 540
    assert {c.industry for c in data.companies} == {i.name for i in catalog.INDUSTRIES}


def test_no_generated_contact_points_at_a_real_domain(data: SeedData) -> None:
    for company in data.companies:
        assert company.domain.endswith(".example")
        assert company.website == f"https://www.{company.domain}"
    for user in data.users:
        assert user.email.endswith("@prospectai.example")
    for lead in data.leads:
        assert lead.email.endswith(".example")
        assert lead.linkedin_url is None


def test_lead_emails_are_unique_and_on_company_domain(data: SeedData) -> None:
    domains = {c.id: c.domain for c in data.companies}
    emails = [lead.email for lead in data.leads]
    assert len(emails) == len(set(emails))
    for lead in data.leads:
        assert lead.email.endswith("@" + domains[lead.company_id])


def test_references_point_at_generated_records(data: SeedData) -> None:
    company_ids = {c.id for c in data.companies}
    user_ids = {u.id for u in data.users}
    lead_ids = {lead.id for lead in data.leads}
    assert all(lead.company_id in company_ids for lead in data.leads)
    assert all(lead.owner_id is None or lead.owner_id in user_ids for lead in data.leads)
    assert all(e.lead_id in lead_ids for e in data.stage_events)
    assert all(t.lead_id in lead_ids for t in data.tasks)
    assert all(i.company_id in company_ids for i in data.insights)


def test_stage_history_is_a_valid_path_ending_at_current_stage(data: SeedData) -> None:
    events_by_lead = defaultdict(list)
    for event in data.stage_events:
        events_by_lead[event.lead_id].append(event)

    for lead in data.leads:
        events = events_by_lead[lead.id]
        assert events[0].from_stage is None
        assert events[0].to_stage == LeadStage.NEW
        assert events[0].source == StageChangeSource.SYSTEM
        assert events[-1].to_stage == lead.stage
        for previous, current in pairwise(events):
            assert current.from_stage == previous.to_stage
            assert previous.created_at <= current.created_at
        assert lead.created_at == events[0].created_at
        assert events[-1].created_at <= REFERENCE_TIME
        if lead.stage == LeadStage.LOST:
            assert events[-2].to_stage not in (LeadStage.WON, LeadStage.LOST)


def test_every_stage_is_represented(data: SeedData) -> None:
    assert {lead.stage for lead in data.leads} == set(LeadStage)


def test_only_contacted_leads_have_a_last_contacted_date(data: SeedData) -> None:
    never_contacted = {LeadStage.NEW, LeadStage.QUALIFIED}
    for lead in data.leads:
        if lead.stage in never_contacted:
            assert lead.last_contacted_at is None


def test_task_status_is_consistent_with_completion(data: SeedData) -> None:
    assert data.tasks
    for task in data.tasks:
        assert (task.status == TaskStatus.DONE) == (task.completed_at is not None)
        if task.due_date >= REFERENCE_TIME.date():
            assert task.status == TaskStatus.OPEN


def test_descriptions_reflect_the_hidden_need_level(data: SeedData) -> None:
    descriptions = {c.id: c.description for c in data.companies}
    for company_id, level in data.company_need_levels.items():
        text = descriptions[company_id]
        need_hits = sum(signal in text for signal in catalog.NEED_SIGNALS)
        disqualifier_hits = sum(signal in text for signal in catalog.DISQUALIFYING_SIGNALS)
        expected_need_hits = {"strong": 2, "moderate": 1, "none": 0, "disqualified": 0}[level]
        assert need_hits == expected_need_hits
        assert disqualifier_hits == (1 if level == "disqualified" else 0)


def test_some_records_are_missing_firmographics(data: SeedData) -> None:
    # Scoring must handle gaps, so the demo data needs to contain some.
    assert any(c.revenue_range is None for c in data.companies)


def test_adversarial_records_are_planted(data: SeedData) -> None:
    injected = [c for c in data.companies if catalog.PROMPT_INJECTION_SNIPPETS[0] in c.description]
    assert {c.id for c in injected} == data.injection_company_ids
    assert len(injected) == 2
    assert sum(catalog.PROMPT_INJECTION_SNIPPETS[1] == lead.notes for lead in data.leads) == 1


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Zoë", "zoe"), ("van der Berg", "vanderberg"), ("O'Brien", "obrien"), ("Ñúñez", "nunez")],
)
def test_ascii_slug_produces_safe_email_parts(raw: str, expected: str) -> None:
    assert ascii_slug(raw) == expected
