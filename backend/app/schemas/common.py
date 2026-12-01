import re
from typing import Annotated

from pydantic import AfterValidator, BaseModel, Field, StringConstraints

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# C0 control characters except tab, newline and carriage return, plus DEL.
_CONTROL_CHARACTERS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_LINKEDIN_URL = re.compile(r"^https://([a-z]{2,3}\.)?linkedin\.com/(in|company)/[A-Za-z0-9_%-]+/?$")


def _normalize_email(value: str) -> str:
    # Deliberately a light syntax check: the system never sends email, so deliverability
    # checks would add a dependency for no benefit. Lower-casing makes lookups and the
    # unique constraints case-insensitive.
    normalized = value.strip().lower()
    if not _EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("must be a valid email address")
    return normalized


def _reject_control_characters(value: str) -> str:
    # Control characters have no place in CRM text and are a common vector for log and
    # terminal injection, or for smuggling content past reviewers in imported files.
    if _CONTROL_CHARACTERS.search(value):
        raise ValueError("must not contain control characters")
    return value


def normalize_domain(value: str) -> str:
    """Reduce a website or domain to its bare host: `https://www.Acme.example/about`
    becomes `acme.example`. Companies are matched on this value."""
    host = value.strip().lower()
    host = re.sub(r"^[a-z][a-z0-9+.-]*://", "", host)
    host = host.split("/", 1)[0].split("?", 1)[0].split("#", 1)[0]
    host = host.rsplit("@", 1)[-1].split(":", 1)[0]
    host = host.removeprefix("www.")
    if not _HOSTNAME.fullmatch(host):
        raise ValueError("must be a valid domain such as acme.example")
    return host


def _validate_linkedin_url(value: str) -> str:
    value = value.strip()
    if not _LINKEDIN_URL.fullmatch(value):
        raise ValueError("must be an https://linkedin.com/in/... or /company/... URL")
    return value


NormalizedEmail = Annotated[
    str, StringConstraints(max_length=320), AfterValidator(_normalize_email)
]
NormalizedDomain = Annotated[
    str, StringConstraints(max_length=500), AfterValidator(normalize_domain)
]
LinkedInUrl = Annotated[
    str, StringConstraints(max_length=500), AfterValidator(_validate_linkedin_url)
]


# Rejects control characters other than tab/newline, so multi-line text stays allowed.
NoControlCharacters = AfterValidator(_reject_control_characters)

# Trimmed text with length limits and no control characters, for user-supplied CRM text.
NameText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=100),
    NoControlCharacters,
]
ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    NoControlCharacters,
]
LongText = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=5000), NoControlCharacters
]


def escape_like(term: str) -> str:
    """Escape LIKE wildcards so user search input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class PageParams(BaseModel):
    page: int = Field(default=1, ge=1, le=10_000)
    page_size: int = Field(default=25, ge=1, le=100)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    page_size: int
