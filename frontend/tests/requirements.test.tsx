import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { RequirementPanel } from "../src/components/requirements/RequirementPanel";
import type { Requirement, RequirementDocument, RequirementKind } from "../src/types";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const documents: RequirementDocument[] = [
  { document_id: 1, filename: "payments-srs.md", status: "ready", processing_stage: "completed", error_message: null, count: 3 },
  { document_id: 2, filename: "refunds-urs.md", status: "ready", processing_stage: "completed", error_message: null, count: 1 },
];

function requirement(id: number, document_id: number, code: string, title: string, kind: RequirementKind, extra: Partial<Requirement> = {}): Requirement {
  return {
    id,
    project_id: 1,
    document_id,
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

function renderPanel(
  extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = [],
  body: { requirements: Requirement[]; documents: RequirementDocument[] } = { requirements, documents }
) {
  const api = mockApi({ extra: [{ method: "GET", path: "/api/projects/1/requirements", body }, ...extra] });
  render(<RequirementPanel projectId={1} />);
  return api;
}

describe("requirement panel", () => {
  it("lists requirements by file with kind filters and search", async () => {
    renderPanel();

    expect(await screen.findByRole("region", { name: "payments-srs.md" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "refunds-urs.md" })).toBeInTheDocument();
    expect(screen.getByLabelText("4 requirements")).toBeInTheDocument();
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
