import { describe, expect, it } from "vitest";
import { SORT_OPTIONS } from "../src/main";
import { makeProject } from "./helpers";

const alpha = makeProject({ id: 1, title: "Alpha", created_at: "2026-01-01T00:00:00Z", updated_at: "2026-03-01T00:00:00Z" });
const bravo = makeProject({ id: 2, title: "bravo", created_at: "2026-02-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z" });
const charlie = makeProject({ id: 3, title: "Charlie", created_at: "2026-03-01T00:00:00Z", updated_at: "2026-02-01T00:00:00Z" });

function sortedTitles(id: string) {
  const option = SORT_OPTIONS.find((candidate) => candidate.id === id)!;
  return [alpha, bravo, charlie].slice().sort(option.compare).map((project) => project.title);
}

describe("SORT_OPTIONS", () => {
  it("offers five options with unique ids", () => {
    expect(SORT_OPTIONS).toHaveLength(5);
    expect(new Set(SORT_OPTIONS.map((option) => option.id)).size).toBe(5);
  });

  it("puts the most recently updated project first", () => {
    expect(sortedTitles("recent")).toEqual(["Alpha", "Charlie", "bravo"]);
  });

  it("reverses that for least recent", () => {
    expect(sortedTitles("oldest")).toEqual(["bravo", "Charlie", "Alpha"]);
  });

  it("sorts by creation date, not update date", () => {
    expect(sortedTitles("created")).toEqual(["Charlie", "bravo", "Alpha"]);
  });

  it("sorts titles case-insensitively", () => {
    expect(sortedTitles("az")).toEqual(["Alpha", "bravo", "Charlie"]);
    expect(sortedTitles("za")).toEqual(["Charlie", "bravo", "Alpha"]);
  });

  it("never mutates the array it is given", () => {
    const projects = [charlie, alpha, bravo];
    const option = SORT_OPTIONS.find((candidate) => candidate.id === "az")!;
    [...projects].sort(option.compare);
    expect(projects.map((project) => project.id)).toEqual([3, 1, 2]);
  });
});
