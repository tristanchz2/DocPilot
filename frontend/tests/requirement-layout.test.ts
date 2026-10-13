import { describe, expect, it } from "vitest";
import type { Requirement, RequirementLink } from "../src/types";
import { ARC_RAIL, COL_HEAD, COL_W, GUTTER, UNASSIGNED, buildRequirementMap, orderColumns } from "../src/components/requirements/requirementLayout";

function requirement(id: number, feature: string, title = `R${id}`, code = `FR${id}`): Requirement {
  return {
    id,
    project_id: 1,
    document_id: 1,
    source: "document" as const,
    filename: "spec.md",
    code,
    title,
    text: `${title} statement.`,
    kind: "functional",
    priority: "",
    feature,
    position: id,
    chunk_ids: [id],
    created_at: "2026-10-13T08:00:00Z",
  };
}

function link(id: number, source_id: number, target_id: number, relation: RequirementLink["relation"] = "contradiction"): RequirementLink {
  return { id, source_id, target_id, relation, explanation: "", created_at: "2026-10-13T08:00:00Z" };
}

describe("requirement board layout", () => {
  const requirements = [
    requirement(1, "Login"),
    requirement(2, "Login"),
    requirement(3, "Login"),
    requirement(4, "Reporting"),
    requirement(5, ""),
    requirement(6, "Reporting"),
    requirement(7, "Audit"),
    requirement(8, "Audit"),
  ];
  const links = [link(1, 1, 4), link(2, 2, 3, "duplicate"), link(3, 7, 99), link(4, 8, 5, "refinement")];

  it("puts features with relations next to each other and lays requirements out as rows", () => {
    const layout = buildRequirementMap({ requirements, links });

    expect(layout.columns.map((column) => column.label)).toEqual(["Login", "Reporting", "Audit", UNASSIGNED]);
    expect(orderColumns([["A", [requirement(1, "A")]], ["B", [requirement(2, "B")]], ["C", [requirement(3, "C")]]], [link(1, 1, 3)])).toEqual(["A", "C", "B"]);
    for (const node of layout.nodes) {
      const column = layout.columns.find((entry) => entry.label === node.column)!;
      expect(node.x).toBe(column.x + ARC_RAIL);
      expect(node.y).toBeGreaterThanOrEqual(column.y + COL_HEAD);
      expect(node.y + node.height).toBeLessThanOrEqual(column.y + column.height);
    }
    expect(layout.columns[1].x - layout.columns[0].x).toBe(COL_W + GUTTER);
    expect(layout.hidden).toBe(0);
  });

  it("routes adjacent relations through the gutter, same-column ones along the rail and distant ones over the top", () => {
    const layout = buildRequirementMap({ requirements, links });
    const byLink = Object.fromEntries(layout.edges.map((edge) => [edge.link.id, edge]));

    expect(Object.keys(byLink).map(Number).sort()).toEqual([1, 2, 4]);
    expect(byLink[1].route).toBe("adjacent");
    expect(byLink[1].path).toMatch(/^M [\d.]+ [\d.]+ C [\d.]+ [\d.]+ [\d.]+ [\d.]+ [\d.]+ [\d.]+$/);
    expect(byLink[1].from.column).toBe("Login");
    expect(byLink[2].route).toBe("within");
    expect(byLink[2].from.y).toBeLessThan(byLink[2].to.y);
    expect(byLink[4].route).toBe("adjacent");
  });

  it("gives distant relations lanes above the columns", () => {
    const spread = [requirement(1, "A"), requirement(2, "B"), requirement(3, "C"), requirement(4, "D")];
    const layout = buildRequirementMap({ requirements: spread, links: [link(1, 1, 3), link(2, 2, 4), link(3, 1, 4)] });

    const over = layout.edges.filter((edge) => edge.route === "over");
    expect(layout.columns.map((column) => column.label)).toEqual(["A", "D", "B", "C"]);
    expect(over.map((edge) => edge.link.id)).toEqual([1]);
    expect(over[0].path.includes(" L ") && over[0].path.includes(" Q ")).toBe(true);
    expect(layout.edges.filter((edge) => edge.route === "adjacent")).toHaveLength(2);
    expect(layout.columns[0].y).toBeGreaterThan(40);
  });

  it("can hide the requirements that aren't linked to anything", () => {
    const layout = buildRequirementMap({ requirements, links, onlyLinked: true });

    expect(layout.nodes.map((node) => node.id).sort()).toEqual([1, 2, 3, 4, 5, 8]);
    expect(layout.hidden).toBe(2);
    expect(layout.columns.map((column) => column.label)).toEqual(["Login", "Reporting", "Audit", UNASSIGNED]);
  });
});
