import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { KnowledgeExpansion } from "../src/pages/ProjectPage/KnowledgeExpansion";

afterEach(() => vi.unstubAllGlobals());
const props = { projectId: 7, query: "What is encryption?", answer: "The source-grounded answer." };
const ok = { ok: true, status: 200, json: async () => ({ content: "## Example\nAn illustrative application." }) };

it("generates only when opened and reuses the result", async () => {
  const fetch = vi.fn().mockResolvedValue(ok);
  vi.stubGlobal("fetch", fetch);
  render(<KnowledgeExpansion {...props} />);
  expect(fetch).not.toHaveBeenCalled();
  await userEvent.click(screen.getByText("Explore related knowledge"));
  expect(await screen.findByText("An illustrative application.")).toBeVisible();
  expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ query: props.query, answer: props.answer });
  expect(fetch.mock.calls[0][0]).toContain("/api/projects/7/chat/expand");
  await userEvent.click(screen.getByText("Explore related knowledge"));
  await userEvent.click(screen.getByText("Explore related knowledge"));
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("allows retry after a failed expansion", async () => {
  const fetch = vi.fn().mockRejectedValueOnce(new Error("Model unavailable")).mockResolvedValueOnce(ok);
  vi.stubGlobal("fetch", fetch);
  render(<KnowledgeExpansion {...props} />);
  await userEvent.click(screen.getByText("Explore related knowledge"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Model unavailable");
  await userEvent.click(screen.getByText("Retry expansion"));
  expect(await screen.findByText("An illustrative application.")).toBeVisible();
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("does not duplicate a pending request and cancels on unmount", async () => {
  const fetch = vi.fn(() => new Promise(() => {}));
  vi.stubGlobal("fetch", fetch);
  const view = render(<KnowledgeExpansion {...props} />);
  await userEvent.click(screen.getByText("Explore related knowledge"));
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(1));
  expect(screen.getByRole("status")).toHaveTextContent(/^Generating, please wait for a while$/);
  expect(screen.queryByText(/Model general knowledge/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("Explore related knowledge"));
  await userEvent.click(screen.getByText("Explore related knowledge"));
  expect(fetch).toHaveBeenCalledTimes(1);
  const signal = (fetch.mock.calls as unknown as [string, RequestInit][])[0][1].signal;
  view.unmount();
  expect(signal?.aborted).toBe(true);
});
