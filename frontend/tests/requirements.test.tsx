import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequirementPanel } from "../src/components/requirements/RequirementPanel";
import type { Requirement, RequirementDocument, RequirementKind, RequirementLink } from "../src/types";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const documents: RequirementDocument[] = [
  { document_id: 1, filename: "payments-srs.md", status: "ready", processing_stage: "completed", error_message: null, deleted_at: null, count: 3 },
  { document_id: 2, filename: "refunds-urs.md", status: "ready", processing_stage: "completed", error_message: null, deleted_at: null, count: 1 },
];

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
    position: id,
    chunk_ids: [10 + id],
    wording: [],
    created_at: "2026-10-13T08:00:00Z",
    ...extra,
  };
}

const requirements = [
  requirement(1, 1, "FR1", "Card payment", "functional", {
    priority: "High",
    text: "The system shall let a customer pay an order with a credit card.",
  }),
  requirement(2, 1, "NFR1", "Checkout latency", "non_functional"),
  requirement(3, 1, "BR1", "Refund window", "business_rule"),
  requirement(4, 2, "", "Refund approval", "functional"),
];

const noLinks = { links: [] as RequirementLink[], pending: 0, running: false, error: "" };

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
    // A duplicate is not a decision a developer should be asked to make, so it stays out.
    expect(screen.queryByRole("region", { name: "Duplicates" })).not.toBeInTheDocument();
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
      [{ method: "GET", path: "/api/projects/1/requirements/2/similar", body: [{ id: 3, code: "BR1", title: "Refund window", kind: "business_rule", filename: "payments-srs.md" }] }],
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
  });

  it("shows wording hints inline", async () => {
    const hinted = requirement(2, 1, "NFR1", "Checkout latency", "non_functional", {
      wording: [{ rule: "vague", severity: "high", detail: "Uses words that can't be tested: fast", words: ["fast"] }],
    });
    renderPanel([], { requirements: [hinted], documents });

    await userEvent.click(await screen.findByRole("button", { name: /^NFR1/ }));

    const issues = screen.getByRole("list", { name: "Wording issues" });
    expect(within(issues).getByText(/Vague wording/)).toBeInTheDocument();
    expect(within(issues).getByText("Uses words that can't be tested: fast")).toBeInTheDocument();
  });

  it("offers to compare rules that haven't been checked", async () => {
    const api = renderPanel(
      [{ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { ...noLinks, pending: 0, running: true } }],
      undefined,
      { ...noLinks, pending: 4 }
    );

    await userEvent.click(await screen.findByRole("tab", { name: /Conflicts/ }));
    expect(screen.getByRole("status")).toHaveTextContent("4 rules not compared with the others yet.");
    await userEvent.click(screen.getByRole("button", { name: "Check now" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { force: false } });
    expect(await screen.findByRole("status")).toHaveTextContent("Comparing rules and the requirements they constrain");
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
      body: { text: "The system shall confirm a payment within five seconds.", kind: "non_functional" },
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
