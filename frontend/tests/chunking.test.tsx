import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import { makeDocument, makeProject, makeUser, mockApi, mockUploads } from "./helpers";

const user = makeUser();

afterEach(() => vi.unstubAllGlobals());

function renderFiles(projectId: number) {
  return render(
    <ProjectPage
      user={user}
      project={makeProject({ id: projectId, title: "Test Project" })}
      initialView="files"
      onBack={() => undefined}
      onProjectUpdated={() => undefined}
    />
  );
}

function upload(container: HTMLElement, name: string, type: string, content = "# Heading\nBody") {
  const input = container.querySelector('input[type="file"]') as HTMLInputElement;
  return userEvent.upload(input, new File([content], name, { type }));
}

describe("chunks of files in a project", () => {
  it("shows the chunks the server saved for a Markdown file", async () => {
    mockUploads(makeDocument({ id: 11, filename: "architecture.md", total_chunks: 2 }), [
      "# Architecture Overview\nThis section describes microservices.",
      "## Database Layer\nPostgreSQL with pgvector is used for persistence.",
    ]);
    const { container } = renderFiles(1);
    await upload(container, "architecture.md", "text/markdown");

    await userEvent.click(await screen.findByText("architecture.md"));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Chunk #1")).toBeInTheDocument();
    expect(within(dialog).getByText("Chunk #2")).toBeInTheDocument();
    expect(within(dialog).getByText(/This section describes microservices/)).toBeInTheDocument();
    expect(within(dialog).getByText(/PostgreSQL with pgvector/)).toBeInTheDocument();
  });

  it("shows the chunks of a PDF that the server converted", async () => {
    mockUploads(
      makeDocument({ id: 12, filename: "whitepaper.pdf", content_type: "application/pdf", total_chunks: 1 }),
      ["# Whitepaper\nText that Docling extracted from the PDF."]
    );
    const { container } = renderFiles(1);
    await upload(container, "whitepaper.pdf", "application/pdf");

    await userEvent.click(await screen.findByText("whitepaper.pdf"));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/Text that Docling extracted/)).toBeInTheDocument();
    expect(within(dialog).queryByText("Unsupported File Format")).not.toBeInTheDocument();
  });

  it("shows the error instead of chunking a placeholder when the server fails", async () => {
    const api = mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: [makeDocument({ id: 13, filename: "notes.md" })] },
        { method: "GET", path: "/api/projects/1/documents/13", status: 404, body: { detail: "Document not found" } },
        {
          method: "POST",
          path: "/api/chunking",
          body: {
            success: true,
            filename: "notes.md",
            total_chunks: 1,
            total_characters: 9,
            chunks: [{ index: 0, text: "Made up", token_count: 2, start_index: 0, end_index: 7 }],
          },
        },
      ],
    });
    renderFiles(1);

    await userEvent.click(await screen.findByText("notes.md"));

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Document not found")).toBeInTheDocument();
    expect(within(dialog).queryByText(/Chunk #/)).not.toBeInTheDocument();
    expect(api.calls.some((call) => call.path === "/api/chunking")).toBe(false);
  });

  it("deleting a file does not open the chunk viewer dialog", async () => {
    mockUploads(makeDocument({ id: 14, filename: "test.md" }));
    const { container } = renderFiles(1);
    await upload(container, "test.md", "text/markdown");
    await screen.findByText("test.md");

    await userEvent.click(screen.getByRole("button", { name: "Delete test.md" }));

    expect(await screen.findByText(/Remove “test.md”?/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});

describe("chunks of files in a preview project", () => {
  it("chunks Markdown in the browser with Chonkie", async () => {
    mockApi({
      extra: [
        {
          method: "POST",
          path: "/api/chunking",
          body: {
            success: true,
            filename: "architecture.md",
            total_chunks: 2,
            total_characters: 130,
            chunks: [
              { index: 0, text: "# Architecture Overview\nThis section describes microservices.", token_count: 18, start_index: 0, end_index: 64 },
              { index: 1, text: "## Database Layer\nPostgreSQL with pgvector is used for persistence.", token_count: 22, start_index: 65, end_index: 130 },
            ],
          },
        },
      ],
    });
    const { container } = renderFiles(0);
    await upload(container, "architecture.md", "text/markdown", "# Architecture Overview\nContent...");

    await userEvent.click(await screen.findByText("architecture.md"));

    expect(await screen.findByText("Chunk #1")).toBeInTheDocument();
    expect(screen.getByText("Chunk #2")).toBeInTheDocument();
    expect(screen.getByText(/This section describes microservices/)).toBeInTheDocument();
  });

  it("explains that only Markdown and text can be chunked there", async () => {
    const api = mockApi();
    const { container } = renderFiles(0);
    await upload(container, "whitepaper.pdf", "application/pdf");

    await userEvent.click(await screen.findByText("whitepaper.pdf"));

    expect(await screen.findByText("Unsupported File Format")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/only chunk Markdown \(\.md\) and text \(\.txt\) files/i);
    expect(screen.getByText(/is not a Markdown file/i)).toBeInTheDocument();
    expect(api.calls).toEqual([]);

    await userEvent.click(screen.getAllByRole("button", { name: "Close" })[0]);
    expect(screen.queryByText("Unsupported File Format")).not.toBeInTheDocument();
  });
});
