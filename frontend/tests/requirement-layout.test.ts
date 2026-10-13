import { describe, expect, it } from "vitest";
import type { Requirement, RequirementLink } from "../src/types";
import { CLUSTER_HEAD, CLUSTER_PAD, MAX_ROW_WIDTH, NODE_W, PAD, UNASSIGNED, buildRequirementMap, edgePath } from "../src/components/requirements/requirementLayout";

function requirement(id: number, feature: string, title = `R${id}`): Requirement {
  return {
    id,
    project_id: 1,
    document_id: 1,
    source: "document" as const,
    filename: "spec.md",
    code: `FR${id}`,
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

describe("requirement map layout", () => {
  const requirements = [
    requirement(1, "Login"),
    requirement(2, "Login"),
    requirement(3, "Login"),
    requirement(4, "Reporting"),
    requirement(5, ""),
    requirement(6, "Reporting"),
    requirement(7, "Audit"),
  ];
  const links = [link(1, 1, 4), link(2, 2, 3, "duplicate"), link(3, 7, 99)];

  it("clusters requirements by feature, largest first, with the unassigned ones last", () => {
    const layout = buildRequirementMap({ requirements, links });

    expect(layout.clusters.map((cluster) => [cluster.label, cluster.count])).toEqual([
      ["Login", 3],
      ["Reporting", 2],
      ["Audit", 1],
      [UNASSIGNED, 1],
    ]);
    const login = layout.clusters[0];
    for (const node of layout.nodes.filter((node) => node.cluster === "Login")) {
      expect(node.x).toBeGreaterThanOrEqual(login.x + CLUSTER_PAD);
      expect(node.x + node.width).toBeLessThanOrEqual(login.x + login.width - CLUSTER_PAD);
      expect(node.y).toBeGreaterThanOrEqual(login.y + CLUSTER_HEAD);
      expect(node.y + node.height).toBeLessThanOrEqual(login.y + login.height);
    }
    expect(layout.hidden).toBe(0);
    expect(layout.width).toBeGreaterThan(PAD + NODE_W);
  });

  it("draws only the links whose both ends are on the map", () => {
    const layout = buildRequirementMap({ requirements, links });

    expect(layout.edges.map((edge) => edge.link.id)).toEqual([1, 2]);
    expect(edgePath(layout.edges[0])).toMatch(/^M [\d.]+ [\d.]+ Q [\d.-]+ [\d.-]+ [\d.]+ [\d.]+$/);
  });

  it("can hide the requirements that aren't linked to anything", () => {
    const layout = buildRequirementMap({ requirements, links, onlyLinked: true });

    expect(layout.nodes.map((node) => node.id).sort()).toEqual([1, 2, 3, 4]);
    expect(layout.hidden).toBe(3);
    expect(layout.clusters.map((cluster) => cluster.label)).toEqual(["Login", "Reporting"]);
  });

  it("wraps clusters onto new rows instead of growing past the row width", () => {
    const many = Array.from({ length: 12 }, (_, index) => requirement(index + 1, `Feature ${index + 1}`));
    const layout = buildRequirementMap({ requirements: many, links: [] });

    expect(layout.width).toBeLessThanOrEqual(MAX_ROW_WIDTH + PAD);
    expect(new Set(layout.clusters.map((cluster) => cluster.y)).size).toBeGreaterThan(1);
    expect(layout.height).toBeGreaterThan(layout.clusters[0].height + PAD * 2);
  });
});
