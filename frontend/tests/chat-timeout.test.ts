import { afterEach, describe, expect, it, vi } from "vitest";
import { apiRequest } from "../src/api/client";

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

function hangingFetch() {
  return vi.fn((_url: string, options: RequestInit) => new Promise((_resolve, reject) => {
    options.signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError")), { once: true });
  }));
}

describe("hidden Chat timeout", () => {
  it("aborts at 210 seconds and clears its timer", async () => {
    vi.useFakeTimers();
    const fetch = hangingFetch(); vi.stubGlobal("fetch", fetch);
    const pending = apiRequest("/api/projects/1/chat", { method: "POST", body: "{}" });
    const assertion = expect(pending).rejects.toThrow("timed out");
    await vi.advanceTimersByTimeAsync(210_000);
    await assertion;
    expect(fetch.mock.calls[0][1].signal?.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("propagates lifecycle cancellation and removes the timeout", async () => {
    vi.useFakeTimers();
    const fetch = hangingFetch(); vi.stubGlobal("fetch", fetch);
    const controller = new AbortController();
    const pending = apiRequest("/api/projects/1/chat", { signal: controller.signal });
    const assertion = expect(pending).rejects.toThrow("Aborted");
    controller.abort(); await assertion;
    expect(fetch.mock.calls[0][1].signal?.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("keeps the request body and response protocol unchanged", async () => {
    vi.useFakeTimers();
    const body = JSON.stringify({ query: "q", history: [], top_k: 4, mode: "hybrid" });
    const reply = { answer: "answer", sources: [], model: "test", provider: "online" };
    const fetch = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => reply });
    vi.stubGlobal("fetch", fetch);
    expect(await apiRequest("/api/projects/1/chat", { method: "POST", body })).toEqual(reply);
    expect(fetch.mock.calls[0][1].body).toBe(body);
    expect(vi.getTimerCount()).toBe(0);
  });
});
