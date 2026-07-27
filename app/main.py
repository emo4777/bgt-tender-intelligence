from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.session import SessionLocal, init_db
from services.importer import import_tenders_csv
from services.intelligence import backfill_intelligence
from services.ted import TedApiError, TedService
from services.tenders import tenders_dataframe

st.set_page_config(page_title="BGT Tender Intelligence", page_icon="🧵", layout="wide")
init_db()


def load_data() -> pd.DataFrame:
    with SessionLocal() as session:
        return tenders_dataframe(session)


def import_sample_if_empty() -> None:
    with SessionLocal() as session:
        if tenders_dataframe(session).empty:
            import_tenders_csv(PROJECT_ROOT / "data" / "sample_tenders.csv", session)


import_sample_if_empty()
with SessionLocal() as session:
    backfill_intelligence(session)

st.title("BGT Tender Intelligence")
st.caption("Public tender discovery and explainable fit scoring for BGT's textile capabilities")

with st.sidebar:
    st.header("TED synchronization")
    default_end = date.today()
    default_start = default_end - timedelta(days=7)
    publication_range = st.date_input(
        "Publication date range",
        value=(default_start, default_end),
        max_value=default_end,
    )
    active_ted_only = st.checkbox("Fetch active notices only", value=True)
    if st.button("Sync TED", type="primary", width="stretch"):
        if not isinstance(publication_range, tuple) or len(publication_range) != 2:
            st.warning("Select both a start and end publication date.")
        else:
            try:
                with st.spinner("Fetching notices from official TED API…"):
                    with SessionLocal() as session:
                        sync_result = TedService().sync(
                            session,
                            publication_range[0],
                            publication_range[1],
                            active_only=active_ted_only,
                        )
                st.success(
                    f"TED sync complete in {sync_result.duration_seconds:.2f}s — "
                    f"{sync_result.imported} new, {sync_result.skipped} duplicates skipped."
                )
                st.caption(f"Fetched {sync_result.fetched} matching notices from TED.")
                if sync_result.errors:
                    with st.expander(f"{len(sync_result.errors)} notices could not be imported"):
                        st.write("\n".join(sync_result.errors))
            except (TedApiError, ValueError) as exc:
                st.error(str(exc))
            except Exception:
                st.error(
                    "TED synchronization could not be completed. "
                    "Please try again later or use CSV import."
                )

    st.divider()
    st.header("CSV fallback")
    upload = st.file_uploader("Import tenders from CSV", type=["csv"])
    if upload is not None and st.button("Import CSV", width="stretch"):
        try:
            with SessionLocal() as session:
                result = import_tenders_csv(upload, session)
            st.success(f"Imported {result.imported}; skipped {result.skipped} duplicates.")
            if result.errors:
                st.warning("\n".join(result.errors))
            st.rerun()
        except Exception as exc:
            st.error(f"Import failed: {exc}")

    st.divider()
    st.header("Filters")
    data = load_data()
    search = st.text_input("Keyword search", placeholder="cotton poplin, buyer…")
    minimum_score = st.slider("Minimum score", 0.0, 10.0, 0.0, 0.5)
    countries = sorted(data["country"].dropna().unique()) if not data.empty else []
    selected_countries = st.multiselect("Country", countries)
    cpv_options = sorted(data["cpv_code"].dropna().unique()) if not data.empty else []
    selected_cpvs = st.multiselect("CPV code", cpv_options)
    deadline_only = st.checkbox("Open deadlines only", value=True)
    sort_label = st.selectbox(
        "Sort by",
        ["Score (high to low)", "Deadline (soonest)", "Value (high to low)", "Newest publication"],
    )

filtered = data.copy()
if search and not filtered.empty:
    searchable = filtered[["title", "buyer", "description", "cpv_code"]].fillna("").agg(" ".join, axis=1)
    filtered = filtered[searchable.str.contains(search, case=False, regex=False)]
if selected_countries:
    filtered = filtered[filtered["country"].isin(selected_countries)]
if selected_cpvs:
    filtered = filtered[filtered["cpv_code"].isin(selected_cpvs)]
filtered = filtered[filtered["score"] >= minimum_score]
if deadline_only and not filtered.empty:
    filtered = filtered[pd.to_datetime(filtered["deadline"]).dt.date >= date.today()]

sort_config = {
    "Score (high to low)": ("score", False),
    "Deadline (soonest)": ("deadline", True),
    "Value (high to low)": ("estimated_value", False),
    "Newest publication": ("publication_date", False),
}
sort_column, ascending = sort_config[sort_label]
filtered = filtered.sort_values(sort_column, ascending=ascending, na_position="last")

metric1, metric2, metric3, metric4 = st.columns(4)
metric1.metric("Tenders", len(filtered))
metric2.metric("High-fit (≥8)", int((filtered["score"] >= 8).sum()) if not filtered.empty else 0)
metric3.metric("Countries", filtered["country"].nunique() if not filtered.empty else 0)
metric4.metric("Average score", f"{filtered['score'].mean():.1f}" if not filtered.empty else "—")

country_tab, deadline_tab, top_tab, all_tab = st.tabs(
    ["Country distribution", "Deadlines", "Top scored", "All tenders"]
)

with country_tab:
    if filtered.empty:
        st.info("No tenders match the current filters.")
    else:
        counts = filtered["country"].value_counts().rename_axis("country").reset_index(name="tenders")
        st.plotly_chart(
            px.bar(counts, x="country", y="tenders", color="tenders", title="Tenders by country"),
            width="stretch",
        )

with deadline_tab:
    if filtered.empty:
        st.info("No deadlines to display.")
    else:
        timeline = filtered.copy()
        timeline["deadline"] = pd.to_datetime(timeline["deadline"])
        st.plotly_chart(
            px.scatter(
                timeline, x="deadline", y="score", color="country", size="estimated_value",
                hover_name="title", title="Tender deadlines and fit scores",
            ),
            width="stretch",
        )

with top_tab:
    top = filtered.nlargest(10, "score") if not filtered.empty else filtered
    for _, tender in top.iterrows():
        with st.expander(
            f"{tender['score']:.1f}/10 · {tender['title']}",
            expanded=tender["score"] >= 9,
        ):
            st.write(
                f"**Buyer:** {tender['buyer']} · "
                f"**Country:** {tender['country']} · "
                f"**Deadline:** {tender['deadline']}"
            )
            st.write(tender["description"])
            st.info(tender["score_explanation"])
            source_url = tender.get("official_source_url")
            if (
                isinstance(source_url, str)
                and source_url.startswith(("https://", "http://"))
            ):
                st.link_button("Open source", source_url)
            else:
                st.button(
                    "No source available",
                    key=f"no_source_top_{tender['id']}",
                    disabled=True,
                )

with all_tab:
    if filtered.empty:
        st.info("No tenders match the current filters.")
    else:
        st.dataframe(
            filtered[[
                "score", "title", "buyer", "country", "deadline", "estimated_value",
                "currency", "cpv_code", "score_explanation", "official_source_url",
            ]],
            hide_index=True,
            width="stretch",
            column_config={
                "score": st.column_config.ProgressColumn("Fit score", min_value=0, max_value=10),
                "official_source_url": st.column_config.LinkColumn("Official source"),
                "estimated_value": st.column_config.NumberColumn("Estimated value", format="%.0f"),
            },
        )
