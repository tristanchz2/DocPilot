import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage, Workspace } from "../src/main";
import { makeDocument, makeProject, makeUser, mockApi, mockUploads } from "./helpers";

const user = makeUser();
const noDocuments = { method: "GET", path: "/api/projects/1/documents", body: [] };

afterEach(() => vi.unstubAllGlobals());

describe("Knowledge Base dashboard headings", () => {
  it("renders 'Pinned' and 'My Knowledge Base' headings on the dashboard", async () => {
    mockApi({ projects: [makeProject({ id: 1, title: "AI Research", is_pinned: true })] });
    render(<Workspace user={user} onLogout={() => undefined} />);

    expect(await screen.findByRole("heading", { level: 2, name: "Pinned" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "My Knowledge Base" })).toBeInTheDocument();
    expect(screen.getByText("Create new knowledge base")).toBeInTheDocument();
  });
});

describe("ProjectPage LLM & File System Navigation", () => {
  it("renders two small buttons on the left: LLM and File System without unicode icons", () => {
    mockApi({ extra: [noDocuments] });
    render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "NLP Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />,
    );

    const llmBtn = screen.getByRole("tab", { name: "LLM" });
    const fsBtn = screen.getByRole("tab", { name: "File System" });

    expect(llmBtn).toBeInTheDocument();
    expect(fsBtn).toBeInTheDocument();
    expect(llmBtn).toHaveAttribute("aria-selected", "true");
    expect(fsBtn).toHaveAttribute("aria-selected", "false");
  });

  it("switches to File System view with top-left 'Add file' and top-right 'Filter...'", async () => {
    mockApi({ extra: [noDocuments] });
    render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "NLP Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />,
    );

    const fsBtn = screen.getByRole("tab", { name: "File System" });
    await userEvent.click(fsBtn);

    expect(fsBtn).toHaveAttribute("aria-selected", "true");
    // Verify top-left "Add file" button
    expect(screen.getByRole("button", { name: "Add file" })).toBeInTheDocument();
    // Verify top-right filter input
    expect(screen.getByPlaceholderText("Filter...")).toBeInTheDocument();
    // Empty message
    expect(await screen.findByText(/No files yet/i)).toBeInTheDocument();
  });

  it("allows uploading files and switching back to LLM", async () => {
    mockUploads(makeDocument({ id: 21, filename: "research_paper.pdf", content_type: "application/pdf", total_chunks: 3 }));
    const { container } = render(
      <ProjectPage
        user={user}
        project={makeProject({ id: 1, title: "NLP Project" })}
        onBack={() => undefined}
        onProjectUpdated={() => undefined}
      />,
    );

    // Switch to file system
    await userEvent.click(screen.getByRole("tab", { name: "File System" }));

    // Upload a file via hidden file input
    const file = new File(["test data"], "research_paper.pdf", { type: "application/pdf" });
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await userEvent.upload(fileInput, file);

    // Verify rectangular card with file name appears
    expect(await screen.findByText("research_paper.pdf")).toBeInTheDocument();
    expect(screen.getByText("PDF")).toBeInTheDocument();

    // Filter works
    const filterInput = screen.getByPlaceholderText("Filter...");
    await userEvent.type(filterInput, "zzz");
    expect(screen.queryByText("research_paper.pdf")).not.toBeInTheDocument();
    expect(screen.getByText(/No files match/i)).toBeInTheDocument();

    await userEvent.clear(filterInput);
    expect(screen.getByText("research_paper.pdf")).toBeInTheDocument();

    // Switch back to LLM
    await userEvent.click(screen.getByRole("tab", { name: "LLM" }));
    expect(screen.getByPlaceholderText("Ask your expert team...")).toBeInTheDocument();
  });
});
