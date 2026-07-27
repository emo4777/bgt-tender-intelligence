from __future__ import annotations

from config.settings import get_setting


def bgt_certifications() -> set[str]:
    """Return certifications explicitly confirmed in BGT's configured profile."""
    configured = get_setting("BGT_CERTIFICATIONS", "") or ""
    return {item.strip().upper() for item in configured.split(",") if item.strip()}
