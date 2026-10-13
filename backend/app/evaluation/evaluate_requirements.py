#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import sys
from difflib import SequenceMatcher
from pathlib import Path

RELATIONS = ("contradiction", "duplicate", "refinement")
KINDS = ("functional", "non_functional", "business_rule", "constraint", "other")


def normalise(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", (text or "").lower()))


def code_key(code: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (code or "").lower())


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, normalise(a), normalise(b)).ratio()


def match_requirements(system: list[dict], truth: list[dict], threshold: float) -> list[tuple[int, int, str]]:
    matches: list[tuple[int, int, str]] = []
    used_system: set[int] = set()
    used_truth: set[int] = set()
    by_code: dict[str, int] = {}
    for index, row in enumerate(system):
        key = code_key(row.get("code", ""))
        if key and key not in by_code:
            by_code[key] = index
    for t_index, expected in enumerate(truth):
        key = code_key(expected.get("code", ""))
        s_index = by_code.get(key) if key else None
        if s_index is not None and s_index not in used_system:
            matches.append((s_index, t_index, "code"))
            used_system.add(s_index)
            used_truth.add(t_index)
    candidates = []
    for t_index, expected in enumerate(truth):
        if t_index in used_truth:
            continue
        for s_index, row in enumerate(system):
            if s_index in used_system:
                continue
            score = similarity(row.get("text", ""), expected.get("text", ""))
            if score >= threshold:
                candidates.append((score, s_index, t_index))
    for score, s_index, t_index in sorted(candidates, reverse=True):
        if s_index in used_system or t_index in used_truth:
            continue
        matches.append((s_index, t_index, f"text {score:.2f}"))
        used_system.add(s_index)
        used_truth.add(t_index)
    return matches


def prf(tp: int, system_total: int, truth_total: int) -> dict:
    precision = tp / system_total if system_total else 0.0
    recall = tp / truth_total if truth_total else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "system": system_total, "truth": truth_total, "precision": precision, "recall": recall, "f1": f1}


def truth_reference(entry: dict, reference: str) -> int | None:
    key = code_key(reference)
    if key and code_key(entry.get("code", "")) == key:
        return 1
    if normalise(entry.get("title", "")) == normalise(reference) or normalise(entry.get("text", "")) == normalise(reference):
        return 1
    return None


def resolve_truth(truth: list[dict], reference: str) -> int | None:
    for index, entry in enumerate(truth):
        if truth_reference(entry, reference):
            return index
    return None


def evaluate(system: dict, truth: dict, threshold: float = 0.8) -> dict:
    system_rows = list(system.get("requirements", []))
    truth_rows = list(truth.get("requirements", []))
    matches = match_requirements(system_rows, truth_rows, threshold)
    system_to_truth = {s: t for s, t, _ in matches}
    truth_to_system = {t: s for s, t, _ in matches}

    kind_hits = sum(1 for s, t, _ in matches if (system_rows[s].get("kind") or "") == (truth_rows[t].get("kind") or ""))
    feature_pairs = [(s, t) for s, t, _ in matches if truth_rows[t].get("feature")]
    feature_hits = sum(1 for s, t in feature_pairs if normalise(system_rows[s].get("feature", "")) == normalise(truth_rows[t].get("feature", "")))

    truth_links: dict[frozenset, str] = {}
    unresolved = []
    for link in truth.get("links", []):
        a = resolve_truth(truth_rows, link.get("a", ""))
        b = resolve_truth(truth_rows, link.get("b", ""))
        if a is None or b is None or a == b:
            unresolved.append(link)
            continue
        truth_links[frozenset((a, b))] = link.get("relation", "")
    system_links: dict[frozenset, str] = {}
    system_ids = {row.get("id"): index for index, row in enumerate(system_rows)}
    for link in system.get("links", []):
        a = system_ids.get(link.get("source_id"))
        b = system_ids.get(link.get("target_id"))
        if a is None or b is None:
            continue
        ta, tb = system_to_truth.get(a), system_to_truth.get(b)
        if ta is None or tb is None:
            system_links[frozenset((f"s{a}", f"s{b}"))] = link.get("relation", "")
            continue
        system_links[frozenset((ta, tb))] = link.get("relation", "")

    def link_scores(relation: str | None) -> dict:
        truth_pairs = {pair for pair, rel in truth_links.items() if relation is None or rel == relation}
        system_pairs = {pair for pair, rel in system_links.items() if relation is None or rel == relation}
        return prf(len(truth_pairs & system_pairs), len(system_pairs), len(truth_pairs))

    missed = [
        {"code": truth_rows[t].get("code", ""), "title": truth_rows[t].get("title", ""), "text": truth_rows[t].get("text", "")}
        for t in range(len(truth_rows))
        if t not in truth_to_system
    ]
    spurious = [
        {"code": system_rows[s].get("code", ""), "title": system_rows[s].get("title", ""), "text": system_rows[s].get("text", "")}
        for s in range(len(system_rows))
        if s not in system_to_truth
    ]
    wrong_kind = [
        {"code": truth_rows[t].get("code", ""), "expected": truth_rows[t].get("kind", ""), "got": system_rows[s].get("kind", "")}
        for s, t, _ in matches
        if (system_rows[s].get("kind") or "") != (truth_rows[t].get("kind") or "")
    ]
    missed_links = [
        {"pair": sorted(truth_rows[i].get("code") or truth_rows[i].get("title", "") for i in pair), "relation": rel}
        for pair, rel in truth_links.items()
        if system_links.get(pair) != rel
    ]
    spurious_links = [
        {"pair": sorted(truth_rows[i].get("code") or truth_rows[i].get("title", "") if isinstance(i, int) else i for i in pair), "relation": rel}
        for pair, rel in system_links.items()
        if truth_links.get(pair) != rel
    ]
    return {
        "extraction": prf(len(matches), len(system_rows), len(truth_rows)),
        "kind_accuracy": kind_hits / len(matches) if matches else 0.0,
        "feature_accuracy": feature_hits / len(feature_pairs) if feature_pairs else None,
        "links": {"all": link_scores(None), **{relation: link_scores(relation) for relation in RELATIONS}},
        "matches": [{"system": system_rows[s].get("code") or system_rows[s].get("title", ""), "truth": truth_rows[t].get("code") or truth_rows[t].get("title", ""), "how": how} for s, t, how in matches],
        "missed": missed,
        "spurious": spurious,
        "wrong_kind": wrong_kind,
        "missed_links": missed_links,
        "spurious_links": spurious_links,
        "unresolved_truth_links": unresolved,
    }


def percent(value: float | None) -> str:
    return "n/a" if value is None else f"{value * 100:5.1f}%"


def format_report(report: dict) -> str:
    lines = []
    extraction = report["extraction"]
    lines.append("Requirement extraction")
    lines.append(f"  matched {extraction['tp']} of {extraction['truth']} expected · {extraction['system']} extracted")
    lines.append(f"  precision {percent(extraction['precision'])}  recall {percent(extraction['recall'])}  F1 {percent(extraction['f1'])}")
    lines.append(f"  kind accuracy {percent(report['kind_accuracy'])}  feature accuracy {percent(report['feature_accuracy'])}")
    lines.append("")
    lines.append("Relations")
    for name, scores in report["links"].items():
        lines.append(f"  {name:<14} tp {scores['tp']:>3}  found {scores['system']:>3}  expected {scores['truth']:>3}  P {percent(scores['precision'])}  R {percent(scores['recall'])}  F1 {percent(scores['f1'])}")
    for title, key in (("Missed requirements", "missed"), ("Spurious requirements", "spurious"), ("Wrong kind", "wrong_kind"), ("Missed relations", "missed_links"), ("Spurious relations", "spurious_links"), ("Unresolved ground-truth links", "unresolved_truth_links")):
        entries = report[key]
        if entries:
            lines.append("")
            lines.append(f"{title} ({len(entries)})")
            for entry in entries:
                lines.append(f"  - {json.dumps(entry, ensure_ascii=False)}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score an exported requirement set against a hand-labelled ground truth.")
    parser.add_argument("--system", required=True, help="JSON exported from GET /api/projects/{id}/requirements/export")
    parser.add_argument("--truth", required=True, help="ground-truth JSON with requirements[] and links[]")
    parser.add_argument("--threshold", type=float, default=0.8, help="text similarity needed to match requirements without a code")
    parser.add_argument("--json", dest="json_out", help="also write the full report to this file")
    args = parser.parse_args(argv)
    system = json.loads(Path(args.system).read_text(encoding="utf-8"))
    truth = json.loads(Path(args.truth).read_text(encoding="utf-8"))
    report = evaluate(system, truth, args.threshold)
    print(format_report(report))
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
