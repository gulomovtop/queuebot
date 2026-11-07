from __future__ import annotations

from app.database.models import PATIENT_NAME_MAX_LEN

# Common Uzbek apostrophe variants: ' ` ʻ ʼ ’ ‘ ´
APOSTROPHES = set("'`ʻʼ’‘´")


def validate_patient_name(raw: str | None) -> str | None:
    """Return the cleaned name, or None when it is not a realistic person name.

    Latin and Cyrillic (any alphabetic script) letters, spaces, hyphens and apostrophes only.
    """
    if raw is None:
        return None
    name = " ".join(raw.split())
    if not name or len(name) > PATIENT_NAME_MAX_LEN:
        return None
    letters = 0
    for ch in name:
        if ch.isalpha():
            letters += 1
        elif ch in APOSTROPHES or ch in " -":
            continue
        else:
            return None  # digits, symbols, emoji, markup characters
    return name if letters >= 2 else None
