def create_project(client, title="Untitled project"):
    return client.post("/api/projects", json={"title": title}).json()


def create_collection(client, title="Week 1"):
    response = client.post("/api/collections", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_collection_starts_empty(signed_in):
    collection = create_collection(signed_in, "Reading")
    assert collection["title"] == "Reading"
    assert collection["project_ids"] == []


def test_collections_are_listed_for_their_owner(signed_in):
    create_collection(signed_in, "One")
    create_collection(signed_in, "Two")
    assert sorted(item["title"] for item in signed_in.get("/api/collections").json()) == ["One", "Two"]


def test_blank_title_is_rejected(signed_in):
    assert signed_in.post("/api/collections", json={"title": "   "}).status_code == 422


def test_project_can_be_added_and_removed(signed_in):
    project = create_project(signed_in)
    collection = create_collection(signed_in)
    added = signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": project["id"]})
    assert added.status_code == 200
    assert added.json()["project_ids"] == [project["id"]]

    removed = signed_in.delete(f"/api/collections/{collection['id']}/projects/{project['id']}")
    assert removed.status_code == 200
    assert removed.json()["project_ids"] == []


def test_adding_the_same_project_twice_is_idempotent(signed_in):
    project = create_project(signed_in)
    collection = create_collection(signed_in)
    body = {"project_id": project["id"]}
    signed_in.post(f"/api/collections/{collection['id']}/projects", json=body)
    second = signed_in.post(f"/api/collections/{collection['id']}/projects", json=body)
    assert second.status_code == 200
    assert second.json()["project_ids"] == [project["id"]]


def test_a_project_can_belong_to_several_collections(signed_in):
    project = create_project(signed_in)
    first = create_collection(signed_in, "First")
    second = create_collection(signed_in, "Second")
    for collection in (first, second):
        signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": project["id"]})
    listed = signed_in.get("/api/collections").json()
    assert all(item["project_ids"] == [project["id"]] for item in listed)


def test_collection_can_be_renamed(signed_in):
    collection = create_collection(signed_in)
    response = signed_in.patch(f"/api/collections/{collection['id']}", json={"title": "Renamed"})
    assert response.status_code == 200
    assert response.json()["title"] == "Renamed"


def test_deleting_a_collection_keeps_the_projects(signed_in):
    project = create_project(signed_in)
    collection = create_collection(signed_in)
    signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": project["id"]})
    assert signed_in.delete(f"/api/collections/{collection['id']}").status_code == 204
    assert signed_in.get("/api/collections").json() == []
    assert signed_in.get(f"/api/projects/{project['id']}").status_code == 200


def test_deleting_a_project_removes_it_from_collections(signed_in):
    project = create_project(signed_in)
    collection = create_collection(signed_in)
    signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": project["id"]})
    signed_in.delete(f"/api/projects/{project['id']}")
    assert signed_in.get("/api/collections").json()[0]["project_ids"] == []


def test_missing_collection_returns_404(signed_in):
    assert signed_in.patch("/api/collections/999999", json={"title": "Nope"}).status_code == 404
    assert signed_in.delete("/api/collections/999999").status_code == 404


def test_unknown_project_cannot_be_added(signed_in):
    collection = create_collection(signed_in)
    response = signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": 999999})
    assert response.status_code == 404


def test_collections_require_a_session(client):
    assert client.get("/api/collections").status_code == 401
    assert client.post("/api/collections", json={"title": "Sneaky"}).status_code == 401


def test_another_user_cannot_reach_a_collection(signed_in, other_user):
    project = create_project(signed_in)
    collection = create_collection(signed_in, "Private")
    other_user()
    assert signed_in.get("/api/collections").json() == []
    assert signed_in.patch(f"/api/collections/{collection['id']}", json={"title": "Stolen"}).status_code == 404
    assert signed_in.delete(f"/api/collections/{collection['id']}").status_code == 404
    assert signed_in.post(f"/api/collections/{collection['id']}/projects", json={"project_id": project["id"]}).status_code == 404


def test_a_project_from_another_user_cannot_be_collected(signed_in, other_user, mailbox):
    victim_project = create_project(signed_in, "Private")
    other_user()
    collection = create_collection(signed_in, "Mine")
    response = signed_in.post(
        f"/api/collections/{collection['id']}/projects", json={"project_id": victim_project["id"]}
    )
    assert response.status_code == 404
