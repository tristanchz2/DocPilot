import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Onboarding, Workspace } from "../src/main";
import { makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

describe("nickname onboarding", () => {
  it("asks for a nickname and reports the saved user upwards", async () => {
    const saved = makeUser({ username: "Oscar" });
    const api = mockApi({ extra: [{ method: "PATCH", path: "/api/auth/me", body: saved }] });
    const onDone = vi.fn();
    render(<Onboarding onDone={onDone} />);

    expect(screen.getByRole("heading", { name: "What should we call you?" })).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Nickname"), "Oscar");
    await userEvent.click(screen.getByRole("button", { name: /Continue/ }));

    await waitFor(() => expect(onDone).toHaveBeenCalledWith(saved));
    expect(api.calls.at(-1)).toEqual({ method: "PATCH", path: "/api/auth/me", body: { username: "Oscar" } });
  });

  it("keeps Continue disabled until something is typed", async () => {
    mockApi();
    render(<Onboarding onDone={() => undefined} />);
    expect(screen.getByRole("button", { name: /Continue/ })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Nickname"), "Oscar");
    expect(screen.getByRole("button", { name: /Continue/ })).toBeEnabled();
  });

  it("surfaces a server error instead of continuing", async () => {
    mockApi({ extra: [{ method: "PATCH", path: "/api/auth/me", body: { detail: "Nickname cannot be blank" }, status: 422 }] });
    const onDone = vi.fn();
    render(<Onboarding onDone={onDone} />);
    await userEvent.type(screen.getByLabelText("Nickname"), "Oscar");
    await userEvent.click(screen.getByRole("button", { name: /Continue/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nickname cannot be blank");
    expect(onDone).not.toHaveBeenCalled();
  });
});

describe("profile dialog", () => {
  function renderWorkspace(user = makeUser()) {
    const api = mockApi();
    const onUserUpdated = vi.fn();
    render(<Workspace user={user} onLogout={() => undefined} onUserUpdated={onUserUpdated} />);
    return { api, onUserUpdated };
  }

  async function openProfile() {
    await userEvent.click(screen.getByRole("button", { name: "Open your profile" }));
    return screen.findByRole("dialog");
  }

  it("opens from the avatar and shows the basics", async () => {
    renderWorkspace(makeUser({ username: "Oscar", phone: "0400000000", birthday: "2001-05-14" }));
    const dialog = await openProfile();
    expect(within(dialog).getByText("oscar@example.com")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Nickname")).toHaveValue("Oscar");
    expect(within(dialog).getByLabelText(/Phone/)).toHaveValue("0400000000");
    expect(within(dialog).getByLabelText(/Birthday/)).toHaveValue("2001-05-14");
  });

  it("marks phone and birthday as optional", async () => {
    renderWorkspace();
    const dialog = await openProfile();
    expect(within(dialog).getByLabelText(/Phone/).closest("form")).toHaveTextContent("Phone optional");
    expect(within(dialog).getByLabelText(/Birthday/).closest("form")).toHaveTextContent("Birthday optional");
  });

  it("saves the edited fields and reports them upwards", async () => {
    const { api, onUserUpdated } = renderWorkspace();
    const saved = makeUser({ username: "Oz", phone: "0400111222", birthday: "1999-12-31" });
    api.fetchMock.mockImplementation(async (input: string, options?: RequestInit) => {
      const path = String(input).replace("http://localhost:8000", "");
      api.calls.push({ method: options?.method ?? "GET", path, body: options?.body ? JSON.parse(String(options.body)) : undefined });
      if (options?.method === "PATCH") return { ok: true, status: 200, json: async () => saved } as Response;
      return { ok: true, status: 200, json: async () => [] } as Response;
    });

    const dialog = await openProfile();
    await userEvent.clear(within(dialog).getByLabelText("Nickname"));
    await userEvent.type(within(dialog).getByLabelText("Nickname"), "Oz");
    await userEvent.type(within(dialog).getByLabelText(/Phone/), "0400111222");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(onUserUpdated).toHaveBeenCalledWith(saved));
    expect(api.calls.at(-1)).toEqual({
      method: "PATCH",
      path: "/api/auth/me",
      body: { username: "Oz", phone: "0400111222", birthday: null },
    });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("closes on Cancel without saving", async () => {
    const { api, onUserUpdated } = renderWorkspace();
    const dialog = await openProfile();
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.method === "PATCH")).toBe(false);
    expect(onUserUpdated).not.toHaveBeenCalled();
  });

  it("closes on Escape", async () => {
    renderWorkspace();
    await openProfile();
    await userEvent.keyboard("{Escape}");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("will not save an empty nickname", async () => {
    renderWorkspace();
    const dialog = await openProfile();
    await userEvent.clear(within(dialog).getByLabelText("Nickname"));
    expect(within(dialog).getByRole("button", { name: "Save changes" })).toBeDisabled();
  });
});
