import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequirementPanel } from "../src/components/requirements/RequirementPanel";
import type { Requirement, RequirementDocument, RequirementKind, RequirementLink } from "../src/types";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const documents: RequirementDocument[] = [
  { document_id: 1, filename: "payments-srs.md", status: "ready", processing_stage: "completed", error_message: null, role: "base", count: 3 },
  { document_id: 2, filename: "refunds-urs.md", status: "ready", processing_stage: "completed", error_message: null, role: "update", count: 1 },
];
const noReview = { base: [documents[0]], documents: [] };

function requirement(id: number, document_id: number, code: string, title: string, kind: RequirementKind, extra: Partial<Requirement> = {}): Requirement {
  return {
    id,
    project_id: 1,
    document_id,
    source: "document" as const,
    status: "active" as const,
    superseded_by: null,
    filename: documents.find((doc) => doc.document_id === document_id)!.filename,
    code,
    title,
    text: `${title} statement.`,
    kind,
    priority: "",
    feature: "",
    position: id,
    chunk_ids: [10 + id],
    created_at: "2026-10-13T08:00:00Z",
    ...extra,
  };
}

const requirements = [
  requirement(1, 1, "FR1", "Card payment", "functional", {
    priority: "High",
    feature: "Payments",
    text: "The system shall let a customer pay an order with a credit card.",
  }),
  requirement(2, 1, "NFR1", "Checkout latency", "non_functional"),
  requirement(3, 1, "BR1", "Refund window", "business_rule"),
  requirement(4, 2, "", "Refund approval", "functional"),
];

const noLinks = { links: [] as RequirementLink[], pending: 0, running: false, error: "" };
const emptyDiff = { added: [], removed: [], changed: [], links_added: [], links_removed: [], decided: [], reopened: [], superseded: [], reinstated: [] };
const noChanges = { base: { id: 11, number: 2, label: "Sprint 1", created_at: "2026-10-14T08:00:00Z" }, diff: emptyDiff, counts: { decisions: 0, notes: 0, requirements: 0, relations: 0 }, total: 0, pending_link_ids: [], pending_note_ids: [], has_file_changes: false, requirements: [], warnings: [] };

function renderPanel(
  extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = [],
  body: { requirements: Requirement[]; documents: RequirementDocument[] } = { requirements, documents },
  links = noLinks
) {
  const api = mockApi({
    extra: [
      ...extra,
      { method: "GET", path: "/api/projects/1/requirements", body },
      { method: "GET", path: "/api/projects/1/requirements/links", body: links },
      { method: "GET", path: "/api/projects/1/requirements/quality", body: { checked: 4, flagged: 0, score: 100, by_rule: {}, items: [] } },
      { method: "GET", path: "/api/projects/1/requirements/changes", body: noChanges },
      { method: "GET", path: "/api/projects/1/requirements/review", body: noReview },
    ],
  });
  render(<RequirementPanel projectId={1} />);
  return api;
}

describe("requirement panel", () => {
  it("lists requirements by file with kind filters and search", async () => {
    renderPanel();

    expect(await screen.findByRole("region", { name: "payments-srs.md" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "refunds-urs.md" })).toBeInTheDocument();
    expect(screen.getByText("FR1")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /^Functional/ }));
    expect(screen.getByText("Card payment")).toBeInTheDocument();
    expect(screen.getByText("Refund approval")).toBeInTheDocument();
    expect(screen.queryByText("Checkout latency")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /^All/ }));
    await userEvent.type(screen.getByLabelText("Filter requirements"), "refund");
    expect(screen.getByText("Refund window")).toBeInTheDocument();
    expect(screen.getByText("Refund approval")).toBeInTheDocument();
    expect(screen.queryByText("Card payment")).not.toBeInTheDocument();
  });

  it("opens a requirement and shows its passage", async () => {
    renderPanel([
      {
        method: "GET",
        path: "/api/projects/1/requirements/1/chunks",
        body: [{ id: 11, document_id: 1, filename: "payments-srs.md", chunk_index: 2, content: "The system shall let a customer pay an order with a credit card.", token_count: 14 }],
      },
    ]);

    await userEvent.click(await screen.findByRole("button", { name: /Card payment/ }));

    expect(screen.getByText("The system shall let a customer pay an order with a credit card.")).toBeInTheDocument();
    expect(screen.getByText("High priority")).toBeInTheDocument();
    expect(screen.getByText("Payments")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show passage" }));
    expect(await screen.findByText(/chunk #2/)).toBeInTheDocument();
    expect(screen.getAllByText(/credit card/)).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Hide passage" }));
    expect(screen.queryByText(/chunk #2/)).not.toBeInTheDocument();
  });

  it("offers to analyse files that have no requirements yet", async () => {
    const pending: RequirementDocument = { document_id: 1, filename: "payments-srs.md", status: "ready", processing_stage: "completed", error_message: null, count: 0 };
    const api = renderPanel(
      [{ method: "POST", path: "/api/projects/1/requirements/analyse", body: [{ ...pending, status: "processing", processing_stage: "requirements" }] }],
      { requirements: [], documents: [pending] }
    );

    expect(await screen.findByText("Files not analysed yet")).toBeInTheDocument();
    await userEvent.click(screen.getAllByRole("button", { name: "Analyse 1 file" })[0]);

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/analyse", body: {} });
    expect(await screen.findByRole("status")).toHaveTextContent("Extracting requirements from payments-srs.md");
    expect(screen.queryByRole("button", { name: "Analyse 1 file" })).not.toBeInTheDocument();
  });

  it("lists conflicts and jumps to the requirements involved", async () => {
    const links = {
      links: [
        { id: 9, source_id: 2, target_id: 4, relation: "contradiction" as const, explanation: "Two seconds versus five.", created_at: "2026-10-13T08:00:00Z" },
        { id: 10, source_id: 1, target_id: 3, relation: "duplicate" as const, explanation: "", created_at: "2026-10-13T08:00:00Z" },
      ],
      pending: 0,
      running: false,
      error: "",
    };
    renderPanel([], undefined, links);

    const tab = await screen.findByRole("tab", { name: /Conflicts/ });
    expect(tab).toHaveTextContent("1");
    expect(screen.getAllByRole("group", { name: /^Relations of/ })).toHaveLength(4);
    await userEvent.click(tab);

    const contradictions = screen.getByRole("region", { name: "Contradictions" });
    expect(within(contradictions).getByText("contradicts")).toBeInTheDocument();
    expect(within(contradictions).getByText("Two seconds versus five.")).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Duplicates" })).toHaveTextContent("FR1 Card payment");
    await userEvent.click(within(contradictions).getByRole("button", { name: /^Refund approval/ }));

    expect(screen.getByRole("tab", { name: "List" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Refund approval statement.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /is refined by|contradicts NFR1 Checkout latency/ })).toBeInTheDocument();
  });

  it("shows relation chips on each row and explores a requirement's neighbourhood", async () => {
    const links = {
      links: [
        { id: 9, source_id: 2, target_id: 4, relation: "contradiction" as const, explanation: "Two seconds versus five.", resolution: "", resolution_note: "", resolved_at: null, created_at: "2026-10-13T08:00:00Z" },
        { id: 10, source_id: 1, target_id: 3, relation: "duplicate" as const, explanation: "", resolution: "both", resolution_note: "", resolved_at: "2026-10-14T08:00:00Z", created_at: "2026-10-13T08:00:00Z" },
      ],
      pending: 0,
      running: false,
      error: "",
    };
    const api = renderPanel(
      [{ method: "GET", path: "/api/projects/1/requirements/2/similar", body: [{ id: 3, code: "BR1", title: "Refund window", kind: "business_rule", feature: "", filename: "payments-srs.md" }] }],
      undefined,
      links
    );

    const chips = await screen.findByRole("group", { name: "Relations of NFR1 Checkout latency" });
    const chip = within(chips).getByRole("button", { name: /contradicts Refund approval/ });
    expect(within(screen.getByRole("group", { name: "Relations of FR1 Card payment" })).getByRole("button", { name: /duplicates BR1/ })).toHaveClass("decided");
    const refundRow = screen.getByRole("button", { name: /^Refund approval/ }).closest("li");
    await userEvent.hover(chip);
    expect(refundRow).toHaveClass("hinted");
    await userEvent.unhover(chip);
    expect(refundRow).not.toHaveClass("hinted");

    await userEvent.click(screen.getByRole("button", { name: /^NFR1\s*Checkout latency/ }));
    expect(screen.getByText("Changing this touches 1 requirement.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Show related" }));

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Related to NFR1 Checkout latency");
    expect(within(screen.getByRole("region", { name: "Contradictions" })).getByRole("button", { name: /^Refund approval/ })).toBeInTheDocument();
    expect(within(await screen.findByRole("region", { name: "Similar wording" })).getByText("Refund window")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "payments-srs.md" })).not.toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "GET", path: "/api/projects/1/requirements/2/similar", body: undefined });

    await userEvent.click(screen.getByRole("button", { name: "All requirements" }));
    expect(await screen.findByRole("region", { name: "payments-srs.md" })).toBeInTheDocument();
  });

  it("records a decision on a contradiction and can reopen it", async () => {
    const open = { id: 9, source_id: 2, target_id: 4, relation: "contradiction" as const, explanation: "Two seconds versus five.", resolution: "" as const, resolution_note: "", resolved_at: null, created_at: "2026-10-13T08:00:00Z" };
    const decided = { ...open, resolution: "keep_source" as const, resolved_at: "2026-10-14T08:00:00Z" };
    let state = open;
    const api = renderPanel(
      [{ method: "PATCH", path: "/api/projects/1/requirements/links/9", body: () => state }],
      undefined,
      { links: [open], pending: 0, running: false, error: "" }
    );

    await userEvent.click(await screen.findByRole("tab", { name: /Conflicts/ }));
    state = decided;
    await userEvent.click(screen.getByRole("button", { name: "Keep NFR1" }));

    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1/requirements/links/9", body: { resolution: "keep_source", note: "" } });
    const decidedSection = await screen.findByRole("region", { name: "Decided" });
    expect(within(decidedSection).getByText(/Kept NFR1 · the note superseded|Kept NFR1/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Contradictions" })).not.toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Conflicts/ })).not.toHaveTextContent("1");

    const patches = () => api.calls.filter((call) => call.method === "PATCH").length;
    const before = patches();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(patches()).toBe(before);
    expect(screen.queryByLabelText("Decision note")).not.toBeInTheDocument();
    await userEvent.click(within(decidedSection).getByRole("button", { name: "Add note" }));
    await userEvent.click(screen.getByRole("button", { name: "Skip" }));
    expect(screen.queryByLabelText("Decision note")).not.toBeInTheDocument();
    await userEvent.click(within(decidedSection).getByRole("button", { name: "Add note" }));
    state = { ...decided, resolution_note: "Finance agreed." };
    await userEvent.type(screen.getByLabelText("Decision note"), "Finance agreed.{Enter}");
    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1/requirements/links/9", body: { resolution: "keep_source", note: "Finance agreed." } });
    expect(await within(decidedSection).findByText(/Finance agreed\./)).toBeInTheDocument();

    state = open;
    await userEvent.click(within(decidedSection).getByRole("button", { name: "Reopen" }));
    expect(await screen.findByRole("region", { name: "Contradictions" })).toBeInTheDocument();
  });

  it("reviews an update against the base and records the decision", async () => {
    const extra = requirement(6, 2, "BR2", "Refund limit", "business_rule");
    const link = { id: 9, source_id: 4, target_id: 2, relation: "contradiction" as const, explanation: "Two seconds versus five.", resolution: "" as const, resolution_note: "", resolved_at: null, created_at: "2026-10-13T08:00:00Z" };
    const other = { id: 2, code: "NFR1", title: "Checkout latency", kind: "non_functional", feature: "", filename: "payments-srs.md" };
    let reviewBody = {
      base: [documents[0]],
      documents: [
        {
          document_id: 2,
          filename: "refunds-urs.md",
          status: "ready",
          total: 2,
          reviewed: 1,
          items: [
            { requirement: requirements[3], outcome: "contradiction", reviewed: false, links: [{ link, other }] },
            { requirement: extra, outcome: "new", reviewed: true, links: [] },
          ],
        },
      ],
    };
    const api = renderPanel(
      [
        { method: "GET", path: "/api/projects/1/requirements/review", body: () => reviewBody },
        { method: "PATCH", path: "/api/projects/1/requirements/links/9", body: { ...link, resolution: "keep_target", resolved_at: "2026-10-14T08:00:00Z" } },
      ],
      { requirements: [...requirements, extra], documents },
      { links: [link], pending: 0, running: false, error: "" }
    );

    expect(await screen.findByTestId("req-base")).toHaveTextContent("Base payments-srs.md · 3 requirements · 1 update under review");
    const tab = screen.getByRole("tab", { name: /Review/ });
    expect(tab).toHaveTextContent("1");
    await userEvent.click(tab);

    const doc = screen.getByRole("region", { name: "refunds-urs.md" });
    expect(within(doc).getByText("1 of 2 reviewed")).toBeInTheDocument();
    const contradicts = within(doc).getByRole("region", { name: "Contradicts the base · refunds-urs.md" });
    expect(within(contradicts).getByText("Refund approval statement.")).toBeInTheDocument();
    expect(within(contradicts).getByRole("button", { name: /contradicts.*NFR1 Checkout latency/ })).toBeInTheDocument();
    expect(within(within(doc).getByRole("region", { name: "New · refunds-urs.md" })).getByText("accepted")).toBeInTheDocument();

    reviewBody = { ...reviewBody, documents: [{ ...reviewBody.documents[0], reviewed: 2, items: [{ ...reviewBody.documents[0].items[0], reviewed: true, links: [{ link: { ...link, resolution: "keep_target" }, other }] }, reviewBody.documents[0].items[1]] }] };
    await userEvent.click(within(contradicts).getByRole("button", { name: "Keep NFR1" }));

    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1/requirements/links/9", body: { resolution: "keep_target", note: "" } });
    expect(await within(doc).findByText("2 of 2 reviewed")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: /Review/ })).not.toHaveTextContent("1");
  });

  it("commits uncommitted changes as one version after confirming, or undoes them", async () => {
    const decided = { id: 9, source_id: 2, target_id: 4, relation: "contradiction" as const, explanation: "Two seconds versus five.", resolution: "keep_source" as const, resolution_note: "", resolved_at: "2026-10-15T08:00:00Z", created_at: "2026-10-13T08:00:00Z" };
    const note = requirement(5, 1, "", "Receipts are emailed", "business_rule", { document_id: null, source: "note", filename: "" });
    let changes = { ...noChanges, counts: { decisions: 1, notes: 1, requirements: 0, relations: 0 }, total: 2, pending_link_ids: [9], pending_note_ids: [5], has_file_changes: false };
    const api = renderPanel(
      [
        { method: "GET", path: "/api/projects/1/requirements/changes", body: () => changes },
        { method: "POST", path: "/api/projects/1/requirements/changes/commit", body: { id: 12, number: 3, trigger: "commit", label: "Sprint 2", created_at: "2026-10-15T09:00:00Z", counts: { requirements: 4, superseded: 1, added: 1, removed: 0, changed: 0, links_added: 0, decided: 1 } }, status: 201 },
        { method: "POST", path: "/api/projects/1/requirements/changes/discard", body: () => changes },
      ],
      { requirements: [...requirements, note], documents },
      { links: [decided], pending: 0, running: false, error: "" }
    );

    const bar = await screen.findByRole("status", { name: "" });
    expect(bar).toHaveTextContent("2 uncommitted changes · 1 decision · 1 note");
    expect(within(screen.getByRole("region", { name: "Your notes" })).getByText("uncommitted")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Conflicts/ }));
    expect(within(screen.getByRole("region", { name: "Decided" })).getByText("uncommitted")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    const undo = await screen.findByRole("alertdialog");
    expect(undo).toHaveTextContent("Undo 2 uncommitted changes?");
    expect(undo).toHaveTextContent("Decisions and notes go back to version 2.");
    await userEvent.click(within(undo).getByRole("button", { name: "Cancel" }));
    expect(api.calls.some((call) => call.path.endsWith("/changes/discard"))).toBe(false);

    await userEvent.click(screen.getByRole("button", { name: "Commit…" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Save 2 changes as version 3?");
    await userEvent.type(within(dialog).getByLabelText("Label (optional)"), "Sprint 2");
    changes = { ...noChanges, base: { id: 12, number: 3, label: "Sprint 2", created_at: "2026-10-15T09:00:00Z" } };
    await userEvent.click(within(dialog).getByRole("button", { name: "Commit" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/changes/commit", body: { label: "Sprint 2" } });
    expect(await screen.findByText("Saved as version 3.")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText(/uncommitted change/)).not.toBeInTheDocument());
  });

  it("sets a superseded requirement aside under its own group", async () => {
    const link = { id: 9, source_id: 2, target_id: 4, relation: "contradiction" as const, explanation: "Two seconds versus five.", resolution: "keep_target" as const, resolution_note: "Finance agreed.", resolved_at: "2026-10-14T08:00:00Z", created_at: "2026-10-13T08:00:00Z" };
    const body = {
      requirements: requirements.map((entry) => (entry.id === 2 ? { ...entry, status: "superseded" as const, superseded_by: 4 } : entry)),
      documents,
    };
    renderPanel([], body, { links: [link], pending: 0, running: false, error: "" });

    expect(await screen.findByRole("tab", { name: /^All/ })).toHaveTextContent("3");
    expect(screen.queryByRole("tab", { name: /Non-functional/ })).not.toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "payments-srs.md" })).queryByText("Checkout latency")).not.toBeInTheDocument();
    const group = screen.getByRole("region", { name: "Superseded" });
    expect(within(group).getByRole("button", { name: /Superseded/ })).toHaveAttribute("aria-expanded", "false");

    await userEvent.click(within(group).getByRole("button", { name: /Superseded/ }));
    const row = within(group).getByRole("button", { name: /Checkout latency/ });
    expect(row).toHaveTextContent("superseded by Refund approval");
    await userEvent.click(row);
    expect(within(group).getByText(/Kept Refund approval · NFR1 superseded · Finance agreed\./)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /Features/ }));
    expect(screen.queryByText("Checkout latency")).not.toBeInTheDocument();
  });

  it("lists wording issues and jumps to the requirement", async () => {
    renderPanel([
      {
        method: "GET",
        path: "/api/projects/1/requirements/quality",
        body: {
          checked: 4,
          flagged: 1,
          score: 75,
          by_rule: { vague: 1 },
          items: [{ requirement_id: 2, code: "NFR1", title: "Checkout latency", kind: "non_functional", feature: "", issues: [{ rule: "vague", severity: "high", detail: "Uses words that can't be tested: fast", words: ["fast"] }] }],
        },
      },
    ]);

    const tab = await screen.findByRole("tab", { name: /Quality/ });
    expect(tab).toHaveTextContent("1");
    await userEvent.click(tab);

    expect(screen.getByRole("status")).toHaveTextContent("75");
    const section = screen.getByRole("region", { name: "Vague wording" });
    expect(within(section).getByText("Uses words that can't be tested: fast")).toBeInTheDocument();
    await userEvent.click(within(section).getByRole("button", { name: /NFR1 Checkout latency/ }));

    expect(screen.getByRole("tab", { name: "List" })).toHaveAttribute("aria-selected", "true");
    expect(within(screen.getByRole("list", { name: "Wording issues" })).getByText(/Vague wording/)).toBeInTheDocument();
  });

  it("prepares stakeholder questions for a feature", async () => {
    const api = renderPanel([
      { method: "POST", path: "/api/projects/1/requirements/questions", body: { feature: "Payments", questions: [{ question: "Which cards are accepted?", about: "FR1", why: "Scopes the payment provider." }] } },
    ]);

    await userEvent.click(await screen.findByRole("tab", { name: "Features" }));
    await userEvent.click(screen.getByRole("button", { name: /^Payments/ }));
    await userEvent.click(screen.getByRole("button", { name: "Questions to ask" }));

    expect(await screen.findByText("Which cards are accepted?")).toBeInTheDocument();
    expect(screen.getByText("Scopes the payment provider.")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/questions", body: { feature: "Payments" } });
  });

  it("offers to compare requirements that haven't been checked", async () => {
    const api = renderPanel(
      [{ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { ...noLinks, pending: 0, running: true } }],
      undefined,
      { ...noLinks, pending: 4 }
    );

    await userEvent.click(await screen.findByRole("tab", { name: /Conflicts/ }));
    expect(screen.getByRole("status")).toHaveTextContent("4 requirements not compared with the others yet.");
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { force: false } });
    expect(await screen.findByRole("status")).toHaveTextContent("Comparing each requirement");
  });

  it("adds a clarification and offers to roll it back when it contradicts", async () => {
    const note = requirement(9, 1, "", "The system shall confirm a payment within five seconds", "non_functional", {
      document_id: null,
      source: "note",
      filename: "",
      text: "The system shall confirm a payment within five seconds.",
      chunk_ids: [],
    });
    const api = renderPanel([
      {
        method: "POST",
        path: "/api/projects/1/requirements/notes",
        body: {
          requirement: note,
          links: [{ id: 20, source_id: 2, target_id: 9, relation: "contradiction", explanation: "Two seconds versus five seconds.", created_at: "2026-10-13T08:00:00Z" }],
          checked: true,
          error: "",
        },
      },
      { method: "DELETE", path: "/api/projects/1/requirements/notes/9", body: null, status: 204 },
    ]);

    await userEvent.click(await screen.findByRole("button", { name: "Add a clarification" }));
    await userEvent.type(screen.getByLabelText("Requirement"), "The system shall confirm a payment within five seconds.");
    await userEvent.selectOptions(screen.getByLabelText("Kind"), "non_functional");
    await userEvent.click(screen.getByRole("button", { name: "Save note" }));

    expect(api.calls).toContainEqual({
      method: "POST",
      path: "/api/projects/1/requirements/notes",
      body: { text: "The system shall confirm a payment within five seconds.", kind: "non_functional", feature: "" },
    });
    const alert = await screen.findByRole("alertdialog");
    expect(alert).toHaveTextContent("This note contradicts NFR1 Checkout latency");
    expect(alert).toHaveTextContent("Two seconds versus five seconds.");
    expect(within(alert).getByRole("button", { name: "Keep note" })).toBeInTheDocument();
    await userEvent.click(within(alert).getByRole("button", { name: "Roll back" }));

    expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/1/requirements/notes/9", body: undefined });
    expect(await screen.findByRole("status")).toHaveTextContent("The note was rolled back.");
    expect(screen.queryByRole("region", { name: "Your notes" })).not.toBeInTheDocument();
  });

  it("keeps a note that fits under your notes", async () => {
    const note = requirement(9, 1, "", "Receipts are emailed", "business_rule", { document_id: null, source: "note", filename: "", chunk_ids: [] });
    renderPanel([{ method: "POST", path: "/api/projects/1/requirements/notes", body: { requirement: note, links: [], checked: true, error: "" } }]);

    await userEvent.click(await screen.findByRole("button", { name: "Add a clarification" }));
    await userEvent.type(screen.getByLabelText("Requirement"), "Receipts are emailed after every payment.");
    await userEvent.click(screen.getByRole("button", { name: "Save note" }));

    expect(await screen.findByRole("status")).toHaveTextContent("doesn't conflict");
    const group = screen.getByRole("region", { name: "Your notes" });
    expect(within(group).getByText("Receipts are emailed")).toBeInTheDocument();
    expect(within(group).getByText("note")).toBeInTheDocument();
  });

  it("downloads an export", async () => {
    const api = renderPanel([{ method: "GET", path: "/api/projects/1/requirements/export?format=csv", body: "id,code" }]);
    vi.stubGlobal("URL", { ...URL, createObjectURL: vi.fn(() => "blob:requirements"), revokeObjectURL: vi.fn() });
    const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);
    await screen.findByRole("region", { name: "payments-srs.md" });

    await userEvent.click(within(screen.getByLabelText("Export")).getByRole("button", { name: "CSV" }));

    await waitFor(() => expect(click).toHaveBeenCalled());
    expect(api.calls).toContainEqual({ method: "GET", path: "/api/projects/1/requirements/export?format=csv", body: undefined });
    click.mockRestore();
  });

  it("explains a failed file", async () => {
    renderPanel([], {
      requirements: [],
      documents: [{ document_id: 3, filename: "broken.pdf", status: "failed", processing_stage: "requirements", error_message: "Requirement extraction failed: model offline", count: 0 }],
    });

    expect(await screen.findByRole("alert")).toHaveTextContent("broken.pdf");
    expect(screen.getByRole("alert")).toHaveTextContent("model offline");
    expect(screen.getByText("Nothing extracted yet")).toBeInTheDocument();
  });
});
