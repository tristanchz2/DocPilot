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

  it("keeps archived projects out of the All tab and shows them under Archive", async () => {
    renderWorkspace({ projects: [makeProject({ id: 1, title: "Active" }), makeProject({ id: 2, title: "Old", is_archived: true })] });
    expect(await screen.findByText("Active")).toBeInTheDocument();
    expect(screen.queryByText("Old")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("tab", { name: /Archive/ }));
    expect(await screen.findByText("Old")).toBeInTheDocument();
    expect(screen.queryByText("Active")).not.toBeInTheDocument();
  });

  it("offers Restore instead of Pin for an archived project", async () => {
    renderWorkspace({ projects: [makeProject({ id: 2, title: "Old", is_archived: true })] });
    await userEvent.click(await screen.findByRole("tab", { name: /Archive/ }));
    await screen.findByText("Old");
    expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Pin" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Collect" })).not.toBeInTheDocument();
  });

  it("archives a project and clears its pin in one request", async () => {
    const api = renderWorkspace({
      projects: [makeProject({ id: 1, title: "Lecture notes", is_pinned: true })],
      extra: [{ method: "PATCH", path: "/api/projects/1", body: makeProject({ id: 1, title: "Lecture notes", is_archived: true }) }],
    });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Archive" }));
    await waitFor(() =>
      expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1", body: { is_archived: true, is_pinned: false } }),
    );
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

describe("collections", () => {
  it("counts only the projects that are not archived", async () => {
    renderWorkspace({
      projects: [makeProject({ id: 1, title: "Active" }), makeProject({ id: 2, title: "Old", is_archived: true })],
      collections: [makeCollection({ id: 7, title: "Week 1", project_ids: [1, 2] })],
    });
    await screen.findByText("Active");
    await userEvent.click(screen.getByRole("tab", { name: /Collections/ }));
    expect(await screen.findByText("Week 1")).toBeInTheDocument();
    expect(screen.getByText("1 project")).toBeInTheDocument();
  });

  it("opens a collection and shows only its members", async () => {
    renderWorkspace({
      projects: [makeProject({ id: 1, title: "Inside" }), makeProject({ id: 2, title: "Outside" })],
      collections: [makeCollection({ id: 7, title: "Week 1", project_ids: [1] })],
    });
    await screen.findByText("Inside");
    await userEvent.click(screen.getByRole("tab", { name: /Collections/ }));
    const card = await screen.findByRole("heading", { name: "Week 1" });
    await userEvent.click(card.closest("button")!);
    expect(await screen.findByText("Inside")).toBeInTheDocument();
    expect(screen.queryByText("Outside")).not.toBeInTheDocument();
  });

  it("renames a collection through the in-app prompt", async () => {
    const api = renderWorkspace({
      collections: [makeCollection({ id: 7, title: "Week 1" })],
      extra: [{ method: "PATCH", path: "/api/collections/7", body: makeCollection({ id: 7, title: "Week one" }) }],
    });
    await userEvent.click(await screen.findByRole("tab", { name: /Collections/ }));
    const card = await screen.findByRole("heading", { name: "Week 1" });
    await userEvent.click(card.closest("button")!);
    await userEvent.click(await screen.findByRole("button", { name: "Rename" }));

    const dialog = await screen.findByRole("alertdialog");
    const field = within(dialog).getByLabelText("Collection name");
    expect(field).toHaveValue("Week 1");
    await userEvent.clear(field);
    await userEvent.type(field, "Week one");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/collections/7", body: { title: "Week one" } }));
  });

  it("does not rename when the prompt is cancelled", async () => {
    const api = renderWorkspace({ collections: [makeCollection({ id: 7, title: "Week 1" })] });
    await userEvent.click(await screen.findByRole("tab", { name: /Collections/ }));
    const card = await screen.findByRole("heading", { name: "Week 1" });
    await userEvent.click(card.closest("button")!);
    await userEvent.click(await screen.findByRole("button", { name: "Rename" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Cancel" }));
    expect(api.calls.some((call) => call.method === "PATCH")).toBe(false);
  });

  it("adds a project to a collection from the collect dialog", async () => {
    const api = renderWorkspace({
      projects: [makeProject({ id: 1, title: "Lecture notes" })],
      collections: [makeCollection({ id: 7, title: "Week 1" })],
      extra: [{ method: "POST", path: "/api/collections/7/projects", body: makeCollection({ id: 7, title: "Week 1", project_ids: [1] }) }],
    });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Collect" }));
    await userEvent.click(await screen.findByRole("button", { name: /Week 1/ }));
    await waitFor(() =>
      expect(api.calls).toContainEqual({ method: "POST", path: "/api/collections/7/projects", body: { project_id: 1 } }),
    );
  });

  it("removes a project that is already in the collection", async () => {
    const api = renderWorkspace({
      projects: [makeProject({ id: 1, title: "Lecture notes" })],
      collections: [makeCollection({ id: 7, title: "Week 1", project_ids: [1] })],
      extra: [{ method: "DELETE", path: "/api/collections/7/projects/1", body: makeCollection({ id: 7, title: "Week 1" }) }],
    });
    await screen.findByText("Lecture notes");
    await userEvent.click(screen.getByRole("button", { name: "Collect" }));
    await userEvent.click(await screen.findByRole("button", { name: /Week 1/ }));
    await waitFor(() =>
      expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/collections/7/projects/1", body: undefined }),
    );
  });
});
