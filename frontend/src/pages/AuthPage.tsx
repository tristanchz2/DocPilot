import React from "react";
import type { AuthMode, User } from "../types";
import { API_URL, apiError } from "../api/client";
import { Brand } from "../components/common/Brand";
import { FieldIcon } from "../components/common/Icons";
import { AgentCard } from "../components/common/AgentCard";

export function Login({
  initialMode,
  onModeChange,
  onLogin,
}: {
  initialMode: AuthMode;
  onModeChange: (mode: AuthMode) => void;
  onLogin: (user: User) => void;
}) {
  const [mode, setMode] = React.useState<AuthMode>(
    initialMode === "reset" ? "reset" : initialMode === "register" ? "register" : "login"
  );
  const [emailValue, setEmailValue] = React.useState("");
  const [showPassword, setShowPassword] = React.useState(false);
  const [error, setError] = React.useState("");
  const [success, setSuccess] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);

  React.useEffect(() => {
    setMode(initialMode === "reset" ? "reset" : initialMode === "register" ? "register" : "login");
  }, [initialMode]);

  function changeMode(nextMode: AuthMode) {
    setError("");
    setSuccess(false);
    setMode(nextMode);
    onModeChange(nextMode);
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSuccess(false);
    setSubmitting(true);
    const values = new FormData(event.currentTarget);
    const submittedEmail = String(values.get("email") || "");
    setEmailValue(submittedEmail);

    if (mode === "reset" && values.get("password") !== values.get("confirm")) {
      setError("Passwords do not match.");
      setSubmitting(false);
      return;
    }
    try {
      const endpoint = mode === "login" ? "login" : mode === "register" ? "register" : "reset-password";
      const body =
        mode === "login"
          ? { email: submittedEmail, password: values.get("password"), remember: values.get("remember") === "on" }
          : { email: submittedEmail, password: values.get("password") };
      const response = await fetch(`${API_URL}/api/auth/${endpoint}`, {
        method: "POST",
        credentials: "include",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(apiError(payload, "Unable to complete the request. Please try again."));
      }
      const payload = await response.json();
      if (mode === "login") {
        onLogin(payload as User);
      } else if (mode === "register") {
        changeMode("login");
        setError("Account created successfully. You can now sign in.");
        setSuccess(true);
      } else if (mode === "reset") {
        changeMode("login");
        setError(payload.message || "Password updated. You can now sign in.");
        setSuccess(true);
      }
    } catch (reason) {
      setSuccess(false);
      setError(reason instanceof Error ? reason.message : "Unable to connect to the server.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="login-page">
      <section className="story-panel" aria-label="Product introduction">
        <Brand />
        <div className="story-content">
          <div className="agent-kicker">
            <span className="pulse" />
            AGENT NETWORK ONLINE
          </div>
          <p className="eyebrow">AI AGENTS FOR</p>
          <h1>Intelligence shaped around your work.</h1>
          <p className="story-copy">
            Purpose-built agents bring the right context, reasoning, and expertise to every challenge.
          </p>
          <div className="agent-list" aria-label="AI agent solutions">
            <AgentCard
              index="01"
              title="Academic"
              description="Research, evidence synthesis, and learning support."
              symbol="A"
            />
            <AgentCard
              index="02"
              title="Requirement"
              description="From complex briefs to clear, traceable specifications."
              symbol="R"
            />
            <AgentCard
              index="03"
              title="Enterprise"
              description="Secure knowledge workflows that scale with your team."
              symbol="E"
            />
          </div>
        </div>
        <div className="orb orb-one" />
        <div className="orb orb-two" />
      </section>
      <section className="form-panel">
        <div className="mobile-brand">
          <Brand />
        </div>
        <div className="form-wrap">
          {mode === "register" ? (
            <header className="register-header">
              <h2>Create your account</h2>
            </header>
          ) : (
            <header>
              <p className="welcome">{mode === "login" ? "WELCOME BACK" : "ACCOUNT RECOVERY"}</p>
              <h2>{mode === "login" ? "Sign in to your workspace" : "Reset your password"}</h2>
              <p className="form-intro">
                {mode === "login"
                  ? "Use your email and password to continue."
                  : "Enter your registered email and choose a strong new password."}
              </p>
            </header>
          )}
          <form onSubmit={handleSubmit}>
            <label htmlFor="email">Email address</label>
            <div className="input-wrap">
              <FieldIcon type="mail" />
              <input
                id="email"
                name="email"
                type="email"
                autoComplete="email"
                placeholder="name@example.com"
                defaultValue={emailValue}
                required
              />
            </div>
            <div className="password-heading">
              <label htmlFor="password">{mode === "reset" ? "New password" : "Password"}</label>
            </div>
            <div className="input-wrap">
              <FieldIcon type="lock" />
              <input
                id="password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                placeholder="8+ characters, upper/lowercase and number"
                minLength={8}
                pattern={mode !== "login" ? "(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{8,}" : undefined}
                title="Use at least 8 characters with uppercase, lowercase, and a number"
                required
              />
              <button
                className="visibility-button"
                type="button"
                onClick={() => setShowPassword((value) => !value)}
              >
                {showPassword ? "Hide" : "Show"}
              </button>
            </div>
            {mode === "login" && (
              <div className="forgot-row">
                <button className="text-button" type="button" onClick={() => changeMode("reset")}>
                  Forgot password?
                </button>
              </div>
            )}
            {mode === "reset" && (
              <>
                <label className="field-label" htmlFor="confirm">
                  Confirm new password
                </label>
                <div className="input-wrap">
                  <FieldIcon type="lock" />
                  <input
                    id="confirm"
                    name="confirm"
                    type="password"
                    autoComplete="new-password"
                    minLength={8}
                    placeholder="Enter the new password again"
                    required
                  />
                </div>
              </>
            )}
            {mode === "login" && (
              <label className="remember-row">
                <input type="checkbox" name="remember" />
                <span>Keep me signed in</span>
              </label>
            )}
            {mode !== "login" && <div className="form-spacer" />}
            <button className="submit-button" type="submit" disabled={submitting}>
              {submitting
                ? "Please wait..."
                : mode === "login"
                ? "Sign in"
                : mode === "register"
                ? "Create account"
                : "Reset password"}
              <span aria-hidden="true">{submitting ? "" : "\u2192"}</span>
            </button>
            {error && (
              <p
                className={`form-message ${success ? "" : "error-message"}`}
                role={success ? "status" : "alert"}
              >
                {error}
              </p>
            )}
          </form>
          <p className="auth-switch">
            {mode === "login" ? "New to ExpertAgent?" : "Already have an account?"}{" "}
            <button
              className="text-button"
              type="button"
              onClick={() => changeMode(mode === "login" ? "register" : "login")}
            >
              {mode === "login" ? "Create account" : "Sign in"}
            </button>
          </p>
        </div>
        <footer>
          <span>{"\u00a9"} 2026 Knowledge Hub</span>
          <a href="#privacy">Privacy</a>
          <a href="#support">Support</a>
        </footer>
      </section>
    </main>
  );
}

export const AuthPage = Login;
