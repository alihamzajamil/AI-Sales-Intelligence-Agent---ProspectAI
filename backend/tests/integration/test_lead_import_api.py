import pytest
from httpx import AsyncClient, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.seed.catalog import PROMPT_INJECTION_SNIPPETS
from app.models import AuditLog, Company, Lead, LeadStageEvent
from app.models.enums import LeadSource, StageChangeSource, UserRole
from tests.integration.factories import login_headers, make_company, make_lead, make_login_user

pytestmark = pytest.mark.integration

IMPORT = "/api/v1/leads/import"
HEADER = "first_name,last_name,email,job_title,company_name,company_domain"


async def _upload(
    client: AsyncClient, headers: dict[str, str], content: str | bytes, *, dry_run: bool = False
) -> Response:
    data = content.encode() if isinstance(content, str) else content
    return await client.post(
        IMPORT,
        params={"dry_run": dry_run},
        files={"file": ("leads.csv", data, "text/csv")},
        headers=headers,
    )


async def _count(session: AsyncSession, model: type) -> int:
    return await session.scalar(select(func.count()).select_from(model)) or 0


async def test_valid_rows_import_and_invalid_rows_are_reported(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    existing_company = await make_company(db_session, domain="acme.example")
    taken = await make_lead(db_session, existing_company, email="taken@acme.example")
    csv = "\n".join(
        [
            f"{HEADER},employee_count,owner_email,notes",
            f"Ada,Lovelace,ada@acme.example,CFO,Acme,https://www.acme.example,,{manager.email},",
            "Grace,Hopper,grace@globex.example,Head of AP,Globex,globex.example,1200,,",
            "Alan,Turing,not-an-email,Controller,Globex,globex.example,,,",  # line 4
            ",Nameless,anon@globex.example,Controller,Globex,globex.example,,,",  # line 5
            f"Dup,Licate,{taken.email},Controller,Acme,acme.example,,,",  # line 6
            "Ada,Again,ADA@acme.example,CFO,Acme,acme.example,,,",  # line 7
            "Bad,Owner,bad@acme.example,CFO,Acme,acme.example,,ghost@prospectai.example,",
            "Bad,Size,size@acme.example,CFO,Acme,acme.example,lots,,",  # line 9
            "Too,Short",  # line 10
        ]
    )

    response = await _upload(api_client, await login_headers(api_client, manager), csv)

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["dry_run"] is False
    assert report["total_rows"] == 9
    assert report["imported"] == 2
    assert report["companies_created"] == 1
    assert report["companies_matched"] == 1
    errors = {row["row"]: row["errors"] for row in report["invalid_rows"]}
    assert sorted(errors) == [4, 5, 6, 7, 8, 9, 10]
    assert errors[4][0]["field"] == "email"
    assert errors[5][0]["field"] == "first_name"
    assert "already exists" in errors[6][0]["message"]
    assert "row 2" in errors[7][0]["message"]
    assert errors[8][0]["field"] == "owner_email"
    assert errors[9][0]["field"] == "employee_count"
    assert "Expected 9 values but found 2" in errors[10][0]["message"]

    ada = await db_session.scalar(select(Lead).where(Lead.email == "ada@acme.example"))
    assert ada is not None
    assert ada.company_id == existing_company.id
    assert ada.owner_id == manager.id
    assert ada.source == LeadSource.CSV_IMPORT
    assert ada.seniority.value == "c_level"
    globex = await db_session.scalar(select(Company).where(Company.domain == "globex.example"))
    assert globex is not None and globex.employee_range == "1001-5000"
    assert globex.data_source.value == "import"
    assert globex.industry is None  # not in the file, so left unknown rather than invented
    import_events = await db_session.scalar(
        select(func.count())
        .select_from(LeadStageEvent)
        .where(LeadStageEvent.source == StageChangeSource.IMPORT)
    )
    assert import_events == 2
    audit = await db_session.scalar(select(AuditLog).where(AuditLog.action == "lead.imported"))
    assert audit is not None and audit.after is not None
    assert audit.after["imported"] == 2 and audit.after["invalid_rows"] == 7


async def test_dry_run_validates_without_writing(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    csv = f"{HEADER}\nAda,Lovelace,ada@acme.example,CFO,Acme,acme.example\n"

    report = (
        await _upload(api_client, await login_headers(api_client, manager), csv, dry_run=True)
    ).json()

    assert report["dry_run"] is True
    assert report["imported"] == 1
    assert report["companies_created"] == 1
    assert await _count(db_session, Lead) == 0
    assert await _count(db_session, Company) == 0


async def test_formula_cells_and_unknown_columns_produce_warnings(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    csv = (
        f"{HEADER},notes,favourite_colour\n"
        'Ada,Lovelace,ada@acme.example,CFO,Acme,acme.example,"=HYPERLINK(""http://x"")",blue\n'
    )

    report = (await _upload(api_client, await login_headers(api_client, manager), csv)).json()

    assert report["imported"] == 1
    assert report["ignored_columns"] == ["favourite_colour"]
    assert [(w["row"], w["field"]) for w in report["warnings"]] == [(2, "notes")]
    # Stored verbatim as text; neutralising it is the job of any future export.
    lead = await db_session.scalar(select(Lead))
    assert lead is not None and lead.notes == '=HYPERLINK("http://x")'


async def test_prompt_injection_text_is_stored_as_inert_data(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    payload = PROMPT_INJECTION_SNIPPETS[0]
    csv = f'{HEADER},notes\nAda,Lovelace,ada@acme.example,CFO,Acme,acme.example,"{payload}"\n'

    report = (await _upload(api_client, await login_headers(api_client, manager), csv)).json()

    assert report["imported"] == 1
    lead = await db_session.scalar(select(Lead))
    assert lead is not None
    assert lead.notes == payload
    # The text asks for leads to be marked as won; importing it must change nothing else.
    assert lead.stage.value == "new"
    assert lead.latest_score is None


async def test_rows_with_control_characters_are_rejected(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)
    csv = f"{HEADER}\nAda\x1b[2J,Lovelace,ada@acme.example,CFO,Acme,acme.example\n"

    report = (await _upload(api_client, await login_headers(api_client, manager), csv)).json()

    assert report["imported"] == 0
    assert report["invalid_rows"][0]["errors"][0]["message"].endswith("control characters")


@pytest.mark.parametrize(
    ("content", "status", "code"),
    [
        (b"first_name,email\nAda,ada@acme.example\n", 422, "invalid_file"),
        ("é,ü".encode("latin-1"), 422, "invalid_file"),
        (b"", 422, "invalid_file"),
        (b"x" * (2 * 1024 * 1024 + 1), 413, "file_too_large"),
    ],
)
async def test_unusable_files_are_rejected_without_writes(
    api_client: AsyncClient, db_session: AsyncSession, content: bytes, status: int, code: str
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)

    response = await _upload(api_client, await login_headers(api_client, manager), content)

    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert await _count(db_session, Lead) == 0


async def test_missing_columns_are_listed(
    api_client: AsyncClient, db_session: AsyncSession
) -> None:
    manager = await make_login_user(db_session, UserRole.MANAGER)

    response = await _upload(
        api_client, await login_headers(api_client, manager), "first_name,last_name,email\n"
    )

    assert response.json()["error"]["details"]["missing_columns"] == [
        "company_domain",
        "company_name",
        "job_title",
    ]


async def test_reps_cannot_import(api_client: AsyncClient, db_session: AsyncSession) -> None:
    rep = await make_login_user(db_session)
    csv = f"{HEADER}\nAda,Lovelace,ada@acme.example,CFO,Acme,acme.example\n"

    response = await _upload(api_client, await login_headers(api_client, rep), csv)

    assert response.status_code == 403
    assert await _count(db_session, Lead) == 0
