import io
import json
import os

import psycopg
import pytest

from app.database import create_project_document
from app.services.academic.concept_tree_service import ConceptTreeError, build_prompt, parse_reply

GRADIENT = b"# Gradient Descent\n\nGradient descent minimises the loss by stepping against the gradient."
BACKPROP = b"# Backpropagation\n\nBackpropagation computes gradients layer by layer with the chain rule."


def concept_reply(*concepts: tuple[str, list[int]]) -> str:
    return json.dumps({"concepts": [{"name": name, "description": f"About {name}.", "chunks": chunks} for name, chunks in concepts]})


def tree_reply(*topics) -> str:
    return json.dumps({"topics": [{"name": name, "concepts": nodes} for name, nodes in topics]})


def node(concept_id: int, *children) -> dict:
    return {"id": concept_id, "children": list(children)}


def create_project(client, title: str = "Study") -> int:
    return client.post("/api/projects", json={"title": title, "expert": "academic"}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def concepts(client, project_id: int) -> dict[str, dict]:
    return {concept["name"]: concept for concept in client.get(f"/api/projects/{project_id}/concepts").json()}


def topics(client, project_id: int) -> list[dict]:
    response = client.get(f"/api/projects/{project_id}/concepts/topics")
    assert response.status_code == 200, response.text
    return response.json()


def organise(client, project_id: int):
    return client.post(f"/api/projects/{project_id}/concepts/organise")


def test_uploads_organise_the_concepts_into_topics(signed_in, tree_model):
    project_id = create_project(signed_in)

    upload(signed_in, project_id, "week1.md", GRADIENT)

    listed = topics(signed_in, project_id)
    assert [topic["name"] for topic in listed] == ["Course topics"]
    gradient = concepts(signed_in, project_id)["Gradient Descent"]
    assert gradient["topic_id"] == listed[0]["id"]
    assert gradient["parent_id"] is None
    assert tree_model.calls[0].startswith("Concepts:\n- ")
    assert "Gradient Descent" in tree_model.calls[0]


def test_organising_nests_concepts_and_keeps_order(signed_in, concept_model, tree_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Optimisation", [0]), ("Gradient Descent", [0]), ("Momentum", [0]), ("Backpropagation", [0]))]
    tree_model.error = "offline for the upload"
    upload(signed_in, project_id, "week1.md", GRADIENT)
    named = concepts(signed_in, project_id)
    assert all(concept["topic_id"] is None for concept in named.values())
    tree_model.error = None
    tree_model.replies = [
        tree_reply(
            ("Training", [node(named["Optimisation"]["id"], node(named["Gradient Descent"]["id"], node(named["Momentum"]["id"])))]),
            ("Networks", [node(named["Backpropagation"]["id"])]),
        )
    ]

    response = organise(signed_in, project_id)

    assert response.status_code == 200, response.text
    tree = response.json()
    assert [topic["name"] for topic in tree["topics"]] == ["Training", "Networks"]
    training, networks = tree["topics"]
    placed = {concept["name"]: concept for concept in tree["concepts"]}
    assert placed["Optimisation"]["topic_id"] == training["id"] and placed["Optimisation"]["parent_id"] is None
    assert placed["Gradient Descent"]["parent_id"] == placed["Optimisation"]["id"]
    assert placed["Momentum"]["parent_id"] == placed["Gradient Descent"]["id"]
    assert placed["Backpropagation"]["topic_id"] == networks["id"]
    assert topics(signed_in, project_id) == tree["topics"]
    assert concepts(signed_in, project_id) == placed


def test_reorganising_replaces_the_previous_topics(signed_in, tree_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    first = topics(signed_in, project_id)[0]
    tree_model.replies = [tree_reply(("Everything", [node(concepts(signed_in, project_id)["Gradient Descent"]["id"])]))]

    assert organise(signed_in, project_id).status_code == 200

    listed = topics(signed_in, project_id)
    assert [topic["name"] for topic in listed] == ["Everything"]
    assert listed[0]["id"] != first["id"]
    assert concepts(signed_in, project_id)["Gradient Descent"]["topic_id"] == listed[0]["id"]


def test_concepts_left_out_by_the_model_stay_unsorted(signed_in, concept_model, tree_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Gradient Descent", [0]), ("Momentum", [0]))]
    upload(signed_in, project_id, "week1.md", GRADIENT)
    named = concepts(signed_in, project_id)
    tree_model.replies = [tree_reply(("Training", [node(named["Gradient Descent"]["id"]), node(999999)]))]

    assert organise(signed_in, project_id).status_code == 200

    named = concepts(signed_in, project_id)
    assert named["Gradient Descent"]["topic_id"] is not None
    assert named["Momentum"]["topic_id"] is None


def test_deleting_a_file_detaches_its_concepts_from_the_tree(signed_in, concept_model, tree_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Gradient Descent", [0])), concept_reply(("Momentum", [0]))]
    first = upload(signed_in, project_id, "week1.md", GRADIENT)
    upload(signed_in, project_id, "week2.md", BACKPROP)
    named = concepts(signed_in, project_id)
    tree_model.replies = [tree_reply(("Training", [node(named["Gradient Descent"]["id"], node(named["Momentum"]["id"]))]))]
    assert organise(signed_in, project_id).status_code == 200
    assert concepts(signed_in, project_id)["Momentum"]["parent_id"] == named["Gradient Descent"]["id"]

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}").status_code == 204

    remaining = concepts(signed_in, project_id)
    assert set(remaining) == {"Momentum"}
    assert remaining["Momentum"]["parent_id"] is None
    assert remaining["Momentum"]["topic_id"] is not None


def pending_document(client, project_id: int) -> int:
    owner_id = client.get("/api/auth/me").json()["id"]
    return create_project_document(project_id, owner_id, "later.md", 0, "text/markdown", "later", status="processing", processing_stage="chunking")["id"]


def finish(document_id: int, status: str = "failed") -> None:
    with psycopg.connect(os.environ["DATABASE_URL"], autocommit=True) as connection:
        connection.execute("UPDATE project_documents SET status = %s WHERE id = %s", (status, document_id))


def test_organising_waits_for_the_last_file_of_a_batch(signed_in, concept_model, tree_model):
    project_id = create_project(signed_in)
    pending = pending_document(signed_in, project_id)
    concept_model.replies = [concept_reply(("Gradient Descent", [0])), concept_reply(("Backpropagation", [0]))]

    upload(signed_in, project_id, "week1.md", GRADIENT)

    assert tree_model.calls == []
    assert topics(signed_in, project_id) == []
    finish(pending, "ready")

    upload(signed_in, project_id, "week2.md", BACKPROP)

    assert len(tree_model.calls) == 1
    assert "Gradient Descent" in tree_model.calls[0] and "Backpropagation" in tree_model.calls[0]
    placed = {concept["topic_id"] for concept in concepts(signed_in, project_id).values()}
    assert placed == {topics(signed_in, project_id)[0]["id"]}


def test_a_failed_file_still_organises_the_concepts_waiting_on_it(signed_in, tree_model):
    project_id = create_project(signed_in)
    pending = pending_document(signed_in, project_id)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    assert tree_model.calls == []
    finish(pending)

    response = signed_in.post(f"/api/projects/{project_id}/documents", files={"file": ("archive.zip", io.BytesIO(b"PK"), "application/zip")})

    assert response.status_code == 201, response.text
    assert signed_in.get(f"/api/projects/{project_id}/documents/{response.json()['document']['id']}").json()["status"] == "failed"
    assert len(tree_model.calls) == 1
    assert [topic["name"] for topic in topics(signed_in, project_id)] == ["Course topics"]


def test_files_without_new_concepts_leave_the_tree_alone(signed_in, tree_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)
    first = topics(signed_in, project_id)

    upload(signed_in, project_id, "week1-copy.md", GRADIENT)

    assert len(tree_model.calls) == 1
    assert topics(signed_in, project_id) == first


def test_deleting_the_last_file_of_a_topic_removes_the_topic(signed_in, concept_model, tree_model):
    project_id = create_project(signed_in)
    concept_model.replies = [concept_reply(("Gradient Descent", [0])), concept_reply(("Backpropagation", [0]))]
    first = upload(signed_in, project_id, "week1.md", GRADIENT)
    second = upload(signed_in, project_id, "week2.md", BACKPROP)
    named = concepts(signed_in, project_id)
    tree_model.replies = [tree_reply(("Training", [node(named["Gradient Descent"]["id"])]), ("Networks", [node(named["Backpropagation"]["id"])]))]
    assert organise(signed_in, project_id).status_code == 200

    assert signed_in.delete(f"/api/projects/{project_id}/documents/{first['id']}").status_code == 204

    assert [topic["name"] for topic in topics(signed_in, project_id)] == ["Networks"]
    assert signed_in.delete(f"/api/projects/{project_id}/documents/{second['id']}").status_code == 204
    assert topics(signed_in, project_id) == []


def test_organising_reports_model_problems(signed_in, tree_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)

    tree_model.replies = ["Here is a map!", "Topics: training"]
    unusable = organise(signed_in, project_id)
    assert unusable.status_code == 400
    assert "usable mind map JSON" in unusable.json()["detail"]

    tree_model.replies = [tree_reply(("Nothing", [node(999999)]))]
    empty = organise(signed_in, project_id)
    assert empty.status_code == 400
    assert "didn't place any" in empty.json()["detail"]

    tree_model.error = "model offline"
    assert organise(signed_in, project_id).json()["detail"] == "model offline"
    assert [topic["name"] for topic in topics(signed_in, project_id)] == ["Course topics"]


def test_organising_needs_concepts_and_an_owner(signed_in, other_user):
    empty_project = create_project(signed_in, "Empty")
    assert "no concepts to organise" in organise(signed_in, empty_project).json()["detail"]
    project_id = create_project(signed_in)
    upload(signed_in, project_id, "week1.md", GRADIENT)

    other_user()

    assert organise(signed_in, project_id).status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/concepts/topics").status_code == 404


def test_replies_are_cleaned_before_they_reach_the_database():
    reply = json.dumps({"topics": [
        {"name": "  Training  ", "concepts": [node(1, node(2, node(3, node(4, node(5)))), node(99)), node(1)]},
        {"name": "", "concepts": [node(6)]},
        {"name": "Empty", "concepts": [node(42)]},
        {"name": "Later", "concepts": [node(6)]},
    ]})

    plans = parse_reply(reply, {1, 2, 3, 4, 5, 6})

    assert [plan.name for plan in plans] == ["Training", "Later"]
    assert plans[0].placements == [
        {"concept_id": 1, "parent_id": None, "position": 0},
        {"concept_id": 2, "parent_id": 1, "position": 0},
        {"concept_id": 3, "parent_id": 2, "position": 0},
        {"concept_id": 4, "parent_id": 2, "position": 1},
        {"concept_id": 5, "parent_id": 2, "position": 2},
    ]
    assert plans[1].placements == [{"concept_id": 6, "parent_id": None, "position": 0}]


@pytest.mark.parametrize("text", ["Sure!", '{"topics": "nope"}', '{"topics": [{"name": "A", "concepts": [{"id": "x"}]}]}'])
def test_replies_that_are_not_tree_json_are_rejected(text):
    with pytest.raises(ConceptTreeError):
        parse_reply(text, {1})


def test_prompts_list_every_concept_with_its_description():
    prompt = build_prompt([
        {"id": 1, "name": "Gradient Descent", "description": "Steps  against\nthe gradient.", "chunk_count": 3},
        {"id": 2, "name": "Momentum", "description": "", "chunk_count": 1},
    ])

    assert prompt == "Concepts:\n- 1: Gradient Descent — Steps against the gradient. (3 passages)\n- 2: Momentum (1 passage)"
