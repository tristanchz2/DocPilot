import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Workspace } from "../src/main";
import { navigate, parseRoute, urls } from "../src/router";
import { makeProject, makeUser, mockApi } from "./helpers";

const user = makeUser();

beforeEach(() => {
  window.history.replaceState({}, "", "/");
});

afterEach(() => {
  window.history.replaceState({}, "", "/");
  vi.unstubAllGlobals();
});

describe("Web Endpoint Route Parser", () => {
  it("parses landing and dashboard paths", () => {
    expect(parseRoute("/", "")).toEqual({ type: "dashboard" });
    expect(parseRoute("/dashboard", "")).toEqual({ type: "dashboard" });
  });

  it("parses authentication endpoints", () => {
    expect(parseRoute("/login", "")).toEqual({ type: "auth", mode: "login" });
    expect(parseRoute("/register", "")).toEqual({ type: "auth", mode: "register" });
    expect(parseRoute("/reset", "")).toEqual({ type: "auth", mode: "reset" });
    // Legacy query param support
    expect(parseRoute("/", "?view=login")).toEqual({ type: "auth", mode: "login" });
  });

  it("parses project knowledge base endpoints", () => {
    expect(parseRoute("/projects/12", "")).toEqual({ type: "project", projectId: 12, view: "chat" });
    expect(parseRoute("/projects/12/chat", "")).toEqual({ type: "project", projectId: 12, view: "chat" });
    expect(parseRoute("/projects/12/files", "")).toEqual({ type: "project", projectId: 12, view: "files" });
    expect(parseRoute("/projects/12/map", "")).toEqual({ type: "project", projectId: 12, view: "map" });
    expect(parseRoute("/projects/12/frs", "")).toEqual({ type: "project", projectId: 12, view: "frs" });
  });

  it("generates correct endpoint URLs", () => {
    expect(urls.landing()).toBe("/");
    expect(urls.dashboard()).toBe("/");
    expect(urls.login()).toBe("/login");
    expect(urls.register()).toBe("/register");
    expect(urls.reset()).toBe("/reset");
    expect(urls.project(7, "chat")).toBe("/projects/7/chat");
    expect(urls.project(7, "files")).toBe("/projects/7/files");
    expect(urls.project(7, "map")).toBe("/projects/7/map");
    expect(urls.project(7, "frs")).toBe("/projects/7/frs");
  });
});

describe("Web Endpoint Navigation Integration in Workspace", () => {
  it("navigates to /projects/:id/chat when clicking on a knowledge base card", async () => {
    mockApi({
      projects: [makeProject({ id: 99, title: "Quantum Physics" })],
      extra: [{ method: "GET", path: "/api/projects/99", body: makeProject({ id: 99, title: "Quantum Physics" }) }],
    });

    render(<Workspace user={user} onLogout={() => undefined} />);
    const cardTitle = await screen.findByText("Quantum Physics");
    await userEvent.click(cardTitle);

    await waitFor(() => {
      expect(window.location.pathname).toBe("/projects/99/chat");
    });
  });

  it("updates URL between /chat and /files when switching views in ProjectPage", async () => {
    mockApi({
      projects: [makeProject({ id: 99, title: "Quantum Physics" })],
      extra: [{ method: "GET", path: "/api/projects/99", body: makeProject({ id: 99, title: "Quantum Physics" }) }],
    });

    render(<Workspace user={user} onLogout={() => undefined} />);
    const cardTitle = await screen.findByText("Quantum Physics");
    await userEvent.click(cardTitle);

    await screen.findByRole("tab", { name: "File System" });
    // Switch to file system
    await userEvent.click(screen.getByRole("tab", { name: "File System" }));
    await waitFor(() => {
      expect(window.location.pathname).toBe("/projects/99/files");
    });

    // Switch back to LLM
    await userEvent.click(screen.getByRole("tab", { name: "LLM" }));
    await waitFor(() => {
      expect(window.location.pathname).toBe("/projects/99/chat");
    });
  });

  it("navigates back to / when clicking the Back button", async () => {
    mockApi({
      projects: [makeProject({ id: 99, title: "Quantum Physics" })],
      extra: [{ method: "GET", path: "/api/projects/99", body: makeProject({ id: 99, title: "Quantum Physics" }) }],
    });

    render(<Workspace user={user} onLogout={() => undefined} />);
    const cardTitle = await screen.findByText("Quantum Physics");
    await userEvent.click(cardTitle);

    const backButton = await screen.findByRole("button", { name: "Back to projects" });
    await userEvent.click(backButton);

    await waitFor(() => {
      expect(window.location.pathname).toBe("/");
    });
  });

  it("loads project directly when route pathname starts at /projects/:id", async () => {
    window.history.replaceState({}, "", "/projects/88/files");
    mockApi({
      projects: [],
      extra: [{ method: "GET", path: "/api/projects/88", body: makeProject({ id: 88, title: "Direct Deep Link Project" }) }],
    });

    render(<Workspace user={user} onLogout={() => undefined} />);

    // Should load the project and show File System directly
    expect(await screen.findByDisplayValue("Direct Deep Link Project")).toBeInTheDocument();
    const fsTab = screen.getByRole("tab", { name: "File System" });
    expect(fsTab).toHaveAttribute("aria-selected", "true");
  });
});
