import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { Login, RippleButton } from "../src/main";
import { makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

describe("RippleButton", () => {
  it("still forwards the click to onClick", async () => {
    const onClick = vi.fn();
    render(<RippleButton className="create-button" onClick={onClick}>Create new</RippleButton>);
    await userEvent.click(screen.getByRole("button", { name: "Create new" }));
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("adds a ripple element positioned at the pointer", async () => {
    render(<RippleButton className="create-button">Create new</RippleButton>);
    const button = screen.getByRole("button", { name: "Create new" });
    await userEvent.click(button);
    const ripple = button.querySelector(".ripple") as HTMLElement | null;
    expect(ripple).not.toBeNull();
    expect(ripple).toHaveAttribute("aria-hidden", "true");
  });

  it("keeps the class name and children it was given", () => {
    render(<RippleButton className="create-button" aria-label="Add">Create new</RippleButton>);
    const button = screen.getByRole("button", { name: "Add" });
    expect(button).toHaveClass("create-button");
    expect(button).toHaveTextContent("Create new");
  });
});

describe("Login form", () => {
  function renderLogin(mode: "login" | "register" = "login") {
    const onLogin = vi.fn();
    const onModeChange = vi.fn();
    render(<Login initialMode={mode} onModeChange={onModeChange} onLogin={onLogin} />);
    return { onLogin, onModeChange };
  }

  it("shows the sign-in fields by default", () => {
    mockApi();
    renderLogin();
    expect(screen.getByLabelText("Email address")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
  });

  it("only asks for an email and a password in register mode", () => {
    mockApi();
    renderLogin("register");
    expect(screen.getByLabelText("Email address")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.queryByLabelText("Username")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Nickname")).not.toBeInTheDocument();
  });

  it("switches modes and reports the change upwards", async () => {
    mockApi();
    const { onModeChange } = renderLogin();
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(onModeChange).toHaveBeenCalledWith("register");
    expect(screen.getByRole("button", { name: /Create account/ })).toBeInTheDocument();
  });

  it("registers without sending a username", async () => {
    const api = mockApi({ extra: [{ method: "POST", path: "/api/auth/register", body: { message: "Registration successful." }, status: 201 }] });
    renderLogin("register");
    await userEvent.type(screen.getByLabelText("Email address"), "new@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Test123456!");
    await userEvent.click(screen.getByRole("button", { name: /Create account/ }));
    await waitFor(() => expect(api.calls.at(-1)).toEqual({
      method: "POST",
      path: "/api/auth/register",
      body: { email: "new@example.com", password: "Test123456!" },
    }));
  });

  it("posts the credentials and hands the user back on success", async () => {
    const api = mockApi({
      extra: [{ method: "POST", path: "/api/auth/login", body: makeUser() }],
    });
    const { onLogin } = renderLogin();
    await userEvent.type(screen.getByLabelText("Email address"), "oscar@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Test123456!");
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));

    await waitFor(() => expect(onLogin).toHaveBeenCalledWith(makeUser()));
    expect(api.calls).toContainEqual({
      method: "POST",
      path: "/api/auth/login",
      body: { email: "oscar@example.com", password: "Test123456!", remember: false },
    });
  });

  it("shows the server error message when sign-in fails", async () => {
    mockApi({
      extra: [{ method: "POST", path: "/api/auth/login", body: { detail: "Invalid email or password" }, status: 401 }],
    });
    renderLogin();
    await userEvent.type(screen.getByLabelText("Email address"), "oscar@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Test123456!");
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
  });

  it("sends the remember flag when the box is ticked", async () => {
    const api = mockApi({
      extra: [{ method: "POST", path: "/api/auth/login", body: makeUser() }],
    });
    renderLogin();
    await userEvent.type(screen.getByLabelText("Email address"), "oscar@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Test123456!");
    await userEvent.click(screen.getByLabelText("Keep me signed in"));
    await userEvent.click(screen.getByRole("button", { name: /Sign in/ }));
    await waitFor(() => expect(api.calls.at(-1)?.body).toMatchObject({ remember: true }));
  });
});
