from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from intelligence.base import TenderInput
from intelligence.openai_provider import (
    OpenAIProvider,
    OpenAIProviderError,
    TenderAnalysisSchema,
    validate_strict_json_schema,
)
from models.intelligence import TenderIntelligence
from models.tender import Base, Tender
from services.intelligence import (
    analyze_tender,
    analyze_tender_with_openai,
    backfill_intelligence,
    estimated_cost_usd,
    safe_error_message,
)


VALID_ANALYSIS = {
    "executive_summary": "Cotton poplin fabric for public uniform shirts.",
    "opportunity_assessment": "Strong 500,000 EUR shirting opportunity.",
    "risks": ["Short delivery schedule."],
    "missing_information": ["Payment terms are not stated."],
    "certifications_required": ["OEKO-TEX"],
    "missing_certifications": ["OEKO-TEX"],
    "bgt_suitability_explanation": ["Matches cotton poplin capability."],
    "fabrics": ["cotton poplin"],
    "entities": {
        "composition": ["100% cotton"],
        "fibers": ["cotton"],
        "weave": ["poplin"],
        "finish": [],
        "printing": [],
        "stretch": [],
        "weight_gsm": [],
        "certifications": ["OEKO-TEX"],
        "countries": ["Belgium"],
        "brands": [],
        "military_keywords": [],
        "delivery_requirements": ["Delivery in 30 days."],
    },
    "recommendation": "Consider",
    "recommendation_reason": "Good product fit; certification must be confirmed.",
}


def input_tender() -> TenderInput:
    return TenderInput(
        title="Cotton poplin shirts",
        description="OEKO-TEX cotton poplin with delivery in 30 days.",
        buyer="Uniform Agency",
        country="Belgium",
        deadline=date(2026, 10, 1),
        estimated_value=500000,
        currency="EUR",
        cpv_code="19212000",
        score=9,
    )


class FakeResponses:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return SimpleNamespace(
            output_parsed=output,
            usage=SimpleNamespace(
                input_tokens=120,
                output_tokens=80,
                total_tokens=200,
            ),
        )


class FakeClient:
    def __init__(self, outputs):
        self.responses = FakeResponses(outputs)


def test_openai_provider_returns_validated_structured_result():
    client = FakeClient([VALID_ANALYSIS])
    provider = OpenAIProvider(client=client, model="gpt-test", sleep=lambda _: None)

    result = provider.analyze(input_tender())

    assert result.recommendation == "Consider"
    assert result.total_tokens == 200
    assert result.input_tokens == 120
    assert result.output_tokens == 80
    assert result.entities["fibers"] == ("cotton",)
    call = client.responses.calls[0]
    assert call["model"] == "gpt-test"
    assert call["reasoning"] == {"effort": "low"}
    assert call["text_format"].__name__ == "TenderAnalysisSchema"


def test_generated_schema_is_valid_for_openai_strict_structured_outputs():
    schema = TenderAnalysisSchema.model_json_schema()

    validate_strict_json_schema(schema)

    def assert_closed_and_fully_required(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
                assert len(node["required"]) == len(node["properties"])
            for value in node.values():
                assert_closed_and_fully_required(value)
        elif isinstance(node, list):
            for value in node:
                assert_closed_and_fully_required(value)

    assert_closed_and_fully_required(schema)
    entities = schema["$defs"]["TenderEntitiesSchema"]
    assert entities["additionalProperties"] is False
    assert "entities" in schema["required"]
    assert set(entities["required"]) == set(entities["properties"])


def test_schema_validation_happens_before_responses_api_call(monkeypatch):
    client = FakeClient([VALID_ANALYSIS])
    provider = OpenAIProvider(client=client, model="gpt-test", sleep=lambda _: None)

    def reject(_schema):
        raise OpenAIProviderError("invalid local schema")

    monkeypatch.setattr(
        "intelligence.openai_provider.validate_strict_json_schema", reject
    )

    with pytest.raises(OpenAIProviderError, match="invalid local schema"):
        provider.analyze(input_tender())
    assert client.responses.calls == []


def test_openai_provider_retries_transient_failures():
    client = FakeClient([TimeoutError("timeout"), VALID_ANALYSIS])
    sleeps = []
    provider = OpenAIProvider(
        client=client,
        model="gpt-test",
        max_retries=2,
        sleep=sleeps.append,
    )

    result = provider.analyze(input_tender())

    assert result.total_tokens == 200
    assert len(client.responses.calls) == 2
    assert sleeps == [0.5]


def test_openai_provider_rejects_invalid_structured_output():
    client = FakeClient([{"recommendation": "Maybe"}])
    provider = OpenAIProvider(client=client, model="gpt-test", sleep=lambda _: None)

    with pytest.raises(OpenAIProviderError, match="analysis failed"):
        provider.analyze(input_tender())
    assert len(client.responses.calls) == 1


class FailingProvider:
    name = "openai"
    version = "gpt-test"

    def analyze(self, _tender):
        raise TimeoutError("upstream timeout")


def tender_model(source_url: str = "https://example.test/tender") -> Tender:
    return Tender(
        title="Cotton poplin shirts",
        buyer="Uniform Agency",
        country="Belgium",
        publication_date=date(2026, 7, 1),
        deadline=date(2026, 10, 1),
        estimated_value=500000,
        currency="EUR",
        cpv_code="19212000",
        description="Supply of cotton poplin shirting.",
        source_url=source_url,
        score=9,
        score_explanation="Strong fit.",
    )


def test_orchestration_falls_back_to_rules_and_records_reason():
    analysis = analyze_tender(tender_model(), provider=FailingProvider())

    assert analysis.provider_name == "offline-rules"
    assert analysis.requested_provider == "openai"
    assert analysis.fallback_used is True
    assert "upstream timeout" in analysis.fallback_reason
    assert analysis.total_tokens == 0


class CountingProvider:
    name = "rule_based"
    version = "counting"

    def __init__(self):
        from intelligence.rule_based import RuleBasedIntelligenceProvider

        self.delegate = RuleBasedIntelligenceProvider()
        self.calls = 0

    def analyze(self, tender):
        self.calls += 1
        return self.delegate.analyze(tender)


def test_persisted_analysis_is_cache_and_prevents_repeat_calls():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    provider = CountingProvider()
    with Session(engine) as session:
        session.add(tender_model())
        session.commit()
        assert backfill_intelligence(session, provider) == 1
        assert backfill_intelligence(session, provider) == 0
        assert provider.calls == 1
        assert session.scalar(select(TenderIntelligence)) is not None


def test_missing_api_key_automatically_falls_back(monkeypatch):
    monkeypatch.setenv("INTELLIGENCE_PROVIDER", "openai")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    analysis = analyze_tender(tender_model())

    assert analysis.provider_name == "offline-rules"
    assert analysis.requested_provider == "openai"
    assert analysis.fallback_used is True
    assert "OPENAI_API_KEY" in analysis.fallback_reason


def test_manual_openai_analysis_targets_one_tender_and_uses_cache():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    provider = CountingProvider()
    provider.name = "openai"
    provider.version = "gpt-test"
    with Session(engine) as session:
        session.add_all([
            tender_model("https://example.test/selected"),
            tender_model("https://example.test/not-selected"),
        ])
        session.commit()
        selected_id = session.scalar(
            select(Tender.id).where(
                Tender.source_url == "https://example.test/selected"
            )
        )

        first, first_cache_hit = analyze_tender_with_openai(
            session, selected_id, provider=provider
        )
        second, second_cache_hit = analyze_tender_with_openai(
            session, selected_id, provider=provider
        )

        assert first_cache_hit is False
        assert second_cache_hit is True
        assert first.id == second.id
        assert provider.calls == 1
        assert session.scalar(
            select(TenderIntelligence).where(
                TenderIntelligence.tender_id != selected_id
            )
        ) is None


def test_manual_openai_force_reanalysis_calls_provider_again():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    provider = CountingProvider()
    provider.name = "openai"
    provider.version = "gpt-test"
    with Session(engine) as session:
        session.add(tender_model())
        session.commit()
        tender_id = session.scalar(select(Tender.id))

        analyze_tender_with_openai(session, tender_id, provider=provider)
        analyze_tender_with_openai(
            session, tender_id, force=True, provider=provider
        )

        assert provider.calls == 2
        assert len(session.scalars(select(TenderIntelligence)).all()) == 1


def test_default_backfill_is_offline_even_when_openai_is_configured(monkeypatch):
    monkeypatch.setenv("INTELLIGENCE_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-must-not-be-used")
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add(tender_model())
        session.commit()

        assert backfill_intelligence(session) == 1
        analysis = session.scalar(select(TenderIntelligence))
        assert analysis.provider_name == "offline-rules"
        assert analysis.requested_provider == "offline-rules"


def test_cost_estimate_and_api_key_redaction(monkeypatch):
    assert estimated_cost_usd("gpt-5.6-sol", 1_000_000, 1_000_000) == 35.0
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret-value-123456")
    message = safe_error_message(
        RuntimeError("request failed for sk-secret-value-123456")
    )
    assert "sk-secret" not in message
    assert "[REDACTED]" in message
