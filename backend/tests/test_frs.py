"""The dedicated FR surface.

Functional requirements are extracted from uploaded documents as drafts and confirmed
on the FR panel; only confirmed FRs are matched against rules. There is no separate
import — a document is the single way in.
"""
import io

SRS = b"""# Payments SRS

## FR1 - Checkout

The system shall complete the checkout.

## NFR1 - Checkout

The checkout shall complete within two seconds.

## BR1 - Refund window

A refund is allowed within 14 days of purchase.
"""

RULES_ONLY = b"""# Payments SRS

## NFR1 - Checkout

The checkout shall complete within two seconds.

## BR1 - Refund window

A refund is allowed within 14 days of purchase.
"""


def create_project(client, expert="requirement", title="Payments"):
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id, body=SRS, filename="srs.md"):
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(body), "text/markdown")},
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]


def frs(client, project_id):
    response = client.get(f"/api/projects/{project_id}/frs")
    assert response.status_code == 200, response.text
    return response.json()


def rules_for(client, project_id, fr_id):
    response = client.get(f"/api/projects/{project_id}/requirements/{fr_id}/rules")
    assert response.status_code == 200, response.text
    return response.json()


def test_documents_produce_functional_drafts_alongside_rules(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)

    listed = frs(signed_in, project_id)
    assert listed["counts"] == {"total": 1, "draft": 1, "confirmed": 0}
    assert [(row["code"], row["kind"], row["confirmed_at"]) for row in listed["frs"]] == [("FR1", "functional", None)]

    # Draft FRs stay out of the committed requirement list; the rules are there.
    rules = signed_in.get(f"/api/projects/{project_id}/requirements").json()["requirements"]
    assert [(row["code"], row["kind"]) for row in rules] == [
        ("NFR1", "non_functional"),
        ("BR1", "business_rule"),
    ]


def test_a_draft_can_be_edited_and_deleted(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr = frs(signed_in, project_id)["frs"][0]

    patched = signed_in.patch(
        f"/api/projects/{project_id}/frs/{fr['id']}",
        json={"text": "The system shall complete the checkout with a saved card.", "code": "FR9", "priority": "Must"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["code"] == "FR9" and patched.json()["priority"] == "Must"
    assert patched.json()["confirmed_at"] is None

    assert signed_in.delete(f"/api/projects/{project_id}/frs/{fr['id']}").status_code == 204
    assert frs(signed_in, project_id)["counts"]["total"] == 0


def test_drafts_are_not_matched_until_confirmed(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)  # FR1 draft + NFR1 + BR1
    fr = frs(signed_in, project_id)["frs"][0]

    assert rules_for(signed_in, project_id, fr["id"])["rules"] == []
    assert frs(signed_in, project_id)["pending"] == 0

    confirmed = signed_in.post(f"/api/projects/{project_id}/frs/confirm", json={"ids": [fr["id"]]})
    assert confirmed.status_code == 202, confirmed.text
    assert confirmed.json()["confirmed"] == 1

    body = rules_for(signed_in, project_id, fr["id"])
    assert [link["rule"]["code"] for link in body["rules"]] == ["NFR1"]

    listed = frs(signed_in, project_id)
    assert listed["counts"] == {"total": 1, "draft": 0, "confirmed": 1}
    assert listed["frs"][0]["rule_count"] == 1


def test_new_rules_attach_to_already_confirmed_frs(signed_in, fr_factory):
    project_id = create_project(signed_in)
    fr = fr_factory(signed_in, project_id, [{"code": "FR1", "text": "The system shall complete the checkout.", "feature": "Checkout"}])[0]
    assert rules_for(signed_in, project_id, fr["id"])["rules"] == []

    # A document uploaded afterwards contributes a rule that shares the FR's wording.
    upload(signed_in, project_id, RULES_ONLY)

    body = rules_for(signed_in, project_id, fr["id"])
    assert [link["rule"]["code"] for link in body["rules"]] == ["NFR1"]


def test_reanalysing_a_document_preserves_confirmed_frs(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id)
    fr = frs(signed_in, project_id)["frs"][0]
    signed_in.post(f"/api/projects/{project_id}/frs/confirm", json={"ids": [fr["id"]]})

    assert signed_in.post(
        f"/api/projects/{project_id}/requirements/analyse", json={"document_ids": [doc["id"]]}
    ).status_code == 202

    listed = frs(signed_in, project_id)
    assert listed["counts"] == {"total": 1, "draft": 0, "confirmed": 1}
    assert listed["frs"][0]["id"] == fr["id"]
    assert listed["frs"][0]["confirmed_at"] is not None


def test_the_template_import_surface_is_gone(signed_in):
    project_id = create_project(signed_in)
    assert signed_in.get(f"/api/projects/{project_id}/frs/template").status_code in (404, 405)
    assert signed_in.post(
        f"/api/projects/{project_id}/frs/import",
        files={"file": ("frs.csv", io.BytesIO(b"code,text\nFR1,x\n"), "text/csv")},
    ).status_code in (404, 405)
    assert signed_in.post(f"/api/projects/{project_id}/frs", json={"text": "The system shall do a thing."}).status_code == 405


def test_the_fr_surface_is_only_for_requirement_projects(signed_in):
    project_id = create_project(signed_in, expert="basic")
    assert signed_in.get(f"/api/projects/{project_id}/frs").status_code == 400
    assert signed_in.post(f"/api/projects/{project_id}/frs/confirm").status_code == 400


def test_toggle_fr_completed(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr = frs(signed_in, project_id)["frs"][0]
    assert fr["completed"] is False
    assert fr["completed_at"] is None

    # Mark completed
    res = signed_in.patch(f"/api/projects/{project_id}/frs/{fr['id']}", json={"completed": True})
    assert res.status_code == 200
    updated = res.json()
    assert updated["completed"] is True
    assert updated["completed_at"] is not None

    # Check listed
    listed = frs(signed_in, project_id)["frs"][0]
    assert listed["completed"] is True
    assert listed["completed_at"] is not None

    # Mark incomplete
    res2 = signed_in.patch(f"/api/projects/{project_id}/frs/{fr['id']}", json={"completed": False})
    assert res2.status_code == 200
    assert res2.json()["completed"] is False
    assert res2.json()["completed_at"] is None
