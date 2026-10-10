import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage, Workspace } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

function renderProject(extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = []) {
  const onProjectUpdated = vi.fn();
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/1/documents", body: [] },
      { method: "GET", path: "/api/projects/1/study/items", body: [] },
      { method: "GET", path: "/api/projects/1/study/progress", body: [] },
      ...extra,
    ],
  });
  render(<ProjectPage user={makeUser()} project={makeProject({ id: 1, title: "Specs" })} onBack={() => undefined} onProjectUpdated={onProjectUpdated} />);
  return { api, onProjectUpdated };
}

describe("experts", () => {
  it("starts on the project's expert and offers its questions", async () => {
    renderProject();

    expect(await screen.findByRole("radio", { name: "Academic Expert" })).toBeChecked();
    expect(screen.getByText("0 sources · Academic Expert")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Which concepts should I revise first?" })).toBeInTheDocument();
    expect(screen.getByRole("tablist", { name: "Study modes" })).toBeInTheDocument();
  });

  it("switches expert, saves it and shows the placeholder workflow", async () => {
    const { api, onProjectUpdated } = renderProject([
      { method: "PATCH", path: "/api/projects/1", body: makeProject({ id: 1, title: "Specs", expert: "requirement" }) },
    ]);

    await userEvent.click(await screen.findByRole("radio", { name: "Requirement Expert" }));

    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1", body: { expert: "requirement" } });
    await waitFor(() => expect(onProjectUpdated).toHaveBeenCalledWith(expect.objectContaining({ expert: "requirement" })));
    expect(screen.getByRole("radio", { name: "Requirement Expert" })).toBeChecked();
    const panel = screen.getByRole("region", { name: "Requirement Expert" });
    expect(within(panel).getByText("In development")).toBeInTheDocument();
    expect(within(panel).getByText(/Extract every requirement/)).toBeInTheDocument();
    expect(screen.queryByRole("tablist", { name: "Study modes" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Do any requirements contradict each other?" })).toBeInTheDocument();
    expect(screen.getByText(/Requirement Expert/, { selector: ".expert-chip" })).toBeInTheDocument();
  });

  it("reverts and explains when the switch cannot be saved", async () => {
    renderProject([{ method: "PATCH", path: "/api/projects/1", status: 500, body: { detail: "Database is away" } }]);

    await userEvent.click(await screen.findByRole("radio", { name: "Enterprise Expert" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Database is away");
    expect(screen.getByRole("radio", { name: "Academic Expert" })).toBeChecked();
    expect(screen.getByRole("tablist", { name: "Study modes" })).toBeInTheDocument();
  });

  it("fills the composer with a suggested question", async () => {
    renderProject();

    await userEvent.click(await screen.findByRole("button", { name: "Which concepts should I revise first?" }));

    expect(screen.getByPlaceholderText("Ask your expert team...")).toHaveValue("Which concepts should I revise first?");
  });

  it("shows each project's expert on the dashboard", async () => {
    mockApi({
      projects: [
        makeProject({ id: 1, title: "Lectures" }),
        makeProject({ id: 2, title: "Specs", expert: "requirement" }),
        makeProject({ id: 3, title: "Manuals", expert: "enterprise" }),
      ],
    });
    render(<Workspace user={makeUser()} onLogout={() => undefined} />);

    await screen.findByText("Lectures");
    expect(screen.getByTitle("Requirement Expert")).toHaveTextContent("R");
    expect(screen.getByTitle("Enterprise Expert")).toHaveTextContent("E");
    expect(screen.getByText(/Requirement · Updated/)).toBeInTheDocument();
    expect(screen.getByText(/Academic · Updated/)).toBeInTheDocument();
  });
});
