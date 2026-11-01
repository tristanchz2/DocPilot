import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const rule = { id: 21, code: "NFR1", title: "Checkout latency", text: "The checkout shall complete within two seconds.", kind: "non_functional" as const };
const own = { id: 21, code: "NFR1", title: "Checkout latency", text: "The checkout shall complete within two seconds.", kind: "non_functional" as const };
const shared = { id: 22, code: "NFR2", title: "Data protection", text: "All customer data must be encrypted at rest.", kind: "non_functional" as const };
const fast = { id: 21, code: "NFR1", title: "Checkout latency", text: "Checkout shall respond within 30 ms.", kind: "non_functional" as const };
const slow = { id: 22, code: "NFR2", title: "Response budget", text: "Checkout shall respond within 50 ms.", kind: "non_functional" as const };

const draft = {
  id: 10,
  project_id: 2,
  source: "document" as const,
  status: "active" as const,
  code: "FR1",
  title: "Receipt",
  text: "The system shall email a receipt after every payment.",
  kind: "functional" as const,
  priority: "High",
  document_id: 7,
  filename: "urs.md",
  document_removed: false,
  confirmed_at: null,
  created_at: "2026-10-13T08:00:00Z",
  rule_count: 0,
  global_rule_count: 0,
  non_functional_count: 0,
  business_rule_count: 0,
  constraint_count: 0,
};

const confirmed = {
  ...draft,
  id: 11,
  code: "FR2",
  title: "Card payment",
  text: "The system shall let a customer pay with a credit card.",
  confirmed_at: "2026-10-13T09:00:00Z",
  rule_count: 1,
  global_rule_count: 1,
  non_functional_count: 1,
  business_rule_count: 0,
  constraint_count: 0,
};

function renderFrs(
  extra: Parameters<typeof mockApi>[0]["extra"] = [],
  frs = { frs: [draft, confirmed], counts: { total: 2, draft: 1, confirmed: 1 }, pending: 0, running: false, error: "" }
) {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/2/documents", body: [] },
      { method: "GET", path: "/api/projects/2/requirements", body: { requirements: [], documents: [] } },
      { method: "GET", path: "/api/projects/2/requirements/links", body: { links: [], pending: 0, running: false, error: "" } },
      {
        method: "GET",
        path: "/api/projects/2/frs",
        body: frs,
      },
      ...extra,
    ],
  });
  render(
    <ProjectPage
      user={makeUser()}
      project={makeProject({ id: 2, title: "Specs", expert: "requirement" })}
      initialView="frs"
      onBack={() => undefined}
      onProjectUpdated={() => undefined}
    />
  );
  return api;
}

describe("functional requirement surface", () => {
  it("lists drafts and confirmed requirements with their counts", async () => {
    renderFrs();
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    // Filter dropdown trigger shows All (2)
    const filterBtn = within(panel).getByRole("button", { name: /All \(2\)/ });
    expect(filterBtn).toBeInTheDocument();

    // Opening the dropdown shows all filter options with counts
    await userEvent.click(filterBtn);
    expect(within(panel).getByRole("menuitem", { name: /Draft \(1\)/ })).toBeInTheDocument();
    expect(within(panel).getByRole("menuitem", { name: /Confirmed \(1\)/ })).toBeInTheDocument();
    expect(within(panel).getByRole("menuitem", { name: /Completed \(0\)/ })).toBeInTheDocument();
    expect(within(panel).getByRole("menuitem", { name: /Incomplete \(2\)/ })).toBeInTheDocument();

    expect(within(panel).getByText("Receipt")).toBeInTheDocument();
    expect(within(panel).getByText("not confirmed")).toBeInTheDocument();
    expect(within(panel).getByText("Card payment")).toBeInTheDocument();
    expect(within(panel).getByText("confirmed")).toBeInTheDocument();

    // The outer row only counts rules specific to this requirement (project-wide is not counted)
    expect(within(panel).getByText("1 rule")).toBeInTheDocument();
    expect(within(panel).queryByText("+1 shared")).not.toBeInTheDocument();
  });

  it("toggles completion checkbox on outer row and updates via API", async () => {
    const api = renderFrs([{ method: "PATCH", path: "/api/projects/2/frs/10", status: 200, body: { ...draft, completed: true } }]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    const checkBtn = within(panel).getByRole("checkbox", { name: "Mark Receipt as completed" });
    await userEvent.click(checkBtn);

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.method === "PATCH" && entry.path === "/api/projects/2/frs/10");
      expect(call?.body).toMatchObject({ completed: true });
    });
  });

  it("opens a popup modal window on row click with completion and detail controls", async () => {
    const api = renderFrs([
      { method: "PATCH", path: "/api/projects/2/frs/11", status: 200, body: { ...confirmed, completed: true } },
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: { fr: { ...rule, code: "FR2" }, global: [], rules: [], pending: 0, running: false, error: "" },
      },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    // Clicking the row opens the modal popup
    await userEvent.click(within(panel).getByText("Card payment"));
    const modal = await screen.findByRole("dialog");
    expect(modal).toBeInTheDocument();
    expect(within(modal).getByRole("heading", { name: "Card payment" })).toBeInTheDocument();

    // Complete button inside the modal toggles completion
    const completeBtn = within(modal).getByRole("button", { name: "Complete" });
    await userEvent.click(completeBtn);

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.method === "PATCH" && entry.path === "/api/projects/2/frs/11");
      expect(call?.body).toMatchObject({ completed: true });
    });

    // Close button closes the modal
    await userEvent.click(within(modal).getByRole("button", { name: "Close dialog" }));
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
  });

  it("filters requirements by completed and incomplete via dropdown menu", async () => {
    renderFrs([], {
      frs: [
        draft,
        { ...confirmed, completed: true, completed_at: "2026-10-31T10:00:00Z" },
      ],
      counts: { total: 2, draft: 1, confirmed: 1 },
      pending: 0,
      running: false,
      error: "",
    });
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    // Filter by completed
    await userEvent.click(within(panel).getByRole("button", { name: /All \(2\)/ }));
    await userEvent.click(within(panel).getByRole("menuitem", { name: /Completed \(1\)/ }));

    expect(within(panel).getByText("Card payment")).toBeInTheDocument();
    expect(within(panel).queryByText("Receipt")).not.toBeInTheDocument();

    // Filter by incomplete
    await userEvent.click(within(panel).getByRole("button", { name: /Completed \(1\)/ }));
    await userEvent.click(within(panel).getByRole("menuitem", { name: /Incomplete \(1\)/ }));

    expect(within(panel).getByText("Receipt")).toBeInTheDocument();
    expect(within(panel).queryByText("Card payment")).not.toBeInTheDocument();
  });

  it("edits a requirement through the API", async () => {
    const api = renderFrs([{ method: "PATCH", path: "/api/projects/2/frs/10", status: 200, body: draft }]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Receipt"));
    await userEvent.click(within(panel).getByRole("button", { name: "Edit" }));
    const textarea = within(panel).getByLabelText("Requirement");
    await userEvent.clear(textarea);
    await userEvent.type(textarea, "The system shall email a receipt within a minute.");
    await userEvent.click(within(panel).getByRole("button", { name: "Save" }));

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.method === "PATCH" && entry.path === "/api/projects/2/frs/10");
      expect(call?.body).toMatchObject({ text: "The system shall email a receipt within a minute." });
    });
  });

  it("deletes a requirement with a confirmation dialog", async () => {
    const api = renderFrs([{ method: "DELETE", path: "/api/projects/2/frs/10", status: 200, body: {} }]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Receipt"));
    const deleteButton = within(panel).getByRole("button", { name: "Delete" });
    expect(deleteButton).toHaveClass("fr-btn-delete");

    // Click delete -> shows confirmation dialog
    await userEvent.click(deleteButton);
    const dialog = await screen.findByRole("alertdialog");
    expect(within(dialog).getByText(/Delete FR1: Receipt\?/)).toBeInTheDocument();

    // Cancel does not delete
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(api.calls.find((entry) => entry.method === "DELETE")).toBeUndefined();

    // Click delete again and confirm
    await userEvent.click(within(panel).getByRole("button", { name: "Delete" }));
    const confirmDialog = await screen.findByRole("alertdialog");
    await userEvent.click(within(confirmDialog).getByRole("button", { name: "Delete requirement" }));

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.method === "DELETE" && entry.path === "/api/projects/2/frs/10");
      expect(call).toBeDefined();
    });
  });

  it("confirms every draft in one action", async () => {
    const api = renderFrs([{ method: "POST", path: "/api/projects/2/frs/confirm", status: 202, body: { confirmed: 1, ids: [10] } }]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByRole("button", { name: "Confirm all" }));

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.path === "/api/projects/2/frs/confirm");
      expect(call?.method).toBe("POST");
      expect(call?.body).toMatchObject({ ids: null });
    });
  });

  it("shows a saved requirement's matched rules when it is expanded", async () => {
    renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr: { ...rule, code: "FR2" },
          global: [],
          rules: [{ edge_id: 5, scope: "fr", strength: "must", rationale: "Checkout must stay fast.", origin: "auto", status: "active", rule }],
          pending: 0,
          running: false,
          error: "",
        },
      },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));

    // Each requirement still knows which document it came from.
    expect(within(panel).getByText("urs.md")).toBeInTheDocument();
    const relations = await screen.findByRole("group", { name: "Rules for Card payment" });
    expect(within(relations).getByText("Non-functional requirements")).toBeInTheDocument();
    expect(within(relations).getByText(/Checkout latency/)).toBeInTheDocument();
  });

  it("keeps a requirement's origin when the file it came from is removed", async () => {
    renderFrs([], {
      frs: [{ ...confirmed, document_removed: true }],
      counts: { total: 1, draft: 0, confirmed: 1 },
      pending: 0,
      running: false,
      error: "",
    });
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));

    expect(within(panel).getByText("urs.md · file removed")).toBeInTheDocument();
  });

  it("displays matched rules as clean cards with reason blocks and no delete/ignore buttons", async () => {
    renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr: { ...rule, code: "FR2" },
          global: [],
          rules: [{ edge_id: 5, scope: "fr", strength: "must", rationale: "Checkout must stay fast.", origin: "auto", status: "active", rule }],
          pending: 0,
          running: false,
          error: "",
        },
      },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));
    const relations = await screen.findByRole("group", { name: "Rules for Card payment" });

    expect(within(relations).getByText("must")).toBeInTheDocument();
    expect(within(relations).getByText("NFR1")).toBeInTheDocument();
    expect(within(relations).getByText("Checkout latency")).toBeInTheDocument();
    expect(within(relations).getByText("Reason:")).toBeInTheDocument();
    expect(within(relations).getByText("Checkout must stay fast.")).toBeInTheDocument();

    // Verify delete/ignore buttons are completely removed
    expect(within(relations).queryByRole("button", { name: /Ignore/ })).not.toBeInTheDocument();
    expect(within(relations).queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
  });

  it("shows project-wide rules inside every requirement's list", async () => {
    renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/rules/global",
        body: {
          fr: null,
          global: [{ edge_id: 9, scope: "global", strength: "must", rationale: "Applies across the project.", origin: "auto", status: "active", rule: shared }],
          rules: [],
          pending: 0,
          running: false,
          error: "",
        },
      },
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr: { ...own, code: "FR2" },
          global: [{ edge_id: 9, scope: "global", strength: "must", rationale: "Applies across the project.", origin: "auto", status: "active", rule: shared }],
          rules: [{ edge_id: 5, scope: "fr", strength: "must", rationale: "Checkout must stay fast.", origin: "auto", status: "active", rule: own }],
          pending: 0,
          running: false,
          error: "",
        },
      },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    // The project-level block still exists for managing the shared list.
    expect(await screen.findByText(/1 project-wide rule/)).toBeInTheDocument();

    await userEvent.click(within(panel).getByText("Card payment"));
    const rules = await screen.findByRole("group", { name: "Rules for Card payment" });
    // The same shared rule is also part of this requirement's implementation list inside a default-closed details dropdown.
    expect(within(rules).getByText("Project-wide")).toBeInTheDocument();
    const globalDetails = within(rules).getByText("Project-wide").closest("details");
    expect(globalDetails).not.toBeNull();
    expect(globalDetails?.open).toBe(false);

    expect(within(rules).getByText(/Checkout latency/)).toBeInTheDocument();
    expect(within(rules).getByText(/Data protection/)).toBeInTheDocument();
  });

  it("warns when two rules attached to the same requirement disagree", async () => {
    const api = renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr: { ...fast, code: "FR2" },
          global: [],
          rules: [
            { edge_id: 5, scope: "fr", strength: "must", rationale: "", origin: "auto", status: "active", rule: fast },
            { edge_id: 6, scope: "fr", strength: "must", rationale: "", origin: "auto", status: "active", rule: slow },
          ],
          conflicts: [{ link_id: 33, relation: "refinement", explanation: "30 ms versus 50 ms for the same response.", needs_reconcile: true, source: fast, target: slow }],
          pending: 0,
          running: false,
          error: "",
        },
      },
      { method: "PATCH", path: "/api/projects/2/requirements/links/33", status: 200, body: {} },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));
    const rules = await screen.findByRole("group", { name: "Rules for Card payment" });
    expect(within(rules).getByText("Rules that disagree")).toBeInTheDocument();
    expect(within(rules).getByText("30 ms versus 50 ms for the same response.")).toBeInTheDocument();

    await userEvent.click(within(rules).getByRole("button", { name: "Not a conflict" }));

    await waitFor(() => {
      const call = api.calls.find((entry) => entry.path === "/api/projects/2/requirements/links/33");
      expect(call?.method).toBe("PATCH");
      expect(call?.body).toMatchObject({ resolution: "dismissed" });
    });
  });

  it("warns when a requirement and one of its rules disagree", async () => {
    const fr = { ...confirmed, code: "FR2", title: "Checkout", text: "The checkout shall respond within 30 ms." };
    const api = renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr,
          global: [],
          rules: [{ edge_id: 5, scope: "fr", strength: "must", rationale: "", origin: "auto", status: "active", rule }],
          conflicts: [{
            link_id: 44,
            kind: "fr_rule",
            relation: "contradiction",
            explanation: "The requirement says 30 ms; its rule says 50 ms.",
            needs_reconcile: true,
            source: fr,
            target: rule,
          }],
          pending: 0,
          running: false,
          error: "",
        },
      },
      { method: "PATCH", path: "/api/projects/2/requirements/links/44", status: 200, body: {} },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));
    const rules = await screen.findByRole("group", { name: "Rules for Card payment" });
    expect(within(rules).getByText("Requirement and rules disagree")).toBeInTheDocument();
    expect(within(rules).getByText("The requirement says 30 ms; its rule says 50 ms.")).toBeInTheDocument();
    expect(within(rules).getByRole("button", { name: "Ignore NFR1" })).toBeInTheDocument();

    await userEvent.click(within(rules).getByRole("button", { name: "Not a conflict" }));
    await waitFor(() => {
      const call = api.calls.find((entry) => entry.path === "/api/projects/2/requirements/links/44");
      expect(call?.body).toMatchObject({ resolution: "dismissed" });
    });
  });

  it("renders project-wide rules as clean cards without delete buttons", async () => {
    renderFrs([
      {
        method: "GET",
        path: "/api/projects/2/requirements/rules/global",
        body: {
          fr: null,
          global: [{ edge_id: 9, scope: "global", strength: "must", rationale: "", origin: "auto", status: "active", rule: shared }],
          rules: [],
          pending: 0,
          running: false,
          error: "",
        },
      },
      {
        method: "GET",
        path: "/api/projects/2/requirements/11/rules",
        body: {
          fr: { ...own, code: "FR2" },
          global: [{ edge_id: 9, scope: "global", strength: "must", rationale: "Security baseline across all endpoints.", origin: "auto", status: "active", rule: shared }],
          rules: [{ edge_id: 5, scope: "fr", strength: "must", rationale: "Checkout must stay fast.", origin: "auto", status: "active", rule: own }],
          pending: 0,
          running: false,
          error: "",
        },
      },
    ]);
    const panel = await screen.findByRole("region", { name: "Functional requirements" });

    await userEvent.click(within(panel).getByText("Card payment"));
    const rules = await screen.findByRole("group", { name: "Rules for Card payment" });
    const globalGroup = within(rules).getByText("Project-wide").closest("section");
    expect(globalGroup).not.toBeNull();

    // Project-wide rule card displays properly without delete buttons
    expect(within(globalGroup as HTMLElement).getByText("Data protection")).toBeInTheDocument();
    expect(within(globalGroup as HTMLElement).queryByRole("button", { name: /Delete/ })).not.toBeInTheDocument();
  });
});
