from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from io import BytesIO
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from intelligence.document_provider import DocumentOpenAIProvider
from models.document import TenderDocument, TenderDocumentAnalysis
from services.intelligence import estimated_cost_usd


@dataclass(frozen=True)
class PdfExtraction:
    page_count: int
    pages: list[dict[str, Any]]
    text: str
    has_usable_text: bool
    error: str = ""


def extract_pdf_text(data: bytes) -> PdfExtraction:
    """Extract page-labelled text locally without OCR or external calls."""
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            try:
                reader.decrypt("")
            except Exception:
                return PdfExtraction(0, [], "", False, "The PDF is encrypted.")
        pages: list[dict[str, Any]] = []
        for number, page in enumerate(reader.pages, start=1):
            text = re.sub(r"[ \t]+", " ", page.extract_text() or "")
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
            pages.append({"page_number": number, "text": text})
        combined = "\n\n".join(
            f"--- Page {page['page_number']} ---\n{page['text']}" for page in pages
        )
        usable_characters = sum(character.isalnum() for character in combined)
        return PdfExtraction(
            page_count=len(pages),
            pages=pages,
            text=combined,
            has_usable_text=usable_characters >= 20,
        )
    except Exception as exc:
        return PdfExtraction(0, [], "", False, f"PDF extraction failed: {exc}")


def register_pdf(
    session: Session,
    filename: str,
    data: bytes,
) -> tuple[TenderDocument, bool]:
    """Persist local extraction metadata, returning (document, cache_hit)."""
    file_hash = hashlib.sha256(data).hexdigest()
    cached = session.scalar(
        select(TenderDocument).where(TenderDocument.file_hash == file_hash)
    )
    if cached is not None:
        return cached, True

    extraction = extract_pdf_text(data)
    document = TenderDocument(
        file_hash=file_hash,
        filename=filename,
        file_size_bytes=len(data),
        page_count=extraction.page_count,
        extracted_text=extraction.text,
        pages_json=json.dumps(extraction.pages, ensure_ascii=False),
        has_usable_text=extraction.has_usable_text,
        extraction_error=extraction.error,
    )
    session.add(document)
    session.commit()
    return document, False


def analyze_document(
    session: Session,
    document_id: int,
    *,
    force: bool = False,
    provider: DocumentOpenAIProvider | None = None,
) -> tuple[TenderDocumentAnalysis, bool]:
    """Analyze one stored document only after an explicit caller action."""
    document = session.get(TenderDocument, document_id)
    if document is None:
        raise ValueError("The selected document no longer exists.")
    if not document.has_usable_text:
        raise ValueError(
            "No usable embedded text was found. OCR is required before analysis."
        )
    if document.analysis is not None and not force:
        return document.analysis, True

    result = (provider or DocumentOpenAIProvider()).analyze(
        document.filename,
        json.loads(document.pages_json),
    )
    analysis = document.analysis
    if analysis is None:
        analysis = TenderDocumentAnalysis(document=document, result_json="")
    analysis.result_json = result.analysis.model_dump_json()
    analysis.provider_name = result.provider_name
    analysis.model = result.model
    analysis.response_time_seconds = result.response_time_seconds
    analysis.input_tokens = result.input_tokens
    analysis.output_tokens = result.output_tokens
    analysis.total_tokens = result.total_tokens
    analysis.fallback_used = result.fallback_used
    analysis.fallback_reason = result.fallback_reason
    session.add(analysis)
    session.commit()
    return analysis, False


def document_records(session: Session) -> list[dict[str, Any]]:
    documents = session.scalars(
        select(TenderDocument).order_by(TenderDocument.uploaded_at.desc())
    ).all()
    records: list[dict[str, Any]] = []
    for document in documents:
        analysis = document.analysis
        records.append({
            "id": document.id,
            "filename": document.filename,
            "file_hash": document.file_hash,
            "file_size_bytes": document.file_size_bytes,
            "page_count": document.page_count,
            "has_usable_text": document.has_usable_text,
            "extraction_error": document.extraction_error,
            "uploaded_at": document.uploaded_at,
            "analysis": json.loads(analysis.result_json) if analysis else None,
            "provider_name": analysis.provider_name if analysis else None,
            "model": analysis.model if analysis else None,
            "response_time_seconds": (
                analysis.response_time_seconds if analysis else 0.0
            ),
            "input_tokens": analysis.input_tokens if analysis else 0,
            "output_tokens": analysis.output_tokens if analysis else 0,
            "total_tokens": analysis.total_tokens if analysis else 0,
            "estimated_cost_usd": (
                estimated_cost_usd(
                    analysis.model, analysis.input_tokens, analysis.output_tokens
                )
                if analysis
                else 0.0
            ),
            "fallback_used": analysis.fallback_used if analysis else False,
            "fallback_reason": analysis.fallback_reason if analysis else "",
            "cache_status": "Cached analysis" if analysis else "Not analyzed",
        })
    return records
