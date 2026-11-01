import React from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";
import { EmbeddingIndexPanel } from "../src/components/dialogs/EmbeddingIndexPanel";
import { apiRequest } from "../src/api/client";

vi.mock("../src/api/client", () => ({ apiRequest: vi.fn() }));
const request = vi.mocked(apiRequest);
beforeEach(() => request.mockReset());

it("rebuilds on demand and refreshes index coverage", async () => {
  request.mockResolvedValueOnce({ total_chunks: 2, configured_model_chunks: 0, reindex_required: true });
  render(<EmbeddingIndexPanel projectId={3} documentId={7} />);
  await screen.findByText(/0 of 2 chunks/);
  expect(request).toHaveBeenCalledTimes(1);
  request.mockResolvedValueOnce({ success: true });
  request.mockResolvedValueOnce({ total_chunks: 2, configured_model_chunks: 2, reindex_required: false });
  await userEvent.click(screen.getByRole("button", { name: "Rebuild index" }));
  await screen.findByText("All chunks match your current embedding settings.");
  expect(request).toHaveBeenNthCalledWith(2, "/api/projects/3/documents/7/embedding-index/rebuild", { method: "POST" });
});

it("keeps failed rebuilds retryable and displays the server error", async () => {
  request.mockResolvedValueOnce({ total_chunks: 2, configured_model_chunks: 0, reindex_required: true });
  render(<EmbeddingIndexPanel projectId={3} documentId={7} />);
  await screen.findByText(/0 of 2 chunks/);
  request.mockRejectedValueOnce(new Error("Embedding generation failed; existing index retained."));
  await userEvent.click(screen.getByRole("button", { name: "Rebuild index" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("existing index retained");
  expect(screen.getByRole("button", { name: "Rebuild index" })).toBeEnabled();
});

it("does not rebuild an empty document", async () => {
  request.mockResolvedValueOnce({ total_chunks: 0, configured_model_chunks: 0, reindex_required: true });
  render(<EmbeddingIndexPanel projectId={3} documentId={7} />);
  await screen.findByText("No chunks to index.");
  expect(screen.getByRole("button", { name: "Rebuild index" })).toBeDisabled();
});

it("retries only the status request when refresh fails after a successful rebuild", async () => {
  request.mockResolvedValueOnce({ total_chunks: 2, configured_model_chunks: 0, reindex_required: true });
  render(<EmbeddingIndexPanel projectId={3} documentId={7} />);
  await screen.findByText(/0 of 2 chunks/);
  request.mockResolvedValueOnce({ success: true }).mockRejectedValueOnce(new Error("Network error"));
  await userEvent.click(screen.getByRole("button", { name: "Rebuild index" }));
  await screen.findByText("Index rebuilt successfully.");
  expect(await screen.findByRole("alert")).toHaveTextContent("Unable to refresh index status");
  request.mockResolvedValueOnce({ total_chunks: 2, configured_model_chunks: 2, reindex_required: false });
  await userEvent.click(screen.getByRole("button", { name: "Refresh status" }));
  await screen.findByText("All chunks match your current embedding settings.");
  expect(request.mock.calls.filter(([, options]) => options?.method === "POST")).toHaveLength(1);
});
