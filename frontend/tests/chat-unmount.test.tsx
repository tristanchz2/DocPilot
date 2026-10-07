import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/pages/ProjectPage/ProjectPage";
import { makeProject, makeUser } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it("aborts an in-flight Chat request when the page unmounts", async () => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  let signal: AbortSignal | undefined;
  vi.stubGlobal("fetch", vi.fn((url: string, options?: RequestInit) => {
    if (url.endsWith("/chat")) {
      signal = options?.signal ?? undefined;
      return new Promise((_resolve, reject) => signal?.addEventListener("abort", () => reject(new DOMException("Aborted", "AbortError"))));
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => [] });
  }));
  const page = render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  const input = screen.getByPlaceholderText("Ask your expert team...");
  await userEvent.type(input, "Summarize this document{Enter}");
  await waitFor(() => expect(signal).toBeDefined());
  page.unmount();
  expect(signal?.aborted).toBe(true);
});
