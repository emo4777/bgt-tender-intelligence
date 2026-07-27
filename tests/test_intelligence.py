from __future__ import annotations

from datetime import date

from intelligence.base import TenderInput
from intelligence.rule_based import RuleBasedIntelligenceProvider


def tender_input(
    title: str,
    description: str,
    *,
    score: float = 8.5,
) -> TenderInput:
    return TenderInput(
        title=title,
        description=description,
        buyer="Public Uniform Agency",
        country="Turkey",
        deadline=date(2026, 12, 15),
        estimated_value=500000,
        currency="EUR",
        cpv_code="19212000",
        score=score,
    )


def test_extracts_textile_entities_and_certifications(monkeypatch):
    monkeypatch.setenv("BGT_CERTIFICATIONS", "OEKO-TEX")
    result = RuleBasedIntelligenceProvider().analyze(
        tender_input(
            "Printed stretch cotton poplin",
            (
                "Fabric shall be 97% cotton and 3% elastane, 135 gsm, with digital "
                "print and wrinkle resistant finish. OEKO-TEX and GOTS certification "
                "required. Delivery within 30 days to Germany. Lycra brand accepted."
            ),
        )
    )

    assert result.entities["composition"] == ("97% cotton", "3% elastane")
    assert "poplin" in result.entities["weave"]
    assert "135 gsm" in result.entities["weight_gsm"]
    assert "digital print" in result.entities["printing"]
    assert "stretch" in result.entities["stretch"]
    assert result.certifications == ("OEKO-TEX", "GOTS")
    assert result.missing_certifications == ("GOTS",)
    assert "Germany" in result.entities["countries"]
    assert "Lycra" in result.entities["brands"]


def test_strong_supported_tender_recommends_bid(monkeypatch):
    monkeypatch.setenv("BGT_CERTIFICATIONS", "OEKO-TEX")
    result = RuleBasedIntelligenceProvider().analyze(
        tender_input(
            "Cotton poplin shirting",
            "100% cotton woven shirt fabric, 120 gsm. OEKO-TEX. Delivery in 60 days.",
            score=10,
        )
    )
    assert result.recommendation == "Bid"
    assert "Strong capability match" in result.recommendation_reason
    assert "Deadline: 2026-12-15" in result.summary


def test_technical_protective_tender_recommends_ignore(monkeypatch):
    monkeypatch.delenv("BGT_CERTIFICATIONS", raising=False)
    result = RuleBasedIntelligenceProvider().analyze(
        tender_input(
            "Military ballistic fabric",
            "Kevlar aramid flame retardant textile for tactical body armour.",
            score=0,
        )
    )
    assert result.recommendation == "Ignore"
    assert "military" in result.entities["military_keywords"]
    assert any("Noncompetitive" in risk for risk in result.risks)


def test_missing_specifications_are_explained():
    result = RuleBasedIntelligenceProvider().analyze(
        tender_input("Uniform textile supply", "General material framework.", score=5)
    )
    assert result.recommendation == "Consider"
    assert "Exact fabric composition is not stated." in result.missing_information
    assert "Fabric weight (gsm) is not stated." in result.missing_information
    assert "Certification requirements are not stated." in result.missing_information
    assert "Detailed delivery or shipping requirements are not stated." in result.missing_information

