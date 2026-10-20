import type { AgentProgress } from "../types";

export const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

async function readChatEvents<T>(response: Response, onProgress: (event: AgentProgress) => void): Promise<T> {
  if (!response.body) throw new Error("Chat response stream is unavailable.");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = done ? "" : lines.pop()!;
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.type === "progress") onProgress(event.data);
        else if (event.type === "result") return event.data as T;
        else if (event.type === "error") throw new Error(event.detail || "Chat processing failed.");
      }
      if (done) throw new Error("Chat connection closed before the answer completed. Please retry.");
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

export function apiError(payload: unknown, fallback: string): string {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return fallback;
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") return detail[0].msg.replace(/^Value error, /, "");
  return fallback;
}

export async function apiRequest<T>(path: string, options?: RequestInit, onProgress?: (event: AgentProgress) => void): Promise<T> {
  const isChat = /^\/api\/projects\/\d+\/chat$/.test(path);
  const controller = isChat ? new AbortController() : undefined;
  let timedOut = false;
  const abort = () => controller?.abort();
  options?.signal?.addEventListener("abort", abort, { once: true });
  if (options?.signal?.aborted) abort();
  const timer = controller ? setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, 210_000) : undefined;
  try {
    const response = await fetch(`${API_URL}${path}`, {
      ...options,
      signal: controller?.signal ?? options?.signal,
      credentials: "include",
      headers: {
        ...(options?.body ? { "Content-Type": "application/json" } : {}),
        ...(isChat && onProgress ? { Accept: "application/x-ndjson" } : {}),
        ...options?.headers,
      },
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const error = new Error(apiError(payload, "Unable to complete the request.")) as Error & { status?: number };
      error.status = response.status;
      throw error;
    }
    if (response.status === 204) return undefined as T;
    if (onProgress && response.headers?.get("content-type")?.includes("application/x-ndjson")) {
      return await readChatEvents<T>(response, onProgress);
    }
    return await response.json() as T;
  } catch (error) {
    if (timedOut) throw new Error("Document processing timed out. Please narrow the question scope.");
    throw error;
  } finally {
    if (timer !== undefined) clearTimeout(timer);
    options?.signal?.removeEventListener("abort", abort);
  }
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const response = await fetch(`${API_URL}${path}`, { credentials: "include" });
  if (!response.ok) {
    const payload = await response.json().catch(() => null);
    throw new Error(apiError(payload, "Unable to download the file."));
  }
  const blob = typeof response.blob === "function" ? await response.blob() : new Blob([JSON.stringify(await response.json())]);
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
