from __future__ import annotations

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from intelligence.document_provider import (
    DocumentAnalysisResult,
    DocumentAnalysisSchema,
)
from intelligence.openai_provider import validate_strict_json_schema
from models.document import TenderDocument, TenderDocumentAnalysis
from models.tender import Base
from services.documents import analyze_document, extract_pdf_text, register_pdf


def text_pdf(text: str) -> bytes:
    """Build a minimal one-page PDF with extractable Helvetica text."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{number} 0 obj\n".encode())
        pdf.extend(obj)
        pdf.extend(b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        (
            f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n"
        ).encode()
    )
    return bytes(pdf)


def sqlite_session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return Session(engine)


VALID_DOCUMENT_ANALYSIS = {
    "executive_summary": "Cotton poplin supply with a fixed delivery date.",
    "technical_requirements_summary": "100% cotton poplin, 120 gsm.",
    "commercial_risks": [
        {"value": "Late delivery penalty applies.", "source_pages": [1]}
    ],
    "missing_information": ["Payment terms are not stated."],
    "bgt_suitability_assessment": "Strong match for BGT cotton poplin sourcing.",
    "recommendation": "Bid",
    "recommendation_reason": "Strong technical fit.",
    "requirements": {
        "fabric_composition": [{"value": "100% cotton", "source_pages": [1]}],
        "fiber_names": [{"value": "cotton", "source_pages": [1]}],
        "weave": [{"value": "poplin", "source_pages": [1]}],
        "gsm_weight": [{"value": "120 gsm", "source_pages": [1]}],
        "width": [],
        "color_requirements": [],
        "finishing_requirements": [],
        "printing_requirements": [],
        "stretch_requirements": [],
        "certifications": [],
        "testing_standards": [],
        "sample_requirements": [],
        "quantities": [],
        "delivery_dates": [],
        "delivery_locations": [],
        "payment_terms": [],
        "penalties": [
            {"value": "Late delivery penalty applies.", "source_pages": [1]}
        ],
        "warranty_obligations": [],
        "required_documents": [],
        "submission_deadline": [],
    },
}


class CountingDocumentProvider:
    name = "openai"
    version = "gpt-test"

    def __init__(self):
        self.calls = []

    def analyze(self, filename, pages):
        self.calls.append((filename, pages))
        return DocumentAnalysisResult(
            analysis=DocumentAnalysisSchema.model_validate(VALID_DOCUMENT_ANALYSIS),
            provider_name=self.name,
            model=self.version,
            response_time_seconds=0.2,
            input_tokens=100,
            output_tokens=50,
            total_tokens=150,
        )


def test_extract_pdf_text_locally_with_page_number():
    extraction = extract_pdf_text(
        text_pdf("100% cotton poplin fabric, 120 gsm, width 150 cm.")
    )

    assert extraction.has_usable_text is True
    assert extraction.page_count == 1
    assert extraction.pages[0]["page_number"] == 1
    assert "cotton poplin" in extraction.pages[0]["text"]
    assert "--- Page 1 ---" in extraction.text


def test_empty_pdf_requires_ocr():
    extraction = extract_pdf_text(text_pdf(""))

    assert extraction.has_usable_text is False
    assert extraction.page_count == 1


def test_file_hash_cache_avoids_duplicate_document_and_analysis_calls():
    provider = CountingDocumentProvider()
    data = text_pdf("100% cotton poplin fabric, 120 gsm.")
    with sqlite_session() as session:
        first, first_hit = register_pdf(session, "first.pdf", data)
        second, second_hit = register_pdf(session, "renamed.pdf", data)
        analysis, analysis_hit = analyze_document(
            session, first.id, provider=provider
        )
        cached_analysis, cached_hit = analyze_document(
            session, second.id, provider=provider
        )

        assert first_hit is False
        assert second_hit is True
        assert first.id == second.id
        assert analysis_hit is False
        assert cached_hit is True
        assert analysis.id == cached_analysis.id
        assert len(provider.calls) == 1
        assert len(session.scalars(select(TenderDocument)).all()) == 1
        assert len(session.scalars(select(TenderDocumentAnalysis)).all()) == 1


def test_upload_registration_never_triggers_paid_provider():
    provider = CountingDocumentProvider()
    with sqlite_session() as session:
        document, _ = register_pdf(
            session,
            "manual-only.pdf",
            text_pdf("Cotton tender technical specification."),
        )

        assert provider.calls == []
        assert document.analysis is None

        analyze_document(session, document.id, provider=provider)
        assert len(provider.calls) == 1


def test_document_schema_is_accepted_by_strict_structured_outputs():
    schema = DocumentAnalysisSchema.model_json_schema()

    validate_strict_json_schema(schema)

    def check(node):
        if isinstance(node, dict):
            if node.get("type") == "object" or "properties" in node:
                assert node["additionalProperties"] is False
                assert set(node["required"]) == set(node["properties"])
            for value in node.values():
                check(value)
        elif isinstance(node, list):
            for value in node:
                check(value)

    check(schema)


def test_ocr_document_cannot_be_analyzed():
    provider = CountingDocumentProvider()
    with sqlite_session() as session:
        document, _ = register_pdf(session, "scan.pdf", text_pdf(""))

        with pytest.raises(ValueError, match="OCR is required"):
            analyze_document(session, document.id, provider=provider)
        assert provider.calls == []
