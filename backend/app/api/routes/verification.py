
from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import CurrentUser, get_current_user
from app.core.config import get_settings
from app.core.database import get_db

from app.models.entities import Agent, FraudAssessment, KYCDocument, VerificationCheck
from app.models.verification_case import VerificationCase

from app.schemas.verification_api import (
    AdminAgentIdentityReportResponse,
    AdminAgentListResponse,
    AdminAgentRecordResponse,
    AdminDocumentIdentityReportResponse,
    AdminDocumentResponse,
    AgentVerificationResponse,
    AdminDashboardSummaryResponse,
    ReviewQueueResponse,
    ReviewerAccessEntry,
    ReviewerAccessListResponse,
    ReviewerAccessUpdateRequest,
    ReviewerCaseDetail,
    ReviewerFraudAssessment,
    VerificationAnalysisResponse,
    VerificationCaseSummary,
    VerificationDecisionRequest,
    VerificationDecisionResponse,
)

from app.services.verification.reviewer_service import (
    record_verification_decision,
    ReviewerAuthorizationError,
    VerificationCaseNotFoundError,
    VerificationDecisionConflictError,
    VerificationDecisionValidationError,
    VerificationDecisionPersistenceError,
)
from app.core.reviewer_auth import (
    has_active_administrator_access,
    require_admin,
    require_reviewer,
)
from app.services.kyc_retrieval_service import (
    DocumentInfo,
    DocumentNotFoundError,
    DocumentRetrievalError,
    document_info_from_record,
    retrieve_private_document,
)
from app.services.storage_service import (
    StorageOperationError,
    SupabaseStorageService,
    get_storage_service,
)
from app.services.verification.document_integrity import (
    DocumentIntegrityError,
)
from app.services.verification.document_processor import (
    DocumentProcessingError,
)
from app.services.verification.identity_extractor import (
    IdentityExtractionError,
)
from app.services.verification.ocr_service import OCRProcessingError
from app.services.verification.persistence import (
    VerificationIntegrityError,
    VerificationPersistenceError,
)
from app.services.verification.submission_service import (
    ANALYZABLE_DOCUMENT_TYPES,
    VerificationDocumentNotFoundError,
    submit_document_for_verification,
)
from app.services.verification.workflow import run_document_verification
from app.services.verification.identity_matcher import AgentIdentityReference
from app.services.verification.admin_identity_report_service import (
    AdminIdentityReportError,
    build_document_identity_report,
    overall_report_status,
)
from app.services.verification.admin_service import (
    AgentCategoryValidationError,
    ReviewerAccessValidationError,
    ReviewerAccountNotFoundError,
    VerificationAdministrationError,
    get_administrator_agent,
    get_admin_dashboard_summary,
    list_administrator_agent_documents,
    list_agents_by_category,
    list_reviewer_access,
    update_reviewer_access,
)
from app.services.supabase_data_service import (
    SupabaseDataService,
    SupabaseDataServiceError,
)

router = APIRouter(
    prefix="/verification",
    tags=["Verification"],
)


def _administrator_data_api() -> SupabaseDataService | None:
    if not get_settings().USE_SUPABASE_DATA_API:
        return None
    try:
        return SupabaseDataService()
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc


def _require_administrator(
    *,
    user: CurrentUser,
    db: Session,
    data_api: SupabaseDataService | None,
) -> UUID:
    """Authorise an administrator without trusting browser-provided roles."""

    try:
        is_administrator = (
            data_api.has_active_administrator_access(user.id)
            if data_api
            else has_active_administrator_access(db, user.id)
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator permissions are temporarily unavailable.",
        ) from exc

    if not is_administrator:
        raise HTTPException(
            status_code=403,
            detail="Active administrator permission required.",
        )
    return user.id


# Authentication helpers

def _authenticated_user_id(user: Any) -> UUID:
    """
    Extract the authenticated Supabase user ID.

    The value must come from the trusted authentication
    dependency, not from a request body or query parameter.
    """

    if isinstance(user, UUID):
        return user

    if isinstance(user, dict):
        raw_id = user.get("id") or user.get("user_id")
    else:
        raw_id = getattr(user, "id", None)

        if raw_id is None:
            raw_id = getattr(user, "user_id", None)

    if raw_id is None:
        raise HTTPException(
            status_code=401,
            detail="Authenticated user ID is unavailable.",
        )

    try:
        return UUID(str(raw_id))
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(
            status_code=401,
            detail="Invalid authenticated user ID.",
        )


def _reviewer_case_detail(
    db: Session,
    case: VerificationCase,
) -> ReviewerCaseDetail:
    """Attach only stored, reviewer-safe fraud evidence to a case."""

    detail = ReviewerCaseDetail.model_validate(case)
    assessment = db.execute(
        select(FraudAssessment)
        .where(FraudAssessment.verification_case_id == case.id)
        .order_by(FraudAssessment.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if assessment is None:
        return detail

    return detail.model_copy(
        update={
            "fraud_assessment": ReviewerFraudAssessment(
                id=assessment.id,
                risk_score=float(assessment.risk_score),
                risk_level=assessment.risk_level,
                model_version=assessment.model_version,
                requires_review=assessment.requires_review,
                signals=assessment.signals,
                created_at=assessment.created_at,
            )
        }
    )


# Agent verification status


@router.post(
    "/documents/{document_id}/submit",
    response_model=VerificationAnalysisResponse,
)
async def submit_verification_document(
    document_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    storage: SupabaseStorageService = Depends(get_storage_service),
):
    """Submit one owned identity document for human-reviewed verification."""

    try:
        result = await submit_document_for_verification(
            user_id=user.id,
            document_id=document_id,
            storage=storage,
        )
    except (
        VerificationDocumentNotFoundError,
        DocumentNotFoundError,
    ) as exc:
        raise HTTPException(
            status_code=404,
            detail="KYC document not found.",
        ) from exc
    except DocumentRetrievalError as exc:
        raise HTTPException(
            status_code=503,
            detail="Document retrieval is temporarily unavailable.",
        ) from exc
    except (
        VerificationIntegrityError,
        DocumentIntegrityError,
        DocumentProcessingError,
        OCRProcessingError,
        IdentityExtractionError,
    ) as exc:
        raise HTTPException(
            status_code=422,
            detail=(
                "This document could not be analyzed. "
                "Please upload a clear supported identity document."
            ),
        ) from exc
    except VerificationPersistenceError as exc:
        raise HTTPException(
            status_code=500,
            detail="Verification results could not be saved.",
        ) from exc

    if result.status == "awaiting_review":
        message = (
            "Document analysis completed. Your case is awaiting "
            "a human review."
        )
    elif result.status == "analyzing":
        message = "Your document is already being analyzed."
    else:
        message = "Your existing verification case was reused."

    return VerificationAnalysisResponse(
        case_id=result.case_id,
        status=result.status,
        message=message,
    )

@router.get(
    "/me",
    response_model=AgentVerificationResponse,
)
def get_my_verification(
    db: Session = Depends(get_db),
    user: Any = Depends(get_current_user),
):
    user_id = _authenticated_user_id(user)

    agent = db.execute(
        select(Agent).where(
            Agent.user_id == user_id
        )
    ).scalar_one_or_none()

    if agent is None:
        raise HTTPException(
            status_code=404,
            detail="Agent profile not found.",
        )

    cases = db.execute(
        select(VerificationCase)
        .where(
            VerificationCase.agent_id == agent.id
        )
        .order_by(
            VerificationCase.created_at.desc()
        )
    ).scalars().all()

    return AgentVerificationResponse(
        cases=[
            VerificationCaseSummary.model_validate(case)
            for case in cases
        ]
    )


# ---------------------------------------------------------
# Reviewer queue
# ---------------------------------------------------------

@router.get(
    "/review-queue",
    response_model=ReviewQueueResponse,
)
def get_review_queue(
    db: Session = Depends(get_db),
    reviewer_id: UUID = Depends(require_reviewer),
):
    cases = db.execute(
        select(VerificationCase)
        .where(
            VerificationCase.status == "awaiting_review"
        )
        .order_by(
            VerificationCase.created_at.asc()
        )
    ).scalars().all()

    return ReviewQueueResponse(
        cases=[
            _reviewer_case_detail(db, case)
            for case in cases
        ]
    )


# ---------------------------------------------------------
# Reviewer case details
# ---------------------------------------------------------

@router.get(
    "/cases/{case_id}",
    response_model=ReviewerCaseDetail,
)
def get_verification_case(
    case_id: UUID,
    db: Session = Depends(get_db),
    reviewer_id: UUID = Depends(require_reviewer),
):
    case = db.execute(
        select(VerificationCase).where(
            VerificationCase.id == case_id
        )
    ).scalar_one_or_none()

    if case is None:
        raise HTTPException(
            status_code=404,
            detail="Verification case not found.",
        )

    return _reviewer_case_detail(db, case)


# ---------------------------------------------------------
# Reviewer decision
# ---------------------------------------------------------

@router.post(
    "/cases/{case_id}/decision",
    response_model=VerificationDecisionResponse,
)
def decide_verification_case(
    case_id: UUID,
    payload: VerificationDecisionRequest,
    db: Session = Depends(get_db),
    reviewer_id: UUID = Depends(require_reviewer),
):
    try:
        result = record_verification_decision(
            db=db,
            case_id=case_id,
            reviewer_user_id=reviewer_id,
            action=payload.action,
            reason=payload.reason,
            expected_version=payload.expected_version,
            reviewer_authorized=True,
        )

        return VerificationDecisionResponse(
            case_id=result.case_id,
            previous_status=result.previous_status,
            new_status=result.new_status,
            version=result.version,
            reviewed_at=result.reviewed_at,
        )

    except VerificationCaseNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Verification case not found.",
        )

    except ReviewerAuthorizationError:
        raise HTTPException(
            status_code=403,
            detail="Reviewer permission denied.",
        )

    except VerificationDecisionConflictError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        )

    except VerificationDecisionValidationError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        )

    except VerificationDecisionPersistenceError:
        raise HTTPException(
            status_code=500,
            detail="Could not save verification decision.",
        )


# ---------------------------------------------------------
# Administrator dashboard and staff access management
# ---------------------------------------------------------

@router.get(
    "/admin/summary",
    response_model=AdminDashboardSummaryResponse,
)
def get_administrator_summary(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    if data_api:
        try:
            summary = data_api.get_administrator_dashboard_summary()
        except SupabaseDataServiceError as exc:
            raise HTTPException(
                status_code=503,
                detail="Administrator data is temporarily unavailable.",
            ) from exc
    else:
        summary = get_admin_dashboard_summary(db)

    return AdminDashboardSummaryResponse(
        awaiting_review_cases=(
            summary["awaiting_review_cases"]
            if data_api
            else summary.awaiting_review_cases
        ),
        elevated_risk_cases=(
            summary["elevated_risk_cases"]
            if data_api
            else summary.elevated_risk_cases
        ),
        new_cases_last_24_hours=(
            summary["new_cases_last_24_hours"]
            if data_api
            else summary.new_cases_last_24_hours
        ),
        agents_under_review=(
            summary["agents_under_review"]
            if data_api
            else summary.agents_under_review
        ),
        active_reviewers=(
            summary["active_reviewers"]
            if data_api
            else summary.active_reviewers
        ),
        waiting_agents=(
            summary["waiting_agents"]
            if data_api
            else summary.waiting_agents
        ),
        approved_agents=(
            summary["approved_agents"]
            if data_api
            else summary.approved_agents
        ),
        rejected_agents=(
            summary["rejected_agents"]
            if data_api
            else summary.rejected_agents
        ),
        total_agents=(
            summary["total_agents"]
            if data_api
            else summary.total_agents
        ),
    )


@router.get(
    "/admin/agents/{category}",
    response_model=AdminAgentListResponse,
)
def get_administrator_agents_by_category(
    category: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return agent profile details for one protected admin category."""

    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        agents = (
            data_api.list_administrator_agents(category)
            if data_api
            else list_agents_by_category(db, category)
        )
    except (AgentCategoryValidationError, ValueError) as exc:
        raise HTTPException(status_code=404, detail="Agent category not found.") from exc
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    return AdminAgentListResponse(
        category=category,
        agents=[
            AdminAgentRecordResponse(
                id=agent["id"] if data_api else agent.id,
                user_id=agent["user_id"] if data_api else agent.user_id,
                first_name=(
                    agent["first_name"] if data_api else agent.first_name
                ),
                last_name=(agent["last_name"] if data_api else agent.last_name),
                phone_number=(
                    agent["phone_number"] if data_api else agent.phone_number
                ),
                date_of_birth=(
                    agent["date_of_birth"] if data_api else agent.date_of_birth
                ),
                primary_residence=(
                    agent["primary_residence"]
                    if data_api
                    else agent.primary_residence
                ),
                nationality=(
                    agent["nationality"] if data_api else agent.nationality
                ),
                avatar_variant=(
                    agent["avatar_variant"] if data_api else agent.avatar_variant
                ),
                status=(
                    agent["status"] if data_api else agent.status.value
                ),
                created_at=(
                    agent["created_at"] if data_api else agent.created_at
                ),
                updated_at=(
                    agent["updated_at"] if data_api else agent.updated_at
                ),
            )
            for agent in agents
        ],
    )


@router.get(
    "/admin/agent-profiles/{agent_id}",
    response_model=AdminAgentRecordResponse,
)
def get_administrator_agent_profile(
    agent_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return one profile to an active administrator only."""

    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        agent = (
            data_api.get_administrator_agent(agent_id)
            if data_api
            else get_administrator_agent(db, agent_id)
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    if agent is None:
        raise HTTPException(status_code=404, detail="Agent profile not found.")

    return AdminAgentRecordResponse(
        id=agent["id"] if data_api else agent.id,
        user_id=agent["user_id"] if data_api else agent.user_id,
        first_name=agent["first_name"] if data_api else agent.first_name,
        last_name=agent["last_name"] if data_api else agent.last_name,
        phone_number=(
            agent["phone_number"] if data_api else agent.phone_number
        ),
        date_of_birth=(
            agent["date_of_birth"] if data_api else agent.date_of_birth
        ),
        primary_residence=(
            agent["primary_residence"] if data_api else agent.primary_residence
        ),
        nationality=(agent["nationality"] if data_api else agent.nationality),
        avatar_variant=(
            agent["avatar_variant"] if data_api else agent.avatar_variant
        ),
        status=agent["status"] if data_api else agent.status.value,
        created_at=agent["created_at"] if data_api else agent.created_at,
        updated_at=agent["updated_at"] if data_api else agent.updated_at,
    )


def _admin_record_value(record: Any, field_name: str, *, data_api: bool) -> Any:
    """Read an administrator-owned record from either database adapter."""

    return record[field_name] if data_api else getattr(record, field_name)


@router.get(
    "/admin/agent-profiles/{agent_id}/identity-report",
    response_model=AdminAgentIdentityReportResponse,
)
async def get_administrator_agent_identity_report(
    agent_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: SupabaseStorageService = Depends(get_storage_service),
):
    """Compare private identity evidence with an agent's submitted details.

    The comparison runs on demand and returns only outcomes. Extracted OCR text
    and document identity values are neither returned nor persisted.
    """

    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        agent = (
            data_api.get_administrator_agent(agent_id)
            if data_api
            else get_administrator_agent(db, agent_id)
        )
        documents = (
            data_api.list_administrator_agent_documents(agent_id)
            if data_api
            else list_administrator_agent_documents(db, agent_id)
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    if agent is None:
        raise HTTPException(status_code=404, detail="Agent profile not found.")

    date_of_birth = _admin_record_value(
        agent,
        "date_of_birth",
        data_api=bool(data_api),
    )
    agent_reference = AgentIdentityReference(
        first_name=_admin_record_value(
            agent,
            "first_name",
            data_api=bool(data_api),
        ),
        last_name=_admin_record_value(
            agent,
            "last_name",
            data_api=bool(data_api),
        ),
        date_of_birth=(
            date_of_birth.isoformat()
            if hasattr(date_of_birth, "isoformat")
            else str(date_of_birth)
            if date_of_birth
            else None
        ),
    )
    avatar_variant = _admin_record_value(
        agent,
        "avatar_variant",
        data_api=bool(data_api),
    )
    if hasattr(avatar_variant, "value"):
        avatar_variant = avatar_variant.value

    reports = []
    for document in documents:
        document_id = UUID(
            str(
                _admin_record_value(
                    document,
                    "id",
                    data_api=bool(data_api),
                )
            )
        )
        document_type = _admin_record_value(
            document,
            "document_type",
            data_api=bool(data_api),
        )
        mime_type = _admin_record_value(
            document,
            "mime_type",
            data_api=bool(data_api),
        )
        checksum = _admin_record_value(
            document,
            "sha256_checksum",
            data_api=bool(data_api),
        )

        if document_type not in ANALYZABLE_DOCUMENT_TYPES:
            report = build_document_identity_report(
                document_id=document_id,
                document_type=document_type,
                mime_type=mime_type,
                sha256_checksum=checksum,
                content=b"",
                agent_reference=agent_reference,
                dashboard_avatar_variant=avatar_variant,
            )
        else:
            storage_path = _admin_record_value(
                document,
                "storage_path",
                data_api=bool(data_api),
            )
            storage_bucket = _admin_record_value(
                document,
                "storage_bucket",
                data_api=bool(data_api),
            )
            try:
                if storage_bucket != storage.bucket:
                    raise ValueError("Unexpected document storage bucket.")
                content = await storage.download(
                    storage_path,
                    bucket=storage_bucket,
                )
                report = await run_in_threadpool(
                    build_document_identity_report,
                    document_id=document_id,
                    document_type=document_type,
                    mime_type=mime_type,
                    sha256_checksum=checksum,
                    content=content,
                    agent_reference=agent_reference,
                    dashboard_avatar_variant=avatar_variant,
                )
            except (
                AdminIdentityReportError,
                StorageOperationError,
                ValueError,
            ):
                reports.append(
                    AdminDocumentIdentityReportResponse(
                        document_id=document_id,
                        document_type=document_type,
                        status="analysis_failed",
                        warnings=[
                            "This document could not be analysed at this time."
                        ],
                    )
                )
                continue

        reports.append(
            AdminDocumentIdentityReportResponse(
                document_id=report.document_id,
                document_type=report.document_type,
                status=report.status,
                comparisons=[
                    {
                        "field_name": comparison.field_name,
                        "status": comparison.status,
                        "message": comparison.message,
                    }
                    for comparison in report.comparisons
                ],
                warnings=list(report.warnings),
            )
        )

    return AdminAgentIdentityReportResponse(
        status=overall_report_status(reports),
        documents=reports,
    )


@router.get(
    "/admin/agent-profiles/{agent_id}/documents",
    response_model=list[AdminDocumentResponse],
)
def list_administrator_agent_documents(
    agent_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        documents = (
            data_api.list_administrator_agent_documents(agent_id)
            if data_api
            else db.scalars(
                select(KYCDocument)
                .where(KYCDocument.agent_id == agent_id)
                .order_by(KYCDocument.document_type, KYCDocument.id)
            ).all()
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    latest_checks = {}
    if not data_api:
        checks = db.scalars(
            select(VerificationCheck)
            .where(
                VerificationCheck.agent_id == agent_id,
                VerificationCheck.check_type == "document_analysis",
            )
            .order_by(
                VerificationCheck.created_at.desc(),
                VerificationCheck.id.desc(),
            )
        )
        for check in checks:
            latest_checks.setdefault(check.result_data.get("document_id"), check)

    result = []
    for document in documents:
        document_id = _admin_record_value(
            document,
            "id",
            data_api=bool(data_api),
        )
        check = latest_checks.get(str(document_id))
        matching = check.result_data.get("matching", {}) if check else {}
        result.append(
            AdminDocumentResponse(
                id=document_id,
                document_type=_admin_record_value(
                    document,
                    "document_type",
                    data_api=bool(data_api),
                ),
                original_filename=_admin_record_value(
                    document,
                    "original_filename",
                    data_api=bool(data_api),
                ),
                can_compare=(
                    _admin_record_value(
                        document,
                        "document_type",
                        data_api=bool(data_api),
                    )
                    in ANALYZABLE_DOCUMENT_TYPES
                ),
                matching=matching,
                checked_at=check.created_at if check and matching else None,
            )
        )
    return result


async def _administrator_document_content(
    agent_id: UUID,
    document_id: UUID,
    user: CurrentUser,
    db: Session,
    storage: SupabaseStorageService,
    *,
    for_comparison: bool = False,
):
    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        document = (
            data_api.get_administrator_agent_document(
                agent_id=agent_id,
                document_id=document_id,
            )
            if data_api
            else db.scalar(
                select(KYCDocument).where(
                    KYCDocument.id == document_id,
                    KYCDocument.agent_id == agent_id,
                )
            )
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    document_type = _admin_record_value(
        document,
        "document_type",
        data_api=bool(data_api),
    )
    if for_comparison and document_type not in ANALYZABLE_DOCUMENT_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported document type for comparison.")

    if data_api:
        info = DocumentInfo(
            id=UUID(str(document["id"])),
            agent_id=UUID(str(document["agent_id"])),
            document_type=document_type,
            original_filename=document["original_filename"] or "",
            mime_type=document["mime_type"] or "application/octet-stream",
            file_size_bytes=document["file_size_bytes"] or 0,
            status=document["status"],
            storage_path=document["storage_path"],
            storage_bucket=document["storage_bucket"],
            sha256_checksum=document["sha256_checksum"],
        )
        try:
            if info.storage_bucket != storage.bucket:
                raise ValueError("Unexpected document storage bucket.")
            return info, await storage.download(
                info.storage_path,
                bucket=info.storage_bucket,
            )
        except (StorageOperationError, ValueError) as exc:
            raise HTTPException(
                status_code=503,
                detail="Document is temporarily unavailable.",
            ) from exc

    info = document_info_from_record(document)
    try:
        content = await retrieve_private_document(
            user.id,
            info,
            storage,
            audit_action=(
                "kyc_document_accessed_for_comparison"
                if for_comparison
                else "kyc_document_downloaded"
            ),
        )
        return info, content
    except DocumentRetrievalError as exc:
        raise HTTPException(status_code=503, detail="Document is temporarily unavailable.") from exc


@router.get("/admin/agent-profiles/{agent_id}/documents/{document_id}/download")
async def download_administrator_agent_document(
    agent_id: UUID,
    document_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: SupabaseStorageService = Depends(get_storage_service),
):
    document, content = await _administrator_document_content(
        agent_id, document_id, user, db, storage
    )
    return Response(
        content=content,
        media_type=document.mime_type or "application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="kyc-document-{document.id}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/admin/agent-profiles/{agent_id}/documents/{document_id}/compare", status_code=204)
async def compare_administrator_agent_document(
    agent_id: UUID,
    document_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: SupabaseStorageService = Depends(get_storage_service),
):
    _, content = await _administrator_document_content(
        agent_id, document_id, user, db, storage, for_comparison=True
    )
    try:
        await run_in_threadpool(
            run_document_verification,
            db=db,
            agent_id=agent_id,
            document_id=document_id,
            document_bytes=content,
            actor_user_id=user.id,
        )
    except (
        DocumentIntegrityError, DocumentProcessingError, OCRProcessingError,
        IdentityExtractionError, VerificationIntegrityError,
    ) as exc:
        raise HTTPException(status_code=422, detail="Could not compare this document.") from exc
    except VerificationPersistenceError as exc:
        raise HTTPException(status_code=503, detail="Could not save the document comparison.") from exc


@router.get(
    "/admin/reviewers",
    response_model=ReviewerAccessListResponse,
)
def get_administrator_reviewers(
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    data_api = _administrator_data_api()
    _require_administrator(user=user, db=db, data_api=data_api)
    try:
        reviewers = (
            data_api.list_administrator_reviewers()
            if data_api
            else list_reviewer_access(db)
        )
    except SupabaseDataServiceError as exc:
        raise HTTPException(
            status_code=503,
            detail="Administrator data is temporarily unavailable.",
        ) from exc

    return ReviewerAccessListResponse(
        reviewers=[
            ReviewerAccessEntry(
                user_id=(
                    reviewer["user_id"] if data_api else reviewer.user_id
                ),
                is_active=(
                    reviewer["is_active"] if data_api else reviewer.is_active
                ),
                is_admin=(
                    reviewer["is_admin"] if data_api else reviewer.is_admin
                ),
                created_at=(
                    reviewer["created_at"] if data_api else reviewer.created_at
                ),
            )
            for reviewer in reviewers
        ]
    )


@router.put(
    "/admin/reviewers/{user_id}",
    response_model=ReviewerAccessEntry,
)
def put_administrator_reviewer(
    user_id: UUID,
    payload: ReviewerAccessUpdateRequest,
    db: Session = Depends(get_db),
    administrator_id: UUID = Depends(require_admin),
):
    try:
        reviewer = update_reviewer_access(
            db=db,
            administrator_user_id=administrator_id,
            target_user_id=user_id,
            is_active=payload.is_active,
            is_admin=payload.is_admin,
        )
        return ReviewerAccessEntry(
            user_id=reviewer.user_id,
            is_active=reviewer.is_active,
            is_admin=reviewer.is_admin,
            created_at=reviewer.created_at,
        )
    except ReviewerAccountNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReviewerAccessValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except VerificationAdministrationError as exc:
        raise HTTPException(
            status_code=500,
            detail="Reviewer access could not be updated.",
        ) from exc
