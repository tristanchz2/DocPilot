import React from "react";

export type AuthMode = "login" | "register" | "reset";
export type ProjectView = "chat" | "files" | "map" | "frs";

export type AppRoute =
  | { type: "landing" }
  | { type: "auth"; mode: AuthMode }
  | { type: "dashboard" }
  | { type: "project"; projectId: number; view: ProjectView }
  | { type: "not_found"; path: string };

export function parseRoute(
  pathname?: string,
  search?: string
): AppRoute {
  const currentPath =
    pathname ?? (typeof window !== "undefined" ? window.location.pathname : "/");
  const currentSearch =
    search ?? (typeof window !== "undefined" ? window.location.search : "");

  // Legacy query support: ?view=login | register | reset
  const searchParams = new URLSearchParams(currentSearch);
  const viewParam = searchParams.get("view");
  if (viewParam === "login" || viewParam === "register" || viewParam === "reset") {
    return { type: "auth", mode: viewParam };
  }

  const cleanPath = currentPath.replace(/\/+$/, "") || "/";

  if (cleanPath === "/login") return { type: "auth", mode: "login" };
  if (cleanPath === "/register") return { type: "auth", mode: "register" };
  if (cleanPath === "/reset") return { type: "auth", mode: "reset" };

  // Match /projects/:id or /projects/:id/chat, /projects/:id/files or /projects/:id/map
  const projectMatch = cleanPath.match(/^\/projects\/(\d+)(?:\/(chat|files|map|frs))?$/);
  if (projectMatch) {
    const projectId = parseInt(projectMatch[1], 10);
    const view: ProjectView =
      projectMatch[2] === "files" || projectMatch[2] === "map" || projectMatch[2] === "frs"
        ? projectMatch[2]
        : "chat";
    return { type: "project", projectId, view };
  }

  // Match / or /dashboard
  if (cleanPath === "/" || cleanPath === "/dashboard") {
    return { type: "dashboard" };
  }

  return { type: "not_found", path: cleanPath };
}

export const urls = {
  landing: () => "/",
  auth: (mode: AuthMode) => `/${mode}`,
  login: () => "/login",
  register: () => "/register",
  reset: () => "/reset",
  dashboard: () => "/",
  project: (projectId: number, view: ProjectView = "chat") =>
    `/projects/${projectId}/${view}`,
};

export function navigate(to: string, options?: { replace?: boolean }) {
  if (typeof window === "undefined") return;
  if (options?.replace) {
    window.history.replaceState({}, "", to);
  } else {
    window.history.pushState({}, "", to);
  }
  window.dispatchEvent(new PopStateEvent("popstate"));
}

export function useRoute(): AppRoute {
  const [route, setRoute] = React.useState<AppRoute>(() => parseRoute());

  React.useEffect(() => {
    if (typeof window === "undefined") return;
    const handleRouteChange = () => {
      setRoute(parseRoute(window.location.pathname, window.location.search));
    };
    window.addEventListener("popstate", handleRouteChange);
    return () => {
      window.removeEventListener("popstate", handleRouteChange);
    };
  }, []);

  return route;
}
