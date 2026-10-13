import logging
import re
from difflib import SequenceMatcher

from ..database import (
    delete_requirement_note,
    find_project_by_id,
    insert_requirement_version,
    latest_requirement_version,
    list_project_requirements,
    list_requirement_links,
    project_transaction,
    resolve_requirement_link,
)
from .analysis_service import analysis_kind
from .requirement_note_service import add_note

logger = logging.getLogger(__name__)

ROW_FIELDS = ("id", "document_id", "filename", "source", "status", "superseded_by", "code", "title", "text", "kind", "priority", "feature")
LINK_FIELDS = ("source_id", "target_id", "relation", "explanation", "resolution", "resolution_note")
COMPARED = ("text", "kind", "feature", "priority")
SIMILAR = 0.8
TRIGGER_LABELS = {
    "initial": "Initial version",
    "commit": "Changes committed",
    "files": "Files analysed",
    "file_removed": "File removed",
    "note": "Note added",
    "note_removed": "Note removed",
    "decision": "Decision",
    "relations": "Relations checked",
}


def normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def current_snapshot(project_id: int, user_id: int) -> dict:
    rows = list_project_requirements(project_id, user_id)
    links = list_requirement_links(project_id, user_id)
    return {
        "requirements": [{field: row[field] for field in ROW_FIELDS} for row in rows],
        "links": [{field: link[field] for field in LINK_FIELDS} for link in links],
    }


def identity(row: dict) -> tuple:
    if row.get("code"):
        return ("code", row.get("filename") or "", row["code"].strip().casefold())
    return ("title", row.get("filename") or "", normalise(row.get("title", "")))


def match_rows(before: list[dict], after: list[dict]) -> list[tuple[int, int]]:
    pairs: list[tuple[int, int]] = []
    used_before: set[int] = set()
    used_after: set[int] = set()
    by_identity: dict[tuple, list[int]] = {}
    for index, row in enumerate(before):
        by_identity.setdefault(identity(row), []).append(index)
    for a_index, row in enumerate(after):
        candidates = [index for index in by_identity.get(identity(row), []) if index not in used_before]
        if candidates:
            pairs.append((candidates[0], a_index))
            used_before.add(candidates[0])
            used_after.add(a_index)
    scored = []
    for b_index, b_row in enumerate(before):
        if b_index in used_before:
            continue
        for a_index, a_row in enumerate(after):
            if a_index in used_after or (a_row.get("filename") or "") != (b_row.get("filename") or ""):
                continue
            score = SequenceMatcher(None, normalise(b_row.get("text", "")), normalise(a_row.get("text", ""))).ratio()
            if score >= SIMILAR:
                scored.append((score, b_index, a_index))
    for _, b_index, a_index in sorted(scored, reverse=True):
        if b_index in used_before or a_index in used_after:
            continue
        pairs.append((b_index, a_index))
        used_before.add(b_index)
        used_after.add(a_index)
    return pairs


def public_row(row: dict) -> dict:
    return {field: row.get(field, "") for field in ("code", "title", "text", "kind", "feature", "filename", "source")}


def is_active(row: dict) -> bool:
    return row.get("status", "active") == "active"


def link_key(link: dict, rows_by_id: dict[int, dict]) -> tuple | None:
    source = rows_by_id.get(link["source_id"])
    target = rows_by_id.get(link["target_id"])
    if not source or not target:
        return None
    ends = sorted([identity(source), identity(target)])
    return (tuple(ends[0]), tuple(ends[1]), link["relation"])


def describe_link(link: dict, rows_by_id: dict[int, dict]) -> dict:
    source = rows_by_id.get(link["source_id"], {})
    target = rows_by_id.get(link["target_id"], {})
    return {
        "relation": link["relation"],
        "a": source.get("code") or source.get("title", ""),
        "b": target.get("code") or target.get("title", ""),
        "explanation": link.get("explanation", ""),
        "resolution": link.get("resolution", ""),
        "note": link.get("resolution_note", ""),
    }


def diff_snapshots(before: dict, after: dict) -> dict:
    before_rows = before.get("requirements", [])
    after_rows = after.get("requirements", [])
    pairs = match_rows(before_rows, after_rows)
    matched_before = {b for b, _ in pairs}
    matched_after = {a for _, a in pairs}
    changed = []
    superseded = []
    reinstated = []
    for b_index, a_index in pairs:
        old, new = before_rows[b_index], after_rows[a_index]
        if is_active(old) and not is_active(new):
            superseded.append(public_row(new))
        elif not is_active(old) and is_active(new):
            reinstated.append(public_row(new))
        fields = [field for field in COMPARED if (old.get(field) or "") != (new.get(field) or "")]
        if fields:
            changed.append({
                "code": new.get("code", ""),
                "title": new.get("title", ""),
                "filename": new.get("filename", ""),
                "fields": fields,
                "before": {field: old.get(field, "") for field in COMPARED},
                "after": {field: new.get(field, "") for field in COMPARED},
            })
    added = [public_row(row) for index, row in enumerate(after_rows) if index not in matched_after]
    removed = [public_row(row) for index, row in enumerate(before_rows) if index not in matched_before]

    before_by_id = {row["id"]: row for row in before_rows}
    after_by_id = {row["id"]: row for row in after_rows}
    before_links = {key: link for link in before.get("links", []) if (key := link_key(link, before_by_id))}
    after_links = {key: link for link in after.get("links", []) if (key := link_key(link, after_by_id))}
    links_added = [describe_link(after_links[key], after_by_id) for key in after_links if key not in before_links]
    links_removed = [describe_link(before_links[key], before_by_id) for key in before_links if key not in after_links]
    decided = []
    reopened = []
    for key, link in after_links.items():
        previous = before_links.get(key)
        old_resolution = previous.get("resolution", "") if previous else ""
        if link.get("resolution") and link.get("resolution") != old_resolution or (link.get("resolution") and previous and previous.get("resolution_note", "") != link.get("resolution_note", "")):
            decided.append(describe_link(link, after_by_id))
        elif previous and old_resolution and not link.get("resolution"):
            reopened.append(describe_link(link, after_by_id))
    return {
        "added": added,
        "removed": removed,
        "changed": changed,
        "links_added": links_added,
        "links_removed": links_removed,
        "decided": decided,
        "reopened": reopened,
        "superseded": superseded,
        "reinstated": reinstated,
    }


def is_empty(diff: dict) -> bool:
    return not any(diff.values())


def change_counts(diff: dict) -> dict:
    notes = [row for row in diff.get("added", []) + diff.get("removed", []) if row.get("source") == "note"]
    from_files = len(diff.get("added", [])) + len(diff.get("removed", [])) - len(notes) + len(diff.get("changed", []))
    return {
        "decisions": len(diff.get("decided", [])) + len(diff.get("reopened", [])),
        "notes": len(notes),
        "requirements": from_files,
        "relations": len(diff.get("links_added", [])) + len(diff.get("links_removed", [])),
    }


def pending_changes(project_id: int, user_id: int) -> dict:
    last = latest_requirement_version(project_id)
    base = last["snapshot"] if last else {"requirements": [], "links": []}
    rows = list_project_requirements(project_id, user_id)
    links = list_requirement_links(project_id, user_id)
    snapshot = {
        "requirements": [{field: row[field] for field in ROW_FIELDS} for row in rows],
        "links": [{field: link[field] for field in LINK_FIELDS} for link in links],
    }
    diff = diff_snapshots(base, snapshot)
    counts = change_counts(diff)
    rows_by_id = {row["id"]: row for row in rows}
    base_by_id = {row["id"]: row for row in base.get("requirements", [])}
    base_links = {key: link for link in base.get("links", []) if (key := link_key(link, base_by_id))}
    pending_link_ids = []
    for link in links:
        key = link_key(link, rows_by_id)
        wanted = base_links.get(key) if key else None
        before = (wanted.get("resolution", ""), wanted.get("resolution_note", "")) if wanted else ("", "")
        if (link.get("resolution", ""), link.get("resolution_note", "")) != before:
            pending_link_ids.append(link["id"])
    base_notes: dict[str, int] = {}
    for row in base.get("requirements", []):
        if row.get("source") == "note":
            base_notes[normalise(row.get("text", ""))] = base_notes.get(normalise(row.get("text", "")), 0) + 1
    pending_note_ids = []
    for row in rows:
        if row["source"] != "note":
            continue
        key = normalise(row["text"])
        if base_notes.get(key):
            base_notes[key] -= 1
        else:
            pending_note_ids.append(row["id"])
    return {
        "base": {"id": last["id"], "number": last["number"], "label": last["label"], "created_at": last["created_at"]} if last else None,
        "diff": diff,
        "counts": counts,
        "total": sum(counts.values()),
        "pending_link_ids": pending_link_ids,
        "pending_note_ids": pending_note_ids,
        "has_file_changes": counts["requirements"] > 0,
        "requirements": snapshot["requirements"],
        "warnings": [],
    }


def commit_changes(project_id: int, user_id: int, label: str = "") -> dict | None:
    return record_version(project_id, user_id, "commit", label)


def discard_changes(project_id: int, user_id: int, user_settings: dict | None) -> dict:
    last = latest_requirement_version(project_id)
    base = last["snapshot"] if last else {"requirements": [], "links": []}
    remaining: dict[str, list[dict]] = {}
    for row in base.get("requirements", []):
        if row.get("source") == "note":
            remaining.setdefault(normalise(row.get("text", "")), []).append(row)
    for row in list_project_requirements(project_id, user_id):
        if row["source"] != "note":
            continue
        key = normalise(row["text"])
        if remaining.get(key):
            remaining[key].pop()
        else:
            delete_requirement_note(row["id"], project_id, user_id)
    warnings = []
    for rows in remaining.values():
        for row in rows:
            try:
                add_note(project_id, user_id, row.get("text", ""), row.get("kind", ""), row.get("feature", ""), row.get("code", ""), row.get("title", ""), user_settings)
            except Exception as exc:
                logger.warning("Couldn't restore a note for project %s: %s", project_id, exc)
                warnings.append(f"The note \"{row.get('title') or row.get('text', '')[:60]}\" couldn't be restored: {exc}")
    rows = list_project_requirements(project_id, user_id)
    rows_by_id = {row["id"]: row for row in rows}
    base_by_id = {row["id"]: row for row in base.get("requirements", [])}
    base_links = {key: link for link in base.get("links", []) if (key := link_key(link, base_by_id))}
    for link in list_requirement_links(project_id, user_id):
        key = link_key(link, rows_by_id)
        wanted = base_links.get(key) if key else None
        resolution = wanted.get("resolution", "") if wanted else ""
        note = wanted.get("resolution_note", "") if wanted else ""
        if (link.get("resolution", ""), link.get("resolution_note", "")) != (resolution, note):
            resolve_requirement_link(link["id"], project_id, user_id, resolution, note)
    result = pending_changes(project_id, user_id)
    result["warnings"] = warnings
    return result


def record_initial_version(project_id: int, user_id: int, label: str = "") -> dict | None:
    return record_version(project_id, user_id, "initial", label, only_first=True)


def record_version(project_id: int, user_id: int, trigger: str, label: str = "", only_first: bool = False) -> dict | None:
    project = find_project_by_id(project_id, user_id)
    if not project or analysis_kind(project["expert"]) != "requirements":
        return None
    try:
        with project_transaction(project_id) as connection:
            last = latest_requirement_version(project_id, connection)
            if only_first and last:
                return None
            if not last and trigger == "commit":
                trigger = "initial"
            snapshot = current_snapshot(project_id, user_id)
            diff = diff_snapshots(last["snapshot"] if last else {}, snapshot)
            if last and is_empty(diff):
                return None
            if not last and not snapshot["requirements"]:
                return None
            return insert_requirement_version(
                project_id, (last["number"] if last else 0) + 1, trigger, label or TRIGGER_LABELS.get(trigger, trigger), diff, snapshot, connection
            )
    except Exception as exc:
        logger.warning("Couldn't record a requirement version for project %s: %s", project_id, exc)
        return None


def version_counts(version: dict) -> dict:
    diff = version["summary"]
    rows = version["snapshot"].get("requirements", [])
    return {
        "requirements": sum(1 for row in rows if is_active(row)),
        "superseded": sum(1 for row in rows if not is_active(row)),
        "added": len(diff.get("added", [])),
        "removed": len(diff.get("removed", [])),
        "changed": len(diff.get("changed", [])),
        "links_added": len(diff.get("links_added", [])),
        "decided": len(diff.get("decided", [])),
    }
