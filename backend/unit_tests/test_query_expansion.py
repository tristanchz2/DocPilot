"""Offline expansion behavior, admission and single-query retrieval contracts."""
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from app.agents.config import AgentConfig
from app.agents.context import AgentContext, AgentBudgetExceeded
from app.agents.model import AgentResponseTruncated
from app.database import sparse_query
from app.services.agent_progress import CURRENT_PROGRESS
from app.services.llm.cancellable_chat_service import ModelServiceError
from app.services.rag.query_expansion_service import expand_query, parse_terms, search_text
from app.services.rag.retrieval_service import retrieve_project_chunks


def reply(terms):
    return {"role": "assistant", "content": json.dumps({"terms": terms})}


class ExpansionTests(unittest.TestCase):
    def setUp(self):
        self.concepts = patch("app.database.list_expansion_concepts", return_value=[])
        self.lookup = self.concepts.start()
        self.addCleanup(self.concepts.stop)
        self.embedding = patch("app.services.rag.query_expansion_service.generate_query_embedding", return_value=None)
        self.embed = self.embedding.start()
        self.addCleanup(self.embedding.stop)

    def context(self, **config):
        ctx = AgentContext(3, 2, "basic", {}, replace(AgentConfig(), **config))
        ctx.authorize = Mock()
        ctx.check = Mock(return_value=180)
        return ctx

    def test_one_attempt_per_request_and_deduplication(self):
        ctx = self.context()
        model = Mock(return_value=reply(["ORM", "object relational mapping", " Object  relational mapping "]))
        terms = expand_query(ctx, "What is ORM?", model)
        self.assertEqual(terms, ("object relational mapping",))
        self.assertEqual(expand_query(ctx, "What is ORM?", model), terms)
        self.assertEqual(expand_query(ctx, "another question", model), ())
        model.assert_called_once()
        self.assertEqual(model.call_args.args[2], [])
        self.assertIsNone(ctx.phase)

    def test_disabled_and_budget_shortage_do_not_call_model(self):
        for config in ({"query_expansion_enabled": False}, {"max_model_calls": 2},
                       {"max_output_tokens": 5120}):
            with self.subTest(config=config):
                ctx = self.context(**config)
                model = Mock()
                self.assertEqual(expand_query(ctx, "ORM", model), ())
                model.assert_not_called()
                self.assertEqual(ctx.model_calls, 0)
        ctx = self.context()
        ctx.check.return_value = 90
        model = Mock()
        self.assertEqual(expand_query(ctx, "ORM", model), ())
        model.assert_not_called()

    def test_expansion_is_charged_and_preserves_answer_review(self):
        ctx = self.context(max_model_calls=3)
        def model(context, messages, tools):
            self.assertEqual(context.phase, "expansion")
            limits = context.charge(messages, context.phase_limits(), tools)
            self.assertEqual(limits.max_output_tokens, 512)
            self.assertEqual(limits.timeout_seconds, 10)
            context.settle(limits, {"usage": {"completion_tokens": 20}}, "online")
            return reply(["object relational mapping"])
        expand_query(ctx, "ORM", model)
        self.assertEqual(ctx.model_calls, 1)
        self.assertEqual(ctx.output_reserved, 20)
        self.assertFalse(ctx.can_start("decision", []))
        for phase in ("answer", "verification"):
            with ctx.stage(phase):
                ctx.charge([], ctx.phase_limits())
        self.assertEqual(ctx.model_calls, 3)

    def test_invalid_and_failed_expansion_never_retries_or_leaks_payload(self):
        invalid = [ModelServiceError("private provider error"), AgentBudgetExceeded("budget"),
                   AgentResponseTruncated("length"), reply(["x"] * 6), reply([123]),
                   reply(["x" * 81]), reply(["two\nlines"]), reply([" "]),
                   {"role": "assistant", "content": "not JSON"},
                   {"role": "assistant", "content": '{"terms":[],"answer":"invented"}'},
                   {"role": "assistant", "content": "", "tool_calls": [{"name": "search"}]}]
        for result in invalid:
            with self.subTest(result=result):
                ctx = self.context()
                model = Mock(side_effect=[result])
                events = []
                token = CURRENT_PROGRESS.set(events.append)
                try:
                    self.assertEqual(expand_query(ctx, "ORM", model), ())
                    self.assertEqual(expand_query(ctx, "ORM", model), ())
                finally:
                    CURRENT_PROGRESS.reset(token)
                model.assert_called_once()
                self.assertEqual(json.loads(events[-1]["response"])["outcome"], "fallback")
                self.assertNotIn("private", json.dumps(events))
                self.assertIsNone(ctx.phase)

    def test_cancellation_and_access_errors_propagate(self):
        for error in (RuntimeError("Agent request cancelled."), RuntimeError("Access revoked")):
            ctx = self.context()
            with self.assertRaises(RuntimeError):
                expand_query(ctx, "ORM", Mock(side_effect=error))
            self.assertIsNone(ctx.phase)
        ctx = self.context()
        ctx.authorize.side_effect = [None, RuntimeError("Access revoked")]
        with self.assertRaisesRegex(RuntimeError, "revoked"):
            expand_query(ctx, "ORM", Mock(return_value=reply(["object relational mapping"])))
        self.assertEqual(ctx.expansion_terms, ())

    def test_empty_terms_and_english_only_output(self):
        ctx = self.context()
        self.assertEqual(expand_query(ctx, "ORM", Mock(return_value=reply([]))), ())
        with self.assertRaises(ValueError):
            parse_terms('{"terms":["对象关系映射"]}', "ORM")
        self.assertEqual(parse_terms('{"terms":["object relational mapping"]}', "对象关系映射"),
                         ("object relational mapping",))
        query = 'FR1 must not store passwords; only "security.md", before 2025.'
        self.assertTrue(search_text(query, ("credential storage",)).startswith(query + "\n"))
        self.assertEqual(search_text(query, ()), query)

    def test_company_concept_is_supplied_for_related_term_inference(self):
        self.lookup.return_value = [{"name": "Company", "description": "An organizational structure",
                                     "document_id": 7, "filename": "company.md"}]
        model = Mock(return_value=reply(["departments", "job roles", "job grades"]))
        ctx = self.context()
        self.assertEqual(expand_query(ctx, "leadership", model), ("departments", "job roles", "job grades"))
        self.lookup.assert_called_once_with(3, 2, query="leadership", query_vector=None)
        prompt = json.loads(model.call_args.args[1][1]["content"])
        self.assertEqual(prompt["document_concepts"][0]["name"], "Company")
        self.assertEqual(prompt["question"], "leadership")
        self.assertIn("search hypotheses", model.call_args.args[1][0]["content"])

    def test_concept_context_is_bounded(self):
        self.lookup.return_value = [{"name": "Company", "description": "x" * 160,
                                     "document_id": index, "filename": "a.md"} for index in range(20)]
        model = Mock(return_value=reply([]))
        expand_query(self.context(), "leadership", model)
        concepts = json.loads(model.call_args.args[1][1]["content"])["document_concepts"]
        self.assertLess(len(concepts), 20)
        self.assertLessEqual(len(json.dumps(concepts, ensure_ascii=False).encode()), 4000)

    def test_config_overrides_and_validation(self):
        with patch.dict(os.environ, {"QUERY_EXPANSION_ENABLED": "false",
                                    "QUERY_EXPANSION_OUTPUT_TOKENS": "256",
                                    "QUERY_EXPANSION_TIMEOUT_SECONDS": "5"}):
            config = AgentConfig.load()
            self.assertFalse(config.query_expansion_enabled)
            self.assertEqual(config.expansion_output_tokens, 256)
            self.assertEqual(config.expansion_timeout, 5)
        for key, value in (("QUERY_EXPANSION_ENABLED", "maybe"),
                           ("QUERY_EXPANSION_OUTPUT_TOKENS", "0"),
                           ("QUERY_EXPANSION_TIMEOUT_SECONDS", "31")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                with self.assertRaises(RuntimeError):
                    AgentConfig.load()


class ExpandedRetrievalTests(unittest.TestCase):
    def test_long_sparse_query_leaves_room_for_expansion(self):
        question = " ".join(f"original{i}" for i in range(30))
        terms = sparse_query(question, ("object relational mapping", "original0")).split(" | ")
        self.assertEqual(len(terms), 24)
        self.assertEqual(terms[:21], [f"original{i}" for i in range(21)])
        self.assertEqual(terms[-3:], ["object", "relational", "mapping"])
        self.assertEqual(sparse_query(question), " | ".join(f"original{i}" for i in range(24)))

    def test_chinese_question_can_use_english_synonyms(self):
        self.assertEqual(sparse_query("什么是对象关系映射？"), "")
        self.assertEqual(sparse_query("什么是对象关系映射？", ("object relational mapping",)),
                         "object | relational | mapping")

    def test_one_hybrid_search_and_embedding_with_scope_preserved(self):
        terms = ("object relational mapping",)
        with patch("app.services.rag.retrieval_service.get_user_settings", return_value={}), \
             patch("app.services.rag.retrieval_service.generate_query_embedding", return_value=[.1, .2]) as embed, \
             patch("app.services.rag.retrieval_service.hybrid_search_chunks", return_value=[]) as search:
            result = retrieve_project_chunks(3, 2, "ORM", document_ids=[7], expansion_terms=terms)
        embed.assert_called_once_with(search_text("ORM", terms), {})
        search.assert_called_once()
        self.assertEqual(search.call_args.kwargs["query_text"], "ORM")
        self.assertEqual(search.call_args.kwargs["expansion_terms"], terms)
        self.assertEqual(search.call_args.kwargs["document_ids"], [7])
        self.assertEqual(search.call_args.kwargs["limit"], 20)
        self.assertEqual(result.query, "ORM")

    def test_sparse_mode_does_not_request_embeddings(self):
        with patch("app.services.rag.retrieval_service.get_user_settings", return_value={}), \
             patch("app.services.rag.retrieval_service.generate_query_embedding") as embed, \
             patch("app.services.rag.retrieval_service.hybrid_search_chunks", return_value=[]) as search:
            retrieve_project_chunks(3, 2, "ORM", mode="sparse", expansion_terms=("object relational mapping",))
        embed.assert_not_called()
        search.assert_called_once()
