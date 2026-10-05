import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { PreprocessorSettings, SettingsDialog, type PreprocessorSettingsData, type UserSettings } from "../src/main";
import { mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const offline = "The Docling service isn't reachable at http://localhost:5001.";

const catalog: PreprocessorSettingsData = {
  file_types: [
    {
      id: "pdf",
      label: "PDF",
      extensions: [".pdf"],
      default_tool: "docling",
      selected_tool: "docling",
      tools: [{ id: "docling", label: "Docling", description: "Reads layout, tables and scans.", available: false, status_message: offline }],
    },
    {
      id: "word",
      label: "Word",
      extensions: [".doc", ".docx"],
      default_tool: "docling",
      selected_tool: "docling",
      tools: [{ id: "docling", label: "Docling", description: "Reads layout, tables and scans.", available: false, status_message: offline }],
    },
    {
      id: "markdown",
      label: "Markdown",
      extensions: [".md", ".markdown", ".txt"],
      default_tool: "llm-markdown",
      selected_tool: "llm-markdown",
      tools: [
        { id: "llm-markdown", label: "LLM normalization", description: "Reformats without changing the wording.", available: true, status_message: "" },
        { id: "docling", label: "Docling", description: "Reads layout, tables and scans.", available: false, status_message: offline },
        { id: "markdown-original", label: "Keep original", description: "Uses the file exactly as written.", available: true, status_message: "" },
      ],
    },
  ],
};

const settings: UserSettings = {
  user_id: 1,
  embedding_provider: "ollama",
  embedding_base_url: "http://localhost:11434",
  embedding_model: "nomic-embed-text",
  embedding_dimension: 768,
  chat_provider: "ollama",
  chat_base_url: "http://localhost:11434",
  chat_model: "llama3.2",
};

const loadCatalog = { method: "GET", path: "/api/settings/preprocessors", body: catalog };

async function openMarkdown() {
  await userEvent.click(await screen.findByRole("button", { name: /^Markdown/ }));
  return screen.getByRole("radiogroup", { name: "Pre-processor for Markdown files" });
}

describe("PreprocessorSettings", () => {
  it("shows one card per file type with the tool it uses", async () => {
    mockApi({ extra: [loadCatalog] });
    render(<PreprocessorSettings />);

    const markdown = await screen.findByRole("button", { name: /^Markdown/ });
    expect(markdown).toHaveTextContent("LLM normalization");
    expect(markdown).toHaveTextContent(".md .markdown .txt");
    expect(screen.getByRole("button", { name: /^PDF/ })).toHaveTextContent("Docling");
    const word = screen.getByRole("button", { name: /^Word/ });
    expect(word).toHaveTextContent("DOC/DOCX");
    expect(word).toHaveTextContent(".doc .docx");
  });

  it("flags file types whose tool is not ready", async () => {
    mockApi({ extra: [loadCatalog] });
    render(<PreprocessorSettings />);

    expect(await screen.findByRole("button", { name: /^PDF/ })).toHaveTextContent("Not ready");
    expect(screen.getByRole("button", { name: /^Markdown/ })).not.toHaveTextContent("Not ready");
  });

  it("asks for a file type before showing any tools", async () => {
    mockApi({ extra: [loadCatalog] });
    render(<PreprocessorSettings />);

    expect(await screen.findByText("Select a file type to see the tools that can process it.")).toBeInTheDocument();
    expect(screen.queryByRole("radiogroup")).not.toBeInTheDocument();
  });

  it("lists the tools for the chosen file type with the current one checked", async () => {
    mockApi({ extra: [loadCatalog] });
    render(<PreprocessorSettings />);

    const group = await openMarkdown();
    const radios = within(group).getAllByRole("radio");
    expect(radios.map((radio) => radio.textContent)).toEqual([
      expect.stringContaining("LLM normalization"),
      expect.stringContaining("Docling"),
      expect.stringContaining("Keep original"),
    ]);
    expect(within(group).getByRole("radio", { name: /^LLM normalization/ })).toHaveAttribute("aria-checked", "true");
    expect(within(group).getByRole("radio", { name: /^LLM normalization/ })).toHaveTextContent("Default");
    expect(within(group).getByRole("radio", { name: /^Docling/ })).toHaveTextContent(offline);
    expect(screen.getByRole("button", { name: /^Markdown/ })).toHaveAttribute("aria-pressed", "true");
  });

  it("saves a new choice and updates the card", async () => {
    const api = mockApi({
      extra: [
        loadCatalog,
        {
          method: "PATCH",
          path: "/api/settings/preprocessors/markdown",
          body: { file_type: "markdown", selected_tool: "markdown-original" },
        },
      ],
    });
    render(<PreprocessorSettings />);

    const group = await openMarkdown();
    await userEvent.click(within(group).getByRole("radio", { name: /^Keep original/ }));

    await waitFor(() =>
      expect(within(group).getByRole("radio", { name: /^Keep original/ })).toHaveAttribute("aria-checked", "true")
    );
    expect(api.calls).toContainEqual({
      method: "PATCH",
      path: "/api/settings/preprocessors/markdown",
      body: { tool: "markdown-original" },
    });
    expect(screen.getByRole("button", { name: /^Markdown/ })).toHaveTextContent("Keep original");
    expect(screen.getByRole("status")).toHaveTextContent("Markdown files you upload from now on will use Keep original.");
  });

  it("keeps the previous choice when saving fails", async () => {
    mockApi({
      extra: [
        loadCatalog,
        {
          method: "PATCH",
          path: "/api/settings/preprocessors/markdown",
          body: { detail: "'markdown-original' can't process Markdown files." },
          status: 422,
        },
      ],
    });
    render(<PreprocessorSettings />);

    const group = await openMarkdown();
    await userEvent.click(within(group).getByRole("radio", { name: /^Keep original/ }));

    expect(await screen.findByRole("alert")).toHaveTextContent("can't process Markdown files");
    expect(within(group).getByRole("radio", { name: /^LLM normalization/ })).toHaveAttribute("aria-checked", "true");
  });

  it("does not save when the current tool is clicked again", async () => {
    const api = mockApi({ extra: [loadCatalog] });
    render(<PreprocessorSettings />);

    const group = await openMarkdown();
    await userEvent.click(within(group).getByRole("radio", { name: /^LLM normalization/ }));
    expect(api.calls.some((call) => call.method === "PATCH")).toBe(false);
  });

  it("explains when the catalog cannot be loaded", async () => {
    mockApi({ extra: [{ method: "GET", path: "/api/settings/preprocessors", body: { detail: "Not authenticated" }, status: 401 }] });
    render(<PreprocessorSettings />);
    expect(await screen.findByRole("alert")).toHaveTextContent("Not authenticated");
  });
});

describe("Settings dialog", () => {
  it("opens the file pre-processor tab without the shared Save button", async () => {
    mockApi({ extra: [{ method: "GET", path: "/api/settings", body: settings }, loadCatalog] });
    render(<SettingsDialog onClose={() => undefined} />);

    expect(await screen.findByRole("button", { name: "Save Settings" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("tab", { name: /Pre-processing/ }));

    expect(screen.getByRole("heading", { name: "File Pre-processor" })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /^PDF/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save Settings" })).not.toBeInTheDocument();
  });
});
