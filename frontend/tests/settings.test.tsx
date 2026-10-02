import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { SettingsDialog, SettingsSidebar, Workspace, type UserSettings } from "../src/main";
import { makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const defaultSettings: UserSettings = {
  user_id: 1,
  embedding_provider: "ollama",
  embedding_base_url: "http://localhost:11434",
  embedding_model: "nomic-embed-text",
  embedding_dimension: 768,
  embedding_api_key: "",
  chat_provider: "ollama",
  chat_base_url: "http://localhost:11434",
  chat_model: "llama3.2",
  chat_api_key: "",
};

describe("SettingsSidebar (Left Sidebar)", () => {
  it("loads and displays existing embedding settings in the sidebar", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);

    expect(await screen.findByDisplayValue("http://localhost:11434")).toBeInTheDocument();
    expect(screen.getByDisplayValue("nomic-embed-text")).toBeInTheDocument();
    expect(screen.getByDisplayValue("768")).toBeInTheDocument();
  });

  it("switches to Online model mode and reveals API Key input", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const onlineTab = screen.getByRole("button", { name: /Online/i });
    await userEvent.click(onlineTab);

    expect(screen.getByLabelText(/API Key/i)).toBeInTheDocument();
    expect(screen.getByDisplayValue("https://api.openai.com/v1")).toBeInTheDocument();
  });

  it("allows manually typing model name and dimension", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const modelInput = screen.getByLabelText(/Model Name/i);
    await userEvent.clear(modelInput);
    await userEvent.type(modelInput, "custom-embed-v2");

    const dimInput = screen.getByLabelText(/Vector Dimension/i);
    await userEvent.clear(dimInput);
    await userEvent.type(dimInput, "512");

    expect(modelInput).toHaveValue("custom-embed-v2");
    expect(dimInput).toHaveValue(512);
  });

  it("runs detection to auto-fill detected models and dimension", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
        {
          method: "POST",
          path: "/api/settings/test-embedding",
          body: {
            success: true,
            message: "Connection successful! Model returned 768d vector (35ms).",
            detected_dimension: 768,
            dimension_match: true,
            latency_ms: 35.2,
            available_models: ["nomic-embed-text:latest", "llama3.2:latest"],
          },
        },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const detectBtn = screen.getByRole("button", { name: /Detect/i });
    await userEvent.click(detectBtn);

    expect(await screen.findByText("Connection Successful")).toBeInTheDocument();
    expect(screen.getByText(/Detected in Ollama:/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "nomic-embed-text:latest" })).toBeInTheDocument();
  });

  it("handles dimension mismatch and allows auto-fix", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
        {
          method: "POST",
          path: "/api/settings/test-embedding",
          body: {
            success: true,
            message: "Connected, but detected dimension is 1024 (configured: 768).",
            detected_dimension: 1024,
            dimension_match: false,
            latency_ms: 40,
          },
        },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);
    await screen.findByDisplayValue("768");

    const detectBtn = screen.getByRole("button", { name: /Detect/i });
    await userEvent.click(detectBtn);

    expect(await screen.findByText(/Dimension Mismatch/i)).toBeInTheDocument();
    const autofixBtn = screen.getByRole("button", { name: /Auto-set Dimension to 1024/i });
    await userEvent.click(autofixBtn);

    expect(screen.getByDisplayValue("1024")).toBeInTheDocument();
  });

  it("saves updated settings via PATCH /api/settings", async () => {
    const api = mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
        {
          method: "PATCH",
          path: "/api/settings",
          body: {
            ...defaultSettings,
            embedding_model: "my-custom-model",
            embedding_dimension: 1024,
          },
        },
      ],
    });

    render(<SettingsSidebar onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const modelInput = screen.getByLabelText(/Model Name/i);
    await userEvent.clear(modelInput);
    await userEvent.type(modelInput, "my-custom-model");

    const dimInput = screen.getByLabelText(/Vector Dimension/i);
    await userEvent.clear(dimInput);
    await userEvent.type(dimInput, "1024");

    const saveBtn = screen.getByRole("button", { name: /Save Settings/i });
    await userEvent.click(saveBtn);

    expect(await screen.findByText(/Settings saved successfully/i)).toBeInTheDocument();
    const patchCall = api.calls.find((c) => c.method === "PATCH" && c.path === "/api/settings");
    expect(patchCall).toBeDefined();
    expect((patchCall?.body as any)?.embedding_model).toBe("my-custom-model");
    expect((patchCall?.body as any)?.embedding_dimension).toBe(1024);
  });

  it("opens left sidebar from Workspace dashboard button", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
      ],
    });

    render(<Workspace user={makeUser()} onLogout={() => undefined} />);

    const settingsBtn = screen.getByRole("button", { name: /Settings/i });
    await userEvent.click(settingsBtn);

    expect(await screen.findByRole("dialog", { name: /Settings/i })).toBeInTheDocument();
  });

  it("switches between Embedding and LLM tabs via the internal left sidebar", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
      ],
    });

    render(<SettingsDialog onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const llmTab = screen.getByRole("tab", { name: /LLM/i });
    await userEvent.click(llmTab);

    expect(screen.getByText("LLM / Chat Model")).toBeInTheDocument();
    expect(screen.getByDisplayValue("llama3.2")).toBeInTheDocument();

    const embedTab = screen.getByRole("tab", { name: /Embedding/i });
    await userEvent.click(embedTab);
    expect(screen.getByText("Embedding Model")).toBeInTheDocument();
  });

  it("runs embedding test and displays vector output console", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
        {
          method: "POST",
          path: "/api/settings/test-embedding",
          body: {
            success: true,
            status: "verified",
            message: "Model returned 768-dimensional vector (18ms).",
            detected_dimension: 768,
            dimension_match: true,
            latency_ms: 18.5,
            sample_vector: [-0.0312, 0.0541, -0.0098, 0.0215],
            raw_output: "> Endpoint: http://localhost:11434/api/embeddings\n> Status: 200 OK (18.5ms)\n> Sample Vector: [-0.0312, 0.0541]",
          },
        },
      ],
    });

    render(<SettingsDialog onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const runBtn = screen.getByRole("button", { name: /Run Embedding Test/i });
    await userEvent.click(runBtn);

    expect(await screen.findByText(/768d MATCH/i)).toBeInTheDocument();
    expect(screen.getAllByText(/18.5ms/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Sample Vector/i)).toBeInTheDocument();
  });

  it("runs LLM chat test and displays response in output console", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/settings", body: defaultSettings },
        {
          method: "POST",
          path: "/api/settings/test-chat",
          body: {
            success: true,
            status: "verified",
            message: "LLM responded in 120ms.",
            response_text: "Hello! Knowledge Hub is ready.",
            latency_ms: 120.4,
            raw_output: "> Status: 200 OK (120.4ms)\n> Output:\nHello! Knowledge Hub is ready.",
          },
        },
      ],
    });

    render(<SettingsDialog onClose={() => undefined} />);
    await screen.findByDisplayValue("nomic-embed-text");

    const llmTab = screen.getByRole("tab", { name: /LLM/i });
    await userEvent.click(llmTab);

    const chatRunBtn = screen.getByRole("button", { name: /Run Chat Test/i });
    await userEvent.click(chatRunBtn);

    expect(await screen.findByText(/LLM Generation Successful/i)).toBeInTheDocument();
    expect(screen.getAllByText(/120.4ms/i).length).toBeGreaterThan(0);
    expect(screen.getByText(/Hello! Knowledge Hub is ready/i)).toBeInTheDocument();
  });
});
