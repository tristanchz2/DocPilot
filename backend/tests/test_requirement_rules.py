"""FR <-> rule (BR/NFR/constraint) matching through the LangGraph workflow.

Documents contribute the rules; functional requirements are authored through the FR
surface and confirmed, which is what puts them in scope for matching.
"""
import io
import json

RULES_SRS = b"""# Payments SRS

## NFR1 - Checkout latency

The checkout shall complete within two seconds.

## BR1 - Refund window

A refund is allowed within 14 days of purchase.

## NFR2 - Data protection

All customer data must be encrypted at rest.
"""

FR_ITEMS = [
    {"code": "FR1", "text": "The system shall charge the customer's card when the checkout completes.", "feature": "Checkout"},
    {"code": "FR2", "text": "The system shall accept a refund request for a completed order.", "feature": "Refunds"},
]

FAST_SRS = b"""# Checkout SRS

## NFR1 - Checkout latency

The checkout shall respond within 50 ms.
"""

FAST_FR = [
    {"code": "FR1", "text": "The checkout shall respond within 30 ms.", "feature": "Checkout"},
]


def create_project(client, expert="requirement", title="Rules"):
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id, body=RULES_SRS, filename="srs.md"):
    response = client.post(
        f"/api/projects/{project_id}/documents",
        files={"file": (filename, io.BytesIO(body), "text/markdown")},
    )
    assert response.status_code == 201, response.text
    return response.json()["document"]


def requirement_ids(client, project_id):
    response = client.get(f"/api/projects/{project_id}/requirements")
    assert response.status_code == 200, response.text
    return {row["code"]: row["id"] for row in response.json()["requirements"]}


def rules_for(client, project_id, requirement_id):
    response = client.get(f"/api/projects/{project_id}/requirements/{requirement_id}/rules")
    assert response.status_code == 200, response.text
    return response.json()


def test_new_functional_requirements_link_to_relevant_rules(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    card = rules_for(signed_in, project_id, ids["FR1"])
    assert [link["rule"]["code"] for link in card["rules"]] == ["NFR1"]
    assert card["rules"][0]["strength"] == "must"
    assert card["rules"][0]["rationale"]

    refund = rules_for(signed_in, project_id, ids["FR2"])
    assert [link["rule"]["code"] for link in refund["rules"]] == ["BR1"]


def test_global_rule_is_not_materialised_per_requirement(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    body = rules_for(signed_in, project_id, ids["FR1"])
    assert [link["rule"]["code"] for link in body["global"]] == ["NFR2"]
    assert "NFR2" not in [link["rule"]["code"] for link in body["rules"]]


def test_project_wide_rules_are_read_once_not_per_requirement(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    listed = signed_in.get(f"/api/projects/{project_id}/requirements/rules/global")
    assert listed.status_code == 200, listed.text
    assert [link["rule"]["code"] for link in listed.json()["global"]] == ["NFR2"]

    # The count on the FR list is about that requirement only, not the project-wide extras.
    card = rules_for(signed_in, project_id, ids["FR1"])
    frs = signed_in.get(f"/api/projects/{project_id}/frs").json()["frs"]
    fr1 = [row for row in frs if row["id"] == ids["FR1"]][0]
    assert fr1["rule_count"] == len(card["rules"]) == 1
    # Project-wide rules are not stored per FR, but the list surface still reports them.
    assert fr1["global_rule_count"] == len(card["global"]) == 1
    assert fr1["non_functional_count"] == 1
    assert fr1["business_rule_count"] == 0
    assert fr1["constraint_count"] == 0


def test_a_rule_that_becomes_scoped_loses_its_project_wide_edge(signed_in, fr_factory):
    from app import database

    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)
    assert [link["rule"]["code"] for link in rules_for(signed_in, project_id, ids["FR1"])["global"]] == ["NFR2"]

    database.clear_global_rules(project_id, [ids["NFR2"]])
    assert signed_in.get(f"/api/projects/{project_id}/requirements/rules/global").json()["global"] == []


def test_clearing_a_global_edge_keeps_a_human_decision(signed_in, fr_factory):
    from app import database

    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)
    edge_id = rules_for(signed_in, project_id, ids["FR1"])["global"][0]["edge_id"]
    signed_in.patch(f"/api/projects/{project_id}/requirements/rules/{edge_id}", json={"status": "dismissed"})

    database.clear_global_rules(project_id, [ids["NFR2"]])

    global_rules = signed_in.get(f"/api/projects/{project_id}/requirements/rules/global").json()["global"]
    assert [(link["rule"]["code"], link["status"]) for link in global_rules] == [("NFR2", "dismissed")]


def test_reverse_lookup_lists_functional_requirements(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    response = signed_in.get(
        f"/api/projects/{project_id}/requirements/rules", params={"rule_id": ids["NFR1"]}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["rule"]["code"] == "NFR1"
    assert [link["fr"]["code"] for link in body["links"]] == ["FR1"]


def test_global_rule_reverse_lookup_has_no_functional_requirements(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    body = signed_in.get(
        f"/api/projects/{project_id}/requirements/rules", params={"rule_id": ids["NFR2"]}
    ).json()
    assert [(link["scope"], link["fr"]) for link in body["links"]] == [("global", None)]


def test_human_decision_survives_a_forced_rerun(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    edge_id = rules_for(signed_in, project_id, ids["FR1"])["rules"][0]["edge_id"]
    patched = signed_in.patch(
        f"/api/projects/{project_id}/requirements/rules/{edge_id}", json={"status": "dismissed"}
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["status"] == "dismissed"
    assert patched.json()["origin"] == "user"

    # The decision is kept visible so the panel can offer to undo it.
    after_dismiss = rules_for(signed_in, project_id, ids["FR1"])["rules"]
    assert [(link["rule"]["code"], link["status"]) for link in after_dismiss] == [("NFR1", "dismissed")]

    reanalyse = signed_in.post(
        f"/api/projects/{project_id}/requirements/rules/analyse", json={"force": True}
    )
    assert reanalyse.status_code == 202, reanalyse.text
    after_rerun = rules_for(signed_in, project_id, ids["FR1"])["rules"]
    assert [(link["rule"]["code"], link["status"]) for link in after_rerun] == [("NFR1", "dismissed")]

    reverse = signed_in.get(
        f"/api/projects/{project_id}/requirements/rules", params={"rule_id": ids["NFR1"]}
    ).json()
    dismissed = [link for link in reverse["links"] if link["edge_id"] == edge_id]
    assert dismissed and dismissed[0]["status"] == "dismissed"


def test_a_dismissed_rule_can_be_switched_back_on(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    edge_id = rules_for(signed_in, project_id, ids["FR1"])["rules"][0]["edge_id"]
    signed_in.patch(f"/api/projects/{project_id}/requirements/rules/{edge_id}", json={"status": "dismissed"})
    assert rules_for(signed_in, project_id, ids["FR1"])["rules"][0]["status"] == "dismissed"

    restored = signed_in.patch(
        f"/api/projects/{project_id}/requirements/rules/{edge_id}", json={"status": "active"}
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["status"] == "active"
    assert rules_for(signed_in, project_id, ids["FR1"])["rules"][0]["status"] == "active"


def test_fr_and_its_rule_warn_when_values_disagree(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id, body=FAST_SRS)
    fr_factory(signed_in, project_id, FAST_FR)
    ids = requirement_ids(signed_in, project_id)

    body = rules_for(signed_in, project_id, ids["FR1"])
    assert [
        (conflict["kind"], conflict["source"]["code"], conflict["target"]["code"], conflict["needs_reconcile"])
        for conflict in body["conflicts"]
    ] == [("fr_rule", "FR1", "NFR1", True)]
    # The cross-type edge is surfaced inside the FR-rule panel, not in the
    # requirement-to-requirement conflicts list.
    assert signed_in.get(f"/api/projects/{project_id}/requirements/links").json()["links"] == []

    decided = signed_in.patch(
        f"/api/projects/{project_id}/requirements/links/{body['conflicts'][0]['link_id']}",
        json={"resolution": "dismissed"},
    )
    assert decided.status_code == 200, decided.text
    assert rules_for(signed_in, project_id, ids["FR1"])["conflicts"] == []


def test_a_semantic_fr_rule_conflict_comes_from_the_model(signed_in, fr_factory):
    import app.database as database
    from app.services.requirements.requirement_link_service import sync_fr_rule_conflicts

    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(
        signed_in,
        project_id,
        [{"code": "FR1", "text": "The checkout shall complete within five seconds.", "feature": "Checkout"}],
    )
    ids = requirement_ids(signed_in, project_id)

    # The deterministic pass only compares named metrics and parameter counts; "within
    # five seconds" versus "within two seconds" needs the model.
    assert rules_for(signed_in, project_id, ids["FR1"])["conflicts"] == []

    with database.connect() as connection:
        user_id = connection.execute("SELECT user_id FROM projects WHERE id = %s", (project_id,)).fetchone()["user_id"]
    sync_fr_rule_conflicts(project_id, user_id, database.get_user_settings(user_id), use_llm=True)

    body = rules_for(signed_in, project_id, ids["FR1"])
    assert [
        (conflict["kind"], conflict["source"]["code"], conflict["target"]["code"], conflict["relation"])
        for conflict in body["conflicts"]
    ] == [("fr_rule", "FR1", "NFR1", "contradiction")]

    # A later deterministic refresh must not erase a finding that only the model can make.
    sync_fr_rule_conflicts(project_id)
    after = rules_for(signed_in, project_id, ids["FR1"])
    assert [(conflict["source"]["code"], conflict["target"]["code"]) for conflict in after["conflicts"]] == [
        ("FR1", "NFR1")
    ]


def test_a_global_rule_can_be_ignored_for_one_fr_only(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    first = rules_for(signed_in, project_id, ids["FR1"])["global"][0]
    assert (first["rule"]["code"], first["status"], first["overridden"]) == ("NFR2", "active", False)

    ignored = signed_in.patch(
        f"/api/projects/{project_id}/requirements/{ids['FR1']}/rules/overrides/{ids['NFR2']}",
        json={"status": "dismissed"},
    )
    assert ignored.status_code == 200, ignored.text
    assert (ignored.json()["status"], ignored.json()["overridden"]) == ("dismissed", True)

    first_after = rules_for(signed_in, project_id, ids["FR1"])["global"][0]
    assert (first_after["status"], first_after["overridden"]) == ("dismissed", True)
    other_after = rules_for(signed_in, project_id, ids["FR2"])["global"][0]
    assert (other_after["status"], other_after["overridden"]) == ("active", False)

    restored = signed_in.patch(
        f"/api/projects/{project_id}/requirements/{ids['FR1']}/rules/overrides/{ids['NFR2']}",
        json={"status": "active"},
    )
    assert restored.status_code == 200, restored.text
    assert (restored.json()["status"], restored.json()["overridden"]) == ("active", False)
    assert rules_for(signed_in, project_id, ids["FR1"])["global"][0]["status"] == "active"


def test_a_rule_can_be_deleted_from_the_whole_project(signed_in, fr_factory):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)
    assert [link["rule"]["code"] for link in rules_for(signed_in, project_id, ids["FR1"])["rules"]] == ["NFR1"]

    deleted = signed_in.delete(f"/api/projects/{project_id}/requirements/rule-library/{ids['NFR1']}")
    assert deleted.status_code == 204, deleted.text

    remaining = requirement_ids(signed_in, project_id)
    assert "NFR1" not in remaining
    assert rules_for(signed_in, project_id, ids["FR1"])["rules"] == []
    assert signed_in.delete(f"/api/projects/{project_id}/requirements/rule-library/{ids['NFR1']}").status_code == 404


def test_fr_rules_warn_about_disagreeing_rules(signed_in, fr_factory):
    from app import database

    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)

    database.upsert_requirement_rules(project_id, [
        {"fr_id": ids["FR1"], "rule_id": ids["NFR1"], "strength": "must", "rationale": "Checkout must stay fast."},
        {"fr_id": ids["FR1"], "rule_id": ids["BR1"], "strength": "must", "rationale": "Refunds are allowed."},
    ])
    database.replace_requirement_links(project_id, [ids["NFR1"], ids["BR1"]], [{
        "source_id": ids["NFR1"],
        "target_id": ids["BR1"],
        "relation": "refinement",
        "needs_reconcile": True,
        "explanation": "30 ms versus 50 ms for the same response.",
    }])

    body = rules_for(signed_in, project_id, ids["FR1"])
    assert [(conflict["source"]["code"], conflict["target"]["code"], conflict["needs_reconcile"]) for conflict in body["conflicts"]] == [
        ("NFR1", "BR1", True)
    ]

    link_id = body["conflicts"][0]["link_id"]
    decided = signed_in.patch(
        f"/api/projects/{project_id}/requirements/links/{link_id}", json={"resolution": "dismissed"}
    )
    assert decided.status_code == 200, decided.text
    assert rules_for(signed_in, project_id, ids["FR1"])["conflicts"] == []


def test_fr_rules_do_not_warn_about_duplicates_or_plain_refinements(signed_in, fr_factory):
    from app import database

    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)
    database.upsert_requirement_rules(project_id, [
        {"fr_id": ids["FR1"], "rule_id": ids["NFR1"], "strength": "must", "rationale": ""},
        {"fr_id": ids["FR1"], "rule_id": ids["BR1"], "strength": "must", "rationale": ""},
    ])
    database.replace_requirement_links(project_id, [ids["NFR1"], ids["BR1"]], [{
        "source_id": ids["NFR1"],
        "target_id": ids["BR1"],
        "relation": "refinement",
        "needs_reconcile": False,
        "explanation": "A narrower rule.",
    }])

    assert rules_for(signed_in, project_id, ids["FR1"])["conflicts"] == []


def test_analyse_endpoint_reports_completion(signed_in):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)

    response = signed_in.post(f"/api/projects/{project_id}/requirements/rules/analyse", json={})
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["pending"] == 0
    assert body["running"] is False
    assert body["error"] == ""


def test_matching_is_rejected_for_non_requirement_projects(signed_in):
    project_id = create_project(signed_in, expert="basic")
    response = signed_in.post(f"/api/projects/{project_id}/requirements/rules/analyse", json={})
    assert response.status_code == 400


def test_rule_scope_is_asked_in_one_batch(signed_in, fr_factory, rule_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)  # three rules: NFR1, BR1, NFR2
    fr_factory(signed_in, project_id, FR_ITEMS)

    rule_model.calls.clear()
    reanalyse = signed_in.post(f"/api/projects/{project_id}/requirements/rules/analyse", json={"force": True})
    assert reanalyse.status_code == 202, reanalyse.text

    scope_prompts = [call for call in rule_model.calls if "<functional_requirement" not in call]
    assert len(scope_prompts) == 1, scope_prompts
    assert scope_prompts[0].count("<rule ") == 3


def test_recall_reserves_slots_for_every_rule_kind(monkeypatch):
    from app.services.requirements import requirement_rule_service as svc

    pool = [{"id": 1, "kind": "functional", "code": "FR1", "feature": "Checkout",
             "text": "The system shall charge the customer's card.", "title": "", "embedded": True}]
    pool += [{"id": 100 + n, "kind": "constraint", "code": "", "feature": "Checkout",
              "text": f"Endpoint specification {n} for the charge flow.", "title": ""} for n in range(40)]
    pool.append({"id": 900, "kind": "non_functional", "code": "NFR1", "feature": "",
                 "text": "All externally accessible endpoints must use TLS.", "title": ""})
    pool.append({"id": 901, "kind": "business_rule", "code": "BR1", "feature": "",
                 "text": "Refunds are allowed within 14 days.", "title": ""})

    # Endpoint specs outrank everything else by distance, which is the real-world failure: they
    # restate the requirement, so a plain top-N neighbour list pushes the rules out entirely.
    def neighbours(project_id, requirement_id, limit, kinds=None):
        ids = [r["id"] for r in pool
               if r["id"] != requirement_id and (kinds is None or r["kind"] in kinds)]
        return ids[:limit]

    monkeypatch.setattr(svc, "embedding_neighbours", neighbours)
    picked = svc.recall(1, pool[0], pool, ("non_functional", "business_rule", "constraint"))

    assert len(picked) <= svc.MAX_CANDIDATES
    kinds = {r["kind"] for r in pool if r["id"] in picked}
    assert kinds == {"non_functional", "business_rule", "constraint"}


def test_a_scope_verdict_that_is_missing_or_odd_counts_as_scoped():
    from app.services.requirements.requirement_rule_service import build_triage_prompt, parse_triage

    rules = [{"id": n, "code": f"R{n}", "kind": "non_functional", "text": f"Rule number {n}."} for n in range(1, 22)]
    assert build_triage_prompt(rules).count("<rule ") == 21

    allowed = {rule["id"] for rule in rules}
    found = parse_triage(
        '{"rules": [{"id": 1, "scope": "GLobal", "why": "Every endpoint."},'
        ' {"id": 2, "scope": "nonsense"},'
        ' {"id": 99, "scope": "global"}]}',
        allowed,
    )
    # Unknown ids are ignored, and only a clear "global" is treated as global: a wrong global
    # drops the rule from every requirement's pool, so it must never be the fallback.
    assert found == {1: {"scope": "global", "why": "Every endpoint."}, 2: {"scope": "scoped", "why": ""}}
    assert 3 not in found


def test_a_forced_rerun_drops_edges_the_model_no_longer_finds(signed_in, fr_factory, rule_model):
    project_id = create_project(signed_in)
    upload(signed_in, project_id)
    fr_factory(signed_in, project_id, FR_ITEMS)
    ids = requirement_ids(signed_in, project_id)
    assert rules_for(signed_in, project_id, ids["FR1"])["rules"]

    # The model now finds nothing for any requirement: a rebuild must show that, not keep
    # everything an earlier pass happened to attach.
    rule_model.judge = lambda prompt: json.dumps({"rules": []})
    reanalyse = signed_in.post(f"/api/projects/{project_id}/requirements/rules/analyse", json={"force": True})
    assert reanalyse.status_code == 202, reanalyse.text

    assert rules_for(signed_in, project_id, ids["FR1"])["rules"] == []
    assert rules_for(signed_in, project_id, ids["FR2"])["rules"] == []
