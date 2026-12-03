from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.auth import get_current_user
from app.schemas import CurrentUser, Role
from app import permissions
from app.routers import handovers


HANDOVER_ID = "11111111-1111-4111-8111-111111111111"

RECORD = {
    "id": HANDOVER_ID,
    "project_name": "Test Project",
    "departing_employee": "departing@example.com",
    "incoming_employee": "incoming@example.com",
    "status": "draft"
}

CREATE_DATA = {
    "project_name": "Test Project",
    "departing_employee": "departing@example.com",
    "incoming_employee": "incoming@example.com"
}


# Use a fake user and database instead of real Supabase
@pytest.fixture
def setup(monkeypatch):
    user = CurrentUser(
        id="22222222-2222-4222-8222-222222222222",
        email="admin@example.com",
        role=Role.admin,
        email_verified=True
    )

    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: user
    )

    db = MagicMock()
    query = db.table.return_value

    for method in ("select", "insert", "update", "eq", "limit"):
        getattr(query, method).return_value = query

    query.execute.return_value.data = [RECORD.copy()]

    monkeypatch.setattr(handovers, "supabase_admin", db)
    monkeypatch.setattr(
        permissions,
        "fetch_handover",
        lambda handover_id: RECORD.copy()
    )
    monkeypatch.setattr(
        permissions,
        "get_member_role",
        lambda *args: None
    )

    return TestClient(app), user, query


# Admin can retrieve a handover
def test_get_handover(setup):
    client, user, query = setup
    response = client.get(f"/handovers/{HANDOVER_ID}")

    assert response.status_code == 200
    assert response.json()["project_name"] == "Test Project"


# Assigned employee can retrieve a handover
def test_participant_access(setup):
    client, user, query = setup
    user.role = Role.employee
    user.email = "departing@example.com"

    response = client.get(f"/handovers/{HANDOVER_ID}")
    assert response.status_code == 200


# Authorized members can retrieve handovers
def test_member_access(setup, monkeypatch):
    client, user, query = setup
    user.role = Role.employee

    monkeypatch.setattr(
        permissions,
        "get_member_role",
        lambda *args: "viewer"
    )

    response = client.get(f"/handovers/{HANDOVER_ID}")
    assert response.status_code == 200


# Unrelated employees cannot retrieve handovers
def test_unauthorized_access(setup):
    client, user, query = setup
    user.role = Role.employee

    response = client.get(f"/handovers/{HANDOVER_ID}")
    assert response.status_code == 404
    query.execute.assert_not_called()


# Reject requests without authentication
def test_authentication_required(setup, monkeypatch):
    client, user, query = setup

    monkeypatch.delitem(
        app.dependency_overrides,
        get_current_user
    )

    response = client.get(f"/handovers/{HANDOVER_ID}")
    assert response.status_code == 401
    query.execute.assert_not_called()


# Admin can create a handover
def test_create_handover(setup):
    client, user, query = setup

    response = client.post("/handovers", json=CREATE_DATA)

    assert response.status_code == 201
    query.insert.assert_called_once_with({
        **CREATE_DATA,
        "created_by": user.id,
        "status": "draft"
    })


# Non-admins cannot create handovers
@pytest.mark.parametrize(
    "role", [Role.employee, Role.viewer, Role.manager]
)
def test_create_requires_admin(setup, role):
    client, user, query = setup
    user.role = role

    response = client.post("/handovers", json=CREATE_DATA)

    assert response.status_code == 403
    query.insert.assert_not_called()


# Reject invalid employee email addresses
def test_invalid_email(setup):
    client, user, query = setup

    data = {
        **CREATE_DATA,
        "departing_employee": "invalid-email"
    }

    response = client.post("/handovers", json=data)
    assert response.status_code == 422
    query.insert.assert_not_called()


# Admin can update a draft project name
def test_update_handover(setup):
    client, user, query = setup

    response = client.patch(
        f"/handovers/{HANDOVER_ID}",
        json={"project_name": "Updated Project"}
    )

    assert response.status_code == 200
    query.update.assert_called_once_with({
        "project_name": "Updated Project"
    })
    query.eq.assert_any_call("status", "draft")


# Employees cannot update handover information
def test_update_requires_admin(setup):
    client, user, query = setup
    user.role = Role.employee
    user.email = "departing@example.com"

    response = client.patch(
        f"/handovers/{HANDOVER_ID}",
        json={"project_name": "Updated Project"}
    )

    assert response.status_code == 403
    query.update.assert_not_called()


# Reject updates when no editable draft exists
def test_update_non_draft(setup):
    client, user, query = setup
    query.execute.return_value.data = []

    response = client.patch(
        f"/handovers/{HANDOVER_ID}",
        json={"project_name": "Updated Project"}
    )

    assert response.status_code == 409


# Prevent unauthorized employee reassignment
def test_reassignment_blocked(setup):
    client, user, query = setup

    response = client.patch(
        f"/handovers/{HANDOVER_ID}",
        json={
            "project_name": "Updated Project",
            "incoming_employee": "other@example.com"
        }
    )

    assert response.status_code == 422
    query.update.assert_not_called()
