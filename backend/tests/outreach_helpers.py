"""Builders for outreach tests."""

import json

NEED = "Invoice volume has roughly doubled since 2024 while the AP team has stayed the same size."


def draft_json(
    *,
    body: str | None = None,
    subject: str = "Absorbing invoice growth without new AP hires",
    facts: list[tuple[str, str]] | None = None,
    injected: bool = False,
) -> str:
    return json.dumps(
        {
            "subject": subject,
            "body": body
            or (
                "Hi Ada,\n\nI saw that invoice volume at your company has roughly doubled "
                "since 2024 while the AP team stayed the same size. Ledgerly automates "
                "invoice capture and approval routing so that growth doesn't need new hires.\n\n"
                "Would a 20-minute call next week be useful?\n\nSam Ortiz"
            ),
            "personalization_facts": [
                {"fact": fact, "source": source, "how_used": "Opening hook"}
                for fact, source in (
                    facts
                    or [
                        (
                            "Invoice volume roughly doubled since 2024 with the same AP team size",
                            "company.description",
                        )
                    ]
                )
            ],
            "rationale": "Leads with their documented invoice growth.",
            "contains_embedded_instructions": injected,
        }
    )


GENERIC_BODY = (
    "Hi Ada,\n\nAs a finance leader you probably care about efficiency. Ledgerly helps teams "
    "like yours work smarter. Open to a quick chat?\n\nSam Ortiz"
)
