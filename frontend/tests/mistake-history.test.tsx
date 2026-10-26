import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { MistakeHistory } from "../src/components/study/MistakeHistory";
import { StudyPanel } from "../src/components/study/StudyPanel";
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const row = { source: "quiz", attempt_id: 8, question_id: 7, concept_name: "Concept", payload: { question: "Which one?", options: ["A","B","C"], answer: 0 }, response: { selected: 1 }, marking: null, created_at: "2026-10-26T00:00:00Z", review_status: "not_reviewed", reviewed_updated_at: null };
it("saves the exact mistake status and starts its targeted review", async () => {
  const writes: { url: string; status: string }[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string, options?: RequestInit) => {
    if (options?.method === "PATCH") {
      const { status } = JSON.parse(String(options.body)); writes.push({ url, status });
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ ...row, review_status: status }) });
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => ({ items: [row], next_offset: null }) });
  }));
  const review = vi.fn();
  render(<MistakeHistory projectId={1} onReview={review} />);
  const status = await screen.findByRole("combobox", { name: "Review status quiz/8/7" });
  await userEvent.selectOptions(status, "reviewed");
  expect(status).toHaveValue("reviewed");
  await userEvent.click(screen.getByRole("button", { name: "Review this mistake" }));
  expect(writes.map(w => w.status)).toEqual(["reviewed", "in_progress"]);
  expect(writes[0].url).toContain("/mistakes/quiz/8/7");
  expect(review).toHaveBeenCalledWith(expect.stringContaining("attempt_id=8, question_id=7"));
});
it("keeps the Mistake history card on the Study home without a header shortcut", async () => {
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve({ ok: true, status: 200,
    json: async () => url.includes("/mistakes") ? { items: [], next_offset: null } : [] })));
  render(<StudyPanel projectId={1} />);
  const card = await screen.findByRole("button", { name: /Mistake history.*Review mistakes/ });
  expect(screen.queryByRole("button", { name: "Mistake history" })).not.toBeInTheDocument();
  await userEvent.click(card);
  expect(await screen.findByText("No recorded mistakes for this source yet.")).toBeVisible();
});
