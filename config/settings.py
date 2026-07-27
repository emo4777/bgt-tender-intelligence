from __future__ import annotations

import os
from typing import Any


def get_setting(name: str, default: str | None = None) -> str | None:
    """Read environment first, then Streamlit secrets, without exposing values."""
    environment_value = os.getenv(name)
    if environment_value is not None:
        return environment_value

    try:
        import streamlit as st
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx(suppress_warning=True) is None:
            return default
        value: Any = st.secrets.get(name)
    except Exception:
        return default
    if value is None:
        return default
    return str(value)
