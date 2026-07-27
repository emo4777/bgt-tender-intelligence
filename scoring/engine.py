from __future__ import annotations

import re
from dataclasses import dataclass

POSITIVE_KEYWORDS = {
    "shirt": 1.0,
    "shirting": 1.5,
    "cotton": 1.0,
    "poplin": 1.5,
    "woven": 1.0,
    "stretch": 1.0,
    "printed fabric": 1.5,
    "lining": 1.0,
}

NEGATIVE_KEYWORDS = {
    "wool": 2.0,
    "aramid": 3.0,
    "kevlar": 3.0,
    "ballistic": 3.0,
    "fire resistant": 2.5,
    "flame retardant": 2.5,
    "felt": 1.5,
}


@dataclass(frozen=True)
class ScoreResult:
    score: float
    explanation: str
    positive_matches: tuple[str, ...]
    negative_matches: tuple[str, ...]


def _matches(text: str, keyword: str) -> bool:
    return bool(re.search(rf"\b{re.escape(keyword)}\b", text, flags=re.IGNORECASE))


def score_tender(title: str, description: str) -> ScoreResult:
    """Score tender fit from 0–10 with a neutral baseline of 5."""
    text = f"{title or ''} {description or ''}"
    positive = tuple(word for word in POSITIVE_KEYWORDS if _matches(text, word))
    negative = tuple(word for word in NEGATIVE_KEYWORDS if _matches(text, word))
    raw_score = 5.0
    raw_score += sum(POSITIVE_KEYWORDS[word] for word in positive)
    raw_score -= sum(NEGATIVE_KEYWORDS[word] for word in negative)
    score = round(max(0.0, min(10.0, raw_score)), 1)

    reasons: list[str] = []
    if positive:
        reasons.append(f"Relevant capabilities: {', '.join(positive)}.")
    if negative:
        reasons.append(f"Capability concerns: {', '.join(negative)}.")
    if not reasons:
        reasons.append("No configured positive or negative keywords found; neutral score.")
    reasons.append(f"Final fit score: {score}/10.")
    return ScoreResult(score, " ".join(reasons), positive, negative)

