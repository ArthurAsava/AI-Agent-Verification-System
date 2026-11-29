from datetime import date
import uuid

from app.schemas.agent import AgentCreate
from app.services.supabase_data_service import SupabaseDataService


def test_data_api_create_agent_generates_the_required_identifier(
    monkeypatch,
):
    service = object.__new__(SupabaseDataService)
    captured: dict[str, object] = {}
    user_id = uuid.uuid4()

    def fake_request(method, path, **kwargs):
        captured["method"] = method
        captured["path"] = path
        captured["json"] = kwargs["json"]
        captured["prefer_representation"] = kwargs[
            "prefer_representation"
        ]
        payload = kwargs["json"]
        return [
            {
                **payload,
                "created_at": "2026-11-26T00:00:00Z",
                "updated_at": "2026-11-26T00:00:00Z",
            }
        ]

    monkeypatch.setattr(service, "_request", fake_request)

    agent = service.create_agent(
        user_id,
        AgentCreate(
            first_name="Amina",
            last_name="Wanjiku",
            date_of_birth=date(1995, 5, 12),
            primary_residence="Nairobi",
            nationality="Kenyan",
            avatar_variant="female",
        ),
        auto_approve=False,
    )

    inserted = captured["json"]
    assert captured["method"] == "POST"
    assert captured["path"] == "agents"
    assert captured["prefer_representation"] is True
    assert isinstance(inserted, dict)
    assert uuid.UUID(inserted["id"])
    assert inserted["user_id"] == str(user_id)
    assert inserted["status"] == "pending"
    assert agent.user_id == user_id
