import io
import json

import pytest

from app.services.visualization.chart_service import ChartError, heuristic_form, parse_spec, pick_table
from app.services.visualization.table_service import extract_tables, numeric_columns, parse_number

REPORT = b"""# Quarterly report

Some introduction text.

## Revenue by region

| Region | 2023 | 2024 |
|---|---:|---:|
| North | 1,200 | 1,450 |
| South | 980 | 1,010 |
| West | 640 | 820 |

## Headcount

Table 2: Staff per office

| Office | Staff |
| --- | --- |
| Sydney | 42 |
| Perth | 17 |
"""


def create_project(client, title: str = "Reports", expert: str = "basic") -> int:
    return client.post("/api/projects", json={"title": title, "expert": expert}).json()["id"]


def upload(client, project_id: int, filename: str, body: bytes) -> dict:
    response = client.post(f"/api/projects/{project_id}/documents", files={"file": (filename, io.BytesIO(body), "text/markdown")})
    assert response.status_code == 201, response.text
    return response.json()["document"]


def chart(client, project_id: int, question: str, **body):
    return client.post(f"/api/projects/{project_id}/charts", json={"question": question, **body})


def test_tables_are_listed_and_charted_from_their_own_numbers(signed_in, chart_model):
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "report.md", REPORT)

    tables = signed_in.get(f"/api/projects/{project_id}/tables").json()
    assert [(table["title"], table["header"], table["numeric"], table["rows"]) for table in tables] == [
        ("Revenue by region", ["Region", "2023", "2024"], ["2023", "2024"], 3),
        ("Staff per office", ["Office", "Staff"], ["Staff"], 2),
    ]
    assert all(table["document_id"] == doc["id"] and table["filename"] == "report.md" for table in tables)

    response = chart(signed_in, project_id, "Chart the revenue by region")

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["form"] == "grouped_bar"
    assert body["x"] == {"name": "Region", "values": ["North", "South", "West"]}
    assert body["series"] == [{"name": "2023", "values": [1200.0, 980.0, 640.0]}, {"name": "2024", "values": [1450.0, 1010.0, 820.0]}]
    assert body["title"] == "Revenue by region chart"
    assert body["source"]["filename"] == "report.md" and body["source"]["table_index"] == 0 and body["source"]["table_title"] == "Revenue by region"
    assert body["source"]["header"] == ["Region", "2023", "2024"] and body["source"]["rows"] == 3
    prompt = chart_model.calls[0]
    assert prompt.startswith("Question: Chart the revenue by region")
    assert "Numeric columns: 2023, 2024" in prompt and "Region\t2023\t2024\nNorth\t1,200\t1,450" in prompt

    staff = chart(signed_in, project_id, "How many staff per office?").json()
    assert staff["form"] == "bar" and staff["series"] == [{"name": "Staff", "values": [42.0, 17.0]}]
    assert staff["source"]["table_index"] == 1

    pinned = chart(signed_in, project_id, "chart this", document_id=doc["id"], table_index=1).json()
    assert pinned["source"]["table_title"] == "Staff per office"


def test_questions_without_a_matching_table_are_refused(signed_in, chart_model, other_user):
    project_id = create_project(signed_in)
    assert chart(signed_in, project_id, "chart anything").status_code == 404
    upload(signed_in, project_id, "report.md", REPORT)
    missing = chart(signed_in, project_id, "chart the weather forecast")
    assert missing.status_code == 404
    assert "No table" in missing.json()["detail"]
    chart_model.error = "model offline"
    assert chart(signed_in, project_id, "chart the revenue").status_code == 400
    assert chart_model.calls

    other_user()

    assert chart(signed_in, project_id, "chart the revenue").status_code == 404
    assert signed_in.get(f"/api/projects/{project_id}/tables").status_code == 404


def test_tables_survive_being_split_across_chunks(signed_in):
    rows = "\n".join(f"| Item {number} | {number * 3} | {number * 7} |" for number in range(1, 121))
    big = f"# Inventory\n\n| Item | Stock | Price |\n|---|---|---|\n{rows}\n".encode()
    project_id = create_project(signed_in)
    doc = upload(signed_in, project_id, "inventory.md", big)
    assert signed_in.get(f"/api/projects/{project_id}/documents/{doc['id']}").json()["total_chunks"] > 1

    tables = signed_in.get(f"/api/projects/{project_id}/tables").json()

    assert len(tables) == 1 and tables[0]["rows"] == 120 and tables[0]["numeric"] == ["Stock", "Price"]


@pytest.mark.parametrize(
    "cell, expected",
    [("1,200", 1200.0), ("$3.5M", 3_500_000.0), ("(12)", -12.0), ("12.5%", 12.5), ("−7", -7.0), ("2.1k", 2100.0), ("—", None), ("n/a", None), ("North", None), ("2023", 2023.0)],
)
def test_numbers_are_parsed_from_table_cells(cell, expected):
    assert parse_number(cell) == expected


def test_markdown_tables_are_extracted_with_their_titles():
    tables = extract_tables(REPORT.decode())

    assert [table["title"] for table in tables] == ["Revenue by region", "Staff per office"]
    assert tables[0]["rows"][0] == ["North", "1,200", "1,450"]
    assert list(numeric_columns(tables[0])) == ["2023", "2024"]
    assert extract_tables("| a |\n|---|\n| 1 |\nno table here") == []
    assert extract_tables("### Table 3: Fees by year\n\n| Year | Fee |\n|---|---|\n| 2024 | 10 |")[0]["title"] == "Fees by year"


def test_specs_are_validated_against_the_table():
    table = {
        "title": "Sales", "filename": "r.md", "document_id": 1, "index": 0, "chunk_index": 0,
        "header": ["Year", "Sales", "Notes"], "rows": [["2022", "10", "x"], ["2023", "12", "y"], ["2024", "15", "z"]], "numeric": ["Year", "Sales"],
    }

    spec = parse_spec(json.dumps({"title": "", "form": "pie", "x": "year", "series": ["sales", "Notes", "Missing"], "note": "  Up  every year "}), table, "sales over time")

    assert spec["form"] == "line" and spec["x"]["name"] == "Year" and spec["series"] == [{"name": "Sales", "values": [10.0, 12.0, 15.0]}]
    assert spec["title"] == "Sales" and spec["note"] == "Up every year"
    assert parse_spec(json.dumps({"form": "stat", "x": "", "series": ["Sales"]}), table, "q")["form"] == "line"
    assert heuristic_form(["Q1 2024", "Q2 2024"], 2) == "line" and heuristic_form(["North", "South"], 2) == "grouped_bar"
    with pytest.raises(ChartError):
        parse_spec("not json", table, "q")
    with pytest.raises(ChartError):
        parse_spec(json.dumps({"series": ["Notes"]}), {**table, "header": ["Name", "Notes"], "rows": [["a", "x"]], "numeric": []}, "q")
    assert pick_table("chart the staff", [{**table, "title": "Sales"}, {**table, "title": "Staff per office", "index": 1}])["index"] == 1
    assert pick_table("chart the weather", [{**table, "title": "Sales"}, {**table, "title": "Staff", "index": 1}]) is None
