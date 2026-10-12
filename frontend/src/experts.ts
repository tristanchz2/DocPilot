import type { Expert } from "./types";

export type ExpertProfile = {
  label: string;
  short: string;
  initial: string;
  tagline: string;
  intro: string;
  available: boolean;
  note: string;
  coming: string[];
  suggestions: (file?: string) => string[];
};

export const EXPERT_ORDER: Expert[] = ["basic", "academic", "requirement"];

export const EXPERTS: Record<Expert, ExpertProfile> = {
  basic: {
    label: "Basic",
    short: "Basic",
    initial: "B",
    tagline: "Standard knowledge base without specialized modes.",
    intro: "Ask questions about your uploaded documents or chat directly.",
    available: true,
    note: "Standard knowledge base without specialized study or analysis modes.",
    coming: [],
    suggestions: (file) => [
      `Summarize the key points in ${file ?? "the uploaded files"}`,
      "What are the main topics discussed?",
      "Can you explain the main conclusions?",
    ],
  },
  academic: {
    label: "Academic",
    short: "Academic",
    initial: "A",
    tagline: "Understand, practise and revise your course material.",
    intro: "Ask about the material here, or practise it with the flashcards, quizzes and concept map.",
    available: true,
    note: "",
    coming: [],
    suggestions: (file) => [
      `Explain the key ideas in ${file ?? "the uploaded files"}`,
      "Which concepts should I revise first?",
      "Walk me through a worked example of the main method",
    ],
  },
  requirement: {
    label: "Requirement",
    short: "Requirement",
    initial: "R",
    tagline: "Extracts requirements from URS and SRS documents and flags contradictions.",
    intro: "Ask about the requirements in your documents. Extraction and contradiction checks are on the way.",
    available: false,
    note: "This expert's own workflow is still being built. Until then the chat answers from your files with sources, as every expert does.",
    coming: [
      "Extract every requirement with its type and the passage it comes from",
      "Flag duplicates, refinements and contradictions between requirements",
      "Assemble the complete requirement set for one feature on request",
    ],
    suggestions: (file) => [
      `List the functional requirements in ${file ?? "the specification"}`,
      "Which requirements mention performance or security?",
      "Do any requirements contradict each other?",
    ],
  },
  enterprise: {
    label: "Enterprise Expert",
    short: "Enterprise",
    initial: "E",
    tagline: "Answers strictly from authorised documents, with a citation for every claim.",
    intro: "Ask about procedures and specifications. Answers stay inside your files and cite them.",
    available: false,
    note: "This expert's own workflow is still being built. Until then the chat answers from your files with sources, as every expert does.",
    coming: [
      "Strict-reference mode that refuses to go beyond the documents",
      "A citation for each claim and an explicit notice when evidence is missing",
      "Document versions kept side by side",
    ],
    suggestions: (file) => [
      `What does ${file ?? "the documentation"} say about setup?`,
      "Quote the exact steps for this procedure",
      "Is there anything these documents don't cover?",
    ],
  },
};

