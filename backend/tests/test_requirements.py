import io
import json

import pytest

from app.services.requirements.requirement_service import RequirementExtractionError, parse_reply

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


def upload(client, project_id: int, filename: str, body: bytes, category: str = "") -> dict:
    data = {"category": category} if category else None
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(body), "text/markdown")},
        data=data,
    )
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


def test_requirement_projects_draft_functional_requirements_and_keep_the_rules(signed_in, requirement_model, concept_model):
    project_id = create_project(signed_in)

    doc = upload(signed_in, project_id, "payments.md", SRS)

    assert document(signed_in, project_id, doc["id"])["status"] == "ready"
    listed = listing(signed_in, project_id)
    rows = listed["requirements"]
    # The committed list holds the rules; the FR1 came in as a draft.
    assert [(row["code"], row["kind"], row["priority"]) for row in rows] == [
        ("NFR1", "non_functional", "Medium"),
        ("BR1", "business_rule", ""),
    ]
    assert rows[0]["title"] == "Checkout latency"
    assert rows[0]["text"] == "The system shall confirm a payment within two seconds."
    assert "feature" not in rows[0]
    assert [row["position"] for row in rows] == [1, 2]
    assert all(row["chunk_ids"] and row["filename"] == "payments.md" and row["document_id"] == doc["id"] for row in rows)
    drafts = signed_in.get(f"/api/projects/{project_id}/frs").json()
    assert [(row["code"], row["confirmed_at"]) for row in drafts["frs"]] == [("FR1", None)]
    assert listed["documents"] == [
        {"document_id": doc["id"], "filename": "payments.md", "status": "ready", "processing_stage": "completed", "error_message": None, "deleted_at": None, "count": 2}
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
    assert len(listing(signed_in, project_id)["requirements"]) == 2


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
    assert listed["documents"][0] == {"document_id": doc["id"], "filename": "payments.md", "status": "ready", "processing_stage": "completed", "error_message": None, "deleted_at": None, "count": 2}
    first_ids = [row["id"] for row in listed["requirements"]]

    again = analyse(signed_in, project_id)
    assert again.status_code == 202
    assert again.json()[0]["status"] == "ready"
    assert len(requirement_model.calls) == 2

    forced = analyse(signed_in, project_id, document_ids=[doc["id"]])
    assert forced.status_code == 202
    assert len(requirement_model.calls) == 3
    refreshed = listing(signed_in, project_id)["requirements"]
    assert len(refreshed) == 2
    assert [row["id"] for row in refreshed] != first_ids


def test_deleting_a_file_keeps_what_it_extracted_unless_asked(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS)
    assert len(listing(signed_in, project_id)["requirements"]) == 2

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{doc['id']}").status_code == 204

    # The file is gone, but what it extracted stays, still tagged with where it came from,
    # so the user can see why a rule is in the pool and remove it on purpose.
    after = listing(signed_in, project_id)
    assert [row["code"] for row in after["requirements"]] == ["NFR1", "BR1"]
    assert all(row["document_id"] == doc["id"] and row["filename"] == "payments.md" for row in after["requirements"])
    assert [(row["filename"], row["deleted_at"] is not None) for row in after["documents"]] == [("payments.md", True)]
    assert signed_in.get(f"/api/projects/{project_id}/documents/{doc['id']}").status_code == 404

    # Functional requirements keep their origin too, and say the file is gone.
    frs = signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"]
    assert [(row["code"], row["document_id"], row["filename"], row["document_removed"]) for row in frs] == [
        ("FR1", doc["id"], "payments.md", True)
    ]


def test_deleting_a_file_can_take_its_requirements_with_it(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS)

    response = signed_in.delete(
        f"/api/projects/{project_id}/documents/{doc['id']}",
        params={"delete_rules": "true", "delete_frs": "true"},
    )

    assert response.status_code == 204
    assert listing(signed_in, project_id) == {"requirements": [], "documents": []}
    assert signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"] == []


def test_deleting_a_file_can_keep_frs_while_taking_the_rules(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS)

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{doc['id']}", params={"delete_rules": "true"}).status_code == 204

    assert listing(signed_in, project_id)["requirements"] == []
    assert [(row["code"], row["confirmed_at"]) for row in signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"]] == [("FR1", None)]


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


def test_a_supporting_document_never_yields_functional_requirements():
    reply = json.dumps({"requirements": [
        {"code": "FR1", "title": "Pay", "text": "Pay by card.", "kind": "functional", "chunks": [0]},
        {"code": "NFR1", "title": "Latency", "text": "Confirm within two seconds.", "kind": "non_functional", "chunks": [0]},
        {"code": "BR1", "title": "Refunds", "text": "Refunds within 14 days.", "kind": "business_rule", "chunks": [0]},
    ]})

    kept = parse_reply(reply, {0}, "supporting")

    assert [item.kind for item in kept] == ["non_functional", "business_rule"]


def test_the_supporting_channel_keeps_functional_requirements_out(signed_in, requirement_model, concept_model):
    project_id = create_project(signed_in)

    doc = upload(signed_in, project_id, "payments.md", SRS, category="supporting")

    listed = listing(signed_in, project_id)
    assert [row["kind"] for row in listed["requirements"]] == ["non_functional", "business_rule"]
    assert signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"] == []
    assert listed["documents"][0]["count"] == 2
    assert doc["category"] == "supporting"


def test_a_file_moves_between_channels_by_delete_and_re_upload(signed_in, requirement_model, concept_model):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS, category="supporting")
    assert [row["kind"] for row in listing(signed_in, project_id)["requirements"]] == ["non_functional", "business_rule"]
    assert signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"] == []

    assert signed_in.delete(
        f"/api/projects/{project_id}/documents/{doc['id']}",
        params={"delete_rules": "true", "delete_frs": "true"},
    ).status_code == 204

    upload(signed_in, project_id, "payments.md", SRS, category="requirements")

    drafts = signed_in.get(f"/api/projects/{project_id}/frs").json()
    assert [(row["code"], row["kind"], row["confirmed_at"]) for row in drafts["frs"]] == [("FR1", "functional", None)]
    assert [row["kind"] for row in listing(signed_in, project_id)["requirements"]] == ["non_functional", "business_rule"]


def test_an_unknown_channel_is_rejected(signed_in):
    project_id = create_project(signed_in)

    response = signed_in.post(
        f"/api/projects/{project_id}/documents",
        files={"file": ("payments.md", io.BytesIO(SRS), "text/markdown")},
        data={"category": "banana"},
    )

    assert response.status_code == 422


def test_channels_only_apply_to_requirement_projects(signed_in, concept_model):
    project_id = create_project(signed_in, "Lectures", "academic")
    doc = upload(signed_in, project_id, "week1.md", b"# Week 1\n\nGraphs.\n", category="supporting")

    # Other experts have no channels: the field is ignored.
    assert doc["category"] == "requirements"
