from __future__ import annotations

import re
from datetime import date

from intelligence.base import IntelligenceResult, TenderInput
from intelligence.profile import bgt_certifications
from scoring.engine import NEGATIVE_KEYWORDS, POSITIVE_KEYWORDS

FIBERS = (
    "cotton", "polyester", "viscose", "rayon", "linen", "wool", "aramid",
    "kevlar", "nylon", "polyamide", "elastane", "spandex", "lyocell", "modal",
    "acrylic", "silk",
)
WEAVES = (
    "poplin", "twill", "satin", "oxford", "plain weave", "dobby", "jacquard",
    "herringbone", "canvas", "ripstop", "woven", "knitted",
)
FINISHES = (
    "wrinkle resistant", "easy-care", "water repellent", "waterproof",
    "antimicrobial", "anti-static", "flame retardant", "fire resistant",
    "mercerized", "brushed", "coated", "bleached", "dyed",
)
CERTIFICATIONS = {
    "OEKO-TEX": r"\boeko[\s-]?tex\b",
    "GOTS": r"\bgots\b|global organic textile standard",
    "OCS": r"\bocs\b|organic content standard",
    "GRS": r"\bgrs\b|global recycled standard",
    "BCI": r"\bbci\b|better cotton",
    "ISO": r"\biso(?:\s|-)?\d{3,5}\b|\biso certification\b",
    "REACH": r"\breach\b",
    "RoHS": r"\brohs\b",
}
BRANDS = ("Lycra", "Tencel", "Cordura", "Kevlar", "Nomex", "Coolmax", "Sympatex")
MILITARY = (
    "military", "defence", "defense", "army", "armed forces", "ballistic",
    "combat", "camouflage", "tactical", "kevlar", "aramid",
)
PRINTING = ("printed fabric", "digital print", "screen print", "sublimation", "printed")
STRETCH = ("stretch", "elastane", "spandex", "lycra")


def _find_terms(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(term for term in terms if re.search(rf"\b{re.escape(term)}\b", text, re.I))


def _unique(items: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(item for item in items if item))


def _sentences_with(text: str, terms: tuple[str, ...]) -> tuple[str, ...]:
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return tuple(
        sentence.strip()
        for sentence in sentences
        if any(re.search(rf"\b{re.escape(term)}\b", sentence, re.I) for term in terms)
    )


class RuleBasedIntelligenceProvider:
    name = "offline-rules"
    version = "1.0"

    def analyze(self, tender: TenderInput) -> IntelligenceResult:
        text = f"{tender.title}. {tender.description}"
        fibers = _find_terms(text, FIBERS)
        weaves = _find_terms(text, WEAVES)
        finishes = _find_terms(text, FINISHES)
        printing = _find_terms(text, PRINTING)
        stretch = _find_terms(text, STRETCH)
        military = _find_terms(text, MILITARY)
        brands = tuple(brand for brand in BRANDS if re.search(rf"\b{brand}\b", text, re.I))
        weights = _unique(
            [f"{value} gsm" for value in re.findall(r"\b(\d{2,4}(?:\.\d+)?)\s*(?:g/?m2|gsm)\b", text, re.I)]
        )
        compositions = _unique(
            [
                f"{percent}% {fiber.lower()}"
                for percent, fiber in re.findall(
                    rf"\b(\d{{1,3}}(?:\.\d+)?)\s*%\s*({'|'.join(FIBERS)})\b",
                    text,
                    re.I,
                )
            ]
        )
        certifications = tuple(
            name for name, pattern in CERTIFICATIONS.items() if re.search(pattern, text, re.I)
        )
        countries = _unique([tender.country] + [
            country for country in (
                "Turkey", "Germany", "France", "Italy", "Spain", "Portugal",
                "Poland", "Belgium", "Netherlands", "United Kingdom", "Ireland",
            )
            if re.search(rf"\b{re.escape(country)}\b", text, re.I)
        ])
        delivery = _sentences_with(
            tender.description,
            ("delivery", "deliver", "shipment", "shipping", "lead time", "incoterm"),
        )

        positive = _find_terms(text, tuple(POSITIVE_KEYWORDS))
        negative = _find_terms(text, tuple(NEGATIVE_KEYWORDS))
        suitable = (
            [f"Matches BGT capabilities: {', '.join(positive)}."]
            if positive else
            ["No direct BGT product keyword was detected."]
        )
        risks: list[str] = []
        if negative:
            risks.append(f"Noncompetitive product signals: {', '.join(negative)}.")
        if military:
            risks.append(f"Military or protective context detected: {', '.join(military)}.")
        days_remaining = (tender.deadline - date.today()).days
        if 0 <= days_remaining < 21:
            risks.append(f"Short response window: {days_remaining} days remaining.")

        confirmed = bgt_certifications()
        missing_certifications = tuple(
            cert for cert in certifications if cert.upper() not in confirmed
        )
        if missing_certifications:
            risks.append(
                "Required certifications are not confirmed in BGT profile: "
                f"{', '.join(missing_certifications)}."
            )

        missing: list[str] = []
        if not compositions:
            missing.append("Exact fabric composition is not stated.")
        if not weights:
            missing.append("Fabric weight (gsm) is not stated.")
        if not certifications:
            missing.append("Certification requirements are not stated.")
        if not delivery:
            missing.append("Detailed delivery or shipping requirements are not stated.")

        fabric_tags = _unique(list(compositions) + list(fibers) + list(weaves) + list(finishes))
        required_fabrics = ", ".join(fabric_tags) or "Textile specifications require review"
        certification_text = ", ".join(certifications) or "None stated"
        delivery_text = " ".join(delivery) or "Not stated"
        value_text = (
            f"{tender.estimated_value:,.0f} {tender.currency}"
            if tender.estimated_value is not None else
            "Value not stated"
        )
        summary = (
            f"Purchase: {tender.title}. Opportunity: {value_text}. "
            f"Required fabrics: {required_fabrics}. Certifications: {certification_text}. "
            f"Delivery: {delivery_text}. Deadline: {tender.deadline.isoformat()}. "
            f"Country: {tender.country}."
        )

        critical = bool(set(negative) & {"aramid", "kevlar", "ballistic", "fire resistant", "flame retardant"})
        if tender.score >= 8 and not critical and not missing_certifications:
            recommendation = "Bid"
            recommendation_reason = "Strong capability match with no critical detected risk."
        elif tender.score >= 5 and not critical:
            recommendation = "Consider"
            recommendation_reason = (
                "Potential fit, but specifications, certification evidence, or commercial details need review."
            )
        else:
            recommendation = "Ignore"
            recommendation_reason = "Low suitability or critical noncompetitive technical requirements."

        return IntelligenceResult(
            summary=summary,
            business_opportunity=value_text,
            suitable_reasons=tuple(suitable),
            risks=tuple(risks) or ("No explicit high-risk terms detected.",),
            missing_information=tuple(missing) or ("No major information gaps detected.",),
            fabrics=fabric_tags,
            certifications=certifications,
            missing_certifications=missing_certifications,
            recommendation=recommendation,
            recommendation_reason=recommendation_reason,
            entities={
                "composition": compositions,
                "fibers": fibers,
                "weave": weaves,
                "finish": finishes,
                "printing": printing,
                "stretch": stretch,
                "weight_gsm": weights,
                "certifications": certifications,
                "countries": countries,
                "brands": brands,
                "military_keywords": military,
                "delivery_requirements": delivery,
            },
            requested_provider="rule_based",
        )
