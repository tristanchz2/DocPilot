import io
import json

import pytest

from app.services.academic import study_service
from app.services.llm.llm_json import JsonReplyError
from app.services.academic.study_service import ConceptBrief, batch_briefs, build_prompt, grade, parse_reply, public_payload

GRADIENT = b"# Gradient Descent\n\nGradient descent minimises the loss by stepping against the gradient."
BACKPROP = b"# Backpropagation\n\nBackpropagation computes gradients layer by layer with the chain rule."


def concept_reply(*concepts: tuple[str, list[int]]) -> str:
    return json.dumps({"concepts": [{"name": name, "description": f"About {name}.", "chunks": chunks} for name, chunks in concepts]})


def create_project(client, title: str = "Study") -> int:
    return client.post("/api/projects", json={"title": title, "expert": "academic"}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(body), "text/markdown")},
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]


def concepts(client, project_id: int) -> dict[str, dict]:
    return {concept["name"]: concept for concept in client.get(f"/api/projects/{project_id}/concepts").json()}


def generate(client, project_id: int, kind: str, **body):
    return client.post(f"/api/projects/{project_id}/study/generate", json={"kind": kind, **body})


def generated(client, project_id: int, kind: str, **body) -> list[dict]:
    response = generate(client, project_id, kind, **body)
    assert response.status_code == 201, response.text
    return response.json()["items"]


def items(client, project_id: int, **params) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/study/items", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def attempt(client, project_id: int, item_id: int, **body):
    return client.post(f"/api/projects/{project_id}/study/items/{item_id}/attempts", json=body)


def progress(client, project_id: int) -> dict[str, dict]:
    response = client.get(f"/api/projects/{project_id}/study/progress")
    assert response.status_code == 200, response.text
    return {row["name"]: row for row in response.json()}


def test_generated_flashcards_cite_their_passages(signed_in, study_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)

    cards = generated(signed_in, project_id, "flashcard", count=2)

    assert len(cards) == 2
    for card in cards:
        assert card["kind"] == "flashcard"
        assert card["concept_name"] == "Gradient Descent"
        assert card["payload"]["front"].startswith("What is Gradient Descent?")
        assert "passage" in card["payload"]["back"]
        assert [(source["filename"], source["chunk_index"]) for source in card["sources"]] == [("week1.md", 0)]
        assert "minimises the loss" in card["sources"][0]["content"]
        assert card["stats"] == {"attempts": 0, "correct": 0, "last_correct": None, "last_attempt_at": None}
        assert card["verified"] is True
        assert card["verification"] == "Supported by the passage."
    assert items(signed_in, project_id, kind="flashcard") == cards
    assert '<concept id=' in study_model.calls[0] and '<passage id=' in study_model.calls[0]
    assert study_model.calls[0].startswith("Make 2 flashcards for each concept")
    assert study_model.calls[1].startswith("Check each item against its passages.")
    assert "Front: What is Gradient Descent?" in study_model.calls[1] and '<passage id=' in study_model.calls[1]


def test_unsupported_items_are_dropped_and_reported(signed_in, study_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    study_model.unsupported = {1}

    response = generate(signed_in, project_id, "quiz", count=3)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["dropped"] == 1 and body["checked"] is True
    assert len(body["items"]) == 3
    assert len({item["payload"]["question"] for item in body["items"]}) == 3
    assert all(item["verified"] for item in body["items"])
    assert "Marked answer: A" in study_model.calls[1]
    assert len(items(signed_in, project_id)) == 3

    study_model.unsupported = {0, 1, 2}
    rejected = generate(signed_in, project_id, "quiz", count=3)
    assert rejected.status_code == 400
    assert "No supported quiz questions could be generated after two attempts" in rejected.json()["detail"]


def test_items_stay_unverified_when_the_check_cannot_run(signed_in, study_model, monkeypatch):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    study_model.verify_error = "verifier offline"

    response = generate(signed_in, project_id, "flashcard", count=1)

    assert response.status_code == 201, response.text
    assert response.json()["checked"] is False and response.json()["dropped"] == 0
    assert response.json()["items"][0]["verified"] is False

    study_model.verify_error = None
    monkeypatch.setenv("STUDY_VERIFY", "false")
    unchecked = generate(signed_in, project_id, "flashcard", count=1).json()
    assert unchecked["checked"] is False
    assert unchecked["items"][0]["verified"] is False
    assert len(study_model.generation_calls) == len(study_model.calls) - 1


def test_quiz_answers_stay_hidden_until_checked(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    question = generated(signed_in, project_id, "quiz", count=1)[0]

    assert set(question["payload"]) == {"question", "options"}
    assert len(question["payload"]["options"]) == 4

    right = attempt(signed_in, project_id, question["id"], selected=0)
    assert right.status_code == 200, right.text
    assert right.json()["correct"] is True
    assert right.json()["answer"] == 0
    assert right.json()["explanation"].startswith("Passage")
    assert right.json()["item"]["payload"]["answer"] == 0
    assert right.json()["item"]["stats"]["attempts"] == 1
    assert right.json()["item"]["stats"]["last_correct"] is True

    wrong = attempt(signed_in, project_id, question["id"], selected=2).json()
    assert wrong["correct"] is False
    assert wrong["item"]["stats"] == {**wrong["item"]["stats"], "attempts": 2, "correct": 1, "last_correct": False}
    assert set(items(signed_in, project_id)[0]["payload"]) == {"question", "options"}


def test_flashcard_ratings_count_good_and_easy_as_correct(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    card = generated(signed_in, project_id, "flashcard", count=1)[0]

    results = [attempt(signed_in, project_id, card["id"], rating=rating).json()["correct"] for rating in ("again", "hard", "good", "easy")]

    assert results == [False, False, True, True]
    stats = items(signed_in, project_id)[0]["stats"]
    assert (stats["attempts"], stats["correct"], stats["last_correct"]) == (4, 2, True)


def test_attempts_are_validated_for_their_kind(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    question = generated(signed_in, project_id, "quiz", count=1)[0]
    card = generated(signed_in, project_id, "flashcard", count=1)[0]

    assert attempt(signed_in, project_id, question["id"]).json()["detail"] == "Choose an option before checking the answer."
    assert attempt(signed_in, project_id, question["id"], selected=9).status_code == 422
    assert attempt(signed_in, project_id, card["id"]).json()["detail"] == "Rate the card before moving on."
    assert attempt(signed_in, project_id, card["id"], selected=0).status_code == 422
    assert attempt(signed_in, project_id, card["id"], rating="perfect").status_code == 422
    assert items(signed_in, project_id, kind="quiz")[0]["stats"]["attempts"] == 0


def test_generation_covers_the_least_practised_concepts_first(signed_in, concept_model, study_model):
    project_id = create_project(signed_in)
    concept_model.replies = [
        concept_reply(("Gradient Descent", [0]), ("Backpropagation", [0])),
        concept_reply(("Gradient Descent", [0]), ("Chain Rule", [0])),
    ]
    upload(signed_in, project_id, "week1.md", BACKPROP)
    upload(signed_in, project_id, "week2.md", GRADIENT)

    first = generated(signed_in, project_id, "flashcard", count=2)
    second = generated(signed_in, project_id, "flashcard", count=2)

    assert [card["concept_name"] for card in first] == ["Gradient Descent", "Backpropagation"]
    assert [card["concept_name"] for card in second] == ["Chain Rule", "Gradient Descent"]
    assert "Existing (do not repeat):" in study_model.generation_calls[1]
    assert first[0]["payload"]["front"] in study_model.generation_calls[1]
    assert len(items(signed_in, project_id)) == 4


def test_generation_turns_to_weak_concepts_first(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Gradient Descent", [0]), ("Backpropagation", [0]), ("Chain Rule", [0]))]
    upload(signed_in, project_id, "week1.md", GRADIENT)
    named = concepts(signed_in, project_id)
    questions = {q["concept_name"]: q for q in generated(signed_in, project_id, "quiz", count=3)}
    for _ in range(2):
        attempt(signed_in, project_id, questions["Chain Rule"]["id"], selected=1)
    attempt(signed_in, project_id, questions["Gradient Descent"]["id"], selected=0)

    cards = generated(signed_in, project_id, "flashcard", count=2)

    assert [card["concept_name"] for card in cards] == ["Chain Rule", "Backpropagation"]
    assert named["Chain Rule"]["id"] == cards[0]["concept_id"]


def test_explicit_concepts_split_the_requested_count(signed_in, study_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    gradient = concepts(signed_in, project_id)["Gradient Descent"]

    questions = generated(signed_in, project_id, "quiz", count=3, concept_ids=[gradient["id"]])

    assert [question["concept_name"] for question in questions] == ["Gradient Descent"] * 3
    assert study_model.calls[0].startswith("Make 3 quiz questions")
    assert generate(signed_in, project_id, "quiz", concept_ids=[gradient["id"], 999999]).status_code == 404


def test_ids_beyond_the_database_range_are_rejected(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    gradient = concepts(signed_in, project_id)["Gradient Descent"]
    huge = 2**63

    assert generate(signed_in, project_id, "quiz", concept_ids=[huge]).status_code == 422
    assert generate(signed_in, project_id, "quiz", concept_ids=[gradient["id"]] * 21).status_code == 422
    assert attempt(signed_in, project_id, huge, selected=0).status_code == 422
    assert signed_in.patch(f"/api/projects/{project_id}/study/items/{huge}", json={"starred": True}).status_code == 422
    assert signed_in.delete(f"/api/projects/{project_id}/study/items/{huge}").status_code == 422


def test_generation_needs_a_configured_chat_model(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    signed_in.patch(
        "/api/settings",
        json={
            "chat_provider": "openai",
            "chat_api_key": "",
            "embedding_provider": "openai",
            "embedding_api_key": "",
            "embedding_model": "text-embedding-3-small",
            "embedding_dimension": 1536,
        },
    )

    response = generate(signed_in, project_id, "flashcard")

    assert response.status_code == 400
    assert "API Key" in response.json()["detail"]


def test_generation_explains_when_there_is_nothing_to_study(signed_in):
    project_id = create_project(signed_in)

    response = generate(signed_in, project_id, "flashcard")

    assert response.status_code == 400
    assert "no concepts to study yet" in response.json()["detail"]


def test_model_problems_are_reported_not_hidden(signed_in, study_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)

    study_model.replies = ["Here are some cards!", "Front: ... Back: ..."]
    unusable = generate(signed_in, project_id, "flashcard")
    assert unusable.status_code == 400
    assert "usable flashcard JSON for part 1 of 1" in unusable.json()["detail"]
    assert study_model.generation_calls == study_model.calls

    # Both bounded attempts must fail; otherwise the fake model supplies a valid refill.
    study_model.replies = [json.dumps({"items": [{"concept_id": 1, "front": "Q", "back": "A", "sources": [999999]}]})] * 2
    empty = generate(signed_in, project_id, "flashcard")
    assert empty.status_code == 400
    assert "didn't produce any usable flashcards" in empty.json()["detail"]

    study_model.error = "model offline"
    offline = generate(signed_in, project_id, "quiz")
    assert offline.status_code == 400
    assert offline.json()["detail"] == "model offline"
    assert items(signed_in, project_id) == []


def test_items_can_be_starred_and_kept_as_mistakes(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    card = generated(signed_in, project_id, "flashcard", count=1)[0]
    path = f"/api/projects/{project_id}/study/items/{card['id']}"
    assert (card["starred"], card["mistake"]) == (False, False)

    starred = signed_in.patch(path, json={"starred": True})
    assert starred.status_code == 200, starred.text
    assert (starred.json()["starred"], starred.json()["mistake"]) == (True, False)
    assert signed_in.patch(path, json={"mistake": True}).json()["mistake"] is True
    assert [(item["starred"], item["mistake"]) for item in items(signed_in, project_id)] == [(True, True)]

    rated = attempt(signed_in, project_id, card["id"], rating="good").json()["item"]
    assert (rated["starred"], rated["mistake"]) == (True, True)
    unstarred = signed_in.patch(path, json={"starred": False}).json()
    assert (unstarred["starred"], unstarred["mistake"]) == (False, True)

    assert signed_in.patch(path, json={}).status_code == 400
    assert signed_in.patch(f"/api/projects/{project_id}/study/items/999999", json={"starred": True}).status_code == 404


def test_study_data_is_private_to_the_owner(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    card = generated(signed_in, project_id, "flashcard", count=1)[0]

    other_user()

    assert generate(signed_in, project_id, "flashcard").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/study/items").status_code == 404
    assert signed_in.patch(f"/api/projects/{project_id}/study/items/{card['id']}", json={"starred": True}).status_code == 404
    assert attempt(signed_in, project_id, card["id"], rating="good").status_code == 404
    assert signed_in.delete(f"/api/projects/{project_id}/study/items/{card['id']}").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/study/progress").status_code == 404


def test_items_can_be_removed_with_their_attempts(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    card = generated(signed_in, project_id, "flashcard", count=1)[0]
    attempt(signed_in, project_id, card["id"], rating="good")

    assert signed_in.delete(f"/api/projects/{project_id}/study/items/{card['id']}").status_code == 204

    assert items(signed_in, project_id) == []
    assert progress(signed_in, project_id)["Gradient Descent"]["attempts"] == 0
    assert signed_in.delete(f"/api/projects/{project_id}/study/items/{card['id']}").status_code == 404


def test_progress_tracks_mastery_per_concept(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Gradient Descent", [0]), ("Backpropagation", [0]))]
    upload(signed_in, project_id, "week1.md", GRADIENT)
    gradient = concepts(signed_in, project_id)["Gradient Descent"]
    first, second = generated(signed_in, project_id, "quiz", count=2, concept_ids=[gradient["id"]])

    before = progress(signed_in, project_id)
    assert before["Gradient Descent"] == {**before["Gradient Descent"], "quizzes": 2, "flashcards": 0, "attempts": 0, "mastery": None}
    assert before["Backpropagation"]["mastery"] is None

    attempt(signed_in, project_id, first["id"], selected=1)
    for _ in range(5):
        attempt(signed_in, project_id, second["id"], selected=0)

    after = progress(signed_in, project_id)["Gradient Descent"]
    assert (after["attempts"], after["correct"], after["mastery"]) == (6, 5, 1.0)
    assert after["last_attempt_at"] is not None

    attempt(signed_in, project_id, first["id"], selected=3)
    assert progress(signed_in, project_id)["Gradient Descent"]["mastery"] == 0.8


def test_deleting_a_file_removes_items_built_only_on_it(signed_in, concept_model, study_model):
    project_id = create_project(signed_in)
    concept_model.replies = [
        concept_reply(("Gradient Descent", [0]), ("Backpropagation", [0])),
        concept_reply(("Gradient Descent", [0])),
    ]
    first = upload(signed_in, project_id, "week1.md", BACKPROP)
    upload(signed_in, project_id, "week2.md", GRADIENT)
    named = concepts(signed_in, project_id)
    gradient_sources = signed_in.get(f"/api/projects/{project_id}/concepts/{named['Gradient Descent']['id']}/chunks").json()
    chunk_in = {source["filename"]: source["id"] for source in gradient_sources}
    study_model.replies = [
        json.dumps({"items": [
            {"concept_id": named["Backpropagation"]["id"], "front": "Backprop?", "back": "Chain rule.", "sources": [chunk_in["week1.md"]]},
            {"concept_id": named["Gradient Descent"]["id"], "front": "GD from week 1?", "back": "Steps downhill.", "sources": [chunk_in["week1.md"]]},
            {"concept_id": named["Gradient Descent"]["id"], "front": "GD from week 2?", "back": "With momentum.", "sources": [chunk_in["week2.md"]]},
        ]})
    ]
    cards = generated(signed_in, project_id, "flashcard", count=3, concept_ids=[named["Backpropagation"]["id"], named["Gradient Descent"]["id"]])
    assert [card["payload"]["front"] for card in cards] == ["Backprop?", "GD from week 1?", "GD from week 2?"]

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}").status_code == 204

    remaining = items(signed_in, project_id)
    assert [card["payload"]["front"] for card in remaining] == ["GD from week 2?"]
    assert [source["filename"] for source in remaining[0]["sources"]] == ["week2.md"]
    assert set(concepts(signed_in, project_id)) == {"Gradient Descent"}


def brief(concept_id: int = 1, passages=(10, 11), existing=()) -> ConceptBrief:
    return ConceptBrief(
        concept_id,
        f"Concept {concept_id}",
        "A description.",
        [{"chunk_id": chunk_id, "document_id": 1, "filename": "week1.md", "chunk_index": index, "content": "Body " * 20}
         for index, chunk_id in enumerate(passages)],
        list(existing),
    )


def test_prompts_carry_passages_and_existing_items():
    prompt = build_prompt("quiz", 2, [brief(existing=["Old question?"])])

    assert prompt.startswith("Make 2 quiz questions for each concept below.")
    assert '<concept id="1" name="Concept 1">' in prompt
    assert "Existing (do not repeat):\n- Old question?" in prompt
    assert '<passage id="10" file="week1.md" chunk="0">' in prompt and '<passage id="11"' in prompt
    assert build_prompt("flashcard", 1, [brief()]).startswith("Make 1 flashcard for each concept below.")


def test_flashcard_replies_are_filtered_and_deduplicated():
    reply = json.dumps({"items": [
        {"concept_id": 1, "front": " What is it? ", "back": "An idea.", "sources": [10, 99]},
        {"concept_id": 1, "front": "what  is IT?", "back": "Repeat.", "sources": [11]},
        {"concept_id": 1, "front": "Old question?", "back": "Already exists.", "sources": [10]},
        {"concept_id": 1, "front": "No source", "back": "Dropped.", "sources": [99]},
        {"concept_id": 1, "front": "", "back": "Blank front.", "sources": [10]},
        {"concept_id": 2, "front": "Wrong concept", "back": "Dropped.", "sources": [10]},
        {"concept_id": 1, "front": "Second", "back": "Kept.", "sources": [11, 10]},
    ]})
    taken = {1: {"old question?"}}

    parsed = parse_reply("flashcard", "```json\n" + reply + "\n```", {1: brief(existing=["Old question?"])}, taken)

    assert parsed == [
        {"concept_id": 1, "payload": {"front": "What is it?", "back": "An idea."}, "sources": [10]},
        {"concept_id": 1, "payload": {"front": "Second", "back": "Kept."}, "sources": [10, 11]},
    ]
    assert taken[1] == {"old question?", "what is it?", "second"}


def test_quiz_replies_need_distinct_options_and_a_valid_answer():
    def question(**overrides):
        base = {"concept_id": 1, "question": "Which?", "options": ["A", "B", "C", "D"], "answer": 1, "explanation": "Because.", "sources": [10]}
        return {**base, **overrides}

    reply = json.dumps({"items": [
        question(),
        question(question="Dup options", options=["A", "a", "B", "C"]),
        question(question="Too few", options=["A", "B"]),
        question(question="Bad answer", answer=4),
        question(question="Negative", answer=-1),
        question(question="Three options", options=["A", "B", "C"], answer=2),
    ]})

    parsed = parse_reply("quiz", reply, {1: brief()}, {})

    assert [item["payload"]["question"] for item in parsed] == ["Which?", "Three options"]
    assert parsed[0]["payload"] == {"question": "Which?", "options": ["A", "B", "C", "D"], "answer": 1, "explanation": "Because."}


@pytest.mark.parametrize("text", ["Sure, here you go.", '{"items": "nope"}', '{"items": [{"front": "no concept"}]}', "[]"])
def test_replies_without_study_json_are_rejected(text):
    with pytest.raises(JsonReplyError):
        parse_reply("flashcard", text, {1: brief()}, {})


def test_concepts_are_batched_by_passage_size(monkeypatch):
    briefs = [brief(1), brief(2), brief(3)]
    size = briefs[0].size

    assert batch_briefs(briefs, budget=size * 2) == [[briefs[0], briefs[1]], [briefs[2]]]
    assert batch_briefs(briefs, budget=1) == [[briefs[0]], [briefs[1]], [briefs[2]]]
    monkeypatch.setattr(study_service, "BATCH_CHARS", size * 3)
    assert batch_briefs(briefs) == [briefs]


def test_public_payloads_hide_quiz_answers_only():
    quiz = {"question": "Q", "options": ["A", "B", "C", "D"], "answer": 2, "explanation": "E"}
    assert public_payload("quiz", quiz) == {"question": "Q", "options": ["A", "B", "C", "D"]}
    assert public_payload("flashcard", {"front": "F", "back": "B"}) == {"front": "F", "back": "B"}


def test_grading_follows_the_item_kind():
    quiz = {"question": "Q", "options": ["A", "B", "C"], "answer": 2}
    assert grade("quiz", quiz, 2, None) == (True, {"selected": 2})
    assert grade("quiz", quiz, 0, "good") == (False, {"selected": 0})
    assert grade("flashcard", {"front": "F", "back": "B"}, None, "easy") == (True, {"rating": "easy"})
    assert grade("flashcard", {"front": "F", "back": "B"}, 1, "again") == (False, {"rating": "again"})
    with pytest.raises(ValueError, match="doesn't exist"):
        grade("quiz", quiz, 3, None)
    with pytest.raises(ValueError, match="Choose an option"):
        grade("quiz", quiz, None, "good")
    with pytest.raises(ValueError, match="Rate the card"):
        grade("flashcard", {"front": "F", "back": "B"}, 0, None)


def test_quiz_review_evidence_is_scoped_bounded_and_includes_later_success(signed_in):
    from app import database as db
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "review.md", GRADIENT)
    question = generated(signed_in, project_id, "quiz", count=1)[0]
    concept_id = question["concept_id"]
    with db.connect() as connection:
        user_id = connection.execute("SELECT user_id FROM projects WHERE id = %s", (project_id,)).fetchone()["user_id"]
    assert attempt(signed_in, project_id, question["id"], selected=2).status_code == 200
    assert attempt(signed_in, project_id, question["id"], selected=0).status_code == 200
    card = generated(signed_in, project_id, "flashcard", count=1)[0]
    assert attempt(signed_in, project_id, card["id"], rating="again").status_code == 200

    rows = db.list_quiz_review_attempts(concept_id, project_id, user_id, 12)
    assert [row["correct"] for row in rows] == [True, False]
    assert [row["response"]["selected"] for row in rows] == [0, 2]
    assert rows[0]["attempt_id"] > rows[1]["attempt_id"]
    assert all(row["payload"]["answer"] == 0 for row in rows)
    assert db.list_quiz_review_attempts(concept_id, project_id, user_id, 1) == rows[:1]
    assert db.list_quiz_review_attempts(concept_id, project_id, user_id + 1000, 12) == []
    another_project = create_project(signed_in, "Other project")
    assert db.list_quiz_review_attempts(concept_id, another_project, user_id, 12) == []


def test_mistake_history_combines_sources_and_keeps_independent_status(signed_in, other_user):
    from app import database as db
    from test_assessments import create, ready, base as assessment_base
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "mistakes.md", GRADIENT)
    quiz = generated(signed_in, project_id, "quiz", count=1)[0]
    card = generated(signed_in, project_id, "flashcard", count=1)[0]
    attempt(signed_in, project_id, quiz["id"], selected=1)
    attempt(signed_in, project_id, quiz["id"], selected=2)
    attempt(signed_in, project_id, quiz["id"], selected=0)
    attempt(signed_in, project_id, card["id"], rating="hard")
    attempt(signed_in, project_id, card["id"], rating="good")
    exam = create(signed_in, project_id, blueprint={"title": "Exam", "duration_minutes": 15,
        "sections": [{"kind": "mcq", "count": 2, "marks": 2}]})
    detail = ready(signed_in, project_id, exam["id"])
    exam_attempt = signed_in.post(assessment_base(project_id) + f"/{exam['id']}/attempts").json()
    q1, q2 = detail["questions"]
    # Partial credit is a mistake, while a question with no verdict is not yet graded.
    db.submit_attempt(exam_attempt["id"], {str(q1["id"]): "1"},
        {str(q1["id"]): {"awarded": 1, "correct": False, "feedback": "Partial"}}, None, False, "Pending", "submitted")
    base = f"/api/projects/{project_id}/study/mistakes"
    response = signed_in.get(base)
    assert response.status_code == 200, response.text
    rows = response.json()["items"]
    assert len(rows) == 4
    assert {r["source"] for r in rows} == {"quiz", "flashcard", "assessment"}
    exam_rows = [r for r in rows if r["source"] == "assessment"]
    assert len(exam_rows) == 1 and exam_rows[0]["question_id"] == q1["id"]
    assert exam_rows[0]["marking"]["awarded"] == 1
    quizzes = [r for r in rows if r["source"] == "quiz"]
    row = quizzes[0]
    endpoint = base + f"/{row['source']}/{row['attempt_id']}/{row['question_id']}"
    marked = signed_in.patch(endpoint, json={"status": "reviewed"})
    assert marked.status_code == 200, marked.text
    assert marked.json()["review_status"] == "reviewed"
    assert signed_in.patch(endpoint, json={"status": "reviewed"}).json()["reviewed_updated_at"] == marked.json()["reviewed_updated_at"]
    refreshed = signed_in.get(base + "?source=quiz").json()["items"]
    assert [r["review_status"] for r in refreshed] == ["reviewed", "not_reviewed"]
    assert signed_in.patch(endpoint, json={"status": "in_progress"}).json()["review_status"] == "in_progress"
    assert signed_in.patch(endpoint, json={"status": "not_reviewed"}).json()["review_status"] == "not_reviewed"
    assert signed_in.patch(endpoint, json={"status": "mastered"}).status_code == 422
    assert signed_in.get(base + "?limit=1").json()["next_offset"] == 1
    other_project = create_project(signed_in, "Other")
    assert signed_in.get(f"/api/projects/{other_project}/study/mistakes").json()["items"] == []
    assert signed_in.patch(endpoint.replace(f"projects/{project_id}", f"projects/{other_project}"), json={"status": "reviewed"}).status_code == 404
    other_user()
    assert signed_in.get(base).status_code == 404
    assert signed_in.patch(endpoint, json={"status": "reviewed"}).status_code == 404
