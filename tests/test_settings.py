from __future__ import annotations

import streamlit as st

from config.settings import get_setting


def test_environment_setting_takes_precedence(monkeypatch):
    monkeypatch.setenv("TEST_DEPLOYMENT_SETTING", "from-environment")
    monkeypatch.setattr(st, "secrets", {"TEST_DEPLOYMENT_SETTING": "from-streamlit"})

    assert get_setting("TEST_DEPLOYMENT_SETTING") == "from-environment"


def test_streamlit_secret_is_used_inside_streamlit_context(monkeypatch):
    monkeypatch.delenv("TEST_DEPLOYMENT_SETTING", raising=False)
    monkeypatch.setattr(st, "secrets", {"TEST_DEPLOYMENT_SETTING": "from-streamlit"})
    monkeypatch.setattr(
        "streamlit.runtime.scriptrunner.get_script_run_ctx",
        lambda suppress_warning=True: object(),
    )

    assert get_setting("TEST_DEPLOYMENT_SETTING") == "from-streamlit"


def test_missing_setting_returns_default_outside_streamlit(monkeypatch):
    monkeypatch.delenv("TEST_DEPLOYMENT_SETTING", raising=False)
    monkeypatch.setattr(
        "streamlit.runtime.scriptrunner.get_script_run_ctx",
        lambda suppress_warning=True: None,
    )

    assert get_setting("TEST_DEPLOYMENT_SETTING", "safe-default") == "safe-default"
