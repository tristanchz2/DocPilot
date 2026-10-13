import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import { makeDocument, makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const chart = {
  title: "Revenue by region",
  form: "grouped_bar",
  x: { name: "Region", values: ["North", "South"] },
  series: [
    { name: "2023", values: [1200, 980] },
    { name: "2024", values: [1450, 1010] },
  ],
  note: "2024 is higher in both regions.",
  source: { document_id: 7, filename: "report.md", table_index: 0, table_title: "Revenue by region", chunk_index: 0, rows: 2, header: ["Region", "2023", "2024"], table: [["North", "1,200", "1,450"], ["South", "980", "1,010"]] },
};
const table = { document_id: 7, filename: "report.md", index: 0, title: "Revenue by region", header: ["Region", "2023", "2024"], numeric: ["2023", "2024"], rows: 2, chunk_index: 0 };

function renderProject(extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = []) {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/3/documents", body: [makeDocument({ id: 7, project_id: 3, filename: "report.md" })] },
      { method: "GET", path: "/api/projects/3/tables", body: [table] },
      ...extra,
    ],
  });
  render(<ProjectPage user={makeUser()} project={makeProject({ id: 3, title: "Reports", expert: "basic" })} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  return api;
}

describe("charts in the chat", () => {
  it("suggests charting a table and renders the chart the expert built", async () => {
    const api = renderProject([{ method: "POST", path: "/api/projects/3/charts", body: chart }]);

    await userEvent.click(await screen.findByRole("button", { name: "Chart Revenue by region" }));
    expect(screen.getByPlaceholderText("Ask your expert team...")).toHaveValue("Chart Revenue by region");
    await userEvent.keyboard("{Enter}");

    await waitFor(() => expect(screen.getByRole("img", { name: "Revenue by region" })).toBeInTheDocument());
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/3/charts", body: { question: "Chart Revenue by region" } });
    expect(api.calls.some((call) => call.path === "/api/projects/3/chat")).toBe(false);
    expect(screen.getByText("2024 is higher in both regions.")).toBeInTheDocument();
    expect(screen.getByText("report.md · Table 1: Revenue by region · 2 rows")).toBeInTheDocument();
  });

  it("falls back to the document chat when no table matches", async () => {
    const api = renderProject([
      { method: "POST", path: "/api/projects/3/charts", status: 404, body: { detail: "No table in the files matches that question." } },
      { method: "POST", path: "/api/projects/3/chat", body: { answer: "There is no table about weather.", sources: [], model: "m", provider: "p", answer_path: "rag" } },
    ]);
    await screen.findByRole("button", { name: "Chart Revenue by region" });

    await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "Plot the weather{Enter}");

    await waitFor(() => expect(screen.getByText("There is no table about weather.")).toBeInTheDocument());
    expect(api.calls.map((call) => call.path).filter((path) => path.endsWith("/charts") || path.endsWith("/chat"))).toEqual(["/api/projects/3/charts", "/api/projects/3/chat"]);
    expect(screen.queryByRole("img", { name: /Revenue/ })).not.toBeInTheDocument();
  });

  it("understands chart requests in Chinese", async () => {
    const api = renderProject([{ method: "POST", path: "/api/projects/3/charts", body: chart }]);
    await screen.findByRole("button", { name: "Chart Revenue by region" });

    await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "帮我画一个各地区收入的柱状图{Enter}");

    await waitFor(() => expect(screen.getByRole("img", { name: "Revenue by region" })).toBeInTheDocument());
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/3/charts", body: { question: "帮我画一个各地区收入的柱状图" } });
  });

  it("leaves ordinary questions alone", async () => {
    const api = renderProject([{ method: "POST", path: "/api/projects/3/chat", body: { answer: "Summary.", sources: [], model: "m", provider: "p", answer_path: "rag" } }]);
    await screen.findByRole("button", { name: "Chart Revenue by region" });

    await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "Summarise the report{Enter}");

    await waitFor(() => expect(screen.getByText("Summary.")).toBeInTheDocument());
    expect(api.calls.some((call) => call.path.endsWith("/charts"))).toBe(false);
  });
});
