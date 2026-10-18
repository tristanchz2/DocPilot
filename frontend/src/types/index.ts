import type { AppRoute, AuthMode, ProjectView } from "../router";

export type { AuthMode, ProjectView, AppRoute };

export type User = {
  id: number;
  username: string;
  email: string;
  phone: string | null;
  birthday: string | null;
};

export type UserSettings = {
  user_id: number;
  embedding_provider: string;
  embedding_base_url: string;
  embedding_model: string;
  embedding_dimension: number;
  embedding_api_key?: string;
  chat_provider: string;
  chat_base_url: string;
  chat_model: string;
  chat_api_key?: string;
};

export type PreprocessorTool = {
  id: string;
  label: string;
  description: string;
  available: boolean;
  status_message: string;
};

export type PreprocessorFileType = {
  id: string;
  label: string;
  extensions: string[];
  default_tool: string;
  selected_tool: string;
  tools: PreprocessorTool[];
};

export type PreprocessorSettings = {
  file_types: PreprocessorFileType[];
};

export type TestEmbeddingResult = {
  success: boolean;
  message: string;
  status?: "verified" | "mismatch" | "models_found" | "failed";
  detected_dimension?: number;
  dimension_match?: boolean;
  latency_ms?: number;
  available_models?: string[];
  detected_model?: string;
  sample_vector?: number[];
  tested_prompt?: string;
  raw_output?: string;
};

export type TestChatResult = {
  success: boolean;
  message: string;
  status?: "verified" | "failed";
  response_text?: string;
  latency_ms?: number;
  model?: string;
  raw_output?: string;
};

export type Expert = "basic" | "academic" | "requirement" | "enterprise";

export type Project = {
  id: number;
  title: string;
  expert: Expert;
  is_pinned: boolean;
  is_archived: boolean;
  created_at: string;
  updated_at: string;
};

export type Collection = {
  id: number;
  title: string;
  project_ids: number[];
  created_at: string;
  updated_at: string;
};

export type DocumentRole = "base" | "update";

export type ProjectSource = {
  id: number;
  name: string;
  meta: string;
  role?: DocumentRole;
  content?: string;
  file?: File;
  total_chunks?: number;
  status?: string;
  processing_stage?: string;
  error_message?: string | null;
  summary?: string | null;
};

export type DocumentResponse = {
  id: number;
  project_id: number;
  user_id: number;
  filename: string;
  file_size: number;
  content_type: string;
  storage_key: string;
  total_chunks: number;
  status: string;
  processing_stage?: string;
  error_message?: string | null;
  summary?: string | null;
  role?: DocumentRole;
  created_at: string;
  updated_at: string;
};

export type DocumentUploadResponse = {
  success: boolean;
  document: DocumentResponse;
  total_chunks: number;
  total_characters: number;
};

export type DocumentChunkResponse = {
  id: number;
  document_id: number;
  project_id: number;
  chunk_index: number;
  content: string;
  token_count: number;
  created_at: string;
};

export type ChunkItem = {
  index: number;
  text: string;
  token_count: number;
  start_index: number;
  end_index: number;
};

export type ChunkResponse = {
  success: boolean;
  filename: string;
  total_chunks: number;
  total_characters: number;
  chunks: ChunkItem[];
};

export type ChatSource = {
  document_id: number;
  filename: string;
  chunk_index: number;
  content: string;
  score: number | null;
};

export type ChatAnswerPath = "rag" | "fulltext_direct" | "fulltext_hierarchical" | "requirements" | "agent";

export type RequirementRef = {
  id: number;
  code: string;
  title: string;
  kind: "functional" | "non_functional" | "business_rule" | "constraint" | "other";
  feature: string;
  filename: string;
};

export type ChatMessage = {
  id: number;
  role: "user" | "assistant";
  text: string;
  sources?: ChatSource[];
  requirements?: RequirementRef[];
  chart?: ChartSpec;
  answer_path?: ChatAnswerPath | null;
  isError?: boolean;
  steps?: AgentProgress[];
};

export type AgentProgress = {
  id: string;
  stage: "retrieval" | "tool" | "model" | "validation";
  status: "running" | "completed" | "failed";
  tool?: string;
};

export type Concept = {
  id: number;
  project_id: number;
  name: string;
  description: string;
  chunk_count: number;
  document_ids: number[];
  topic_id: number | null;
  parent_id: number | null;
  position: number;
  created_at: string;
  updated_at: string;
};

export type ConceptTopic = {
  id: number;
  project_id: number;
  name: string;
  position: number;
  created_at: string;
};

export type ConceptTree = {
  topics: ConceptTopic[];
  concepts: Concept[];
};

export type ConceptChunk = {
  id: number;
  document_id: number;
  filename: string;
  chunk_index: number;
  content: string;
  token_count: number;
};

export type StudyKind = "flashcard" | "quiz";

export type StudySource = {
  chunk_id: number;
  document_id: number;
  filename: string;
  chunk_index: number;
  content: string;
};

export type StudyItemStats = {
  attempts: number;
  correct: number;
  last_correct: boolean | null;
  last_attempt_at: string | null;
};

type StudyItemBase = {
  id: number;
  project_id: number;
  concept_id: number;
  concept_name: string;
  sources: StudySource[];
  stats: StudyItemStats;
  starred: boolean;
  mistake: boolean;
  verified: boolean;
  verification: string;
  created_at: string;
};

export type StudyGenerateResult = {
  items: StudyItem[];
  dropped: number;
  checked: boolean;
};

export type ConceptReview = {
  concept_id: number;
  text: string;
  based_on: number;
  wrong_count: number;
  created_at: string;
};

export type FlashcardItem = StudyItemBase & {
  kind: "flashcard";
  payload: { front: string; back: string };
};

export type QuizItem = StudyItemBase & {
  kind: "quiz";
  payload: { question: string; options: string[]; answer?: number; explanation?: string };
};

export type StudyItem = FlashcardItem | QuizItem;

export type StudyAttemptResult = {
  correct: boolean;
  answer: number | null;
  explanation: string | null;
  item: StudyItem;
};

export type QuestionKind = "mcq" | "true_false" | "short" | "long";

export type BlueprintSection = {
  kind: QuestionKind;
  count: number;
  marks: number;
  title: string;
  instructions: string;
  options: number;
  word_limit: number | null;
  concept_ids: number[] | null;
};

export type Blueprint = {
  title: string;
  duration_minutes: number;
  sections: BlueprintSection[];
};

export type AttemptStatus = "in_progress" | "submitted" | "marked";

export type AttemptSummary = {
  id: number;
  status: AttemptStatus;
  started_at: string;
  submitted_at: string | null;
  score: number | null;
  total: number;
  late: boolean;
};

export type AssessmentSummary = {
  id: number;
  title: string;
  source: "builder" | "template";
  template_name: string;
  status: "generating" | "ready" | "failed";
  error_message: string;
  duration_minutes: number;
  question_count: number;
  total_marks: number;
  dropped: number;
  checked: boolean;
  created_at: string;
  attempts: number;
  latest_attempt: AttemptSummary | null;
};

export type QuestionPayload = {
  question?: string;
  statement?: string;
  options?: string[];
  word_limit?: number | null;
  answer?: number | boolean;
  explanation?: string;
  model_answer?: string;
  key_points?: string[];
  rubric?: { point: string; marks: number }[];
};

export type AssessmentQuestion = {
  id: number;
  position: number;
  section: number;
  kind: QuestionKind;
  marks: number;
  concept_name: string;
  payload: QuestionPayload;
};

export type AssessmentDetail = AssessmentSummary & {
  blueprint: Blueprint;
  questions: AssessmentQuestion[];
};

export type QuestionSource = {
  chunk_id: number;
  filename: string;
  chunk_index: number;
  content: string;
};

export type MarkedQuestion = AssessmentQuestion & {
  answer: string;
  correct: boolean | null;
  awarded: number | null;
  feedback: string;
  sources: QuestionSource[];
  verified: boolean;
  verification: string;
};

export type AssessmentAttempt = {
  id: number;
  assessment_id: number;
  status: AttemptStatus;
  started_at: string;
  deadline: string | null;
  submitted_at: string | null;
  answers: Record<string, string>;
  score: number | null;
  total: number;
  late: boolean;
  marking_error: string;
  questions: MarkedQuestion[];
};

export type TemplateParse = {
  blueprint: Blueprint;
  template_name: string;
  notes: string[];
};

export type ConceptProgress = {
  concept_id: number;
  name: string;
  chunk_count: number;
  flashcards: number;
  quizzes: number;
  attempts: number;
  correct: number;
  mastery: number | null;
  last_attempt_at: string | null;
};

export type Ripple = {
  id: number;
  x: number;
  y: number;
  size: number;
};

export type AskOptions = {
  kicker?: string;
  title: string;
  message?: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  input?: { label: string; defaultValue: string };
};

export type AskRequest = Required<Omit<AskOptions, "input">> & {
  input: { label: string; defaultValue: string } | null;
  resolve: (value: string | null) => void;
};

export type RequirementKind = "functional" | "non_functional" | "business_rule" | "constraint" | "other";

export type RequirementSource = "document" | "note";
export type RequirementStatus = "active" | "superseded";

export type Requirement = {
  id: number;
  project_id: number;
  document_id: number | null;
  source: RequirementSource;
  status: RequirementStatus;
  superseded_by: number | null;
  filename: string;
  code: string;
  title: string;
  text: string;
  kind: RequirementKind;
  priority: string;
  feature: string;
  position: number;
  chunk_ids: number[];
  created_at: string;
};

export type RequirementDocument = {
  document_id: number;
  filename: string;
  status: string;
  processing_stage: string;
  error_message: string | null;
  role: DocumentRole;
  count: number;
};

export type ReviewOutcome = "new" | "duplicate" | "refinement" | "contradiction";

export type ReviewLink = {
  link: RequirementLink;
  other: RequirementRef;
};

export type ReviewItem = {
  requirement: Requirement;
  outcome: ReviewOutcome;
  reviewed: boolean;
  links: ReviewLink[];
};

export type DocumentReview = {
  document_id: number;
  filename: string;
  status: string;
  total: number;
  reviewed: number;
  items: ReviewItem[];
};

export type ReviewResponse = {
  base: RequirementDocument[];
  documents: DocumentReview[];
};

export type RequirementList = {
  requirements: Requirement[];
  documents: RequirementDocument[];
};

export type RequirementRelation = "duplicate" | "refinement" | "contradiction";

export type Resolution = "" | "keep_source" | "keep_target" | "both" | "dismissed";

export type RequirementLink = {
  id: number;
  source_id: number;
  target_id: number;
  relation: RequirementRelation;
  explanation: string;
  resolution?: Resolution;
  resolution_note?: string;
  resolved_at?: string | null;
  created_at: string;
};

export type QualityIssue = {
  rule: string;
  severity: "high" | "medium" | "low";
  detail: string;
  words: string[];
};

export type QualityItem = {
  requirement_id: number;
  code: string;
  title: string;
  kind: RequirementKind;
  feature: string;
  issues: QualityIssue[];
};

export type QualityReport = {
  checked: number;
  flagged: number;
  score: number;
  by_rule: Record<string, number>;
  items: QualityItem[];
};

export type StakeholderQuestion = {
  question: string;
  about: string;
  why: string;
};

export type RequirementLinks = {
  links: RequirementLink[];
  pending: number;
  running: boolean;
  error: string;
};

export type RequirementNoteResult = {
  requirement: Requirement;
  links: RequirementLink[];
  checked: boolean;
  error: string;
};

export type ChartForm = "bar" | "grouped_bar" | "line" | "stat";

export type ChartSource = {
  document_id: number;
  filename: string;
  table_index: number;
  table_title: string;
  chunk_index: number;
  rows: number;
  header: string[];
  table: string[][];
};

export type ChartSpec = {
  title: string;
  form: ChartForm;
  x: { name: string; values: string[] };
  series: { name: string; values: (number | null)[] }[];
  note: string;
  source: ChartSource;
};

export type TableSummary = {
  document_id: number;
  filename: string;
  index: number;
  title: string;
  header: string[];
  numeric: string[];
  rows: number;
  chunk_index: number;
};

export type VersionCounts = {
  requirements: number;
  superseded: number;
  added: number;
  removed: number;
  changed: number;
  links_added: number;
  decided: number;
};

export type VersionRow = {
  code: string;
  title: string;
  text: string;
  kind: string;
  feature: string;
  filename: string;
  source: string;
};

export type VersionChange = {
  code: string;
  title: string;
  filename: string;
  fields: string[];
  before: Record<string, string>;
  after: Record<string, string>;
};

export type VersionLinkChange = {
  relation: string;
  a: string;
  b: string;
  explanation: string;
  resolution: string;
  note: string;
};

export type VersionDiff = {
  added: VersionRow[];
  removed: VersionRow[];
  changed: VersionChange[];
  links_added: VersionLinkChange[];
  links_removed: VersionLinkChange[];
  decided: VersionLinkChange[];
  reopened: VersionLinkChange[];
  superseded: VersionRow[];
  reinstated: VersionRow[];
};

export type RequirementVersion = {
  id: number;
  number: number;
  trigger: string;
  label: string;
  created_at: string;
  counts: VersionCounts;
};

export type SnapshotRequirement = {
  id: number;
  document_id: number | null;
  filename: string;
  source: string;
  status: string;
  superseded_by: number | null;
  code: string;
  title: string;
  text: string;
  kind: string;
  priority: string;
  feature: string;
};

export type ChangeCounts = {
  decisions: number;
  notes: number;
  requirements: number;
  relations: number;
};

export type PendingChanges = {
  base: { id: number; number: number; label: string; created_at: string } | null;
  diff: VersionDiff;
  counts: ChangeCounts;
  total: number;
  pending_link_ids: number[];
  pending_note_ids: number[];
  has_file_changes: boolean;
  requirements: SnapshotRequirement[];
  warnings: string[];
};

export type RequirementVersionDetail = RequirementVersion & {
  diff: VersionDiff;
  requirements: SnapshotRequirement[];
  links: { source_id: number; target_id: number; relation: string; explanation: string; resolution: string; resolution_note: string }[];
};
