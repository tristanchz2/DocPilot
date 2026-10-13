import io
import json

from app.services.review_service import build_prompt

GRADIENT = b"# Gradient Descent\n\nGradient descent minimises the loss by stepping against the gradient."


def create_project(client, title: str = "Study") -> int:
    return client.post("/api/projects", json={"title": title, "expert": "academic"}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def concept_id(client, project_id: int, name: str = "Gradient Descent") -> int:
    return next(concept["id"] for concept in client.get(f"/api/projects/{project_id}/concepts").json() if concept["name"] == name)


def generated(client, project_id: int, kind: str, **body) -> list[dict]:
    response = client.post(f"/api/projects/{project_id}/study/generate", json={"kind": kind, **body})
    assert response.status_code == 201, response.text
    return response.json()["items"]


def attempt(client, project_id: int, item_id: int, **body):
    return client.post(f"/api/projects/{project_id}/study/items/{item_id}/attempts", json=body)


def review(client, project_id: int, concept: int, **body):
    return client.post(f"/api/projects/{project_id}/study/concepts/{concept}/review", json=body or None)


def test_wrong_answers_are_explained_from_the_passages(signed_in, review_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    concept = concept_id(signed_in, project_id)
    question = generated(signed_in, project_id, "quiz", count=1)[0]
    card = generated(signed_in, project_id, "flashcard", count=1)[0]
    attempt(signed_in, project_id, question["id"], selected=2)
    attempt(signed_in, project_id, question["id"], selected=0)
    attempt(signed_in, project_id, card["id"], rating="again")

    response = review(signed_in, project_id, concept)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["concept_id"] == concept
    assert body["text"].startswith("You keep picking")
    assert body["based_on"] == 3 and body["wrong_count"] == 2
    prompt = review_model.calls[0]
    assert prompt.startswith("Concept: Gradient Descent")
    assert '<passage id=' in prompt and "minimises the loss" in prompt
    assert "Chose: The opposite of the passage" in prompt
    assert f"Correct: {question['payload']['options'][0]}" in prompt
    assert "Self-rating: again" in prompt
    assert "Chose: The passage's definition" not in prompt
    assert signed_in.get(f"/api/projects/{project_id}/study/concepts/{concept}/review").json() == body


def test_explanations_are_reused_until_there_are_new_answers(signed_in, review_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    concept = concept_id(signed_in, project_id)
    question = generated(signed_in, project_id, "quiz", count=1)[0]
    attempt(signed_in, project_id, question["id"], selected=1)
    first = review(signed_in, project_id, concept).json()

    assert review(signed_in, project_id, concept).json() == first
    assert len(review_model.calls) == 1

    attempt(signed_in, project_id, question["id"], selected=0)
    review_model.reply = "Second explanation."
    assert review(signed_in, project_id, concept).json()["text"] == "Second explanation."
    assert len(review_model.calls) == 2

    review_model.reply = "Forced explanation."
    assert review(signed_in, project_id, concept, force=True).json()["text"] == "Forced explanation."
    assert len(review_model.calls) == 3


def test_explanations_need_wrong_answers_and_a_working_model(signed_in, review_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    concept = concept_id(signed_in, project_id)

    assert signed_in.get(f"/api/projects/{project_id}/study/concepts/{concept}/review").status_code == 404
    nothing = review(signed_in, project_id, concept)
    assert nothing.status_code == 400
    assert "no wrong answers" in nothing.json()["detail"]

    question = generated(signed_in, project_id, "quiz", count=1)[0]
    attempt(signed_in, project_id, question["id"], selected=1)
    review_model.error = "model offline"
    assert review(signed_in, project_id, concept).json()["detail"] == "model offline"
    review_model.error = None
    review_model.reply = "   "
    assert "empty explanation" in review(signed_in, project_id, concept).json()["detail"]
    assert review(signed_in, project_id, 999999).status_code == 404


def test_explanations_are_private_to_the_owner(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    concept = concept_id(signed_in, project_id)
    question = generated(signed_in, project_id, "quiz", count=1)[0]
    attempt(signed_in, project_id, question["id"], selected=1)
    assert review(signed_in, project_id, concept).status_code == 200
    elsewhere = create_project(signed_in, "Elsewhere")
    assert signed_in.get(f"/api/projects/{elsewhere}/study/concepts/{concept}/review").status_code == 404
    assert review(signed_in, elsewhere, concept).status_code == 404

    other_user()

    assert review(signed_in, project_id, concept).status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/study/concepts/{concept}/review").status_code == 404


def test_prompts_describe_each_wrong_answer():
    prompt = build_prompt(
        {"name": "Momentum", "description": "Keeps velocity."},
        [{"chunk_id": 9, "filename": "week2.md", "content": "Momentum accumulates past gradients."}],
        [
            {"kind": "quiz", "payload": {"question": "What does momentum do?", "options": ["Accumulates gradients", "Resets them"], "answer": 0}, "response": {"selected": 1}, "created_at": None},
            {"kind": "quiz", "payload": {"question": "Odd one", "options": ["A"], "answer": 7}, "response": {}, "created_at": None},
            {"kind": "flashcard", "payload": {"front": "Define momentum", "back": "Velocity of past gradients"}, "response": {"rating": "hard"}, "created_at": None},
        ],
    )

    assert prompt == (
        "Concept: Momentum\nDescription: Keeps velocity.\n"
        '<passage id="9" file="week2.md">\nMomentum accumulates past gradients.\n</passage>\n\n'
        "Wrong answers, newest first:\n"
        "- Question: What does momentum do?\n  Chose: Resets them\n  Correct: Accumulates gradients\n"
        "- Question: Odd one\n  Chose: no option\n  Correct: unknown\n"
        "- Card: Define momentum\n  Answer: Velocity of past gradients\n  Self-rating: hard"
    )
