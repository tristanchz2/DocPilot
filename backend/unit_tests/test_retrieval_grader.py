"""Retrieval relevance, coverage, budgets and bounded feedback routing."""
import json
import os
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from app.agents.config import AgentConfig
from app.agents.context import AgentContext, AgentBudgetExceeded
from app.agents.graph import build_agent
from app.agents.tools import Search, Tool
from app.schemas.chat import ChatSourceItem
from app.services.llm.cancellable_chat_service import ModelServiceError
from app.services.rag.retrieval_grader_service import grade_retrieval


def verdict(indices=(0,), coverage="sufficient", relevance="relevant", suggested_query=""):
    return {"role": "assistant", "content": json.dumps({
        "coverage": coverage, "summary": "Evidence assessment.",
        "passages": [{"document_id": 7, "chunk_index": i, "relevance": relevance} for i in indices],
        "missing_aspects": [] if coverage == "sufficient" else ["Job grade responsibilities"],
        "suggested_query": suggested_query})}


class GraderTests(unittest.TestCase):
    def context(self, **config):
        ctx = AgentContext(3, 2, "basic", {}, replace(AgentConfig(), **config))
        ctx.question = "Explain leadership responsibilities in this company"
        ctx.authorize = Mock()
        ctx.validate_sources = Mock()
        ctx.check = Mock(return_value=180)
        self.add_source(ctx, 0)
        return ctx

    def add_source(self, ctx, index, content="Managers lead departments."):
        ctx.sources[(7, index)] = ChatSourceItem(document_id=7, chunk_index=index,
                                                filename="company.md", content=content, score=None)

    def test_passage_grades_are_cached_for_unchanged_evidence(self):
        ctx = self.context()
        model = Mock(return_value=verdict())
        report = grade_retrieval(ctx, model)
        self.assertEqual(report["coverage"], "sufficient")
        self.assertEqual(report["graded_passages"], 1)
        ctx.sources[(7, 0)].score = .99  # Ranking changes are not new evidence.
        self.assertEqual(grade_retrieval(ctx, model), report)
        model.assert_called_once()
        prompt = json.loads(model.call_args.args[1][1]["content"])
        self.assertEqual(prompt["question"], ctx.question)
        self.assertEqual(prompt["passages"][0]["content"], "Managers lead departments.")
        self.assertEqual(model.call_args.args[2], [])

    def test_at_most_two_calls_and_new_evidence_is_not_given_a_stale_grade(self):
        ctx = self.context()
        model = Mock(side_effect=[verdict(), verdict((0, 1))])
        grade_retrieval(ctx, model)
        self.add_source(ctx, 1)
        self.assertEqual(grade_retrieval(ctx, model)["coverage"], "sufficient")
        self.add_source(ctx, 2)
        report = grade_retrieval(ctx, model)
        self.assertEqual(report["coverage"], "unavailable")
        self.assertEqual(report["reason"], "call_limit")
        self.assertEqual(report["total_passages"], 3)
        self.assertEqual(model.call_count, 2)

    def test_empty_evidence_is_insufficient_without_a_model_call(self):
        ctx = self.context()
        ctx.sources.clear()
        model = Mock()
        report = grade_retrieval(ctx, model)
        self.assertEqual(report["coverage"], "insufficient")
        self.assertEqual(report["graded_passages"], 0)
        model.assert_not_called()

    def test_disabled_and_budget_exhaustion(self):
        model = Mock()
        self.assertIsNone(grade_retrieval(self.context(retrieval_grader_enabled=False), model))
        ctx = self.context(max_model_calls=2)
        report = grade_retrieval(ctx, model)
        self.assertEqual(report["coverage"], "unavailable")
        self.assertEqual(report["reason"], "budget")
        model.assert_not_called()
        for phase in ("answer", "verification"):
            with ctx.stage(phase):
                ctx.charge([], ctx.phase_limits())
        self.assertEqual(ctx.model_calls, 2)

    def test_grading_uses_its_own_limits_and_settles_usage(self):
        ctx = self.context()
        def model(context, messages, tools):
            self.assertEqual(context.phase, "grading")
            limits = context.charge(messages, context.phase_limits(), tools)
            self.assertEqual((limits.max_output_tokens, limits.timeout_seconds), (1536, 15))
            context.settle(limits, {"usage": {"completion_tokens": 40}}, "online")
            return verdict()
        grade_retrieval(ctx, model)
        self.assertEqual(ctx.output_reserved, 40)
        self.assertEqual(ctx.model_calls, 1)
        self.assertIsNone(ctx.phase)

    def test_invalid_ids_missing_ids_duplicates_and_contradictory_coverage_are_rejected(self):
        invalid = [verdict((99,)), verdict(()), verdict((0, 0)), verdict(relevance="irrelevant"),
                   {"role": "assistant", "content": "not JSON"},
                   {"role": "assistant", "content": "", "tool_calls": [{}]}]
        data = json.loads(verdict()["content"])
        for changes in ({"summary": "非英文"}, {"suggested_query": "查找职位"},
                        {"missing_aspects": ["Still missing"]},
                        {"coverage": "partial", "missing_aspects": []}):
            invalid.append({"role": "assistant", "content": json.dumps({**data, **changes})})
        for reply in invalid:
            with self.subTest(reply=reply):
                ctx = self.context()
                model = Mock(return_value=reply)
                report = grade_retrieval(ctx, model)
                self.assertEqual(report["coverage"], "unavailable")
                self.assertEqual(report["passages"], [])
                self.assertEqual(report["suggested_query"], "")
                grade_retrieval(ctx, model)
                model.assert_called_once()
                self.assertEqual(len(ctx.sources), 1)

    def test_timeout_does_not_retry_or_discard_evidence_but_cancellation_propagates(self):
        for error in (ModelServiceError("private provider error"), AgentBudgetExceeded("budget")):
            ctx = self.context()
            model = Mock(side_effect=error)
            report = grade_retrieval(ctx, model)
            self.assertEqual(report["coverage"], "unavailable")
            self.assertNotIn("private", json.dumps(report))
            self.assertEqual(len(ctx.sources), 1)
        ctx = self.context()
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            grade_retrieval(ctx, Mock(side_effect=RuntimeError("cancelled")))
        self.assertIsNone(ctx.phase)
        ctx = self.context()
        ctx.validate_sources.side_effect = [None, RuntimeError("Access revoked")]
        with self.assertRaisesRegex(RuntimeError, "revoked"):
            grade_retrieval(ctx, Mock(return_value=verdict()))

    def test_only_whole_passages_are_graded_and_omissions_prevent_sufficient_label(self):
        ctx = self.context()
        self.add_source(ctx, 0, "a" * 15000)
        self.add_source(ctx, 1, "b" * 15000)
        model = Mock(return_value=verdict())
        report = grade_retrieval(ctx, model)
        self.assertEqual(report["coverage"], "partial")
        self.assertEqual(report["reason"], "partial_assessment")
        prompt = json.loads(model.call_args.args[1][1]["content"])
        self.assertEqual(prompt["passages"][0]["content"], "a" * 15000)
        self.assertEqual(prompt["omitted_passages"], 1)
        self.assertEqual(len(ctx.sources), 2)

    def test_grader_routes_one_followup_with_original_question_and_document_scope(self):
        ctx = self.context()
        ctx.tool_calls = 1
        grader = Mock(side_effect=[verdict(coverage="partial", suggested_query="job grade responsibilities"),
                                   verdict((0, 1), coverage="partial", suggested_query="another search")])
        def search(args):
            self.assertEqual(args.document_ids, [7])
            self.assertTrue(args.query.startswith(ctx.question + "\n"))
            self.assertEqual(args.top_k, 5)
            self.add_source(ctx, 1, "Job grade responsibilities remain unspecified.")
            return {"sources": [ctx.sources[(7, 1)].model_dump()]}
        action = Mock(side_effect=search)
        answer = Mock(return_value={"role": "assistant", "content": "There is still missing evidence."})
        initial_call = {"role": "assistant", "content": "", "tool_calls": [{"id": "initial", "type": "function",
            "function": {"name": "search_knowledge", "arguments": json.dumps({"query": ctx.question, "document_ids": [7]})}}]}
        observation = {"role": "tool", "name": "search_knowledge", "tool_call_id": "initial",
                       "content": json.dumps({"sources": [ctx.sources[(7, 0)].model_dump()]})}
        with patch("app.agents.nodes.grade_retrieval", side_effect=lambda context: grade_retrieval(context, grader)):
            result = build_agent(ctx, {"search_knowledge": Tool("search_knowledge", "Search", Search, action)}, answer).invoke(
                {"messages": [{"role": "user", "content": ctx.question}, initial_call, observation], "rounds": 0})
        self.assertEqual(result["messages"][-1]["content"], "There is still missing evidence.")
        self.assertTrue(ctx.retrieval_retry_used)
        action.assert_called_once()
        answer.assert_called_once()
        self.assertEqual(grader.call_count, 2)
        self.assertIn("missing_aspects", answer.call_args.args[1][-1]["content"])

    def test_config_validation(self):
        for key, value in (("RETRIEVAL_GRADER_ENABLED", "maybe"), ("RETRIEVAL_GRADER_OUTPUT_TOKENS", "0"),
                           ("RETRIEVAL_GRADER_TIMEOUT_SECONDS", "31")):
            with self.subTest(key=key), patch.dict(os.environ, {key: value}):
                with self.assertRaises(RuntimeError):
                    AgentConfig.load()
