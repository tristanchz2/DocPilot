import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Workspace } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

const user = makeUser();

function renderWorkspace(options: Parameters<typeof mockApi>[0] = {}) {
  const api = mockApi(options);
  render(<Workspace user={user} onLogout={() => undefined} />);
  return api;
}

function cardTitles() {
  return screen.getAllByRole("heading", { level: 3 }).map((heading) => heading.textContent);
}

afterEach(() => vi.unstubAllGlobals());

describe("dashboard project list", () => {
  it("lists the projects returned by the api", async () => {
    renderWorkspace({ projects: [makeProject({ id: 1, title: "Lecture notes" }), makeProject({ id: 2, title: "Assignment brief" })] });
    expect(await screen.findByText("Lecture notes")).toBeInTheDocument();
    expect(screen.getByText("Assignment brief")).toBeInTheDocument();
  });
});

describe("deleting a project", () => {
  const projects = [makeProject({ id: 1, title: "Lecture notes" })];

  async function openDeleteDialog() {
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    return screen.findByRole("alertdialog");
  }

  it("asks in an in-app dialog and then removes the project", async () => {
    const api = renderWorkspace({
      projects,
      extra: [{ method: "DELETE", path: "/api/projects/1", body: null, status: 204 }],
    });
    const dialog = await openDeleteDialog();
    expect(within(dialog).getByText("Delete “Lecture notes”?")).toBeInTheDocument();
    expect(within(dialog).getByText("This cannot be undone.")).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Delete" }));

    await waitFor(() => expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/1", body: undefined }));
    await waitFor(() => expect(screen.queryByText("Lecture notes")).not.toBeInTheDocument());
  });

  it("keeps the project when the dialog is cancelled", async () => {
    const api = renderWorkspace({ projects });
    const dialog = await openDeleteDialog();

    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));

    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(false);
    expect(screen.getByText("Lecture notes")).toBeInTheDocument();
  });

  it("cancels the dialog with Escape", async () => {
    const api = renderWorkspace({ projects });
    await openDeleteDialog();

    await userEvent.keyboard("{Escape}");

    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(api.calls.some((call) => call.method === "DELETE")).toBe(false);
  });
});

describe("dashboard search", () => {
  it("filters projects by title", async () => {
    renderWorkspace({ projects: [makeProject({ id: 1, title: "Lecture notes" }), makeProject({ id: 2, title: "Assignment brief" })] });
    await screen.findByText("Lecture notes");

    await userEvent.click(screen.getByRole("button", { name: "Open search" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search projects" }), "assign");

    expect(screen.queryByText("Lecture notes")).not.toBeInTheDocument();
    expect(screen.getByText("Assignment brief")).toBeInTheDocument();
  });

  it("reports when nothing matches", async () => {
    renderWorkspace({ projects: [makeProject({ id: 1, title: "Lecture notes" })] });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Open search" }));
    await userEvent.type(screen.getByRole("textbox", { name: "Search projects" }), "zzz");
    expect(screen.getByText(/No projects match/)).toBeInTheDocument();
  });

  it("clears the query and collapses when Escape is pressed", async () => {
    renderWorkspace({ projects: [makeProject({ id: 1, title: "Lecture notes" })] });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Open search" }));
    const input = screen.getByRole("textbox", { name: "Search projects" });
    await userEvent.type(input, "zzz{Escape}");
    expect(input).toHaveValue("");
    expect(screen.getByText("Lecture notes")).toBeInTheDocument();
  });
});

describe("dashboard sorting", () => {
  const projects = [
    makeProject({ id: 1, title: "Alpha", updated_at: "2026-03-01T00:00:00Z" }),
    makeProject({ id: 2, title: "Zulu", updated_at: "2026-01-01T00:00:00Z" }),
  ];

  it("defaults to most recent", async () => {
    renderWorkspace({ projects });
    await screen.findByText("Alpha");
    expect(cardTitles()).toEqual(["Alpha", "Zulu"]);
  });

  it("reorders when another option is chosen", async () => {
    renderWorkspace({ projects });
    await screen.findByText("Alpha");
    await userEvent.click(screen.getByRole("button", { name: /Most recent/ }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: "Least recent" }));
    expect(cardTitles()).toEqual(["Zulu", "Alpha"]);
  });

  it("closes the menu and shows the chosen label", async () => {
    renderWorkspace({ projects });
    await screen.findByText("Alpha");
    await userEvent.click(screen.getByRole("button", { name: /Most recent/ }));
    await userEvent.click(screen.getByRole("menuitemradio", { name: /Title Z/ }));
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Title Z/ })).toBeInTheDocument();
  });
});
