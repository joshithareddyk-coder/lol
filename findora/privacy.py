"""Privacy protection and sensitive information redaction for FINDORA."""
from __future__ import annotations

import re
from typing import Any

# Patterns that must never be displayed publicly on Found/Lost listings
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Email addresses
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED EMAIL]",
    ),
    # Serial numbers explicitly labeled
    (
        re.compile(
            r"(?i)\b(serial(?:\s*(?:no\.?|number|#))?|s/n|imei)\s*[:#-]?\s*[A-Z0-9-]{5,}\b"
        ),
        r"\1: [REDACTED]",
    ),
    # Credit/debit card or long digit sequences (12-19 digits with optional spaces/dashes)
    (
        re.compile(r"\b(?:\d[ -]*?){12,19}\b"),
        "[REDACTED CARD/NUMBER]",
    ),
    # SSN or hyphenated ID numbers (e.g., 123-45-6789)
    (
        re.compile(r"\b\d{3}-\d{2}-\d{4}\b"),
        "[REDACTED ID]",
    ),
    # Prefixed ID numbers like STU-2026-4821, ID-994821, DL-449201
    (
        re.compile(r"\b([A-Z]{2,5}-?(?:\d{2,4}-?)?\d{4,10})\b"),
        "[REDACTED ID]",
    ),
    # Phone numbers
    (
        re.compile(r"(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}\b"),
        "[REDACTED PHONE]",
    ),
    # Standalone 6+ digit numbers (e.g., student IDs, locker PINs, account numbers)
    (
        re.compile(r"\b\d{6,}\b"),
        "[REDACTED NUMBER]",
    ),
]


def redact_sensitive_text(text: str) -> str:
    """Mask sensitive identifiers such as ID numbers, serials, cards, emails, and phones."""
    if not text:
        return ""
    masked = text
    for pattern, replacement in _PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def sanitize_item_for_viewer(
    item: dict[str, Any],
    viewer: dict[str, Any] | None,
) -> dict[str, Any]:
    """Return an item dictionary safe for the given viewer.

    Owners and admins see full details. Other users see redacted public text
    and never see `private_details`.
    """
    result = dict(item)
    is_privileged = bool(
        viewer and (viewer["id"] == item["user_id"] or viewer.get("role") == "admin")
    )
    has_private = bool(item.get("private_details", "").strip())
    result["has_private_details"] = has_private

    if not is_privileged:
        result["item_name"] = redact_sensitive_text(result.get("item_name", ""))
        result["description"] = redact_sensitive_text(result.get("description", ""))
        result["distinctive_characteristics"] = redact_sensitive_text(
            result.get("distinctive_characteristics", "")
        )
        result["private_details"] = ""
        result["privacy_redacted"] = True
    else:
        result["privacy_redacted"] = False

    return result
