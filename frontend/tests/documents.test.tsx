import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import type { DocumentResponse } from "../src/main";
import { makeChunks, makeDocument, makeProject, makeUser, mockApi, mockUploads } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const INTERRUPTED = "Processing stopped because the server shut down before it finished. Retry to process the file again.";
const RETRY_PATH = "/api/projects/1/documents/7/retry";

function failedDocument() {
  return makeDocument({ status: "failed", processing_stage: "embedding", error_message: INTERRUPTED });
}

function processingDocument() {
  return makeDocument({ status: "processing", processing_stage: "preprocessing" });
}

function mockRetry(afterRetry: DocumentResponse = processingDocument(), chunks: string[] = []) {
  let document = failedDocument();
  return mockApi({
    extra: [
      {
        method: "POST",
        path: RETRY_PATH,
        status: 202,
        body: () => {
          document = afterRetry;
          return processingDocument();
        },
      },
      { method: "GET", path: "/api/projects/1/documents", body: () => [document] },
      { method: "GET", path: "/api/projects/1/documents/7", body: () => document },
      { method: "GET", path: "/api/projects/1/documents/7/chunks", body: makeChunks(afterRetry, chunks) },
    ],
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
    const api = mockUploads(makeDocument({ id: 8, filename: "small.pdf", content_type: "application/pdf" }));
    const { container } = renderFiles();
    await screen.findByText(/No activated documents yet/);

    await userEvent.upload(container.querySelector('input[type="file"]') as HTMLInputElement, [
      fileOfSize("huge.pdf", 50 * 1024 * 1024 + 1),
      fileOfSize("small.pdf", 50 * 1024 * 1024),
    ]);

    expect(await screen.findByText("Files must be 50 MB or smaller. Not uploaded: huge.pdf.")).toBeInTheDocument();
    expect(await screen.findByText("small.pdf")).toBeInTheDocument();
    expect(api.calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual([
      "/api/projects/1/documents",
    ]);
  });
});

describe("retrying a failed file", () => {
  it("offers Retry on a failed card and reprocesses the file", async () => {
    const api = mockRetry();
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "Retry notes.md" }));

    expect(await screen.findByText("Preprocessing...")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Retry notes.md" })).not.toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: RETRY_PATH, body: undefined });
  });

  it("retries with the keyboard without opening the file", async () => {
    const api = mockRetry();
    renderFiles();

    (await screen.findByRole("button", { name: "Retry notes.md" })).focus();
    await userEvent.keyboard("{Enter}");

    expect(await screen.findByText("Preprocessing...")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: RETRY_PATH, body: undefined });
  });

  it("explains the failure in the file view and retries from there", async () => {
    mockRetry();
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "View chunks for notes.md" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("alert")).toHaveTextContent(INTERRUPTED);

    await userEvent.click(within(dialog).getByRole("button", { name: "Retry" }));

    expect(await within(dialog).findByText("Processing Document...")).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows the chunks once a retried file is ready", async () => {
    mockRetry(makeDocument({ total_chunks: 1 }), ["Gradient descent notes"]);
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "View chunks for notes.md" }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("button", { name: "Retry" }));

    expect(await within(dialog).findByText("Gradient descent notes")).toBeInTheDocument();
    expect(within(dialog).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows why a retry was refused", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: [failedDocument()] },
        { method: "POST", path: RETRY_PATH, status: 409, body: { detail: "Only files that failed can be retried." } },
      ],
    });
    renderFiles();

    await userEvent.click(await screen.findByRole("button", { name: "Retry notes.md" }));

    expect(await screen.findByText("Only files that failed can be retried.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Retry notes.md" })).toBeEnabled();
  });
});

describe("activated documents", () => {
  it("lists the files, marks the base for requirement projects, and uploads later files as updates", async () => {
    let documents: DocumentResponse[] = [];
    const base = makeDocument({ id: 8, filename: "urs.md", role: "base" });
    const later = makeDocument({ id: 9, filename: "addendum.md", role: "update" });
    const api = mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: () => documents },
        {
          method: "POST",
          path: "/api/projects/1/documents",
          status: 201,
          body: () => {
            const next = documents.length ? later : base;
            documents = [...documents, next];
            return { success: true, document: { ...next, status: "processing", processing_stage: "preprocessing" }, total_chunks: 0, total_characters: next.file_size };
          },
        },
        { method: "GET", path: "/api/projects/1/documents/8", body: () => base },
        { method: "GET", path: "/api/projects/1/documents/9", body: () => later },
      ],
    });
    const { container } = render(
      <ProjectPage
        user={makeUser()}
        project={makeProject({ id: 1, title: "Payments", expert: "requirement" })}
        initialView="files"
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />,
    );

    expect(await screen.findByText("No activated documents yet. Add files to start.")).toBeInTheDocument();
    expect(screen.getByText("Files added now form the base requirement set.")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Base requirement set" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Add files" }));
    await userEvent.upload(container.querySelector('input[type="file"]') as HTMLInputElement, fileOfSize("urs.md", 2048));
    const list = await screen.findByRole("region", { name: "Activated documents" });
    expect(await within(list).findByText("urs.md")).toBeInTheDocument();
    expect(within(list).getByText("Base")).toBeInTheDocument();
    expect(screen.getByText(/Files added now are reviewed against the base/)).toBeInTheDocument();
    const first = api.calls.find((call) => call.method === "POST" && call.path === "/api/projects/1/documents");
    expect((first?.body as FormData).get("role")).toBeNull();

    await userEvent.upload(container.querySelector('input[type="file"]') as HTMLInputElement, fileOfSize("addendum.md", 1024));
    expect(await within(list).findByText("addendum.md")).toBeInTheDocument();
    expect(within(list).getAllByText("Base")).toHaveLength(1);
    expect(screen.getByText(/1 added since version 1/)).toBeInTheDocument();

    await userEvent.click(within(list).getByRole("button", { name: "Delete addendum.md" }));
    expect(await screen.findByRole("alertdialog")).toHaveTextContent("Remove “addendum.md”?");
  });
});

describe("processing stages", () => {
  it.each([
    { stage: "concepts", label: "Extracting concepts..." },
    { stage: "requirements", label: "Extracting requirements..." },
  ])("shows the $stage stage on the card and in the file view", async ({ stage, label }) => {
    const document = makeDocument({ status: "processing", processing_stage: stage });
    mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: [document] },
        { method: "GET", path: "/api/projects/1/documents/7", body: document },
      ],
    });
    renderFiles();

    expect(await screen.findByText(label)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "View chunks for notes.md" }));

    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(label)).toBeInTheDocument();
    expect(within(dialog).getByText("Concept or Requirement Extraction")).toBeInTheDocument();
    expect(within(dialog).getByText(/Current Stage: Analysis/)).toBeInTheDocument();
  });
});
