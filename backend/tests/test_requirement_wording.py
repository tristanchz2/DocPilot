import io

from app.services.requirements.requirement_wording_service import lint_requirement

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


def row(text: str, kind: str = "functional") -> dict:
    return {"text": text, "kind": kind}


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
    assert rules("The system shall support many users.", kind="non_functional") == ["vague", "unmeasured"]


def test_inline_hints_are_served_with_the_requirements(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "payments.md", SRS)

    response = signed_in.get(f"/api/projects/{project_id}/requirements")

    assert response.status_code == 200, response.text
    requirements = response.json()["requirements"]
    assert [[issue["rule"] for issue in item["wording"]] for item in requirements] == [["unmeasured"], []]

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/requirements").status_code == 404
