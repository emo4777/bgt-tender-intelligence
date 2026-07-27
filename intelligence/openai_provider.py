from __future__ import annotations

import json
import time
from typing import Any, Literal

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from config.settings import get_setting
from intelligence.base import IntelligenceResult, TenderInput
from intelligence.profile import bgt_certifications

DEFAULT_OPENAI_MODEL = "gpt-5.6-sol"


class OpenAIProviderError(RuntimeError):
    """Raised after an OpenAI analysis cannot be completed or validated."""


class TenderEntitiesSchema(BaseModel):
    """Closed entity vocabulary required by OpenAI strict structured outputs."""

    model_config = ConfigDict(extra="forbid")

    composition: list[str]
    fibers: list[str]
    weave: list[str]
    finish: list[str]
    printing: list[str]
    stretch: list[str]
    weight_gsm: list[str]
    certifications: list[str]
    countries: list[str]
    brands: list[str]
    military_keywords: list[str]
    delivery_requirements: list[str]


class TenderAnalysisSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    opportunity_assessment: str = Field(min_length=1)
    risks: list[str]
    missing_information: list[str]
    certifications_required: list[str]
    missing_certifications: list[str]
    bgt_suitability_explanation: list[str]
    fabrics: list[str]
    entities: TenderEntitiesSchema
    recommendation: Literal["Bid", "Consider", "Ignore"]
    recommendation_reason: str = Field(min_length=1)


def validate_strict_json_schema(schema: dict[str, Any]) -> None:
    """Reject object schemas that the Responses API strict mode rejects."""

    def visit(node: Any, path: str) -> None:
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                properties = node.get("properties", {})
                if node.get("additionalProperties") is not False:
                    raise OpenAIProviderError(
                        f"{path}: additionalProperties must be false."
                    )
                required = node.get("required")
                if not isinstance(required, list) or set(required) != set(properties):
                    raise OpenAIProviderError(
                        f"{path}: required must contain every property exactly once."
                    )
                if len(required) != len(set(required)):
                    raise OpenAIProviderError(
                        f"{path}: required contains duplicate keys."
                    )
            for key, value in node.items():
                visit(value, f"{path}.{key}")
        elif isinstance(node, list):
            for index, value in enumerate(node):
                visit(value, f"{path}[{index}]")

    visit(schema, "$")


SYSTEM_PROMPT = """You are a textile tender analyst for BGT, a sourcing company.
BGT is strong in cotton poplin, premium shirting, cotton/poly shirting, stretch
wovens, printed woven fabrics, and linings. BGT is generally not competitive in
wool, aramid, kevlar, ballistic, flame-resistant, or highly technical protective
textiles.

Analyze only facts in the tender. Clearly identify uncertainty and missing data.
Do not invent specifications, certifications, values, or delivery terms.
Recommendation must be exactly Bid, Consider, or Ignore.
Return data matching the supplied structured schema."""


def _is_transient(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    return isinstance(exc, (TimeoutError, ConnectionError)) or status_code == 429 or (
        isinstance(status_code, int) and status_code >= 500
    )


class OpenAIProvider:
    name = "openai"

    def __init__(
        self,
        client: Any | None = None,
        *,
        model: str | None = None,
        max_retries: int = 2,
        sleep: Any = time.sleep,
    ) -> None:
        self.model = model or get_setting("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        self.version = self.model
        self.max_retries = max_retries
        self.sleep = sleep
        if client is not None:
            self.client = client
        else:
            api_key = get_setting("OPENAI_API_KEY")
            if not api_key:
                raise OpenAIProviderError(
                    "OPENAI_API_KEY is not configured; using offline intelligence."
                )
            self.client = OpenAI(api_key=api_key, max_retries=0, timeout=45.0)

    def analyze(self, tender: TenderInput) -> IntelligenceResult:
        # Fail locally before any paid request if a future model change produces
        # a schema that OpenAI strict structured outputs cannot accept.
        validate_strict_json_schema(TenderAnalysisSchema.model_json_schema())
        tender_payload = {
            "title": tender.title,
            "description": tender.description,
            "buyer": tender.buyer,
            "country": tender.country,
            "deadline": tender.deadline.isoformat(),
            "estimated_value": tender.estimated_value,
            "currency": tender.currency,
            "cpv_code": tender.cpv_code,
            "existing_suitability_score": tender.score,
            "bgt_confirmed_certifications": sorted(bgt_certifications()),
        }
        started = time.perf_counter()
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.responses.parse(
                    model=self.model,
                    instructions=SYSTEM_PROMPT,
                    input=json.dumps(tender_payload, ensure_ascii=False),
                    text_format=TenderAnalysisSchema,
                    reasoning={"effort": "low"},
                    text={"verbosity": "low"},
                )
                parsed = TenderAnalysisSchema.model_validate(response.output_parsed)
                usage = getattr(response, "usage", None)
                input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
                output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
                total_tokens = int(
                    getattr(usage, "total_tokens", input_tokens + output_tokens) or 0
                )
                return IntelligenceResult(
                    summary=parsed.executive_summary,
                    business_opportunity=parsed.opportunity_assessment,
                    suitable_reasons=tuple(parsed.bgt_suitability_explanation),
                    risks=tuple(parsed.risks),
                    missing_information=tuple(parsed.missing_information),
                    fabrics=tuple(parsed.fabrics),
                    certifications=tuple(parsed.certifications_required),
                    missing_certifications=tuple(parsed.missing_certifications),
                    recommendation=parsed.recommendation,
                    recommendation_reason=parsed.recommendation_reason,
                    entities={
                        key: tuple(values)
                        for key, values in parsed.entities.model_dump().items()
                    },
                    response_time_seconds=time.perf_counter() - started,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    requested_provider="openai",
                )
            except Exception as exc:
                last_error = exc
                if attempt >= self.max_retries or not _is_transient(exc):
                    break
                self.sleep(0.5 * (2**attempt))
        raise OpenAIProviderError(f"OpenAI analysis failed: {last_error}") from last_error
