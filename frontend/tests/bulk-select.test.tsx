import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Workspace } from "../src/main";
import { makeCollection, makeProject, mockApi } from "./helpers";

const user = { id: 1, username: "oscar", email: "oscar@example.com" };

function renderWorkspace(options: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi(options);
  render(<Workspace user={user} onLogout={() => undefined} />);
  return api;
}

const twoProjects = [makeProject({ id: 1, title: "Lecture notes" }), makeProject({ id: 2, title: "Assignment brief" })];

async function enterSelectMode() {
  await userEvent.click(screen.getByRole("button", { name: "Select" }));
}

afterEach(() => vi.unstubAllGlobals());

describe("bulk selection", () => {
  it("shows the bulk bar with nothing selected", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    expect(screen.getByRole("region", { name: "Bulk actions" })).toBeInTheDocument();
    expect(screen.getByText("0 selected")).toBeInTheDocument();
  });

  it("hides the per-card actions while selecting", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    expect(screen.getAllByRole("button", { name: "Delete" })).toHaveLength(2);
    await enterSelectMode();
    expect(screen.getAllByRole("button", { name: "Delete" })).toHaveLength(1);
    expect(screen.queryByRole("button", { name: "Collect" })).not.toBeInTheDocument();
  });

  it("selects a card instead of opening it", async () => {
    const api = renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("checkbox", { name: /Lecture notes/ }));
    expect(screen.getByText("1 selected")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: /Lecture notes/ })).toHaveAttribute("aria-checked", "true");
    expect(api.calls.some((call) => call.path.startsWith("/api/projects/"))).toBe(false);
  });

  it("toggles a card off when clicked twice", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    const card = () => screen.getByRole("checkbox", { name: /Lecture notes/ });
    await userEvent.click(card());
    await userEvent.click(card());
    expect(screen.getByText("0 selected")).toBeInTheDocument();
  });

  it("selects and clears everything on screen", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Clear selection" }));
    expect(screen.getByText("0 selected")).toBeInTheDocument();
  });

  it("only selects what the current search shows", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Open search" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search projects" }), "assign");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    expect(screen.getByText("1 selected")).toBeInTheDocument();
  });

  it("archives every selected project in one go", async () => {
    const api = renderWorkspace({
      projects: twoProjects,
      extra: [
        { method: "PATCH", path: "/api/projects/1", body: makeProject({ id: 1, title: "Lecture notes", is_archived: true }) },
        { method: "PATCH", path: "/api/projects/2", body: makeProject({ id: 2, title: "Assignment brief", is_archived: true }) },
      ],
    });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.click(screen.getByRole("button", { name: "Archive" }));

    await waitFor(() => {
      expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1", body: { is_archived: true, is_pinned: false } });
      expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/2", body: { is_archived: true, is_pinned: false } });
    });
    expect(screen.queryByRole("region", { name: "Bulk actions" })).not.toBeInTheDocument();
    expect(screen.queryByText("Lecture notes")).not.toBeInTheDocument();
  });

  it("restores from the Archive tab", async () => {
    const api = renderWorkspace({
      projects: [makeProject({ id: 3, title: "Old", is_archived: true })],
      extra: [{ method: "PATCH", path: "/api/projects/3", body: makeProject({ id: 3, title: "Old" }) }],
    });
    await userEvent.click(await screen.findByRole("tab", { name: /Archive/ }));
    await screen.findByText("Old");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.click(screen.getByRole("button", { name: "Restore" }));
    await waitFor(() => expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/3", body: { is_archived: false } }));
  });

  async function startBulkDelete() {
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    return screen.findByRole("alertdialog");
  }

  it("asks in an in-app dialog and then removes each project", async () => {
    const api = renderWorkspace({
      projects: twoProjects,
      collections: [makeCollection({ id: 7, title: "Week 1", project_ids: [1, 2] })],
      extra: [
        { method: "DELETE", path: "/api/projects/1", body: null, status: 204 },
        { method: "DELETE", path: "/api/projects/2", body: null, status: 204 },
      ],
    });
    await screen.findByText("Lecture notes");
    const dialog = await startBulkDelete();
    expect(within(dialog).getByText("Delete 2 projects?")).toBeInTheDocument();
    expect(within(dialog).getByText("This cannot be undone.")).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
    await waitFor(() => {
      expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/1", body: undefined });
      expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/2", body: undefined });
    });
    await waitFor(() => expect(screen.queryByText("Lecture notes")).not.toBeInTheDocument());
  });

  it("keeps everything when the dialog is cancelled", async () => {
    const api = renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    const dialog = await startBulkDelete();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(false);
    expect(screen.getByText("Lecture notes")).toBeInTheDocument();
  });

  it("cancels the dialog with Escape", async () => {
    const api = renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await startBulkDelete();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(false);
  });

  it("uses the singular wording for one project", async () => {
    renderWorkspace({ projects: [twoProjects[0]] });
    await screen.findByText("Lecture notes");
    const dialog = await startBulkDelete();
    expect(within(dialog).getByText("Delete 1 project?")).toBeInTheDocument();
  });

  it("reports how many projects could not be archived", async () => {
    renderWorkspace({
      projects: twoProjects,
      extra: [
        { method: "PATCH", path: "/api/projects/1", body: makeProject({ id: 1, is_archived: true }) },
        { method: "PATCH", path: "/api/projects/2", body: { detail: "Project not found" }, status: 404 },
      ],
    });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    await userEvent.click(screen.getByRole("button", { name: "Archive" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("1 project could not be archived.");
  });

  it("clears the selection when the tab changes", async () => {
    renderWorkspace({ projects: [...twoProjects, makeProject({ id: 3, title: "Old", is_archived: true })] });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Select all" }));
    expect(screen.getByText("2 selected")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Archive/ }));
    expect(screen.getByText("0 selected")).toBeInTheDocument();
  });

  it("leaves select mode when Cancel is pressed", async () => {
    renderWorkspace({ projects: twoProjects });
    await screen.findByText("Lecture notes");
    await enterSelectMode();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("region", { name: "Bulk actions" })).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Delete" })).toHaveLength(2);
  });
});
