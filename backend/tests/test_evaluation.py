import json

from app.evaluation.evaluate_requirements import evaluate, format_report, main, match_requirements

SYSTEM = {
    "requirements": [
        {"id": 1, "code": "FR-1", "title": "Login", "text": "The system shall let a user log in with email and password.", "kind": "functional", "feature": "Account"},
        {"id": 2, "code": "", "title": "Latency", "text": "The system shall confirm a payment within two seconds.", "kind": "non_functional", "feature": "Checkout"},
        {"id": 3, "code": "BR-9", "title": "Made up", "text": "Something the document never said.", "kind": "business_rule", "feature": ""},
        {"id": 4, "code": "", "title": "Fast confirmation", "text": "The system shall confirm a payment within five seconds.", "kind": "functional", "feature": "Checkout"},
    ],
    "links": [
        {"id": 1, "source_id": 2, "target_id": 4, "relation": "contradiction", "explanation": ""},
        {"id": 2, "source_id": 1, "target_id": 3, "relation": "duplicate", "explanation": ""},
    ],
}
TRUTH = {
    "requirements": [
        {"code": "FR1", "title": "Login", "text": "The system shall let a user log in with email and password.", "kind": "functional", "feature": "Account"},
        {"code": "", "title": "Checkout latency", "text": "The system shall confirm a payment within 2 seconds.", "kind": "non_functional", "feature": "Checkout"},
        {"code": "", "title": "Payment response", "text": "The system shall confirm a payment within five seconds.", "kind": "non_functional", "feature": "Checkout"},
        {"code": "FR-2", "title": "Logout", "text": "The system shall let a user log out.", "kind": "functional", "feature": "Account"},
    ],
    "links": [
        {"a": "Checkout latency", "b": "Payment response", "relation": "contradiction"},
        {"a": "FR1", "b": "FR-2", "relation": "refinement"},
        {"a": "FR1", "b": "Nowhere", "relation": "duplicate"},
    ],
}


def test_requirements_are_matched_by_code_then_by_text():
    matches = match_requirements(SYSTEM["requirements"], TRUTH["requirements"], 0.8)

    assert [(s, t, how.split()[0]) for s, t, how in matches] == [(0, 0, "code"), (3, 2, "text"), (1, 1, "text")]


def test_scores_cover_extraction_kinds_features_and_relations():
    report = evaluate(SYSTEM, TRUTH)

    assert report["extraction"] == {"tp": 3, "system": 4, "truth": 4, "precision": 0.75, "recall": 0.75, "f1": 0.75}
    assert report["kind_accuracy"] == 2 / 3
    assert report["feature_accuracy"] == 1.0
    assert report["links"]["contradiction"]["tp"] == 1 and report["links"]["contradiction"]["precision"] == 1.0 and report["links"]["contradiction"]["recall"] == 1.0
    assert report["links"]["refinement"] == {"tp": 0, "system": 0, "truth": 1, "precision": 0.0, "recall": 0.0, "f1": 0.0}
    assert report["links"]["all"]["system"] == 2 and report["links"]["all"]["truth"] == 2 and report["links"]["all"]["tp"] == 1
    assert [entry["code"] for entry in report["missed"]] == ["FR-2"]
    assert [entry["code"] for entry in report["spurious"]] == ["BR-9"]
    assert report["wrong_kind"] == [{"code": "", "expected": "non_functional", "got": "functional"}]
    assert report["missed_links"] == [{"pair": ["FR-2", "FR1"], "relation": "refinement"}]
    assert len(report["spurious_links"]) == 1 and report["spurious_links"][0]["relation"] == "duplicate"
    assert report["unresolved_truth_links"] == [{"a": "FR1", "b": "Nowhere", "relation": "duplicate"}]
    text = format_report(report)
    assert "precision  75.0%  recall  75.0%  F1  75.0%" in text
    assert "Missed requirements (1)" in text and "FR-2" in text


def test_the_script_reads_files_and_writes_a_json_report(tmp_path, capsys):
    system_file = tmp_path / "export.json"
    truth_file = tmp_path / "truth.json"
    out_file = tmp_path / "report.json"
    system_file.write_text(json.dumps(SYSTEM))
    truth_file.write_text(json.dumps(TRUTH))

    assert main(["--system", str(system_file), "--truth", str(truth_file), "--json", str(out_file)]) == 0

    assert "Requirement extraction" in capsys.readouterr().out
    assert json.loads(out_file.read_text())["extraction"]["tp"] == 3
