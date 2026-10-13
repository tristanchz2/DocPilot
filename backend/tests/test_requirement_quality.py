import io
import json

import pytest

from app.services.requirement_quality_service import QuestionsError, lint_requirement, parse_questions, quality_report

SRS = b"""# Payments SRS

## FR1 - Card payment

The system shall let a customer pay an order with a credit card.

## FR2 - Fast checkout

The checkout should be fast and user-friendly.

## NFR1 - Availability

The system shall be highly available.

## NFR2 - Checkout latency

The system shall confirm a payment within two seconds.
"""


def create_project(client, title: str = "Payments", expert: str = "requirement") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def row(text: str, kind: str = "functional", feature: str = "Checkout", code: str = "FR1") -> dict:
    return {"id": 1, "code": code, "title": "T", "text": text, "kind": kind, "feature": feature}


def rules(text: str, **kwargs) -> list[str]:
    return [issue["rule"] for issue in lint_requirement(row(text, **kwargs))]


def test_rules_flag_vague_unmeasured_weak_compound_and_passive_wording():
    assert rules("The system shall let a customer pay an order with a credit card.") == []
    vague = lint_requirement(row("The checkout should be fast and user-friendly."))
    assert [issue["rule"] for issue in vague] == ["vague", "weak"]
    assert vague[0]["words"] == ["fast", "user-friendly"]
    assert rules("The system shall be highly available.", kind="non_functional") == ["unmeasured"]
    assert rules("The system shall be available 99.5% of the time.", kind="non_functional") == []
    assert rules("The web interface shall meet WCAG 2.1 level AA.", kind="non_functional") == []
    assert rules("Receipts emailed after payment.") == ["no_obligation"]
    assert rules("The system shall log the user in and the system shall show the dashboard.") == ["compound"]
    assert rules("Infringements are recorded with a photo.") == ["passive"]
    assert rules("Infringements are recorded by the officer with a photo.") == []
    assert rules("The system shall email a receipt.", feature="") == ["no_feature"]
    assert rules("The system shall support many users.", kind="non_functional") == ["vague", "unmeasured"]


def test_the_report_counts_rules_and_scores_the_set():
    rows = [
        {**row("The system shall let a customer pay an order with a credit card."), "id": 1},
        {**row("The checkout should be fast.", code="FR2"), "id": 2},
        {**row("The system shall be highly available.", kind="non_functional", code="NFR1"), "id": 3},
        {**row("The system shall confirm a payment within two seconds.", kind="non_functional", code="NFR2"), "id": 4},
    ]

    report = quality_report(rows)

    assert (report["checked"], report["flagged"]) == (4, 2)
    assert report["by_rule"] == {"vague": 1, "weak": 1, "unmeasured": 1}
    assert report["score"] == 25
    assert [item["code"] for item in report["items"]] == ["FR2", "NFR1"]
    assert quality_report([])["score"] == 100


def test_quality_is_served_for_the_project(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)

    response = signed_in.get(f"/api/projects/{project_id}/requirements/quality")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["checked"] == 4 and body["flagged"] == 2
    assert {item["code"]: [issue["rule"] for issue in item["issues"]] for item in body["items"]} == {"FR2": ["vague", "weak"], "NFR1": ["unmeasured"]}
    assert body["items"][0]["requirement_id"] and body["items"][0]["feature"] == "Fast checkout"

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements/quality").status_code == 404


def test_stakeholder_questions_come_from_the_feature_and_its_issues(signed_in, question_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)

    response = signed_in.post(f"/api/projects/{project_id}/requirements/questions", json={"feature": "Fast checkout"})

    assert response.status_code == 200, response.text
    questions = response.json()["questions"]
    assert questions == [{"question": "What does fast mean for FR2?", "about": "FR2", "why": "Sets a measurable target."}]
    prompt = question_model.calls[0]
    assert prompt.startswith("Feature: Fast checkout\n\nRequirements:\n- FR2 [functional]: The checkout should be fast and user-friendly.")
    assert "issue: Uses words that can't be tested: fast, user-friendly" in prompt
    assert "NFR1" not in prompt

    everything = signed_in.post(f"/api/projects/{project_id}/requirements/questions", json={})
    assert everything.status_code == 200
    assert "Feature: the whole specification" in question_model.calls[1] and "NFR1" in question_model.calls[1]
    assert signed_in.post(f"/api/projects/{project_id}/requirements/questions", json={"feature": "Nowhere"}).status_code == 400
    question_model.error = "model offline"
    assert signed_in.post(f"/api/projects/{project_id}/requirements/questions", json={}).json()["detail"] == "model offline"


def test_question_replies_are_cleaned():
    reply = json.dumps({"questions": [
        {"question": "  What does   fast mean? ", "about": "fr2", "why": " Sets a target "},
        {"question": "What does fast mean?", "about": "FR2", "why": "repeat"},
        {"question": "", "about": "", "why": ""},
        {"question": "Which users?", "about": "FR9", "why": ""},
    ]})

    assert parse_questions(reply, {"FR2"}) == [
        {"question": "What does fast mean?", "about": "FR2", "why": "Sets a target"},
        {"question": "Which users?", "about": "", "why": ""},
    ]
    with pytest.raises(QuestionsError):
        parse_questions("nope", set())
