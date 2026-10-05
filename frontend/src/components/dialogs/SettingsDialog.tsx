import React from "react";
import type { UserSettings, TestEmbeddingResult, TestChatResult } from "../../types";
import { apiRequest } from "../../api/client";
import { useEscapeKey } from "../../hooks/useEscapeKey";
import { PreprocessorSettings } from "../settings/PreprocessorSettings";

export function SettingsDialog({ onClose }: { onClose: () => void }) {
  const [activeTab, setActiveTab] = React.useState<"embedding" | "llm" | "preprocessor">("embedding");
  const [loading, setLoading] = React.useState(true);
  const [saving, setSaving] = React.useState(false);
  const [detecting, setDetecting] = React.useState(false);
  const [testingEmbed, setTestingEmbed] = React.useState(false);
  const [testingChat, setTestingChat] = React.useState(false);
  const [testResult, setTestResult] = React.useState<TestEmbeddingResult | null>(null);
  const [chatResult, setChatResult] = React.useState<TestChatResult | null>(null);
  const [saveSuccess, setSaveSuccess] = React.useState(false);
  const [error, setError] = React.useState("");

  // Embedding state (only ollama and online)
  const [embedProvider, setEmbedProvider] = React.useState<"ollama" | "online">("ollama");
  const [embedBaseUrl, setEmbedBaseUrl] = React.useState("http://localhost:11434");
  const [embedModel, setEmbedModel] = React.useState("nomic-embed-text");
  const [embedDimension, setEmbedDimension] = React.useState(768);
  const [embedApiKey, setEmbedApiKey] = React.useState("");
  const [detectedModels, setDetectedModels] = React.useState<string[]>([]);
  const [embedTestPrompt, setEmbedTestPrompt] = React.useState("Knowledge Hub vector search test query");

  // LLM state (only ollama and online)
  const [llmProvider, setLlmProvider] = React.useState<"ollama" | "online">("ollama");
  const [llmBaseUrl, setLlmBaseUrl] = React.useState("http://localhost:11434");
  const [llmModel, setLlmModel] = React.useState("llama3.2");
  const [llmApiKey, setLlmApiKey] = React.useState("");
  const [llmTestPrompt, setLlmTestPrompt] = React.useState("Respond with a short greeting and confirm Knowledge Hub LLM is connected.");

  useEscapeKey(onClose);

  React.useEffect(() => {
    apiRequest<UserSettings>("/api/settings")
      .then((settings) => {
        if (settings) {
          const eProv =
            settings.embedding_provider === "online" ||
            settings.embedding_provider === "openai" ||
            settings.embedding_provider === "custom"
              ? "online"
              : "ollama";
          setEmbedProvider(eProv);
          setEmbedBaseUrl(
            settings.embedding_base_url ||
              (eProv === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1")
          );
          setEmbedModel(
            settings.embedding_model ||
              (eProv === "ollama" ? "nomic-embed-text" : "text-embedding-3-small")
          );
          setEmbedDimension(settings.embedding_dimension || (eProv === "ollama" ? 768 : 1536));
          setEmbedApiKey(settings.embedding_api_key || "");

          const lProv =
            settings.chat_provider === "online" ||
            settings.chat_provider === "openai" ||
            settings.chat_provider === "custom"
              ? "online"
              : "ollama";
          setLlmProvider(lProv);
          setLlmBaseUrl(
            settings.chat_base_url ||
              (lProv === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1")
          );
          setLlmModel(settings.chat_model || (lProv === "ollama" ? "llama3.2" : "gpt-4o"));
          setLlmApiKey(settings.chat_api_key || "");
        }
      })
      .catch((err) => {
        setError(err instanceof Error ? err.message : "Unable to load settings.");
      })
      .finally(() => setLoading(false));
  }, []);

  function handleEmbedProviderChange(next: "ollama" | "online") {
    setEmbedProvider(next);
    setTestResult(null);
    if (next === "ollama") {
      if (!embedBaseUrl || embedBaseUrl.includes("openai.com")) setEmbedBaseUrl("http://localhost:11434");
      if (!embedModel || embedModel.includes("text-embedding")) setEmbedModel("nomic-embed-text");
      if (embedDimension === 1536 || embedDimension === 3072) setEmbedDimension(768);
    } else {
      if (!embedBaseUrl || embedBaseUrl.includes("localhost")) setEmbedBaseUrl("https://api.openai.com/v1");
      if (!embedModel || embedModel.includes("nomic") || embedModel.includes("bge")) setEmbedModel("text-embedding-3-small");
      if (embedDimension === 768 || embedDimension === 1024 || embedDimension === 384) setEmbedDimension(1536);
    }
  }

  function handleLlmProviderChange(next: "ollama" | "online") {
    setLlmProvider(next);
    setChatResult(null);
    if (next === "ollama") {
      if (!llmBaseUrl || llmBaseUrl.includes("openai.com")) setLlmBaseUrl("http://localhost:11434");
      if (!llmModel || llmModel.includes("gpt")) setLlmModel("llama3.2");
    } else {
      if (!llmBaseUrl || llmBaseUrl.includes("localhost")) setLlmBaseUrl("https://api.openai.com/v1");
      if (!llmModel || llmModel.includes("llama")) setLlmModel("gpt-4o");
    }
  }

  async function runEmbeddingTest(promptText?: string) {
    setDetecting(true);
    setTestingEmbed(true);
    setTestResult(null);
    setError("");
    try {
      const res = await apiRequest<TestEmbeddingResult>("/api/settings/test-embedding", {
        method: "POST",
        body: JSON.stringify({
          provider: embedProvider,
          base_url: embedBaseUrl.trim(),
          model: embedModel.trim(),
          dimension: Number(embedDimension) || 768,
          api_key: embedApiKey.trim(),
          test_prompt: promptText !== undefined ? promptText : embedTestPrompt.trim(),
        }),
      });
      setTestResult(res);
      if (res.available_models && res.available_models.length > 0) {
        setDetectedModels(res.available_models);
      }
      if (res.detected_dimension) {
        setEmbedDimension(res.detected_dimension);
      }
    } catch (err) {
      setTestResult({
        success: false,
        message: err instanceof Error ? err.message : "Test request failed.",
        raw_output: err instanceof Error ? err.message : "Test request failed.",
      });
    } finally {
      setDetecting(false);
      setTestingEmbed(false);
    }
  }

  async function runChatTest() {
    setTestingChat(true);
    setChatResult(null);
    setError("");
    try {
      const res = await apiRequest<TestChatResult>("/api/settings/test-chat", {
        method: "POST",
        body: JSON.stringify({
          provider: llmProvider,
          base_url: llmBaseUrl.trim(),
          model: llmModel.trim(),
          prompt: llmTestPrompt.trim(),
          api_key: llmApiKey.trim(),
        }),
      });
      setChatResult(res);
    } catch (err) {
      setChatResult({
        success: false,
        message: err instanceof Error ? err.message : "Chat test failed.",
        raw_output: err instanceof Error ? err.message : "Chat test failed.",
      });
    } finally {
      setTestingChat(false);
    }
  }

  async function handleSave(event: React.FormEvent) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setSaveSuccess(false);
    try {
      await apiRequest<UserSettings>("/api/settings", {
        method: "PATCH",
        body: JSON.stringify({
          embedding_provider: embedProvider,
          embedding_base_url: embedBaseUrl.trim(),
          embedding_model: embedModel.trim(),
          embedding_dimension: Number(embedDimension),
          embedding_api_key: embedApiKey.trim(),
          chat_provider: llmProvider,
          chat_base_url: llmBaseUrl.trim(),
          chat_model: llmModel.trim(),
          chat_api_key: llmApiKey.trim(),
        }),
      });
      setSaveSuccess(true);
      setTimeout(() => setSaveSuccess(false), 3000);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to save settings.");
    } finally {
      setSaving(false);
    }
  }

  function getEmbedStatusHeader(res: TestEmbeddingResult) {
    if (!res.success) return "Connection Failed";
    if (res.detected_dimension !== undefined) {
      return res.dimension_match ? "Connection Successful" : "Dimension Mismatch";
    }
    if (res.available_models && res.available_models.length > 0) {
      return "Ollama Connected (Models Found)";
    }
    return "Connection Successful";
  }

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="settings-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="settings-modal-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <button className="dialog-close" onClick={onClose} aria-label="Close">
          x
        </button>

        {/* Left Sidebar inside dialog */}
        <aside className="settings-modal-sidebar">
          <div className="modal-sidebar-header">
            <h2 id="settings-modal-title">Settings</h2>
            <span>Preferences</span>
          </div>
          <nav className="modal-sidebar-nav" role="tablist">
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "embedding"}
              className={`modal-nav-item ${activeTab === "embedding" ? "active" : ""}`}
              onClick={() => setActiveTab("embedding")}
            >
              <div className="nav-text">
                <strong>Embedding</strong>
                <small>Vector Models</small>
              </div>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "llm"}
              className={`modal-nav-item ${activeTab === "llm" ? "active" : ""}`}
              onClick={() => setActiveTab("llm")}
            >
              <div className="nav-text">
                <strong>LLM</strong>
                <small>Chat Models</small>
              </div>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "preprocessor"}
              className={`modal-nav-item ${activeTab === "preprocessor" ? "active" : ""}`}
              onClick={() => setActiveTab("preprocessor")}
            >
              <div className="nav-text">
                <strong>Pre-processing</strong>
                <small>File Conversion</small>
              </div>
            </button>
          </nav>
        </aside>

        {/* Right Content Panel */}
        <div className="settings-modal-content">
          {activeTab === "preprocessor" ? (
            <PreprocessorSettings />
          ) : loading ? (
            <div className="settings-loading">Loading settings...</div>
          ) : (
            <form onSubmit={handleSave} className="modal-form">
              {activeTab === "embedding" ? (
                <>
                  <div className="modal-tab-header">
                    <h3>Embedding Model</h3>
                    <p>Configure text embedding provider and dimensionality for pgvector search.</p>
                  </div>

                  <div className="provider-segmented">
                    <button
                      type="button"
                      className={`provider-seg-btn ${embedProvider === "ollama" ? "active" : ""}`}
                      onClick={() => handleEmbedProviderChange("ollama")}
                    >
                      Ollama (Local)
                    </button>
                    <button
                      type="button"
                      className={`provider-seg-btn ${embedProvider === "online" ? "active" : ""}`}
                      onClick={() => handleEmbedProviderChange("online")}
                    >
                      Online Model
                    </button>
                  </div>

                  <div className="modal-field">
                    <label htmlFor="embed-base-url">
                      {embedProvider === "ollama" ? "Ollama Base URL" : "API Base URL"}
                    </label>
                    <input
                      id="embed-base-url"
                      className="modal-input"
                      value={embedBaseUrl}
                      onChange={(e) => setEmbedBaseUrl(e.target.value)}
                      placeholder={embedProvider === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"}
                      required
                    />
                    {embedProvider === "ollama" && (
                      <small className="modal-hint">
                        Default: http://localhost:11434 (use host.docker.internal if backend is in Docker)
                      </small>
                    )}
                  </div>

                  {embedProvider === "online" && (
                    <div className="modal-field">
                      <label htmlFor="embed-api-key">API Key</label>
                      <input
                        id="embed-api-key"
                        className="modal-input"
                        type="password"
                        value={embedApiKey}
                        onChange={(e) => setEmbedApiKey(e.target.value)}
                        placeholder="sk-..."
                      />
                    </div>
                  )}

                  <div className="modal-field">
                    <div className="field-top-row">
                      <label htmlFor="embed-model-name">Model Name</label>
                      {embedProvider === "ollama" && (
                        <button
                          type="button"
                          className="detect-btn"
                          onClick={() => runEmbeddingTest()}
                          disabled={detecting || !embedBaseUrl.trim()}
                          title="Detect Ollama models and auto-verify dimensions"
                        >
                          {detecting ? "Detecting..." : "Detect"}
                        </button>
                      )}
                    </div>
                    <input
                      id="embed-model-name"
                      className="modal-input"
                      value={embedModel}
                      onChange={(e) => setEmbedModel(e.target.value)}
                      placeholder={embedProvider === "ollama" ? "nomic-embed-text" : "text-embedding-004"}
                      required
                    />
                  </div>

                  {embedProvider === "ollama" && detectedModels.length > 0 && (
                    <div className="detected-models-box">
                      <span>Detected in Ollama:</span>
                      <div className="detected-tags">
                        {detectedModels.map((m) => (
                          <button
                            key={m}
                            type="button"
                            className={`detected-tag ${embedModel === m ? "active" : ""}`}
                            onClick={() => setEmbedModel(m)}
                          >
                            {m}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="modal-field">
                    <label htmlFor="embed-dimension">Vector Dimension</label>
                    <input
                      id="embed-dimension"
                      className="modal-input"
                      type="number"
                      min="1"
                      max="16384"
                      value={embedDimension}
                      onChange={(e) => setEmbedDimension(Number(e.target.value))}
                      required
                    />
                    <small className="modal-hint">
                      Vector index length (e.g. 768 for nomic, 1024 for bge, 1536 for OpenAI)
                    </small>
                  </div>

                  {/* Dedicated Test Section & Output Console */}
                  <div className="test-section">
                    <div className="test-section-header">
                      <h4>Test Model &amp; Live Output</h4>
                      <button
                        type="button"
                        className="test-run-btn"
                        onClick={() => runEmbeddingTest()}
                        disabled={testingEmbed || !embedModel.trim() || !embedBaseUrl.trim()}
                      >
                        {testingEmbed ? "Running Test..." : "Run Embedding Test"}
                      </button>
                    </div>
                    <div className="modal-field">
                      <label htmlFor="embed-test-prompt">Test Input Text</label>
                      <input
                        id="embed-test-prompt"
                        className="modal-input modal-input-sm"
                        value={embedTestPrompt}
                        onChange={(e) => setEmbedTestPrompt(e.target.value)}
                        placeholder="Enter sample query to test embedding vector..."
                      />
                    </div>

                    {testResult && (
                      <div className="test-console">
                        <div className="test-console-top">
                          <div className="console-title">
                            {getEmbedStatusHeader(testResult)}
                          </div>
                          <div className="console-badges">
                            {testResult.latency_ms !== undefined && (
                              <span className="console-badge info">{testResult.latency_ms}ms</span>
                            )}
                            {testResult.detected_dimension !== undefined && (
                              <span className={`console-badge ${testResult.dimension_match ? "success" : "warning"}`}>
                                {testResult.detected_dimension}d {testResult.dimension_match ? "MATCH" : "MISMATCH"}
                              </span>
                            )}
                            {!testResult.success && (
                              <span className="console-badge error">ERROR</span>
                            )}
                          </div>
                        </div>
                        <pre className="console-body">
                          {testResult.raw_output || testResult.message}
                        </pre>
                        {testResult.detected_dimension && !testResult.dimension_match && (
                          <div className="console-actions">
                            <button
                              type="button"
                              className="autofix-btn"
                              onClick={() => {
                                setEmbedDimension(testResult.detected_dimension!);
                                setTestResult({ ...testResult, dimension_match: true });
                              }}
                            >
                              Auto-set Dimension to {testResult.detected_dimension}
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                </>
              ) : (
                <>
                  <div className="modal-tab-header">
                    <h3>LLM / Chat Model</h3>
                    <p>Configure the generation model used by your workspace AI agents.</p>
                  </div>

                  <div className="provider-segmented">
                    <button
                      type="button"
                      className={`provider-seg-btn ${llmProvider === "ollama" ? "active" : ""}`}
                      onClick={() => handleLlmProviderChange("ollama")}
                    >
                      Ollama (Local)
                    </button>
                    <button
                      type="button"
                      className={`provider-seg-btn ${llmProvider === "online" ? "active" : ""}`}
                      onClick={() => handleLlmProviderChange("online")}
                    >
                      Online Model
                    </button>
                  </div>

                  <div className="modal-field">
                    <label htmlFor="llm-base-url">
                      {llmProvider === "ollama" ? "Ollama Base URL" : "API Base URL"}
                    </label>
                    <input
                      id="llm-base-url"
                      className="modal-input"
                      value={llmBaseUrl}
                      onChange={(e) => setLlmBaseUrl(e.target.value)}
                      placeholder={llmProvider === "ollama" ? "http://localhost:11434" : "https://api.openai.com/v1"}
                      required
                    />
                  </div>

                  {llmProvider === "online" && (
                    <div className="modal-field">
                      <label htmlFor="llm-api-key">API Key</label>
                      <input
                        id="llm-api-key"
                        className="modal-input"
                        type="password"
                        value={llmApiKey}
                        onChange={(e) => setLlmApiKey(e.target.value)}
                        placeholder="sk-..."
                      />
                    </div>
                  )}

                  <div className="modal-field">
                    <label htmlFor="llm-model-name">Model Name</label>
                    <input
                      id="llm-model-name"
                      className="modal-input"
                      value={llmModel}
                      onChange={(e) => setLlmModel(e.target.value)}
                      placeholder={llmProvider === "ollama" ? "llama3.2" : "gpt-4o"}
                      required
                    />
                  </div>

                  {/* Dedicated Test Section & Output Console for LLM */}
                  <div className="test-section">
                    <div className="test-section-header">
                      <h4>Test LLM &amp; Live Output</h4>
                      <button
                        type="button"
                        className="test-run-btn"
                        onClick={runChatTest}
                        disabled={testingChat || !llmModel.trim() || !llmBaseUrl.trim()}
                      >
                        {testingChat ? "Generating..." : "Run Chat Test"}
                      </button>
                    </div>
                    <div className="modal-field">
                      <label htmlFor="llm-test-prompt">Test Prompt</label>
                      <input
                        id="llm-test-prompt"
                        className="modal-input modal-input-sm"
                        value={llmTestPrompt}
                        onChange={(e) => setLlmTestPrompt(e.target.value)}
                        placeholder="Enter a prompt to test LLM generation..."
                      />
                    </div>

                    {chatResult && (
                      <div className="test-console">
                        <div className="test-console-top">
                          <div className="console-title">
                            {chatResult.success ? "LLM Generation Successful" : "Generation Failed"}
                          </div>
                          <div className="console-badges">
                            {chatResult.latency_ms !== undefined && (
                              <span className="console-badge info">{chatResult.latency_ms}ms</span>
                            )}
                            <span className={`console-badge ${chatResult.success ? "success" : "error"}`}>
                              {chatResult.success ? "OK" : "ERROR"}
                            </span>
                          </div>
                        </div>
                        <pre className="console-body">
                          {chatResult.raw_output || chatResult.message}
                        </pre>
                      </div>
                    )}
                  </div>
                </>
              )}

              <div className="modal-actions-footer">
                <div className="footer-status-text">
                  {saveSuccess && <span className="save-indicator">Settings saved successfully.</span>}
                  {error && <span className="error-indicator">{error}</span>}
                </div>
                <button type="submit" className="modal-save-btn" disabled={saving}>
                  {saving ? "Saving..." : "Save Settings"}
                </button>
              </div>
            </form>
          )}
        </div>
      </section>
    </div>
  );
}

export const SettingsSidebar = SettingsDialog;
