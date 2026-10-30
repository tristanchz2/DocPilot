import io
import json
import os
import re

import psycopg
import pytest

from app.database import find_concept, get_concept_chunks, list_project_concepts
from app.services.academic import concept_service
from app.services.academic.concept_service import (
    ConceptExtractionError,
    batch_chunks,
    extract_concepts,
    name_key,
    parse_reply,
)

GRADIENT = b"# Gradient Descent\n\nGradient descent minimises the loss by stepping against the gradient."
BACKPROP = b"# Backpropagation\n\nBackpropagation computes gradients layer by layer with the chain rule."


def reply(*concepts: tuple[str, list[int]]) -> str:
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


def document(client, project_id: int, document_id: int) -> dict:
    return client.get(f"/api/projects/{project_id}/documents/{document_id}").json()


def concepts(client, project_id: int) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/concepts")
    assert response.status_code == 200, response.text
    return response.json()


def sources(client, project_id: int, concept_id: int) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/concepts/{concept_id}/chunks")
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_extracts_concepts_linked_to_their_chunks(signed_in, concept_model):
    project_id = create_project(signed_in)

    doc = upload(signed_in, project_id, "week1.md", GRADIENT)

    assert document(signed_in, project_id, doc["id"])["status"] == "ready"
    listed = concepts(signed_in, project_id)
    assert [concept["name"] for concept in listed] == ["Gradient Descent"]
    assert listed[0]["description"] == "Explained in chunk 0."
    assert listed[0]["chunk_count"] == 1
    assert listed[0]["document_ids"] == [doc["id"]]
    passages = sources(signed_in, project_id, listed[0]["id"])
    assert len(passages) == 1
    assert passages[0]["filename"] == "week1.md"
    assert passages[0]["chunk_index"] == 0
    assert "minimises the loss" in passages[0]["content"]
    assert '<chunk index="0">' in concept_model.calls[0]


def test_the_same_concept_in_two_files_is_stored_once(signed_in):
    project_id = create_project(signed_in)

    first = upload(signed_in, project_id, "week1.md", GRADIENT)
    second = upload(signed_in, project_id, "week2.md", b"# gradient   DESCENT\n\nRevisited with momentum.")

    listed = concepts(signed_in, project_id)
    assert [concept["name"] for concept in listed] == ["Gradient Descent"]
    assert listed[0]["chunk_count"] == 2
    assert sorted(listed[0]["document_ids"]) == [first["id"], second["id"]]
    assert [passage["filename"] for passage in sources(signed_in, project_id, listed[0]["id"])] == ["week1.md", "week2.md"]


def test_concepts_are_ranked_by_how_often_they_appear(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.replies = [
        reply(("Backpropagation", [0]), ("Gradient Descent", [0])),
        reply(("Gradient Descent", [0])),
    ]

    upload(signed_in, project_id, "week1.md", BACKPROP)
    upload(signed_in, project_id, "week2.md", GRADIENT)

    assert [(concept["name"], concept["chunk_count"]) for concept in concepts(signed_in, project_id)] == [
        ("Gradient Descent", 2),
        ("Backpropagation", 1),
    ]


def test_deleting_a_file_removes_only_the_concepts_it_alone_mentioned(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.replies = [
        reply(("Backpropagation", [0]), ("Gradient Descent", [0])),
        reply(("Gradient Descent", [0])),
    ]
    first = upload(signed_in, project_id, "week1.md", BACKPROP)
    second = upload(signed_in, project_id, "week2.md", GRADIENT)

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}").status_code == 204

    listed = concepts(signed_in, project_id)
    assert [(concept["name"], concept["chunk_count"], concept["document_ids"]) for concept in listed] == [
        ("Gradient Descent", 1, [second["id"]])
    ]
    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        stored = connection.execute("SELECT name FROM concepts WHERE project_id = %s", (project_id,)).fetchall()
    assert [row[0] for row in stored] == ["Gradient Descent"]


def test_a_failed_extraction_marks_the_file_and_can_be_retried(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.error = "model offline"
    doc = upload(signed_in, project_id, "week1.md", GRADIENT)

    failed = document(signed_in, project_id, doc["id"])
    assert failed["status"] == "failed"
    assert failed["processing_stage"] == "concepts"
    assert failed["error_message"] == "Concept extraction failed: model offline"
    assert concepts(signed_in, project_id) == []

    concept_model.error = None
    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 202

    assert document(signed_in, project_id, doc["id"])["status"] == "ready"
    assert [concept["name"] for concept in concepts(signed_in, project_id)] == ["Gradient Descent"]


def test_unusable_replies_fail_the_file_with_advice(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.replies = ["Sure! The concepts are gradient descent and momentum.", "Gradient descent, momentum."]

    doc = upload(signed_in, project_id, "week1.md", GRADIENT)

    failed = document(signed_in, project_id, doc["id"])
    assert failed["status"] == "failed"
    assert failed["processing_stage"] == "concepts"
    assert "usable concept JSON for part 1 of 1" in failed["error_message"]
    assert "stronger chat model" in failed["error_message"]
    assert len(concept_model.calls) == 2


def test_retrying_a_file_keeps_its_concept_ids(signed_in):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "week1.md", GRADIENT)
    before = concepts(signed_in, project_id)[0]
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        connection.execute("UPDATE project_documents SET status = 'failed' WHERE id = %s", (doc["id"],))

    assert signed_in.post(f"/api/projects/{project_id}/documents/{doc['id']}/retry").status_code == 202

    after = concepts(signed_in, project_id)
    assert [(concept["id"], concept["chunk_count"]) for concept in after] == [(before["id"], 1)]


def test_concepts_are_private_to_their_owner(signed_in, other_user):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    concept_id = concepts(signed_in, project_id)[0]["id"]
    other_project = create_project(signed_in, "Other")
    assert signed_in.get(f"/api/projects/{other_project}/concepts/{concept_id}/chunks").status_code == 404

    other_user()

    assert signed_in.get(f"/api/projects/{project_id}/concepts").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/concepts/{concept_id}/chunks").status_code == 404
    intruder_id = signed_in.get("/api/auth/me").json()["id"]
    assert list_project_concepts(project_id, intruder_id) == []
    assert find_concept(concept_id, project_id, intruder_id) is None
    assert get_concept_chunks(concept_id, project_id, intruder_id) == []


def test_deleting_a_project_removes_its_concepts(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)

    assert signed_in.delete(f"/api/projects/{project_id}").status_code == 204

    with psycopg.connect(os.environ["DATABASE_URL"]) as connection:
        remaining = connection.execute("SELECT COUNT(*) FROM concepts WHERE project_id = %s", (project_id,)).fetchone()[0]
    assert remaining == 0


def test_name_key_ignores_case_width_and_spacing():
    assert name_key("  Ｇradient   Descent ") == "gradient descent"
    assert name_key("Backpropagation") == "backpropagation"
    assert len(name_key("ß" * 80)) == 120


def test_concepts_without_a_listed_chunk_are_dropped():
    text = (
        '```json\n{"concepts": ['
        '{"name": "Kept", "description": "First description.", "chunks": [0, 9]}, '
        '{"name": "Lost", "description": "Points nowhere.", "chunks": [9]}, '
        '{"name": "   ", "chunks": [0]}, '
        '{"name": "kept", "description": "Duplicate.", "chunks": [1]}'
        "]}\n```"
    )

    parsed = parse_reply(text, {0, 1})

    assert [(concept.name, sorted(concept.chunk_indices), concept.description) for concept in parsed] == [
        ("Kept", [0, 1], "First description.")
    ]


@pytest.mark.parametrize(
    "text",
    ["{}", '{"answer": "Wrong shape"}', '{"concepts": [{"name": "Invalid", "chunks": [999]}]}', "Sure! Here are the concepts: none.", '{"concepts": "nope"}', '{"concepts": [{"name": 7, "chunks": [0]}]}', "{not json}"],
)
def test_replies_that_are_not_concept_json_are_rejected(text):
    with pytest.raises(ConceptExtractionError):
        parse_reply(text, {0})


def test_long_documents_are_sent_in_batches(monkeypatch):
    texts = ["a" * 60, "b" * 60, "c" * 60]
    assert batch_chunks(texts, budget=120) == [[0, 1], [2]]
    assert batch_chunks(["x" * 500], budget=100) == [[0]]
    assert batch_chunks([], budget=100) == []

    prompts = []

    def complete(system, user, settings, timeout):
        prompts.append(user)
        indices = [int(index) for index in re.findall(r'<chunk index="(\d+)">', user)]
        return reply(("Shared", indices), (f"Only {indices[0]}", [indices[0]]))

    monkeypatch.setattr(concept_service, "BATCH_CHARS", 120)
    result = {concept.name: sorted(concept.chunk_indices) for concept in extract_concepts(texts, {}, complete=complete)}

    assert len(prompts) == 2
    assert "c" * 60 not in prompts[0] and "a" * 60 not in prompts[1]
    assert result == {"Shared": [0, 1, 2], "Only 0": [0], "Only 2": [2]}


def test_empty_concepts_cannot_mark_uploaded_file_ready(signed_in, concept_model):
    project_id = create_project(signed_in)
    concept_model.extract = lambda prompt: '{"concepts": []}'
    doc = upload(signed_in, project_id, "week1.md", GRADIENT)
    result = document(signed_in, project_id, doc["id"])
    assert result["status"] == "failed"
    assert result["processing_stage"] == "concepts"
    assert "No study concepts" in result["error_message"]


def test_empty_batch_is_allowed_if_other_batches_have_concepts(monkeypatch):
    monkeypatch.setattr(concept_service, "BATCH_CHARS", 5)
    replies = iter(['{"concepts": []}', reply(("Hash", [1]))])
    result = extract_concepts(["Title", "Hash definition"], {}, complete=lambda *args, **kwargs: next(replies))
    assert result[0].chunk_indices == {1}


def test_an_unusable_reply_is_asked_for_again_once():
    replies = iter(["not json", reply(("Late", [0]))])
    prompts = []

    def complete(system, user, settings, timeout):
        prompts.append(user)
        return next(replies)

    result = extract_concepts(["text"], {}, complete=complete)

    assert [concept.name for concept in result] == ["Late"]
    assert len(prompts) == 2
    assert prompts[1].endswith("Reply with the JSON object only.")

    with pytest.raises(ConceptExtractionError, match="part 1 of 1"):
        extract_concepts(["text"], {}, complete=lambda *args, **kwargs: "nope")
