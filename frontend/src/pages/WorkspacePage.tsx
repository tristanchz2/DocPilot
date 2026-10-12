import React from "react";
import type { User, Project, Expert } from "../types";
import { apiRequest } from "../api/client";
import { EXPERTS } from "../experts";
import { CheckSvg, ChevronSvg } from "../components/common/Icons";
import { useRoute, navigate, urls } from "../router";
import { useAskDialog } from "../hooks/useAskDialog";
import { Brand } from "../components/common/Brand";
import { RippleButton } from "../components/common/RippleButton";
import { ProfileDialog } from "../components/dialogs/ProfileDialog";
import { SettingsDialog } from "../components/dialogs/SettingsDialog";
import { CreateProjectDialog } from "../components/dialogs/CreateProjectDialog";
import { ProjectPage } from "./ProjectPage/ProjectPage";

export const SORT_OPTIONS: {
  id: string;
  label: string;
  compare: (a: Project, b: Project) => number;
}[] = [
  { id: "recent", label: "Most recent", compare: (a, b) => Date.parse(b.updated_at) - Date.parse(a.updated_at) },
  { id: "oldest", label: "Least recent", compare: (a, b) => Date.parse(a.updated_at) - Date.parse(b.updated_at) },
  { id: "created", label: "Date created", compare: (a, b) => Date.parse(b.created_at) - Date.parse(a.created_at) },
  { id: "az", label: "Title A–Z", compare: (a, b) => a.title.localeCompare(b.title) },
  { id: "za", label: "Title Z–A", compare: (a, b) => b.title.localeCompare(a.title) },
];

export function formatProjectDate(value: string) {
  return new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "2-digit", year: "numeric" }).format(
    new Date(value)
  );
}

export function Workspace({
  user,
  onLogout,
  onUserUpdated,
}: {
  user: User;
  onLogout: () => void;
  onUserUpdated?: (user: User) => void;
}) {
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
  const [showCreateDialog, setShowCreateDialog] = React.useState(false);
  const activeSort = SORT_OPTIONS.find((option) => option.id === sortId) ?? SORT_OPTIONS[0];
  const searchTerm = searchQuery.trim().toLowerCase();
  const matchedProjects = [
    ...(searchTerm
      ? projects.filter((project) => project.title.toLowerCase().includes(searchTerm))
      : projects),
  ].sort(activeSort.compare);
  const visibleProjects = matchedProjects.filter((project) => !project.is_archived);
  const pinnedProjects = visibleProjects.filter((project) => project.is_pinned);
  const recentProjects = visibleProjects.filter((project) => !project.is_pinned);

  React.useEffect(() => {
    if (searchOpen) searchInput.current?.focus();
  }, [searchOpen]);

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
      .then((items) => {
        if (!cancelled) setProjects(items);
      })
      .catch((reason) => {
        if (!cancelled) setProjectError(reason instanceof Error ? reason.message : "Unable to load projects.");
      })
      .finally(() => {
        if (!cancelled) setProjectsLoading(false);
      });
    return () => {
      cancelled = true;
    };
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
      return () => {
        cancelled = true;
      };
    } else if (selectedProject) {
      setSelectedProject(null);
    }
  }, [route, projects, selectedProject?.id]);

  async function handleCreateProject(title: string, expert: Expert) {
    setProjectError("");
    const project = await apiRequest<Project>("/api/projects", {
      method: "POST",
      body: JSON.stringify({ title, expert }),
    });
    setProjects((current) => [project, ...current]);
    setSelectedProject(project);
    navigate(urls.project(project.id, "chat"));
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
    const confirmed = await confirm({
      kicker: "DELETE PROJECT",
      title: `Delete “${project.title}”?`,
      message: "This cannot be undone.",
      confirmLabel: "Delete",
      danger: true,
    });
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
      const updated = await apiRequest<Project>(`/api/projects/${project.id}`, {
        method: "PATCH",
        body: JSON.stringify({ is_pinned: !project.is_pinned }),
      });
      setProjects((current) => [updated, ...current.filter((item) => item.id !== updated.id)]);
    } catch (reason) {
      setProjectError(reason instanceof Error ? reason.message : "Unable to update the pinned project.");
    }
  }

  function projectCard(project: Project) {
    const profile = EXPERTS[project.expert] ?? EXPERTS.basic;
    return (
      <article
        className={`recent-card project-card ${project.is_pinned ? "pinned" : ""}`}
        key={project.id}
      >
        <div className="recent-card-top">
          <div className="project-card-badge-wrap">
            <span className={`mini-book expert-${project.expert}`} title={profile.label}>
              {profile.initial}
            </span>
            <span className={`project-mode-badge mode-${project.expert}`}>
              {profile.short}
            </span>
          </div>
          <div className="project-card-actions">
            <button
              className={project.is_pinned ? "pin active" : "pin"}
              onClick={() => toggleProjectPin(project)}
            >
              {project.is_pinned ? "Unpin" : "Pin"}
            </button>
            <button className="delete" onClick={() => removeProject(project)}>
              Delete
            </button>
          </div>
        </div>
        <button className="project-card-open" onClick={() => openProject(project.id)}>
          <h3>{project.title}</h3>
          <p>
            {profile.short} · Updated {formatProjectDate(project.updated_at)}
          </p>
        </button>
      </article>
    );
  }

  function updateProjectInView(updated: Project) {
    setSelectedProject((current) => (current?.id === updated.id ? updated : current));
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

  return (
    <main className="workspace dashboard">
      <nav className="dashboard-nav">
        <Brand />
        <div className="profile-control">
          <button
            className="user-avatar"
            aria-label="Open your profile"
            onClick={() => setShowProfile(true)}
          >
            {user.username.charAt(0).toUpperCase()}
          </button>
          <div className="profile-copy">
            <strong>{user.username}</strong>
          </div>
          <button
            className="profile-settings"
            onClick={() => setShowSettings(true)}
            aria-label="Settings"
          >
            Settings
          </button>
          <button className="profile-signout" onClick={onLogout}>
            Sign out
          </button>
        </div>
      </nav>
      <div className="dashboard-shell">
        <div className="dashboard-toolbar">
          <div className="view-tools">
            <div className={`dashboard-search ${searchOpen ? "open" : ""}`}>
              <button
                className="icon-button"
                aria-label={searchOpen ? "Close search" : "Open search"}
                aria-expanded={searchOpen}
                onClick={() => (searchOpen ? closeSearch() : setSearchOpen(true))}
              >
                {"\u2315"}
              </button>
              <input
                ref={searchInput}
                value={searchQuery}
                tabIndex={searchOpen ? 0 : -1}
                aria-label="Search projects"
                placeholder="Search projects"
                onChange={(event) => setSearchQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") closeSearch();
                }}
                onBlur={() => {
                  if (!searchQuery.trim()) setSearchOpen(false);
                }}
              />
              {searchQuery && (
                <button
                  className="search-clear"
                  aria-label="Clear search"
                  onClick={() => {
                    setSearchQuery("");
                    searchInput.current?.focus();
                  }}
                >
                  {"\u00d7"}
                </button>
              )}
            </div>
            <div ref={sortMenu} className={`sort-menu ${sortOpen ? "open" : ""}`}>
              <button
                className="sort-button"
                aria-haspopup="menu"
                aria-expanded={sortOpen}
                onClick={() => setSortOpen((open) => !open)}
              >
                {activeSort.label} <span><ChevronSvg direction="down" /></span>
              </button>
              {sortOpen && (
                <ul className="sort-options" role="menu">
                  {SORT_OPTIONS.map((option) => (
                    <li key={option.id}>
                      <button
                        role="menuitemradio"
                        aria-checked={option.id === sortId}
                        className={option.id === sortId ? "active" : ""}
                        onClick={() => {
                          setSortId(option.id);
                          setSortOpen(false);
                        }}
                      >
                        {option.label}
                        {option.id === sortId && <CheckSvg />}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
            <RippleButton className="create-button" onClick={() => setShowCreateDialog(true)}>
              <span>+</span> Create new
            </RippleButton>
          </div>
        </div>

        <section className="dashboard-section priority-section">
          <div className="section-heading">
            <h2>Pinned</h2>
          </div>
          {pinnedProjects.length ? (
            <div className="priority-grid">{pinnedProjects.map(projectCard)}</div>
          ) : (
            <div className="priority-empty">
              <span>{"\u2605"}</span>
              <p>No pinned projects</p>
            </div>
          )}
        </section>

        <section className="dashboard-section recent-section">
          <div className="section-heading">
            <h2>My Knowledge Base</h2>
          </div>
          {projectError && (
            <p className="project-error" role="alert">
              {projectError}
            </p>
          )}
          <div className="recent-grid">
            {!searchTerm && (
              <button className="new-space" onClick={() => setShowCreateDialog(true)}>
                <span>+</span>
                <strong>Create new knowledge base</strong>
                <small>Upload sources and ask your experts</small>
              </button>
            )}
            {projectsLoading ? (
              <div className="projects-loading">Loading projects...</div>
            ) : (
              recentProjects.map(projectCard)
            )}
          </div>
          {searchTerm && !projectsLoading && !visibleProjects.length && (
            <div className="search-empty">
              <span>{"\u2315"}</span>
              <p>No projects match “{searchQuery.trim()}”</p>
            </div>
          )}
        </section>
      </div>

      {askDialog}

      {showProfile && (
        <ProfileDialog
          user={user}
          onClose={() => setShowProfile(false)}
          onSaved={(updated) => onUserUpdated?.(updated)}
        />
      )}
      {showSettings && <SettingsDialog onClose={() => setShowSettings(false)} />}
      {showCreateDialog && (
        <CreateProjectDialog
          onClose={() => setShowCreateDialog(false)}
          onCreate={handleCreateProject}
        />
      )}
    </main>
  );
}

export const WorkspacePage = Workspace;
