import hashlib
import json
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.services.verification.admin_identity_report_service import (
    build_document_identity_report,
    overall_report_status,
)
from app.services.verification.contracts import (
    DocumentAnalysisResult,
    VerificationOutcome,
)
from app.services.verification.identity_matcher import (
    AgentIdentityReference,
    FieldMatchResult,
    MatchStatus,
)


def _reference():
    return AgentIdentityReference(
        first_name="John",
        last_name="Mwangi",
        date_of_birth="2000-06-15",
    )


def _pipeline_result(*, name, dob, sex="MALE", warnings=None):
    return SimpleNamespace(
        field_matches=(
            FieldMatchResult(
                field_name="full_name",
                status=name,
                reason="Synthetic result.",
            ),
            FieldMatchResult(
                field_name="date_of_birth",
                status=dob,
                reason="Synthetic result.",
            ),
        ),
        document_sex=sex,
        quality_status="pass",
        analysis=DocumentAnalysisResult(
            document_id=uuid4(),
            document_type="national_id_front",
            outcome=VerificationOutcome.PASS,
            warnings=warnings or [],
            analyzer_version="synthetic-v1",
        ),
    )


def _report(*, pipeline_result, avatar_variant="male"):
    content = b"synthetic private identity document"
    with patch(
        "app.services.verification.admin_identity_report_service."
        "analyze_kyc_document",
        return_value=pipeline_result,
    ):
        return build_document_identity_report(
            document_id=uuid4(),
            document_type="national_id_front",
            mime_type="image/png",
            sha256_checksum=hashlib.sha256(content).hexdigest(),
            content=content,
            agent_reference=_reference(),
            dashboard_avatar_variant=avatar_variant,
        )


def test_identity_report_marks_all_comparable_fields_as_matching():
    report = _report(
        pipeline_result=_pipeline_result(
            name=MatchStatus.MATCH,
            dob=MatchStatus.MATCH,
        )
    )

    assert report.status == "match"
    assert [comparison.status for comparison in report.comparisons] == [
        "match",
        "match",
        "match",
    ]
    assert overall_report_status([report]) == "match"


def test_identity_report_flags_a_dashboard_document_mismatch():
    report = _report(
        pipeline_result=_pipeline_result(
            name=MatchStatus.MISMATCH,
            dob=MatchStatus.MATCH,
            sex="FEMALE",
        )
    )

    assert report.status == "mismatch"
    assert overall_report_status([report]) == "mismatch"
    assert {comparison.field_name for comparison in report.comparisons} == {
        "full_name",
        "date_of_birth",
        "sex",
    }


def test_supporting_document_is_not_treated_as_identity_mismatch():
    report = build_document_identity_report(
        document_id=uuid4(),
        document_type="proof_of_address",
        mime_type="application/pdf",
        sha256_checksum="not-used",
        content=b"not-used",
        agent_reference=_reference(),
        dashboard_avatar_variant="male",
    )

    assert report.status == "not_applicable"
    assert overall_report_status([report]) == "unavailable"


def test_report_never_returns_extracted_or_dashboard_identity_values():
    report = _report(
        pipeline_result=_pipeline_result(
            name=MatchStatus.UNKNOWN,
            dob=MatchStatus.UNKNOWN,
            warnings=["Synthetic OCR warning for JOHN MWANGI on 2000-06-15."],
        )
    )
    serialized = json.dumps(
        {
            "status": report.status,
            "comparisons": [comparison.__dict__ for comparison in report.comparisons],
            "warnings": report.warnings,
        }
    )

    assert report.status == "incomplete"
    assert "JOHN MWANGI" not in serialized
    assert "2000-06-15" not in serialized
