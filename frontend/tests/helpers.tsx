import { vi } from "vitest";
import type { Collection, Project, User } from "../src/main";

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 1,
    title: "Untitled project",
    is_pinned: false,
    is_archived: false,
    created_at: "2026-08-01T10:00:00Z",
    updated_at: "2026-08-01T10:00:00Z",
    ...overrides,
  };
}

export function makeCollection(overrides: Partial<Collection> = {}): Collection {
  return {
    id: 1,
    title: "Week 1",
    project_ids: [],
    created_at: "2026-08-01T10:00:00Z",
    updated_at: "2026-08-01T10:00:00Z",
    ...overrides,
  };
}

type Route = { method: string; path: string; body: unknown; status?: number };

export function mockApi(routes: { projects?: Project[]; collections?: Collection[]; extra?: Route[] } = {}) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const extra = routes.extra ?? [];

  const fetchMock = vi.fn(async (input: string, options?: RequestInit) => {
    const path = String(input).replace("http://localhost:8000", "");
    const method = options?.method ?? "GET";
    calls.push({ method, path, body: options?.body ? JSON.parse(String(options.body)) : undefined });

    const match = extra.find((route) => route.method === method && route.path === path);
    if (match) return jsonResponse(match.body, match.status ?? 200);
    if (method === "GET" && path === "/api/projects") return jsonResponse(routes.projects ?? []);
    if (method === "GET" && path === "/api/collections") return jsonResponse(routes.collections ?? []);
    return jsonResponse({ detail: `unmocked ${method} ${path}` }, 500);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

function jsonResponse(body: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
  } as Response;
}

export function makeUser(overrides: Partial<User> = {}): User {
  return { id: 1, username: "Oscar", email: "oscar@example.com", phone: null, birthday: null, ...overrides };
}
