import { describe, expect, it } from "vitest";
import { buildMindMap, linkPath, masteryBand } from "../src/main";
import type { Concept, ConceptProgress, ConceptTopic } from "../src/main";
import { makeDocument } from "./helpers";

function concept(overrides: Partial<Concept>): Concept {
  return {
    id: 1, project_id: 1, name: "Concept", description: "", chunk_count: 1, document_ids: [7],
    topic_id: null, parent_id: null, position: 0, created_at: "", updated_at: "", ...overrides,
  };
}

function topic(overrides: Partial<ConceptTopic>): ConceptTopic {
  return { id: 1, project_id: 1, name: "Topic", position: 0, created_at: "", ...overrides };
}

function progress(overrides: Partial<ConceptProgress>): ConceptProgress {
  return { concept_id: 1, name: "Concept", chunk_count: 1, flashcards: 0, quizzes: 0, attempts: 0, correct: 0, mastery: null, last_attempt_at: null, ...overrides };
}

const documents = [makeDocument({ id: 7, filename: "week1.md" }), makeDocument({ id: 8, filename: "week2.pdf" }), makeDocument({ id: 9, filename: "empty.md" })];
const concepts = [
  concept({ id: 1, name: "Gradient Descent", chunk_count: 3, document_ids: [7, 8] }),
  concept({ id: 2, name: "Backpropagation", chunk_count: 1, document_ids: [7] }),
  concept({ id: 3, name: "Chain Rule", chunk_count: 2, document_ids: [8] }),
];

function build(overrides: Partial<Parameters<typeof buildMindMap>[0]> = {}) {
  return buildMindMap({ title: "ML", mode: "file", concepts, documents, topics: [], progress: [], collapsed: new Set(), ...overrides });
}

describe("mastery bands", () => {
  it("maps mastery to four bands", () => {
    expect([null, 0, 0.49, 0.5, 0.79, 0.8, 1].map(masteryBand)).toEqual(["unpractised", "low", "low", "mid", "mid", "high", "high"]);
  });
});

describe("file view", () => {
  it("groups concepts under the first file they appear in and skips files without concepts", () => {
    const layout = build();

    expect(layout.nodes.map((node) => `${node.kind}:${node.label}`)).toEqual([
      "root:ML",
      "group:week1",
      "concept:Gradient Descent",
      "concept:Backpropagation",
      "group:week2",
      "concept:Chain Rule",
    ]);
    expect(layout.nodes[0].count).toBe(3);
    expect(layout.links.filter((link) => link.kind === "branch")).toHaveLength(5);
  });

  it("draws a shared link from a concept to the other files it appears in", () => {
    const shared = build().links.filter((link) => link.kind === "shared");

    expect(shared.map((link) => `${link.from.label} → ${link.to.label}`)).toEqual(["Gradient Descent → week2"]);
    expect(linkPath(shared[0])).toMatch(/^M \d/);
  });

  it("collapses a file into a single row with its count", () => {
    const open = build();
    const closed = build({ collapsed: new Set(["doc-7"]) });

    expect(closed.nodes.map((node) => node.label)).toEqual(["ML", "week1", "week2", "Chain Rule"]);
    expect(closed.nodes[1]).toMatchObject({ collapsed: true, count: 2 });
    expect(closed.height).toBeLessThan(open.height);
    expect(closed.links.some((link) => link.kind === "shared")).toBe(false);
  });

  it("colours concepts by their mastery and centres the root on the branches", () => {
    const layout = build({ progress: [progress({ concept_id: 1, mastery: 0.9 }), progress({ concept_id: 3, mastery: 0.3 })] });

    const bands = Object.fromEntries(layout.nodes.filter((node) => node.kind === "concept").map((node) => [node.label, node.band]));
    expect(bands).toEqual({ "Gradient Descent": "high", Backpropagation: "unpractised", "Chain Rule": "low" });
    const root = layout.nodes[0];
    expect(root.y + root.height / 2).toBe(layout.height / 2);
    expect(layout.nodes[layout.nodes.length - 1].y + layout.nodes[layout.nodes.length - 1].height).toBeLessThan(layout.height);
  });

  it("keeps a root even when there is nothing to map", () => {
    const layout = build({ concepts: [] });

    expect(layout.nodes).toHaveLength(1);
    expect(layout.links).toHaveLength(0);
    expect(layout.height).toBeGreaterThan(0);
  });
});

describe("topic view", () => {
  const topics = [topic({ id: 10, name: "Training", position: 0 }), topic({ id: 11, name: "Networks", position: 1 }), topic({ id: 12, name: "Empty topic", position: 2 })];
  const nested = [
    concept({ id: 1, name: "Optimisation", topic_id: 10, position: 0 }),
    concept({ id: 2, name: "Gradient Descent", topic_id: 10, parent_id: 1, position: 0 }),
    concept({ id: 3, name: "Momentum", topic_id: 10, parent_id: 2, position: 1 }),
    concept({ id: 4, name: "Adam", topic_id: 10, parent_id: 2, position: 0 }),
    concept({ id: 5, name: "Backpropagation", topic_id: 11, position: 0 }),
    concept({ id: 6, name: "Dropout", topic_id: null, position: 0 }),
  ];

  it("nests concepts under their parents inside each topic and keeps leftovers under Unsorted", () => {
    const layout = build({ mode: "topic", concepts: nested, topics });

    expect(layout.nodes.map((node) => `${node.depth}:${node.label}`)).toEqual([
      "0:ML",
      "1:Training",
      "2:Optimisation",
      "3:Gradient Descent",
      "4:Adam",
      "4:Momentum",
      "1:Networks",
      "2:Backpropagation",
      "1:Unsorted",
      "2:Dropout",
    ]);
    expect(layout.unsorted).toBe(1);
    expect(layout.nodes.find((node) => node.label === "Training")?.count).toBe(4);
    expect(layout.nodes.find((node) => node.label === "Gradient Descent")).toMatchObject({ hasChildren: true, count: 2 });
    expect(layout.links.some((link) => link.kind === "shared")).toBe(false);
    expect(layout.width).toBeGreaterThan(build().width);
  });

  it("collapses a concept subtree and places the parent on its children's midpoint", () => {
    const open = build({ mode: "topic", concepts: nested, topics });
    const closed = build({ mode: "topic", concepts: nested, topics, collapsed: new Set(["concept-2"]) });

    expect(closed.nodes.map((node) => node.label)).not.toContain("Adam");
    expect(closed.nodes.find((node) => node.label === "Gradient Descent")).toMatchObject({ collapsed: true, count: 2 });
    expect(closed.height).toBeLessThan(open.height);
    const parent = open.nodes.find((node) => node.label === "Gradient Descent")!;
    const [adam, momentum] = ["Adam", "Momentum"].map((label) => open.nodes.find((node) => node.label === label)!);
    expect(parent.y + parent.height / 2).toBeCloseTo((adam.y + adam.height / 2 + momentum.y + momentum.height / 2) / 2, 5);
  });

  it("treats a parent from another topic or an unknown topic as a top-level concept", () => {
    const layout = build({
      mode: "topic",
      topics: [topics[0]],
      concepts: [
        concept({ id: 1, name: "Optimisation", topic_id: 10 }),
        concept({ id: 2, name: "Orphan", topic_id: 10, parent_id: 999 }),
        concept({ id: 3, name: "Elsewhere", topic_id: 11, parent_id: 1 }),
      ],
    });

    expect(layout.nodes.map((node) => `${node.depth}:${node.label}`)).toEqual(["0:ML", "1:Training", "2:Optimisation", "2:Orphan", "1:Unsorted", "2:Elsewhere"]);
  });
});
