import csv
import io
import json

SRS = b"""# Payments SRS

## FR1 - Card payment

Priority: High

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.
"""
ADDENDUM = b"""# Addendum

## NFR1 - Payment response time

The system shall confirm a payment within five seconds.
"""


def create_project(client, title: str = "Payments, v2", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def test_requirements_and_relations_can_be_exported(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    upload(signed_in, project_id, "addendum.md", ADDENDUM)
    signed_in.post(f"/api/projects/{project_id}/requirements/notes", json={"text": "Receipts are emailed after payment.", "kind": "business_rule"})

    exported = signed_in.get(f"/api/projects/{project_id}/requirements/export")

    assert exported.status_code == 200, exported.text
    assert exported.headers["content-disposition"] == 'attachment; filename="payments-v2-requirements.json"'
    body = exported.json()
    assert body["project"]["title"] == "Payments, v2"
    assert body["exported_at"]
    assert [(row["code"], row["kind"], row["source"], row["filename"]) for row in body["requirements"]] == [
        ("FR1", "functional", "document", "payments.md"),
        ("NFR1", "non_functional", "document", "payments.md"),
        ("NFR1", "non_functional", "document", "addendum.md"),
        ("", "business_rule", "note", ""),
    ]
    assert all({"id", "title", "text", "priority", "feature", "chunk_ids"} <= set(row) for row in body["requirements"])
    assert [link["relation"] for link in body["links"]] == ["contradiction"]
    assert {"source_id", "target_id", "explanation"} <= set(body["links"][0])

    sheet = signed_in.get(f"/api/projects/{project_id}/requirements/export?format=csv")
    assert sheet.headers["content-type"].startswith("text/csv")
    assert sheet.headers["content-disposition"] == 'attachment; filename="payments-v2-requirements.csv"'
    rows = list(csv.DictReader(io.StringIO(sheet.text)))
    assert [row["code"] for row in rows] == ["FR1", "NFR1", "NFR1", ""]
    assert rows[0]["text"] == "The system shall let a customer pay an order with a credit card."
    assert rows[1]["chunk_ids"] and rows[3]["chunk_ids"] == ""

    links = signed_in.get(f"/api/projects/{project_id}/requirements/export?format=links-csv")
    assert links.headers["content-disposition"] == 'attachment; filename="payments-v2-relations.csv"'
    link_rows = list(csv.DictReader(io.StringIO(links.text)))
    assert [(row["source_code"], row["target_code"], row["relation"]) for row in link_rows] == [("NFR1", "NFR1", "contradiction")]
    assert link_rows[0]["explanation"]


def test_export_is_private_and_validated(signed_in, other_user):
    project_id = create_project(signed_in)
    assert signed_in.get(f"/api/projects/{project_id}/requirements/export?format=xml").status_code == 422
    assert json.loads(signed_in.get(f"/api/projects/{project_id}/requirements/export").text)["requirements"] == []

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/export").status_code == 404
