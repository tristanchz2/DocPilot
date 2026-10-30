import io

GRADIENT = b"# Gradient Descent\n\nGradient descent minimises the loss by stepping against the gradient."
BACKPROP = b"# Backpropagation\n\nBackpropagation computes gradients layer by layer with the chain rule."
TEMPLATE = b"# Mock exam\n\nTime allowed: 45 minutes\n\n## Part A (3 x 1 mark)\n\nChoose one option.\n\n## Part B (10 marks)\n\nEssay, 300 words."

BLUEPRINT = {
    "title": "Week 1 mock",
    "duration_minutes": 30,
    "sections": [
        {"kind": "mcq", "count": 2, "marks": 1, "title": "Part A", "options": 4},
        {"kind": "true_false", "count": 1, "marks": 1},
        {"kind": "short", "count": 1, "marks": 3, "word_limit": 80},
        {"kind": "long", "count": 1, "marks": 5, "instructions": "Use examples."},
    ],
}


def create_project(client) -> int:
    return client.post("/api/projects", json={"title": "Study", "expert": "academic"}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def base(project_id: int) -> str:
    return f"/api/projects/{project_id}/study/assessments"


def create(client, project_id: int, blueprint: dict = BLUEPRINT, **extra) -> dict:
    response = client.post(base(project_id), json={"blueprint": blueprint, **extra})
    assert response.status_code == 201, response.text
    return response.json()


def ready(client, project_id: int, assessment_id: int) -> dict:
    response = client.get(f"{base(project_id)}/{assessment_id}")
    assert response.status_code == 200, response.text
    return response.json()


def test_a_blueprint_becomes_a_graded_mock_assessment(signed_in, assessment_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    upload(signed_in, project_id, "week2.md", BACKPROP)

    created = create(signed_in, project_id)
    assert created["status"] in ("generating", "ready") and created["title"] == "Week 1 mock" and created["source"] == "builder"
    detail = ready(signed_in, project_id, created["id"])
    assert detail["status"] == "ready", detail["error_message"]
    assert detail["question_count"] == 5 and detail["total_marks"] == 11 and detail["duration_minutes"] == 30
    kinds = [question["kind"] for question in detail["questions"]]
    assert kinds == ["mcq", "mcq", "true_false", "short", "long"]
    assert [question["section"] for question in detail["questions"]] == [0, 0, 1, 2, 3]
    assert set(detail["questions"][0]["payload"]) == {"question", "options"} and len(detail["questions"][0]["payload"]["options"]) == 4
    assert set(detail["questions"][2]["payload"]) == {"statement"}
    assert detail["questions"][3]["payload"]["word_limit"] == 80 and "model_answer" not in detail["questions"][3]["payload"]
    assert {question["concept_name"] for question in detail["questions"][:2]} == {"Gradient Descent", "Backpropagation"}
    assert "Section instructions: Use examples." in assessment_model.generation_calls[-1]

    started = signed_in.post(f"{base(project_id)}/{created['id']}/attempts")
    assert started.status_code == 201, started.text
    attempt = started.json()
    assert attempt["status"] == "in_progress" and attempt["deadline"] is not None and attempt["total"] == 11
    assert all("answer" not in question["payload"] for question in attempt["questions"])

    ids = [question["id"] for question in detail["questions"]]
    saved = signed_in.patch(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}", json={"answers": {str(ids[0]): "0"}})
    assert saved.status_code == 200 and saved.json()["answers"] == {str(ids[0]): "0"}

    answers = {str(ids[1]): "2", str(ids[2]): "true", str(ids[3]): "It steps against the gradient.", str(ids[4]): ""}
    submitted = signed_in.post(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}/submit", json={"answers": answers})
    assert submitted.status_code == 200, submitted.text
    result = submitted.json()
    assert result["status"] == "marked" and result["late"] is False and result["marking_error"] == ""
    by_id = {question["id"]: question for question in result["questions"]}
    assert by_id[ids[0]]["correct"] is True and by_id[ids[0]]["awarded"] == 1 and by_id[ids[0]]["payload"]["answer"] == 0
    assert by_id[ids[1]]["correct"] is False and by_id[ids[1]]["awarded"] == 0
    assert by_id[ids[2]]["correct"] is True and by_id[ids[2]]["payload"]["explanation"].startswith("Passage")
    assert by_id[ids[3]]["awarded"] == 3 and by_id[ids[3]]["feedback"] == "Awarded 3 of 3."
    assert by_id[ids[4]]["awarded"] == 0 and by_id[ids[4]]["feedback"] == "No answer was given."
    assert result["score"] == 5 and by_id[ids[3]]["sources"][0]["filename"] in ("week1.md", "week2.md")
    assert by_id[ids[4]]["payload"]["rubric"][0]["marks"] == 2.5

    assert signed_in.post(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}/submit", json={"answers": {}}).status_code == 409
    listed = signed_in.get(base(project_id)).json()
    assert listed[0]["attempts"] == 1 and listed[0]["latest_attempt"]["score"] == 5 and listed[0]["latest_attempt"]["status"] == "marked"
    again = signed_in.get(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}").json()
    assert again["status"] == "marked" and again["score"] == 5


def test_unsupported_questions_are_dropped_and_marking_can_be_retried(signed_in, assessment_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    assessment_model.unsupported = {0}
    created = create(signed_in, project_id, {"sections": [{"kind": "short", "count": 2, "marks": 2}]})
    detail = ready(signed_in, project_id, created["id"])
    assert detail["status"] == "ready" and detail["question_count"] == 1 and detail["dropped"] == 1 and detail["checked"] is True
    assert detail["title"].startswith("Mock assessment")

    attempt = signed_in.post(f"{base(project_id)}/{created['id']}/attempts").json()
    assert attempt["deadline"] is None
    assessment_model.mark_error = "model offline"
    submitted = signed_in.post(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}/submit", json={"answers": {str(detail["questions"][0]["id"]): "Something about the loss."}}).json()
    assert submitted["status"] == "submitted" and submitted["score"] is None and "model offline" in submitted["marking_error"]

    assessment_model.mark_error = None
    marked = signed_in.post(f"{base(project_id)}/{created['id']}/attempts/{attempt['id']}/mark").json()
    assert marked["status"] == "marked" and marked["score"] == 1 and marked["marking_error"] == ""


def test_generation_failures_are_recorded_on_the_assessment(signed_in, assessment_model):
    project_id = create_project(signed_in)
    created = create(signed_in, project_id, {"sections": [{"kind": "mcq", "count": 1}]})
    detail = ready(signed_in, project_id, created["id"])
    assert detail["status"] == "failed" and "no concepts" in detail["error_message"]
    assert signed_in.post(f"{base(project_id)}/{created['id']}/attempts").status_code == 409

    upload(signed_in, project_id, "week1.md", GRADIENT)
    assessment_model.error = "model offline"
    broken = create(signed_in, project_id, {"sections": [{"kind": "mcq", "count": 1}]})
    assert ready(signed_in, project_id, broken["id"])["status"] == "failed"


def test_a_template_is_read_into_a_blueprint_the_user_can_confirm(signed_in, assessment_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    parsed = signed_in.post(f"{base(project_id)}/template", files={"file": ("mock.md", io.BytesIO(TEMPLATE), "text/markdown")})
    assert parsed.status_code == 200, parsed.text
    body = parsed.json()
    assert body["template_name"] == "mock.md" and body["blueprint"]["title"] == "Parsed paper" and body["blueprint"]["duration_minutes"] == 45
    assert [(section["kind"], section["count"], section["marks"]) for section in body["blueprint"]["sections"]] == [("mcq", 3, 1), ("short", 1, 10)]
    assert any("read as short-answer" in note for note in body["notes"]) and "Part B marks were given as a total." in body["notes"]

    created = create(signed_in, project_id, body["blueprint"], source="template", template_name=body["template_name"])
    detail = ready(signed_in, project_id, created["id"])
    assert detail["source"] == "template" and detail["template_name"] == "mock.md" and detail["question_count"] == 4 and detail["total_marks"] == 13

    assessment_model.template_reply = '{"title": "", "duration_minutes": 0, "sections": [], "notes": []}'
    empty = signed_in.post(f"{base(project_id)}/template", files={"file": ("blank.md", io.BytesIO(b"# nothing"), "text/markdown")})
    assert empty.status_code == 400 and "No question sections" in empty.json()["detail"]


def test_assessments_are_private_and_removable(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    created = create(signed_in, project_id, {"sections": [{"kind": "true_false", "count": 1}]})
    assert ready(signed_in, project_id, created["id"])["status"] == "ready"
    assert signed_in.post(base(project_id), json={"blueprint": {"sections": []}}).status_code == 422

    other_user()
    assert signed_in.get(base(project_id)).status_code == 404
    assert signed_in.get(f"{base(project_id)}/{created['id']}").status_code == 404
    assert signed_in.delete(f"{base(project_id)}/{created['id']}").status_code == 404
