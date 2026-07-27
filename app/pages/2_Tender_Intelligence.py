from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from database.session import SessionLocal, init_db
from services.documents import analyze_document, document_records, register_pdf
from services.intelligence import (
    analyze_tender_with_openai,
    backfill_intelligence,
    intelligence_records,
    safe_error_message,
)

st.set_page_config(
    page_title="Tender Intelligence · BGT",
    page_icon="🧠",
    layout="wide",
)
init_db()
with SessionLocal() as session:
    backfill_intelligence(session)
    records = intelligence_records(session)
    documents = document_records(session)

st.title("Tender Intelligence")
st.caption(
    "Offline decision support with optional, manual OpenAI analysis"
)

if message := st.session_state.pop("openai_analysis_message", None):
    kind, text = message
    getattr(st, kind)(text)

st.header("PDF technical specification analysis")
st.caption(
    "PDF text extraction is local and free. OpenAI is called only when you select "
    "a document's manual analysis action."
)
uploads = st.file_uploader(
    "Upload one or more tender PDF documents",
    type=["pdf"],
    accept_multiple_files=True,
    key="tender_pdf_uploads",
)
if uploads:
    upload_messages = []
    with SessionLocal() as session:
        for upload in uploads:
            document, cache_hit = register_pdf(session, upload.name, upload.getvalue())
            if not document.has_usable_text:
                detail = document.extraction_error or (
                    "No usable embedded text was found. OCR is required."
                )
                upload_messages.append(("warning", f"{upload.name}: {detail}"))
            elif cache_hit:
                upload_messages.append(
                    ("info", f"{upload.name}: file hash already cached.")
                )
            else:
                upload_messages.append(
                    (
                        "success",
                        f"{upload.name}: extracted {document.page_count} pages locally.",
                    )
                )
        documents = document_records(session)
    for kind, text in upload_messages:
        getattr(st, kind)(text)

requirement_labels = {
    "fabric_composition": "Fabric composition",
    "fiber_names": "Fiber names",
    "weave": "Weave",
    "gsm_weight": "GSM / weight",
    "width": "Width",
    "color_requirements": "Color requirements",
    "finishing_requirements": "Finishing requirements",
    "printing_requirements": "Printing requirements",
    "stretch_requirements": "Stretch requirements",
    "certifications": "Certifications",
    "testing_standards": "Testing standards",
    "sample_requirements": "Sample requirements",
    "quantities": "Quantities",
    "delivery_dates": "Delivery dates",
    "delivery_locations": "Delivery locations",
    "payment_terms": "Payment terms",
    "penalties": "Penalties",
    "warranty_obligations": "Warranty obligations",
    "required_documents": "Required documents",
    "submission_deadline": "Submission deadline",
}

if documents:
    for document in documents:
        analyzed = document["analysis"] is not None
        label = (
            f"{'✅' if analyzed else '📄'} {document['filename']} · "
            f"{document['page_count']} pages · {document['cache_status']}"
        )
        with st.expander(label):
            st.caption(
                f"SHA-256: {document['file_hash'][:16]}… · "
                f"Size: {document['file_size_bytes'] / 1024:.1f} KB"
            )
            if not document["has_usable_text"]:
                detail = document["extraction_error"] or "No usable text was extracted."
                st.warning(f"{detail} OCR is required before OpenAI analysis.")
                continue

            if analyzed:
                result = document["analysis"]
                summary_col, assessment_col = st.columns(2)
                with summary_col:
                    st.markdown("#### Executive summary")
                    st.write(result["executive_summary"])
                    st.markdown("#### Technical requirements summary")
                    st.write(result["technical_requirements_summary"])
                with assessment_col:
                    st.markdown("#### BGT suitability assessment")
                    st.write(result["bgt_suitability_assessment"])
                    st.success(
                        f"**{result['recommendation']}** — "
                        f"{result['recommendation_reason']}"
                    )

                st.markdown("#### Extracted requirements")
                for key, display_label in requirement_labels.items():
                    values = result["requirements"][key]
                    st.write(f"**{display_label}**")
                    if values:
                        for item in values:
                            pages = ", ".join(str(page) for page in item["source_pages"])
                            source = f" — page(s) {pages}" if pages else ""
                            st.write(f"• {item['value']}{source}")
                    else:
                        st.caption("Not stated in the extracted PDF text.")

                risk_col, missing_col = st.columns(2)
                with risk_col:
                    st.markdown("#### Commercial risks")
                    if result["commercial_risks"]:
                        for item in result["commercial_risks"]:
                            pages = ", ".join(
                                str(page) for page in item["source_pages"]
                            )
                            source = f" — page(s) {pages}" if pages else ""
                            st.write(f"⚠ {item['value']}{source}")
                    else:
                        st.caption("No explicit commercial risks extracted.")
                with missing_col:
                    st.markdown("#### Missing information")
                    for item in result["missing_information"]:
                        st.write(f"• {item}")

                st.markdown("#### Document analysis metadata")
                metadata = st.columns(7)
                metadata[0].metric("Provider", document["provider_name"])
                metadata[1].metric("Model", document["model"])
                metadata[2].metric(
                    "Latency", f"{document['response_time_seconds']:.2f}s"
                )
                metadata[3].metric(
                    "Tokens",
                    f"{document['total_tokens']:,}",
                    help=(
                        f"Input: {document['input_tokens']:,}; "
                        f"output: {document['output_tokens']:,}"
                    ),
                )
                metadata[4].metric(
                    "Estimated cost", f"${document['estimated_cost_usd']:.6f}"
                )
                metadata[5].metric(
                    "Fallback", "Yes" if document["fallback_used"] else "No"
                )
                metadata[6].metric("Cache", document["cache_status"])

            analyze_col, reanalyze_col = st.columns(2)
            with analyze_col:
                if st.button(
                    "Analyze document with OpenAI",
                    key=f"analyze_document_{document['id']}",
                    disabled=analyzed,
                    width="stretch",
                    help=(
                        "The cached analysis is displayed; no API call is needed."
                        if analyzed
                        else "Analyze only this document. This may incur API cost."
                    ),
                ):
                    try:
                        with st.spinner("Analyzing the selected PDF with OpenAI…"):
                            with SessionLocal() as session:
                                _, cache_hit = analyze_document(
                                    session, document["id"]
                                )
                        text = (
                            "Cached document analysis loaded; no API call was made."
                            if cache_hit
                            else "Document analysis completed successfully."
                        )
                        st.session_state["openai_analysis_message"] = ("success", text)
                    except Exception as exc:
                        st.session_state["openai_analysis_message"] = (
                            "error",
                            f"Document analysis failed: {safe_error_message(exc)}",
                        )
                    st.rerun()
            with reanalyze_col:
                if st.button(
                    "Re-analyze document",
                    key=f"reanalyze_document_{document['id']}",
                    disabled=not analyzed,
                    width="stretch",
                ):
                    st.session_state[f"confirm_document_{document['id']}"] = True

            if st.session_state.get(f"confirm_document_{document['id']}"):
                st.warning(
                    "Re-analysis replaces the cached result and may incur OpenAI API cost."
                )
                confirm_col, cancel_col = st.columns(2)
                with confirm_col:
                    if st.button(
                        "Confirm document re-analysis",
                        key=f"confirm_document_reanalysis_{document['id']}",
                        type="primary",
                        width="stretch",
                    ):
                        try:
                            with st.spinner("Re-analyzing the selected PDF…"):
                                with SessionLocal() as session:
                                    analyze_document(
                                        session, document["id"], force=True
                                    )
                            st.session_state["openai_analysis_message"] = (
                                "success",
                                "Document re-analysis completed successfully.",
                            )
                        except Exception as exc:
                            st.session_state["openai_analysis_message"] = (
                                "error",
                                f"Document re-analysis failed: "
                                f"{safe_error_message(exc)}",
                            )
                        st.session_state.pop(
                            f"confirm_document_{document['id']}", None
                        )
                        st.rerun()
                with cancel_col:
                    if st.button(
                        "Cancel",
                        key=f"cancel_document_reanalysis_{document['id']}",
                        width="stretch",
                    ):
                        st.session_state.pop(
                            f"confirm_document_{document['id']}", None
                        )
                        st.rerun()
else:
    st.info("Upload PDF tender specifications to extract their text locally.")

st.divider()

with st.sidebar:
    st.header("Intelligence filters")
    query = st.text_input("Search", placeholder="cotton, buyer, country…")
    recommendations = st.multiselect(
        "Recommendation",
        ["Bid", "Consider", "Ignore"],
        default=["Bid", "Consider"],
    )
    minimum_score = st.slider("Minimum suitability score", 0.0, 10.0, 0.0, 0.5)
    certification_only = st.checkbox("Has certification requirements")
    risk_only = st.checkbox("Has detected capability risks")

filtered = []
for record in records:
    searchable = " ".join([
        record["title"],
        record["buyer"],
        record["country"],
        record["summary"],
        " ".join(record["fabrics"]),
        " ".join(record["certifications"]),
    ])
    if query and query.casefold() not in searchable.casefold():
        continue
    if recommendations and record["recommendation"] not in recommendations:
        continue
    if record["score"] < minimum_score:
        continue
    if certification_only and not record["certifications"]:
        continue
    has_material_risk = any(
        risk != "No explicit high-risk terms detected." for risk in record["risks"]
    )
    if risk_only and not has_material_risk:
        continue
    filtered.append(record)

bid_count = sum(item["recommendation"] == "Bid" for item in filtered)
consider_count = sum(item["recommendation"] == "Consider" for item in filtered)
ignore_count = sum(item["recommendation"] == "Ignore" for item in filtered)
metric1, metric2, metric3, metric4 = st.columns(4)
metric1.metric("Analyzed tenders", len(filtered))
metric2.metric("Bid", bid_count)
metric3.metric("Consider", consider_count)
metric4.metric("Ignore", ignore_count)

if not filtered:
    st.info("No analyzed tenders match the current filters.")

badge = {"Bid": "🟢", "Consider": "🟠", "Ignore": "🔴"}
for record in filtered:
    heading = (
        f"{badge[record['recommendation']]} {record['recommendation']} · "
        f"{record['score']:.1f}/10 · {record['title']}"
    )
    with st.expander(heading, expanded=record["recommendation"] == "Bid"):
        top_left, top_right = st.columns([3, 1])
        with top_left:
            st.subheader("AI summary")
            st.write(record["summary"])
        with top_right:
            st.metric("Suitability", f"{record['score']:.1f}/10")
            st.metric("Opportunity", record["business_opportunity"])
            st.write(f"**Deadline:** {record['deadline']}")
            st.write(f"**Country:** {record['country']}")

        suitable_col, risk_col, missing_col = st.columns(3)
        with suitable_col:
            st.markdown("#### Why suitable")
            for reason in record["suitable_reasons"]:
                st.write(f"✓ {reason}")
        with risk_col:
            st.markdown("#### Risks")
            for risk in record["risks"]:
                st.write(f"⚠ {risk}")
        with missing_col:
            st.markdown("#### What is missing")
            for missing in record["missing_information"]:
                st.write(f"• {missing}")

        st.markdown("#### Textile intelligence")
        entity_cols = st.columns(4)
        entity_groups = [
            ("Detected fabrics", record["fabrics"]),
            ("Certifications", record["certifications"]),
            ("Missing certifications", record["missing_certifications"]),
            ("Military keywords", record["entities"].get("military_keywords", [])),
        ]
        for column, (label, values) in zip(entity_cols, entity_groups):
            with column:
                st.write(f"**{label}**")
                if values:
                    st.write(" · ".join(values))
                else:
                    st.caption("None detected")

        with st.popover("View all extracted entities"):
            for entity, values in record["entities"].items():
                st.write(f"**{entity.replace('_', ' ').title()}:** {', '.join(values) or 'None'}")

        st.success(
            f"**Recommendation: {record['recommendation']}** — "
            f"{record['recommendation_reason']}"
        )
        st.markdown("#### Analysis metadata")
        metadata = st.columns(6)
        metadata[0].metric("Provider", record["provider_name"])
        metadata[1].metric("Model", record["provider_version"])
        metadata[2].metric("Latency", f"{record['response_time_seconds']:.2f}s")
        metadata[3].metric(
            "Token usage",
            f"{record['total_tokens']:,}",
            help=(
                f"Input: {record['input_tokens']:,}; "
                f"output: {record['output_tokens']:,}"
            ),
        )
        metadata[4].metric(
            "Estimated cost",
            f"${record['estimated_cost_usd']:.6f}",
            help="Standard-tier text-token estimate; actual billing may vary.",
        )
        metadata[5].metric("Fallback used", "Yes" if record["fallback_used"] else "No")
        if record["fallback_used"]:
            st.warning(
                "OpenAI analysis was unavailable; this cached result was generated "
                f"with offline rules. Reason: {record['fallback_reason']}"
            )

        cached_openai = record["requested_provider"] == "openai"
        analyze_col, reanalyze_col = st.columns(2)
        with analyze_col:
            if st.button(
                "Analyze with OpenAI",
                key=f"analyze_openai_{record['id']}",
                disabled=cached_openai,
                help=(
                    "A cached OpenAI analysis is already displayed."
                    if cached_openai
                    else "Analyze only this tender. This may incur API cost."
                ),
                width="stretch",
            ):
                try:
                    with st.spinner("Analyzing the selected tender with OpenAI…"):
                        with SessionLocal() as session:
                            _, cache_hit = analyze_tender_with_openai(
                                session, record["id"]
                            )
                    text = (
                        "Cached OpenAI analysis loaded; no API call was made."
                        if cache_hit
                        else "OpenAI analysis completed successfully."
                    )
                    st.session_state["openai_analysis_message"] = ("success", text)
                except Exception as exc:
                    st.session_state["openai_analysis_message"] = (
                        "error",
                        f"OpenAI analysis failed: {safe_error_message(exc)}",
                    )
                st.rerun()

        with reanalyze_col:
            if st.button(
                "Re-analyze with OpenAI",
                key=f"reanalyze_openai_{record['id']}",
                disabled=not cached_openai,
                width="stretch",
            ):
                st.session_state[f"confirm_reanalyze_{record['id']}"] = True

        if st.session_state.get(f"confirm_reanalyze_{record['id']}"):
            st.warning(
                "Re-analysis ignores the cached result and may incur OpenAI API cost."
            )
            confirm_col, cancel_col = st.columns(2)
            with confirm_col:
                if st.button(
                    "Confirm re-analysis",
                    key=f"confirm_openai_{record['id']}",
                    type="primary",
                    width="stretch",
                ):
                    try:
                        with st.spinner("Re-analyzing the selected tender with OpenAI…"):
                            with SessionLocal() as session:
                                analyze_tender_with_openai(
                                    session, record["id"], force=True
                                )
                        st.session_state["openai_analysis_message"] = (
                            "success",
                            "OpenAI re-analysis completed successfully.",
                        )
                    except Exception as exc:
                        st.session_state["openai_analysis_message"] = (
                            "error",
                            f"OpenAI re-analysis failed: {safe_error_message(exc)}",
                        )
                    st.session_state.pop(f"confirm_reanalyze_{record['id']}", None)
                    st.rerun()
            with cancel_col:
                if st.button(
                    "Cancel",
                    key=f"cancel_openai_{record['id']}",
                    width="stretch",
                ):
                    st.session_state.pop(f"confirm_reanalyze_{record['id']}", None)
                    st.rerun()
        if record["source_url"]:
            st.link_button("Open tender source", record["source_url"])
        else:
            st.button(
                "No source available",
                key=f"no_source_intelligence_{record['id']}",
                disabled=True,
            )
