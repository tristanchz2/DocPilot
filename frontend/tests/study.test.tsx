import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import type { ConceptProgress, FlashcardItem, QuizItem, StudyAttemptResult } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const PROGRESS: ConceptProgress[] = [
  { concept_id: 1, name: "Gradient Descent", chunk_count: 2, flashcards: 1, quizzes: 1, attempts: 3, correct: 2, mastery: 0.67, last_attempt_at: "2026-10-10T08:00:00Z" },
  { concept_id: 2, name: "Backpropagation", chunk_count: 1, flashcards: 0, quizzes: 0, attempts: 0, correct: 0, mastery: null, last_attempt_at: null },
];

const SOURCE = { chunk_id: 40, document_id: 7, filename: "week1.md", chunk_index: 0, content: "Gradient descent minimises the loss by stepping against the gradient." };
const EXPLANATION = "The passage says the step goes against the gradient.";

function card(overrides: Partial<FlashcardItem> = {}): FlashcardItem {
  return {
    id: 100,
    project_id: 1,
    concept_id: 1,
    concept_name: "Gradient Descent",
    kind: "flashcard",
    payload: { front: "What does gradient descent minimise?", back: "The loss, by stepping against the gradient." },
    sources: [SOURCE],
    stats: { attempts: 0, correct: 0, last_correct: null, last_attempt_at: null },
    starred: false,
    mistake: false,
    verified: false,
    verification: "",
    created_at: "2026-10-10T08:00:00Z",
    ...overrides,
  };
}

function question(overrides: Partial<QuizItem> = {}): QuizItem {
  return {
    id: 200,
    project_id: 1,
    concept_id: 1,
    concept_name: "Gradient Descent",
    kind: "quiz",
    payload: { question: "Which direction does gradient descent step?", options: ["Against the gradient", "Along the gradient", "Sideways", "It doesn't move"] },
    sources: [SOURCE],
    stats: { attempts: 0, correct: 0, last_correct: null, last_attempt_at: null },
    starred: false,
    mistake: false,
    verified: false,
    verification: "",
    created_at: "2026-10-10T08:00:00Z",
    ...overrides,
  };
}

function renderStudy(items: (FlashcardItem | QuizItem)[], progress = PROGRESS, extra: Parameters<typeof mockApi>[0]["extra"] = []) {
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/1/documents", body: [] },
      { method: "GET", path: "/api/projects/1/study/items", body: items },
      { method: "GET", path: "/api/projects/1/study/progress", body: progress },
      ...extra,
    ],
  });
  render(<ProjectPage user={makeUser()} project={makeProject({ id: 1, title: "ML" })} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  return api;
}

async function openCountPicker() {
  await userEvent.click(screen.getByRole("button", { name: /How many to generate/ }));
  return screen.findByRole("menu", { name: "How many to generate" });
}

async function openFlashcards(setIndex?: number) {
  await userEvent.click(await screen.findByRole("button", { name: /Flashcards/ }));
  if (setIndex !== undefined) {
    const setBtn = await screen.findByRole("button", { name: new RegExp(`Set ${setIndex}`) });
    await userEvent.click(setBtn);
  }
}

async function openQuiz(setIndex?: number) {
  await userEvent.click(await screen.findByRole("button", { name: /Quiz/ }));
  if (setIndex !== undefined) {
    const setBtn = await screen.findByRole("button", { name: new RegExp(`Set ${setIndex}`) });
    await userEvent.click(setBtn);
  }
}

describe("study panel", () => {
  it.each(["flashcard", "quiz"])("allows %s generation to recover missing concepts", async (kind) => {
    const api = renderStudy([], [], [
      { method: "POST", path: "/api/projects/1/study/generate", status: 201,
        body: { items: [kind === "quiz" ? question() : card()], dropped: 0, checked: true } },
    ]);
    if (kind === "quiz") await openQuiz(); else await openFlashcards();
    const button = screen.getByRole("button", { name: kind === "quiz" ? "Generate 5 questions" : "Generate 5 flashcards" });
    expect(button).toBeEnabled();
    expect(screen.getByText(/Generate will try to extract/)).toBeVisible();
    await userEvent.click(button);
    expect(await screen.findByText(kind === "quiz" ? "Which direction does gradient descent step?" : "What does gradient descent minimise?")).toBeVisible();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/generate", body: { kind, count: 5 } });
  });
  it("clears a flashcard generation error when switching to Quiz", async () => {
    renderStudy([], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/generate", status: 400,
        body: { detail: "No supported flashcards could be generated after two attempts." } },
    ]);
    await openFlashcards();
    await userEvent.click(screen.getByRole("button", { name: "Generate 5 flashcards" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("No supported flashcards");
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await openQuiz();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate 5 questions" })).toBeVisible();
  });
  it("summarises progress and generates flashcards with the chosen count", async () => {
    const api = renderStudy([], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/generate", status: 201, body: { items: [card()], dropped: 0, checked: true } },
    ]);

    expect(await screen.findByText("2 Concepts")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Flashcards/ }));
    expect(screen.getByText("No flashcards yet")).toBeInTheDocument();

    const menu = await openCountPicker();
    await userEvent.click(within(menu).getByRole("menuitemradio", { name: "3" }));
    await userEvent.click(screen.getByRole("button", { name: "Generate 3 flashcards" }));

    expect(await screen.findByText("What does gradient descent minimise?")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/generate", body: { kind: "flashcard", count: 3 } });
  });

  it("reports dropped and unchecked items after generating", async () => {
    renderStudy([], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/generate", status: 201, body: { items: [card()], dropped: 2, checked: true } },
    ]);
    await userEvent.click(await screen.findByRole("button", { name: /Flashcards/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Generate 5 flashcards" }));

    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent("1 flashcard added. 2 were dropped because the source passages didn't support the answer.");
    expect(notice).toHaveTextContent("Requested 5; 4 could not be produced after retrying.");
    expect(notice).toHaveClass("warn");

    await userEvent.click(within(notice).getByRole("button", { name: "Dismiss" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("points at the weakest concepts and generates for one of them", async () => {
    const api = renderStudy([], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/generate", status: 201, body: { items: [card()], dropped: 0, checked: true } },
    ]);

    const focus = await screen.findByLabelText("Focus");
    expect(focus).toHaveTextContent("Gradient Descent67%");
    expect(focus).toHaveTextContent("1 never practised");

    await userEvent.click(within(focus).getByRole("button", { name: "Practise Gradient Descent" }));

    expect(await screen.findByText("What does gradient descent minimise?")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/generate", body: { kind: "flashcard", count: 5, concept_ids: [1] } });
    expect(screen.getByRole("status")).toHaveTextContent("1 flashcard added, each checked against its source passages.");
  });

  it("shows clean card back without verification message or source notes", async () => {
    renderStudy([card({ verified: true, verification: "The passage says the loss is minimised by stepping against the gradient." })]);

    await openFlashcards(1);
    await userEvent.click(await screen.findByRole("button", { name: "Show the answer" }));

    expect(screen.getByText("The loss, by stepping against the gradient.")).toBeInTheDocument();
    expect(screen.queryByText(/Checked against the source/)).not.toBeInTheDocument();
    expect(screen.queryByText(/From /)).not.toBeInTheDocument();
  });

  it("does not flip card when clicking text so text can be selected freely", async () => {
    renderStudy([card()]);
    await openFlashcards(1);
    const textEl = await screen.findByText("What does gradient descent minimise?");

    await userEvent.click(textEl);
    expect(screen.getByRole("button", { name: "Show the answer" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show the answer" }));
    expect(screen.getByRole("button", { name: "Show the question" })).toBeInTheDocument();
  });

  it("accepts a custom count and caps it at 20", async () => {
    renderStudy([]);
    await userEvent.click(await screen.findByRole("button", { name: /Flashcards/ }));
    await screen.findByRole("button", { name: "Generate 5 flashcards" });

    let menu = await openCountPicker();
    await userEvent.type(within(menu).getByLabelText("Custom"), "7{Enter}");
    expect(screen.getByRole("button", { name: "Generate 7 flashcards" })).toBeInTheDocument();
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();

    menu = await openCountPicker();
    await userEvent.type(within(menu).getByLabelText("Custom"), "50");
    await userEvent.click(within(menu).getByRole("button", { name: "Set" }));
    expect(screen.getByRole("button", { name: "Generate 20 flashcards" })).toBeInTheDocument();
  });

  it("flips a card, records the rating and offers another round after the last card", async () => {
    const rated: StudyAttemptResult = {
      correct: true,
      answer: null,
      explanation: null,
      item: card({ stats: { attempts: 1, correct: 1, last_correct: true, last_attempt_at: "2026-10-10T09:00:00Z" } }),
    };
    const second = card({ id: 101, created_at: "2026-10-10T09:00:00Z", payload: { front: "What is a learning rate?", back: "The step size." } });
    const api = renderStudy([card()], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/items/100/attempts", body: rated },
      { method: "POST", path: "/api/projects/1/study/items/101/attempts", body: { ...rated, item: second } },
      { method: "POST", path: "/api/projects/1/study/generate", status: 201, body: { items: [second], dropped: 0, checked: true } },
    ]);

    await openFlashcards(1);
    await userEvent.click(await screen.findByRole("button", { name: "Show the answer" }));

    expect(screen.getByText("The loss, by stepping against the gradient.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Good" }));

    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/items/100/attempts", body: { rating: "good" } });
    const done = await screen.findByRole("status");
    expect(done).toHaveTextContent("Round finished");
    expect(done).toHaveTextContent("1 of 1 rated good or easy.");

    await userEvent.click(within(done).getByRole("button", { name: "Generate 5 more" }));

    expect(await screen.findByText("What is a learning rate?")).toBeInTheDocument();
    expect(screen.getByText("1 / 1", { exact: false })).toBeInTheDocument();
    expect(screen.queryByText("What does gradient descent minimise?")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show the answer" }));
    await userEvent.click(screen.getByRole("button", { name: "Easy" }));
    await userEvent.click(screen.getByRole("button", { name: "Go through them again" }));

    expect(screen.getByText("What is a learning rate?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    expect(await screen.findByRole("button", { name: /Set 2/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Set 1/ })).toBeInTheDocument();
  });

  it("restarts the round on request", async () => {
    renderStudy([card()], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/items/100/attempts", body: { correct: false, answer: null, explanation: null, item: card() } },
    ]);

    await openFlashcards(1);
    await userEvent.click(await screen.findByRole("button", { name: "Show the answer" }));
    await userEvent.click(screen.getByRole("button", { name: "Again" }));
    await userEvent.click(await screen.findByRole("button", { name: "Go through them again" }));

    expect(screen.getByRole("button", { name: "Show the answer" })).toBeInTheDocument();
    expect(screen.queryByText("Round finished")).not.toBeInTheDocument();
  });

  it("stars a card and lists it under Starred", async () => {
    const api = renderStudy([card(), card({ id: 101, payload: { front: "Second card", back: "Second answer" } })], PROGRESS, [
      { method: "PATCH", path: "/api/projects/1/study/items/100", body: card({ starred: true }) },
    ]);

    await openFlashcards(1);
    await userEvent.click(await screen.findByRole("button", { name: "Star this card" }));

    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1/study/items/100", body: { starred: true } });
    expect(await screen.findByRole("button", { name: "Remove star" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await userEvent.click(await screen.findByRole("button", { name: /Starred/ }));

    expect(screen.getByText("What does gradient descent minimise?")).toBeInTheDocument();
    expect(screen.getByText("1 / 1", { exact: false })).toBeInTheDocument();
  });

  it("checks a quiz answer, offers the mistake book and finishes the round", async () => {
    const checked: StudyAttemptResult = {
      correct: false,
      answer: 0,
      explanation: EXPLANATION,
      item: question({ payload: { ...question().payload, answer: 0, explanation: EXPLANATION }, stats: { attempts: 1, correct: 0, last_correct: false, last_attempt_at: "2026-10-10T09:00:00Z" } }),
    };
    const api = renderStudy([question()], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/items/200/attempts", body: checked },
      { method: "PATCH", path: "/api/projects/1/study/items/200", body: { ...checked.item, mistake: true } },
      { method: "POST", path: "/api/projects/1/study/generate", status: 201, body: { items: [question({ id: 201, payload: { question: "What is a learning rate?", options: ["Step size", "Loss", "Gradient", "Epoch"] } })], dropped: 0, checked: true } },
    ]);

    await openQuiz(1);
    expect(screen.getByRole("button", { name: "Check answer" })).toBeDisabled();

    await userEvent.click(screen.getByRole("button", { name: /Along the gradient/ }));
    await userEvent.click(screen.getByRole("button", { name: "Check answer" }));

    const feedback = await screen.findByRole("status");
    expect(feedback).toHaveTextContent("Not quite");
    expect(feedback).toHaveTextContent(EXPLANATION);
    expect(screen.getByRole("button", { name: /Against the gradient/ })).toHaveClass("right");
    expect(screen.getByRole("button", { name: /Along the gradient/ })).toHaveClass("wrong");
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/items/200/attempts", body: { selected: 1 } });

    await userEvent.click(within(feedback).getByRole("button", { name: "Add to mistakes" }));

    expect(api.calls).toContainEqual({ method: "PATCH", path: "/api/projects/1/study/items/200", body: { mistake: true } });
    expect(await screen.findByText("Saved in your mistakes.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Finish round" }));

    const done = await screen.findByRole("status");
    expect(done).toHaveTextContent("Round finished");
    expect(done).toHaveTextContent("0 of 1 correct.");

    await userEvent.click(within(done).getByRole("button", { name: "Generate 5 more questions" }));

    expect(await screen.findByText("What is a learning rate?")).toBeInTheDocument();
    expect(screen.getByText("1 / 1", { exact: false })).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/generate", body: { kind: "quiz", count: 5 } });
  });

  it("shows saved mistakes under their own entry", async () => {
    renderStudy([question({ mistake: true }), question({ id: 201, payload: { question: "What is a learning rate?", options: ["Step size", "Loss", "Gradient", "Epoch"] } })]);

    await userEvent.click(await screen.findByRole("button", { name: /Quiz/ }));
    await userEvent.click(screen.getByRole("button", { name: /Mistakes/ }));

    expect(screen.getByText("Which direction does gradient descent step?")).toBeInTheDocument();
    expect(screen.queryByText("What is a learning rate?")).not.toBeInTheDocument();
  });

  it("offers the settings dialog when generation fails because of the model", async () => {
    renderStudy([], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/generate", status: 400, body: { detail: "LLM API Key is missing. Please configure your OpenAI API Key in Settings." } },
    ]);

    await userEvent.click(await screen.findByRole("button", { name: /Flashcards/ }));
    await userEvent.click(await screen.findByRole("button", { name: "Generate 5 flashcards" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("LLM API Key is missing");
    await userEvent.click(within(alert).getByRole("button", { name: /Configure LLM in Settings/ }));
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });

  it("removes an item after confirming", async () => {
    const api = renderStudy([card()], PROGRESS, [
      { method: "DELETE", path: "/api/projects/1/study/items/100", status: 204, body: null },
    ]);

    await openFlashcards(1);
    await userEvent.click(await screen.findByRole("button", { name: "Remove this card" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Remove" }));

    expect(await screen.findByText("No flashcards yet")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/projects/1/study/items/100", body: undefined });
  });

  it("explains that nothing can be studied before a file is processed", async () => {
    renderStudy([], []);

    expect(await screen.findByText(/Upload a file and wait for it to finish processing/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Flashcards/ }));
    expect(screen.getByRole("button", { name: "Generate 5 flashcards" })).toBeEnabled();
    expect(screen.getByText(/Generate will try to extract/)).toBeVisible();
  });

  it("displays accuracy on batch entry when practiced", async () => {
    const cardPractised = card({
      id: 101,
      stats: { attempts: 4, correct: 3, last_correct: true, last_attempt_at: "2026-10-10T08:30:00Z" },
    });
    renderStudy([cardPractised]);

    await userEvent.click(await screen.findByRole("button", { name: /Flashcards/ }));
    expect(await screen.findByText("75% correct")).toBeInTheDocument();
  });

  it("allows rating without flipping and updates checkmark/cross card state", async () => {
    const firstCard = card({ id: 101, created_at: "2026-10-10T08:00:00Z" });
    const secondCard = card({ id: 102, created_at: "2026-10-10T08:00:00Z", payload: { front: "Q2", back: "A2" } });
    const api = renderStudy([firstCard, secondCard], PROGRESS, [
      { method: "POST", path: "/api/projects/1/study/items/101/attempts", body: { correct: true, item: firstCard } },
    ]);

    await openFlashcards(1);
    const goodBtn = screen.getByRole("button", { name: "Good" });
    expect(goodBtn).toBeEnabled();

    await userEvent.click(goodBtn);
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/items/101/attempts", body: { rating: "good" } });

    await userEvent.click(screen.getByRole("button", { name: "Previous card" }));
    expect(screen.getAllByTitle("Correct (✓)")).toHaveLength(2);
  });
});


