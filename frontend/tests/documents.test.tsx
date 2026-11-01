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
      { method: "GET", path: "/api/projects/1/documents/7/embedding-index", body: {
        total_chunks: chunks.length, configured_model_chunks: chunks.length, reindex_required: false,
      } },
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
  it("lists the files a requirement project uploaded and asks what to do with what they produced", async () => {
    let documents: DocumentResponse[] = [];
    const urs = makeDocument({ id: 8, filename: "urs.md" });
    const later = makeDocument({ id: 9, filename: "addendum.md" });
    const api = mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: () => documents },
        {
          method: "POST",
          path: "/api/projects/1/documents",
          status: 201,
          body: () => {
            const next = documents.length ? later : urs;
            documents = [...documents, next];
            return { success: true, document: { ...next, status: "processing", processing_stage: "preprocessing" }, total_chunks: 0, total_characters: next.file_size };
          },
        },
        { method: "DELETE", path: "/api/projects/1/documents/9", status: 204 },
        { method: "GET", path: "/api/projects/1/documents/8", body: () => urs },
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
    expect(screen.getByText(/Remove a file when you are done with it\./)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Requirement documents" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Add requirement files" }));
    await userEvent.upload(container.querySelectorAll('input[type="file"]')[0] as HTMLInputElement, fileOfSize("urs.md", 2048));
    const list = await screen.findByRole("region", { name: "Requirement documents" });
    expect(await within(list).findByText("urs.md")).toBeInTheDocument();
    const first = api.calls.find((call) => call.method === "POST" && call.path === "/api/projects/1/documents");
    expect((first?.body as FormData).get("role")).toBeNull();
    expect((first?.body as FormData).get("category")).toBe("requirements");

    await userEvent.upload(container.querySelectorAll('input[type="file"]')[0] as HTMLInputElement, fileOfSize("addendum.md", 1024));
    expect(await within(list).findByText("addendum.md")).toBeInTheDocument();

    await userEvent.click(within(list).getByRole("button", { name: "Delete addendum.md" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Remove “addendum.md”?");
    // The delete dialog decides whether the extracted requirements go with the file.
    expect(within(dialog).getByLabelText(/Also delete the rules it produced/)).not.toBeChecked();
    await userEvent.click(within(dialog).getByLabelText(/Also delete the rules it produced/));
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    await vi.waitFor(() => expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/1/documents/9?delete_rules=true", body: undefined }));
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

describe("upload channels", () => {
  it("uploads requirement and supporting files to their own channels", async () => {
    const requirement = makeDocument({ id: 8, filename: "urs.md", role: "base", total_chunks: 3, category: "requirements" });
    const supporting = makeDocument({ id: 9, filename: "policy.md", total_chunks: 2, category: "supporting" });
    const uploaded = makeDocument({ id: 10, filename: "api.md", total_chunks: 1, category: "supporting" });
    const api = mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: [requirement, supporting] },
        { method: "POST", path: "/api/projects/1/documents", status: 201, body: { success: true, document: uploaded, total_chunks: 1, total_characters: uploaded.file_size } },
        { method: "GET", path: "/api/projects/1/documents/10", body: uploaded },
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

    const groups = await screen.findAllByRole("region");
    const names = groups.map((group) => group.getAttribute("aria-label"));
    expect(names).toEqual(["Requirement documents", "Supporting documents"]);
    const requirementGroup = screen.getByRole("region", { name: "Requirement documents" });
    const supportingGroup = screen.getByRole("region", { name: "Supporting documents" });
    expect(within(requirementGroup).getByText("urs.md")).toBeInTheDocument();
    expect(within(supportingGroup).getByText("policy.md")).toBeInTheDocument();
    expect(within(supportingGroup).getByText(/never defines functional requirements/)).toBeInTheDocument();
    // The channel is decided at upload: there is no in-place control that moves a file.
    expect(screen.queryByLabelText(/Channel for/)).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Add supporting files" }));
    await userEvent.upload(container.querySelectorAll('input[type="file"]')[1] as HTMLInputElement, fileOfSize("api.md", 1024));
    const posted = await vi.waitFor(() =>
      api.calls.find((call) => call.method === "POST" && call.path === "/api/projects/1/documents"),
    );
    expect((posted?.body as FormData).get("category")).toBe("supporting");
    expect(await within(supportingGroup).findByText("api.md")).toBeInTheDocument();
  });
});
