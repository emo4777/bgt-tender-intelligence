from __future__ import annotations

from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path
from collections.abc import Iterable, Mapping
from typing import Any, BinaryIO
from urllib.parse import urlparse

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from intelligence.rule_based import RuleBasedIntelligenceProvider
from models.tender import Tender
from scoring.engine import score_tender
from services.intelligence import analyze_tender

REQUIRED_COLUMNS = {
    "title",
    "buyer",
    "country",
    "publication_date",
    "deadline",
    "estimated_value",
    "currency",
    "cpv_code",
    "description",
    "source_url",
}


@dataclass
class ImportResult:
    imported: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def _public_source_url(row: Mapping[str, Any], source_identity: str) -> str | None:
    explicit = row.get("official_source_url")
    candidate = str(explicit).strip() if explicit not in (None, "") else source_identity
    if candidate in ("", "nan"):
        return None
    parsed = urlparse(candidate)
    if (parsed.hostname or "").casefold().endswith(".example.org"):
        return None
    return candidate if parsed.scheme in {"http", "https"} and parsed.netloc else None


def _read_csv(source: str | Path | BinaryIO | BytesIO) -> pd.DataFrame:
    return pd.read_csv(source, dtype={"cpv_code": str, "currency": str})


def import_tender_records(
    records: Iterable[Mapping[str, Any]],
    session: Session,
    *,
    row_label: str = "Record",
) -> ImportResult:
    """Validate, score, and persist normalized tender records."""
    result = ImportResult()
    known_urls = set(session.scalars(select(Tender.source_url)).all())
    for index, row in enumerate(records, start=1):
        try:
            source_url = str(row["source_url"]).strip()
            if not source_url or source_url == "nan":
                raise ValueError("source_url is required")
            if source_url in known_urls:
                result.skipped += 1
                continue

            publication_date = pd.to_datetime(row["publication_date"], errors="raise").date()
            deadline = pd.to_datetime(row["deadline"], errors="raise").date()
            if deadline < publication_date:
                raise ValueError("deadline is before publication_date")
            value = pd.to_numeric(row["estimated_value"], errors="coerce")
            estimated_value = None if pd.isna(value) else float(value)
            score = score_tender(str(row["title"]), str(row["description"]))
            tender = Tender(
                title=str(row["title"]).strip(),
                buyer=str(row["buyer"]).strip(),
                country=str(row["country"]).strip(),
                publication_date=publication_date,
                deadline=deadline,
                estimated_value=estimated_value,
                currency=str(row["currency"]).strip().upper()[:3],
                cpv_code=str(row["cpv_code"]).strip(),
                description=str(row["description"]).strip(),
                source_url=source_url,
                official_source_url=_public_source_url(row, source_url),
                score=score.score,
                score_explanation=score.explanation,
            )
            session.add(tender)
            session.add(analyze_tender(tender, RuleBasedIntelligenceProvider()))
            known_urls.add(source_url)
            result.imported += 1
        except Exception as exc:
            result.errors.append(f"{row_label} {index}: {exc}")
    session.commit()
    return result


def import_tenders_csv(source: str | Path | BinaryIO | BytesIO, session: Session) -> ImportResult:
    frame = _read_csv(source)
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"CSV is missing required columns: {', '.join(sorted(missing))}")
    return import_tender_records(
        frame.to_dict(orient="records"),
        session,
        row_label="CSV row",
    )
