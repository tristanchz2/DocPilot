import React from "react";
import { apiRequest } from "../../api/client";
import { ChatMarkdown } from "./ChatMarkdown";

export function KnowledgeExpansion({ projectId, query, answer }: { projectId: number; query: string; answer: string }) {
  const [content, setContent] = React.useState("");
  const [loading, setLoading] = React.useState(false);
  const [error, setError] = React.useState("");
  const pending = React.useRef<AbortController | null>(null);
  const cached = React.useRef(false);
  React.useEffect(() => () => { pending.current?.abort(); pending.current = null; }, []);

  const generate = async () => {
    if (pending.current || cached.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setError("");
    let timedOut = false;
    const timer = setTimeout(() => { timedOut = true; controller.abort(); }, 75000);
    try {
      const result = await apiRequest<{ content: string }>(`/api/projects/${projectId}/chat/expand`, {
        method: "POST", signal: controller.signal, body: JSON.stringify({ query, answer }),
      });
      if (pending.current !== controller) return;
      if (!result.content?.trim()) throw new Error("No related knowledge was returned. Please retry.");
      cached.current = true;
      setContent(result.content);
    } catch (err) {
      if (pending.current !== controller) return;
      setError(timedOut ? "Generation timed out. Please retry." : err instanceof Error ? err.message : "Could not generate related knowledge.");
    } finally {
      clearTimeout(timer);
      if (pending.current === controller) { pending.current = null; setLoading(false); }
    }
  };

  return <details className="chat-verification chat-knowledge-expansion" onToggle={(event) => {
    if (event.currentTarget.open && !error) void generate();
  }}>
    <summary><strong>Explore related knowledge</strong></summary>
    <div className="verification-body">
      <p>Model general knowledge · Not web-verified. This supplement is separate from the document-based answer and its verification.</p>
      {loading && <p role="status">Generating examples, comparisons and applications...</p>}
      {error && <div role="alert"><p>{error}</p><button type="button" onClick={() => void generate()}>Retry expansion</button></div>}
      {content && <ChatMarkdown text={content} />}
    </div>
  </details>;
}
