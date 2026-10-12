import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import type { Concept, ConceptProgress, ConceptTopic } from "../src/main";
import { makeDocument, makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const DOCUMENTS = [makeDocument({ id: 7, filename: "week1.md" }), makeDocument({ id: 8, filename: "week2.md" })];

function concept(overrides: Partial<Concept>): Concept {
  return {
    id: 1, project_id: 1, name: "Concept", description: "", chunk_count: 1, document_ids: [7],
    topic_id: null, parent_id: null, position: 0, created_at: "", updated_at: "", ...overrides,
  };
}

const CONCEPTS = [
  concept({ id: 1, name: "Gradient Descent", description: "Steps against the gradient.", chunk_count: 3, document_ids: [7, 8] }),
  concept({ id: 2, name: "Backpropagation", chunk_count: 1, document_ids: [7] }),
  concept({ id: 3, name: "Chain Rule", chunk_count: 2, document_ids: [8] }),
];

const TOPICS: ConceptTopic[] = [
  { id: 10, project_id: 1, name: "Optimisation", position: 0, created_at: "" },
  { id: 11, project_id: 1, name: "Networks", position: 1, created_at: "" },
];

const ORGANISED = [
  concept({ ...CONCEPTS[0], topic_id: 10 }),
  concept({ ...CONCEPTS[1], topic_id: 11 }),
  concept({ ...CONCEPTS[2], topic_id: 11, parent_id: 2 }),
];

const PROGRESS: ConceptProgress[] = [
  { concept_id: 1, name: "Gradient Descent", chunk_count: 3, flashcards: 1, quizzes: 2, attempts: 5, correct: 4, mastery: 0.9, last_attempt_at: "2026-10-10T08:00:00Z" },
  { concept_id: 2, name: "Backpropagation", chunk_count: 1, flashcards: 0, quizzes: 0, attempts: 0, correct: 0, mastery: null, last_attempt_at: null },
  { concept_id: 3, name: "Chain Rule", chunk_count: 2, flashcards: 0, quizzes: 1, attempts: 3, correct: 1, mastery: 0.33, last_attempt_at: "2026-10-10T08:00:00Z" },
];

function renderMap({ concepts = CONCEPTS, topics = [] as ConceptTopic[], extra = [] as NonNullable<Parameters<typeof mockApi>[0]["extra"]> } = {}) {
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/1/documents", body: DOCUMENTS },
      { method: "GET", path: "/api/projects/1/concepts", body: concepts },
      { method: "GET", path: "/api/projects/1/concepts/topics", body: topics },
      { method: "GET", path: "/api/projects/1/study/progress", body: PROGRESS },
      { method: "GET", path: "/api/projects/1/study/items", body: [] },
      ...extra,
    ],
  });
  render(<ProjectPage user={makeUser()} project={makeProject({ id: 1, title: "ML" })} initialView="map" onBack={() => undefined} onProjectUpdated={() => undefined} />);
  return api;
}

describe("mind map", () => {
  it("falls back to the file view until the concepts are organised", async () => {
    renderMap();

    expect(await screen.findByText("3 concepts across 2 files · 2 practised")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Mind Map" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "By file" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: "week1, 2 concepts" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("button", { name: "week2, 1 concept" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Gradient Descent: Solid" })).toHaveClass("high");
    expect(screen.getByRole("button", { name: "Backpropagation: Not practised" })).toHaveClass("unpractised");
    expect(screen.getByRole("button", { name: "Chain Rule: Needs work" })).toHaveClass("low");
    expect(screen.getByRole("button", { name: "Gradient Descent: Solid" })).toHaveTextContent("90%");
    expect(document.querySelectorAll(".map-link.shared")).toHaveLength(1);
    expect(screen.getByLabelText("Legend")).toHaveTextContent("Also in another file");
    expect(screen.getByRole("button", { name: "Organise" })).toBeEnabled();
  });

  it("shows the topic tree when the concepts are organised", async () => {
    renderMap({ concepts: ORGANISED, topics: TOPICS });

    expect(await screen.findByText("3 concepts in 2 topics · 2 practised")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "By topic" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("button", { name: "Optimisation, 1 concept" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Networks, 2 concepts" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Collapse Backpropagation" })).toHaveAttribute("aria-expanded", "true");
    expect(screen.queryByText("Also in another file")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Organise again" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Collapse Backpropagation" }));
    expect(screen.queryByRole("button", { name: "Chain Rule: Needs work" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Expand Backpropagation" })).toHaveTextContent("1");

    await userEvent.click(screen.getByRole("tab", { name: "By file" }));
    expect(screen.getByRole("button", { name: "week1, 2 concepts" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Chain Rule: Needs work" })).toBeInTheDocument();
  });

  it("organises the concepts through the model and switches to the topic view", async () => {
    const api = renderMap({
      extra: [{ method: "POST", path: "/api/projects/1/concepts/organise", body: { topics: TOPICS, concepts: ORGANISED } }],
    });
    await screen.findByText("3 concepts across 2 files · 2 practised");

    await userEvent.click(screen.getByRole("button", { name: "Organise" }));

    expect(await screen.findByText("3 concepts in 2 topics · 2 practised")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Networks, 2 concepts" })).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/concepts/organise", body: undefined });
  });

  it("shows unsorted concepts and the model's error", async () => {
    renderMap({
      concepts: [...ORGANISED, concept({ id: 4, name: "Dropout", document_ids: [8] })],
      topics: TOPICS,
      extra: [{ method: "POST", path: "/api/projects/1/concepts/organise", status: 400, body: { detail: "LLM API Key is missing. Please configure your OpenAI API Key in Settings." } }],
    });

    expect(await screen.findByText("4 concepts in 2 topics · 2 practised · 1 unsorted")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Unsorted, 1 concept" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Organise again" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("LLM API Key is missing");
    expect(within(alert).getByRole("button", { name: /Configure LLM in Settings/ })).toBeInTheDocument();
  });

  it("collapses and expands a file branch", async () => {
    renderMap();
    const week1 = await screen.findByRole("button", { name: "week1, 2 concepts" });

    await userEvent.click(week1);

    expect(week1).toHaveAttribute("aria-expanded", "false");
    expect(screen.queryByRole("button", { name: "Backpropagation: Not practised" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Chain Rule: Needs work" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Collapse all" }));
    expect(screen.queryByRole("button", { name: "Chain Rule: Needs work" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Expand all" }));
    expect(screen.getByRole("button", { name: "Backpropagation: Not practised" })).toBeInTheDocument();
  });

  it("opens a concept with its passages and generates questions for it alone", async () => {
    const api = renderMap({
      extra: [
        {
          method: "GET",
          path: "/api/projects/1/concepts/1/chunks",
          body: [{ id: 40, document_id: 7, filename: "week1.md", chunk_index: 0, content: "Gradient descent minimises the loss.", token_count: 5 }],
        },
        {
          method: "POST",
          path: "/api/projects/1/study/generate",
          status: 201,
          body: {
            items: [
              {
                id: 300, project_id: 1, concept_id: 1, concept_name: "Gradient Descent", kind: "quiz",
                payload: { question: "Which way does it step?", options: ["Against the gradient", "Along it", "Sideways", "Nowhere"] },
                sources: [], stats: { attempts: 0, correct: 0, last_correct: null, last_attempt_at: null }, starred: false, mistake: false, verified: true, verification: "The passage says the step goes against the gradient.", created_at: "2026-10-10T08:00:00Z",
              },
            ],
            dropped: 1,
            checked: true,
          },
        },
      ],
    });

    await userEvent.click(await screen.findByRole("button", { name: "Gradient Descent: Solid" }));

    const drawer = await screen.findByRole("dialog");
    expect(within(drawer).getByRole("heading", { name: "Gradient Descent" })).toBeInTheDocument();
    expect(drawer).toHaveTextContent("Solid90%");
    expect(drawer).toHaveTextContent("4 of 5 answers right");
    expect(drawer).toHaveTextContent("Appears in week1.md, week2.md · 3 passages");
    expect(drawer).toHaveTextContent("Steps against the gradient.");
    expect(await within(drawer).findByText("1 card · 2 questions · 80% correct")).toBeInTheDocument();

    await userEvent.click(within(drawer).getByRole("button", { name: "From week1.md · chunk #0" }));
    expect(within(drawer).getByText("Gradient descent minimises the loss.")).toBeInTheDocument();

    await userEvent.click(within(drawer).getByRole("tab", { name: "Quiz" }));
    await userEvent.click(within(drawer).getByRole("button", { name: "Generate 5 questions" }));

    expect(await within(drawer).findByText("Which way does it step?")).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/generate", body: { kind: "quiz", count: 5, concept_ids: [1] } });
    expect(within(drawer).getByRole("status")).toHaveTextContent("1 question added. 1 was dropped because the source passages didn't support the answer.");

    await userEvent.click(within(drawer).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("explains the mistakes behind a concept's wrong answers", async () => {
    const review = { concept_id: 1, text: "You keep picking the opposite direction.\n\nThe passage says the step goes against the gradient.", based_on: 5, wrong_count: 1, created_at: "2026-10-10T09:00:00Z" };
    const api = renderMap({
      extra: [
        { method: "GET", path: "/api/projects/1/concepts/1/chunks", body: [] },
        { method: "GET", path: "/api/projects/1/study/concepts/1/review", status: 404, body: { detail: "No explanation yet" } },
        { method: "POST", path: "/api/projects/1/study/concepts/1/review", body: review },
      ],
    });

    await userEvent.click(await screen.findByRole("button", { name: "Gradient Descent: Solid" }));
    const section = await screen.findByLabelText("Where you go wrong");
    expect(section).toHaveTextContent("1 wrong answer so far.");

    await userEvent.click(within(section).getByRole("button", { name: "Explain my mistakes" }));

    expect(await within(section).findByText("You keep picking the opposite direction.")).toBeInTheDocument();
    expect(within(section).getByText("The passage says the step goes against the gradient.")).toBeInTheDocument();
    expect(within(section).getByRole("button", { name: "Explain again" })).toBeInTheDocument();
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/projects/1/study/concepts/1/review", body: { force: false } });
  });

  it("offers no mistake review for a concept answered correctly every time", async () => {
    renderMap({ extra: [{ method: "GET", path: "/api/projects/1/concepts/2/chunks", body: [] }] });

    await userEvent.click(await screen.findByRole("button", { name: "Backpropagation: Not practised" }));

    await screen.findByRole("dialog");
    expect(screen.queryByLabelText("Where you go wrong")).not.toBeInTheDocument();
  });

  it("explains when there is nothing to map", async () => {
    mockApi({
      extra: [
        { method: "GET", path: "/api/projects/1/documents", body: [] },
        { method: "GET", path: "/api/projects/1/concepts", body: [] },
        { method: "GET", path: "/api/projects/1/concepts/topics", body: [] },
        { method: "GET", path: "/api/projects/1/study/progress", body: [] },
      ],
    });
    render(<ProjectPage user={makeUser()} project={makeProject({ id: 1, title: "ML" })} initialView="map" onBack={() => undefined} onProjectUpdated={() => undefined} />);

    expect(await screen.findByText("Nothing to map yet")).toBeInTheDocument();
    expect(screen.queryByLabelText("Legend")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Organise" })).toBeDisabled();
  });
});
