from __future__ import annotations

from datetime import date
from io import StringIO

import pytest
import requests
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from models.intelligence import TenderIntelligence
from models.tender import Base, Tender
from services.importer import import_tenders_csv
from services.ted import TedApiError, TedService, build_ted_query, normalize_ted_notice


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def ted_notice(publication_number: str = "123456-2026") -> dict:
    return {
        "publication-number": publication_number,
        "publication-date": "2026-07-20+02:00",
        "title-proc": {"eng": "Cotton poplin shirting framework"},
        "description-proc": {"eng": "Supply of premium woven shirt fabric."},
        "organisation-name-buyer": {"eng": ["European Uniform Agency"]},
        "buyer-country": ["BEL"],
        "deadline": [
            "2026-08-10T10:00:00+02:00",
            "2026-09-01T10:00:00+02:00",
        ],
        "classification-cpv": ["19212000", "19212000"],
        "estimated-value-proc": 450000,
        "estimated-value-cur-proc": "EUR",
        "links": {
            "html": {
                "ENG": f"https://ted.europa.eu/en/notice/-/detail/{publication_number}"
            }
        },
    }


class FakeResponse:
    def __init__(self, payload: dict, error: Exception | None = None):
        self.payload = payload
        self.error = error

    def raise_for_status(self):
        if self.error:
            raise self.error

    def json(self):
        return self.payload


class FakeHttp:
    def __init__(self, responses: list[FakeResponse]):
        self.responses = responses
        self.calls: list[dict] = []

    def post(self, _url, **kwargs):
        self.calls.append(kwargs)
        return self.responses.pop(0)


def test_csv_importer_scores_and_skips_duplicates(db_session):
    csv_text = """title,buyer,country,publication_date,deadline,estimated_value,currency,cpv_code,description,source_url
Cotton poplin,Buyer,Turkey,2026-07-01,2026-08-01,1000,EUR,19212000,Woven shirting,https://example.test/1
"""
    first = import_tenders_csv(StringIO(csv_text), db_session)
    second = import_tenders_csv(StringIO(csv_text), db_session)
    tender = db_session.scalar(select(Tender))
    intelligence = db_session.scalar(select(TenderIntelligence))

    assert (first.imported, first.skipped, first.errors) == (1, 0, [])
    assert (second.imported, second.skipped) == (0, 1)
    assert tender is not None and tender.score >= 8
    assert intelligence is not None
    assert intelligence.recommendation == "Bid"


def test_build_ted_query_applies_date_and_active_deadline():
    query = build_ted_query(date(2026, 7, 1), date(2026, 7, 20), active_only=True)
    assert "publication-date = (20260701 <> 20260720)" in query
    assert "deadline >=" in query
    assert "cotton" in query


def test_normalize_ted_notice_uses_latest_deadline_and_unique_cpv():
    record = normalize_ted_notice(ted_notice())
    assert record["deadline"] == date(2026, 9, 1)
    assert record["cpv_code"] == "19212000"
    assert record["buyer"] == "European Uniform Agency"
    assert record["country"] == "BEL"
    assert record["official_source_url"] == (
        "https://ted.europa.eu/en/notice/-/detail/123456-2026"
    )
    assert record["source_url"] == record["official_source_url"]


def test_ted_notice_builds_official_url_from_valid_publication_identifier():
    notice = ted_notice("00176184-2026")
    notice.pop("links")

    record = normalize_ted_notice(notice)

    assert record["official_source_url"] == (
        "https://ted.europa.eu/en/notice/-/detail/00176184-2026"
    )


def test_ted_notice_without_official_url_uses_non_link_identity():
    notice = ted_notice("legacy-identifier")
    notice["links"] = {
        "html": {"ENG": "https://untrusted.example.com/fake-notice"}
    }

    record = normalize_ted_notice(notice)

    assert record["official_source_url"] is None
    assert record["source_url"] == "ted:legacy-identifier"


def test_non_url_sample_identity_is_not_exposed_as_source(db_session):
    csv_text = """title,buyer,country,publication_date,deadline,estimated_value,currency,cpv_code,description,source_url
Sample cotton,Buyer,Turkey,2026-07-01,2026-08-01,1000,EUR,19212000,Woven shirting,sample:TR-001
"""

    result = import_tenders_csv(StringIO(csv_text), db_session)
    tender = db_session.scalar(
        select(Tender).where(Tender.source_url == "sample:TR-001")
    )

    assert result.imported == 1
    assert tender is not None
    assert tender.official_source_url is None


def test_import_never_uses_configured_paid_provider(db_session, monkeypatch):
    monkeypatch.setenv("INTELLIGENCE_PROVIDER", "openai")
    monkeypatch.setattr(
        "services.intelligence.get_intelligence_provider",
        lambda: (_ for _ in ()).throw(AssertionError("paid provider was selected")),
    )
    csv_text = """title,buyer,country,publication_date,deadline,estimated_value,currency,cpv_code,description,source_url
Offline import,Buyer,Turkey,2026-07-01,2026-08-01,1000,EUR,19212000,Cotton poplin,sample:offline-1
"""

    result = import_tenders_csv(StringIO(csv_text), db_session)

    assert result.imported == 1
    analysis = db_session.scalar(select(TenderIntelligence))
    assert analysis.provider_name == "offline-rules"


def test_ted_sync_imports_then_skips_duplicate(db_session):
    payload = {"notices": [ted_notice()], "totalNoticeCount": 1}
    http = FakeHttp([FakeResponse(payload), FakeResponse(payload)])
    service = TedService(http_client=http, page_size=10)

    first = service.sync(db_session, date(2026, 7, 20), date(2026, 7, 20))
    second = service.sync(db_session, date(2026, 7, 20), date(2026, 7, 20))

    assert (first.fetched, first.imported, first.skipped) == (1, 1, 0)
    assert (second.fetched, second.imported, second.skipped) == (1, 0, 1)
    assert first.duration_seconds >= 0
    assert http.calls[0]["json"]["scope"] == "ACTIVE"


def test_ted_unavailable_raises_friendly_error(db_session):
    http = FakeHttp(
        [FakeResponse({}, requests.ConnectionError("service unavailable"))]
    )
    service = TedService(http_client=http)

    with pytest.raises(TedApiError, match="temporarily unavailable"):
        service.sync(db_session, date(2026, 7, 20), date(2026, 7, 20))
