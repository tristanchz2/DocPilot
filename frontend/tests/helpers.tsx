import { vi } from "vitest";
import type { DocumentResponse, Project, User } from "../src/main";

export function makeProject(overrides: Partial<Project> = {}): Project {
  return {
    id: 1,
    title: "Untitled project",
    expert: "academic",
    is_pinned: false,
    is_archived: false,
    created_at: "2026-08-01T10:00:00Z",
    updated_at: "2026-08-01T10:00:00Z",
    ...overrides,
  };
}

export function makeDocument(overrides: Partial<DocumentResponse> = {}): DocumentResponse {
  return {
    id: 7,
    project_id: 1,
    user_id: 1,
    filename: "notes.md",
    file_size: 2048,
    content_type: "text/markdown",
    storage_key: "projects/1/abc12345_notes.md",
    total_chunks: 0,
    status: "ready",
    processing_stage: "completed",
    error_message: null,
    summary: null,
    category: "requirements",
    deleted_at: null,
    created_at: "2026-10-05T08:00:00Z",
    updated_at: "2026-10-05T08:00:00Z",
    ...overrides,
  };
}

type Route = { method: string; path: string; body: unknown; status?: number };

export function mockApi(routes: { projects?: Project[]; extra?: Route[] } = {}) {
  const calls: { method: string; path: string; body: unknown }[] = [];
  const extra = routes.extra ?? [];

  const fetchMock = vi.fn(async (input: string, options?: RequestInit) => {
    const path = String(input).replace("http://localhost:8000", "");
    const method = options?.method ?? "GET";
    calls.push({ method, path, body: typeof options?.body === "string" ? JSON.parse(options.body) : options?.body });

    const match = extra.find((route) => route.method === method && route.path === path);
    if (match) return jsonResponse(typeof match.body === "function" ? match.body() : match.body, match.status ?? 200);
    if (method === "GET" && path === "/api/projects") return jsonResponse(routes.projects ?? []);
    return jsonResponse({ detail: `unmocked ${method} ${path}` }, 500);
  });

  vi.stubGlobal("fetch", fetchMock);
  return { calls, fetchMock };
}

export function mockUploads(document: DocumentResponse, chunks: string[] = []) {
  const documentsPath = `/api/projects/${document.project_id}/documents`;
  let documents: DocumentResponse[] = [];
  return mockApi({
    extra: [
      { method: "GET", path: documentsPath, body: () => documents },
      {
        method: "POST",
        path: documentsPath,
        status: 201,
        body: () => {
          documents = [document];
          const accepted = { ...document, status: "processing", processing_stage: "preprocessing", total_chunks: 0 };
          return { success: true, document: accepted, total_chunks: 0, total_characters: document.file_size };
        },
      },
      { method: "GET", path: `${documentsPath}/${document.id}`, body: () => document },
      { method: "GET", path: `${documentsPath}/${document.id}/chunks`, body: makeChunks(document, chunks) },
    ],
  });
}

export function makeChunks(document: DocumentResponse, contents: string[]) {
  return contents.map((content, index) => ({
    id: index + 1,
    document_id: document.id,
    project_id: document.project_id,
    chunk_index: index,
    content,
    token_count: content.split(/\s+/).length,
    created_at: document.created_at,
  }));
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
