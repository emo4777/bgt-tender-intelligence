from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class TenderInput:
    title: str
    description: str
    buyer: str
    country: str
    deadline: date
    estimated_value: float | None
    currency: str
    cpv_code: str
    score: float


@dataclass(frozen=True)
class IntelligenceResult:
    summary: str
    business_opportunity: str
    suitable_reasons: tuple[str, ...] = field(default_factory=tuple)
    risks: tuple[str, ...] = field(default_factory=tuple)
    missing_information: tuple[str, ...] = field(default_factory=tuple)
    fabrics: tuple[str, ...] = field(default_factory=tuple)
    certifications: tuple[str, ...] = field(default_factory=tuple)
    missing_certifications: tuple[str, ...] = field(default_factory=tuple)
    recommendation: str = "Consider"
    recommendation_reason: str = ""
    entities: dict[str, tuple[str, ...]] = field(default_factory=dict)
    response_time_seconds: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    requested_provider: str = "rule_based"
    fallback_used: bool = False
    fallback_reason: str = ""


class IntelligenceProvider(Protocol):
    """Stable provider boundary for offline rules or a future LLM."""

    name: str
    version: str

    def analyze(self, tender: TenderInput) -> IntelligenceResult:
        ...
