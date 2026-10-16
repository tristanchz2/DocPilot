import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import type { AssessmentAttempt, AssessmentDetail, AssessmentSummary, ConceptProgress } from "../src/main";
import { formatClock } from "../src/components/study/assessment/ExamRunner";
import { makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const PROGRESS: ConceptProgress[] = [
  { concept_id: 1, name: "Gradient Descent", chunk_count: 2, flashcards: 0, quizzes: 0, attempts: 0, correct: 0, mastery: null, last_attempt_at: null },
];
const BASE = "/api/projects/1/study/assessments";

function summary(overrides: Partial<AssessmentSummary> = {}): AssessmentSummary {
  return {
    id: 5, title: "Week 1 mock", source: "builder", template_name: "", status: "ready", error_message: "", duration_minutes: 30,
    question_count: 3, total_marks: 5, dropped: 0, checked: true, created_at: "2026-10-16T09:00:00Z", attempts: 0, latest_attempt: null, ...overrides,
  };
}

const QUESTIONS = [
  { id: 11, position: 0, section: 0, kind: "mcq" as const, marks: 1, concept_name: "Gradient Descent", payload: { question: "Which direction does gradient descent step?", options: ["Against the gradient", "Along the gradient", "Sideways"] } },
  { id: 12, position: 1, section: 1, kind: "true_false" as const, marks: 1, concept_name: "Gradient Descent", payload: { statement: "Gradient descent minimises the loss." } },
  { id: 13, position: 2, section: 2, kind: "short" as const, marks: 3, concept_name: "Gradient Descent", payload: { question: "Explain the update rule.", word_limit: 80 } },
];

function detail(overrides: Partial<AssessmentDetail> = {}): AssessmentDetail {
  return { ...summary(), blueprint: { title: "Week 1 mock", duration_minutes: 30, sections: [] }, questions: QUESTIONS, ...overrides };
}

function attempt(overrides: Partial<AssessmentAttempt> = {}): AssessmentAttempt {
  return {
    id: 70, assessment_id: 5, status: "in_progress", started_at: "2026-10-16T09:05:00Z", deadline: new Date(Date.now() + 25 * 60 * 1000).toISOString(),
    submitted_at: null, answers: {}, score: null, total: 5, late: false, marking_error: "",
    questions: QUESTIONS.map((question) => ({ ...question, answer: "", correct: null, awarded: null, feedback: "", sources: [], verified: false, verification: "" })),
    ...overrides,
  };
}

function renderAssessments(list: () => AssessmentSummary[], extra: NonNullable<Parameters<typeof mockApi>[0]["extra"]> = []) {
  const api = mockApi({
    extra: [
      ...extra,
      { method: "GET", path: "/api/projects/1/documents", body: [] },
      { method: "GET", path: "/api/projects/1/study/items", body: [] },
      { method: "GET", path: "/api/projects/1/study/progress", body: PROGRESS },
      { method: "GET", path: BASE, body: list },
    ],
  });
  render(<ProjectPage user={makeUser()} project={makeProject({ id: 1, title: "ML" })} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  return api;
}

async function openAssessments() {
  await userEvent.click(await screen.findByRole("button", { name: /Assessment/ }));
  return screen.findByRole("group", { name: "New assessment" });
}

describe("assessments", () => {
  it("builds a paper from reordered sections and lists it while it is being written", async () => {
    let list: AssessmentSummary[] = [];
    const api = renderAssessments(() => list, [
      {
        method: "POST",
        path: BASE,
        status: 201,
        body: () => {
          list = [summary({ status: "generating", question_count: 0, total_marks: 0 })];
          return detail({ status: "generating", questions: [] });
        },
      },
    ]);
    await openAssessments();
    expect(screen.getByText("No assessments yet")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: /Build a paper/ }));
    const form = screen.getByRole("form", { name: "Build an assessment" });
    expect(within(form).getAllByRole("listitem")).toHaveLength(2);
    await userEvent.click(within(form).getByRole("button", { name: "True / false" }));
    expect(within(form).getAllByRole("listitem")).toHaveLength(3);
    await userEvent.click(within(form).getByRole("button", { name: "Move section 3 up" }));
    expect(within(form).getAllByRole("listitem").map((item) => item.getAttribute("aria-label"))).toEqual([
      "Section 1: Multiple choice section",
      "Section 2: True / false section",
      "Section 3: Short answer section",
    ]);
    fireEvent.change(within(form).getByLabelText("Questions in section 2"), { target: { value: "3" } });
    await userEvent.type(within(form).getByLabelText("Assessment title"), "Week 1 mock");
    expect(within(form).getByText(/13 questions · 23 marks · 30 min/)).toBeInTheDocument();

    await userEvent.click(within(form).getByRole("button", { name: "Generate the paper" }));

    const call = api.calls.find((entry) => entry.method === "POST" && entry.path === BASE);
    const body = call?.body as { blueprint: { title: string; duration_minutes: number; sections: { kind: string; count: number; marks: number }[] }; source: string };
    expect(body.source).toBe("builder");
    expect(body.blueprint.title).toBe("Week 1 mock");
    expect(body.blueprint.sections.map((section) => [section.kind, section.count, section.marks])).toEqual([["mcq", 5, 1], ["true_false", 3, 1], ["short", 5, 3]]);
    expect(await screen.findByText("Writing the questions…")).toBeInTheDocument();
    expect(screen.getByText(/Writing the questions from your files/)).toBeInTheDocument();
  });

  it("takes a ready paper against the clock, submits it and reviews the marking", async () => {
    const marked = attempt({
      status: "marked", submitted_at: "2026-10-16T09:20:00Z", score: 4.5, answers: { "11": "0", "12": "true", "13": "Step against the gradient." },
      questions: [
        { ...QUESTIONS[0], payload: { ...QUESTIONS[0].payload, answer: 0, explanation: "The passage says against." }, answer: "0", correct: true, awarded: 1, feedback: "", sources: [{ chunk_id: 40, filename: "week1.md", chunk_index: 0, content: "Gradient descent steps against the gradient." }], verified: true, verification: "Checked." },
        { ...QUESTIONS[1], payload: { ...QUESTIONS[1].payload, answer: true, explanation: "" }, answer: "true", correct: true, awarded: 1, feedback: "", sources: [], verified: true, verification: "" },
        { ...QUESTIONS[2], payload: { ...QUESTIONS[2].payload, model_answer: "Move the weights against the gradient of the loss.", key_points: ["Against the gradient", "Of the loss"] }, answer: "Step against the gradient.", correct: false, awarded: 2.5, feedback: "You named the direction but not the loss.", sources: [], verified: true, verification: "" },
      ],
    });
    let list = [summary()];
    const api = renderAssessments(() => list, [
      { method: "POST", path: `${BASE}/5/attempts`, status: 201, body: attempt() },
      { method: "PATCH", path: `${BASE}/5/attempts/70`, body: () => attempt({ answers: { "11": "0" } }) },
      { method: "POST", path: `${BASE}/5/attempts/70/submit`, body: () => {
        list = [summary({ attempts: 1, latest_attempt: { id: 70, status: "marked", started_at: marked.started_at, submitted_at: marked.submitted_at, score: 4.5, total: 5, late: false } })];
        return marked;
      } },
    ]);
    await openAssessments();
    const entry = await screen.findByRole("listitem", { name: "" });
    expect(entry).toHaveTextContent("Week 1 mock");
    expect(entry).toHaveTextContent("3 questions · 5 marks · 30 min");

    await userEvent.click(screen.getByRole("button", { name: "Take" }));
    const timer = await screen.findByRole("timer", { name: "Time left" });
    expect(timer).toHaveTextContent(/^2[45]:\d\d$/);
    expect(screen.getByText("Question 1 of 3 · 1 mark · Multiple choice")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("radio", { name: /Against the gradient/ }));
    expect(screen.getByRole("button", { name: "Question 1, answered" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("radio", { name: /True/ }));
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.type(screen.getByLabelText("Your answer"), "Step against the gradient.");
    expect(screen.getByText("4 words · limit 80")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Submit" }));
    const dialog = await screen.findByRole("alertdialog");
    expect(dialog).toHaveTextContent("Submit your answers?");
    await userEvent.click(within(dialog).getByRole("button", { name: "Submit" }));

    expect(api.calls).toContainEqual({ method: "POST", path: `${BASE}/5/attempts/70/submit`, body: { answers: { "11": "0", "12": "true", "13": "Step against the gradient." } } });
    expect(await screen.findByText("90%")).toBeInTheDocument();
    const review = screen.getByRole("list", { name: "Questions" });
    const third = within(review).getByRole("listitem", { name: "Question 3" });
    expect(third).toHaveClass("partial");
    expect(within(third).getByText("2.5 / 3")).toBeInTheDocument();
    expect(within(third).getByText("You named the direction but not the loss.")).toBeInTheDocument();
    expect(within(third).getByText("Move the weights against the gradient of the loss.")).toBeInTheDocument();
    const first = within(review).getByRole("listitem", { name: "Question 1" });
    expect(within(first).getAllByText("A) Against the gradient")).toHaveLength(2);
    await userEvent.click(within(first).getByRole("button", { name: /From week1.md/ }));
    expect(within(first).getByText("Gradient descent steps against the gradient.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "All assessments" }));
    expect(await screen.findByText("Latest: 4.5 / 5")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Review" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Take again" })).toBeInTheDocument();
  });

  it("reads a template into the builder for confirmation", async () => {
    const api = renderAssessments(() => [], [
      {
        method: "POST",
        path: `${BASE}/template`,
        body: {
          blueprint: { title: "Parsed paper", duration_minutes: 45, sections: [{ kind: "mcq", count: 3, marks: 1, title: "Part A", instructions: "Choose one.", options: 4, word_limit: null, concept_ids: null }, { kind: "short", count: 1, marks: 10, title: "Part B", instructions: "", options: 4, word_limit: 300, concept_ids: null }] },
          template_name: "mock.md",
          notes: ["Part B marks were given as a total."],
        },
      },
      { method: "POST", path: BASE, status: 201, body: detail({ source: "template", template_name: "mock.md", status: "generating", questions: [] }) },
    ]);
    await openAssessments();
    await userEvent.upload(screen.getByLabelText("Template file"), new File(["# Mock"], "mock.md", { type: "text/markdown" }));

    const form = await screen.findByRole("form", { name: "Confirm the template" });
    expect(within(form).getByText(/Read from mock.md/)).toBeInTheDocument();
    expect(within(form).getByText("Part B marks were given as a total.")).toBeInTheDocument();
    expect(within(form).getByLabelText("Assessment title")).toHaveValue("Parsed paper");
    expect(within(form).getByLabelText("Time limit in minutes")).toHaveValue(45);
    expect(within(within(form).getByRole("list", { name: "Sections" })).getAllByRole("listitem").map((item) => item.getAttribute("aria-label"))).toEqual(["Section 1: Part A", "Section 2: Part B"]);

    await userEvent.click(within(form).getByRole("button", { name: "Generate the paper" }));
    const call = api.calls.find((entry) => entry.method === "POST" && entry.path === BASE);
    expect((call?.body as { source: string; template_name: string }).source).toBe("template");
    expect((call?.body as { template_name: string }).template_name).toBe("mock.md");
  });

  it("formats the clock", () => {
    expect(formatClock(0)).toBe("0:00");
    expect(formatClock(65)).toBe("1:05");
    expect(formatClock(1499.6)).toBe("24:59");
  });
});
