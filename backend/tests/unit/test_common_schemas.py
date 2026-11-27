import pytest
from pydantic import TypeAdapter, ValidationError

from app.schemas.common import (
    LinkedInUrl,
    NormalizedDomain,
    NormalizedEmail,
    ShortText,
    escape_like,
)


@pytest.mark.parametrize(
    "raw",
    [
        "acme.example",
        "ACME.example",
        "www.acme.example",
        "https://www.acme.example/about?ref=1#team",
        "http://acme.example:8080",
        "  acme.example/  ",
    ],
)
def test_domains_normalise_to_bare_host(raw: str) -> None:
    assert TypeAdapter(NormalizedDomain).validate_python(raw) == "acme.example"


@pytest.mark.parametrize("raw", ["localhost", "not a domain", "acme", "-acme.example", ""])
def test_invalid_domains_are_rejected(raw: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(NormalizedDomain).validate_python(raw)


def test_emails_are_trimmed_and_lowercased() -> None:
    assert TypeAdapter(NormalizedEmail).validate_python(" Ada@Acme.Example ") == "ada@acme.example"


@pytest.mark.parametrize("raw", ["ada", "ada@", "@acme.example", "ada@acme", "a b@acme.example"])
def test_invalid_emails_are_rejected(raw: str) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(NormalizedEmail).validate_python(raw)


@pytest.mark.parametrize("raw", ["Ada\x00", "Ada\x1b[31m", "Ada\x7f"])
def test_text_with_control_characters_is_rejected(raw: str) -> None:
    with pytest.raises(ValidationError, match="control characters"):
        TypeAdapter(ShortText).validate_python(raw)


def test_text_is_trimmed_and_ordinary_whitespace_allowed() -> None:
    assert TypeAdapter(ShortText).validate_python("  Head of AP\t ") == "Head of AP"


def test_linkedin_urls_must_be_https_profile_links() -> None:
    adapter = TypeAdapter(LinkedInUrl)
    assert adapter.validate_python("https://www.linkedin.com/in/ada-l/")
    for bad in ["http://linkedin.com/in/ada", "https://evil.example/in/ada", "javascript:alert(1)"]:
        with pytest.raises(ValidationError):
            adapter.validate_python(bad)


def test_like_wildcards_are_escaped() -> None:
    assert escape_like("50%_off\\") == "50\\%\\_off\\\\"
