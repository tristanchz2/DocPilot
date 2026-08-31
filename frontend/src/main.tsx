import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";

type User = { id: number; username: string; email: string };
type AuthMode = "login" | "register" | "verify" | "forgot" | "reset";
const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

function authModeFromUrl(): AuthMode | null {
  const view = new URLSearchParams(window.location.search).get("view");
  return view === "login" || view === "register" || view === "verify" || view === "forgot" || view === "reset" ? view : null;
}

function App() {
  const [user, setUser] = React.useState<User | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [authMode, setAuthMode] = React.useState<AuthMode | null>(authModeFromUrl);

  React.useEffect(() => {
    const handleHistoryChange = () => setAuthMode(authModeFromUrl());
    window.addEventListener("popstate", handleHistoryChange);
    return () => window.removeEventListener("popstate", handleHistoryChange);
  }, []);

  React.useEffect(() => {
    fetch(`${API_URL}/api/auth/me`, { credentials: "include" })
      .then((response) => response.ok ? response.json() as Promise<User> : null)
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  async function logout() {
    await fetch(`${API_URL}/api/auth/logout`, { method: "POST", credentials: "include" });
    setUser(null);
    setAuthMode(null);
    window.history.replaceState({}, "", window.location.pathname);
  }

  function navigateToAuth(mode: AuthMode) {
    window.history.pushState({}, "", `${window.location.pathname}?view=${mode}`);
    setAuthMode(mode);
  }

  function handleLogin(user: User) {
    window.history.replaceState({}, "", window.location.pathname);
    setUser(user);
  }

  if (loading) return <main className="loading-screen"><Brand /><span>Loading workspace...</span></main>;
  if (user) return <Workspace user={user} onLogout={logout} />;
  if (!authMode) return <Landing onNavigate={navigateToAuth} />;
  return <Login initialMode={authMode} onModeChange={navigateToAuth} onLogin={handleLogin} />;
}

function Landing({ onNavigate }: { onNavigate: (mode: AuthMode) => void }) {
  return <main className="landing-page">
    <nav className="landing-nav"><Brand /><div><button className="nav-login" onClick={() => onNavigate("login")}>Login</button><RippleButton className="gradient-button" onClick={() => onNavigate("register")}>Get Started</RippleButton></div></nav>
    <section className="hero">
      <div className="orbit orbit-one" /><div className="orbit orbit-two" />
      <p className="hero-pill">AI AGENT <i /> THREE EXPERTS <i /> TRUSTED ANSWERS</p>
      <h1><span>Building a Trusted Path</span><span>with Expert Agents.</span></h1>
      <p className="hero-copy">Upload your documents. Our AI Agent collaborates with three specialized experts to deliver accurate, source-grounded answers.</p>
      <RippleButton className="explore-button" onClick={() => onNavigate("register")}>EXPLORE <span>{"\u2192"}</span></RippleButton>
      <div className="expert-network">
        <svg className="network-lines" viewBox="0 0 900 270" preserveAspectRatio="none" aria-hidden="true"><path d="M450 120 C350 120 330 180 190 168"/><path d="M450 120 C550 120 570 180 710 168"/><path d="M450 124 L450 228"/></svg>
        <ExpertNode kind="academic" title="Academic Expert" description="Deep understanding of concepts and theories" />
        <div className="ai-core"><span className="bot-icon"><svg viewBox="0 0 48 48"><path d="M24 8v6M15 18h18a7 7 0 0 1 7 7v10a7 7 0 0 1-7 7H15a7 7 0 0 1-7-7V25a7 7 0 0 1 7-7Z"/><circle cx="18" cy="29" r="2"/><circle cx="30" cy="29" r="2"/><path d="M18 36h12"/></svg></span><strong>AI Agent</strong><small>Coordinates &amp; synthesizes</small></div>
        <ExpertNode kind="requirement" title="Requirement Expert" description="Analyzes requirements and checks conflicts" />
        <ExpertNode kind="enterprise" title="Enterprise Expert" description="Practical constraints and industry best practices" />
      </div>
    </section>
  </main>;
}

function ExpertNode({ kind, title, description }: { kind: "academic" | "requirement" | "enterprise"; title: string; description: string }) {
  return <article className={`expert-node ${kind}`}><span className="expert-icon">{kind === "academic" ? "A" : kind === "requirement" ? "R" : "E"}</span><div><strong>{title}</strong><p>{description}</p></div></article>;
}

function Login({ initialMode, onModeChange, onLogin }: { initialMode: AuthMode; onModeChange: (mode: AuthMode) => void; onLogin: (user: User) => void }) {
  const [mode, setMode] = React.useState<AuthMode>(initialMode);
  const [verificationEmail, setVerificationEmail] = React.useState("");
  const [recoveryEmail, setRecoveryEmail] = React.useState("");
  const [showPassword, setShowPassword] = React.useState(false);
  const [error, setError] = React.useState("");
  const [success, setSuccess] = React.useState(false);
  const [submitting, setSubmitting] = React.useState(false);

  React.useEffect(() => setMode(initialMode), [initialMode]);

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
    if (mode === "reset" && values.get("password") !== values.get("confirm")) {
      setError("Passwords do not match.");
      setSubmitting(false);
      return;
    }
    try {
      const endpoint = mode === "login" ? "login" : mode === "register" ? "register" : mode === "verify" ? "verify-email" : mode === "reset" ? "reset-password" : "forgot-password";
      const body = mode === "login"
        ? { email: values.get("email"), password: values.get("password"), remember: values.get("remember") === "on" }
        : mode === "register"
          ? { username: values.get("username"), email: values.get("email"), password: values.get("password") }
          : mode === "verify"
            ? { email: values.get("email"), code: values.get("code") }
            : mode === "reset"
              ? { email: values.get("email"), code: values.get("code"), password: values.get("password") }
              : { email: values.get("email") };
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
      if (mode === "login") onLogin(payload as User);
      else if (mode === "register") {
        setVerificationEmail(String(values.get("email")));
        changeMode("verify");
        setError("Account created. Enter the 6-digit code sent to your email.");
        setSuccess(true);
      } else if (mode === "verify") {
        changeMode("login");
        setError(payload.message);
        setSuccess(true);
      } else if (mode === "forgot") {
        setRecoveryEmail(String(values.get("email")));
        changeMode("reset");
        setError(payload.message);
        setSuccess(true);
      } else if (mode === "reset") {
        changeMode("login");
        setError(payload.message);
        setSuccess(true);
      } else { setError(payload.message); setSuccess(true); }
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
          <div className="agent-kicker"><span className="pulse" />AGENT NETWORK ONLINE</div>
          <p className="eyebrow">AI AGENTS FOR</p>
          <h1>Intelligence shaped around your work.</h1>
          <p className="story-copy">Purpose-built agents bring the right context, reasoning, and expertise to every challenge.</p>
          <div className="agent-list" aria-label="AI agent solutions">
            <AgentCard index="01" title="Academic" description="Research, evidence synthesis, and learning support." symbol="A" />
            <AgentCard index="02" title="Requirement" description="From complex briefs to clear, traceable specifications." symbol="R" />
            <AgentCard index="03" title="Enterprise" description="Secure knowledge workflows that scale with your team." symbol="E" />
          </div>
        </div>
        <div className="orb orb-one" /><div className="orb orb-two" />
      </section>
      <section className="form-panel">
        <div className="mobile-brand"><Brand /></div>
        <div className="form-wrap">
          {mode === "register" ? <header className="register-header"><h2>Create your account</h2></header> : <header><p className="welcome">{mode === "login" ? "WELCOME BACK" : mode === "verify" ? "VERIFY YOUR EMAIL" : "ACCOUNT RECOVERY"}</p><h2>{mode === "login" ? "Sign in to your workspace" : mode === "verify" ? "Enter your 6-digit code" : mode === "reset" ? "Set a new password" : "Forgot your password?"}</h2><p className="form-intro">{mode === "login" ? "Use your email and password to continue." : mode === "verify" ? "We sent a verification code to your email. It expires in 15 minutes." : mode === "reset" ? "Enter the 6-digit reset code and choose a strong new password." : "Enter your registered email and we will send a 6-digit reset code."}</p></header>}
          <form onSubmit={handleSubmit}>
            {mode === "register" && <><label htmlFor="username">Username</label><div className="input-wrap"><FieldIcon type="user" /><input id="username" name="username" autoComplete="username" placeholder="Choose a display username" required /></div></>}
            <label className={mode === "register" ? "field-label" : ""} htmlFor="email">Email address</label><div className="input-wrap"><FieldIcon type="mail" /><input id="email" name="email" type="email" autoComplete="email" placeholder="name@example.com" defaultValue={mode === "verify" ? verificationEmail : mode === "reset" ? recoveryEmail : ""} readOnly={mode === "verify" || mode === "reset"} required /></div>
            {(mode === "verify" || mode === "reset") && <><label className="field-label" htmlFor="code">6-digit code</label><div className="input-wrap"><FieldIcon type="code" /><input id="code" name="code" inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} placeholder="000000" required /></div></>}
            {(mode === "login" || mode === "register" || mode === "reset") && <><div className="password-heading"><label htmlFor="password">{mode === "reset" ? "New password" : "Password"}</label></div><div className="input-wrap"><FieldIcon type="lock" /><input id="password" name="password" type={showPassword ? "text" : "password"} autoComplete={mode === "login" ? "current-password" : "new-password"} placeholder="8+ characters, upper/lowercase and number" minLength={8} pattern={mode !== "login" ? "(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{8,}" : undefined} title="Use at least 8 characters with uppercase, lowercase, and a number" required /><button className="visibility-button" type="button" onClick={() => setShowPassword((value) => !value)}>{showPassword ? "Hide" : "Show"}</button></div>{mode === "login" && <div className="forgot-row"><button className="text-button" type="button" onClick={() => changeMode("forgot")}>Forgot password?</button></div>}</>}
            {mode === "reset" && <><label className="field-label" htmlFor="confirm">Confirm new password</label><div className="input-wrap"><FieldIcon type="lock" /><input id="confirm" name="confirm" type="password" autoComplete="new-password" minLength={8} placeholder="Enter the new password again" required /></div></>}
            {mode === "login" && <label className="remember-row"><input type="checkbox" name="remember" /><span>Keep me signed in</span></label>}
            {mode !== "login" && <div className="form-spacer" />}
            <button className="submit-button" type="submit" disabled={submitting}>{submitting ? "Please wait..." : mode === "login" ? "Sign in" : mode === "register" ? "Create account" : mode === "verify" ? "Verify email" : mode === "reset" ? "Reset password" : "Send reset code"}<span aria-hidden="true">{submitting ? "" : "\u2192"}</span></button>
            {error && <p className={`form-message ${success ? "" : "error-message"}`} role={success ? "status" : "alert"}>{error}</p>}
          </form>
          <p className="auth-switch">{mode === "login" ? "New to ExpertAgent?" : "Already have an account?"} <button className="text-button" type="button" onClick={() => changeMode(mode === "login" ? "register" : "login")}>{mode === "login" ? "Create account" : "Sign in"}</button></p>
        </div>
        <footer><span>{"\u00a9"} 2026 Knowledge Hub</span><a href="#privacy">Privacy</a><a href="#support">Support</a></footer>
      </section>
    </main>
  );
}

function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") return detail[0].msg.replace(/^Value error, /, "");
  return fallback;
}

function Workspace({ user, onLogout }: { user: User; onLogout: () => void }) {
  const [activeTab, setActiveTab] = React.useState("All");
  const [gridView, setGridView] = React.useState(true);
  const tabs = ["All", "Collections", "Archive"];
  return <main className="workspace dashboard">
    <nav className="dashboard-nav">
      <Brand />
      <div className="profile-control"><button className="user-avatar" aria-label="User profile">{user.username.charAt(0).toUpperCase()}</button><div className="profile-copy"><strong>{user.username}</strong></div><button className="profile-signout" onClick={onLogout}>Sign out</button></div>
    </nav>
    <div className="dashboard-shell">
      <div className="dashboard-toolbar">
        <div className="dashboard-tabs">{tabs.map((tab) => <button key={tab} className={activeTab === tab ? "active" : ""} onClick={() => setActiveTab(tab)}>{tab === "Archive" && <span>{"\u25a3"}</span>}{tab}</button>)}</div>
        <div className="view-tools"><button className="icon-button" aria-label="Search">{"\u2315"}</button><div className="view-toggle"><button className={gridView ? "active" : ""} onClick={() => setGridView(true)} aria-label="Grid view">{"\u25a6"}</button><button className={!gridView ? "active" : ""} onClick={() => setGridView(false)} aria-label="List view">{"\u2630"}</button></div><button className="sort-button">Most recent <span>{"\u25be"}</span></button><RippleButton className="create-button"><span>+</span> Create new</RippleButton></div>
      </div>

      {activeTab === "All" ? <><section className="dashboard-section priority-section"><div className="section-heading"><h2>Pinned &amp; Priority</h2></div><div className="priority-empty"><span>{"\u2605"}</span><p>No pinned or priority workspaces</p></div></section><section className="dashboard-section recent-section">
        <div className="section-heading"><h2>Recent workspaces</h2></div>
        <div className="recent-grid">
          <button className="new-space"><span>+</span><strong>Create new workspace</strong><small>Upload sources and ask your experts</small></button>
          <article className="recent-card"><div className="recent-card-top"><span className="mini-book">AI</span><button aria-label="More options">{"\u22ee"}</button></div><div><h3>Welcome workspace</h3><p>Created today · 0 sources</p></div></article>
        </div>
      </section><section className="dashboard-section inactive-section"><div className="section-heading"><h2>Not opened for more than a week</h2></div><div className="inactive-empty"><span>{"\u231b"}</span><p>No inactive workspaces</p></div></section></> : <section className="empty-library"><span>{activeTab === "Collections" ? "\u25a6" : "\u25a3"}</span><h2>No {activeTab.toLowerCase()} yet</h2><p>{activeTab === "Collections" ? "Your workspace collections will appear here." : "Archived workspaces will appear here."}</p></section>}
    </div>
  </main>;
}

function AgentCard({ index, title, description, symbol }: { index: string; title: string; description: string; symbol: string }) { return <article className="agent-card"><span className="agent-symbol">{symbol}<i /></span><div><span className="agent-index">{index}</span><h3>{title}</h3><p>{description}</p></div><span className="agent-arrow" aria-hidden="true">{"\u2197"}</span></article>; }
type Ripple = { id: number; x: number; y: number; size: number };

function RippleButton({ children, ...props }: React.ComponentProps<"button">) {
  const [ripples, setRipples] = React.useState<Ripple[]>([]);
  const nextRippleId = React.useRef(0);

  function spawnRipple(event: React.PointerEvent<HTMLButtonElement>) {
    const bounds = event.currentTarget.getBoundingClientRect();
    setRipples((current) => [...current, { id: nextRippleId.current++, x: event.clientX - bounds.left, y: event.clientY - bounds.top, size: Math.max(bounds.width, bounds.height) * 2 }]);
    props.onPointerDown?.(event);
  }

  return <button {...props} onPointerDown={spawnRipple}>{children}{ripples.map((ripple) => <span key={ripple.id} className="ripple" aria-hidden="true" style={{ left: ripple.x, top: ripple.y, width: ripple.size, height: ripple.size }} onAnimationEnd={() => setRipples((current) => current.filter((item) => item.id !== ripple.id))} />)}</button>;
}
function Brand() { return <div className="brand"><span className="logo" aria-hidden="true"><svg viewBox="0 0 36 36"><circle cx="18" cy="8" r="6"/><circle cx="10" cy="23" r="6"/><circle cx="26" cy="23" r="6"/><path d="m15 13-3 5M21 13l3 5M16 23h4"/></svg></span><span>ExpertAgent</span></div>; }
function FieldIcon({ type }: { type: "user" | "mail" | "code" | "lock" }) { if (type === "user") return <svg className="field-icon" viewBox="0 0 24 24"><circle cx="12" cy="8" r="4"/><path d="M5 20c0-4 3-7 7-7s7 3 7 7"/></svg>; if (type === "mail") return <svg className="field-icon" viewBox="0 0 24 24"><path d="M4 6h16v12H4zM4 7l8 6 8-6" /></svg>; if (type === "code") return <svg className="field-icon" viewBox="0 0 24 24"><path d="M7 4 5 20M14 4l-2 16M3 10h16M2 15h16" /></svg>; return <svg className="field-icon" viewBox="0 0 24 24"><path d="M6 10h12v10H6zM9 10V7a3 3 0 0 1 6 0v3" /></svg>; }

ReactDOM.createRoot(document.getElementById("root")!).render(<React.StrictMode><App /></React.StrictMode>);
