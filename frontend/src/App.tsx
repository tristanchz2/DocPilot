import React from "react";
import type { User, AuthMode } from "./types";
import { API_URL } from "./api/client";
import { useRoute, navigate, urls } from "./router";
import { Brand } from "./components/common/Brand";
import { Onboarding } from "./components/dialogs/Onboarding";
import { Landing } from "./pages/LandingPage";
import { Login } from "./pages/AuthPage";
import { Workspace } from "./pages/WorkspacePage";
import { ProjectPage } from "./pages/ProjectPage/ProjectPage";

export function App() {
  const [user, setUser] = React.useState<User | null>(null);
  const [loading, setLoading] = React.useState(true);
  const route = useRoute();
  const projectPreview =
    import.meta.env.DEV && new URLSearchParams(window.location.search).get("preview") === "project";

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

  if (projectPreview) {
    return (
      <ProjectPage
        user={{
          id: 0,
          username: "Preview",
          email: "preview@example.com",
          phone: null,
          birthday: null,
        }}
        project={{
          id: 0,
          title: "Untitled project",
          expert: "academic",
          is_pinned: false,
          is_archived: false,
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }}
        onBack={() => navigate(urls.dashboard(), { replace: true })}
        onProjectUpdated={() => undefined}
      />
    );
  }

  if (loading) {
    return (
      <main className="loading-screen">
        <Brand />
        <span>Loading workspace...</span>
      </main>
    );
  }

  if (user && !user.username.trim()) {
    return <Onboarding onDone={setUser} />;
  }

  if (user) {
    return <Workspace user={user} onLogout={logout} onUserUpdated={setUser} />;
  }

  if (route.type === "auth") {
    return <Login initialMode={route.mode} onModeChange={navigateToAuth} onLogin={handleLogin} />;
  }

  return <Landing onNavigate={navigateToAuth} />;
}
