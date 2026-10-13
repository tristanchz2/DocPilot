import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequirementMapPanel } from "../src/components/requirements/RequirementMapPanel";
import type { Requirement, RequirementLink } from "../src/types";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

function requirement(id: number, code: string, title: string, feature: string, text = `${title} statement.`): Requirement {
  return {
    id,
    project_id: 1,
    document_id: 1,
    source: "document" as const,
    status: "active" as const,
    superseded_by: null,
    filename: "payments.md",
    code,
    title,
    text,
    kind: id % 2 ? "functional" : "non_functional",
    priority: "",
    feature,
    position: id,
    chunk_ids: [id],
    created_at: "2026-10-13T08:00:00Z",
  };
}

const requirements = [
  requirement(1, "FR1", "Card payment", "Checkout"),
  requirement(2, "NFR1", "Checkout latency", "Checkout", "The system shall confirm a payment within two seconds."),
  requirement(3, "NFR2", "Payment response time", "Checkout", "The system shall confirm a payment within five seconds."),
  requirement(4, "BR1", "Refund window", "Refunds"),
];
const links: RequirementLink[] = [
  { id: 10, source_id: 2, target_id: 3, relation: "contradiction", explanation: "Two seconds versus five seconds.", created_at: "2026-10-13T08:00:00Z" },
];

function renderMap(extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = [], pending = 0) {
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/1/requirements", body: { requirements, documents: [] } },
      { method: "GET", path: "/api/projects/1/requirements/links", body: { links, pending, running: false, error: "" } },
      ...extra,
    ],
  });
  render(<RequirementMapPanel projectId={1} title="Payments" />);
  return api;
}

describe("requirement map", () => {
  it("draws the requirements by feature with their relations", async () => {
    renderMap();

    expect(await screen.findByRole("img", { name: "Requirement map of Payments" })).toBeInTheDocument();
    expect(screen.getByText("4 requirements in 2 features · 1 contradiction · 0 duplicates")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "NFR1 Checkout latency" })).toBeInTheDocument();
    expect(screen.getByText("Checkout")).toBeInTheDocument();
    expect(screen.getByText("Refunds")).toBeInTheDocument();
    expect(document.querySelectorAll(".rmap-edge.contradiction")).toHaveLength(1);
  });

  it("opens a requirement and walks across a contradiction", async () => {
    renderMap();

    await userEvent.click(await screen.findByRole("button", { name: "NFR1 Checkout latency" }));

    const drawer = screen.getByRole("complementary", { name: "NFR1 Checkout latency" });
    expect(within(drawer).getByText("The system shall confirm a payment within two seconds.")).toBeInTheDocument();
    expect(within(drawer).getByText("Two seconds versus five seconds.")).toBeInTheDocument();
    await userEvent.click(within(drawer).getByRole("button", { name: /contradicts NFR2 Payment response time/ }));
    expect(screen.getByRole("complementary", { name: "NFR2 Payment response time" })).toBeInTheDocument();
  });

  it("can show only the linked requirements and start a check", async () => {
    const api = renderMap([{ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { links, pending: 0, running: true, error: "" } }], 2);

    expect(await screen.findByText(/2 requirements haven't been compared/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: "Linked" }));
    expect(screen.queryByRole("button", { name: "FR1 Card payment" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "NFR1 Checkout latency" })).toBeInTheDocument();
    expect(screen.getByText(/2 hidden/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Check 2 new" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/requirements/links/analyse", body: { force: false } });
    expect(screen.getByRole("button", { name: "Checking…" })).toBeDisabled();
  });
});
