import pytest
from pydantic import ValidationError

from app.routers.handovers import HandoverCreate, HandoverUpdate


def test_valid_handover():
    handover = HandoverCreate(
        project_name="Test Project",
        departing_employee="Employee A",
        incoming_employee="Employee B"
    )

    assert handover.project_name == "Test Project"
    assert handover.departing_employee == "Employee A"
    assert handover.incoming_employee == "Employee B"


def test_empty_project_name():
    with pytest.raises(ValidationError):
        HandoverCreate(
            project_name="",
            departing_employee="Employee A",
            incoming_employee="Employee B"
        )


def test_long_employee_name():
    with pytest.raises(ValidationError):
        HandoverCreate(
            project_name="Test Project",
            departing_employee="A" * 101,
            incoming_employee="Employee B"
        )


def test_partial_handover_update():
    update = HandoverUpdate(
        project_name="Updated Project"
    )

    changes = update.model_dump(
        exclude_unset=True,
        exclude_none=True
    )

    assert changes == {
        "project_name": "Updated Project"
    }
