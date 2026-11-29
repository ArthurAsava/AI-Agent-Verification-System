"""Build privacy-preserving identity comparison reports for administrators."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.services.verification.document_integrity import (
    DocumentIntegrityError,
    verify_document_integrity,
)
from app.services.verification.document_processor import (
    DocumentProcessingError,
)
from app.services.verification.identity_extractor import (
    IdentityExtractionError,
)
from app.services.verification.identity_matcher import (
    AgentIdentityReference,
    MatchStatus,
)
from app.services.verification.ocr_service import OCRProcessingError
from app.services.verification.pipeline import analyze_kyc_document


ANALYZABLE_DOCUMENT_TYPES = frozenset({"national_id_front", "passport"})

ComparisonStatus = Literal["match", "mismatch", "unavailable"]
DocumentReportStatus = Literal[
    "match",
    "mismatch",
    "incomplete",
    "not_applicable",
    "analysis_failed",
]


class AdminIdentityReportError(RuntimeError):
    """The private document could not be analysed for the admin report."""


@dataclass(frozen=True)
class IdentityFieldComparison:
    """A field-level result without either the submitted or extracted value."""

    field_name: Literal["full_name", "date_of_birth", "sex"]
    status: ComparisonStatus
    message: str


@dataclass(frozen=True)
class DocumentIdentityReport:
    document_id: UUID
    document_type: str
    status: DocumentReportStatus
    comparisons: tuple[IdentityFieldComparison, ...]
    warnings: tuple[str, ...] = ()


def _comparison_from_match(
    *,
    field_name: Literal["full_name", "date_of_birth"],
    status: MatchStatus,
) -> IdentityFieldComparison:
    labels = {
        "full_name": "Name",
        "date_of_birth": "Date of birth",
    }
    label = labels[field_name]

    if status == MatchStatus.MATCH:
        return IdentityFieldComparison(
            field_name=field_name,
            status="match",
            message=f"{label} matches the dashboard details.",
        )

    if status == MatchStatus.MISMATCH:
        return IdentityFieldComparison(
            field_name=field_name,
            status="mismatch",
            message=f"{label} does not match the dashboard details.",
        )

    return IdentityFieldComparison(
        field_name=field_name,
        status="unavailable",
        message=f"{label} could not be compared from this document.",
    )


def _compare_sex(
    *,
    dashboard_variant: str | None,
    document_sex: str | None,
) -> IdentityFieldComparison:
    if not dashboard_variant or not document_sex:
        return IdentityFieldComparison(
            field_name="sex",
            status="unavailable",
            message="Sex could not be compared from this document.",
        )

    if dashboard_variant.strip().casefold() == document_sex.strip().casefold():
        return IdentityFieldComparison(
            field_name="sex",
            status="match",
            message="Sex matches the dashboard details.",
        )

    return IdentityFieldComparison(
        field_name="sex",
        status="mismatch",
        message="Sex does not match the dashboard details.",
    )


def _report_status(
    comparisons: tuple[IdentityFieldComparison, ...],
) -> DocumentReportStatus:
    statuses = {comparison.status for comparison in comparisons}

    if "mismatch" in statuses:
        return "mismatch"
    if statuses == {"match"}:
        return "match"
    return "incomplete"


def build_document_identity_report(
    *,
    document_id: UUID,
    document_type: str,
    mime_type: str | None,
    sha256_checksum: str | None,
    content: bytes,
    agent_reference: AgentIdentityReference,
    dashboard_avatar_variant: str | None,
) -> DocumentIdentityReport:
    """Compare one private identity document without exposing its OCR values.

    Only documents that carry structured identity fields are analysed. Supporting
    documents are reported as not applicable instead of being treated as a
    mismatch. The returned report contains statuses and generic explanations;
    document OCR text, document numbers, names, and dates are never returned
    or persisted.
    """

    if document_type not in ANALYZABLE_DOCUMENT_TYPES:
        return DocumentIdentityReport(
            document_id=document_id,
            document_type=document_type,
            status="not_applicable",
            comparisons=(),
            warnings=(
                "This supporting document is not used for identity-field comparison.",
            ),
        )

    if not mime_type or not sha256_checksum:
        raise AdminIdentityReportError(
            "Document integrity metadata is unavailable."
        )

    try:
        verify_document_integrity(
            content=content,
            expected_checksum=sha256_checksum,
        )
        result = analyze_kyc_document(
            document_id=document_id,
            document_type=document_type,
            content=content,
            mime_type=mime_type,
            agent_reference=agent_reference,
        )
    except (
        DocumentIntegrityError,
        DocumentProcessingError,
        IdentityExtractionError,
        OCRProcessingError,
    ) as exc:
        raise AdminIdentityReportError(
            "Document analysis could not be completed."
        ) from exc

    match_statuses = {
        field.field_name: field.status for field in result.field_matches
    }
    comparisons = (
        _comparison_from_match(
            field_name="full_name",
            status=match_statuses.get("full_name", MatchStatus.UNKNOWN),
        ),
        _comparison_from_match(
            field_name="date_of_birth",
            status=match_statuses.get("date_of_birth", MatchStatus.UNKNOWN),
        ),
        _compare_sex(
            dashboard_variant=dashboard_avatar_variant,
            document_sex=result.document_sex,
        ),
    )
    warnings: list[str] = []
    if result.quality_status != "pass":
        warnings.append("Document quality requires manual review.")
    if result.analysis.warnings:
        warnings.append(
            "One or more identity fields could not be reliably compared."
        )

    return DocumentIdentityReport(
        document_id=document_id,
        document_type=document_type,
        status=_report_status(comparisons),
        comparisons=comparisons,
        warnings=tuple(warnings),
    )


def overall_report_status(
    reports: list[DocumentIdentityReport],
) -> Literal["match", "mismatch", "needs_review", "unavailable"]:
    """Build a conservative aggregate result for all submitted documents."""

    comparable = [
        report
        for report in reports
        if report.status != "not_applicable"
    ]

    if not comparable:
        return "unavailable"
    if any(report.status == "mismatch" for report in comparable):
        return "mismatch"
    if all(report.status == "match" for report in comparable):
        return "match"
    return "needs_review"
