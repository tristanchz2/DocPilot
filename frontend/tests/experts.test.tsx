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

    expect(await screen.findByText(/Academic Mode/, { selector: ".expert-chip" })).toBeInTheDocument();
    expect(screen.getByText("0 sources · Academic Mode")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Which concepts should I revise first?" })).toBeInTheDocument();
    expect(screen.getByRole("tablist", { name: "Study modes" })).toBeInTheDocument();
  });

  it("renders requirement mode with the requirements panel and no study tabs", async () => {
    const onProjectUpdated = vi.fn();
    mockApi({
      extra: [
        { method: "GET", path: "/api/projects/2/documents", body: [] },
        { method: "GET", path: "/api/projects/2/requirements", body: { requirements: [], documents: [] } },
        { method: "GET", path: "/api/projects/2/requirements/links", body: { links: [], pending: 0, running: false, error: "" } },
      ],
    });
    render(
      <ProjectPage
        user={makeUser()}
        project={makeProject({ id: 2, title: "Specs", expert: "requirement" })}
        onBack={() => undefined}
        onProjectUpdated={onProjectUpdated}
      />
    );

    const panel = await screen.findByRole("region", { name: "Requirements" });
    expect(within(panel).getByText("Start with the base requirement set")).toBeInTheDocument();
    expect(screen.queryByRole("tablist", { name: "Study modes" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Do any requirements contradict each other?" })).toBeInTheDocument();
    expect(screen.getByText(/Requirement Mode/, { selector: ".expert-chip" })).toBeInTheDocument();
  });

  it("renders basic mode without any specialized right panel", async () => {
    const onProjectUpdated = vi.fn();
    mockApi({
      extra: [
        { method: "GET", path: "/api/projects/3/documents", body: [] },
      ],
    });
    render(
      <ProjectPage
        user={makeUser()}
        project={makeProject({ id: 3, title: "General Notes", expert: "basic" })}
        onBack={() => undefined}
        onProjectUpdated={onProjectUpdated}
      />
    );

    expect(await screen.findByText(/Basic Mode/, { selector: ".expert-chip" })).toBeInTheDocument();
    expect(screen.queryByRole("tablist", { name: "Study modes" })).not.toBeInTheDocument();
    expect(screen.queryByText("In development")).not.toBeInTheDocument();
  });

  it("fills the composer with a suggested question", async () => {
    renderProject();

    await userEvent.click(await screen.findByRole("button", { name: "Which concepts should I revise first?" }));

    expect(screen.getByPlaceholderText("Ask your expert team...")).toHaveValue("Which concepts should I revise first?");
  });

  it("shows each project's mode on the dashboard", async () => {
    mockApi({
      projects: [
        makeProject({ id: 1, title: "Lectures", expert: "academic" }),
        makeProject({ id: 2, title: "Specs", expert: "requirement" }),
        makeProject({ id: 3, title: "Notes", expert: "basic" }),
      ],
    });
    render(<Workspace user={makeUser()} onLogout={() => undefined} />);

    await screen.findByText("Lectures");
    expect(screen.getByTitle("Academic")).toHaveTextContent("A");
    expect(screen.getByTitle("Requirement")).toHaveTextContent("R");
    expect(screen.getByTitle("Basic")).toHaveTextContent("B");
    expect(screen.getByText(/Academic · Updated/)).toBeInTheDocument();
    expect(screen.getByText(/Requirement · Updated/)).toBeInTheDocument();
    expect(screen.getByText(/Basic · Updated/)).toBeInTheDocument();
  });

  it("opens create dialog with mode selection including basic tagline", async () => {
    const api = mockApi({
      projects: [],
      extra: [
        { method: "POST", path: "/api/projects", body: makeProject({ id: 10, title: "New Doc", expert: "academic" }) },
        { method: "GET", path: "/api/projects/10/documents", body: [] },
        { method: "GET", path: "/api/projects/10/study/items", body: [] },
        { method: "GET", path: "/api/projects/10/study/progress", body: [] },
      ],
    });
    render(<Workspace user={makeUser()} onLogout={() => undefined} />);

    await userEvent.click(screen.getByRole("button", { name: "+ Create new" }));
    expect(screen.getByRole("dialog", { name: "Create Knowledge Base" })).toBeInTheDocument();
    expect(screen.getByText("Standard knowledge base without specialized modes.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("radio", { name: /Academic/ }));
    await userEvent.type(screen.getByLabelText("Name"), "Bio 101");
    await userEvent.click(screen.getByRole("button", { name: "Create Knowledge Base" }));

    await waitFor(() => {
      expect(api.calls).toContainEqual({
        method: "POST",
        path: "/api/projects",
        body: { title: "Bio 101", expert: "academic" },
      });
    });
  });
});
