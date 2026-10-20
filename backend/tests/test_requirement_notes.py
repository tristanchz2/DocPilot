import io

SRS = b"""# Payments SRS

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def listing(client, project_id: int) -> dict:
    return client.get(f"/api/projects/{project_id}/requirements").json()


def add_note(client, project_id: int, text: str, **body):
    return client.post(f"/api/projects/{project_id}/requirements/notes", json={"text": text, **body})


def test_a_note_is_checked_against_the_existing_requirements(signed_in, link_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    latency = next(row for row in listing(signed_in, project_id)["requirements"] if row["code"] == "NFR1")
    calls_before = len(link_model.calls)

    response = add_note(signed_in, project_id, "The system shall confirm a payment within five seconds.", kind="non_functional")

    assert response.status_code == 201, response.text
    body = response.json()
    note = body["requirement"]
    assert note["source"] == "note"
    assert note["document_id"] is None
    assert note["filename"] == ""
    assert note["title"] == "The system shall confirm a payment within five seconds"
    assert note["kind"] == "non_functional" and "feature" not in note and note["chunk_ids"] == []
    assert body["checked"] is True and body["error"] == ""
    assert [(link["relation"], {link["source_id"], link["target_id"]}) for link in body["links"]] == [("contradiction", {note["id"], latency["id"]})]
    assert len(link_model.calls) == calls_before + 1

    rows = listing(signed_in, project_id)["requirements"]
    assert [row["source"] for row in rows] == ["document", "note"]
    found = signed_in.get(f"/api/projects/{project_id}/requirements/links").json()
    assert found["pending"] == 0
    assert len(found["links"]) == 1
    assert signed_in.get(f"/api/projects/{project_id}/requirements/{note['id']}/chunks").json() == []


def test_a_note_can_be_rolled_back(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    note = add_note(signed_in, project_id, "The system shall confirm a payment within five seconds.", kind="non_functional").json()["requirement"]
    assert len(signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"]) == 1

    assert signed_in.delete(f"/api/projects/{project_id}/requirements/notes/{note['id']}").status_code == 204

    assert all(row["source"] == "document" for row in listing(signed_in, project_id)["requirements"])
    assert signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"] == []
    assert signed_in.delete(f"/api/projects/{project_id}/requirements/notes/{note['id']}").status_code == 404


def test_notes_that_fit_are_kept_quietly_and_survive_file_deletion(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "payments.md", SRS)

    body = add_note(signed_in, project_id, "Receipts are emailed after every successful payment.", title="Receipts", code="N-1", kind="Business Rule").json()

    assert body["links"] == [] and body["checked"] is True
    assert body["requirement"]["title"] == "Receipts" and body["requirement"]["code"] == "N-1" and body["requirement"]["kind"] == "business_rule"
    assert signed_in.delete(f"/api/projects/{project_id}/documents/{doc['id']}", params={"delete_rules": "true"}).status_code == 204
    rows = listing(signed_in, project_id)["requirements"]
    assert [row["code"] for row in rows] == ["N-1"]


def test_a_note_is_saved_even_when_the_check_fails(signed_in, link_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    link_model.error = "model offline"

    body = add_note(signed_in, project_id, "The system shall confirm a payment within five seconds.", kind="non_functional").json()

    assert body["checked"] is False and body["error"] == "model offline" and body["links"] == []
    assert signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["pending"] == 1


def test_notes_feed_the_requirement_chat(signed_in, ask_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)
    note = add_note(signed_in, project_id, "Vouchers can be redeemed at checkout.").json()["requirement"]

    response = signed_in.post(f"/api/projects/{project_id}/requirements/ask", json={"question": "How do vouchers work?"})

    assert response.status_code == 200, response.text
    assert [row["id"] for row in response.json()["requirements"]] == [note["id"]]
    assert 'file="Note"' in ask_model.calls[0]


def test_notes_are_validated_and_private(signed_in, other_user):
    academic = create_project(signed_in, "Lectures", "academic")
    assert add_note(signed_in, academic, "Anything").status_code == 400
    project_id = create_project(signed_in)
    assert add_note(signed_in, project_id, "   ").status_code == 422
    assert add_note(signed_in, project_id, "x" * 1201).status_code == 422
    doc_requirement_project = create_project(signed_in, "Other")
    upload(signed_in, doc_requirement_project, "payments.md", SRS)
    extracted = listing(signed_in, doc_requirement_project)["requirements"][0]
    assert signed_in.delete(f"/api/projects/{doc_requirement_project}/requirements/notes/{extracted['id']}").status_code == 404

    other_user()

    assert add_note(signed_in, project_id, "The system shall do things.").status_code == 404
