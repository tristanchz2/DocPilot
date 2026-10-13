import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequirementHistoryPanel } from "../src/components/requirements/RequirementHistoryPanel";
import { wordDiff } from "../src/components/requirements/requirementHistory";
import { parseRoute, urls } from "../src/router";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const counts = (over: Partial<Record<string, number>>) => ({ requirements: 2, superseded: 0, added: 0, removed: 0, changed: 0, links_added: 0, decided: 0, ...over });
const versions = [
  { id: 13, number: 3, trigger: "decision", label: "Decision", created_at: "2026-10-15T10:00:00Z", counts: counts({ requirements: 2, superseded: 1, decided: 1 }) },
  { id: 12, number: 2, trigger: "files", label: "addendum.md analysed", created_at: "2026-10-14T09:30:00Z", counts: counts({ requirements: 3, added: 1, changed: 1, links_added: 1 }) },
  { id: 11, number: 1, trigger: "files", label: "payments.md analysed", created_at: "2026-10-13T08:00:00Z", counts: counts({ added: 2 }) },
];
const row = (id: number, code: string, title: string, filename: string, text = `${title} statement.`) => ({ id, document_id: 1, filename, source: "document", status: "active", superseded_by: null, code, title, text, kind: "functional", priority: "", feature: "Checkout" });
const empty = { added: [], removed: [], changed: [], links_added: [], links_removed: [], decided: [], reopened: [], superseded: [], reinstated: [] };
const details = {
  13: {
    ...versions[0],
    diff: {
      ...empty,
      decided: [{ relation: "contradiction", a: "NFR1", b: "NFR1", explanation: "Two versus five seconds.", resolution: "keep_target", note: "Finance agreed." }],
      superseded: [row(2, "NFR1", "Checkout latency", "payments.md")],
    },
    requirements: [row(1, "FR1", "Card payment", "payments.md"), { ...row(2, "NFR1", "Checkout latency", "payments.md"), status: "superseded", superseded_by: 3 }, row(3, "NFR1", "Payment response time", "addendum.md")],
    links: [],
  },
  12: {
    ...versions[1],
    diff: {
      added: [{ code: "NFR1", title: "Payment response time", text: "Five seconds.", kind: "non_functional", feature: "Checkout", filename: "addendum.md", source: "document" }],
      removed: [],
      changed: [{ code: "FR1", title: "Card payment", filename: "payments.md", fields: ["text", "priority"], before: { text: "The system shall let a customer pay with a credit card.", kind: "functional", feature: "", priority: "" }, after: { text: "The system shall let a customer pay with a credit or debit card.", kind: "functional", feature: "", priority: "High" } }],
      links_added: [{ relation: "contradiction", a: "NFR1", b: "NFR1", explanation: "Two versus five seconds.", resolution: "", note: "" }],
      links_removed: [],
      decided: [],
      reopened: [],
      superseded: [],
      reinstated: [],
    },
    requirements: [row(1, "FR1", "Card payment", "payments.md"), row(2, "NFR1", "Checkout latency", "payments.md"), row(3, "NFR1", "Payment response time", "addendum.md")],
    links: [],
  },
  11: {
    ...versions[2],
    diff: { ...empty, added: [row(1, "FR1", "Card payment", "payments.md"), row(2, "NFR1", "Checkout latency", "payments.md")] },
    requirements: [row(1, "FR1", "Card payment", "payments.md"), row(2, "NFR1", "Checkout latency", "payments.md")],
    links: [],
  },
};

function renderHistory() {
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/1/requirements/versions", body: versions },
      { method: "GET", path: "/api/projects/1/requirements/versions/13", body: details[13] },
      { method: "GET", path: "/api/projects/1/requirements/versions/12", body: details[12] },
      { method: "GET", path: "/api/projects/1/requirements/versions/11", body: details[11] },
    ],
  });
  render(<RequirementHistoryPanel projectId={1} title="Payments" />);
  return api;
}

describe("requirement history", () => {
  it("shows the timeline with the current version selected and its changes", async () => {
    renderHistory();

    const timeline = await screen.findByRole("complementary", { name: "Versions" });
    expect(within(timeline).getAllByRole("button").map((button) => button.textContent)).toEqual([
      expect.stringContaining("Decision"),
      expect.stringContaining("addendum.md analysed"),
      expect.stringContaining("payments.md analysed"),
    ]);
    expect(within(timeline).getByText("current")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("heading", { name: /Version 3/ })).toBeInTheDocument());
    expect(screen.getByText(/2 requirements · 1 superseded/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Decisions" })).getByText("Finance agreed.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Superseded" })).getByText("Checkout latency")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Requirements" }));
    const superseded = screen.getByRole("region", { name: "Superseded" });
    expect(within(superseded).getAllByRole("listitem")).toHaveLength(1);
    expect(within(superseded).getByText("superseded")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "payments.md" })).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getAllByRole("region").map((region) => region.getAttribute("aria-label")).slice(-3)).toEqual(["payments.md", "addendum.md", "Superseded"]);

    await userEvent.click(screen.getByRole("tab", { name: "Changes" }));
    await userEvent.click(within(timeline).getByRole("button", { name: /addendum.md analysed/ }));
    await waitFor(() => expect(screen.getByRole("heading", { name: /Version 2/ })).toBeInTheDocument());
    expect(within(screen.getByRole("region", { name: "Added" })).getByText("Payment response time")).toBeInTheDocument();
    const changed = screen.getByRole("region", { name: "Changed" });
    expect(within(changed).getByText("Card payment")).toBeInTheDocument();
    expect(changed.querySelector(".rhist-diff ins")?.textContent).toContain("or debit");
    expect(changed.querySelector(".rhist-diff del")).toBeNull();
    expect(changed.querySelector(".rhist-field del")?.textContent).toBe("—");
    expect(changed.querySelector(".rhist-field ins")?.textContent).toBe("High");
    expect(within(changed).getByText(/wording, priority/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "New relations" })).getByText("Two versus five seconds.")).toBeInTheDocument();
  });

  it("switches versions and shows the requirement set as it was", async () => {
    renderHistory();
    await screen.findByRole("heading", { name: /Version 3/ });

    await userEvent.click(screen.getByRole("button", { name: /payments.md analysed/ }));
    await waitFor(() => expect(screen.getByRole("heading", { name: /Version 1/ })).toBeInTheDocument());
    expect(screen.getByText(/First version: 2 requirements captured/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Requirements" }));
    const group = screen.getByRole("region", { name: "payments.md" });
    expect(within(group).getAllByRole("listitem")).toHaveLength(2);
    expect(within(group).getAllByText("new")).toHaveLength(2);
    expect(screen.queryByRole("region", { name: "addendum.md" })).not.toBeInTheDocument();
  });

  it("diffs words and parses the history route", () => {
    expect(wordDiff("pay with a credit card.", "pay with a credit or debit card.")).toEqual([
      { kind: "same", text: "pay with a credit " },
      { kind: "added", text: "or debit " },
      { kind: "same", text: "card." },
    ]);
    expect(wordDiff("two seconds", "five seconds")).toEqual([
      { kind: "removed", text: "two " },
      { kind: "added", text: "five " },
      { kind: "same", text: "seconds" },
    ]);
    expect(parseRoute("/projects/12/history", "")).toEqual({ type: "project", projectId: 12, view: "history" });
    expect(urls.project(7, "history")).toBe("/projects/7/history");
  });
});
