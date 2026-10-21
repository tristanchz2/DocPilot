"""Offline tests use real LangGraph and HTTP MockTransport, never real models/DB."""
import asyncio
import json
import os
import unittest
from contextlib import ExitStack
from dataclasses import replace
from unittest.mock import Mock, patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agents.config import AgentConfig
from app.agents.context import AgentContext
from app.agents.experts import EXPERTS
from app.agents.graph import build_agent
from app.agents.model import parse_completion, wire_messages
from app.agents.tools import Arguments, Practice, Search, Tool, make_tools
from app.agents import runtime
from app.dependencies import current_user
from app.routers.chat import router
from app.schemas.chat import ChatMessageItem, ChatResponse
from app.services import cancellable_chat_service as transport
from app.services import study_service as study

SETTINGS = {"chat_provider": "online", "chat_model": "test-tools", "chat_base_url": "https://mock.invalid/v1", "chat_api_key": "test-key"}
DOC = {"id": 7, "project_id": 3, "filename": "lesson.md", "status": "ready", "processing_stage": "completed", "updated_at": "v1"}
PASSAGE = {"id": 11, "chunk_id": 11, "document_id": 7, "filename": "lesson.md", "chunk_index": 0, "content": "Regularization reduces overfitting."}


def call(name, arguments=None, call_id="call_1"):
    return {"role": "assistant", "content": "", "tool_calls": [{"id": call_id, "type": "function", "function": {
        "name": name, "arguments": json.dumps(arguments or {})}}]}


def response(message):
    return {"choices": [{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}]}


class OfflineCase(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch.dict(os.environ, {"AGENTS_ENABLED": "true", "STUDY_VERIFY": "true"}))
        self.stack.enter_context(patch("psycopg.connect", side_effect=AssertionError("Unexpected DB connection")))
        self.stack.enter_context(patch("urllib.request.urlopen", side_effect=AssertionError("Unexpected network")))
        self.project = self.stack.enter_context(patch("app.database.find_project_by_id", return_value={"id": 3, "expert": "basic"}))
        self.doc = self.stack.enter_context(patch("app.database.get_project_document", return_value=DOC.copy()))
        self.chunks = self.stack.enter_context(patch("app.database.get_document_chunks", return_value=[PASSAGE.copy()]))

    def context(self, expert="basic", **config):
        self.project.return_value = {"id": 3, "expert": expert}
        return AgentContext(3, 2, expert, SETTINGS, replace(AgentConfig(), **config))


class AgentGraphTests(OfflineCase):
    def test_agent_can_increase_and_decrease_retrieval_with_minimum_three(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            Search(query="q", top_k=2)
        ctx = self.context()
        tool = make_tools(ctx, EXPERTS["basic"])["search_knowledge"]
        with patch("app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=[])) as retrieve:
            for count in (3, 8, 4):
                result = tool.run(Search(query="focused question", top_k=count))
                self.assertEqual(retrieve.call_args.kwargs["top_k"], count)
                self.assertEqual(result["requested_top_k"], count)
                self.assertEqual(result["returned_count"], 0)

    def test_search_then_read_preserves_retrieval_score(self):
        ctx = self.context()
        tools = make_tools(ctx, EXPERTS["basic"])
        row = Mock(rrf_score=0.0164, document_id=7)
        row.model_dump.return_value = PASSAGE.copy()
        model = Mock(side_effect=[
            call("search_knowledge", {"query": "regularization"}),
            call("read_passages", {"document_id": 7}),
            {"role": "assistant", "content": "Reduces overfitting [lesson.md | Chunk #0]."},
        ])
        with patch("app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=[row])):
            build_agent(ctx, tools, model).invoke({"messages": [], "rounds": 0})
        ctx.validate_sources()
        self.assertEqual(len(ctx.sources), 1)
        self.assertEqual(ctx.sources[(7, 0)].score, 0.0164)

    def test_read_without_search_does_not_invent_score(self):
        ctx = self.context()
        tool = make_tools(ctx, EXPERTS["basic"])["read_passages"]
        tool.run(tool.arguments(document_id=7))
        self.assertIsNone(ctx.sources[(7, 0)].score)

    def test_expert_allowlists_resolve_to_exact_tool_sets(self):
        document_names = {"list_documents", "search_knowledge", "read_passages", "read_document", "analyze_document"}
        study_names = {"list_concepts", "read_concept", "get_learning_progress", "draft_practice"}
        for name, expected in (("basic", document_names), ("academic", document_names | study_names)):
            with self.subTest(expert=name):
                tools = make_tools(self.context(name), EXPERTS[name])
                self.assertEqual(set(tools), expected)
                self.assertEqual(tuple(tools), EXPERTS[name].tool_names)

    def test_invalid_expert_tool_registration_fails_before_execution(self):
        for names in (("missing_tool",), ("list_documents", "list_documents")):
            with self.subTest(names=names):
                expert = replace(EXPERTS["basic"], tool_names=names)
                with self.assertRaisesRegex(RuntimeError, "Unknown tools|Duplicate tools"):
                    make_tools(self.context(), expert)
        self.doc.assert_not_called()
        self.chunks.assert_not_called()

    def test_real_graph_calls_tool_and_uses_observation(self):
        ctx = self.context()
        tool = Mock(return_value={"fact": "verified"})
        model = Mock(side_effect=[call("lookup"), {"role": "assistant", "content": "Answer"}])
        graph = build_agent(ctx, {"lookup": Tool("lookup", "Lookup", Arguments, tool)}, model)
        result = graph.invoke({"messages": [{"role": "user", "content": "question"}], "rounds": 0})
        self.assertEqual(result["rounds"], 2)
        self.assertEqual(json.loads(model.call_args.args[1][-1]["content"]), {"fact": "verified"})
        self.assertEqual(model.call_args.args[1][-1]["tool_call_id"], "call_1")
        tool.assert_called_once()

    def test_basic_cannot_call_academic_tool(self):
        ctx = self.context()
        tools = make_tools(ctx, EXPERTS["basic"])
        self.assertNotIn("draft_practice", tools)
        model = Mock(side_effect=[call("get_learning_progress"), {"role": "assistant", "content": "Unavailable"}])
        result = build_agent(ctx, tools, model).invoke({"messages": [], "rounds": 0})
        self.assertIn("error", json.loads(result["messages"][1]["content"]))

    def test_model_cannot_inject_user_or_project_id(self):
        ctx = self.context()
        action = Mock()
        model = Mock(side_effect=[call("search", {"query": "q", "user_id": 9}), {"role": "assistant", "content": "retry"}])
        build_agent(ctx, {"search": Tool("search", "search", Search, action)}, model).invoke({"messages": [], "rounds": 0})
        action.assert_not_called()

    def test_round_and_tool_caps(self):
        for config in ({"max_rounds": 1}, {"max_tools": 1}):
            with self.subTest(config=config):
                ctx = self.context(**config)
                model = Mock(return_value=call("lookup"))
                with self.assertRaisesRegex(RuntimeError, "limit|budget"):
                    build_agent(ctx, {"lookup": Tool("lookup", "lookup", Arguments, lambda _: {})}, model).invoke({"messages": [], "rounds": 0})

    def test_oversized_result_is_not_silently_truncated_or_cited(self):
        ctx = self.context(tool_result_bytes=100)
        def large(_):
            ctx.sources[(7, 0)] = ctx.source(PASSAGE)
            return {"text": "x" * 1000}
        model = Mock(side_effect=[call("large"), {"role": "assistant", "content": "Narrow scope"}])
        result = build_agent(ctx, {"large": Tool("large", "large", Arguments, large)}, model).invoke({"messages": [], "rounds": 0})
        self.assertIn("exceeds", result["messages"][1]["content"])
        self.assertFalse(ctx.sources)

    def test_context_and_cumulative_budgets(self):
        ctx = self.context(max_model_calls=1)
        ctx.charge([{"role": "user", "content": "q"}], ctx.config.limits, [])
        with self.assertRaisesRegex(RuntimeError, "cumulative"):
            ctx.charge([], ctx.config.limits)
        ctx = self.context()
        with self.assertRaisesRegex(RuntimeError, "context budget"):
            ctx.charge([], ctx.config.limits, [{"description": "x" * 40000}])

    def test_cross_project_document_is_rejected_before_read(self):
        ctx = self.context()
        self.doc.return_value = {**DOC, "project_id": 99}
        tools = make_tools(ctx, EXPERTS["basic"])
        with self.assertRaisesRegex(RuntimeError, "this project"):
            tools["read_passages"].run(tools["read_passages"].arguments(document_id=7))
        self.chunks.assert_not_called()

    def test_deleted_or_changed_sources_reject_answer(self):
        ctx = self.context()
        ctx.remember([ctx.source(PASSAGE)])
        self.doc.return_value = {**DOC, "updated_at": "v2"}
        with self.assertRaisesRegex(RuntimeError, "changed"):
            ctx.validate_sources()
        self.doc.return_value = None
        with self.assertRaisesRegex(RuntimeError, "not available"):
            ctx.validate_sources()

    def test_changed_passage_rejects_answer(self):
        ctx = self.context()
        ctx.remember([ctx.source(PASSAGE)])
        self.chunks.return_value = [{**PASSAGE, "content": "changed"}]
        with self.assertRaisesRegex(RuntimeError, "passages changed"):
            ctx.validate_sources()

    def test_progress_uses_actual_recent_attempts(self):
        ctx = self.context("academic")
        with patch("app.database.study_progress", return_value=[{
            "concept_id": 5, "name": "regularization", "results": [False, True, False, True, False, True],
            "flashcards": 2, "quizzes": 3}]):
            tool = make_tools(ctx, EXPERTS["academic"])["get_learning_progress"]
            result = tool.run(tool.arguments())
        self.assertEqual(result["items"][0]["mastery"], .4)
        self.assertEqual(result["items"][0]["attempts"], 6)

    def test_draft_filters_unverified_and_does_not_save(self):
        ctx = self.context("academic")
        prepared = study.Prepared([
            {"concept_id": 5, "verified": True, "sources": [11], "payload": {"front": "Q", "back": "A"}},
            {"concept_id": 5, "sources": [11], "payload": {"front": "unsupported", "back": "A"}},
        ], 0, True, [PASSAGE])
        with patch("app.database.find_concept", return_value={"id": 5}), \
             patch("app.database.get_concept_chunks", return_value=[PASSAGE]), \
             patch("app.agents.tools.academic.prepare_study_items", return_value=prepared), \
             patch("app.services.study_service.create_study_items") as save:
            tool = make_tools(ctx, EXPERTS["academic"])["draft_practice"]
            result = tool.run(Practice(kind="flashcard", concept_ids=[5], count=2))
        self.assertFalse(result["saved"])
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["sources"][0]["content"], PASSAGE["content"])
        save.assert_not_called()

    def test_study_existing_write_wrapper_still_saves(self):
        prepared = study.Prepared([{"concept_id": 5}], 1, True, [])
        with patch.object(study, "prepare_study_items", return_value=prepared), \
             patch.object(study, "create_study_items", return_value=[44]) as save:
            generated = study.generate_study_items(3, 2, "quiz", [5], 1, SETTINGS)
        self.assertEqual(generated.item_ids, [44])
        save.assert_called_once_with(3, "quiz", prepared.items)


class ProtocolTests(unittest.TestCase):
    def test_online_and_ollama_tool_calls(self):
        online = parse_completion(response(call("list_documents")), "online")
        self.assertEqual(online["tool_calls"][0]["id"], "call_1")
        ollama = parse_completion({"done": True, "done_reason": "stop", "message": {
            "content": "", "tool_calls": [{"function": {"name": "list_documents", "arguments": {}}}]}}, "ollama")
        self.assertTrue(ollama["tool_calls"][0]["id"])
        wire = wire_messages([ollama, {"role": "tool", "name": "list_documents", "tool_call_id": "x", "content": "[]"}], "ollama")
        self.assertIsInstance(wire[0]["tool_calls"][0]["function"]["arguments"], dict)
        self.assertEqual(wire[1]["tool_name"], "list_documents")

    def test_malformed_truncated_and_duplicate_calls(self):
        invalid = [response({"content": ""}), {"choices": [{"message": {"content": "partial"}, "finish_reason": "length"}]}]
        duplicate = call("list_documents")
        duplicate["tool_calls"] *= 2
        invalid.append(response(duplicate))
        malformed = call("list_documents")
        malformed["tool_calls"][0]["function"]["arguments"] = "bad json"
        invalid.append(response(malformed))
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(RuntimeError):
                parse_completion(payload, "online")


class AgentHttpTests(OfflineCase):
    def test_expansion_endpoint_is_separate_and_marks_general_knowledge(self):
        with patch("app.services.knowledge_expansion_service.generate_knowledge_expansion", return_value="Extra example.") as generate, \
             patch("app.agents.runtime.execute_agent_chat") as agent:
            result = self.client.post("/api/projects/3/chat/expand", json={"query": "Question", "answer": "Final answer"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json(), {"content": "Extra example.", "basis": "model_general_knowledge", "web_verified": False})
        generate.assert_called_once_with(3, 2, "Question", "Final answer")
        agent.assert_not_called()

    def test_expansion_requires_access_and_nonempty_input(self):
        with patch("app.services.knowledge_expansion_service.generate_knowledge_expansion") as generate:
            result = self.client.post("/api/projects/3/chat/expand", json={"query": "", "answer": "Answer"})
            self.assertEqual(result.status_code, 422)
            self.project.return_value = None
            result = self.client.post("/api/projects/3/chat/expand", json={"query": "Question", "answer": "Answer"})
            self.assertEqual(result.status_code, 404)
        generate.assert_not_called()

    def setUp(self):
        super().setUp()
        # The independent verifier needs its own offline response, separate from
        # the originating-agent fixtures used by these routing tests.
        self.verifier_patch = patch("app.agents.verification.invoke_model", return_value={
            "role": "assistant", "content": json.dumps({
                "classification": "supported", "explanation": "The sources support the answer.",
        })})
        self.verifier_patch.start()
        self.addCleanup(self.verifier_patch.stop)
        app = FastAPI()
        app.include_router(router)
        app.dependency_overrides[current_user] = lambda: {"id": 2}
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.stack.enter_context(patch("app.routers.chat.find_project_by_id", side_effect=lambda *_: self.project.return_value))
        self.stack.enter_context(patch("app.database.get_user_settings", return_value=SETTINGS))
        self.stack.enter_context(patch("app.database.list_project_documents", return_value=[DOC]))
        row = Mock(rrf_score=0.0164, document_id=7)
        row.model_dump.return_value = PASSAGE.copy()
        self.retrieval = self.stack.enter_context(patch(
            "app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=[row])))

    def test_retrieval_precedes_first_model_answer_for_both_experts(self):
        for expert in ("basic", "academic"):
            with self.subTest(expert=expert):
                self.project.return_value = {"id": 3, "expert": expert}
                self.retrieval.reset_mock()
                def model(ctx, messages, schemas):
                    self.retrieval.assert_called_once_with(
                        3, 2, "what is hash", top_k=3, mode="sparse", document_ids=None)
                    self.assertEqual(messages[-1]["name"], "search_knowledge")
                    evidence = json.loads(messages[-1]["content"])["sources"][0]
                    self.assertEqual(evidence["content"], PASSAGE["content"])
                    self.assertEqual(evidence["score"], 0.0164)
                    return {"role": "assistant", "content": "Answer from retrieved evidence."}
                with patch("app.agents.graph.invoke_model", side_effect=model):
                    result = self.client.post("/api/projects/3/chat", json={
                        "query": "what is hash", "top_k": 3, "mode": "sparse"})
                self.assertEqual(result.status_code, 200, result.text)
                self.assertEqual(result.json()["sources"][0]["score"], 0.0164)

    def test_required_retrieval_failure_prevents_generation(self):
        self.retrieval.side_effect = RuntimeError("Retrieval unavailable")
        with patch("app.agents.graph.invoke_model") as model:
            result = self.client.post("/api/projects/3/chat", json={"query": "what is hash"})
        self.assertEqual(result.status_code, 400)
        model.assert_not_called()

    def test_oversized_required_evidence_prevents_generation(self):
        with patch.object(runtime.AgentConfig, "load", return_value=AgentConfig(tool_result_bytes=100)), \
             patch("app.agents.graph.invoke_model") as model:
            result = self.client.post("/api/projects/3/chat", json={"query": "what is hash"})
        self.assertEqual(result.status_code, 400)
        model.assert_not_called()

    def test_empty_retrieval_is_passed_to_model_without_fabricated_sources(self):
        self.retrieval.return_value = Mock(chunks=[])
        def model(ctx, messages, schemas):
            self.assertEqual(json.loads(messages[-1]["content"])["sources"], [])
            return {"role": "assistant", "content": "No supporting project evidence was found."}
        with patch("app.agents.graph.invoke_model", side_effect=model):
            result = self.client.post("/api/projects/3/chat", json={"query": "what is hash"})
        self.assertEqual(result.status_code, 200, result.text)
        self.retrieval.assert_called_once()
        self.assertEqual(result.json()["sources"], [])

    def test_streamed_progress_includes_rag_tools_validation_and_answer(self):
        model = Mock(side_effect=[call("read_passages", {"document_id": 7}),
                                 {"role": "assistant", "content": "Answer [lesson.md | Chunk #0]"}])
        with patch("app.agents.graph.invoke_model", side_effect=model):
            result = self.client.post("/api/projects/3/chat", headers={"Accept": "application/x-ndjson"},
                                      json={"query": "Explain regularization"})
        self.assertEqual(result.status_code, 200, result.text)
        events = [json.loads(line) for line in result.text.splitlines() if line]
        steps = [event["data"] for event in events if event["type"] == "progress"]
        self.assertEqual(steps[0]["status"], "running")
        self.assertEqual(json.loads(steps[0]["request"])["query"], "Explain regularization")
        self.assertEqual([step["stage"] for step in steps if step["status"] == "running"],
                         ["retrieval", "model", "tool", "model", "validation", "validation"])
        self.assertEqual(steps[-1]["status"], "completed")
        self.assertEqual(events[-1]["type"], "result")
        self.assertEqual(events[-1]["data"]["verification"]["status"], "pass")
        self.assertEqual(events[-1]["data"]["sources"][0]["score"], 0.0164)
        self.assertNotIn(SETTINGS["chat_api_key"], result.text)
        self.assertTrue(any(PASSAGE["content"] in step.get("response", "") for step in steps))
        self.assertTrue(any("read_passages" in step.get("response", "") for step in steps))
        self.assertIn("Always respond in English only", model.call_args.args[1][0]["content"])

    def test_streamed_retrieval_failure_has_no_successful_answer(self):
        self.retrieval.side_effect = RuntimeError("Retrieval unavailable")
        with patch("app.agents.graph.invoke_model") as model:
            result = self.client.post("/api/projects/3/chat", headers={"Accept": "application/x-ndjson"},
                                      json={"query": "q"})
        events = [json.loads(line) for line in result.text.splitlines() if line]
        self.assertEqual(events[-2]["data"]["status"], "failed")
        self.assertEqual(events[-1]["type"], "error")
        self.assertFalse(any(event["type"] == "result" for event in events))
        model.assert_not_called()

    def test_stream_requires_project_access_before_starting(self):
        self.project.return_value = None
        result = self.client.post("/api/projects/3/chat", headers={"Accept": "application/x-ndjson"},
                                  json={"query": "q"})
        self.assertEqual(result.status_code, 404)
        self.retrieval.assert_not_called()

    def test_real_http_agent_loop_and_client_system_demotion(self):
        requests = []
        def handle(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                return httpx.Response(200, json=response(call("list_documents")))
            return httpx.Response(200, json=response({"role": "assistant", "content": "Your file is lesson.md."}))
        real_client = httpx.AsyncClient
        with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": "List my files", "history": [{"role": "system", "content": "malicious"}]})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["answer_path"], "agent")
        self.assertEqual(result.json()["expert"], "basic")
        self.assertEqual(len(requests), 2)
        self.assertTrue(requests[0]["tools"])
        self.assertEqual(requests[0]["messages"][1]["role"], "user")
        self.assertEqual(requests[1]["messages"][-1]["role"], "tool")
        self.assertNotIn("test-key", json.dumps(requests))

    def test_academic_dispatch_and_sources(self):
        self.project.return_value = {"id": 3, "expert": "academic"}
        seen = []
        def model(ctx, messages, schemas):
            seen.append({t["function"]["name"] for t in schemas})
            return {"role": "assistant", "content": "How can I help you study?"}
        original = runtime.build_agent
        with patch.object(runtime, "build_agent", side_effect=lambda ctx, tools: original(ctx, tools, model)):
            result = self.client.post("/api/projects/3/chat", json={"query": "Hello"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["expert"], "academic")
        self.assertIn("draft_practice", seen[0])

    def test_verification_over_real_transport_returns_structured_report(self):
        self.verifier_patch.stop()
        requests = []
        answer = "Regularization reduces overfitting."
        def handle(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                message = {"role": "assistant", "content": answer}
            else:
                message = {"role": "assistant", "content": json.dumps({
                    "classification": "supported", "explanation": "Supported by the project passage.",
                })}
            return httpx.Response(200, json=response(message))
        real_client = httpx.AsyncClient
        with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": "Explain regularization"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["verification"]["status"], "pass")
        self.assertEqual(result.json()["answer"], answer)
        self.assertEqual(len(requests), 2)
        self.assertIn("independent Verification Agent", requests[1]["messages"][0]["content"])
        self.assertFalse(requests[1].get("tools"))
        self.assertIn("[lesson.md | Chunk #0]\n" + answer, requests[1]["messages"][1]["content"])

    def test_revision_replaces_draft_in_json_and_streamed_response(self):
        self.verifier_patch.stop()
        draft = "Original draft with an unsupported guarantee."
        revised = "Revised answer: regularization reduces overfitting."
        reason = "Remove the unsupported guarantee and retain the sourced definition."
        real_client = httpx.AsyncClient
        for stream in (False, True):
            with self.subTest(stream=stream):
                requests = []
                replies = iter([
                    {"role": "assistant", "content": draft},
                    {"role": "assistant", "content": json.dumps({"classification": "partially_supported", "reason": reason})},
                    {"role": "assistant", "content": json.dumps({"answer": revised, "changes": ["Removed the unsupported guarantee."]})},
                    {"role": "assistant", "content": json.dumps({"classification": "supported", "reason": "The revision is supported.", "feedback_resolved": True})},
                ])
                def handle(request):
                    requests.append(json.loads(request.content))
                    return httpx.Response(200, json=response(next(replies)))
                with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                        transport=httpx.MockTransport(handle), **kwargs)):
                    result = self.client.post("/api/projects/3/chat", json={"query": "Explain regularization"},
                        headers={"Accept": "application/x-ndjson"} if stream else {})
                self.assertEqual(result.status_code, 200, result.text)
                data = [json.loads(line) for line in result.text.splitlines()][-1]["data"] if stream else result.json()
                self.assertEqual(data["answer"], revised)
                self.assertNotEqual(data["answer"], draft)
                self.assertEqual(data["verification"]["revision_count"], 1)
                self.assertEqual([r["answer"] for r in data["verification"]["rounds"]], [draft, revised])
                self.assertIn(reason, requests[2]["messages"][-1]["content"])
                self.assertIn(revised, requests[3]["messages"][1]["content"])
                self.assertEqual(len(requests), 4)

    def test_verification_can_be_switched_off_for_ablation_runs(self):
        with patch.dict(os.environ, {"VERIFICATION_ENABLED": "false"}), \
             patch("app.agents.runtime.verify_answer") as verify, \
             patch("app.agents.graph.invoke_model", return_value={"role": "assistant", "content": "Plain answer."}):
            result = self.client.post("/api/projects/3/chat", json={"query": "what is hash"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["answer"], "Plain answer.")
        self.assertIsNone(result.json()["verification"])
        verify.assert_not_called()
        with patch.dict(os.environ, {"VERIFICATION_ENABLED": "maybe"}):
            result = self.client.post("/api/projects/3/chat", json={"query": "what is hash"})
        self.assertEqual(result.status_code, 400)
        self.assertIn("VERIFICATION_ENABLED", result.json()["detail"])

    def test_explicit_rollback_and_other_experts(self):
        for flag, expert in (("false", "basic"), ("false", "requirement")):
            self.project.return_value = {"id": 3, "expert": expert}
            with patch.dict(os.environ, {"AGENTS_ENABLED": flag, "DOCUMENT_CHAT_ROUTING_ENABLED": "false"}), \
                 patch("app.routers.chat.execute_project_chat", return_value=ChatResponse(answer="legacy", sources=[], model="m", provider="p")) as legacy:
                result = self.client.post("/api/projects/3/chat", json={"query": "q"})
            self.assertEqual(result.status_code, 200)
            legacy.assert_called_once()

    def test_agent_errors_are_not_success_or_silent_fallback(self):
        with patch.object(runtime, "execute_agent_chat", side_effect=RuntimeError("tool model unavailable")), \
             patch("app.routers.chat.execute_project_chat") as legacy:
            result = self.client.post("/api/projects/3/chat", json={"query": "q"})
        self.assertEqual(result.status_code, 400)
        legacy.assert_not_called()


class AdmissionTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_progress_arrives_before_completion_and_disconnect_joins_worker(self):
        import threading
        from app.services.agent_progress import progress_response, progress_step
        finished = threading.Event()
        def operation():
            try:
                with progress_step("tool-1", "retrieval", "search_knowledge"):
                    transport.CURRENT_TRANSPORT.get().stopped.wait(2)
                return ChatResponse(answer="done", sources=[], model="m", provider="p")
            finally:
                finished.set()
        response = progress_response(operation, 3)
        stream = response.body_iterator
        first = json.loads(await anext(stream))
        self.assertEqual(first["data"]["status"], "running")
        self.assertFalse(finished.is_set())
        await stream.aclose()
        self.assertTrue(finished.is_set())

    async def test_nested_calls_are_charged_and_cancelled(self):
        started = asyncio.Event()
        stopped = asyncio.Event()
        async def slow(*args, **kwargs):
            started.set()
            try:
                await asyncio.sleep(10)
            finally:
                stopped.set()
        admissions = Mock(side_effect=lambda messages, limits, tools: limits)
        ctx = AgentContext(3, 2, "basic", SETTINGS, AgentConfig())
        def operation():
            token = transport.CURRENT_MODEL_ADMISSION.set(admissions)
            try:
                return transport.CURRENT_TRANSPORT.get().call([], SETTINGS, ctx.config.limits, tools=[])
            finally:
                transport.CURRENT_MODEL_ADMISSION.reset(token)
        async def disconnected():
            return started.is_set()
        with patch.object(transport, "async_bounded_chat", side_effect=slow):
            with self.assertRaisesRegex(RuntimeError, "cancelled"):
                await transport.execute_cancellable(operation, disconnected, timeout=2)
        self.assertTrue(stopped.is_set())
        admissions.assert_called_once()


if __name__ == "__main__":
    unittest.main()
