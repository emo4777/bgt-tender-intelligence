from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from models.tender import Base, Tender


class TenderIntelligence(Base):
    __tablename__ = "tender_intelligence"

    id: Mapped[int] = mapped_column(primary_key=True)
    tender_id: Mapped[int] = mapped_column(
        ForeignKey("tenders.id", ondelete="CASCADE"), unique=True, index=True
    )
    summary: Mapped[str] = mapped_column(Text)
    business_opportunity: Mapped[str] = mapped_column(String(300))
    suitable_reasons_json: Mapped[str] = mapped_column(Text)
    risks_json: Mapped[str] = mapped_column(Text)
    missing_information_json: Mapped[str] = mapped_column(Text)
    fabrics_json: Mapped[str] = mapped_column(Text)
    certifications_json: Mapped[str] = mapped_column(Text)
    missing_certifications_json: Mapped[str] = mapped_column(Text)
    recommendation: Mapped[str] = mapped_column(String(20), index=True)
    recommendation_reason: Mapped[str] = mapped_column(Text)
    entities_json: Mapped[str] = mapped_column(Text)
    provider_name: Mapped[str] = mapped_column(String(100))
    provider_version: Mapped[str] = mapped_column(String(30))
    requested_provider: Mapped[str] = mapped_column(String(30), default="rule_based")
    response_time_seconds: Mapped[float] = mapped_column(Float, default=0.0)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    total_tokens: Mapped[int] = mapped_column(Integer, default=0)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    fallback_reason: Mapped[str] = mapped_column(Text, default="")
    generated_at: Mapped[datetime] = mapped_column(
        DateTime, default=lambda: datetime.now(UTC)
    )

    tender: Mapped[Tender] = relationship()
