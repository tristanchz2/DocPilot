import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import type { DocumentResponse } from "../src/main";
import { makeProject, makeUser } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const INTERRUPTED = "Processing stopped because the server shut down before it finished. Retry to process the file again.";

function makeDocument(overrides: Partial<DocumentResponse> = {}): DocumentResponse {
  return {
    id: 7,
    project_id: 1,
    user_id: 1,
    filename: "notes.md",
    file_size: 2048,
    content_type: "text/markdown",
    storage_key: "projects/1/abc12345_notes.md",
    total_chunks: 0,
    status: "failed",
    processing_stage: "embedding",
    error_message: INTERRUPTED,
    summary: null,
    created_at: "2026-10-05T08:00:00Z",
    updated_at: "2026-10-05T08:00:00Z",
    ...overrides,
  };
}

function stubServer(respond: (method: string, path: string) => { status?: number; body: unknown }) {
  const calls: { method: string; path: string }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, options?: RequestInit) => {
      const path = String(input).replace("http://localhost:8000", "");
      const method = options?.method ?? "GET";
      calls.push({ method, path });
      const { status = 200, body } = respond(method, path);
      return { ok: status >= 200 && status < 300, status, json: async () => body } as Response;
    }),
  );
  return calls;
}

function stubRetryableDocument() {
  let document = makeDocument();
  return stubServer((method, path) => {
    if (method === "POST" && path === "/api/projects/1/documents/7/retry") {
      document = makeDocument({ status: "processing", processing_stage: "preprocessing", error_message: null });
      return { status: 202, body: document };
    }
    if (method === "GET" && path === "/api/projects/1/documents") return { body: [document] };
    if (method === "GET" && path === "/api/projects/1/documents/7") return { body: document };
    return { status: 500, body: { detail: `unmocked ${method} ${path}` } };
  });
}

function renderFiles() {
  return render(
    <ProjectPage
      user={makeUser()}
      project={makeProject({ id: 1, title: "Course notes" })}
      initialView="files"
      onBack={() => undefined}
      onProjectUpdated={() => undefined}
    />,
  );
}

function fileOfSize(name: string, size: number) {
  const file = new File(["x"], name, { type: "application/pdf" });
  Object.defineProperty(file, "size", { value: size });
  return file;
}

describe("upload size limit", () => {
  it("keeps files over 50 MB out of the upload and says which ones", async () => {
    const calls = stubServer((method, path) => {
      if (method === "GET" && path === "/api/projects/1/documents") return { body: [] };
      if (method === "POST" && path === "/api/projects/1/documents") {
        return { status: 201, body: { success: true, document: makeDocument({ id: 8, filename: "small.pdf", status: "processing" }), total_chunks: 0, total_characters: 1 } };
      }
      return { status: 500, body: { detail: `unmocked ${method} ${path}` } };
    });
    const { container } = renderFiles();
    await screen.findByText(/No files yet/);

    await userEvent.upload(container.querySelector('input[type="file"]') as HTMLInputElement, [
      fileOfSize("huge.pdf", 50 * 1024 * 1024 + 1),
      fileOfSize("small.pdf", 50 * 1024 * 1024),
    ]);

    expect(await screen.findByText("Files must be 50 MB or smaller. Not uploaded: huge.pdf.")).toBeInTheDocument();
    expect(await screen.findByText("small.pdf")).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST")).toEqual([
      { method: "POST", path: "/api/projects/1/documents" },
    ]);
  });
});

describe("retrying a failed file", () => {
  it("offers Retry on a failed card and reprocesses the file", async () => {
    const calls = stubRetryableDocument();
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "Retry notes.md" }));

    expect(await screen.findByText("Preprocessing...")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry notes.md" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toContainEqual({ method: "POST", path: "/api/projects/1/documents/7/retry" });
  });

  it("retries with the keyboard without opening the file", async () => {
    const calls = stubRetryableDocument();
    renderFiles();

    (await screen.findByRole("button", { name: "Retry notes.md" })).focus();
    await userEvent.keyboard("{Enter}");

    expect(await screen.findByText("Preprocessing...")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(calls).toContainEqual({ method: "POST", path: "/api/projects/1/documents/7/retry" });
  });

  it("explains the failure in the file view and retries from there", async () => {
    stubRetryableDocument();
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "View chunks for notes.md" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(INTERRUPTED);

    await userEvent.click(within(dialog).getByRole("button", { name: "Retry" }));

    expect(await within(dialog).findByText("Processing Document...")).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the chunks once a retried file is ready", async () => {
    let document = makeDocument();
    stubServer((method, path) => {
      if (method === "POST" && path === "/api/projects/1/documents/7/retry") {
        document = makeDocument({ status: "ready", processing_stage: "completed", error_message: null, total_chunks: 1 });
        return {
          status: 202,
          body: makeDocument({ status: "processing", processing_stage: "preprocessing", error_message: null }),
        };
      }
      if (method === "GET" && path === "/api/projects/1/documents") return { body: [document] };
      if (method === "GET" && path === "/api/projects/1/documents/7") return { body: document };
      if (method === "GET" && path === "/api/projects/1/documents/7/chunks") {
        return {
          body: [
            { id: 1, document_id: 7, project_id: 1, chunk_index: 0, content: "Gradient descent notes", token_count: 3, created_at: "2026-10-05T08:00:00Z" },
          ],
        };
      }
      return { status: 500, body: { detail: `unmocked ${method} ${path}` } };
    });
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "View chunks for notes.md" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Retry" }));

    expect(await within(dialog).findByText("Gradient descent notes")).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows why a retry was refused", async () => {
    stubServer((method, path) => {
      if (method === "GET" && path === "/api/projects/1/documents") return { body: [makeDocument()] };
      if (method === "POST" && path === "/api/projects/1/documents/7/retry") {
        return { status: 409, body: { detail: "Only files that failed can be retried." } };
      }
      return { status: 500, body: { detail: `unmocked ${method} ${path}` } };
    });
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "Retry notes.md" }));

    expect(await screen.findByText("Only files that failed can be retried.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry notes.md" })).toBeEnabled();
  });
});
