import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";
import { AuthMode, ProjectView, AppRoute, navigate, urls, useRoute } from "./router";

export { navigate, urls, useRoute };
export type { AuthMode, ProjectView, AppRoute };

export type User = { id: number; username: string; email: string; phone: string | null; birthday: string | null };
export type UserSettings = {
  user_id: number;
  embedding_provider: string;
  embedding_base_url: string;
  embedding_model: string;
  embedding_dimension: number;
  embedding_api_key?: string;
  chat_provider: string;
  chat_base_url: string;
  chat_model: string;
  chat_api_key?: string;
};
export type TestEmbeddingResult = {
  success: boolean;
  message: string;
  status?: "verified" | "mismatch" | "models_found" | "failed";
  detected_dimension?: number;
  dimension_match?: boolean;
  latency_ms?: number;
  available_models?: string[];
  detected_model?: string;
  sample_vector?: number[];
  tested_prompt?: string;
  raw_output?: string;
};
export type TestChatResult = {
  success: boolean;
  message: string;
  status?: "verified" | "failed";
  response_text?: string;
  latency_ms?: number;
  model?: string;
  raw_output?: string;
};
const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export function App() {
  const [user, setUser] = React.useState<User | null>(null);
  const [loading, setLoading] = React.useState(true);
  const route = useRoute();
  const projectPreview = import.meta.env.DEV && new URLSearchParams(window.location.search).get("preview") === "project";

  React.useEffect(() => {
    fetch(`${API_URL}/api/auth/me`, { credentials: "include" })
      .then((response) => (response.ok ? (response.json() as Promise<User>) : null))
      .then(setUser)
      .catch(() => setUser(null))
      .finally(() => setLoading(false));
  }, []);

  async function logout() {
    await fetch(`${API_URL}/api/auth/logout`, { method: "POST", credentials: "include" });
    setUser(null);
    navigate(urls.landing(), { replace: true });
  }

  function navigateToAuth(mode: AuthMode) {
    navigate(urls.auth(mode));
  }

  function handleLogin(user: User) {
    setUser(user);
    if (route.type === "auth") {
      navigate(urls.dashboard(), { replace: true });
    }
  }

  if (projectPreview) return <ProjectPage user={{ id: 0, username: "Preview", email: "preview@example.com", phone: null, birthday: null }} project={{ id: 0, title: "Untitled project", is_pinned: false, is_archived: false, created_at: new Date().toISOString(), updated_at: new Date().toISOString() }} onBack={() => navigate(urls.dashboard(), { replace: true })} onProjectUpdated={() => undefined} />;
  if (loading) return <main className="loading-screen"><Brand /><span>Loading workspace...</span></main>;
  if (user && !user.username.trim()) return <Onboarding onDone={setUser} />;
  if (user) return <Workspace user={user} onLogout={logout} onUserUpdated={setUser} />;
  if (route.type === "auth") return <Login initialMode={route.mode} onModeChange={navigateToAuth} onLogin={handleLogin} />;
  return <Landing onNavigate={navigateToAuth} />;
}

export function Landing({ onNavigate }: { onNavigate: (mode: AuthMode) => void }) {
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

export function Login({ initialMode, onModeChange, onLogin }: { initialMode: AuthMode; onModeChange: (mode: AuthMode) => void; onLogin: (user: User) => void }) {
  const [mode, setMode] = React.useState<AuthMode>(initialMode === "reset" ? "reset" : initialMode === "register" ? "register" : "login");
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
      const body = mode === "login"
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
          {mode === "register" ? (
            <header className="register-header"><h2>Create your account</h2></header>
          ) : (
            <header>
              <p className="welcome">{mode === "login" ? "WELCOME BACK" : "ACCOUNT RECOVERY"}</p>
              <h2>{mode === "login" ? "Sign in to your workspace" : "Reset your password"}</h2>
              <p className="form-intro">{mode === "login" ? "Use your email and password to continue." : "Enter your registered email and choose a strong new password."}</p>
            </header>
          )}
          <form onSubmit={handleSubmit}>
            <label htmlFor="email">Email address</label>
            <div className="input-wrap">
              <FieldIcon type="mail" />
              <input id="email" name="email" type="email" autoComplete="email" placeholder="name@example.com" defaultValue={emailValue} required />
            </div>
            <div className="password-heading">
              <label htmlFor="password">{mode === "reset" ? "New password" : "Password"}</label>
            </div>
            <div className="input-wrap">
              <FieldIcon type="lock" />
              <input id="password" name="password" type={showPassword ? "text" : "password"} autoComplete={mode === "login" ? "current-password" : "new-password"} placeholder="8+ characters, upper/lowercase and number" minLength={8} pattern={mode !== "login" ? "(?=.*[a-z])(?=.*[A-Z])(?=.*\\d).{8,}" : undefined} title="Use at least 8 characters with uppercase, lowercase, and a number" required />
              <button className="visibility-button" type="button" onClick={() => setShowPassword((value) => !value)}>{showPassword ? "Hide" : "Show"}</button>
            </div>
            {mode === "login" && (
              <div className="forgot-row">
                <button className="text-button" type="button" onClick={() => changeMode("reset")}>Forgot password?</button>
              </div>
            )}
            {mode === "reset" && (
              <>
                <label className="field-label" htmlFor="confirm">Confirm new password</label>
                <div className="input-wrap">
                  <FieldIcon type="lock" />
                  <input id="confirm" name="confirm" type="password" autoComplete="new-password" minLength={8} placeholder="Enter the new password again" required />
                </div>
              </>
            )}
            {mode === "login" && <label className="remember-row"><input type="checkbox" name="remember" /><span>Keep me signed in</span></label>}
            {mode !== "login" && <div className="form-spacer" />}
            <button className="submit-button" type="submit" disabled={submitting}>
              {submitting ? "Please wait..." : mode === "login" ? "Sign in" : mode === "register" ? "Create account" : "Reset password"}
              <span aria-hidden="true">{submitting ? "" : "\u2192"}</span>
            </button>
            {error && <p className={`form-message ${success ? "" : "error-message"}`} role={success ? "status" : "alert"}>{error}</p>}
          </form>
          <p className="auth-switch">
            {mode === "login" ? "New to ExpertAgent?" : "Already have an account?"}{" "}
            <button className="text-button" type="button" onClick={() => changeMode(mode === "login" ? "register" : "login")}>
              {mode === "login" ? "Create account" : "Sign in"}
            </button>
          </p>
        </div>
        <footer><span>{"\u00a9"} 2026 Knowledge Hub</span><a href="#privacy">Privacy</a><a href="#support">Support</a></footer>
      </section>
    </main>
  );
}

export function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") return detail[0].msg.replace(/^Value error, /, "");
  return fallback;
}

export type Project = { id: number; title: string; is_pinned: boolean; is_archived: boolean; created_at: string; updated_at: string };
export type Collection = { id: number; title: string; project_ids: number[]; created_at: string; updated_at: string };

export async function apiRequest<T>(path: string, options?: RequestInit): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    credentials: "include",
    headers: options?.body ? { "Content-Type": "application/json", ...options.headers } : options?.headers,
  });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(apiError(payload, "Unable to complete the request."));
  }
  if (response.status === 204) return undefined as T;
  return response.json() as Promise<T>;
}

export const SORT_OPTIONS: { id: string; label: string; compare: (a: Project, b: Project) => number }[] = [
  { id: "recent", label: "Most recent", compare: (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) },
  { id: "oldest", label: "Least recent", compare: (a, b) => Date.parse(a.updated_at) - Date.parse(b.updated_at) },
  { id: "created", label: "Date created", compare: (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) },
  { id: "az", label: "Title A\u2013Z", compare: (a, b) => a.title.localeCompare(b.title) },
  { id: "za", label: "Title Z\u2013A", compare: (a, b) => b.title.localeCompare(a.title) },
];

export function Workspace({ user, onLogout, onUserUpdated }: { user: User; onLogout: () => void; onUserUpdated?: (user: User) => void }) {
  const route = useRoute();
  const [projects, setProjects] = React.useState<Project[]>([]);
  const [selectedProject, setSelectedProject] = React.useState<Project | null>(null);
  const [projectsLoading, setProjectsLoading] = React.useState(true);
  const [projectError, setProjectError] = React.useState("");
  const [searchOpen, setSearchOpen] = React.useState(false);
  const [searchQuery, setSearchQuery] = React.useState("");
  const searchInput = React.useRef<HTMLInputElement>(null);
  const [sortId, setSortId] = React.useState("recent");
  const [sortOpen, setSortOpen] = React.useState(false);
  const sortMenu = React.useRef<HTMLDivElement>(null);
  const { confirm, dialog: askDialog } = useAskDialog();
  const [showProfile, setShowProfile] = React.useState(false);
  const [showSettings, setShowSettings] = React.useState(false);
  const activeSort = SORT_OPTIONS.find((option) => option.id === sortId) ?? SORT_OPTIONS[0];
  const searchTerm = searchQuery.trim().toLowerCase();
  const matchedProjects = [...(searchTerm ? projects.filter((project) => project.title.toLowerCase().includes(searchTerm)) : projects)].sort(activeSort.compare);
  const visibleProjects = matchedProjects.filter((project) => !project.is_archived);
  const pinnedProjects = visibleProjects.filter((project) => project.is_pinned);
  const recentProjects = visibleProjects.filter((project) => !project.is_pinned);

  React.useEffect(() => { if (searchOpen) searchInput.current?.focus(); }, [searchOpen]);

  React.useEffect(() => {
    if (!sortOpen) return;
    function closeOnOutside(event: MouseEvent) {
      if (!sortMenu.current?.contains(event.target as Node)) setSortOpen(false);
    }
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") setSortOpen(false);
    }
    document.addEventListener("mousedown", closeOnOutside);
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.removeEventListener("mousedown", closeOnOutside);
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [sortOpen]);

  function closeSearch() {
    setSearchQuery("");
    setSearchOpen(false);
  }

  React.useEffect(() => {
    let cancelled = false;
    apiRequest<Project[]>("/api/projects")
      .then((items) => { if (!cancelled) setProjects(items); })
      .catch((reason) => { if (!cancelled) setProjectError(reason instanceof Error ? reason.message : "Unable to load projects."); })
      .finally(() => { if (!cancelled) setProjectsLoading(false); });
    return () => { cancelled = true; };
  }, []);

  React.useEffect(() => {
    if (route.type === "project") {
      if (selectedProject?.id === route.projectId) return;
      const existing = projects.find((item) => item.id === route.projectId);
      if (existing) {
        setSelectedProject(existing);
        return;
      }
      let cancelled = false;
      apiRequest<Project>(`/api/projects/${route.projectId}`)
        .then((project) => {
          if (!cancelled) setSelectedProject(project);
        })
        .catch((reason) => {
          if (!cancelled) {
            setProjectError(reason instanceof Error ? reason.message : "Project not found.");
            navigate(urls.dashboard(), { replace: true });
          }
        });
      return () => { cancelled = true; };
    } else if (selectedProject) {
      setSelectedProject(null);
    }
  }, [route, projects, selectedProject?.id]);

  async function createNewProject() {
    setProjectError("");
    try {
      const project = await apiRequest<Project>("/api/projects", { method: "POST", body: JSON.stringify({ title: "Untitled project" }) });
      setProjects((current) => [project, ...current]);
      setSelectedProject(project);
      navigate(urls.project(project.id, "chat"));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to create the project.");
    }
  }

  async function openProject(projectId: number) {
    setProjectError("");
    try {
      const project = await apiRequest<Project>(`/api/projects/${projectId}`);
      setSelectedProject(project);
      navigate(urls.project(projectId, "chat"));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to open the project.");
    }
  }

  async function removeProject(project: Project) {
    const confirmed = await confirm({ kicker: "DELETE PROJECT", title: `Delete “${project.title}”?`, message: "This cannot be undone.", confirmLabel: "Delete", danger: true });
    if (!confirmed) return;
    setProjectError("");
    try {
      await apiRequest<void>(`/api/projects/${project.id}`, { method: "DELETE" });
      setProjects((current) => current.filter((item) => item.id !== project.id));
      if (selectedProject?.id === project.id) {
        setSelectedProject(null);
        navigate(urls.dashboard());
      }
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to delete the project.");
    }
  }

  async function toggleProjectPin(project: Project) {
    setProjectError("");
    try {
      const updated = await apiRequest<Project>(`/api/projects/${project.id}`, { method: "PATCH", body: JSON.stringify({ is_pinned: !project.is_pinned }) });
      setProjects((current) => [updated, ...current.filter((item) => item.id !== updated.id)]);
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to update the pinned project.");
    }
  }

  function projectCard(project: Project) {
    return <article className={`recent-card project-card ${project.is_pinned ? "pinned" : ""}`} key={project.id}>
      <div className="recent-card-top"><span className="mini-book">AI</span><div className="project-card-actions"><button className={project.is_pinned ? "pin active" : "pin"} onClick={() => toggleProjectPin(project)}>{project.is_pinned ? "Unpin" : "Pin"}</button><button className="delete" onClick={() => removeProject(project)}>Delete</button></div></div>
      <button className="project-card-open" onClick={() => openProject(project.id)}><h3>{project.title}</h3><p>Updated {formatProjectDate(project.updated_at)}</p></button>
    </article>;
  }

  function updateProjectInView(updated: Project) {
    setSelectedProject((current) => current?.id === updated.id ? updated : current);
    setProjects((current) => [updated, ...current.filter((item) => item.id !== updated.id)]);
  }

  if (selectedProject) {
    return (
      <ProjectPage
        user={user}
        project={selectedProject}
        initialView={route.type === "project" ? route.view : "chat"}
        onViewChange={(view) => {
          if (selectedProject) {
            navigate(urls.project(selectedProject.id, view));
          }
        }}
        onBack={() => {
          setSelectedProject(null);
          navigate(urls.dashboard());
        }}
        onProjectUpdated={updateProjectInView}
      />
    );
  }
  return <main className="workspace dashboard">
    <nav className="dashboard-nav">
      <Brand />
      <div className="profile-control">
        <button className="user-avatar" aria-label="Open your profile" onClick={() => setShowProfile(true)}>{user.username.charAt(0).toUpperCase()}</button>
        <div className="profile-copy"><strong>{user.username}</strong></div>
        <button className="profile-settings" onClick={() => setShowSettings(true)} aria-label="Settings">Settings</button>
        <button className="profile-signout" onClick={onLogout}>Sign out</button>
      </div>
    </nav>
    <div className="dashboard-shell">
      <div className="dashboard-toolbar">
        <div className="view-tools"><div className={`dashboard-search ${searchOpen ? "open" : ""}`}><button className="icon-button" aria-label={searchOpen ? "Close search" : "Open search"} aria-expanded={searchOpen} onClick={() => (searchOpen ? closeSearch() : setSearchOpen(true))}>{"\u2315"}</button><input ref={searchInput} value={searchQuery} tabIndex={searchOpen ? 0 : -1} aria-label="Search projects" placeholder="Search projects" onChange={(event) => setSearchQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") closeSearch(); }} onBlur={() => { if (!searchQuery.trim()) setSearchOpen(false); }} />{searchQuery && <button className="search-clear" aria-label="Clear search" onClick={() => { setSearchQuery(""); searchInput.current?.focus(); }}>{"\u00d7"}</button>}</div><div ref={sortMenu} className={`sort-menu ${sortOpen ? "open" : ""}`}><button className="sort-button" aria-haspopup="menu" aria-expanded={sortOpen} onClick={() => setSortOpen((open) => !open)}>{activeSort.label} <span>{"\u25be"}</span></button>{sortOpen && <ul className="sort-options" role="menu">{SORT_OPTIONS.map((option) => <li key={option.id}><button role="menuitemradio" aria-checked={option.id === sortId} className={option.id === sortId ? "active" : ""} onClick={() => { setSortId(option.id); setSortOpen(false); }}>{option.label}</button></li>)}</ul>}</div><RippleButton className="create-button" onClick={createNewProject}><span>+</span> Create new</RippleButton></div>
      </div>

      <section className="dashboard-section priority-section"><div className="section-heading"><h2>Pinned</h2></div>{pinnedProjects.length ? <div className="priority-grid">{pinnedProjects.map(projectCard)}</div> : <div className="priority-empty"><span>{"\u2605"}</span><p>No pinned projects</p></div>}</section><section className="dashboard-section recent-section">
        <div className="section-heading"><h2>My Knowledge Base</h2></div>
        {projectError && <p className="project-error" role="alert">{projectError}</p>}
        <div className="recent-grid">
          {!searchTerm && <button className="new-space" onClick={createNewProject}><span>+</span><strong>Create new knowledge base</strong><small>Upload sources and ask your experts</small></button>}
          {projectsLoading ? <div className="projects-loading">Loading projects...</div> : recentProjects.map(projectCard)}
        </div>
        {searchTerm && !projectsLoading && !visibleProjects.length && <div className="search-empty"><span>{"\u2315"}</span><p>No projects match “{searchQuery.trim()}”</p></div>}
      </section>
    </div>

    {askDialog}

    {showProfile && <ProfileDialog user={user} onClose={() => setShowProfile(false)} onSaved={(updated) => onUserUpdated?.(updated)} />}
    {showSettings && <SettingsDialog onClose={() => setShowSettings(false)} />}
  </main>;
}

export function formatProjectDate(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "2-digit", year: "numeric" }).format(new Date(value));
}

export type ProjectSource = {
  id: number;
  name: string;
  meta: string;
  content?: string;
  file?: File;
  total_chunks?: number;
  status?: string;
  processing_stage?: string;
  error_message?: string | null;
  summary?: string | null;
};

export type DocumentResponse = {
  id: number;
  project_id: number;
  user_id: number;
  filename: string;
  file_size: number;
  content_type: string;
  storage_key: string;
  total_chunks: number;
  status: string;
  processing_stage?: string;
  error_message?: string | null;
  summary?: string | null;
  created_at: string;
  updated_at: string;
};

export type DocumentUploadResponse = {
  success: boolean;
  document: DocumentResponse;
  total_chunks: number;
  total_characters: number;
};

export type DocumentChunkResponse = {
  id: number;
  document_id: number;
  project_id: number;
  chunk_index: number;
  content: string;
  token_count: number;
  created_at: string;
};


export type ChunkItem = {
  index: number;
  text: string;
  token_count: number;
  start_index: number;
  end_index: number;
};

export type ChunkResponse = {
  success: boolean;
  filename: string;
  total_chunks: number;
  total_characters: number;
  chunks: ChunkItem[];
};
export type ChatSource = {
  document_id: number;
  filename: string;
  chunk_index: number;
  content: string;
  score: number;
};

export type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  text: string;
  sources?: ChatSource[];
  isError?: boolean;
};

function SourcesAccordion({ sources }: { sources: ChatSource[] }) {
  const [expanded, setExpanded] = React.useState(false);
  if (!sources || sources.length === 0) return null;

  return (
    <div className="chat-sources-accordion">
      <button
        type="button"
        className="chat-sources-toggle"
        onClick={() => setExpanded(!expanded)}
      >
        <span>📚 {sources.length} Cited Source{sources.length === 1 ? "" : "s"}</span>
        <span className="sources-chevron">{expanded ? "▲" : "▼"}</span>
      </button>
      {expanded && (
        <div className="chat-sources-list">
          {sources.map((s, idx) => (
            <div className="chat-source-item" key={idx}>
              <div className="source-item-header">
                <strong>📄 {s.filename}</strong>
                <span className="source-chunk-tag">Chunk #{s.chunk_index} · Score {s.score}</span>
              </div>
              <p className="source-item-content">{s.content}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

function ChatSvg({ className }: { className?: string }) {
  return (
    <svg className={className} width="18" height="18" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path d="M22 5C22 6.65685 20.6569 8 19 8C17.3431 8 16 6.65685 16 5C16 3.34315 17.3431 2 19 2C20.6569 2 22 3.34315 22 5Z" fill="currentColor" />
      <path opacity="0.6" d="M15.6361 2.01096C15.0111 2 14.3051 2 13.5 2H10.5C7.22657 2 5.58985 2 4.38751 2.7368C3.71473 3.14908 3.14908 3.71473 2.7368 4.38751C2 5.58985 2 7.22657 2 10.5V11.5C2 13.8297 2 14.9946 2.3806 15.9134C2.88807 17.1386 3.86144 18.1119 5.08658 18.6194C5.74689 18.8929 6.53422 18.9698 7.78958 18.9915C8.63992 19.0061 9.06509 19.0134 9.40279 19.2098C9.74049 19.4063 9.95073 19.7614 10.3712 20.4718L10.9133 21.3877C11.3965 22.204 12.6035 22.204 13.0867 21.3877L13.6288 20.4718C14.0492 19.7614 14.2595 19.4062 14.5972 19.2098C14.9349 19.0134 15.36 19.0061 16.2104 18.9915C17.4658 18.9698 18.2531 18.8929 18.9134 18.6194C20.1386 18.1119 21.1119 17.1386 21.6194 15.9134C22 14.9946 22 13.8297 22 11.5V10.5C22 9.69494 22 8.98889 21.989 8.36394C21.1942 9.07068 20.1473 9.5 19 9.5C16.5147 9.5 14.5 7.48528 14.5 5C14.5 3.85275 14.9293 2.80577 15.6361 2.01096Z" fill="currentColor" />
    </svg>
  );
}

function FolderSvg({ className }: { className?: string }) {
  return (
    <svg className={className} width="18" height="18" viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
      <path opacity="0.6" d="M22 14V11.7979C22 9.16554 22 7.84935 21.2305 6.99383C21.1598 6.91514 21.0849 6.84024 21.0062 6.76946C20.1506 6 18.8345 6 16.2021 6H15.8284C14.6747 6 14.0979 6 13.5604 5.84678C13.2651 5.7626 12.9804 5.64471 12.7121 5.49543C12.2237 5.22367 11.8158 4.81578 11 4L10.4497 3.44975C10.1763 3.17633 10.0396 3.03961 9.89594 2.92051C9.27652 2.40704 8.51665 2.09229 7.71557 2.01738C7.52976 2 7.33642 2 6.94975 2C6.06722 2 5.62595 2 5.25839 2.06935C3.64031 2.37464 2.37464 3.64031 2.06935 5.25839C2 5.62595 2 6.06722 2 6.94975V14C2 17.7712 2 19.6569 3.17157 20.8284C4.34315 22 6.22876 22 10 22H14C17.7712 22 19.6569 22 20.8284 20.8284C22 19.6569 22 17.7712 22 14Z" fill="currentColor" />
      <path d="M12.25 10C12.25 9.58579 12.5858 9.25 13 9.25H18C18.4142 9.25 18.75 9.58579 18.75 10C18.75 10.4142 18.4142 10.75 18 10.75H13C12.5858 10.75 12.25 10.4142 12.25 10Z" fill="currentColor" />
    </svg>
  );
}

export function ProjectPage({
  user,
  project,
  initialView = "chat",
  onViewChange,
  onBack,
  onProjectUpdated,
}: {
  user: User;
  project: Project;
  initialView?: "chat" | "files";
  onViewChange?: (view: "chat" | "files") => void;
  onBack: () => void;
  onProjectUpdated: (project: Project) => void;
}) {
  const [title, setTitle] = React.useState(project.title);
  const [activeView, setActiveView] = React.useState<"chat" | "files">(initialView);
  const [sources, setSources] = React.useState<ProjectSource[]>([]);
  const [sourcesLoading, setSourcesLoading] = React.useState(false);
  const [sourceError, setSourceError] = React.useState("");
  const [sourceQuery, setSourceQuery] = React.useState("");
  const [message, setMessage] = React.useState("");
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [savedOutputs, setSavedOutputs] = React.useState<ChatMessage[]>([]);
  const [isChatGenerating, setIsChatGenerating] = React.useState(false);
  const [showSettings, setShowSettings] = React.useState(false);
  const { confirm, dialog: askDialog } = useAskDialog();
  const [sourceUrl, setSourceUrl] = React.useState("");
  const [panelWidths, setPanelWidths] = React.useState({ right: 360 });
  const [activeChunkFile, setActiveChunkFile] = React.useState<ProjectSource | null>(null);
  const fileInput = React.useRef<HTMLInputElement>(null);
  const projectGrid = React.useRef<HTMLDivElement>(null);
  const savedTitle = React.useRef(project.title);

  const filteredSources = sources.filter((source) => source.name.toLowerCase().includes(sourceQuery.toLowerCase()));

  const loadDocuments = React.useCallback(async () => {
    if (project.id === 0) return;
    setSourcesLoading(true);
    setSourceError("");
    try {
      const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${project.id}/documents`);
      const stageLabels: Record<string, string> = {
        preprocessing: "Preprocessing...",
        chunking: "Chunking...",
        summary: "Summarizing...",
        embedding: "Embedding vectors...",
        completed: "Ready",
      };
      setSources((current) =>
        docs.map((d) => {
          const existing = current.find((s) => s.id === d.id);
          return {
            id: d.id,
            name: d.filename,
            meta:
              d.status === "failed"
                ? `${Math.max(1, Math.round(d.file_size / 1024))} KB · Failed`
                : d.status === "processing"
                ? `${Math.max(1, Math.round(d.file_size / 1024))} KB · ${stageLabels[d.processing_stage || "preprocessing"] || "Processing..."}`
                : `${Math.max(1, Math.round(d.file_size / 1024))} KB · ${d.total_chunks} chunk${d.total_chunks === 1 ? "" : "s"}`,
            total_chunks: d.total_chunks,
            status: d.status,
            processing_stage: d.processing_stage,
            error_message: d.error_message,
            summary: d.summary,
            content: existing?.content,
            file: existing?.file,
          };
        })
      );
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Failed to load files.");
    } finally {
      setSourcesLoading(false);
    }
  }, [project.id]);

  React.useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  // Background polling for any files currently in processing state
  React.useEffect(() => {
    const hasProcessing = sources.some((s) => s.status === "processing");
    if (!hasProcessing || project.id === 0) return;

    const timer = setInterval(async () => {
      try {
        const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${project.id}/documents`);
        const stageLabels: Record<string, string> = {
          preprocessing: "Preprocessing...",
          chunking: "Chunking...",
          summary: "Summarizing...",
          embedding: "Embedding vectors...",
          completed: "Ready",
        };
        setSources((current) => {
          const optimistic = current.filter((s) => s.id < 0);
          const mapped = docs.map((d) => {
            const existing = current.find((s) => s.id === d.id);
            return {
              id: d.id,
              name: d.filename,
              meta:
                d.status === "failed"
                  ? `${Math.max(1, Math.round(d.file_size / 1024))} KB · Failed`
                  : d.status === "processing"
                  ? `${Math.max(1, Math.round(d.file_size / 1024))} KB · ${stageLabels[d.processing_stage || "preprocessing"] || "Processing..."}`
                  : `${Math.max(1, Math.round(d.file_size / 1024))} KB · ${d.total_chunks} chunk${d.total_chunks === 1 ? "" : "s"}`,
              total_chunks: d.total_chunks,
              status: d.status,
              processing_stage: d.processing_stage,
              error_message: d.error_message,
              summary: d.summary,
              content: existing?.content,
              file: existing?.file,
            };
          });
          return [...mapped, ...optimistic];
        });
      } catch {
        // ignore polling errors
      }
    }, 1500);

    return () => clearInterval(timer);
  }, [sources, project.id]);

  React.useEffect(() => {
    setActiveView(initialView);
  }, [initialView]);

  function switchView(view: "chat" | "files") {
    setActiveView(view);
    onViewChange?.(view);
  }

  React.useEffect(() => {
    setTitle(project.title);
    savedTitle.current = project.title;
  }, [project.id, project.title]);

  async function saveProjectTitle() {
    const normalizedTitle = title.trim();
    if (!normalizedTitle) {
      setTitle(project.title);
      return;
    }
    if (normalizedTitle === savedTitle.current) return;
    const previousTitle = savedTitle.current;
    savedTitle.current = normalizedTitle;
    if (project.id === 0) {
      onProjectUpdated({ ...project, title: normalizedTitle, updated_at: new Date().toISOString() });
      return;
    }
    try {
      const updated = await apiRequest<Project>(`/api/projects/${project.id}`, { method: "PATCH", body: JSON.stringify({ title: normalizedTitle }) });
      setTitle(updated.title);
      savedTitle.current = updated.title;
      onProjectUpdated(updated);
    } catch {
      savedTitle.current = previousTitle;
      setTitle(previousTitle);
    }
  }

  async function returnToProjects() {
    await saveProjectTitle();
    onBack();
  }

  async function addFiles(files: FileList | null) {
    if (!files?.length) return;
    if (project.id === 0) {
      const incoming: ProjectSource[] = [];
      for (let i = 0; i < files.length; i++) {
        const file = files[i];
        let content: string | undefined = undefined;
        if (file.name.toLowerCase().endsWith(".md") || file.name.toLowerCase().endsWith(".markdown")) {
          try {
            content = await file.text();
          } catch {
            // ignore
          }
        }
        incoming.push({
          id: Date.now() + i,
          name: file.name,
          meta: `${Math.max(1, Math.round(file.size / 1024))} KB · Local file`,
          content,
          file,
        });
      }
      setSources((current) => [...current, ...incoming]);
      return;
    }

    setSourceError("");
    const fileList = Array.from(files);

    // 1. Immediately create optimistic cards on screen without freezing
    const optimisticList = fileList.map((file, i) => ({
      tempId: -1 * (Date.now() + i),
      file,
    }));

    setSources((current) => [
      ...current,
      ...optimisticList.map(({ tempId, file }) => ({
        id: tempId,
        name: file.name,
        meta: `${Math.max(1, Math.round(file.size / 1024))} KB · Uploading...`,
        status: "processing",
        total_chunks: 0,
        file,
      })),
    ]);

    // 2. Upload each file in parallel without blocking UI
    for (const { tempId, file } of optimisticList) {
      const formData = new FormData();
      formData.append("file", file);
      fetch(`${API_URL}/api/projects/${project.id}/documents`, {
        method: "POST",
        credentials: "include",
        body: formData,
      })
        .then(async (res) => {
          if (!res.ok) {
            const errPayload = await res.json().catch(() => null);
            throw new Error(apiError(errPayload, `Failed to upload ${file.name}`));
          }
          const data: DocumentUploadResponse = await res.json();
          setSources((current) =>
            current.map((s) =>
              s.id === tempId
                ? {
                    id: data.document.id,
                    name: data.document.filename,
                    meta: `${Math.max(1, Math.round(data.document.file_size / 1024))} KB · Processing...`,
                    status: data.document.status,
                    total_chunks: data.document.total_chunks,
                  }
                : s
            )
          );
        })
        .catch((err) => {
          setSourceError(err instanceof Error ? err.message : `Failed to upload ${file.name}`);
          setSources((current) => current.filter((s) => s.id !== tempId));
        });
    }

    if (fileInput.current) fileInput.current.value = "";
  }

  async function removeSource(source: ProjectSource) {
    const confirmed = await confirm({
      kicker: "REMOVE SOURCE",
      title: `Remove “${source.name}”?`,
      message: "This file and its vectors will be permanently removed from this knowledge base.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!confirmed) return;
    if (project.id !== 0 && source.id > 0) {
      try {
        await apiRequest<void>(`/api/projects/${project.id}/documents/${source.id}`, { method: "DELETE" });
      } catch (err) {
        setSourceError(err instanceof Error ? err.message : "Failed to remove document.");
        return;
      }
    }
    setSources((current) => current.filter((item) => item.id !== source.id));
  }

  function addWebsite() {
    const value = sourceUrl.trim();
    if (!value) return;
    let label = value;
    try { label = new URL(value.startsWith("http") ? value : `https://${value}`).hostname; } catch { /* Keep the entered label. */ }
    setSources((current) => [...current, { id: Date.now(), name: label, meta: "Website · Added now" }]);
    setSourceUrl("");
  }

  async function sendMessage() {
    const prompt = message.trim();
    if (!prompt || isChatGenerating) return;

    const userMsgId = Date.now();
    const assistantMsgId = userMsgId + 1;

    setMessages((current) => [
      ...current,
      { id: userMsgId, role: "user", text: prompt },
    ]);
    setMessage("");
    setIsChatGenerating(true);

    try {
      const historyPayload = messages.slice(-6).map((m) => ({
        role: m.role,
        content: m.text,
      }));

      const res = await apiRequest<{
        answer: string;
        sources: ChatSource[];
        model: string;
        provider: string;
      }>(`/api/projects/${project.id}/chat`, {
        method: "POST",
        body: JSON.stringify({
          query: prompt,
          history: historyPayload,
          top_k: 4,
          mode: "hybrid",
        }),
      });

      const assistantMsg: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        text: res.answer,
        sources: res.sources,
      };

      setMessages((current) => [...current, assistantMsg]);
      setSavedOutputs((current) => [...current, assistantMsg]);
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "Failed to generate answer.";
      const errorMsg: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        text: errMsg,
        isError: true,
      };
      setMessages((current) => [...current, errorMsg]);
    } finally {
      setIsChatGenerating(false);
    }
  }

  function clampPanelWidth(proposed: number, widths = panelWidths) {
    const minimum = 280;
    const availableWidth = projectGrid.current?.clientWidth ?? 1200;
    const maximum = Math.max(minimum, availableWidth - 56 - 408);
    return Math.min(maximum, Math.max(minimum, proposed));
  }

  function startResize(side: "right", event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startingWidths = panelWidths;
    document.body.classList.add("is-resizing-panels");

    function movePanel(moveEvent: PointerEvent) {
      const distance = moveEvent.clientX - startX;
      const proposed = startingWidths.right - distance;
      setPanelWidths({ right: clampPanelWidth(proposed, startingWidths) });
    }

    function finishResize() {
      document.body.classList.remove("is-resizing-panels");
      window.removeEventListener("pointermove", movePanel);
      window.removeEventListener("pointerup", finishResize);
      window.removeEventListener("pointercancel", finishResize);
    }

    window.addEventListener("pointermove", movePanel);
    window.addEventListener("pointerup", finishResize);
    window.addEventListener("pointercancel", finishResize);
  }

  function resizeWithKeyboard(side: "right", event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const direction = event.key === "ArrowRight" ? 1 : -1;
    const delta = direction * -20;
    setPanelWidths((current) => ({ right: clampPanelWidth(current.right + delta, current) }));
  }

  return <main className="project-page">
    <header className="project-topbar">
      <div className="project-identity">
        <button className="project-back" onMouseDown={(event) => event.preventDefault()} onClick={returnToProjects} aria-label="Back to projects"><span aria-hidden="true">←</span><b>Back</b></button>
        <input aria-label="Project title" value={title} onChange={(event) => setTitle(event.target.value)} onBlur={saveProjectTitle} onKeyDown={(event) => { if (event.key === "Enter") event.currentTarget.blur(); }} />
      </div>
      <div className="project-topbar-actions">
        <button className="project-settings-btn" onClick={() => setShowSettings(true)} aria-label="Model Settings" title="Model Settings">Settings</button>
        <strong className="project-user-name">{user.username}</strong>
      </div>
    </header>

    <div
      ref={projectGrid}
      className={`project-grid view-${activeView}`}
      style={{
        "--right-panel-width": `${panelWidths.right}px`,
      } as React.CSSProperties}
    >
      {/* Left Navigation: LLM & File System */}
      <section className="project-panel kb-nav-panel">
        <div className="kb-nav-buttons" role="tablist" aria-label="Views">
          <button
            type="button"
            role="tab"
            aria-label="LLM"
            aria-selected={activeView === "chat"}
            className={`kb-btn ${activeView === "chat" ? "active" : ""}`}
            onClick={() => switchView("chat")}
            title="LLM"
          >
            <ChatSvg className="kb-btn-svg" />
          </button>
          <button
            type="button"
            role="tab"
            aria-label="File System"
            aria-selected={activeView === "files"}
            className={`kb-btn ${activeView === "files" ? "active" : ""}`}
            onClick={() => switchView("files")}
            title="File System"
          >
            <FolderSvg className="kb-btn-svg" />
          </button>
        </div>
      </section>

      {activeView === "chat" ? (
        <>
          <section className="project-panel chat-panel">
            <PanelHeader title="Chat" action="⋮" />
            <div className={`chat-content ${messages.length ? "has-messages" : ""}`}>
              {messages.length ? (
                <div className="message-list">
                  {messages.map((item) => (
                    <article className={`chat-message ${item.role} ${item.isError ? "error" : ""}`} key={item.id}>
                      <span>{item.role === "assistant" ? "EA" : user.username.charAt(0).toUpperCase()}</span>
                      <div className="chat-message-body">
                        <p>{item.text}</p>
                        {item.isError && (
                          <button
                            type="button"
                            className="chat-fix-btn"
                            onClick={() => setShowSettings(true)}
                          >
                            ⚙️ Configure LLM in Settings
                          </button>
                        )}
                        {item.sources && item.sources.length > 0 && (
                          <SourcesAccordion sources={item.sources} />
                        )}
                      </div>
                    </article>
                  ))}
                  {isChatGenerating && (
                    <article className="chat-message assistant generating">
                      <span>EA</span>
                      <div className="chat-generating-indicator">
                        <span className="generating-pulse" />
                        <span>Searching knowledge base &amp; generating grounded answer...</span>
                      </div>
                    </article>
                  )}
                </div>
              ) : (
                <div className="project-intro">
                  <span className="project-book">EA<i /></span>
                  <p className="intro-kicker">MULTI-EXPERT WORKSPACE</p>
                  <h1>{title}</h1>
                  <p>{sources.length} source{sources.length === 1 ? "" : "s"} · Academic, Requirement &amp; Enterprise experts ready</p>
                  <div className="intro-hint">
                    <span>✦</span>
                    <div>
                      <strong>Start with a question</strong>
                      <small>Your experts will compare evidence, surface conflicts, and build one trusted answer.</small>
                    </div>
                  </div>
                </div>
              )}
            </div>
            <div className="chat-composer">
              <textarea
                rows={1}
                value={message}
                disabled={isChatGenerating}
                onChange={(event) => setMessage(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder={isChatGenerating ? "AI is generating response..." : "Ask your expert team..."}
              />
              <div className="composer-meta">
                <span>{sources.length} source{sources.length === 1 ? "" : "s"}</span>
                <span>·</span>
                <span>Hybrid RAG</span>
              </div>
              <button onClick={sendMessage} disabled={!message.trim() || isChatGenerating} aria-label="Send message">
                {isChatGenerating ? "…" : "↑"}
              </button>
            </div>
          </section>

          <div
            className="panel-resizer"
            role="separator"
            aria-label="Resize expert studio panel"
            aria-orientation="vertical"
            aria-valuemin={280}
            aria-valuenow={panelWidths.right}
            tabIndex={0}
            onPointerDown={(event) => startResize("right", event)}
            onKeyDown={(event) => resizeWithKeyboard("right", event)}
          ><span /></div>

          <section className="project-panel studio-panel">
            <PanelHeader title="Expert Studio" />
            <div className="studio-output">
              {savedOutputs.length ? (
                <div className="output-list">
                  <p className="studio-label">SAVED OUTPUTS</p>
                  {savedOutputs.map((output) => (
                    <article key={output.id}>
                      <span>EA</span>
                      <p>{output.text}</p>
                    </article>
                  ))}
                </div>
              ) : (
                <div className="studio-empty">
                  <span>✦</span>
                  <strong>Expert outputs will be saved here</strong>
                  <p>Responses generated in Chat will appear here automatically.</p>
                </div>
              )}
            </div>
          </section>
        </>
      ) : (
        <section className="project-panel files-panel">
          <div className="fs-toolbar">
            <button
              type="button"
              className="fs-add-btn"
              onClick={() => fileInput.current?.click()}
            >
              Add file
            </button>
            <div className="fs-filter">
              <input
                type="text"
                value={sourceQuery}
                onChange={(e) => setSourceQuery(e.target.value)}
                placeholder="Filter..."
                aria-label="Filter files"
              />
              {sourceQuery && (
                <button
                  type="button"
                  className="fs-filter-clear"
                  onClick={() => setSourceQuery("")}
                  aria-label="Clear filter"
                >
                  ×
                </button>
              )}
            </div>
          </div>
          {sourceError && <div style={{ color: "#d9383a", fontSize: "0.82rem", padding: "6px 12px", background: "#fef2f2", borderRadius: "8px", margin: "6px 0" }}>{sourceError}</div>}

          <div
            className="fs-body"
            onDragOver={(e) => { e.preventDefault(); }}
            onDrop={(e) => {
              e.preventDefault();
              addFiles(e.dataTransfer.files);
            }}
          >
            {sourcesLoading ? (
              <div className="fs-empty"><p>Loading files from storage...</p></div>
            ) : filteredSources.length ? (
              <div className="fs-grid">
                {filteredSources.map((source) => (
                  <div
                    className="fs-card clickable"
                    key={source.id}
                    role="button"
                    tabIndex={0}
                    aria-label={`View chunks for ${source.name}`}
                    onClick={() => setActiveChunkFile(source)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" || e.key === " ") {
                        e.preventDefault();
                        setActiveChunkFile(source);
                      }
                    }}
                  >
                    <div className="fs-card-top">
                      <span className="fs-card-ext">
                        {source.name.includes(".") ? source.name.split(".").pop()?.toUpperCase() : "FILE"}
                      </span>
                      <button
                        type="button"
                        className="fs-card-del"
                        onClick={(e) => {
                          e.stopPropagation();
                          removeSource(source);
                        }}
                        aria-label={`Delete ${source.name}`}
                        title="Delete file"
                      >
                        ×
                      </button>
                    </div>
                    <div className="fs-card-name" title={source.name}>
                      {source.name}
                    </div>
                    <div className="fs-card-meta">
                      {source.status === "failed" ? (
                        <span className="fs-status-pill failed">
                          <span className="fs-status-dot failed" /> Failed
                        </span>
                      ) : source.status === "processing" ? (
                        <span className="fs-status-pill processing">
                          <span className="fs-status-dot" /> {
                            source.processing_stage === "chunking"
                              ? "Chunking..."
                              : source.processing_stage === "summary"
                              ? "Summarizing..."
                              : source.processing_stage === "embedding"
                              ? "Embedding..."
                              : "Preprocessing..."
                          }
                        </span>
                      ) : (
                        source.meta
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="fs-empty">
                {sources.length ? (
                  <p>No files match “{sourceQuery}”</p>
                ) : (
                  <p>No files yet. Click "Add file" to upload.</p>
                )}
              </div>
            )}
          </div>
        </section>
      )}
    </div>

    {showSettings && <SettingsDialog onClose={() => setShowSettings(false)} />}
    {activeChunkFile && (
      <ChunkViewerDialog
        file={activeChunkFile}
        projectId={project.id}
        onClose={() => setActiveChunkFile(null)}
        onOpenSettings={() => setShowSettings(true)}
      />
    )}
    {askDialog}
    <input ref={fileInput} className="hidden-file" type="file" multiple accept=".pdf,.doc,.docx,.txt,.md,.csv" onChange={(event) => addFiles(event.target.files)} />
  </main>;
}

export function ChunkViewerDialog({
  file,
  projectId,
  onClose,
  onOpenSettings,
}: {
  file: ProjectSource;
  projectId?: number;
  onClose: () => void;
  onOpenSettings?: () => void;
}) {
  const isMd = file.name.toLowerCase().endsWith(".md") || file.name.toLowerCase().endsWith(".markdown") || file.name.toLowerCase().endsWith(".txt");
  const [docStatus, setDocStatus] = React.useState<string>(file.status || (file.id < 0 ? "processing" : "ready"));
  const [currentStage, setCurrentStage] = React.useState<string>(file.processing_stage || "preprocessing");
  const [errorMsg, setErrorMsg] = React.useState<string>(file.error_message || "");
  const [isProcessing, setIsProcessing] = React.useState(docStatus === "processing" || file.id < 0);
  const [loading, setLoading] = React.useState(!isProcessing && isMd && docStatus !== "failed");
  const [error, setError] = React.useState(
    isMd ? (docStatus === "failed" ? (file.error_message || "Document processing failed.") : "") : `Only Markdown (.md) and text (.txt) files are supported for chunking. "${file.name}" cannot be processed.`
  );
  const [chunkResult, setChunkResult] = React.useState<ChunkResponse | null>(null);

  const STAGES = [
    { key: "preprocessing", label: "Preprocessing", desc: "Format & Markdown Conversion" },
    { key: "chunking", label: "Chunking", desc: "Chonkie Splitting" },
    { key: "summary", label: "Summary", desc: "LLM Document Summary" },
    { key: "embedding", label: "Embedding", desc: "Vector Generation" },
  ];

  const STAGE_ORDER: Record<string, number> = {
    preprocessing: 0,
    chunking: 1,
    summary: 2,
    embedding: 3,
    completed: 4,
  };

  React.useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        onClose();
      }
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  React.useEffect(() => {
    let cancelled = false;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;

    async function fallbackChunking() {
      if (cancelled) return;
      if (!isMd) {
        setIsProcessing(false);
        setLoading(false);
        setError(`Only Markdown (.md) and text (.txt) files are supported. "${file.name}" cannot be processed.`);
        return;
      }
      setIsProcessing(false);
      setLoading(true);
      setError("");
      try {
        let content = file.content;
        if (!content && file.file) {
          content = await file.file.text();
        }
        if (!content) {
          content = `# ${file.name}\n\nDocument content for ${file.name}.`;
        }
        const data = await apiRequest<ChunkResponse>("/api/chunking", {
          method: "POST",
          body: JSON.stringify({
            filename: file.name,
            content,
            chunk_size: 512,
          }),
        });
        if (!cancelled) {
          setChunkResult(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to generate chunks.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    async function checkAndLoad() {
      if (!projectId || projectId === 0) {
        await fallbackChunking();
        return;
      }

      let docId = file.id;
      if (docId < 0) {
        setIsProcessing(true);
        setDocStatus("processing");
        try {
          const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${projectId}/documents`);
          const found = docs.find((d) => d.filename === file.name);
          if (found) {
            docId = found.id;
          } else {
            if (!cancelled) {
              pollTimer = setTimeout(checkAndLoad, 1000);
            }
            return;
          }
        } catch {
          if (!cancelled) {
            pollTimer = setTimeout(checkAndLoad, 1200);
          }
          return;
        }
      }

      try {
        const doc = await apiRequest<DocumentResponse>(`/api/projects/${projectId}/documents/${docId}`);
        if (cancelled) return;

        if (doc.status === "processing") {
          setIsProcessing(true);
          setDocStatus("processing");
          setCurrentStage(doc.processing_stage || "preprocessing");
          pollTimer = setTimeout(checkAndLoad, 1000);
          return;
        }

        if (doc.status === "failed") {
          setIsProcessing(false);
          setLoading(false);
          setDocStatus("failed");
          setCurrentStage(doc.processing_stage || "preprocessing");
          setErrorMsg(doc.error_message || "Document processing failed.");
          setError(doc.error_message || "Document processing failed.");
          return;
        }

        // Ready! Load saved chunks from backend
        setIsProcessing(false);
        setDocStatus("ready");
        setCurrentStage("completed");
        setLoading(true);
        const savedChunks = await apiRequest<DocumentChunkResponse[]>(
          `/api/projects/${projectId}/documents/${docId}/chunks`
        );
        if (cancelled) return;

        setChunkResult({
          success: true,
          filename: file.name,
          total_chunks: savedChunks.length,
          total_characters: savedChunks.reduce((acc, c) => acc + c.content.length, 0),
          chunks: savedChunks.map((c) => ({
            index: c.chunk_index,
            text: c.content,
            token_count: c.token_count,
            start_index: 0,
            end_index: c.content.length,
          })),
        });
        setLoading(false);
      } catch {
        await fallbackChunking();
      }
    }

    checkAndLoad();

    return () => {
      cancelled = true;
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [file, isMd, projectId]);

  return (
    <div
      className="dialog-backdrop"
      role="presentation"
      onMouseDown={onClose}
      onClick={onClose}
    >
      <section
        className="chunk-viewer-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="chunk-dialog-title"
        onMouseDown={(e) => e.stopPropagation()}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="chunk-viewer-header">
          <div className="chunk-viewer-meta">
            <h2 id="chunk-dialog-title" title={file.name}>{file.name}</h2>
            <small>
              {docStatus === "failed" ? (
                <span className="fs-status-pill failed" style={{ marginLeft: 0 }}>
                  <span className="fs-status-dot failed" /> Failed at {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label}
                </span>
              ) : isProcessing ? (
                <span className="fs-status-pill processing" style={{ marginLeft: 0 }}>
                  <span className="fs-status-dot" /> {
                    currentStage === "chunking"
                      ? "Chunking..."
                      : currentStage === "summary"
                      ? "Summarizing..."
                      : currentStage === "embedding"
                      ? "Embedding vectors..."
                      : "Preprocessing..."
                  }
                </span>
              ) : (
                file.meta
              )}
            </small>
          </div>
          <button className="dialog-close" onClick={onClose} aria-label="Close">×</button>
        </header>

        <div className="chunk-viewer-body">
          {isProcessing || docStatus === "failed" ? (
            <div className="chunk-processing-state" role="status">
              <h3>{docStatus === "failed" ? "Processing Failed" : "Processing Document..."}</h3>
              <p>
                {docStatus === "failed"
                  ? "An error occurred while processing this file. See details below:"
                  : "We are processing your file through the multi-stage knowledge pipeline."}
              </p>

              <div className="pipeline-stepper-box">
                <div className="pipeline-stepper">
                  {STAGES.map((st, idx) => {
                    const currentIndex = STAGE_ORDER[currentStage] ?? 0;
                    const isFailed = docStatus === "failed" && idx === currentIndex;
                    const isCompleted = docStatus === "ready" || idx < currentIndex;
                    const isActive = docStatus === "processing" && idx === currentIndex;

                    const circleClass = isFailed
                      ? "failed"
                      : isCompleted
                      ? "completed"
                      : isActive
                      ? "active"
                      : "pending";

                    const connectorClass = docStatus === "ready" || idx <= currentIndex ? "completed" : "pending";

                    return (
                      <div className="pipeline-step-item" key={st.key}>
                        {idx > 0 && <div className={`pipeline-step-connector ${connectorClass}`} />}
                        <div className={`pipeline-step-circle ${circleClass}`}>
                          {isFailed ? "✕" : isCompleted ? "✓" : isActive ? "⏳" : idx + 1}
                        </div>
                        <div className={`pipeline-step-label ${circleClass}`}>{st.label}</div>
                        <div className="pipeline-step-desc">{st.desc}</div>
                      </div>
                    );
                  })}
                </div>

                {docStatus === "failed" && (
                  <div className="pipeline-alert-failed" role="alert">
                    <div className="pipeline-alert-title">
                      <span>❌</span>
                      <span>Failed at {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label || "Preprocessing"} stage</span>
                    </div>
                    <p className="pipeline-alert-msg">{errorMsg || error || "Document processing failed."}</p>
                    {onOpenSettings && (currentStage === "summary" || errorMsg.includes("LLM") || errorMsg.includes("API Key") || errorMsg.includes("Ollama")) && (
                      <button
                        type="button"
                        className="pipeline-settings-btn"
                        onClick={() => {
                          onClose();
                          onOpenSettings();
                        }}
                      >
                        ⚙️ Configure LLM in Settings
                      </button>
                    )}
                  </div>
                )}
              </div>

              {docStatus === "processing" && (
                <div className="chunk-processing-badge">
                  <span className="chunk-badge-dot" />
                  <span>
                    Current Stage: {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label} — {STAGES[STAGE_ORDER[currentStage] ?? 0]?.desc}
                  </span>
                </div>
              )}
            </div>
          ) : !isMd ? (
            <div className="chunk-error-banner" role="alert">
              <div className="chunk-error-icon">⚠️</div>
              <div className="chunk-error-text">
                <h3>Unsupported File Format</h3>
                <p>Currently, only <strong>Markdown (.md)</strong> and text (.txt) files are supported for chunking.</p>
                <p className="chunk-error-sub">
                  “{file.name}” is not a Markdown file.
                </p>
                <button type="button" className="chunk-close-btn" onClick={onClose}>
                  Close
                </button>
              </div>
            </div>
          ) : isProcessing || docStatus === "failed" ? (
            <div className="chunk-processing-state" role="status">
              <h3>{docStatus === "failed" ? "Processing Failed" : "Processing Document..."}</h3>
              <p>
                {docStatus === "failed"
                  ? "An error occurred while processing this file. See details below:"
                  : "We are processing your file through the multi-stage knowledge pipeline."}
              </p>

              <div className="pipeline-stepper-box">
                <div className="pipeline-stepper">
                  {STAGES.map((st, idx) => {
                    const currentIndex = STAGE_ORDER[currentStage] ?? 0;
                    const isFailed = docStatus === "failed" && idx === currentIndex;
                    const isCompleted = docStatus === "ready" || idx < currentIndex;
                    const isActive = docStatus === "processing" && idx === currentIndex;

                    const circleClass = isFailed
                      ? "failed"
                      : isCompleted
                      ? "completed"
                      : isActive
                      ? "active"
                      : "pending";

                    const connectorClass = docStatus === "ready" || idx <= currentIndex ? "completed" : "pending";

                    return (
                      <div className="pipeline-step-item" key={st.key}>
                        {idx > 0 && <div className={`pipeline-step-connector ${connectorClass}`} />}
                        <div className={`pipeline-step-circle ${circleClass}`}>
                          {isFailed ? "✕" : isCompleted ? "✓" : isActive ? "⏳" : idx + 1}
                        </div>
                        <div className={`pipeline-step-label ${circleClass}`}>{st.label}</div>
                        <div className="pipeline-step-desc">{st.desc}</div>
                      </div>
                    );
                  })}
                </div>

                {docStatus === "failed" && (
                  <div className="pipeline-alert-failed" role="alert">
                    <div className="pipeline-alert-title">
                      <span>❌</span>
                      <span>Failed at {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label || "Preprocessing"} stage</span>
                    </div>
                    <p className="pipeline-alert-msg">{errorMsg || error || "Document processing failed."}</p>
                    {onOpenSettings && (
                      <button
                        type="button"
                        className="pipeline-settings-btn"
                        onClick={() => {
                          onClose();
                          onOpenSettings();
                        }}
                      >
                        ⚙️ Configure LLM in Settings
                      </button>
                    )}
                  </div>
                )}
              </div>

              {docStatus === "processing" && (
                <div className="chunk-processing-badge">
                  <span className="chunk-badge-dot" />
                  <span>
                    Current Stage: {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label} — {STAGES[STAGE_ORDER[currentStage] ?? 0]?.desc}
                  </span>
                </div>
              )}
            </div>
          ) : loading ? (
            <div className="chunk-loading" role="status">
              <div className="chunk-spinner" />
              <p>Analyzing document with Chonkie Markdown Chef...</p>
            </div>
          ) : error ? (
            <div className="chunk-error-banner" role="alert">
              <div className="chunk-error-icon">❌</div>
              <div className="chunk-error-text">
                <h3>Chunking Failed</h3>
                <p>{error}</p>
                <button type="button" className="chunk-close-btn" onClick={onClose}>
                  Close
                </button>
              </div>
            </div>
          ) : chunkResult ? (
            chunkResult.chunks.length === 0 ? (
              <div className="chunk-empty">No text chunks were generated for this file.</div>
            ) : (
              <div className="chunk-direct-list">
                {chunkResult.chunks.map((chunk, index) => (
                  <div className="chunk-direct-item" key={chunk.index ?? index}>
                    <div className="chunk-direct-label">Chunk #{index + 1}</div>
                    <pre className="chunk-direct-text">{chunk.text}</pre>
                  </div>
                ))}
              </div>
            )
          ) : null}
        </div>

        <footer className="chunk-viewer-footer">
          <button type="button" className="chunk-footer-close-btn" onClick={onClose}>
            Close
          </button>
        </footer>
      </section>
    </div>
  );
}

function PanelHeader({ title, action }: { title: string; action?: string }) {
  return <header className="panel-header"><h2>{title}</h2>{action && <button aria-label={`${title} panel options`}>{action}</button>}</header>;
}

function AgentCard({ index, title, description, symbol }: { index: string; title: string; description: string; symbol: string }) { return <article className="agent-card"><span className="agent-symbol">{symbol}<i /></span><div><span className="agent-index">{index}</span><h3>{title}</h3><p>{description}</p></div><span className="agent-arrow" aria-hidden="true">{"\u2197"}</span></article>; }
type Ripple = { id: number; x: number; y: number; size: number };

type AskOptions = {
  kicker?: string;
  title: string;
  message?: string;
  confirmLabel?: string;
  danger?: boolean;
  input?: { label: string; defaultValue: string };
};

type AskRequest = Required<Omit<AskOptions, "input">> & {
  input: { label: string; defaultValue: string } | null;
  resolve: (value: string | null) => void;
};

export function useAskDialog() {
  const [request, setRequest] = React.useState<AskRequest | null>(null);
  const [inputValue, setInputValue] = React.useState("");
  const acceptButton = React.useRef<HTMLButtonElement>(null);
  const inputField = React.useRef<HTMLInputElement>(null);

  function ask(options: AskOptions) {
    setInputValue(options.input?.defaultValue ?? "");
    return new Promise<string | null>((resolve) => setRequest({
      kicker: options.kicker ?? "CONFIRM",
      title: options.title,
      message: options.message ?? "",
      confirmLabel: options.confirmLabel ?? "Confirm",
      danger: options.danger ?? false,
      input: options.input ?? null,
      resolve,
    }));
  }

  function settle(value: string | null) {
    request?.resolve(value);
    setRequest(null);
  }

  React.useEffect(() => {
    if (!request) return;
    (request.input ? inputField.current : acceptButton.current)?.focus();
    function closeOnEscape(event: KeyboardEvent) {
      if (event.key === "Escape") {
        request?.resolve(null);
        setRequest(null);
      }
    }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [request]);

  const dialog = request ? <div className="dialog-backdrop" role="presentation" onMouseDown={() => settle(null)}>
    <section className="ask-dialog" role="alertdialog" aria-modal="true" aria-labelledby="ask-dialog-title" onMouseDown={(event) => event.stopPropagation()}>
      <p className="dialog-kicker">{request.kicker}</p>
      <h2 id="ask-dialog-title">{request.title}</h2>
      {request.message && <p className="ask-message">{request.message}</p>}
      <form onSubmit={(event) => { event.preventDefault(); settle(request.input ? inputValue : ""); }}>
        {request.input && <><label className="ask-label" htmlFor="ask-dialog-input">{request.input.label}</label>
          <input id="ask-dialog-input" ref={inputField} value={inputValue} onChange={(event) => setInputValue(event.target.value)} maxLength={200} /></>}
        <div className="ask-actions">
          <button type="button" className="ask-cancel" onClick={() => settle(null)}>Cancel</button>
          <button type="submit" ref={acceptButton} className={request.danger ? "ask-accept danger" : "ask-accept"}>{request.confirmLabel}</button>
        </div>
      </form>
    </section>
  </div> : null;

  return {
    confirm: (options: AskOptions) => ask(options).then((value) => value !== null),
    promptFor: (options: AskOptions & { input: { label: string; defaultValue: string } }) => ask(options),
    dialog,
  };
}

export function Onboarding({ onDone }: { onDone: (user: User) => void }) {
  const [nickname, setNickname] = React.useState("");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!nickname.trim()) return;
    setError("");
    setSaving(true);
    try {
      onDone(await apiRequest<User>("/api/auth/me", { method: "PATCH", body: JSON.stringify({ username: nickname.trim() }) }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save your nickname.");
      setSaving(false);
    }
  }

  return <main className="action-page">
    <section className="action-card">
      <Brand />
      <p className="welcome">ONE LAST STEP</p>
      <h2>What should we call you?</h2>
      <p className="action-message">This nickname appears across your workspace. You can change it any time from your profile.</p>
      <form onSubmit={handleSubmit}>
        <label htmlFor="onboarding-nickname">Nickname</label>
        <div className="input-wrap"><FieldIcon type="user" /><input id="onboarding-nickname" value={nickname} onChange={(event) => setNickname(event.target.value)} maxLength={60} placeholder="Your name or a nickname" autoFocus required /></div>
        <button className="submit-button action-button" type="submit" disabled={saving || !nickname.trim()}>{saving ? "Saving..." : "Continue"}<span aria-hidden="true">{saving ? "" : "\u2192"}</span></button>
        {error && <p className="form-message error-message" role="alert">{error}</p>}
      </form>
    </section>
  </main>;
}

export function ProfileDialog({ user, onClose, onSaved }: { user: User; onClose: () => void; onSaved: (user: User) => void }) {
  const [nickname, setNickname] = React.useState(user.username);
  const [phone, setPhone] = React.useState(user.phone ?? "");
  const [birthday, setBirthday] = React.useState(user.birthday ?? "");
  const [error, setError] = React.useState("");
  const [saving, setSaving] = React.useState(false);

  React.useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) { if (event.key === "Escape") onClose(); }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setSaving(true);
    try {
      onSaved(await apiRequest<User>("/api/auth/me", {
        method: "PATCH",
        body: JSON.stringify({ username: nickname.trim(), phone: phone.trim() || null, birthday: birthday || null }),
      }));
      onClose();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save your profile.");
      setSaving(false);
    }
  }

  return <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
    <section className="profile-dialog" role="dialog" aria-modal="true" aria-labelledby="profile-dialog-title" onMouseDown={(event) => event.stopPropagation()}>
      <button className="dialog-close" onClick={onClose} aria-label="Close">{"\u00d7"}</button>
      <p className="dialog-kicker">YOUR PROFILE</p><h2 id="profile-dialog-title">Profile</h2>
      <form onSubmit={handleSubmit}>
        <p className="profile-readonly"><span>Email</span><strong>{user.email}</strong></p>
        <label htmlFor="profile-nickname">Nickname</label>
        <div className="input-wrap"><FieldIcon type="user" /><input id="profile-nickname" value={nickname} onChange={(event) => setNickname(event.target.value)} maxLength={60} required /></div>
        <label className="field-label" htmlFor="profile-phone">Phone <i>optional</i></label>
        <div className="input-wrap"><input id="profile-phone" className="bare-input" value={phone} onChange={(event) => setPhone(event.target.value)} maxLength={30} placeholder="+61 400 000 000" /></div>
        <label className="field-label" htmlFor="profile-birthday">Birthday <i>optional</i></label>
        <div className="input-wrap"><input id="profile-birthday" className="bare-input" type="date" value={birthday} onChange={(event) => setBirthday(event.target.value)} max={new Date().toISOString().slice(0, 10)} /></div>
        <div className="ask-actions">
          <button type="button" className="ask-cancel" onClick={onClose}>Cancel</button>
          <button type="submit" className="ask-accept" disabled={saving || !nickname.trim()}>{saving ? "Saving..." : "Save changes"}</button>
        </div>
        {error && <p className="form-message error-message" role="alert">{error}</p>}
      </form>
    </section>
  </div>;
}

export function SettingsDialog({ onClose }: { onClose: () => void }) {
  const [activeTab, setActiveTab] = React.useState<"embedding" | "llm">("embedding");
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [detecting, setDetecting] = React.useState(false);
  const [testingEmbed, setTestingEmbed] = React.useState(false);
  const [testingChat, setTestingChat] = React.useState(false);
  const [testResult, setTestResult] = React.useState<TestEmbeddingResult | null>(null);
  const [chatResult, setChatResult] = React.useState<TestChatResult | null>(null);
  const [saveSuccess, setSaveSuccess] = React.useState(false);
  const [error, setError] = React.useState("");

  // Embedding state (only ollama and online)
  const [embedProvider, setEmbedProvider] = React.useState<"ollama" | "online">("ollama");
  const [embedBaseUrl, setEmbedBaseUrl] = React.useState("http://localhost:11434");
  const [embedModel, setEmbedModel] = React.useState("nomic-embed-text");
  const [embedDimension, setEmbedDimension] = React.useState(768);
  const [embedApiKey, setEmbedApiKey] = React.useState("");
  const [detectedModels, setDetectedModels] = React.useState<string[]>([]);
  const [embedTestPrompt, setEmbedTestPrompt] = React.useState("Knowledge Hub vector search test query");

  // LLM state (only ollama and online)
  const [llmProvider, setLlmProvider] = React.useState<"ollama" | "online">("ollama");
  const [llmBaseUrl, setLlmBaseUrl] = React.useState("http://localhost:11434");
  const [llmModel, setLlmModel] = React.useState("llama3.2");
  const [llmApiKey, setLlmApiKey] = React.useState("");
  const [llmTestPrompt, setLlmTestPrompt] = React.useState("Respond with a short greeting and confirm Knowledge Hub LLM is connected.");

  React.useEffect(() => {
    function closeOnEscape(event: KeyboardEvent) { if (event.key === "Escape") onClose(); }
    document.addEventListener("keydown", closeOnEscape);
    return () => document.removeEventListener("keydown", closeOnEscape);
  }, [onClose]);

  React.useEffect(() => {
    apiRequest<UserSettings>("/api/settings")
      .then((settings) => {
        if (settings) {
          const eProv = (settings.embedding_provider === "online" || settings.embedding_provider === "openai" || settings.embedding_provider === "custom")
            ? "online"
            : "ollama";
          setEmbedProvider(eProv);
          setEmbedBaseUrl(settings.embedding_base_url || (eProv === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"));
          setEmbedModel(settings.embedding_model || (eProv === "ollama" ? "nomic-embed-text" : "text-embedding-3-small"));
          setEmbedDimension(settings.embedding_dimension || (eProv === "ollama" ? 768 : 1536));
          setEmbedApiKey(settings.embedding_api_key || "");

          const lProv = (settings.chat_provider === "online" || settings.chat_provider === "openai" || settings.chat_provider === "custom")
            ? "online"
            : "ollama";
          setLlmProvider(lProv);
          setLlmBaseUrl(settings.chat_base_url || (lProv === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"));
          setLlmModel(settings.chat_model || (lProv === "ollama" ? "llama3.2" : "gpt-4o"));
          setLlmApiKey(settings.chat_api_key || "");
        }
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Unable to load settings.");
      })
      .finally(() => setLoading(false));
  }, []);

  function handleEmbedProviderChange(next: "ollama" | "online") {
    setEmbedProvider(next);
    setTestResult(null);
    if (next === "ollama") {
      if (!embedBaseUrl || embedBaseUrl.includes("openai.com")) setEmbedBaseUrl("http://localhost:11434");
      if (!embedModel || embedModel.includes("text-embedding")) setEmbedModel("nomic-embed-text");
      if (embedDimension === 1536 || embedDimension === 3072) setEmbedDimension(768);
    } else {
      if (!embedBaseUrl || embedBaseUrl.includes("localhost")) setEmbedBaseUrl("https://api.openai.com/v1");
      if (!embedModel || embedModel.includes("nomic") || embedModel.includes("bge")) setEmbedModel("text-embedding-3-small");
      if (embedDimension === 768 || embedDimension === 1024 || embedDimension === 384) setEmbedDimension(1536);
    }
  }

  function handleLlmProviderChange(next: "ollama" | "online") {
    setLlmProvider(next);
    setChatResult(null);
    if (next === "ollama") {
      if (!llmBaseUrl || llmBaseUrl.includes("openai.com")) setLlmBaseUrl("http://localhost:11434");
      if (!llmModel || llmModel.includes("gpt")) setLlmModel("llama3.2");
    } else {
      if (!llmBaseUrl || llmBaseUrl.includes("localhost")) setLlmBaseUrl("https://api.openai.com/v1");
      if (!llmModel || llmModel.includes("llama")) setLlmModel("gpt-4o");
    }
  }

  async function runEmbeddingTest(promptText?: string) {
    setDetecting(true);
    setTestingEmbed(true);
    setTestResult(null);
    setError("");
    try {
      const res = await apiRequest<TestEmbeddingResult>("/api/settings/test-embedding", {
        method: "POST",
        body: JSON.stringify({
          provider: embedProvider,
          base_url: embedBaseUrl.trim(),
          model: embedModel.trim(),
          dimension: Number(embedDimension) || 768,
          api_key: embedApiKey.trim(),
          test_prompt: promptText !== undefined ? promptText : embedTestPrompt.trim(),
        }),
      });
      setTestResult(res);
      if (res.available_models && res.available_models.length > 0) {
        setDetectedModels(res.available_models);
      }
      if (res.detected_dimension) {
        setEmbedDimension(res.detected_dimension);
      }
    } catch (err) {
      setTestResult({
        success: false,
        message: err instanceof Error ? err.message : "Test request failed.",
        raw_output: err instanceof Error ? err.message : "Test request failed.",
      });
    } finally {
      setDetecting(false);
      setTestingEmbed(false);
    }
  }

  async function runChatTest() {
    setTestingChat(true);
    setChatResult(null);
    setError("");
    try {
      const res = await apiRequest<TestChatResult>("/api/settings/test-chat", {
        method: "POST",
        body: JSON.stringify({
          provider: llmProvider,
          base_url: llmBaseUrl.trim(),
          model: llmModel.trim(),
          prompt: llmTestPrompt.trim(),
          api_key: llmApiKey.trim(),
        }),
      });
      setChatResult(res);
    } catch (err) {
      setChatResult({
        success: false,
        message: err instanceof Error ? err.message : "Chat test failed.",
        raw_output: err instanceof Error ? err.message : "Chat test failed.",
      });
    } finally {
      setTestingChat(false);
    }
  }

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setSaveSuccess(false);
    try {
      await apiRequest<UserSettings>("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({
          embedding_provider: embedProvider,
          embedding_base_url: embedBaseUrl.trim(),
          embedding_model: embedModel.trim(),
          embedding_dimension: Number(embedDimension),
          embedding_api_key: embedApiKey.trim(),
          chat_provider: llmProvider,
          chat_base_url: llmBaseUrl.trim(),
          chat_model: llmModel.trim(),
          chat_api_key: llmApiKey.trim(),
        }),
      });
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save settings.");
    } finally {
      setSaving(false);
    }
  }

  function getEmbedStatusHeader(res: TestEmbeddingResult) {
    if (!res.success) return "Connection Failed";
    if (res.detected_dimension !== undefined) {
      return res.dimension_match ? "Connection Successful" : "Dimension Mismatch";
    }
    if (res.available_models && res.available_models.length > 0) {
      return "Ollama Connected (Models Found)";
    }
    return "Connection Successful";
  }

  return <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
    <section
      className="settings-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="settings-modal-title"
      onMouseDown={(e) => e.stopPropagation()}
    >
      <button className="dialog-close" onClick={onClose} aria-label="Close">x</button>

      {/* Left Sidebar inside dialog */}
      <aside className="settings-modal-sidebar">
        <div className="modal-sidebar-header">
          <h2 id="settings-modal-title">Settings</h2>
          <span>Preferences</span>
        </div>
        <nav className="modal-sidebar-nav" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "embedding"}
            className={`modal-nav-item ${activeTab === "embedding" ? "active" : ""}`}
            onClick={() => setActiveTab("embedding")}
          >
            <div className="nav-text">
              <strong>Embedding</strong>
              <small>Vector Models</small>
            </div>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "llm"}
            className={`modal-nav-item ${activeTab === "llm" ? "active" : ""}`}
            onClick={() => setActiveTab("llm")}
          >
            <div className="nav-text">
              <strong>LLM</strong>
              <small>Chat Models</small>
            </div>
          </button>
        </nav>
      </aside>

      {/* Right Content Panel */}
      <div className="settings-modal-content">
        {loading ? (
          <div className="settings-loading">Loading settings...</div>
        ) : (
          <form onSubmit={handleSave} className="modal-form">
            {activeTab === "embedding" ? (
              <>
                <div className="modal-tab-header">
                  <h3>Embedding Model</h3>
                  <p>Configure text embedding provider and dimensionality for pgvector search.</p>
                </div>

                <div className="provider-segmented">
                  <button
                    type="button"
                    className={`provider-seg-btn ${embedProvider === "ollama" ? "active" : ""}`}
                    onClick={() => handleEmbedProviderChange("ollama")}
                  >
                    Ollama (Local)
                  </button>
                  <button
                    type="button"
                    className={`provider-seg-btn ${embedProvider === "online" ? "active" : ""}`}
                    onClick={() => handleEmbedProviderChange("online")}
                  >
                    Online Model
                  </button>
                </div>

                <div className="modal-field">
                  <label htmlFor="embed-base-url">
                    {embedProvider === "ollama" ? "Ollama Base URL" : "API Base URL"}
                  </label>
                  <input
                    id="embed-base-url"
                    className="modal-input"
                    value={embedBaseUrl}
                    onChange={(e) => setEmbedBaseUrl(e.target.value)}
                    placeholder={embedProvider === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"}
                    required
                  />
                  {embedProvider === "ollama" && (
                    <small className="modal-hint">
                      Default: http://localhost:11434 (use host.docker.internal if backend is in Docker)
                    </small>
                  )}
                </div>

                {embedProvider === "online" && (
                  <div className="modal-field">
                    <label htmlFor="embed-api-key">API Key</label>
                    <input
                      id="embed-api-key"
                      className="modal-input"
                      type="password"
                      value={embedApiKey}
                      onChange={(e) => setEmbedApiKey(e.target.value)}
                      placeholder="sk-..."
                    />
                  </div>
                )}

                <div className="modal-field">
                  <div className="field-top-row">
                    <label htmlFor="embed-model-name">Model Name</label>
                    {embedProvider === "ollama" && (
                      <button
                        type="button"
                        className="detect-btn"
                        onClick={() => runEmbeddingTest()}
                        disabled={detecting || !embedBaseUrl.trim()}
                        title="Detect Ollama models and auto-verify dimensions"
                      >
                        {detecting ? "Detecting..." : "Detect"}
                      </button>
                    )}
                  </div>
                  <input
                    id="embed-model-name"
                    className="modal-input"
                    value={embedModel}
                    onChange={(e) => setEmbedModel(e.target.value)}
                    placeholder={embedProvider === "ollama" ? "nomic-embed-text" : "text-embedding-004"}
                    required
                  />
                </div>

                {embedProvider === "ollama" && detectedModels.length > 0 && (
                  <div className="detected-models-box">
                    <span>Detected in Ollama:</span>
                    <div className="detected-tags">
                      {detectedModels.map((m) => (
                        <button
                          key={m}
                          type="button"
                          className={`detected-tag ${embedModel === m ? "active" : ""}`}
                          onClick={() => setEmbedModel(m)}
                        >
                          {m}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="modal-field">
                  <label htmlFor="embed-dimension">Vector Dimension</label>
                  <input
                    id="embed-dimension"
                    className="modal-input"
                    type="number"
                    min="1"
                    max="16384"
                    value={embedDimension}
                    onChange={(e) => setEmbedDimension(Number(e.target.value))}
                    required
                  />
                  <small className="modal-hint">
                    Vector index length (e.g. 768 for nomic, 1024 for bge, 1536 for OpenAI)
                  </small>
                </div>

                {/* Dedicated Test Section & Output Console */}
                <div className="test-section">
                  <div className="test-section-header">
                    <h4>Test Model &amp; Live Output</h4>
                    <button
                      type="button"
                      className="test-run-btn"
                      onClick={() => runEmbeddingTest()}
                      disabled={testingEmbed || !embedModel.trim() || !embedBaseUrl.trim()}
                    >
                      {testingEmbed ? "Running Test..." : "Run Embedding Test"}
                    </button>
                  </div>
                  <div className="modal-field">
                    <label htmlFor="embed-test-prompt">Test Input Text</label>
                    <input
                      id="embed-test-prompt"
                      className="modal-input modal-input-sm"
                      value={embedTestPrompt}
                      onChange={(e) => setEmbedTestPrompt(e.target.value)}
                      placeholder="Enter sample query to test embedding vector..."
                    />
                  </div>

                  {testResult && (
                    <div className="test-console">
                      <div className="test-console-top">
                        <div className="console-title">
                          {getEmbedStatusHeader(testResult)}
                        </div>
                        <div className="console-badges">
                          {testResult.latency_ms !== undefined && (
                            <span className="console-badge info">{testResult.latency_ms}ms</span>
                          )}
                          {testResult.detected_dimension !== undefined && (
                            <span className={`console-badge ${testResult.dimension_match ? "success" : "warning"}`}>
                              {testResult.detected_dimension}d {testResult.dimension_match ? "MATCH" : "MISMATCH"}
                            </span>
                          )}
                          {!testResult.success && (
                            <span className="console-badge error">ERROR</span>
                          )}
                        </div>
                      </div>
                      <pre className="console-body">
                        {testResult.raw_output || testResult.message}
                      </pre>
                      {testResult.detected_dimension && !testResult.dimension_match && (
                        <div className="console-actions">
                          <button
                            type="button"
                            className="autofix-btn"
                            onClick={() => {
                              setEmbedDimension(testResult.detected_dimension!);
                              setTestResult({ ...testResult, dimension_match: true });
                            }}
                          >
                            Auto-set Dimension to {testResult.detected_dimension}
                          </button>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              </>
            ) : (
              <>
                <div className="modal-tab-header">
                  <h3>LLM / Chat Model</h3>
                  <p>Configure the generation model used by your workspace AI agents.</p>
                </div>

                <div className="provider-segmented">
                  <button
                    type="button"
                    className={`provider-seg-btn ${llmProvider === "ollama" ? "active" : ""}`}
                    onClick={() => handleLlmProviderChange("ollama")}
                  >
                    Ollama (Local)
                  </button>
                  <button
                    type="button"
                    className={`provider-seg-btn ${llmProvider === "online" ? "active" : ""}`}
                    onClick={() => handleLlmProviderChange("online")}
                  >
                    Online Model
                  </button>
                </div>

                <div className="modal-field">
                  <label htmlFor="llm-base-url">
                    {llmProvider === "ollama" ? "Ollama Base URL" : "API Base URL"}
                  </label>
                  <input
                    id="llm-base-url"
                    className="modal-input"
                    value={llmBaseUrl}
                    onChange={(e) => setLlmBaseUrl(e.target.value)}
                    placeholder={llmProvider === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"}
                    required
                  />
                </div>

                {llmProvider === "online" && (
                  <div className="modal-field">
                    <label htmlFor="llm-api-key">API Key</label>
                    <input
                      id="llm-api-key"
                      className="modal-input"
                      type="password"
                      value={llmApiKey}
                      onChange={(e) => setLlmApiKey(e.target.value)}
                      placeholder="sk-..."
                    />
                  </div>
                )}

                <div className="modal-field">
                  <label htmlFor="llm-model-name">Model Name</label>
                  <input
                    id="llm-model-name"
                    className="modal-input"
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    placeholder={llmProvider === "ollama" ? "llama3.2" : "gpt-4o"}
                    required
                  />
                </div>

                {/* Dedicated Test Section & Output Console for LLM */}
                <div className="test-section">
                  <div className="test-section-header">
                    <h4>Test LLM &amp; Live Output</h4>
                    <button
                      type="button"
                      className="test-run-btn"
                      onClick={runChatTest}
                      disabled={testingChat || !llmModel.trim() || !llmBaseUrl.trim()}
                    >
                      {testingChat ? "Generating..." : "Run Chat Test"}
                    </button>
                  </div>
                  <div className="modal-field">
                    <label htmlFor="llm-test-prompt">Test Prompt</label>
                    <input
                      id="llm-test-prompt"
                      className="modal-input modal-input-sm"
                      value={llmTestPrompt}
                      onChange={(e) => setLlmTestPrompt(e.target.value)}
                      placeholder="Enter a prompt to test LLM generation..."
                    />
                  </div>

                  {chatResult && (
                    <div className="test-console">
                      <div className="test-console-top">
                        <div className="console-title">
                          {chatResult.success ? "LLM Generation Successful" : "Generation Failed"}
                        </div>
                        <div className="console-badges">
                          {chatResult.latency_ms !== undefined && (
                            <span className="console-badge info">{chatResult.latency_ms}ms</span>
                          )}
                          <span className={`console-badge ${chatResult.success ? "success" : "error"}`}>
                            {chatResult.success ? "OK" : "ERROR"}
                          </span>
                        </div>
                      </div>
                      <pre className="console-body">
                        {chatResult.raw_output || chatResult.message}
                      </pre>
                    </div>
                  )}
                </div>
              </>
            )}

            <div className="modal-actions-footer">
              <div className="footer-status-text">
                {saveSuccess && <span className="save-indicator">Settings saved successfully.</span>}
                {error && <span className="error-indicator">{error}</span>}
              </div>
              <button type="submit" className="modal-save-btn" disabled={saving}>
                {saving ? "Saving..." : "Save Settings"}
              </button>
            </div>
          </form>
        )}
      </div>
    </section>
  </div>;
}

export const SettingsSidebar = SettingsDialog;

export function RippleButton({ children, ...props }: React.ComponentProps<"button">) {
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

const rootElement = document.getElementById("root");
if (rootElement) ReactDOM.createRoot(rootElement).render(<React.StrictMode><App /></React.StrictMode>);
