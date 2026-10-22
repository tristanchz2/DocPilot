import re

from pydantic import BaseModel, Field, ValidationError

from ..llm.llm_json import JsonReplyError, ask_json, json_object
from ..llm.llm_service import chat_complete
from ..requirements.requirement_link_service import words
from ..documents.summary_service import check_llm_configured
from .table_service import numeric_columns, project_tables

FORMS = ("bar", "grouped_bar", "line", "stat")
MAX_SERIES = 4
MAX_PROMPT_ROWS = 40
MAX_TITLE = 80
MAX_NOTE = 160
CALL_TIMEOUT_SECONDS = 120
TIME_LIKE = re.compile(r"^(?:(?:19|20)\d{2}(?:[-/ ]?(?:q[1-4]|h[12]|\d{1,2}))?|q[1-4](?:\s*(?:19|20)?\d{2})?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?(?:\s+(?:19|20)?\d{2})?|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|fy\s?\d{2,4}|week\s?\d+|day\s?\d+)$", re.I)

SYSTEM_PROMPT = """You turn one table from a document into a chart specification. Reply with one JSON object only:
{"title": "...", "form": "bar", "x": "<column name>", "series": ["<numeric column>"], "note": "..."}

Rules:
- x: the column whose values label the categories or time points, exactly as named in the table.
- series: one to four numeric columns, exactly as named, that answer the question. Never invent a column.
- form: line when x is a sequence of years, dates, months or quarters; grouped_bar for two or more series over categories; bar for one series over categories; stat only when the question asks for one single value.
- title: at most 80 characters, naming what is compared and the unit if the table gives one.
- note: one sentence of at most 160 characters stating only what the table shows, or "" if nothing is worth adding."""


class ChartError(RuntimeError):
    pass


class NoTableError(LookupError):
    pass


class ChartSpecReply(BaseModel):
    title: str = ""
    form: str = ""
    x: str = ""
    series: list[str] = Field(default_factory=list)
    note: str = ""


def clean(text: str, limit: int) -> str:
    return " ".join(text.split())[:limit].strip()


def time_like(values: list[str]) -> bool:
    filled = [value for value in values if value.strip()]
    return bool(filled) and all(TIME_LIKE.match(value.strip()) for value in filled)


def heuristic_form(x_values: list[str], series_count: int) -> str:
    if time_like(x_values):
        return "line"
    return "grouped_bar" if series_count > 1 else "bar"


def table_words(table: dict) -> set[str]:
    text = " ".join([table["title"], table["filename"], *table["header"], *(row[0] for row in table["rows"][:20])])
    return words(text)


def pick_table(question: str, tables: list[dict]) -> dict | None:
    if not tables:
        return None
    if len(tables) == 1:
        return tables[0]
    asked = words(question)
    scored = sorted(
        ((len(asked & table_words(table)), -table["document_id"], -table["index"], table) for table in tables),
        key=lambda entry: entry[:3],
        reverse=True,
    )
    best = scored[0]
    return best[3] if best[0] > 0 else None


def build_prompt(question: str, table: dict) -> str:
    lines = [f"Question: {question.strip()}", ""]
    lines.append(f'Table from {table["filename"]}' + (f': {table["title"]}' if table["title"] else "") + f' ({len(table["rows"])} rows)')
    lines.append("Numeric columns: " + (", ".join(table["numeric"]) or "none"))
    lines.append("")
    lines.append("\t".join(table["header"]))
    for row in table["rows"][:MAX_PROMPT_ROWS]:
        lines.append("\t".join(row))
    if len(table["rows"]) > MAX_PROMPT_ROWS:
        lines.append(f"… {len(table['rows']) - MAX_PROMPT_ROWS} more rows")
    return "\n".join(lines)


def parse_spec(reply: str, table: dict, question: str) -> dict:
    try:
        parsed = ChartSpecReply.model_validate(json_object(reply))
    except (JsonReplyError, ValidationError) as exc:
        raise ChartError(str(exc).splitlines()[0]) from None
    header = table["header"]
    by_fold = {name.casefold(): name for name in header}
    numeric = numeric_columns(table)
    series = []
    for name in parsed.series:
        actual = by_fold.get(name.strip().casefold())
        if actual and actual in numeric and actual not in series:
            series.append(actual)
    if not series:
        series = [name for name in header if name in numeric][:1]
    if not series:
        raise ChartError("The table has no numeric column to chart.")
    series = series[:MAX_SERIES]
    x = by_fold.get(parsed.x.strip().casefold())
    if x is None or x in series:
        candidates = [name for name in header if name not in series]
        x = next(
            (name for name in candidates if time_like([row[header.index(name)] for row in table["rows"]])),
            next((name for name in candidates if name not in numeric), candidates[0] if candidates else header[0]),
        )
    x_values = [row[header.index(x)] for row in table["rows"]]
    form = parsed.form.strip().lower()
    if form not in FORMS:
        form = heuristic_form(x_values, len(series))
    if form == "stat" and len(table["rows"]) != 1:
        form = heuristic_form(x_values, len(series))
    if form == "line" and not time_like(x_values):
        form = "grouped_bar" if len(series) > 1 else "bar"
    if form == "bar" and len(series) > 1:
        form = "grouped_bar"
    if form == "grouped_bar" and len(series) == 1:
        form = "bar"
    title = clean(parsed.title, MAX_TITLE) or clean(table["title"] or question, MAX_TITLE)
    return {
        "title": title,
        "form": form,
        "x": {"name": x, "values": x_values},
        "series": [{"name": name, "values": numeric[name]} for name in series],
        "note": clean(parsed.note, MAX_NOTE),
    }


def build_chart(
    project_id: int,
    user_id: int,
    question: str,
    user_settings: dict | None,
    document_id: int | None = None,
    table_index: int | None = None,
    complete=None,
) -> dict:
    complete = complete or chat_complete
    tables = project_tables(project_id, user_id)
    if document_id is not None:
        tables = [table for table in tables if table["document_id"] == document_id]
    if table_index is not None:
        tables = [table for table in tables if table["index"] == table_index]
    chosen = pick_table(question, tables)
    if chosen is None:
        raise NoTableError("No table in the files matches that question." if tables else "The files don't contain any tables to chart.")
    if not chosen["numeric"]:
        raise ChartError(f"The table{f' {chosen['title']!r}' if chosen['title'] else ''} has no numeric column to chart.")
    is_ok, problem = check_llm_configured(user_settings)
    if not is_ok:
        raise ChartError(problem)
    try:
        spec = ask_json(
            SYSTEM_PROMPT,
            build_prompt(question, chosen),
            user_settings,
            lambda reply: parse_spec(reply, chosen, question),
            complete=complete,
            timeout=CALL_TIMEOUT_SECONDS,
            part=1,
            total=1,
            what="chart",
        )
    except JsonReplyError as exc:
        raise ChartError(str(exc)) from None
    return {
        **spec,
        "source": {
            "document_id": chosen["document_id"],
            "filename": chosen["filename"],
            "table_index": chosen["index"],
            "table_title": chosen["title"],
            "chunk_index": chosen["chunk_index"],
            "rows": len(chosen["rows"]),
            "header": chosen["header"],
            "table": chosen["rows"],
        },
    }
