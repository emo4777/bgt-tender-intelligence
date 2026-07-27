from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Literal

from openai import OpenAI
from pydantic import BaseModel, ConfigDict, Field

from config.settings import get_setting
from intelligence.openai_provider import (
    DEFAULT_OPENAI_MODEL,
    OpenAIProviderError,
    _is_transient,
    validate_strict_json_schema,
)


class SourcedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str = Field(min_length=1)
    source_pages: list[int]


class DocumentRequirements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fabric_composition: list[SourcedRequirement]
    fiber_names: list[SourcedRequirement]
    weave: list[SourcedRequirement]
    gsm_weight: list[SourcedRequirement]
    width: list[SourcedRequirement]
    color_requirements: list[SourcedRequirement]
    finishing_requirements: list[SourcedRequirement]
    printing_requirements: list[SourcedRequirement]
    stretch_requirements: list[SourcedRequirement]
    certifications: list[SourcedRequirement]
    testing_standards: list[SourcedRequirement]
    sample_requirements: list[SourcedRequirement]
    quantities: list[SourcedRequirement]
    delivery_dates: list[SourcedRequirement]
    delivery_locations: list[SourcedRequirement]
    payment_terms: list[SourcedRequirement]
    penalties: list[SourcedRequirement]
    warranty_obligations: list[SourcedRequirement]
    required_documents: list[SourcedRequirement]
    submission_deadline: list[SourcedRequirement]


class DocumentAnalysisSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    executive_summary: str = Field(min_length=1)
    technical_requirements_summary: str = Field(min_length=1)
    commercial_risks: list[SourcedRequirement]
    missing_information: list[str]
    bgt_suitability_assessment: str = Field(min_length=1)
    recommendation: Literal["Bid", "Consider", "Ignore"]
    recommendation_reason: str = Field(min_length=1)
    requirements: DocumentRequirements


DOCUMENT_SYSTEM_PROMPT = """You analyze tender technical specifications for BGT,
a textile sourcing company. Extract only requirements explicitly supported by the
provided page-labelled PDF text. For every extracted requirement and commercial
risk, include the one-based source page number or numbers. Use an empty array when
a requirement category is absent, and explain material gaps under
missing_information. Do not invent facts. Assess fit against BGT strengths in
cotton poplin, premium shirting, cotton/poly shirting, stretch wovens, printed
wovens, and linings, and its weak fit for wool, aramid, kevlar, ballistic,
flame-resistant, and highly technical protective textiles. Recommendation must
be exactly Bid, Consider, or Ignore."""


@dataclass(frozen=True)
class DocumentAnalysisResult:
    analysis: DocumentAnalysisSchema
    provider_name: str
    model: str
    response_time_seconds: float
    input_tokens: int
    output_tokens: int
    total_tokens: int
    fallback_used: bool = False
    fallback_reason: str = ""


class DocumentOpenAIProvider:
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
                raise OpenAIProviderError("OPENAI_API_KEY is not configured.")
            self.client = OpenAI(api_key=api_key, max_retries=0, timeout=90.0)

    def analyze(self, filename: str, pages: list[dict[str, Any]]) -> DocumentAnalysisResult:
        validate_strict_json_schema(DocumentAnalysisSchema.model_json_schema())
        payload = {"filename": filename, "pages": pages}
        started = time.perf_counter()
        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.client.responses.parse(
                    model=self.model,
                    instructions=DOCUMENT_SYSTEM_PROMPT,
                    input=json.dumps(payload, ensure_ascii=False),
                    text_format=DocumentAnalysisSchema,
                    reasoning={"effort": "low"},
                    text={"verbosity": "low"},
                )
                parsed = DocumentAnalysisSchema.model_validate(response.output_parsed)
                usage = getattr(response, "usage", None)
                input_tokens = int(getattr(usage, "input_tokens", 0) or 0)
                output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
                total_tokens = int(
                    getattr(usage, "total_tokens", input_tokens + output_tokens) or 0
                )
                return DocumentAnalysisResult(
                    analysis=parsed,
                    provider_name=self.name,
                    model=self.model,
                    response_time_seconds=time.perf_counter() - started,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                )
            except Exception as exc:
                last_error = exc
                if attempt >= self.max_retries or not _is_transient(exc):
                    break
                self.sleep(0.5 * (2**attempt))
        raise OpenAIProviderError(
            f"OpenAI document analysis failed: {last_error}"
        ) from last_error
