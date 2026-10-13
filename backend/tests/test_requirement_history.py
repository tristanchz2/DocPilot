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


def changes(client, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/requirements/changes")
    assert response.status_code == 200, response.text
    return response.json()


def commit(client, project_id: int, label: str = ""):
    return client.post(f"/api/projects/{project_id}/requirements/changes/commit", json={"label": label})


def discard(client, project_id: int) -> dict:
    response = client.post(f"/api/projects/{project_id}/requirements/changes/discard")
    assert response.status_code == 200, response.text
    return response.json()


def rows(client, project_id: int) -> list[dict]:
    return client.get(f"/api/projects/{project_id}/requirements").json()["requirements"]


def test_the_first_analysis_is_the_initial_version_and_later_changes_wait_for_a_commit(signed_in, requirement_model):
    project_id = create_project(signed_in)
    assert versions(signed_in, project_id) == []
    assert changes(signed_in, project_id)["total"] == 0
    first = upload(signed_in, project_id, "payments.md", SRS_A)

    listed = versions(signed_in, project_id)
    assert [(entry["number"], entry["trigger"], entry["label"]) for entry in listed] == [(1, "initial", "payments.md analysed")]
    assert listed[0]["counts"] == {"requirements": 2, "superseded": 0, "added": 2, "removed": 0, "changed": 0, "links_added": 0, "decided": 0}
    assert changes(signed_in, project_id)["total"] == 0

    upload(signed_in, project_id, "addendum.md", SRS_B)
    assert [entry["number"] for entry in versions(signed_in, project_id)] == [1]
    pending = changes(signed_in, project_id)
    assert pending["base"]["number"] == 1 and pending["has_file_changes"] is True
    assert pending["counts"] == {"decisions": 0, "notes": 0, "requirements": 1, "relations": 1} and pending["total"] == 2
    assert [row["filename"] for row in pending["diff"]["added"]] == ["addendum.md"]
    assert pending["pending_link_ids"] == [] and len(pending["requirements"]) == 3

    note = signed_in.post(f"/api/projects/{project_id}/requirements/notes", json={"text": "Receipts are emailed after payment.", "kind": "business_rule"}).json()
    pending = changes(signed_in, project_id)
    assert pending["counts"]["notes"] == 1 and pending["pending_note_ids"] == [note["requirement"]["id"]]

    contradiction = signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"][0]
    signed_in.patch(f"/api/projects/{project_id}/requirements/links/{contradiction['id']}", json={"resolution": "keep_target", "note": "Finance agreed."})
    pending = changes(signed_in, project_id)
    assert pending["counts"]["decisions"] == 1 and pending["pending_link_ids"] == [contradiction["id"]] and pending["total"] == 4
    assert [entry["number"] for entry in versions(signed_in, project_id)] == [1]

    saved = commit(signed_in, project_id, "Sprint 1 agreed")
    assert saved.status_code == 201, saved.text
    assert saved.json()["number"] == 2 and saved.json()["trigger"] == "commit" and saved.json()["label"] == "Sprint 1 agreed"
    assert saved.json()["counts"] == {"requirements": 3, "superseded": 1, "added": 2, "removed": 0, "changed": 0, "links_added": 1, "decided": 1}
    version = detail(signed_in, project_id, saved.json()["id"])
    assert version["diff"]["decided"][0]["note"] == "Finance agreed." and [row["code"] for row in version["diff"]["superseded"]] == ["NFR1"]
    assert sorted(row["source"] for row in version["diff"]["added"]) == ["document", "note"]
    assert changes(signed_in, project_id)["total"] == 0
    assert commit(signed_in, project_id).status_code == 409

    signed_in.patch(f"/api/projects/{project_id}/requirements/links/{contradiction['id']}", json={"resolution": ""})
    assert changes(signed_in, project_id)["counts"]["decisions"] == 1
    after = discard(signed_in, project_id)
    assert after["total"] == 0
    link = next(entry for entry in signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"] if entry["id"] == contradiction["id"])
    assert link["resolution"] == "keep_target" and link["resolution_note"] == "Finance agreed."
    assert sum(1 for row in rows(signed_in, project_id) if row["status"] == "superseded") == 1

    assert signed_in.delete(f"/api/projects/{project_id}/requirements/notes/{note['requirement']['id']}").status_code == 204
    assert changes(signed_in, project_id)["counts"]["notes"] == 1
    assert discard(signed_in, project_id)["total"] == 0
    restored = [row for row in rows(signed_in, project_id) if row["source"] == "note"]
    assert [row["text"] for row in restored] == ["Receipts are emailed after payment."] and restored[0]["kind"] == "business_rule"

    extra = signed_in.post(f"/api/projects/{project_id}/requirements/notes", json={"text": "Refunds are approved by a manager.", "kind": "business_rule"}).json()
    assert changes(signed_in, project_id)["pending_note_ids"] == [extra["requirement"]["id"]]
    assert discard(signed_in, project_id)["total"] == 0
    assert [row["text"] for row in rows(signed_in, project_id) if row["source"] == "note"] == ["Receipts are emailed after payment."]

    signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}")
    pending = changes(signed_in, project_id)
    assert pending["has_file_changes"] is True and [row["code"] for row in pending["diff"]["removed"]] == ["FR1", "NFR1"]
    assert discard(signed_in, project_id)["has_file_changes"] is True
    saved = commit(signed_in, project_id)
    assert saved.status_code == 201 and saved.json()["number"] == 3 and saved.json()["label"] == "Changes committed"
    assert saved.json()["counts"]["requirements"] == 2 and saved.json()["counts"]["removed"] == 2


def test_reanalysing_a_file_shows_up_as_pending_until_committed(signed_in, requirement_model):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS_A)
    revised = json.dumps({"requirements": [
        {"code": "FR1", "title": "Card payment", "text": "The system shall let a customer pay an order with a credit or debit card.", "kind": "functional", "priority": "High", "feature": "Checkout", "chunks": [0]},
        {"code": "FR9", "title": "Receipt", "text": "The system shall email a receipt.", "kind": "functional", "priority": "", "feature": "Checkout", "chunks": [0]},
    ]})
    requirement_model.replies = [revised, revised]

    assert signed_in.post(f"/api/projects/{project_id}/requirements/analyse", json={"document_ids": [doc["id"]]}).status_code == 202

    assert [entry["number"] for entry in versions(signed_in, project_id)] == [1]
    diff = changes(signed_in, project_id)["diff"]
    assert [row["code"] for row in diff["added"]] == ["FR9"]
    assert [row["code"] for row in diff["removed"]] == ["NFR1"]
    assert diff["changed"][0]["code"] == "FR1" and set(diff["changed"][0]["fields"]) == {"text", "priority", "feature"}
    assert diff["changed"][0]["before"]["text"].endswith("credit card.") and diff["changed"][0]["after"]["text"].endswith("credit or debit card.")

    saved = commit(signed_in, project_id)
    assert saved.status_code == 201
    assert saved.json()["number"] == 2 and saved.json()["counts"] == {"requirements": 2, "superseded": 0, "added": 1, "removed": 1, "changed": 1, "links_added": 0, "decided": 0}

    assert signed_in.post(f"/api/projects/{project_id}/requirements/analyse", json={"document_ids": [doc["id"]]}).status_code == 202
    assert changes(signed_in, project_id)["total"] == 0
    assert commit(signed_in, project_id).status_code == 409


def test_versions_are_private(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    version_id = versions(signed_in, project_id)[0]["id"]
    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions/999999").status_code == 404

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/requirements/versions/{version_id}").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/requirements/changes").status_code == 404
    assert commit(signed_in, project_id).status_code == 404
    assert signed_in.post(f"/api/projects/{project_id}/requirements/changes/discard").status_code == 404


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
