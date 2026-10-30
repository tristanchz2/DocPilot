def create_project(client, title="Untitled project"):
    response = client.post("/api/projects", json={"title": title})
    assert response.status_code == 201, response.text
    return response.json()


def test_new_project_starts_unpinned_and_unarchived(signed_in):
    project = create_project(signed_in, "Lecture notes")
    assert project["title"] == "Lecture notes"
    assert project["is_pinned"] is False
    assert project["is_archived"] is False


def test_new_projects_use_the_default_mode_and_accept_supported_modes(signed_in):
    assert create_project(signed_in)["expert"] == "basic"
    req_res = signed_in.post("/api/projects", json={"title": "Specs", "expert": "requirement"})
    assert req_res.status_code == 201, req_res.text
    assert req_res.json()["expert"] == "requirement"

    acad_res = signed_in.post("/api/projects", json={"title": "Bio", "expert": "academic"})
    assert acad_res.status_code == 201, acad_res.text
    assert acad_res.json()["expert"] == "academic"

    assert signed_in.post("/api/projects", json={"title": "Odd", "expert": "legal"}).status_code == 422


def test_expert_cannot_be_changed_after_creation(signed_in):
    project = create_project(signed_in)
    assert project["expert"] == "basic"

    response = signed_in.patch(f"/api/projects/{project['id']}", json={"expert": "academic"})
    assert response.status_code == 400, response.text
    assert "Project mode cannot be changed" in response.json()["detail"]

    renamed = signed_in.patch(f"/api/projects/{project['id']}", json={"title": "Renamed"}).json()
    assert renamed["expert"] == "basic"
    assert renamed["title"] == "Renamed"


def test_projects_are_listed_for_their_owner(signed_in):
    create_project(signed_in, "One")
    create_project(signed_in, "Two")
    titles = [project["title"] for project in signed_in.get("/api/projects").json()]
    assert sorted(titles) == ["One", "Two"]


def test_project_can_be_fetched_by_id(signed_in):
    project = create_project(signed_in)
    response = signed_in.get(f"/api/projects/{project['id']}")
    assert response.status_code == 200
    assert response.json()["id"] == project["id"]


def test_title_can_be_renamed(signed_in):
    project = create_project(signed_in)
    response = signed_in.patch(f"/api/projects/{project['id']}", json={"title": "Renamed"})
    assert response.status_code == 200
    assert response.json()["title"] == "Renamed"


def test_title_is_trimmed_and_cannot_be_blank(signed_in):
    project = create_project(signed_in)
    assert signed_in.post("/api/projects", json={"title": "  padded  "}).json()["title"] == "padded"
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"title": "   "}).status_code == 422


def test_title_length_is_capped(signed_in):
    assert signed_in.post("/api/projects", json={"title": "x" * 201}).status_code == 422


def test_pin_can_be_toggled(signed_in):
    project = create_project(signed_in)
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"is_pinned": True}).json()["is_pinned"] is True
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"is_pinned": False}).json()["is_pinned"] is False


def test_archive_can_be_toggled(signed_in):
    project = create_project(signed_in)
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"is_archived": True}).json()["is_archived"] is True
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"is_archived": False}).json()["is_archived"] is False


def test_archiving_can_clear_the_pin_in_one_request(signed_in):
    project = create_project(signed_in)
    signed_in.patch(f"/api/projects/{project['id']}", json={"is_pinned": True})
    updated = signed_in.patch(
        f"/api/projects/{project['id']}", json={"is_archived": True, "is_pinned": False}
    ).json()
    assert updated["is_archived"] is True
    assert updated["is_pinned"] is False


def test_untouched_flags_survive_a_rename(signed_in):
    project = create_project(signed_in)
    signed_in.patch(f"/api/projects/{project['id']}", json={"is_archived": True})
    updated = signed_in.patch(f"/api/projects/{project['id']}", json={"title": "Renamed"}).json()
    assert updated["is_archived"] is True


def test_empty_patch_is_rejected(signed_in):
    project = create_project(signed_in)
    assert signed_in.patch(f"/api/projects/{project['id']}", json={}).status_code == 400


def test_project_can_be_deleted(signed_in):
    project = create_project(signed_in)
    assert signed_in.delete(f"/api/projects/{project['id']}").status_code == 204
    assert signed_in.get(f"/api/projects/{project['id']}").status_code == 404


def test_deleting_a_project_removes_its_files_from_storage(signed_in):
    import io

    import pytest

    from app.services.documents.storage_service import storage_service

    project = create_project(signed_in)
    uploaded = signed_in.post(
        f"/api/projects/{project['id']}/documents",
        files={"file": ("notes.md", io.BytesIO(b"# Notes\n\nSome notes."), "text/markdown")},
    )
    assert uploaded.status_code == 201, uploaded.text
    key = uploaded.json()["document"]["storage_key"]
    assert storage_service.download_file(key)

    assert signed_in.delete(f"/api/projects/{project['id']}").status_code == 204

    with pytest.raises(FileNotFoundError):
        storage_service.download_file(key)


def test_deleting_a_missing_project_is_a_404(signed_in):
    assert signed_in.delete("/api/projects/999999").status_code == 404


def test_projects_require_a_session(client):
    assert client.get("/api/projects").status_code == 401
    assert client.post("/api/projects", json={"title": "Sneaky"}).status_code == 401


def test_another_user_cannot_see_or_change_a_project(signed_in, other_user):
    project = create_project(signed_in, "Private")
    other_user()
    assert signed_in.get("/api/projects").json() == []
    assert signed_in.get(f"/api/projects/{project['id']}").status_code == 404
    assert signed_in.patch(f"/api/projects/{project['id']}", json={"title": "Stolen"}).status_code == 404
    assert signed_in.delete(f"/api/projects/{project['id']}").status_code == 404
