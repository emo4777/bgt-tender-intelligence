from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from time import perf_counter
from typing import Any
import re
from urllib.parse import urlparse

import pandas as pd
import requests
from sqlalchemy.orm import Session

from services.importer import import_tender_records

TED_SEARCH_URL = "https://api.ted.europa.eu/v3/notices/search"
TED_FIELDS = [
    "publication-number",
    "publication-date",
    "title-proc",
    "description-proc",
    "organisation-name-buyer",
    "buyer-country",
    "place-of-performance-country-proc",
    "deadline",
    "classification-cpv",
    "estimated-value-proc",
    "estimated-value-cur-proc",
]
TEXTILE_QUERY = (
    'FT = (shirt* OR cotton OR poplin OR woven OR stretch OR "printed fabric" '
    'OR lining OR wool OR aramid OR kevlar OR ballistic OR "fire resistant" '
    'OR "flame retardant" OR felt)'
)


class TedApiError(RuntimeError):
    """A user-safe error raised when TED cannot be queried."""


@dataclass
class TedSyncResult:
    imported: int = 0
    skipped: int = 0
    fetched: int = 0
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)


def build_ted_query(start_date: date, end_date: date, active_only: bool) -> str:
    if start_date > end_date:
        raise ValueError("Publication start date must not be after the end date.")
    date_query = (
        f"publication-date = ({start_date:%Y%m%d} <> {end_date:%Y%m%d})"
        if start_date != end_date
        else f"publication-date = {start_date:%Y%m%d}"
    )
    parts = [TEXTILE_QUERY, date_query]
    if active_only:
        parts.append(f"deadline >= {date.today():%Y%m%d}")
    return " AND ".join(f"({part})" for part in parts)


def _first(value: Any, default: str = "") -> str:
    if isinstance(value, list):
        return str(next((item for item in value if item not in (None, "")), default))
    return str(value) if value not in (None, "") else default


def _localized(value: Any, default: str = "") -> str:
    if not isinstance(value, dict):
        return _first(value, default)
    for language in ("eng", "ENG"):
        if language in value:
            return _first(value[language], default)
    for localized in value.values():
        text = _first(localized)
        if text:
            return text
    return default


def _is_official_ted_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value)
    return (
        parsed.scheme == "https"
        and (parsed.hostname or "").lower() in {"ted.europa.eu", "www.ted.europa.eu"}
    )


def _source_url(notice: dict[str, Any], publication_number: str) -> str | None:
    html_links = notice.get("links", {}).get("html", {})
    if isinstance(html_links, dict):
        candidates = [html_links.get("ENG"), *html_links.values()]
        for candidate in candidates:
            if _is_official_ted_url(candidate):
                return candidate
    if re.fullmatch(r"\d{1,8}-\d{4}", publication_number):
        return f"https://ted.europa.eu/en/notice/-/detail/{publication_number}"
    return None


def normalize_ted_notice(notice: dict[str, Any]) -> dict[str, Any]:
    publication_number = _first(notice.get("publication-number"))
    if not publication_number:
        raise ValueError("TED notice has no publication number")

    deadlines = pd.to_datetime(notice.get("deadline", []), errors="coerce", utc=True)
    valid_deadlines = [item for item in deadlines if not pd.isna(item)]
    if not valid_deadlines:
        raise ValueError(f"TED notice {publication_number} has no tender deadline")

    cpv_codes = list(dict.fromkeys(str(code) for code in notice.get("classification-cpv", []) if code))
    country = _first(notice.get("buyer-country")) or _first(
        notice.get("place-of-performance-country-proc"), "Unknown"
    )
    title = _localized(notice.get("title-proc"), f"TED notice {publication_number}")
    description = _localized(notice.get("description-proc"), title)
    publication_value = _first(notice.get("publication-date"))
    try:
        publication_date = datetime.strptime(publication_value[:10], "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(
            f"TED notice {publication_number} has an invalid publication date"
        ) from exc

    official_source_url = _source_url(notice, publication_number)
    return {
        "title": title,
        "buyer": _localized(notice.get("organisation-name-buyer"), "Unknown buyer"),
        "country": country,
        "publication_date": publication_date,
        "deadline": max(valid_deadlines).date(),
        "estimated_value": notice.get("estimated-value-proc"),
        "currency": _first(notice.get("estimated-value-cur-proc"), "EUR"),
        "cpv_code": ", ".join(cpv_codes),
        "description": description,
        # source_url remains the stable import identity. Only the separately
        # validated official_source_url may be rendered as a public link.
        "source_url": official_source_url or f"ted:{publication_number}",
        "official_source_url": official_source_url,
    }


class TedService:
    def __init__(
        self,
        http_client: Any | None = None,
        *,
        timeout: float = 30.0,
        page_size: int = 250,
        max_pages: int = 4,
    ) -> None:
        self.http_client = http_client or requests.Session()
        self.timeout = timeout
        self.page_size = page_size
        self.max_pages = max_pages

    def fetch_notices(
        self,
        start_date: date,
        end_date: date,
        *,
        active_only: bool = True,
    ) -> list[dict[str, Any]]:
        query = build_ted_query(start_date, end_date, active_only)
        notices: list[dict[str, Any]] = []
        for page in range(1, self.max_pages + 1):
            payload = {
                "query": query,
                "fields": TED_FIELDS,
                "page": page,
                "limit": self.page_size,
                "scope": "ACTIVE" if active_only else "ALL",
                "onlyLatestVersions": True,
                "paginationMode": "PAGE_NUMBER",
            }
            try:
                response = self.http_client.post(
                    TED_SEARCH_URL,
                    json=payload,
                    timeout=self.timeout,
                    headers={"Accept": "application/json"},
                )
                response.raise_for_status()
                body = response.json()
            except (requests.RequestException, ValueError) as exc:
                raise TedApiError(
                    "TED is temporarily unavailable. Please try again later or use CSV import."
                ) from exc

            page_notices = body.get("notices", [])
            if not isinstance(page_notices, list):
                raise TedApiError("TED returned an unexpected response. Please try again later.")
            notices.extend(page_notices)
            total = int(body.get("totalNoticeCount", len(notices)))
            if not page_notices or len(notices) >= total or len(page_notices) < self.page_size:
                break
        return notices

    def sync(
        self,
        session: Session,
        start_date: date,
        end_date: date,
        *,
        active_only: bool = True,
    ) -> TedSyncResult:
        started = perf_counter()
        notices = self.fetch_notices(start_date, end_date, active_only=active_only)
        normalized: list[dict[str, Any]] = []
        normalization_errors: list[str] = []
        for notice in notices:
            try:
                normalized.append(normalize_ted_notice(notice))
            except (TypeError, ValueError) as exc:
                normalization_errors.append(str(exc))

        imported = import_tender_records(normalized, session, row_label="TED notice")
        return TedSyncResult(
            imported=imported.imported,
            skipped=imported.skipped,
            fetched=len(notices),
            duration_seconds=perf_counter() - started,
            errors=normalization_errors + imported.errors,
        )
