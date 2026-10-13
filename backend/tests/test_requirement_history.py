import io
import json

from app.services.requirement_history_service import diff_snapshots, match_rows

SRS_A = b"""# Payments SRS

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.
"""

SRS_B = b"""# Payments addendum

## NFR1 - Payment response time

The system shall confirm a payment within five seconds.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def versions(client, project_id: int) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/requirements/versions")
    assert response.status_code == 200, response.text
    return response.json()


def detail(client, project_id: int, version_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/requirements/versions/{version_id}")
    assert response.status_code == 200, response.text
    return response.json()


def test_every_change_to_the_requirement_set_becomes_a_version(signed_in, requirement_model):
    project_id = create_project(signed_in)
    assert versions(signed_in, project_id) == []
    first = upload(signed_in, project_id, "payments.md", SRS_A)

    listed = versions(signed_in, project_id)
    assert [(entry["number"], entry["trigger"], entry["label"]) for entry in listed] == [(1, "files", "payments.md analysed")]
    assert listed[0]["counts"] == {"requirements": 2, "superseded": 0, "added": 2, "removed": 0, "changed": 0, "links_added": 0, "decided": 0}

    upload(signed_in, project_id, "addendum.md", SRS_B)
    listed = versions(signed_in, project_id)
    assert [entry["number"] for entry in listed] == [2, 1]
    second = detail(signed_in, project_id, listed[0]["id"])
    assert second["label"] == "addendum.md analysed"
    assert [row["code"] for row in second["diff"]["added"]] == ["NFR1"] and second["diff"]["added"][0]["filename"] == "addendum.md"
    assert second["diff"]["removed"] == [] and second["diff"]["changed"] == []
    assert [(link["relation"], link["a"], link["b"]) for link in second["diff"]["links_added"]] == [("contradiction", "NFR1", "NFR1")]
    assert len(second["requirements"]) == 3 and len(second["links"]) == 1

    note = signed_in.post(f"/api/projects/{project_id}/requirements/notes", json={"text": "Receipts are emailed after payment.", "kind": "business_rule"}).json()
    listed = versions(signed_in, project_id)
    assert listed[0]["number"] == 3 and listed[0]["trigger"] == "note" and listed[0]["counts"]["added"] == 1
    assert detail(signed_in, project_id, listed[0]["id"])["diff"]["added"][0]["source"] == "note"

    contradiction = signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"][0]
    signed_in.patch(f"/api/projects/{project_id}/requirements/links/{contradiction['id']}", json={"resolution": "keep_target", "note": "Finance agreed."})
    listed = versions(signed_in, project_id)
    assert listed[0]["number"] == 4 and listed[0]["trigger"] == "decision"
    version = detail(signed_in, project_id, listed[0]["id"])
    assert version["diff"]["decided"] == [{"relation": "contradiction", "a": "NFR1", "b": "NFR1", "explanation": contradiction["explanation"], "resolution": "keep_target", "note": "Finance agreed."}]
    assert [(row["code"], row["filename"]) for row in version["diff"]["superseded"]] == [("NFR1", "payments.md")]
    assert version["counts"]["requirements"] == 3 and version["counts"]["superseded"] == 1
    assert [row["status"] for row in version["requirements"]].count("superseded") == 1

    signed_in.delete(f"/api/projects/{project_id}/requirements/notes/{note['requirement']['id']}")
    listed = versions(signed_in, project_id)
    assert listed[0]["number"] == 5 and listed[0]["trigger"] == "note_removed" and listed[0]["counts"]["removed"] == 1

    signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}")
    listed = versions(signed_in, project_id)
    assert listed[0]["number"] == 6 and listed[0]["label"] == "payments.md removed"
    assert [row["code"] for row in detail(signed_in, project_id, listed[0]["id"])["diff"]["removed"]] == ["FR1", "NFR1"]
    assert listed[0]["counts"]["requirements"] == 1


def test_reanalysing_a_file_records_what_changed(signed_in, requirement_model):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS_A)
    revised = json.dumps({"requirements": [
        {"code": "FR1", "title": "Card payment", "text": "The system shall let a customer pay an order with a credit or debit card.", "kind": "functional", "priority": "High", "feature": "Checkout", "chunks": [0]},
        {"code": "FR9", "title": "Receipt", "text": "The system shall email a receipt.", "kind": "functional", "priority": "", "feature": "Checkout", "chunks": [0]},
    ]})
    requirement_model.replies = [revised, revised]

    assert signed_in.post(f"/api/projects/{project_id}/requirements/analyse", json={"document_ids": [doc["id"]]}).status_code == 202

    listed = versions(signed_in, project_id)
    assert listed[0]["number"] == 2 and listed[0]["counts"] == {"requirements": 2, "superseded": 0, "added": 1, "removed": 1, "changed": 1, "links_added": 0, "decided": 0}
    diff = detail(signed_in, project_id, listed[0]["id"])["diff"]
    assert [row["code"] for row in diff["added"]] == ["FR9"]
    assert [row["code"] for row in diff["removed"]] == ["NFR1"]
    assert diff["changed"][0]["code"] == "FR1" and set(diff["changed"][0]["fields"]) == {"text", "priority", "feature"}
    assert diff["changed"][0]["before"]["text"].endswith("credit card.") and diff["changed"][0]["after"]["text"].endswith("credit or debit card.")

    assert signed_in.post(f"/api/projects/{project_id}/requirements/analyse", json={"document_ids": [doc["id"]]}).status_code == 202
    assert versions(signed_in, project_id)[0]["number"] == 2


def test_versions_are_private(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    version_id = versions(signed_in, project_id)[0]["id"]
    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions/999999").status_code == 404

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions/{version_id}").status_code == 404


def test_rows_are_matched_by_code_then_similar_text():
    before = [
        {"id": 1, "filename": "a.md", "code": "FR1", "title": "Login", "text": "The system shall let users log in."},
        {"id": 2, "filename": "a.md", "code": "", "title": "Receipt", "text": "The system shall email a receipt within one hour."},
        {"id": 3, "filename": "a.md", "code": "", "title": "Gone", "text": "Something removed."},
    ]
    after = [
        {"id": 7, "filename": "a.md", "code": "", "title": "Receipt email", "text": "The system shall email a receipt within one hour of payment."},
        {"id": 8, "filename": "a.md", "code": "fr1", "title": "Login", "text": "The system shall let users log in with a password."},
        {"id": 9, "filename": "b.md", "code": "", "title": "Gone", "text": "Something removed."},
    ]

    assert sorted(match_rows(before, after)) == [(0, 1), (1, 0)]
    diff = diff_snapshots({"requirements": before, "links": []}, {"requirements": after, "links": []})
    assert [row["filename"] for row in diff["added"]] == ["b.md"] and [row["filename"] for row in diff["removed"]] == ["a.md"]
    assert sorted(change["title"] for change in diff["changed"]) == ["Login", "Receipt email"]
