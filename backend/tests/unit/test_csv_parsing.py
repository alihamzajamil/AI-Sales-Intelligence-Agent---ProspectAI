import pytest

from app.services.lead_import import (
    MAX_FILE_BYTES,
    MAX_ROWS,
    ImportFileError,
    ImportFileTooLargeError,
    parse_csv,
)

HEADER = "first_name,last_name,email,job_title,company_name,company_domain"
ROW = "Ada,Lovelace,ada@acme.example,CFO,Acme,acme.example"


def test_parses_rows_with_line_numbers() -> None:
    parsed = parse_csv(f"{HEADER}\n{ROW}\n\n{ROW}\n".encode())

    assert [r.line for r in parsed.rows] == [2, 4]  # the blank line 3 is skipped
    assert parsed.rows[0].cells is not None
    assert parsed.rows[0].cells["email"] == "ada@acme.example"


def test_headers_are_normalised_and_excel_bom_is_stripped() -> None:
    header = "﻿First Name,Last Name,EMAIL,Job Title,Company Name,Company Domain"
    parsed = parse_csv(f"{header}\n{ROW}\n".encode())

    assert parsed.columns[:3] == ["first_name", "last_name", "email"]


def test_quoted_values_with_commas_and_newlines_survive() -> None:
    row = 'Ada,Lovelace,ada@acme.example,"CFO, Finance","Acme\nHoldings",acme.example'
    parsed = parse_csv(f"{HEADER}\n{row}\n".encode())

    assert parsed.rows[0].cells is not None
    assert parsed.rows[0].cells["job_title"] == "CFO, Finance"
    assert parsed.rows[0].cells["company_name"] == "Acme\nHoldings"


def test_rows_with_wrong_cell_count_are_kept_as_unaligned() -> None:
    parsed = parse_csv(f"{HEADER}\nAda,Lovelace\n".encode())

    assert parsed.rows[0].cells is None
    assert parsed.rows[0].cell_count == 2


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"", "empty"),
        (b"first_name,last_name\nAda,Lovelace\n", "Required columns"),
        (f"{HEADER},email\n".encode(), "Duplicate column"),
        ("é".encode("latin-1"), "UTF-8"),
    ],
)
def test_unusable_files_are_rejected(content: bytes, message: str) -> None:
    with pytest.raises(ImportFileError, match=message):
        parse_csv(content)


def test_missing_columns_are_named() -> None:
    with pytest.raises(ImportFileError) as caught:
        parse_csv(b"first_name,last_name,email\n")
    assert caught.value.details == {
        "missing_columns": ["company_domain", "company_name", "job_title"]
    }


def test_row_limit_is_enforced() -> None:
    content = HEADER + "\n" + "\n".join([ROW] * (MAX_ROWS + 1))
    with pytest.raises(ImportFileError, match=str(MAX_ROWS)):
        parse_csv(content.encode())


def test_size_limit_is_enforced() -> None:
    with pytest.raises(ImportFileTooLargeError):
        parse_csv(b"x" * (MAX_FILE_BYTES + 1))
