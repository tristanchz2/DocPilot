import io
import json

import pytest

from app.services.requirement_service import RequirementExtractionError, parse_reply

SRS = b"""# Payments SRS

## FR1 - Card payment

Priority: High

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

Priority: Medium

The system shall confirm a payment within two seconds.

## BR1 - Refund window

Refunds are allowed only within 14 days of purchase.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def document(client, project_id: int, document_id: int) -> dict:
    return client.get(f"/api/projects/{project_id}/documents/{document_id}").json()


def listing(client, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/requirements")
    assert response.status_code == 200, response.text
    return response.json()


def analyse(client, project_id: int, **body):
    return client.post(f"/api/projects/{project_id}/requirements/analyse", json=body or None)


def test_requirement_projects_extract_requirements_on_upload(signed_in, requirement_model, concept_model):
    project_id = create_project(signed_in)

    doc = upload(signed_in, project_id, "payments.md", SRS)

    assert document(signed_in, project_id, doc["id"])["status"] == "ready"
    listed = listing(signed_in, project_id)
    rows = listed["requirements"]
    assert [(row["code"], row["kind"], row["priority"]) for row in rows] == [
        ("FR1", "functional", "High"),
        ("NFR1", "non_functional", "Medium"),
        ("BR1", "business_rule", ""),
    ]
    assert rows[0]["title"] == "Card payment"
    assert rows[0]["text"] == "The system shall let a customer pay an order with a credit card."
    assert rows[0]["feature"] == "Card payment"
    assert [row["position"] for row in rows] == [0, 1, 2]
    assert all(row["chunk_ids"] and row["filename"] == "payments.md" and row["document_id"] == doc["id"] for row in rows)
    assert listed["documents"] == [
        {"document_id": doc["id"], "filename": "payments.md", "status": "ready", "processing_stage": "completed", "error_message": None, "role": "update", "count": 3}
    ]
    assert requirement_model.calls[0].startswith('Chunks:\n\n<chunk index="0">')
    assert concept_model.calls == []


def test_other_modes_do_not_extract_requirements(signed_in, requirement_model, concept_model):
    academic = create_project(signed_in, "Lectures", "academic")
    upload(signed_in, academic, "week1.md", SRS)
    assert requirement_model.calls == []
    assert len(concept_model.calls) == 1
    listed = listing(signed_in, academic)
    assert listed["requirements"] == []
    assert listed["documents"][0]["count"] == 0

    basic = create_project(signed_in, "Notes", "basic")
    doc = upload(signed_in, basic, "notes.md", SRS)
    assert requirement_model.calls == []
    assert len(concept_model.calls) == 1
    assert document(signed_in, basic, doc["id"])["status"] == "ready"
    assert analyse(signed_in, basic).status_code == 400


def test_passages_are_served_and_private(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    first = listing(signed_in, project_id)["requirements"][0]

    passages = signed_in.get(f"/api/projects/{project_id}/requirements/{first['id']}/chunks").json()

    assert [passage["id"] for passage in passages] == first["chunk_ids"]
    assert "credit card" in passages[0]["content"]
    assert passages[0]["filename"] == "payments.md"
    other_project = create_project(signed_in, "Other")
    assert signed_in.get(f"/api/projects/{other_project}/requirements/{first['id']}/chunks").status_code == 404

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/requirements/{first['id']}/chunks").status_code == 404
    assert analyse(signed_in, project_id).status_code == 404


def test_failed_extraction_marks_the_file_and_retry_recovers(signed_in, requirement_model):
    project_id = create_project(signed_in)
    requirement_model.error = "model offline"

    doc = upload(signed_in, project_id, "payments.md", SRS)

    failed = document(signed_in, project_id, doc["id"])
    assert failed["status"] == "failed"
    assert failed["processing_stage"] == "requirements"
    assert failed["error_message"] == "Requirement extraction failed: model offline"
    listed = listing(signed_in, project_id)
    assert listed["requirements"] == []
    assert listed["documents"][0]["status"] == "failed"
    assert listed["documents"][0]["error_message"] == "Requirement extraction failed: model offline"

    requirement_model.error = None
    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 202

    assert document(signed_in, project_id, doc["id"])["status"] == "ready"
    assert len(listing(signed_in, project_id)["requirements"]) == 3


def test_analyse_runs_the_files_that_have_no_requirements(signed_in, requirement_model):
    project_id = create_project(signed_in)
    requirement_model.replies = ['{"requirements": []}']
    doc = upload(signed_in, project_id, "payments.md", SRS)
    assert listing(signed_in, project_id)["documents"][0]["count"] == 0

    response = analyse(signed_in, project_id)

    assert response.status_code == 202, response.text
    assert response.json()[0]["status"] == "processing"
    assert response.json()[0]["processing_stage"] == "requirements"
    assert len(requirement_model.calls) == 2
    listed = listing(signed_in, project_id)
    assert listed["documents"][0] == {"document_id": doc["id"], "filename": "payments.md", "status": "ready", "processing_stage": "completed", "error_message": None, "role": "update", "count": 3}
    first_ids = [row["id"] for row in listed["requirements"]]

    again = analyse(signed_in, project_id)
    assert again.status_code == 202
    assert again.json()[0]["status"] == "ready"
    assert len(requirement_model.calls) == 2

    forced = analyse(signed_in, project_id, document_ids=[doc["id"]])
    assert forced.status_code == 202
    assert len(requirement_model.calls) == 3
    refreshed = listing(signed_in, project_id)["requirements"]
    assert len(refreshed) == 3
    assert [row["id"] for row in refreshed] != first_ids


def test_deleting_a_file_removes_its_requirements(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS)
    assert len(listing(signed_in, project_id)["requirements"]) == 3

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{doc['id']}").status_code == 204

    assert listing(signed_in, project_id) == {"requirements": [], "documents": []}


def test_replies_are_cleaned_before_they_reach_the_database():
    reply = json.dumps({"requirements": [
        {"code": " FR-1 ", "title": "", "text": "  The system   shall log users in. ", "kind": "Functional", "priority": "Must", "feature": "Login", "chunks": [0, 7]},
        {"code": "fr-1", "title": "Login", "text": "The system shall log users in with a password.", "kind": "functional", "chunks": [1]},
        {"code": "", "title": "Latency", "text": "Pages load within 2 seconds.", "kind": "Non-Functional", "chunks": [1]},
        {"code": "", "title": "Latency copy", "text": "Pages  load within 2 seconds.", "kind": "weird", "chunks": [0]},
        {"code": "X", "title": "Nowhere", "text": "Unplaced", "kind": "functional", "chunks": [9]},
        {"code": "Y", "title": "Empty", "text": "   ", "kind": "functional", "chunks": [0]},
    ]})

    items = parse_reply(reply, {0, 1})

    assert [(item.code, item.title, item.kind, item.priority, item.feature, sorted(item.chunk_indices)) for item in items] == [
        ("FR-1", "The system shall log users in", "functional", "Must", "Login", [0, 1]),
        ("", "Latency", "non_functional", "", "", [0, 1]),
    ]
    assert items[0].text == "The system shall log users in with a password."


@pytest.mark.parametrize("text", ["Sure!", '{"requirements": "nope"}', '{"requirements": [{"chunks": "x"}]}'])
def test_replies_that_are_not_requirement_json_are_rejected(text):
    with pytest.raises(RequirementExtractionError):
        parse_reply(text, {0})
