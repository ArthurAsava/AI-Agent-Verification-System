"""Small server-only adapter for Supabase's HTTPS Data API.

This is used only when a local development network cannot open a PostgreSQL
socket to Supabase.  It deliberately uses the server-side secret key and must
never be called from browser code.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app.core.config import get_settings
from app.models.entities import AgentStatus
from app.schemas.agent import AgentCreate, AgentResponse, AgentUpdate


class SupabaseDataServiceError(RuntimeError):
    """The server could not complete a privileged Data API operation."""


class SupabaseDataService:
    def __init__(self) -> None:
        settings = get_settings()
        if not settings.SUPABASE_URL or not settings.SUPABASE_SECRET_KEY:
            raise SupabaseDataServiceError(
                "Supabase Data API is not configured."
            )

        self.base_url = settings.SUPABASE_URL.rstrip("/") + "/rest/v1"
        self.headers = {
            "apikey": settings.SUPABASE_SECRET_KEY,
            "Authorization": f"Bearer {settings.SUPABASE_SECRET_KEY}",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        json: dict[str, Any] | None = None,
        prefer_representation: bool = False,
    ) -> list[dict[str, Any]]:
        headers = dict(self.headers)
        if prefer_representation:
            headers["Prefer"] = "return=representation"

        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.request(
                    method,
                    f"{self.base_url}/{path.lstrip('/')}",
                    headers=headers,
                    params=params,
                    json=json,
                )
        except httpx.RequestError as exc:
            raise SupabaseDataServiceError(
                "The Supabase Data API could not be reached."
            ) from exc

        if not response.is_success:
            raise SupabaseDataServiceError(
                "The Supabase Data API could not complete the request."
            )

        try:
            body = response.json()
        except ValueError as exc:
            raise SupabaseDataServiceError(
                "The Supabase Data API returned an invalid response."
            ) from exc

        if not isinstance(body, list):
            raise SupabaseDataServiceError(
                "The Supabase Data API returned an unexpected response."
            )
        return body

    def get_agent_by_user_id(
        self,
        user_id: uuid.UUID,
    ) -> AgentResponse | None:
        rows = self._request(
            "GET",
            "agents",
            params={
                "select": "*",
                "user_id": f"eq.{user_id}",
                "limit": "1",
            },
        )
        return AgentResponse.model_validate(rows[0]) if rows else None

    def has_active_administrator_access(self, user_id: uuid.UUID) -> bool:
        rows = self._request(
            "GET",
            "verification_reviewers",
            params={
                "select": "user_id",
                "user_id": f"eq.{user_id}",
                "is_active": "is.true",
                "is_admin": "is.true",
                "limit": "1",
            },
        )
        return bool(rows)

    def get_administrator_dashboard_summary(self) -> dict[str, int]:
        """Return only the aggregate counts required by the admin overview."""

        agents = self._request(
            "GET",
            "agents",
            params={"select": "status"},
        )
        cases = self._request(
            "GET",
            "verification_cases",
            params={"select": "status,risk_level,created_at"},
        )
        reviewers = self._request(
            "GET",
            "verification_reviewers",
            params={"select": "is_active"},
        )
        cutoff = datetime.now(timezone.utc) - timedelta(hours=24)

        def is_recent(row: dict[str, Any]) -> bool:
            value = row.get("created_at")
            if not isinstance(value, str):
                return False
            try:
                parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            except ValueError:
                return False
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed >= cutoff

        return {
            "awaiting_review_cases": sum(
                row.get("status") == "awaiting_review" for row in cases
            ),
            "elevated_risk_cases": sum(
                row.get("status") == "awaiting_review"
                and row.get("risk_level") in {"high", "critical"}
                for row in cases
            ),
            "new_cases_last_24_hours": sum(is_recent(row) for row in cases),
            "agents_under_review": sum(
                row.get("status") == AgentStatus.UNDER_REVIEW.value
                for row in agents
            ),
            "active_reviewers": sum(
                row.get("is_active") is True for row in reviewers
            ),
            "waiting_agents": sum(
                row.get("status")
                in {AgentStatus.PENDING.value, AgentStatus.UNDER_REVIEW.value}
                for row in agents
            ),
            "approved_agents": sum(
                row.get("status") == AgentStatus.APPROVED.value
                for row in agents
            ),
            "rejected_agents": sum(
                row.get("status") == AgentStatus.REJECTED.value
                for row in agents
            ),
            "total_agents": len(agents),
        }

    def list_administrator_agents(self, category: str) -> list[dict[str, Any]]:
        """Return profile details for a server-authorized admin directory."""

        category_statuses = {
            "all": None,
            "waiting": (
                AgentStatus.PENDING.value,
                AgentStatus.UNDER_REVIEW.value,
            ),
            "approved": (AgentStatus.APPROVED.value,),
            "rejected": (AgentStatus.REJECTED.value,),
        }
        statuses = category_statuses.get(category)
        if category not in category_statuses:
            raise ValueError("Unknown agent category.")

        params = {
            "select": (
                "id,user_id,first_name,last_name,phone_number,date_of_birth,"
                "primary_residence,nationality,avatar_variant,status,"
                "created_at,updated_at"
            ),
            "order": "updated_at.desc,created_at.desc",
        }
        if statuses:
            params["status"] = f"in.({','.join(statuses)})"
        return self._request("GET", "agents", params=params)

    def get_administrator_agent(
        self,
        agent_id: uuid.UUID,
    ) -> dict[str, Any] | None:
        """Return one administrator-authorised profile by its opaque ID."""

        rows = self._request(
            "GET",
            "agents",
            params={
                "select": (
                    "id,user_id,first_name,last_name,phone_number,date_of_birth,"
                    "primary_residence,nationality,avatar_variant,status,"
                    "created_at,updated_at"
                ),
                "id": f"eq.{agent_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def list_administrator_agent_documents(
        self,
        agent_id: uuid.UUID,
    ) -> list[dict[str, Any]]:
        """Return safe document metadata for one administrator profile view."""

        return self._request(
            "GET",
            "kyc_documents",
            params={
                "select": (
                    "id,agent_id,document_type,original_filename,mime_type,"
                    "file_size_bytes,status,uploaded_at,storage_path,"
                    "storage_bucket,sha256_checksum"
                ),
                "agent_id": f"eq.{agent_id}",
                "order": "uploaded_at.desc,id.desc",
            },
        )

    def get_administrator_agent_document(
        self,
        *,
        agent_id: uuid.UUID,
        document_id: uuid.UUID,
    ) -> dict[str, Any] | None:
        """Fetch one selected agent document for server-side retrieval only."""

        rows = self._request(
            "GET",
            "kyc_documents",
            params={
                "select": (
                    "id,agent_id,document_type,original_filename,mime_type,"
                    "file_size_bytes,status,uploaded_at,storage_path,"
                    "storage_bucket,sha256_checksum"
                ),
                "id": f"eq.{document_id}",
                "agent_id": f"eq.{agent_id}",
                "limit": "1",
            },
        )
        return rows[0] if rows else None

    def list_administrator_reviewers(self) -> list[dict[str, Any]]:
        """Return minimal staff-access records for the administrator view."""

        return self._request(
            "GET",
            "verification_reviewers",
            params={
                "select": "user_id,is_active,is_admin,created_at",
                "order": "created_at.asc",
            },
        )

    def create_agent(
        self,
        user_id: uuid.UUID,
        payload: AgentCreate,
        *,
        auto_approve: bool,
    ) -> AgentResponse:
        data = payload.model_dump(mode="json")
        # SQLAlchemy normally supplies Agent.id from the model's Python-side
        # default. The REST Data API bypasses that ORM layer, so generate the
        # UUID explicitly before inserting the row.
        data["id"] = str(uuid.uuid4())
        data["user_id"] = str(user_id)
        data["status"] = (
            AgentStatus.APPROVED.value
            if auto_approve
            else AgentStatus.PENDING.value
        )
        rows = self._request(
            "POST",
            "agents",
            json=data,
            prefer_representation=True,
        )
        if len(rows) != 1:
            raise SupabaseDataServiceError(
                "The profile could not be created."
            )
        return AgentResponse.model_validate(rows[0])

    def update_agent(
        self,
        user_id: uuid.UUID,
        payload: AgentUpdate,
        *,
        auto_approve: bool,
    ) -> AgentResponse | None:
        data = payload.model_dump(exclude_unset=True, mode="json")
        if auto_approve:
            data["status"] = AgentStatus.APPROVED.value

        rows = self._request(
            "PATCH",
            "agents",
            params={"user_id": f"eq.{user_id}"},
            json=data,
            prefer_representation=True,
        )
        return AgentResponse.model_validate(rows[0]) if rows else None
