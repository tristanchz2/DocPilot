import io

SRS_BASE = b"""# Payments URS

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.

## BR1 - Refund window

Refunds are allowed only within 14 days of purchase.
"""

SRS_UPDATE = b"""# Payments addendum

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## NFR1 - Payment response time

The system shall confirm a payment within five seconds.

## FR9 - Receipt

The system shall email a receipt after every payment.
"""


def create_project(client, expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": "Payments", "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes, role: str | None = None) -> dict:
    data = {"role": role} if role else None
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")}, data=data)
    assert response.status_code == 201, response.text
    return response.json()["document"]


def versions(client, project_id: int) -> list[dict]:
    return client.get(f"/api/projects/{project_id}/requirements/versions").json()


def review(client, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/requirements/review")
    assert response.status_code == 200, response.text
    return response.json()


def test_files_added_before_the_first_version_form_the_base_and_later_files_are_reviewed(signed_in, link_model):
    project_id = create_project(signed_in)
    base = upload(signed_in, project_id, "urs.md", SRS_BASE)
    assert base["role"] == "base"
    assert [doc["role"] for doc in signed_in.get(f"/api/projects/{project_id}/documents").json()] == ["base"]
    listed = versions(signed_in, project_id)
    assert [(entry["number"], entry["trigger"], entry["label"]) for entry in listed] == [(1, "initial", "Base: urs.md")]

    update = upload(signed_in, project_id, "addendum.md", SRS_UPDATE)
    assert update["role"] == "update"
    assert len(versions(signed_in, project_id)) == 1

    report = review(signed_in, project_id)
    assert [doc["filename"] for doc in report["base"]] == ["urs.md"]
    assert len(report["documents"]) == 1
    doc = report["documents"][0]
    assert doc["filename"] == "addendum.md" and doc["total"] == 3 and doc["reviewed"] == 1
    outcomes = {item["requirement"]["code"]: item["outcome"] for item in doc["items"]}
    assert outcomes == {"NFR1": "contradiction", "FR1": "duplicate", "FR9": "new"}
    assert [item["requirement"]["code"] for item in doc["items"]] == ["NFR1", "FR1", "FR9"]
    duplicate = next(item for item in doc["items"] if item["requirement"]["code"] == "FR1")
    assert duplicate["links"][0]["other"]["filename"] == "urs.md" and duplicate["links"][0]["other"]["code"] == "FR1"
    assert duplicate["reviewed"] is False

    links = signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"]
    ids = {row["id"]: row for row in signed_in.get(f"/api/projects/{project_id}/requirements").json()["requirements"]}
    assert all(ids[link["source_id"]]["document_id"] != ids[link["target_id"]]["document_id"] for link in links)

    link = duplicate["links"][0]["link"]
    keep_base = "keep_source" if ids[link["source_id"]]["document_id"] == base["id"] else "keep_target"
    assert signed_in.patch(f"/api/projects/{project_id}/requirements/links/{link['id']}", json={"resolution": keep_base}).status_code == 200
    doc = review(signed_in, project_id)["documents"][0]
    assert doc["reviewed"] == 2
    assert next(item for item in doc["items"] if item["requirement"]["code"] == "FR1")["requirement"]["status"] == "superseded"

    pending = signed_in.get(f"/api/projects/{project_id}/requirements/changes").json()
    assert pending["counts"]["decisions"] == 1 and pending["counts"]["requirements"] == 3


def test_document_roles_can_be_changed_and_only_matter_for_requirement_projects(signed_in, link_model, concept_model):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "urs.md", SRS_BASE, role="update")
    assert doc["role"] == "update"
    assert [entry["label"] for entry in versions(signed_in, project_id)] == ["urs.md analysed"]
    changed = signed_in.patch(f"/api/projects/{project_id}/documents/{doc['id']}", json={"role": "base"})
    assert changed.status_code == 200 and changed.json()["role"] == "base"
    assert signed_in.patch(f"/api/projects/{project_id}/documents/{doc['id']}", json={"role": "sideways"}).status_code == 422
    assert signed_in.patch(f"/api/projects/{project_id}/documents/999999", json={"role": "base"}).status_code == 404
    assert review(signed_in, project_id)["base"][0]["document_id"] == doc["id"]

    academic = create_project(signed_in, expert="academic")
    notes = upload(signed_in, academic, "notes.md", SRS_BASE, role="base")
    assert notes["role"] == "update"
    assert signed_in.patch(f"/api/projects/{academic}/documents/{notes['id']}", json={"role": "base"}).status_code == 400


def test_the_first_batch_waits_for_every_file_before_version_one(signed_in, link_model):
    project_id = create_project(signed_in)
    first = upload(signed_in, project_id, "payments.md", SRS_BASE)
    assert first["role"] == "base"
    assert [entry["label"] for entry in versions(signed_in, project_id)] == ["Base: payments.md"]
    later = upload(signed_in, project_id, "addendum.md", SRS_UPDATE)
    assert later["role"] == "update"
    assert [doc["filename"] for doc in review(signed_in, project_id)["base"]] == ["payments.md"]
    assert [doc["filename"] for doc in review(signed_in, project_id)["documents"]] == ["addendum.md"]
    assert signed_in.post(f"/api/projects/{project_id}/documents", files={"file": ("x.md", io.BytesIO(b"# x"), "text/markdown")}, data={"role": "sideways"}).status_code == 422
