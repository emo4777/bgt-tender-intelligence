from __future__ import annotations

import json
import re
from dataclasses import replace
from time import perf_counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import get_setting
from intelligence import (
    IntelligenceProvider,
    OpenAIProvider,
    RuleBasedIntelligenceProvider,
    TenderInput,
    configured_provider_name,
    get_intelligence_provider,
)
from models.intelligence import TenderIntelligence
from models.tender import Tender


def safe_error_message(exc: Exception) -> str:
    """Return a useful error without ever exposing configured credentials."""
    message = str(exc)
    secrets = [
        get_setting("OPENAI_API_KEY", ""),
        get_setting("OPENAI_ORG_ID", ""),
        get_setting("OPENAI_PROJECT_ID", ""),
    ]
    for secret in secrets:
        if secret:
            message = message.replace(secret, "[REDACTED]")
    return re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[REDACTED]", message)


def analyze_tender(
    tender: Tender,
    provider: IntelligenceProvider | None = None,
) -> TenderIntelligence:
    requested_provider = provider.name if provider is not None else configured_provider_name()
    tender_input = TenderInput(
        title=tender.title,
        description=tender.description,
        buyer=tender.buyer,
        country=tender.country,
        deadline=tender.deadline,
        estimated_value=tender.estimated_value,
        currency=tender.currency,
        cpv_code=tender.cpv_code,
        score=tender.score,
    )
    started = perf_counter()
    fallback_used = False
    fallback_reason = ""
    try:
        selected_provider = provider or get_intelligence_provider()
        result = selected_provider.analyze(tender_input)
    except Exception as exc:
        if requested_provider == "rule_based":
            raise
        fallback_used = True
        fallback_reason = safe_error_message(exc)
        selected_provider = RuleBasedIntelligenceProvider()
        result = selected_provider.analyze(tender_input)
    elapsed = perf_counter() - started
    result = replace(
        result,
        response_time_seconds=max(result.response_time_seconds, elapsed),
        requested_provider=requested_provider,
        fallback_used=fallback_used,
        fallback_reason=fallback_reason,
    )
    return TenderIntelligence(
        tender=tender,
        summary=result.summary,
        business_opportunity=result.business_opportunity,
        suitable_reasons_json=json.dumps(result.suitable_reasons, ensure_ascii=False),
        risks_json=json.dumps(result.risks, ensure_ascii=False),
        missing_information_json=json.dumps(result.missing_information, ensure_ascii=False),
        fabrics_json=json.dumps(result.fabrics, ensure_ascii=False),
        certifications_json=json.dumps(result.certifications, ensure_ascii=False),
        missing_certifications_json=json.dumps(
            result.missing_certifications, ensure_ascii=False
        ),
        recommendation=result.recommendation,
        recommendation_reason=result.recommendation_reason,
        entities_json=json.dumps(result.entities, ensure_ascii=False),
        provider_name=selected_provider.name,
        provider_version=selected_provider.version,
        requested_provider=result.requested_provider,
        response_time_seconds=result.response_time_seconds,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        total_tokens=result.total_tokens,
        fallback_used=result.fallback_used,
        fallback_reason=result.fallback_reason,
    )


def backfill_intelligence(
    session: Session,
    provider: IntelligenceProvider | None = None,
) -> int:
    # Page loads must always be free. A caller must explicitly pass another
    # provider to opt into any external analysis.
    selected_provider = provider or RuleBasedIntelligenceProvider()
    analyzed_ids = select(TenderIntelligence.tender_id)
    missing = session.scalars(
        select(Tender).where(Tender.id.not_in(analyzed_ids))
    ).all()
    for tender in missing:
        session.add(analyze_tender(tender, selected_provider))
    session.commit()
    return len(missing)


def analyze_tender_with_openai(
    session: Session,
    tender_id: int,
    *,
    force: bool = False,
    provider: IntelligenceProvider | None = None,
) -> tuple[TenderIntelligence, bool]:
    """Analyze one tender, returning (analysis, cache_hit)."""
    tender = session.get(Tender, tender_id)
    if tender is None:
        raise ValueError("The selected tender no longer exists.")

    cached = session.scalar(
        select(TenderIntelligence).where(TenderIntelligence.tender_id == tender_id)
    )
    if cached is not None and cached.requested_provider == "openai" and not force:
        return cached, True

    analysis = analyze_tender(tender, provider or OpenAIProvider())
    if cached is not None:
        session.delete(cached)
        session.flush()
    session.add(analysis)
    session.commit()
    return analysis, False


_STANDARD_TOKEN_PRICING_PER_MILLION = {
    "gpt-5.6-sol": (5.0, 30.0),
    "gpt-5.6-terra": (2.5, 15.0),
    "gpt-5.6-luna": (1.0, 6.0),
    "gpt-5.4": (2.5, 15.0),
    "gpt-5.4-mini": (0.75, 4.5),
    "gpt-5.4-nano": (0.2, 1.25),
}


def estimated_cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    """Estimate standard-tier text-token cost; unknown models return zero."""
    input_rate, output_rate = _STANDARD_TOKEN_PRICING_PER_MILLION.get(
        model, (0.0, 0.0)
    )
    return (input_tokens * input_rate + output_tokens * output_rate) / 1_000_000


def intelligence_records(session: Session) -> list[dict]:
    rows = session.execute(
        select(Tender, TenderIntelligence)
        .join(TenderIntelligence, Tender.id == TenderIntelligence.tender_id)
        .order_by(Tender.score.desc(), Tender.deadline.asc())
    ).all()
    records: list[dict] = []
    for tender, analysis in rows:
        records.append({
            "id": tender.id,
            "title": tender.title,
            "buyer": tender.buyer,
            "country": tender.country,
            "deadline": tender.deadline,
            "estimated_value": tender.estimated_value,
            "currency": tender.currency,
            "source_url": tender.official_source_url,
            "score": tender.score,
            "summary": analysis.summary,
            "business_opportunity": analysis.business_opportunity,
            "suitable_reasons": json.loads(analysis.suitable_reasons_json),
            "risks": json.loads(analysis.risks_json),
            "missing_information": json.loads(analysis.missing_information_json),
            "fabrics": json.loads(analysis.fabrics_json),
            "certifications": json.loads(analysis.certifications_json),
            "missing_certifications": json.loads(analysis.missing_certifications_json),
            "recommendation": analysis.recommendation,
            "recommendation_reason": analysis.recommendation_reason,
            "entities": json.loads(analysis.entities_json),
            "provider_name": analysis.provider_name,
            "provider_version": analysis.provider_version,
            "requested_provider": analysis.requested_provider,
            "response_time_seconds": analysis.response_time_seconds,
            "input_tokens": analysis.input_tokens,
            "output_tokens": analysis.output_tokens,
            "total_tokens": analysis.total_tokens,
            "estimated_cost_usd": estimated_cost_usd(
                analysis.provider_version,
                analysis.input_tokens,
                analysis.output_tokens,
            ),
            "fallback_used": analysis.fallback_used,
            "fallback_reason": analysis.fallback_reason,
        })
    return records
