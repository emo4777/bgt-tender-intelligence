from __future__ import annotations

from config.settings import get_setting
from intelligence.base import IntelligenceProvider
from intelligence.openai_provider import OpenAIProvider
from intelligence.rule_based import RuleBasedIntelligenceProvider


def configured_provider_name() -> str:
    return (get_setting("INTELLIGENCE_PROVIDER", "rule_based") or "rule_based").strip().lower()


def get_intelligence_provider() -> IntelligenceProvider:
    provider_name = configured_provider_name()
    if provider_name == "rule_based":
        return RuleBasedIntelligenceProvider()
    if provider_name == "openai":
        return OpenAIProvider()
    raise ValueError(
        "INTELLIGENCE_PROVIDER must be either 'rule_based' or 'openai'."
    )
