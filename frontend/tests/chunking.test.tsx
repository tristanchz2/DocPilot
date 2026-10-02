import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

const user = makeUser();

afterEach(() => vi.unstubAllGlobals());

describe("File Chunking & Interactive Cards", () => {
  it("allows clicking a non-md file card and displays an error message", async () => {
    const { container } = render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "Test Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />
    );

    // Switch to File System view
    await userEvent.click(screen.getByRole("tab", { name: "File System" }));

    // Upload a PDF file
    const pdfFile = new File(["dummy pdf content"], "whitepaper.pdf", { type: "application/pdf" });
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await userEvent.upload(fileInput, pdfFile);

    // File card should appear
    const card = await screen.findByText("whitepaper.pdf");
    expect(card).toBeInTheDocument();

    // Click on the PDF file card
    await userEvent.click(card);

    // Verify Unsupported File Format error is displayed
    expect(await screen.findByText("Unsupported File Format")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent(/only Markdown \(\.md\) files are supported/i);
    expect(screen.getByText(/is not a Markdown file/i)).toBeInTheDocument();

    // Close the dialog via close button
    const closeButtons = screen.getAllByRole("button", { name: "Close" });
    expect(closeButtons.length).toBeGreaterThanOrEqual(1);
    await userEvent.click(closeButtons[0]);
    expect(screen.queryByText("Unsupported File Format")).not.toBeInTheDocument();
  });

  it("allows clicking a .md file card and displays chunking results from Chonkie", async () => {
    mockApi({
      extra: [
        {
          method: "POST",
          path: "/api/chunking",
          body: {
            success: true,
            filename: "architecture.md",
            total_chunks: 2,
            total_characters: 240,
            chunks: [
              {
                index: 0,
                text: "# Architecture Overview\nThis section describes microservices.",
                token_count: 18,
                start_index: 0,
                end_index: 64,
              },
              {
                index: 1,
                text: "## Database Layer\nPostgreSQL with pgvector is used for persistence.",
                token_count: 22,
                start_index: 65,
                end_index: 130,
              },
            ],
          },
        },
      ],
    });

    const { container } = render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "Test Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />
    );

    // Switch to File System view
    await userEvent.click(screen.getByRole("tab", { name: "File System" }));

    // Upload a Markdown file
    const mdFile = new File(["# Architecture Overview\nContent..."], "architecture.md", { type: "text/markdown" });
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await userEvent.upload(fileInput, mdFile);

    // File card should appear
    const card = await screen.findByText("architecture.md");
    expect(card).toBeInTheDocument();

    // Click on the MD file card to view chunks
    await userEvent.click(card);

    // Verify chunks are directly displayed
    expect(await screen.findByText("Chunk #1")).toBeInTheDocument();
    expect(screen.getByText("Chunk #2")).toBeInTheDocument();
    expect(screen.getByText(/This section describes microservices/)).toBeInTheDocument();
    expect(screen.getByText(/PostgreSQL with pgvector/)).toBeInTheDocument();
  });

  it("deleting a file does not open the chunk viewer dialog", async () => {
    const { container } = render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "Test Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />
    );

    await userEvent.click(screen.getByRole("tab", { name: "File System" }));

    const mdFile = new File(["# Test"], "test.md", { type: "text/markdown" });
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await userEvent.upload(fileInput, mdFile);

    await screen.findByText("test.md");

    // Click delete button
    const delBtn = screen.getByRole("button", { name: "Delete test.md" });
    await userEvent.click(delBtn);

    // Confirm dialog should appear
    expect(await screen.findByText(/Remove “test.md”?/)).toBeInTheDocument();
    // Chunk viewer dialog should NOT appear
    expect(screen.queryByText("Chunk #1")).not.toBeInTheDocument();
  });
});
