import io
import json

import pytest

from app.services.requirements.requirement_link_service import RequirementLinkError, build_prompt, lexical_neighbours, parse_reply

SRS_A = b"""# Payments SRS

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## NFR1 - Checkout latency

The system shall confirm a payment within two seconds.

## BR1 - Refund window

Refunds are allowed only within 14 days of purchase.
"""

SRS_B = b"""# Payments addendum

## NFR1 - Payment response time

The system shall confirm a payment within five seconds.

## BR1 - Refund window

Refunds are allowed only within 14 days of purchase.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def requirements(client, project_id: int) -> dict[tuple[str, str], dict]:
    rows = client.get(f"/api/projects/{project_id}/requirements").json()["requirements"]
    return {(row["filename"], row["code"]): row for row in rows}


def links(client, project_id: int) -> dict:
    response = client.get(f"/api/projects/{project_id}/requirements/links")
    assert response.status_code == 200, response.text
    return response.json()


def analyse(client, project_id: int, **body):
    return client.post(f"/api/projects/{project_id}/requirements/links/analyse", json=body or None)


def test_relations_are_found_across_files_once_the_project_is_idle(signed_in, link_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    assert links(signed_in, project_id) == {"links": [], "pending": 0, "running": False, "error": ""}
    assert len(link_model.calls) == 1
    assert link_model.calls[0].startswith("Classify each pair.\n\n<pair ")

    upload(signed_in, project_id, "addendum.md", SRS_B)

    named = requirements(signed_in, project_id)
    found = links(signed_in, project_id)
    assert found["pending"] == 0 and found["running"] is False and found["error"] == ""
    by_relation = {(link["relation"]): link for link in found["links"]}
    assert set(by_relation) == {"duplicate", "contradiction"}
    duplicate = by_relation["duplicate"]
    assert {duplicate["source_id"], duplicate["target_id"]} == {named[("payments.md", "BR1")]["id"], named[("addendum.md", "BR1")]["id"]}
    contradiction = by_relation["contradiction"]
    assert {contradiction["source_id"], contradiction["target_id"]} == {named[("payments.md", "NFR1")]["id"], named[("addendum.md", "NFR1")]["id"]}
    assert "within two seconds" in contradiction["explanation"] and "within five seconds" in contradiction["explanation"]
    assert len(link_model.calls) == 2


def test_relations_can_be_rechecked_and_go_when_a_document_takes_its_requirements_with_it(signed_in, link_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    addendum = upload(signed_in, project_id, "addendum.md", SRS_B)
    assert len(links(signed_in, project_id)["links"]) == 2
    calls_before = len(link_model.calls)

    nothing = analyse(signed_in, project_id)
    assert nothing.status_code == 202
    assert len(link_model.calls) == calls_before

    forced = analyse(signed_in, project_id, force=True)
    assert forced.status_code == 202
    assert forced.json()["running"] is True
    assert len(link_model.calls) > calls_before
    rechecked = links(signed_in, project_id)
    assert rechecked["running"] is False
    assert sorted(link["relation"] for link in rechecked["links"]) == ["contradiction", "duplicate"]

    assert signed_in.delete(
        f"/api/projects/{project_id}/documents/{addendum['id']}",
        params={"delete_rules": "true", "delete_frs": "true"},
    ).status_code == 204
    assert links(signed_in, project_id)["links"] == []


def test_a_contradiction_can_be_decided_and_the_decision_survives_a_recheck(signed_in, link_model, ask_model, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    upload(signed_in, project_id, "addendum.md", SRS_B)
    contradiction = next(link for link in links(signed_in, project_id)["links"] if link["relation"] == "contradiction")
    assert contradiction["resolution"] == "" and contradiction["resolved_at"] is None

    decided = signed_in.patch(f"/api/projects/{project_id}/requirements/links/{contradiction['id']}", json={"resolution": "keep_target", "note": "Five seconds was agreed with finance."})

    assert decided.status_code == 200, decided.text
    assert decided.json()["resolution"] == "keep_target" and decided.json()["resolution_note"] == "Five seconds was agreed with finance." and decided.json()["resolved_at"]
    assert signed_in.patch(f"/api/projects/{project_id}/requirements/links/{contradiction['id']}", json={"resolution": "maybe"}).status_code == 422

    rows = {row["id"]: row for row in signed_in.get(f"/api/projects/{project_id}/requirements").json()["requirements"]}
    assert rows[contradiction["source_id"]]["status"] == "superseded" and rows[contradiction["source_id"]]["superseded_by"] == contradiction["target_id"]
    assert rows[contradiction["target_id"]]["status"] == "active"
    assert sum(1 for row in rows.values() if row["status"] == "active") == 3

    assert analyse(signed_in, project_id, force=True).status_code == 202
    status = links(signed_in, project_id)
    assert status["pending"] == 0
    rechecked = status["links"]
    kept = next(link for link in rechecked if link["relation"] == "contradiction")
    rows = {row["id"]: row for row in signed_in.get(f"/api/projects/{project_id}/requirements").json()["requirements"]}
    assert rows[kept["source_id"]]["status"] == "superseded"
    assert kept["resolution"] == "keep_target" and kept["resolution_note"] == "Five seconds was agreed with finance."
    assert next(link for link in rechecked if link["relation"] == "duplicate")["resolution"] == ""

    signed_in.post(f"/api/projects/{project_id}/requirements/ask", json={"question": "How fast must a payment be confirmed?"})
    prompt = ask_model.calls[-1]
    assert "Decisions:" in prompt and "is superseded (Five seconds was agreed with finance.)" in prompt
    assert rows[kept["source_id"]]["text"] not in prompt and rows[kept["target_id"]]["text"] in prompt

    reopened = signed_in.patch(f"/api/projects/{project_id}/requirements/links/{kept['id']}", json={"resolution": ""})
    assert reopened.json()["resolution"] == "" and reopened.json()["resolution_note"] == "" and reopened.json()["resolved_at"] is None
    rows = signed_in.get(f"/api/projects/{project_id}/requirements").json()["requirements"]
    assert all(row["status"] == "active" and row["superseded_by"] is None for row in rows)

    other_user()

    assert signed_in.patch(f"/api/projects/{project_id}/requirements/links/{kept['id']}", json={"resolution": "both"}).status_code == 404


def test_similar_wording_suggests_requirements_that_are_not_linked_yet(signed_in, link_model, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    upload(signed_in, project_id, "addendum.md", SRS_B)
    named = requirements(signed_in, project_id)
    note = signed_in.post(f"/api/projects/{project_id}/requirements/notes", json={"text": "Refund requests are allowed only within 14 days of the purchase date.", "kind": "business_rule"}).json()["requirement"]
    refund = named[("payments.md", "BR1")]["id"]

    similar = signed_in.get(f"/api/projects/{project_id}/requirements/{refund}/similar")
    assert similar.status_code == 200, similar.text
    assert [row["id"] for row in similar.json()] == [note["id"]]
    assert signed_in.get(f"/api/projects/{project_id}/requirements/999999/similar").status_code == 404

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/{refund}/similar").status_code == 404


def test_open_relations_of_a_superseded_requirement_are_set_aside_with_it(signed_in, link_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    upload(signed_in, project_id, "addendum.md", SRS_B)
    named = requirements(signed_in, project_id)
    note = signed_in.post(
        f"/api/projects/{project_id}/requirements/notes",
        json={"text": "The system shall confirm a payment within five seconds.", "kind": "non_functional"},
    ).json()["requirement"]
    found = links(signed_in, project_id)["links"]
    slow = named[("payments.md", "NFR1")]["id"]
    fast = named[("addendum.md", "NFR1")]["id"]
    touching_note = [link for link in found if note["id"] in (link["source_id"], link["target_id"])]
    assert sorted(link["relation"] for link in touching_note) == ["contradiction", "duplicate"]
    between = next(link for link in found if {link["source_id"], link["target_id"]} == {slow, fast})

    keep_fast = "keep_target" if between["target_id"] == fast else "keep_source"
    assert signed_in.patch(f"/api/projects/{project_id}/requirements/links/{between['id']}", json={"resolution": keep_fast}).status_code == 200

    shown = links(signed_in, project_id)["links"]
    assert [link["id"] for link in shown if link["id"] == between["id"]] == [between["id"]]
    assert all(slow not in (link["source_id"], link["target_id"]) or link["id"] == between["id"] for link in shown)
    assert sum(1 for link in shown if note["id"] in (link["source_id"], link["target_id"])) == 1

    assert signed_in.patch(f"/api/projects/{project_id}/requirements/links/{between['id']}", json={"resolution": ""}).status_code == 200
    assert len(links(signed_in, project_id)["links"]) == len(found)


def test_model_problems_are_reported_and_retried(signed_in, link_model):
    project_id = create_project(signed_in)
    link_model.error = "model offline"

    upload(signed_in, project_id, "payments.md", SRS_A)

    status = links(signed_in, project_id)
    assert status["pending"] == 2
    assert status["error"] == "model offline"
    assert status["links"] == []

    link_model.error = None
    assert analyse(signed_in, project_id).status_code == 202
    status = links(signed_in, project_id)
    assert status["pending"] == 0 and status["error"] == ""

    link_model.replies = ["Not JSON", "Still not JSON"]
    assert analyse(signed_in, project_id, force=True).status_code == 202
    assert "usable requirement relation JSON" in links(signed_in, project_id)["error"]


def test_links_are_private_and_only_for_requirement_projects(signed_in, other_user):
    academic = create_project(signed_in, "Lectures", "academic")
    assert analyse(signed_in, academic).status_code == 400
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/links").status_code == 404
    assert analyse(signed_in, project_id).status_code == 404


def test_replies_are_cleaned_before_they_reach_the_database():
    allowed = {(1, 2), (3, 4), (5, 6)}
    reply = json.dumps({"pairs": [
        {"a": 2, "b": 1, "relation": "Contradiction", "explanation": "  Two seconds   versus five. "},
        {"a": 1, "b": 2, "relation": "duplicate", "explanation": "ignored repeat"},
        {"a": 4, "b": 3, "relation": "refinement", "explanation": "4 narrows 3"},
        {"a": 5, "b": 6, "relation": "consistent", "explanation": ""},
        {"a": 7, "b": 8, "relation": "contradiction", "explanation": "not a candidate"},
        {"a": 5, "b": 6, "relation": "weird", "explanation": ""},
    ]})

    assert parse_reply(reply, allowed) == [
        {"source_id": 1, "target_id": 2, "relation": "contradiction", "needs_reconcile": False, "explanation": "Two seconds versus five."},
        {"source_id": 4, "target_id": 3, "relation": "refinement", "needs_reconcile": False, "explanation": "4 narrows 3"},
    ]


def test_reconcile_marks_value_and_parameter_mismatches_even_when_one_is_stricter():
    allowed = {(1, 2), (3, 4), (5, 6)}
    reply = json.dumps({"pairs": [
        {"a": 1, "b": 2, "relation": "refinement", "reconcile": True, "explanation": "30 ms versus 50 ms for the same response."},
        {"a": 3, "b": 4, "relation": "contradiction", "reconcile": True, "explanation": "Five parameters versus four for the same endpoint."},
        {"a": 5, "b": 6, "relation": "duplicate", "reconcile": True, "explanation": "Same statement."},
    ]})

    assert parse_reply(reply, allowed) == [
        {"source_id": 1, "target_id": 2, "relation": "refinement", "needs_reconcile": True, "explanation": "30 ms versus 50 ms for the same response."},
        {"source_id": 3, "target_id": 4, "relation": "contradiction", "needs_reconcile": True, "explanation": "Five parameters versus four for the same endpoint."},
        {"source_id": 5, "target_id": 6, "relation": "duplicate", "needs_reconcile": False, "explanation": "Same statement."},
    ]


@pytest.mark.parametrize("text", ["Sure!", '{"pairs": "nope"}', '{"pairs": [{"a": "x"}]}'])
def test_replies_that_are_not_link_json_are_rejected(text):
    with pytest.raises(RequirementLinkError):
        parse_reply(text, {(1, 2)})


def test_functional_requirements_are_not_compared_with_each_other(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    created = fr_factory(signed_in, project_id, [
        {"code": "FR1", "text": "The system shall charge the customer's card.", "feature": "Checkout"},
        {"code": "FR2", "text": "The system shall charge the customer's card.", "feature": "Checkout"},
    ])
    fr_ids = {row["id"] for row in created}
    found = links(signed_in, project_id)["links"]
    assert all(not ({link["source_id"], link["target_id"]} <= fr_ids) for link in found)


def test_confirmed_functional_requirements_are_not_queued_for_relation_analysis(signed_in, fr_factory):
    from app import database

    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS_A)
    fr_factory(signed_in, project_id, [{"code": "FR1", "text": "The system shall charge the customer's card.", "feature": "Checkout"}])

    # Even a confirmed FR that has never been through relation analysis is not queued:
    # relations are a rule-to-rule concern now.
    with database.connect() as connection:
        connection.execute(
            "UPDATE requirements SET analysed_at = NULL WHERE project_id = %s AND kind = 'functional'",
            (project_id,),
        )
    assert database.count_unanalysed_requirements(project_id) == 0


def test_deterministic_keys_normalise_features_endpoints_and_metrics():
    from app.services.requirements.requirement_link_service import endpoint_keys, metric_values, normalise_feature

    assert normalise_feature("Payments") == normalise_feature("Payment") == "payment"
    assert endpoint_keys("**Operation:** `POST /v1/orders/{orderId}/returns`") == {"/v1/orders/{param}/returns"}
    assert endpoint_keys("Call /v1/auth/login before payment.") == {"/v1/auth/login"}
    assert metric_values("Checkout shall respond within 30 ms.")["duration"] == 30
    assert metric_values("Checkout shall respond within two seconds.")["duration"] == 2000
    assert metric_values("Page size shall be at most 100 MB.")["size"] == 100 * 1024 * 1024


def test_fr_rule_conflicts_are_deterministic():
    from app.services.requirements.requirement_link_service import fr_rule_conflict

    assert fr_rule_conflict("The checkout shall respond within 30 ms.", "The checkout shall respond within 50 ms.")
    assert fr_rule_conflict("POST /v1/orders accepts 5 parameters.", "POST /v1/orders accepts 4 parameters.")
    assert fr_rule_conflict("The checkout shall respond within 30 ms.", "The checkout shall respond within 30 ms.") is None
    assert fr_rule_conflict("Cache entries expire after 30 s.", "Page size is at most 30 MB.") is None
    # A response payload size is not a response time, even though both mention "response".
    assert fr_rule_conflict("The response payload shall not exceed 5 MB.", "The response shall arrive within 50 ms.") is None


def test_forced_pairs_reach_rules_the_neighbour_cap_would_miss():
    from app.services.requirements.requirement_link_service import forced_pairs

    endpoint_rows = [
        {"id": 1, "kind": "non_functional", "feature": "Orders", "text": "POST /v1/orders must accept 5 parameters."},
        {"id": 2, "kind": "non_functional", "feature": "Other", "text": "POST /v1/orders must accept 4 parameters."},
        {"id": 3, "kind": "non_functional", "feature": "Other", "text": "Nothing in common here."},
    ]
    assert forced_pairs([endpoint_rows[0]], endpoint_rows) == {(1, 2): (1, 2)}

    metric_rows = [
        {"id": 4, "kind": "non_functional", "feature": "A", "text": "Checkout shall respond within 30 ms."},
        {"id": 5, "kind": "non_functional", "feature": "B", "text": "Checkout shall respond within 50 ms."},
        {"id": 6, "kind": "non_functional", "feature": "C", "text": "Checkout shall respond within 30 ms."},
    ]
    assert forced_pairs([metric_rows[0]], metric_rows) == {(4, 5): (4, 5)}

    feature_rows = [
        {"id": 7, "kind": "non_functional", "feature": "Payments", "text": "The gateway shall be audited."},
        {"id": 8, "kind": "non_functional", "feature": "Payment", "text": "The gateway shall keep an audit trail."},
    ]
    assert forced_pairs([feature_rows[0]], feature_rows) == {(7, 8): (7, 8)}


def test_prompts_and_lexical_neighbours():
    rows = [
        {"id": 1, "code": "NFR1", "filename": "a.md", "text": "The system shall confirm a payment within two seconds.", "feature": ""},
        {"id": 2, "code": "", "filename": "b.md", "text": "The system shall confirm a payment within five seconds.", "feature": ""},
        {"id": 3, "code": "BR1", "filename": "a.md", "text": "Refunds are allowed only within 14 days of purchase.", "feature": ""},
        {"id": 4, "code": "FR9", "filename": "a.md", "text": "Nothing in common here.", "feature": ""},
    ]

    assert lexical_neighbours(rows[0], rows, 3) == [2, 3]
    assert build_prompt([(rows[0], rows[1])]) == (
        "Classify each pair.\n\n"
        '<pair a="1" b="2">\n'
        '<requirement id="1" code="NFR1" file="a.md">\nThe system shall confirm a payment within two seconds.\n</requirement>\n'
        '<requirement id="2" file="b.md">\nThe system shall confirm a payment within five seconds.\n</requirement>\n'
        "</pair>"
    )
