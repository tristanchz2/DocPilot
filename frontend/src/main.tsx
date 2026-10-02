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
  const [activeTab, setActiveTab] = React.useState("All");
  const [gridView, setGridView] = React.useState(true);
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
  const [collections, setCollections] = React.useState<Collection[]>([]);
  const [collectionsLoading, setCollectionsLoading] = React.useState(true);
  const [openCollectionId, setOpenCollectionId] = React.useState<number | null>(null);
  const [collectTarget, setCollectTarget] = React.useState<Project | null>(null);
  const [newCollectionTitle, setNewCollectionTitle] = React.useState("");
  const [selectMode, setSelectMode] = React.useState(false);
  const [selectedIds, setSelectedIds] = React.useState<number[]>([]);
  const { confirm, promptFor, dialog: askDialog } = useAskDialog();
  const [showProfile, setShowProfile] = React.useState(false);
  const [showSettings, setShowSettings] = React.useState(false);
  const tabs = ["All", "Collections", "Archive"];
  const openCollection = collections.find((collection) => collection.id === openCollectionId) ?? null;
  const activeSort = SORT_OPTIONS.find((option) => option.id === sortId) ?? SORT_OPTIONS[0];
  const searchTerm = searchQuery.trim().toLowerCase();
  const matchedProjects = [...(searchTerm ? projects.filter((project) => project.title.toLowerCase().includes(searchTerm)) : projects)].sort(activeSort.compare);
  const visibleProjects = matchedProjects.filter((project) => !project.is_archived);
  const archivedProjects = matchedProjects.filter((project) => project.is_archived);
  const activeProjectIds = new Set(projects.filter((project) => !project.is_archived).map((project) => project.id));
  const pinnedProjects = visibleProjects.filter((project) => project.is_pinned);
  const recentProjects = visibleProjects.filter((project) => !project.is_pinned);
  const selectableProjects = activeTab === "Archive"
    ? archivedProjects
    : activeTab === "Collections"
      ? (openCollection ? visibleProjects.filter((project) => openCollection.project_ids.includes(project.id)) : [])
      : visibleProjects;
  const allSelected = selectableProjects.length > 0 && selectableProjects.every((project) => selectedIds.includes(project.id));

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
    apiRequest<Collection[]>("/api/collections")
      .then((items) => { if (!cancelled) setCollections(items); })
      .catch((reason) => { if (!cancelled) setProjectError(reason instanceof Error ? reason.message : "Unable to load collections."); })
      .finally(() => { if (!cancelled) setCollectionsLoading(false); });
    return () => { cancelled = true; };
  }, []);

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
      setCollections((current) => current.map((collection) => ({ ...collection, project_ids: collection.project_ids.filter((id) => id !== project.id) })));
      if (selectedProject?.id === project.id) {
        setSelectedProject(null);
        navigate(urls.dashboard());
      }
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to delete the project.");
    }
  }

  async function addCollection(title: string, project: Project | null) {
    setProjectError("");
    try {
      const collection = await apiRequest<Collection>("/api/collections", { method: "POST", body: JSON.stringify({ title }) });
      const withProject = project
        ? await apiRequest<Collection>(`/api/collections/${collection.id}/projects`, { method: "POST", body: JSON.stringify({ project_id: project.id }) })
        : collection;
      setCollections((current) => [withProject, ...current]);
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to create the collection.");
    }
  }

  async function toggleProjectInCollection(collection: Collection, project: Project) {
    setProjectError("");
    const inside = collection.project_ids.includes(project.id);
    try {
      const updated = inside
        ? await apiRequest<Collection>(`/api/collections/${collection.id}/projects/${project.id}`, { method: "DELETE" })
        : await apiRequest<Collection>(`/api/collections/${collection.id}/projects`, { method: "POST", body: JSON.stringify({ project_id: project.id }) });
      setCollections((current) => current.map((item) => (item.id === updated.id ? updated : item)));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to update the collection.");
    }
  }

  async function renameCollection(collection: Collection) {
    const title = await promptFor({ kicker: "RENAME", title: "Rename collection", confirmLabel: "Save", input: { label: "Collection name", defaultValue: collection.title } });
    if (title === null || !title.trim()) return;
    setProjectError("");
    try {
      const updated = await apiRequest<Collection>(`/api/collections/${collection.id}`, { method: "PATCH", body: JSON.stringify({ title: title.trim() }) });
      setCollections((current) => current.map((item) => (item.id === updated.id ? updated : item)));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to rename the collection.");
    }
  }

  async function removeCollection(collection: Collection) {
    const confirmed = await confirm({ kicker: "DELETE COLLECTION", title: `Delete “${collection.title}”?`, message: "The projects inside stay in your workspace.", confirmLabel: "Delete", danger: true });
    if (!confirmed) return;
    setProjectError("");
    try {
      await apiRequest<void>(`/api/collections/${collection.id}`, { method: "DELETE" });
      setCollections((current) => current.filter((item) => item.id !== collection.id));
      setOpenCollectionId((current) => (current === collection.id ? null : current));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to delete the collection.");
    }
  }

  function submitNewCollection() {
    const title = newCollectionTitle.trim();
    if (!title) return;
    addCollection(title, collectTarget);
    setNewCollectionTitle("");
  }

  function exitSelectMode() {
    setSelectMode(false);
    setSelectedIds([]);
  }

  function toggleSelected(projectId: number) {
    setSelectedIds((current) => (current.includes(projectId) ? current.filter((id) => id !== projectId) : [...current, projectId]));
  }

  function toggleSelectAll() {
    setSelectedIds(allSelected ? [] : selectableProjects.map((project) => project.id));
  }

  async function archiveSelected(archived: boolean) {
    setProjectError("");
    const body = JSON.stringify(archived ? { is_archived: true, is_pinned: false } : { is_archived: false });
    const results = await Promise.allSettled(
      selectedIds.map((id) => apiRequest<Project>(`/api/projects/${id}`, { method: "PATCH", body })),
    );
    const updated = results.flatMap((result) => (result.status === "fulfilled" ? [result.value] : []));
    setProjects((current) => current.map((item) => updated.find((project) => project.id === item.id) ?? item));
    reportBulkFailures(results.length - updated.length, archived ? "archived" : "restored");
    exitSelectMode();
  }

  async function deleteSelected() {
    const count = selectedIds.length;
    const confirmed = await confirm({ kicker: "DELETE PROJECTS", title: `Delete ${count} project${count === 1 ? "" : "s"}?`, message: "This cannot be undone.", confirmLabel: "Delete", danger: true });
    if (!confirmed) return;
    setProjectError("");
    const results = await Promise.allSettled(
      selectedIds.map(async (id) => {
        await apiRequest<void>(`/api/projects/${id}`, { method: "DELETE" });
        return id;
      }),
    );
    const deleted = results.flatMap((result) => (result.status === "fulfilled" ? [result.value] : []));
    setProjects((current) => current.filter((project) => !deleted.includes(project.id)));
    setCollections((current) => current.map((collection) => ({ ...collection, project_ids: collection.project_ids.filter((id) => !deleted.includes(id)) })));
    reportBulkFailures(results.length - deleted.length, "deleted");
    exitSelectMode();
  }

  function reportBulkFailures(failed: number, action: string) {
    if (failed) setProjectError(`${failed} project${failed === 1 ? "" : "s"} could not be ${action}.`);
  }

  async function toggleProjectArchive(project: Project) {
    setProjectError("");
    try {
      const updated = await apiRequest<Project>(`/api/projects/${project.id}`, {
        method: "PATCH",
        body: JSON.stringify(project.is_archived ? { is_archived: false } : { is_archived: true, is_pinned: false }),
      });
      setProjects((current) => current.map((item) => (item.id === updated.id ? updated : item)));
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to archive the project.");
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
    const selected = selectedIds.includes(project.id);
    return <article className={`recent-card project-card ${project.is_pinned ? "pinned" : ""} ${selectMode ? "selectable" : ""} ${selected ? "selected" : ""}`} key={project.id}>
      <div className="recent-card-top"><span className="mini-book">AI</span>{selectMode ? <span className={`select-mark ${selected ? "on" : ""}`} aria-hidden="true">{selected ? "\u2713" : ""}</span> : <div className="project-card-actions">{project.is_archived ? <button className="restore" onClick={() => toggleProjectArchive(project)}>Restore</button> : <><button className="collect" onClick={() => setCollectTarget(project)}>Collect</button><button className={project.is_pinned ? "pin active" : "pin"} onClick={() => toggleProjectPin(project)}>{project.is_pinned ? "Unpin" : "Pin"}</button><button className="archive" onClick={() => toggleProjectArchive(project)}>Archive</button></>}<button className="delete" onClick={() => removeProject(project)}>Delete</button></div>}</div>
      {selectMode
        ? <button className="project-card-open" role="checkbox" aria-checked={selected} onClick={() => toggleSelected(project.id)}><h3>{project.title}</h3><p>Updated {formatProjectDate(project.updated_at)}</p></button>
        : <button className="project-card-open" onClick={() => openProject(project.id)}><h3>{project.title}</h3><p>Updated {formatProjectDate(project.updated_at)}</p></button>}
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
        <div className="dashboard-tabs" role="tablist">{tabs.map((tab) => <button key={tab} role="tab" aria-selected={activeTab === tab} className={activeTab === tab ? "active" : ""} onClick={() => { setActiveTab(tab); setSelectedIds([]); }}>{tab === "Archive" && <span>{"\u25a3"}</span>}{tab}</button>)}</div>
        <div className="view-tools"><div className={`dashboard-search ${searchOpen ? "open" : ""}`}><button className="icon-button" aria-label={searchOpen ? "Close search" : "Open search"} aria-expanded={searchOpen} onClick={() => (searchOpen ? closeSearch() : setSearchOpen(true))}>{"\u2315"}</button><input ref={searchInput} value={searchQuery} tabIndex={searchOpen ? 0 : -1} aria-label="Search projects" placeholder="Search projects" onChange={(event) => setSearchQuery(event.target.value)} onKeyDown={(event) => { if (event.key === "Escape") closeSearch(); }} onBlur={() => { if (!searchQuery.trim()) setSearchOpen(false); }} />{searchQuery && <button className="search-clear" aria-label="Clear search" onClick={() => { setSearchQuery(""); searchInput.current?.focus(); }}>{"\u00d7"}</button>}</div><div className="view-toggle"><button className={gridView ? "active" : ""} onClick={() => setGridView(true)} aria-label="Grid view">{"\u25a6"}</button><button className={!gridView ? "active" : ""} onClick={() => setGridView(false)} aria-label="List view">{"\u2630"}</button></div><button className={selectMode ? "select-toggle active" : "select-toggle"} aria-pressed={selectMode} onClick={() => (selectMode ? exitSelectMode() : setSelectMode(true))}>{selectMode ? "Cancel" : "Select"}</button><div ref={sortMenu} className={`sort-menu ${sortOpen ? "open" : ""}`}><button className="sort-button" aria-haspopup="menu" aria-expanded={sortOpen} onClick={() => setSortOpen((open) => !open)}>{activeSort.label} <span>{"\u25be"}</span></button>{sortOpen && <ul className="sort-options" role="menu">{SORT_OPTIONS.map((option) => <li key={option.id}><button role="menuitemradio" aria-checked={option.id === sortId} className={option.id === sortId ? "active" : ""} onClick={() => { setSortId(option.id); setSortOpen(false); }}>{option.label}</button></li>)}</ul>}</div><RippleButton className="create-button" onClick={createNewProject}><span>+</span> Create new</RippleButton></div>
      </div>

      {activeTab === "All" ? <><section className="dashboard-section priority-section"><div className="section-heading"><h2>Pinned</h2></div>{pinnedProjects.length ? <div className="priority-grid">{pinnedProjects.map(projectCard)}</div> : <div className="priority-empty"><span>{"\u2605"}</span><p>No pinned projects</p></div>}</section><section className="dashboard-section recent-section">
        <div className="section-heading"><h2>My Knowledge Base</h2></div>
        {projectError && <p className="project-error" role="alert">{projectError}</p>}
        <div className={`recent-grid ${gridView ? "" : "project-list-view"}`}>
          {!searchTerm && <button className="new-space" onClick={createNewProject}><span>+</span><strong>Create new knowledge base</strong><small>Upload sources and ask your experts</small></button>}
          {projectsLoading ? <div className="projects-loading">Loading projects...</div> : recentProjects.map(projectCard)}
        </div>
        {searchTerm && !projectsLoading && !visibleProjects.length && <div className="search-empty"><span>{"\u2315"}</span><p>No projects match “{searchQuery.trim()}”</p></div>}
      </section></> : activeTab === "Collections" ? <section className="dashboard-section collections-section">
        {openCollection ? <>
          <div className="collection-topline">
            <button className="collection-back" onClick={() => setOpenCollectionId(null)}><span aria-hidden="true">{"\u2190"}</span>All collections</button>
            <h2>{openCollection.title}</h2>
            <span className="collection-count">{openCollection.project_ids.filter((id) => activeProjectIds.has(id)).length} project{openCollection.project_ids.filter((id) => activeProjectIds.has(id)).length === 1 ? "" : "s"}</span>
            <button className="collection-rename" onClick={() => renameCollection(openCollection)}>Rename</button>
          </div>
          {visibleProjects.some((project) => openCollection.project_ids.includes(project.id)) ? <div className={`recent-grid ${gridView ? "" : "project-list-view"}`}>{visibleProjects.filter((project) => openCollection.project_ids.includes(project.id)).map(projectCard)}</div>
            : <div className="collection-empty"><span>{"\u25eb"}</span><strong>This collection is empty</strong><p>Use Collect on any project card to add it here.</p></div>}
        </> : <>
          <div className="section-heading"><h2>Collections</h2></div>
          {collectionsLoading ? <div className="projects-loading">Loading collections...</div> : <div className="recent-grid collection-grid">
            <button className="new-space" onClick={() => addCollection("Untitled collection", null)}><span>+</span><strong>Create new collection</strong><small>Group related projects together</small></button>
            {collections.map((collection) => <article className="collection-card" key={collection.id}>
              <button className="collection-open" onClick={() => setOpenCollectionId(collection.id)}>
                <span className="collection-mark">{"\u25eb"}</span>
                <h3>{collection.title}</h3>
                <p>{collection.project_ids.filter((id) => activeProjectIds.has(id)).length} project{collection.project_ids.filter((id) => activeProjectIds.has(id)).length === 1 ? "" : "s"}</p>
              </button>
              <button className="collection-delete" onClick={() => removeCollection(collection)} aria-label={`Delete ${collection.title}`}>{"\u00d7"}</button>
            </article>)}
          </div>}
        </>}
      </section> : <section className="dashboard-section archive-section">
        <div className="section-heading"><h2>Archive</h2></div>
        {projectsLoading ? <div className="projects-loading">Loading projects...</div>
          : archivedProjects.length ? <div className={`recent-grid ${gridView ? "" : "project-list-view"}`}>{archivedProjects.map(projectCard)}</div>
          : <section className="empty-library"><span>{"\u25a3"}</span><h2>No archived projects</h2><p>Use Archive on any project card to move it out of your workspace without deleting it.</p></section>}
      </section>}
    </div>

    {selectMode && <div className="bulk-bar" role="region" aria-label="Bulk actions">
      <span className="bulk-count">{selectedIds.length} selected</span>
      <button className="bulk-all" onClick={toggleSelectAll}>{allSelected ? "Clear selection" : "Select all"}</button>
      <span className="bulk-spacer" />
      {activeTab === "Archive"
        ? <button className="restore" disabled={!selectedIds.length} onClick={() => archiveSelected(false)}>Restore</button>
        : <button className="archive" disabled={!selectedIds.length} onClick={() => archiveSelected(true)}>Archive</button>}
      <button className="delete" disabled={!selectedIds.length} onClick={deleteSelected}>Delete</button>
      <button className="bulk-done" onClick={exitSelectMode}>Done</button>
    </div>}

    {askDialog}

    {showProfile && <ProfileDialog user={user} onClose={() => setShowProfile(false)} onSaved={(updated) => onUserUpdated?.(updated)} />}
    {showSettings && <SettingsDialog onClose={() => setShowSettings(false)} />}

    {collectTarget && <div className="dialog-backdrop" role="presentation" onMouseDown={() => setCollectTarget(null)}><section className="collect-dialog" role="dialog" aria-modal="true" aria-labelledby="collect-dialog-title" onMouseDown={(event) => event.stopPropagation()}>
      <button className="dialog-close" onClick={() => setCollectTarget(null)} aria-label="Close">{"\u00d7"}</button>
      <p className="dialog-kicker">ORGANISE</p><h2 id="collect-dialog-title">Add to a collection</h2><p>Choose which collections “{collectTarget.title}” belongs to.</p>
      {collections.length ? <ul className="collect-list">{collections.map((collection) => {
        const inside = collection.project_ids.includes(collectTarget.id);
        return <li key={collection.id}><button className={inside ? "active" : ""} aria-pressed={inside} onClick={() => toggleProjectInCollection(collection, collectTarget)}>
          <span className="collect-mark">{inside ? "\u2713" : "+"}</span>
          <div><strong>{collection.title}</strong><small>{collection.project_ids.filter((id) => activeProjectIds.has(id)).length} project{collection.project_ids.filter((id) => activeProjectIds.has(id)).length === 1 ? "" : "s"}</small></div>
        </button></li>;
      })}</ul> : <p className="collect-none">No collections yet. Name your first one below.</p>}
      <div className="url-row"><input value={newCollectionTitle} onChange={(event) => setNewCollectionTitle(event.target.value)} onKeyDown={(event) => { if (event.key === "Enter") submitNewCollection(); }} placeholder="New collection name" aria-label="New collection name" /><button onClick={submitNewCollection}>Create</button></div>
    </section></div>}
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
type ChatMessage = { id: number; role: "user" | "assistant"; text: string };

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
  const [sourceQuery, setSourceQuery] = React.useState("");
  const [message, setMessage] = React.useState("");
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [savedOutputs, setSavedOutputs] = React.useState<ChatMessage[]>([]);
  const [showSettings, setShowSettings] = React.useState(false);
  const { confirm, dialog: askDialog } = useAskDialog();
  const [sourceUrl, setSourceUrl] = React.useState("");
  const [panelWidths, setPanelWidths] = React.useState({ right: 360 });
  const [activeChunkFile, setActiveChunkFile] = React.useState<ProjectSource | null>(null);
  const fileInput = React.useRef<HTMLInputElement>(null);
  const projectGrid = React.useRef<HTMLDivElement>(null);
  const savedTitle = React.useRef(project.title);

  const filteredSources = sources.filter((source) => source.name.toLowerCase().includes(sourceQuery.toLowerCase()));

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
  }

  async function removeSource(source: ProjectSource) {
    const confirmed = await confirm({ kicker: "REMOVE SOURCE", title: `Remove “${source.name}”?`, message: "The file stays on your computer.", confirmLabel: "Remove", danger: true });
    if (!confirmed) return;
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

  function sendMessage() {
    const prompt = message.trim();
    if (!prompt) return;
    const grounding = sources.length ? `I’ll ground the response in your ${sources.length} selected source${sources.length === 1 ? "" : "s"}.` : "Add a source if you want the answer grounded in your own material.";
    const response: ChatMessage = { id: Date.now() + 1, role: "assistant", text: `Academic, Requirement, and Enterprise review requested. ${grounding}` };
    setMessages((current) => [
      ...current,
      { id: Date.now(), role: "user", text: prompt },
      response,
    ]);
    setSavedOutputs((current) => [...current, response]);
    setMessage("");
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
                    <article className={`chat-message ${item.role}`} key={item.id}>
                      <span>{item.role === "assistant" ? "EA" : user.username.charAt(0).toUpperCase()}</span>
                      <p>{item.text}</p>
                    </article>
                  ))}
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
                onChange={(event) => setMessage(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    sendMessage();
                  }
                }}
                placeholder="Ask your expert team..."
              />
              <div className="composer-meta">
                <span>{sources.length} source{sources.length === 1 ? "" : "s"}</span>
                <span>·</span>
                <span>3 experts</span>
              </div>
              <button onClick={sendMessage} disabled={!message.trim()} aria-label="Send message">↑</button>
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

          <div
            className="fs-body"
            onDragOver={(e) => { e.preventDefault(); }}
            onDrop={(e) => {
              e.preventDefault();
              addFiles(e.dataTransfer.files);
            }}
          >
            {filteredSources.length ? (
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
                      {source.meta}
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
        onClose={() => setActiveChunkFile(null)}
      />
    )}
    {askDialog}
    <input ref={fileInput} className="hidden-file" type="file" multiple accept=".pdf,.doc,.docx,.txt,.md,.csv" onChange={(event) => addFiles(event.target.files)} />
  </main>;
}

export function ChunkViewerDialog({
  file,
  onClose,
}: {
  file: ProjectSource;
  onClose: () => void;
}) {
  const isMd = file.name.toLowerCase().endsWith(".md") || file.name.toLowerCase().endsWith(".markdown");
  const [loading, setLoading] = React.useState(isMd);
  const [error, setError] = React.useState(
    isMd ? "" : `Only Markdown (.md) files are currently supported for chunking. "${file.name}" cannot be processed.`
  );
  const [chunkResult, setChunkResult] = React.useState<ChunkResponse | null>(null);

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
    if (!isMd) return;
    let cancelled = false;

    async function loadChunks() {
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

    loadChunks();
    return () => {
      cancelled = true;
    };
  }, [file, isMd]);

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
            <small>{file.meta}</small>
          </div>
          <button className="dialog-close" onClick={onClose} aria-label="Close">×</button>
        </header>

        <div className="chunk-viewer-body">
          {!isMd ? (
            <div className="chunk-error-banner" role="alert">
              <div className="chunk-error-icon">⚠️</div>
              <div className="chunk-error-text">
                <h3>Unsupported File Format</h3>
                <p>Currently, only <strong>Markdown (.md)</strong> files are supported for chunking.</p>
                <p className="chunk-error-sub">
                  “{file.name}” is not a Markdown file. Please upload or select a <code>.md</code> file to preview Chonkie chunking results.
                </p>
                <button type="button" className="chunk-close-btn" onClick={onClose}>
                  Close
                </button>
              </div>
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
