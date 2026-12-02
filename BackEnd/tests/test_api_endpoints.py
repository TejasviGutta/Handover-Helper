from types import SimpleNamespace
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.main import app
from app.auth import get_current_user
import app.routers.handovers as handovers_module


client = TestClient(app)


def test_home_endpoint():
    response = client.get("/")

    assert response.status_code == 200
    assert response.json()["message"] == (
        "Handover Helper Backend is running."
    )


def test_handover_health():
    response = client.get("/handovers/health")

    assert response.status_code == 200
    assert response.json()["status"] == "Working"


def test_handovers_require_login():
    response = client.get("/handovers")

    assert response.status_code in (401, 403)


def test_get_handovers_with_mock(monkeypatch):

    fake_user = SimpleNamespace(id="test-user-123")

    app.dependency_overrides[get_current_user] = (
        lambda: fake_user
    )

    # Simulate a Supabase response
    fake_db = MagicMock()

    fake_db.table.return_value.select.return_value.eq.return_value.execute.return_value.data = [
        {
            "id": "handover-123",
            "project_name": "Test Project",
            "created_by": "test-user-123"
        }
    ]

    monkeypatch.setattr(
        handovers_module,
        "create_client",
        lambda *args, **kwargs: fake_db
    )

    try:
        response = client.get(
            "/handovers",
            headers={
                "Authorization": "Bearer fake-test-token"
            }
        )

        assert response.status_code == 200
        assert response.json()["total"] == 1
        assert response.json()["handovers"][0]["project_name"] == "Test Project"

        fake_db.table.return_value.select.return_value.eq.assert_called_once_with(
            "created_by", "test-user-123"
        )

    finally:
        # Restore normal authentication after the test
        app.dependency_overrides.pop(get_current_user, None)
