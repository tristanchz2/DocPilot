import React from "react";
import ReactDOM from "react-dom/client";
import "./styles.css";
import { App } from "./App";

// Re-export router
export { navigate, urls, useRoute, parseRoute } from "./router";

// Re-export types
export type {
  AuthMode,
  ProjectView,
  AppRoute,
  User,
  UserSettings,
  PreprocessorTool,
  PreprocessorFileType,
  PreprocessorSettings as PreprocessorSettingsData,
  TestEmbeddingResult,
  TestChatResult,
  Project,
  Collection,
  ProjectSource,
  DocumentResponse,
  DocumentUploadResponse,
  DocumentChunkResponse,
  Concept,
  ConceptChunk,
  ConceptTopic,
  ConceptTree,
  StudyKind,
  StudySource,
  StudyItemStats,
  FlashcardItem,
  QuizItem,
  StudyItem,
  StudyAttemptResult,
  StudyGenerateResult,
  ConceptProgress,
  ConceptReview,
  ChunkItem,
  ChunkResponse,
  ChatSource,
  ChatMessage,
  Ripple,
  AskOptions,
} from "./types";

// Re-export API client utilities
export { API_URL, apiError, apiRequest } from "./api/client";

// Re-export common components & hooks
export { useAskDialog } from "./hooks/useAskDialog";
export { Brand } from "./components/common/Brand";
export { FieldIcon, ChatSvg, FolderSvg } from "./components/common/Icons";
export { RippleButton } from "./components/common/RippleButton";
export { PanelHeader } from "./components/common/PanelHeader";
export { AgentCard } from "./components/common/AgentCard";
export { ExpertNode } from "./components/common/ExpertNode";

// Re-export dialog components
export { Onboarding } from "./components/dialogs/Onboarding";
export { ProfileDialog } from "./components/dialogs/ProfileDialog";
export { SettingsDialog, SettingsSidebar } from "./components/dialogs/SettingsDialog";
export { PreprocessorSettings } from "./components/settings/PreprocessorSettings";
export { ChunkViewerDialog } from "./components/dialogs/ChunkViewerDialog";
export { StudyPanel } from "./components/study/StudyPanel";
export { MindMapPanel } from "./components/map/MindMapPanel";
export { buildMindMap, masteryBand, linkPath } from "./components/map/layout";

// Re-export page components
export { Landing, LandingPage } from "./pages/LandingPage";
export { Login, AuthPage } from "./pages/AuthPage";
export { Workspace, WorkspacePage, SORT_OPTIONS, formatProjectDate } from "./pages/WorkspacePage";
export { ProjectPage } from "./pages/ProjectPage/ProjectPage";
export { SourcesAccordion } from "./pages/ProjectPage/SourcesAccordion";

export { App };

// Application Entry Point
const rootElement = document.getElementById("root");
if (rootElement) {
  ReactDOM.createRoot(rootElement).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  );
}
