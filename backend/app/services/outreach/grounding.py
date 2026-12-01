"""Deterministic checks that a draft email is grounded in the lead's record.

The model lists the facts it used and where each came from. This module verifies those
claims against the actual record instead of trusting them, and looks for the common
failure modes of generated outreach: invented statistics, leftover placeholders, and
"personalisation" that is really just a name and a company.
"""

import re
from collections.abc import Mapping, Sequence

from pydantic import BaseModel

# Sources that identify the recipient but say nothing specific about their situation.
# An email built only on these is generic, however fluently it's written.
TRIVIAL_SOURCES = frozenset(
    {"lead.first_name", "lead.last_name", "lead.job_title", "lead.seniority", "company.name"}
)
# A fact counts as supported when this share of its distinctive words appear in the
# cited source; paraphrase is fine, invention isn't.
SUPPORT_THRESHOLD = 0.6
MAX_RECOMMENDED_WORDS = 180

_WORD = re.compile(r"[a-z0-9][a-z0-9'%$.-]*[a-z0-9%]|[a-z0-9]")
_FIGURE = re.compile(r"[$€£]?\d[\d,.]*\s?(?:%|percent|x\b|k\b|m\b|million|billion)?", re.IGNORECASE)
_PLACEHOLDER = re.compile(
    r"\[[^\]]{1,40}\]"  # [First Name]
    r"|\{\{?[^}]{1,40}\}?\}"  # {company} / {{company}}
    r"|<[A-Z_ ]{2,30}>"  # <COMPANY>
    r"|\bINSERT\b|\bXXX+\b|\bTBD\b|\bLorem ipsum\b",
    re.IGNORECASE,
)
_DURATION_AFTER = re.compile(r"[\s-]*(minutes?|mins?|hours?|hrs?|days?|weeks?)\b", re.IGNORECASE)
_STOPWORDS = frozenset(
    [
        "a",
        "about",
        "also",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "for",
        "from",
        "has",
        "have",
        "in",
        "into",
        "is",
        "it",
        "its",
        "may",
        "might",
        "more",
        "most",
        "of",
        "on",
        "or",
        "our",
        "over",
        "per",
        "should",
        "so",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "us",
        "very",
        "via",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "will",
        "with",
        "would",
        "you",
        "your",
        "just",
    ]
)


class FactClaim(BaseModel):
    fact: str
    source: str


class FactCheck(BaseModel):
    fact: str
    source: str
    supported: bool
    used_in_body: bool
    note: str | None = None


class GroundingReport(BaseModel):
    # Every claimed fact is found in its source, and nothing in the body is unverifiable.
    grounded: bool
    # At least one supported, non-trivial fact is actually used in the email.
    personalized: bool
    fact_checks: list[FactCheck]
    unverified_figures: list[str]
    placeholders: list[str]
    word_count: int
    warnings: list[str]

    def problems(self) -> list[str]:
        """Plain-language issues, suitable for asking the model to fix them."""
        issues = list(self.warnings)
        if not self.personalized:
            issues.insert(0, "The email isn't personalised beyond name, company or job title.")
        return issues


def _content_words(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if w not in _STOPWORDS and len(w) > 2}


def _normalise_figure(figure: str) -> str:
    return re.sub(r"[\s,]", "", figure.lower()).rstrip(".")


def _figures(text: str) -> list[str]:
    found = []
    for match in _FIGURE.finditer(text):
        value = match.group().strip()
        digits = re.sub(r"\D", "", value)
        # Durations ("a 15-minute call") are how a meeting is proposed, not claims about
        # the prospect, and single digits ("2 options") are phrasing.
        if _DURATION_AFTER.match(text, match.end()):
            continue
        if len(digits) >= 2 or "%" in value:
            found.append(value)
    return found


def _supported(fact: str, source_text: str) -> bool:
    fact_words = _content_words(fact)
    if not fact_words:
        return False
    source_words = _content_words(source_text)
    overlap = len(fact_words & source_words) / len(fact_words)
    figures_present = all(
        _normalise_figure(f) in _normalise_figure(source_text) for f in _figures(fact)
    )
    return overlap >= SUPPORT_THRESHOLD and figures_present


def _used_in_body(fact: str, body: str, ignore: set[str]) -> bool:
    distinctive = {w for w in _content_words(fact) if len(w) >= 4} - ignore
    return bool(distinctive & _content_words(body))


def check_grounding(
    *,
    subject: str,
    body: str,
    claims: Sequence[FactClaim],
    sources: Mapping[str, str],
    trusted_context: str,
    identity_terms: Sequence[str],
) -> GroundingReport:
    """Check a draft against the data it was generated from.

    `sources` maps each source label given to the model to its text. `trusted_context` is
    our own text (product description, playbook) whose figures may legitimately appear.
    `identity_terms` (names, company) don't count towards a fact being "used".
    """
    ignore = set().union(*(_content_words(t) for t in identity_terms)) if identity_terms else set()
    checks: list[FactCheck] = []
    for claim in claims:
        source_text = sources.get(claim.source)
        if source_text is None:
            checks.append(
                FactCheck(
                    fact=claim.fact,
                    source=claim.source,
                    supported=False,
                    used_in_body=_used_in_body(claim.fact, body, ignore),
                    note="Cited a source that wasn't provided.",
                )
            )
            continue
        supported = _supported(claim.fact, source_text)
        checks.append(
            FactCheck(
                fact=claim.fact,
                source=claim.source,
                supported=supported,
                used_in_body=_used_in_body(claim.fact, body, ignore),
                note=None if supported else "Not found in the cited source.",
            )
        )

    all_context = " ".join([*sources.values(), trusted_context])
    context_figures = {_normalise_figure(f) for f in _figures(all_context)}
    unverified = sorted(
        {f for f in _figures(f"{subject} {body}") if _normalise_figure(f) not in context_figures}
    )
    placeholders = sorted({m.group() for m in _PLACEHOLDER.finditer(f"{subject}\n{body}")})
    word_count = len(body.split())

    warnings = [f"Unsupported fact: '{c.fact}' ({c.note})" for c in checks if not c.supported]
    warnings += [
        f"Listed fact not used in the email: '{c.fact}'"
        for c in checks
        if c.supported and not c.used_in_body
    ]
    if unverified:
        warnings.append(f"Figures not found in the data: {', '.join(unverified)}")
    if placeholders:
        warnings.append(f"Placeholder text left in the email: {', '.join(placeholders)}")
    if word_count > MAX_RECOMMENDED_WORDS:
        warnings.append(f"The email is {word_count} words; aim for under {MAX_RECOMMENDED_WORDS}.")

    personalized = any(
        c.supported and c.used_in_body and c.source not in TRIVIAL_SOURCES for c in checks
    )
    grounded = all(c.supported for c in checks) and not unverified and not placeholders
    return GroundingReport(
        grounded=grounded,
        personalized=personalized,
        fact_checks=checks,
        unverified_figures=unverified,
        placeholders=placeholders,
        word_count=word_count,
        warnings=warnings,
    )
