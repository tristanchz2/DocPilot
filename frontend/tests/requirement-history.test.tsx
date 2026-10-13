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

const noChanges = { base: { id: 13, number: 3, label: "Decision", created_at: "2026-10-15T10:00:00Z" }, diff: empty, counts: { decisions: 0, notes: 0, requirements: 0, relations: 0 }, total: 0, pending_link_ids: [], pending_note_ids: [], has_file_changes: false, requirements: [], warnings: [] };

function renderHistory(extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = []) {
  const api = mockApi({
    extra: [
      ...extra,
      { method: "GET", path: "/api/projects/1/requirements/changes", body: noChanges },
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

  it("shows uncommitted changes first and commits them as the next version", async () => {
    const pending = {
      ...noChanges,
      diff: { ...empty, decided: [{ relation: "contradiction", a: "NFR1", b: "NFR1", explanation: "", resolution: "keep_target", note: "Finance agreed." }], added: [{ ...row(4, "", "Receipts are emailed", ""), source: "note" }] },
      counts: { decisions: 1, notes: 1, requirements: 0, relations: 0 },
      total: 2,
      pending_link_ids: [9],
      pending_note_ids: [4],
      requirements: [...details[13].requirements, { ...row(4, "", "Receipts are emailed", ""), source: "note" }],
    };
    let changes = pending;
    const committed = { id: 14, number: 4, trigger: "commit", label: "Sprint 2", created_at: "2026-10-16T10:00:00Z", counts: { requirements: 3, superseded: 1, added: 1, removed: 0, changed: 0, links_added: 0, decided: 1 } };
    let list = versions;
    const api = renderHistory([
      { method: "GET", path: "/api/projects/1/requirements/changes", body: () => changes },
      { method: "GET", path: "/api/projects/1/requirements/versions", body: () => list },
      { method: "GET", path: "/api/projects/1/requirements/versions/14", body: { ...committed, diff: pending.diff, requirements: pending.requirements, links: [] } },
      { method: "POST", path: "/api/projects/1/requirements/changes/commit", body: () => {
        list = [committed, ...versions];
        return committed;
      }, status: 201 },
    ]);

    const timeline = await screen.findByRole("complementary", { name: "Versions" });
    await waitFor(() => expect(within(timeline).getAllByRole("button")[0]).toHaveTextContent("Uncommitted changes"));
    expect(within(timeline).getAllByRole("button")[0]).toHaveAttribute("aria-current", "true");
    expect(within(timeline).getByText("latest")).toBeInTheDocument();
    expect(within(timeline).queryByText("current")).not.toBeInTheDocument();
    expect(screen.getByText(/3 versions · 3 requirements now · 2 uncommitted/)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Uncommitted changes/ })).toBeInTheDocument();
    expect(screen.getByText(/1 decision · 1 note · since version 3 \(Decision\)/)).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Decisions" })).getByText("Finance agreed.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "Added" })).getByText("Receipts are emailed")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: "Requirements" }));
    expect(within(screen.getByRole("region", { name: "Your notes" })).getByText("new")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Commit as version 4/ }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Save 2 changes as version 4?");
    changes = { ...noChanges, base: { id: 14, number: 4, label: "Sprint 2", created_at: "2026-10-16T10:00:00Z" } };
    await userEvent.click(within(dialog).getByRole("button", { name: "Commit" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/changes/commit", body: { label: "" } });
    expect(await screen.findByText("Saved as version 4.")).toBeInTheDocument();
    await waitFor(() => expect(within(timeline).queryByText("Uncommitted changes")).not.toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole("heading", { name: /Version 4/ })).toBeInTheDocument());
    expect(within(timeline).getAllByRole("button")[0]).toHaveTextContent("Sprint 2");
    expect(within(timeline).getAllByRole("button")[0].closest("li")).toHaveClass("saved");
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
