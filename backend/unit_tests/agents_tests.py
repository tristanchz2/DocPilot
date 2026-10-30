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
from app.services.llm import cancellable_chat_service as transport
from app.services.academic import study_service as study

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
        self.stack.enter_context(patch.dict(os.environ, {
            "AGENTS_ENABLED": "true", "STUDY_VERIFY": "true", "QUERY_EXPANSION_ENABLED": "false",
            "RETRIEVAL_GRADER_ENABLED": "false"}))
        self.stack.enter_context(patch("app.database.list_expansion_concepts", return_value=[]))
        self.stack.enter_context(patch("psycopg.connect", side_effect=AssertionError("Unexpected DB connection")))
        self.stack.enter_context(patch("urllib.request.urlopen", side_effect=AssertionError("Unexpected network")))
        self.project = self.stack.enter_context(patch("app.database.find_project_by_id", return_value={"id": 3, "expert": "basic"}))
        self.doc = self.stack.enter_context(patch("app.database.get_project_document", return_value=DOC.copy()))
        self.chunks = self.stack.enter_context(patch("app.database.get_document_chunks", return_value=[PASSAGE.copy()]))

    def context(self, expert="basic", **config):
        self.project.return_value = {"id": 3, "expert": expert}
        return AgentContext(3, 2, expert, SETTINGS, replace(AgentConfig(), **config))


class AgentGraphTests(OfflineCase):
    def test_disabled_fulltext_tools_are_not_offered(self):
        for reading, routing, expected in (
            (False, False, set()), (False, True, set()),
            (True, False, {"read_document"}),
            (True, True, {"read_document", "analyze_document"}),
        ):
            with self.subTest(reading=reading, routing=routing), patch.dict(os.environ, {
                "DOCUMENT_FULLTEXT_CHAT_ENABLED": str(reading).lower(),
                "DOCUMENT_CHAT_ROUTING_ENABLED": str(routing).lower(),
            }):
                for expert in EXPERTS:
                    tools = make_tools(self.context(expert), EXPERTS[expert])
                    self.assertEqual(set(tools) & {"read_document", "analyze_document"}, expected)

    def test_same_failed_tool_is_not_executed_twice_and_loop_finishes(self):
        ctx = self.context()
        action = Mock(return_value={"error": "Unavailable"})
        replies = [call("lookup"), call("lookup", call_id="again"),
                   {"role": "assistant", "content": "There is insufficient evidence."}]
        def model(context, messages, schemas):
            context.charge(messages, context.config.limits, schemas)
            if len(replies) == 1:
                self.assertEqual(schemas, [])
                self.assertIn("Tool exploration is complete", messages[-1]["content"])
            return replies.pop(0)
        result = build_agent(ctx, {"lookup": Tool("lookup", "Lookup", Arguments, action)}, model).invoke(
            {"messages": [], "rounds": 0})
        action.assert_called_once()
        self.assertEqual(result["rounds"], 3)
        self.assertEqual(ctx.model_calls, 3)

    def test_changed_arguments_can_recover_after_a_tool_error(self):
        ctx = self.context()
        action = Mock(side_effect=[{"error": "Narrow scope"}, {"fact": "Useful evidence"}])
        model = Mock(side_effect=[call("lookup", {"query": "broad"}),
                                 call("lookup", {"query": "focused", "top_k": 1}),
                                 {"role": "assistant", "content": "Answer"}])
        build_agent(ctx, {"lookup": Tool("lookup", "Lookup", Search, action)}, model).invoke(
            {"messages": [], "rounds": 0})
        self.assertEqual(action.call_count, 2)
        self.assertEqual(ctx.stalled_steps, 0)

    def test_duplicate_search_and_read_keep_one_complete_passage(self):
        ctx = self.context()
        passage = {**PASSAGE, "content": "unique-evidence " * 600}
        self.chunks.return_value = [passage]
        row = Mock(rrf_score=0.0164, document_id=7)
        row.model_dump.return_value = passage
        tools = make_tools(ctx, EXPERTS["basic"])
        replies = [call("search_knowledge", {"query": "q"}),
                   call("search_knowledge", {"query": "q", "top_k": 5}, call_id="again"),
                   call("read_passages", {"document_id": 7}),
                   {"role": "assistant", "content": "Answer [lesson.md | Chunk #0]"}]
        def model(context, messages, schemas):
            context.charge(messages, context.config.limits, schemas)
            return replies.pop(0)
        with patch("app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=[row])) as search:
            result = build_agent(ctx, tools, model).invoke({"messages": [], "rounds": 0})
        search.assert_called_once()
        observations = [json.loads(m["content"]) for m in result["messages"] if m["role"] == "tool"]
        self.assertEqual(observations[0]["sources"][0]["content"], passage["content"])
        for observation in observations[1:]:
            self.assertNotIn("content", observation["sources"][0])
            self.assertIn("content_reference", observation["sources"][0])
        self.assertEqual(ctx.sources[(7, 0)].content, passage["content"])
        self.assertEqual(ctx.sources[(7, 0)].score, 0.0164)

    def test_retrieval_admits_whole_passages_and_reports_omissions(self):
        from app.agents.nodes import execute_tools
        ctx = self.context()
        tools = make_tools(ctx, EXPERTS["basic"])
        rows = []
        for index in range(5):
            row = Mock(rrf_score=.01, document_id=7)
            row.model_dump.return_value = {**PASSAGE, "chunk_index": index, "content": str(index) * 4000}
            rows.append(row)
        with patch("app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=rows)) as search:
            result = execute_tools({"messages": [call("search_knowledge", {"query": "q", "top_k": 5})],
                                    "rounds": 0}, ctx=ctx, tools=tools)
        observation = json.loads(result["messages"][-1]["content"])
        self.assertEqual(search.call_args.kwargs["top_k"], 5)
        self.assertTrue(observation["budget_limited"])
        self.assertGreater(observation["returned_count"], 0)
        self.assertLess(observation["returned_count"], 5)
        self.assertEqual(observation["returned_count"] + observation["omitted_count"], 5)
        self.assertEqual(len(ctx.sources), observation["returned_count"])
        for source in observation["sources"]:
            self.assertEqual(source["content"], str(source["chunk_index"]) * 4000)
        self.assertTrue(ctx.fits(result["messages"], [tool.schema() for tool in tools.values()]))

    def test_new_tool_evidence_cannot_overflow_the_next_model_call(self):
        from app.agents.nodes import execute_tools
        ctx = self.context(limits=replace(AgentConfig().limits, context_tokens=32768))
        first = {**PASSAGE, "content": "a" * 17000}
        second = {**PASSAGE, "chunk_index": 1, "content": "b" * 17000}
        ctx.remember([ctx.source(first)])
        def read(_):
            ctx.remember([ctx.source(second)])
            return {"sources": [second]}
        tool = Tool("read_passages", "Read", Arguments, read)
        messages = [call("read_passages", call_id="first"),
                    {"role": "tool", "name": "read_passages", "tool_call_id": "first",
                     "content": json.dumps({"sources": [first]})},
                    call("read_passages", call_id="second")]
        result = execute_tools({"messages": messages, "rounds": 1}, ctx=ctx, tools={"read_passages": tool})
        self.assertEqual(json.loads(result["messages"][-1]["content"])["error_code"], "evidence_budget")
        self.assertNotIn((7, 1), ctx.sources)
        ctx.charge(result["messages"], ctx.config.limits, [tool.schema()])

    def test_cached_evidence_still_checks_document_version(self):
        from app.agents.nodes import execute_tools
        ctx = self.context()
        tools = make_tools(ctx, EXPERTS["basic"])
        state = execute_tools({"messages": [call("read_passages", {"document_id": 7})], "rounds": 0},
                              ctx=ctx, tools=tools)
        self.doc.return_value = {**DOC, "updated_at": "v2"}
        state["messages"].append(call("read_passages", {"document_id": 7}, call_id="again"))
        with self.assertRaisesRegex(RuntimeError, "changed"):
            execute_tools(state, ctx=ctx, tools=tools)

    def test_agent_can_increase_and_decrease_retrieval_after_initial_five(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            Search(query="q", top_k=0)
        ctx = self.context()
        tool = make_tools(ctx, EXPERTS["basic"])["search_knowledge"]
        with patch("app.agents.tools.documents.retrieve_project_chunks", return_value=Mock(chunks=[])) as retrieve:
            for count in (5, 8, 2, 1):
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
        self.stack.enter_context(patch.dict(os.environ, {
            "DOCUMENT_FULLTEXT_CHAT_ENABLED": "true", "DOCUMENT_CHAT_ROUTING_ENABLED": "true"}))
        document_names = {"list_documents", "search_knowledge", "read_passages", "read_document", "analyze_document"}
        study_names = {"list_concepts", "read_concept", "get_learning_progress", "get_review_attempts", "list_mistakes", "draft_practice"}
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
            ctx.charge([], ctx.config.limits, [{"description": "x" * ctx.config.limits.context_tokens}])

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

    def test_review_attempts_include_recovery_and_are_read_only(self):
        ctx = self.context("academic")
        rows = [{"attempt_id": 9, "correct": True, "payload": {"answer": 0}, "response": {"selected": 0}},
                {"attempt_id": 8, "correct": False, "payload": {"answer": 0}, "response": {"selected": 1}}]
        with patch("app.database.find_concept", return_value={"id": 5, "name": "Regularization"}) as find, \
             patch("app.database.list_quiz_review_attempts", return_value=rows) as read, \
             patch("app.database.record_study_attempt") as save:
            tool = make_tools(ctx, EXPERTS["academic"])["get_review_attempts"]
            result = tool.run(tool.arguments(concept_id=5, limit=2))
        find.assert_called_once_with(5, 3, 2)
        read.assert_called_once_with(5, 3, 2, 2)
        self.assertEqual(result["attempts"], rows)
        self.assertEqual(result["returned_count"], 2)
        save.assert_not_called()

    def test_review_attempts_reject_inaccessible_concept_before_reading(self):
        ctx = self.context("academic")
        with patch("app.database.find_concept", return_value=None), \
             patch("app.database.list_quiz_review_attempts") as read:
            tool = make_tools(ctx, EXPERTS["academic"])["get_review_attempts"]
            with self.assertRaises(LookupError):
                tool.run(tool.arguments(concept_id=99))
        read.assert_not_called()

    def test_review_tool_is_academic_only_and_bounded(self):
        from pydantic import ValidationError
        for expert in ("basic", "requirement"):
            self.assertNotIn("get_review_attempts", make_tools(self.context(expert), EXPERTS[expert]))
        tool = make_tools(self.context("academic"), EXPERTS["academic"])["get_review_attempts"]
        for invalid in (0, 13):
            with self.assertRaises(ValidationError):
                tool.arguments(concept_id=5, limit=invalid)
        with self.assertRaises(ValidationError):
            tool.arguments(concept_id=5, user_id=99)
        with patch("app.database.find_concept", return_value={"name": "Concept"}), \
             patch("app.database.list_quiz_review_attempts", return_value=[]):
            result = tool.run(tool.arguments(concept_id=5))
        self.assertEqual(result["attempts"], [])
        self.assertEqual(result["returned_count"], 0)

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
             patch("app.services.academic.study_service.create_study_items") as save:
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
                        3, 2, "what is hash", top_k=5, mode="sparse", document_ids=None)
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
        with patch.object(runtime.AgentConfig, "load", return_value=AgentConfig(tool_result_bytes=100, query_expansion_enabled=False)), \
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
        self.assertEqual(len(requests), 3)
        self.assertTrue(requests[0]["tools"])
        self.assertEqual(requests[0]["messages"][1]["role"], "user")
        self.assertEqual(requests[1]["messages"][-2]["role"], "tool")
        self.assertFalse(requests[2].get("tools"))
        self.assertEqual([r["max_tokens"] for r in requests], [1024, 1024, 4096])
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

    def test_expansion_once_before_retrieval_preserves_original_question_over_http(self):
        self.verifier_patch.stop()
        question = "Explain ORM without assuming a Django version"
        requests = []
        replies = iter([
            {"role": "assistant", "content": '{"terms":["object relational mapping"]}'},
            call("search_knowledge", {"query": "ORM limitations", "top_k": 2}),
            {"role": "assistant", "content": "READY"},
            {"role": "assistant", "content": "Evidence-based answer."},
            {"role": "assistant", "content": '{"classification":"supported","explanation":"Supported."}'},
        ])
        def handle(request):
            requests.append(json.loads(request.content))
            if len(requests) == 1:
                self.retrieval.assert_not_called()
            return httpx.Response(200, json={**response(next(replies)), "usage": {"completion_tokens": 10}})
        real_client = httpx.AsyncClient
        with patch.dict(os.environ, {"QUERY_EXPANSION_ENABLED": "true"}), \
             patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                 transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": question},
                                      headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in result.text.splitlines() if line.strip()]
        self.assertEqual(events[-1]["type"], "result", result.text)
        self.assertEqual(events[-1]["data"]["answer"], "Evidence-based answer.")
        self.assertEqual([r["max_tokens"] for r in requests], [512, 1024, 1024, 4096, 1024])
        first, followup = self.retrieval.call_args_list
        self.assertEqual(first.args[2], question)
        self.assertEqual(first.kwargs["top_k"], 5)
        self.assertEqual(first.kwargs["expansion_terms"], ("object relational mapping",))
        self.assertEqual(followup.kwargs["top_k"], 2)
        self.assertNotIn("expansion_terms", followup.kwargs)
        self.assertTrue(any(m.get("content") == question for m in requests[3]["messages"]))
        self.assertIn(question, requests[4]["messages"][1]["content"])
        expansion_events = [e for e in events if e.get("data", {}).get("id") == "query-expansion"]
        self.assertEqual([e["data"]["status"] for e in expansion_events], ["running", "completed"])

    def test_invalid_expansion_falls_back_without_retry_over_http(self):
        requests = []
        replies = iter([
            {"role": "assistant", "content": "private malformed provider output"},
            {"role": "assistant", "content": "READY"},
            {"role": "assistant", "content": "Answer using the original question."},
        ])
        def handle(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json=response(next(replies)))
        real_client = httpx.AsyncClient
        with patch.dict(os.environ, {"QUERY_EXPANSION_ENABLED": "true"}), \
             patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                 transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": "ORM"})
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(len(requests), 3)
        self.retrieval.assert_called_once_with(3, 2, "ORM", top_k=5, mode="hybrid", document_ids=None)
        self.assertNotIn("private malformed", result.text)

    def test_grader_http_followup_rechecks_new_evidence_and_streams_english_progress(self):
        self.verifier_patch.stop()
        extra = {**PASSAGE, "chunk_index": 1, "content": "Managers supervise departments and job grades."}
        self.chunks.return_value = [PASSAGE.copy(), extra]
        rows = []
        for passage in (PASSAGE, extra):
            row = Mock(rrf_score=.01, document_id=7)
            row.model_dump.return_value = passage
            rows.append(row)
        self.retrieval.side_effect = [Mock(chunks=rows[:1]), Mock(chunks=rows)]
        def grade(indices, coverage):
            return {"role": "assistant", "content": json.dumps({
                "coverage": coverage, "summary": "The company evidence was assessed.",
                "passages": [{"document_id": 7, "chunk_index": i,
                              "relevance": "relevant" if i else "irrelevant"} for i in indices],
                "missing_aspects": ["Leadership responsibilities"] if coverage == "insufficient" else [],
                "suggested_query": "departments job roles job grades" if coverage == "insufficient" else ""})}
        replies = iter([
            {"role": "assistant", "content": '{"terms":["departments","job roles","job grades"]}'},
            grade([0], "insufficient"), grade([0, 1], "sufficient"),
            {"role": "assistant", "content": "READY"},
            {"role": "assistant", "content": "Managers supervise departments [lesson.md | Chunk #1]."},
            {"role": "assistant", "content": '{"classification":"supported","explanation":"Supported by Chunk 1."}'},
        ])
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={**response(next(replies)), "usage": {"completion_tokens": 25}})
        real_client = httpx.AsyncClient
        with patch.dict(os.environ, {"QUERY_EXPANSION_ENABLED": "true", "RETRIEVAL_GRADER_ENABLED": "true"}), \
             patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                 transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": "Explain leadership"},
                                      headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in result.text.splitlines() if line.strip()]
        self.assertEqual(events[-1]["type"], "result", result.text)
        data = events[-1]["data"]
        self.assertEqual(data["retrieval_grading"]["coverage"], "sufficient")
        self.assertEqual(data["retrieval_grading"]["graded_passages"], 2)
        self.assertEqual(data["verification"]["status"], "pass")
        self.assertEqual([r["max_tokens"] for r in requests], [512, 1536, 1536, 1024, 4096, 1024])
        self.assertEqual(self.retrieval.call_count, 2)
        self.assertEqual(self.retrieval.call_args_list[0].kwargs["top_k"], 5)
        self.assertTrue(self.retrieval.call_args_list[1].args[2].startswith("Explain leadership\n"))
        self.assertNotIn("expansion_terms", self.retrieval.call_args_list[1].kwargs)
        grades = [e["data"] for e in events if e.get("data", {}).get("id", "").startswith("retrieval-grade-")
                  and e["data"]["status"] == "completed"]
        self.assertEqual([json.loads(g["response"])["coverage"] for g in grades], ["insufficient", "sufficient"])

    def test_verification_over_real_transport_returns_structured_report(self):
        self.verifier_patch.stop()
        requests = []
        answer = "Regularization reduces overfitting."
        def handle(request):
            body = json.loads(request.content)
            requests.append(body)
            if len(requests) == 1:
                message = {"role": "assistant", "content": "READY"}
            elif len(requests) == 2:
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
        self.assertEqual(len(requests), 3)
        self.assertEqual([r["max_tokens"] for r in requests], [1024, 4096, 1024])
        self.assertIn("independent Verification Agent", requests[2]["messages"][0]["content"])
        self.assertFalse(requests[2].get("tools"))
        self.assertIn("[lesson.md | Chunk #0]\n" + answer, requests[2]["messages"][1]["content"])

    def test_verifier_provider_error_is_streamed_without_retry_or_losing_answer(self):
        self.verifier_patch.stop()
        requests = []
        answer = "Regularization reduces overfitting."
        def handle(request):
            requests.append(json.loads(request.content))
            if len(requests) <= 2:
                return httpx.Response(200, json=response({"role": "assistant", "content":
                    "READY" if len(requests) == 1 else answer}))
            return httpx.Response(200, json={"error": {"message": "private upstream detail"}})
        real_client = httpx.AsyncClient
        with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(handle), **kwargs)):
            result = self.client.post("/api/projects/3/chat", json={"query": "Explain regularization"},
                                      headers={"Accept": "application/x-ndjson"})
        events = [json.loads(line) for line in result.text.splitlines() if line.strip()]
        self.assertEqual(events[-1]["type"], "result", result.text)
        data = events[-1]["data"]
        self.assertEqual(data["answer"], answer)
        self.assertEqual(data["verification"]["status"], "unavailable")
        self.assertIsNone(data["verification"]["classification"])
        self.assertEqual(data["verification"]["termination_reason"], "provider_error")
        failed = [e["data"] for e in events if e.get("data", {}).get("id") == "verification-1"
                  and e["data"]["status"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual(json.loads(failed[0]["response"]), {"error_code": "provider_error"})
        self.assertEqual(len(requests), 3)
        self.assertNotIn("tools", requests[-1])
        self.assertNotIn("private upstream detail", result.text)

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
                    {"role": "assistant", "content": "READY"},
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
                self.assertIn(reason, requests[3]["messages"][-1]["content"])
                self.assertIn(revised, requests[4]["messages"][1]["content"])
                self.assertEqual(len(requests), 5)
                self.assertEqual([r["max_tokens"] for r in requests], [1024, 4096, 1024, 4096, 1024])
                self.assertFalse(requests[3].get("tools"))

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


class PhaseBudgetTests(OfflineCase):
    def test_oversized_tool_batch_finishes_with_existing_evidence(self):
        for used in (0, 4, 8):
            with self.subTest(used=used):
                ctx = self.context(max_tools=8)
                ctx.tool_calls = used
                action = Mock()
                batch = call("lookup")
                batch["tool_calls"] = [call("lookup", call_id=f"call_{i}")["tool_calls"][0]
                                       for i in range(9 - used)]
                evidence = {"role": "user", "content": "Existing evidence; coverage is incomplete."}

                def model(context, messages, schemas):
                    self.assertEqual(schemas, [])
                    self.assertEqual(context.phase, "answer")
                    self.assertIn(evidence, messages)
                    observations = [m for m in messages if m["role"] == "tool"]
                    self.assertEqual([m["tool_call_id"] for m in observations],
                                     [c["id"] for c in batch["tool_calls"]])
                    self.assertTrue(all(json.loads(m["content"])["error_code"] == "evidence_budget"
                                        for m in observations))
                    self.assertIn("coverage limitations", messages[-1]["content"])
                    return {"role": "assistant", "content": "Limited answer from existing evidence."}

                from app.agents.nodes import execute_tools
                tools = {"lookup": Tool("lookup", "Lookup", Arguments, action)}
                state = execute_tools({"messages": [evidence, batch], "rounds": 1}, ctx=ctx, tools=tools)
                result = build_agent(ctx, tools, model).invoke({**state, "rounds": 1})
                action.assert_not_called()
                self.assertEqual(ctx.tool_calls, used)
                self.assertEqual(result["messages"][-1]["content"], "Limited answer from existing evidence.")

    def test_tool_batch_at_limit_executes_then_answers(self):
        ctx = self.context(max_tools=8)
        ctx.tool_calls = 7
        action = Mock(return_value={"fact": "Evidence"})
        from app.agents.nodes import execute_tools
        tools = {"lookup": Tool("lookup", "Lookup", Arguments, action)}
        state = execute_tools({"messages": [call("lookup")], "rounds": 1}, ctx=ctx, tools=tools)
        action.assert_called_once()
        self.assertEqual(ctx.tool_calls, 8)
        def model(context, messages, schemas):
            self.assertEqual(schemas, [])
            self.assertEqual(context.phase, "answer")
            return {"role": "assistant", "content": "Answer"}
        result = build_agent(ctx, tools, model).invoke({**state, "rounds": 1})
        self.assertEqual(result["messages"][-1]["content"], "Answer")

    def test_exploration_preserves_answer_and_review_capacity(self):
        for config in ({"max_model_calls": 2}, {"max_output_tokens": 5120},
                       {"max_input_units": 100000}):
            with self.subTest(config=config):
                ctx = self.context(**config)
                self.assertFalse(ctx.can_start("decision", []))
                for phase in ("answer", "verification"):
                    with ctx.stage(phase):
                        ctx.charge([], ctx.phase_limits())
                self.assertEqual(ctx.model_calls, 2)

    def test_low_budget_finishes_graph_without_another_tool_decision(self):
        ctx = self.context(max_model_calls=2)
        def model(context, messages, schemas):
            self.assertEqual(context.phase, "answer")
            self.assertEqual(schemas, [])
            context.charge(messages, context.phase_limits(), schemas)
            return {"role": "assistant", "content": "Answer from existing evidence."}
        action = Mock()
        result = build_agent(ctx, {"lookup": Tool("lookup", "Lookup", Arguments, action)}, model).invoke(
            {"messages": [], "rounds": 0})
        self.assertEqual(result["rounds"], 1)
        action.assert_not_called()

    def test_time_reserved_and_phase_restored_after_failure(self):
        ctx = self.context()
        ctx.check = Mock(return_value=80)
        self.assertFalse(ctx.can_start("decision", []))
        with ctx.stage("answer"):
            admitted = ctx.charge([], ctx.phase_limits())
        self.assertEqual(admitted.timeout_seconds, 50)
        self.assertIsNone(ctx.phase)
        with self.assertRaises(ValueError):
            with ctx.stage("tool"):
                raise ValueError("failed")
        self.assertIsNone(ctx.phase)

    def test_nested_model_budget_exhaustion_still_allows_answer_and_review(self):
        ctx = self.context(max_model_calls=3)
        def tool(_):
            ctx.sources[(7, 0)] = ctx.source(PASSAGE)
            ctx.charge([], ctx.phase_limits())
            self.fail("Nested call should not consume reserved capacity")
        def model(context, messages, schemas):
            context.charge(messages, context.phase_limits(), schemas)
            if schemas:
                return call("generate")
            self.assertEqual(context.phase, "answer")
            self.assertEqual(json.loads(messages[-2]["content"])["error_code"], "evidence_budget")
            return {"role": "assistant", "content": "Existing evidence only."}
        result = build_agent(ctx, {"generate": Tool("generate", "Generate", Arguments, tool)}, model).invoke(
            {"messages": [], "rounds": 0})
        self.assertEqual(result["messages"][-1]["content"], "Existing evidence only.")
        self.assertFalse(ctx.sources)
        with ctx.stage("verification"):
            ctx.charge([], ctx.phase_limits())
        self.assertEqual(ctx.model_calls, 3)

    def test_usage_refunds_only_valid_reported_output(self):
        for provider, payload, expected in (
            ("online", {"usage": {"completion_tokens": 23}}, 23),
            ("ollama", {"eval_count": 17}, 17),
            ("online", {"usage": {"completion_tokens": 5000}}, 5000),
            ("online", {}, 4096),
            ("online", {"usage": {"completion_tokens": 0}}, 4096),
            ("online", {"usage": {"completion_tokens": -1}}, 4096),
            ("online", {"usage": {"completion_tokens": True}}, 4096),
            ("online", {"usage": {"completion_tokens": "23"}}, 4096),
        ):
            with self.subTest(provider=provider, payload=payload):
                ctx = self.context()
                limits = ctx.charge([], ctx.config.limits)
                ctx.settle(limits, payload, provider)
                self.assertEqual(ctx.output_reserved, expected)
                self.assertEqual(ctx.settled_calls, int(expected != 4096))

    def test_environment_stage_overrides_and_validation(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(AgentConfig.load(), AgentConfig())
            with patch.dict(os.environ, {"AGENT_DECISION_OUTPUT_TOKENS": "512",
                                         "AGENT_VERIFICATION_TIMEOUT_SECONDS": "20"}):
                config = AgentConfig.load()
                self.assertEqual(config.decision_output_tokens, 512)
                self.assertEqual(config.verification_timeout, 20)
            for values in ({"AGENT_DECISION_OUTPUT_TOKENS": "0"},
                           {"AGENT_CONTEXT_UNITS": "4096"},
                           {"AGENT_MAX_MODEL_CALLS": "invalid"}):
                with self.subTest(values=values), patch.dict(os.environ, values):
                    with self.assertRaises(RuntimeError):
                        AgentConfig.load()


class AdmissionTransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_transport_settles_usage_and_restores_context(self):
        ctx = AgentContext(3, 2, "basic", SETTINGS, AgentConfig())
        requests = []
        def handle(request):
            requests.append(json.loads(request.content))
            return httpx.Response(200, json={
                **response({"role": "assistant", "content": "READY"}),
                "usage": {"completion_tokens": 7}})
        def operation():
            admission = transport.CURRENT_MODEL_ADMISSION.set(ctx.charge)
            settlement = transport.CURRENT_MODEL_SETTLEMENT.set(ctx.settle)
            try:
                with ctx.stage("decision"):
                    return transport.CURRENT_TRANSPORT.get().call([], SETTINGS, ctx.phase_limits(), tools=[])
            finally:
                transport.CURRENT_MODEL_ADMISSION.reset(admission)
                transport.CURRENT_MODEL_SETTLEMENT.reset(settlement)
        real_client = httpx.AsyncClient
        async def disconnected():
            return False
        with patch.object(transport.httpx, "AsyncClient", side_effect=lambda **kwargs: real_client(
                transport=httpx.MockTransport(handle), **kwargs)):
            await transport.execute_cancellable(operation, disconnected, timeout=3)
        self.assertEqual(requests[0]["max_tokens"], 1024)
        self.assertEqual(ctx.output_reserved, 7)
        self.assertEqual(ctx.output_actual, 7)
        self.assertEqual(ctx.settled_calls, 1)
        self.assertIsNone(transport.CURRENT_MODEL_SETTLEMENT.get())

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
