"""Offline budget, evidence recovery and public accounting regression tests."""
import json
import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from app.agents.config import AgentConfig
from app.agents.context import AgentContext, AgentBudgetExceeded
from app.agents.tools.base import Tool
from app.agents.tools.documents import Search
from app.agents.verification import verify_answer
from app.schemas.chat import AgentExecutionSummary, ChatSourceItem
from app.services.llm.cancellable_chat_service import ModelServiceError


def reply(value):
    return {"role": "assistant", "content": json.dumps(value)}


def insufficient(focus="A's limitations"):
    return reply({"classification": "insufficient", "reason": "Evidence about A's limitations is missing.",
                  "suggested_query": focus})


class RuntimeBudgetTests(unittest.TestCase):
    def context(self, **config):
        ctx = AgentContext(1, 1, "basic", {"chat_api_key": "private-key"}, AgentConfig(**config))
        ctx.check = Mock(return_value=80)
        return ctx

    def test_disabled_verification_releases_time_and_call_reservations(self):
        ctx = self.context(verification_enabled=False, max_model_calls=2)
        self.assertTrue(ctx.can_start("decision", []))
        with ctx.stage("decision"):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 20)
        with ctx.stage("answer"):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 60)
        self.assertEqual(ctx.model_calls, 2)
        self.assertEqual(ctx.reserves("answer"), (0, 0, 0, 0))

    def test_enabled_verification_still_reserves_review_and_answer(self):
        ctx = self.context(max_model_calls=2)
        self.assertFalse(ctx.can_start("decision", []))
        with ctx.stage("answer"):
            self.assertEqual(ctx.charge([], ctx.phase_limits()).timeout_seconds, 50)
        with ctx.stage("verification"):
            ctx.charge([], ctx.phase_limits())
        self.assertEqual(ctx.model_calls, 2)

    def test_disabled_review_releases_output_and_input_reservations(self):
        ctx = self.context(verification_enabled=False, max_output_tokens=4096, max_input_units=8192)
        self.assertTrue(ctx.can_start("answer", []))
        with ctx.stage("answer"):
            ctx.charge([], ctx.phase_limits())
        self.assertFalse(ctx.can_start("answer", []))
        ctx = self.context(verification_enabled=True, max_output_tokens=4096, max_input_units=8192)
        self.assertFalse(ctx.can_start("answer", []))

    def test_nested_stage_time_is_exclusive_and_restored_on_failure(self):
        ctx = self.context()
        with patch("app.agents.context.time.monotonic", side_effect=[0, 1, 3, 6]):
            with self.assertRaises(ValueError):
                with ctx.stage("tool"):
                    with ctx.stage("verification"):
                        raise ValueError("failure")
        self.assertEqual(ctx.phase_seconds, {"verification": 2, "tool": 4})
        self.assertIsNone(ctx.phase)
        self.assertFalse(ctx._stage_stack)

    def test_summary_matches_admitted_calls_and_contains_no_credentials(self):
        ctx = self.context(verification_enabled=False)
        with ctx.stage("answer"):
            limits = ctx.charge([], ctx.phase_limits())
        ctx.settle(limits, {"usage": {"completion_tokens": 20}}, "online")
        summary = AgentExecutionSummary.model_validate(ctx.execution_summary())
        self.assertEqual(summary.phase_model_calls, {"answer": 1})
        self.assertEqual(summary.output_accounted, 20)
        self.assertEqual(summary.remaining.model_calls, ctx.config.max_model_calls - 1)
        self.assertNotIn("private-key", summary.model_dump_json())
        self.assertEqual(sum(summary.phase_model_calls.values()), summary.model_calls)


class VerificationRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.ctx = AgentContext(1, 1, "basic", {}, AgentConfig())
        self.ctx.authorize = Mock()
        self.ctx.check = Mock(return_value=100)
        self.ctx.validate_sources = Mock()
        self.old = ChatSourceItem(document_id=7, filename="a.txt", chunk_index=0, content="A is a method.")
        self.new = ChatSourceItem(document_id=7, filename="a.txt", chunk_index=1, content="A is limited to small inputs.")
        self.ctx.sources[(7, 0)] = self.old
        self.result = {"messages": [
            {"role": "system", "content": "Original expert"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "initial", "function": {
                "name": "search_knowledge", "arguments": json.dumps({"query": "Explain A", "document_ids": [7]})}}]},
            {"role": "tool", "tool_call_id": "initial", "name": "search_knowledge",
             "content": json.dumps({"sources": [self.old.model_dump()]})},
            {"role": "assistant", "content": "Original answer."}], "rounds": 1}
        self.search = Mock(side_effect=self.new_evidence)
        self.generate = Mock(side_effect=AssertionError("Generation must never be replayed"))
        self.tools = {"search_knowledge": Tool("search_knowledge", "Search", Search, self.search),
                      "generate_practice": Tool("generate_practice", "Generate", Search, self.generate)}

    def new_evidence(self, args):
        self.ctx.sources[(7, 1)] = self.new
        return {"sources": [self.new.model_dump()]}

    def run_review(self, responses):
        model = Mock(side_effect=responses)
        answer, report = verify_answer(self.ctx, self.tools, "Explain A", self.result, model)
        self.generate.assert_not_called()
        return answer, report, model

    def revised(self):
        return reply({"answer": "A is limited to small inputs.", "changes": ["Added sourced limitations."]})

    def supported(self):
        return reply({"classification": "supported", "reason": "The new passage supports the limitation.",
                      "feedback_resolved": True})

    def test_recovery_keeps_scope_revises_and_rechecks_without_generation_tools(self):
        self.ctx.retrieval_grade = {"coverage": "insufficient"}
        answer, report, model = self.run_review([insufficient(), self.revised(), self.supported()])
        self.assertEqual(answer, "A is limited to small inputs.")
        self.assertEqual(report.status, "pass")
        self.assertEqual(report.revision_count, 1)
        self.assertEqual(len(report.actions), 1)
        self.assertEqual(report.actions[0].outcome, "new_evidence")
        self.assertEqual(self.search.call_args.args[0].document_ids, [7])
        self.assertTrue(self.search.call_args.args[0].query.startswith("Explain A\n"))
        self.assertIn(self.new.content, json.dumps(model.call_args_list[1].args[1]))
        self.assertEqual(model.call_args_list[1].args[2], [])
        self.assertEqual(model.call_count, 3)
        self.assertIsNone(self.ctx.retrieval_grade)
        self.assertTrue(self.ctx.execution_summary(report)["verification_retrieval_attempted"])

    def test_no_new_evidence_preserves_original_answer_without_revision(self):
        self.search.side_effect = lambda _: {"sources": [self.old.model_dump()]}
        answer, report, model = self.run_review([insufficient()])
        self.assertEqual(answer, "Original answer.")
        self.assertEqual(report.termination_reason, "insufficient_evidence")
        self.assertEqual(report.actions[0].outcome, "no_new_evidence")
        self.assertEqual(model.call_count, 1)

    def test_recovery_is_at_most_once_even_if_second_review_finds_another_gap(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        _, report, model = self.run_review([insufficient(), self.revised(), insufficient("A's runtime")])
        self.search.assert_called_once()
        self.assertEqual(report.termination_reason, "insufficient_evidence")
        self.assertEqual(model.call_count, 3)

    def test_repeated_query_and_missing_focus_do_not_retrieve(self):
        for focus in ("", "  explain   a  "):
            with self.subTest(focus=focus):
                _, report, model = self.run_review([insufficient(focus)])
                self.search.assert_not_called()
                self.assertFalse(report.actions)
                self.assertEqual(model.call_count, 1)

    def test_no_recovery_when_feature_disabled_revision_disabled_or_tool_budget_exhausted(self):
        for config in ({"verification_retrieval_recovery_enabled": False}, {"verification_revisions": 0},
                       {"verification_tools": 0}, {"max_tools": 0}):
            with self.subTest(config=config):
                self.ctx.config = replace(AgentConfig(), **config)
                self.run_review([insufficient()])
                self.search.assert_not_called()

    def test_no_recovery_when_revision_and_recheck_cannot_fit(self):
        self.ctx.check.return_value = 30
        answer, report, model = self.run_review([insufficient()])
        self.search.assert_not_called()
        self.assertEqual(answer, "Original answer.")
        self.assertEqual(report.termination_reason, "revision_budget")
        self.assertEqual(model.call_count, 1)

    def test_provider_failure_preserves_answer_but_cancellation_and_access_propagate(self):
        self.search.side_effect = ModelServiceError("private provider detail")
        answer, report, _ = self.run_review([insufficient()])
        self.assertEqual(answer, "Original answer.")
        self.assertEqual(report.actions[0].outcome, "unavailable")
        self.assertNotIn("private provider detail", report.model_dump_json())
        for message in ("Agent request cancelled.", "Document changed."):
            self.ctx.verification_retrieval_attempted = False
            self.search.side_effect = RuntimeError(message)
            with self.assertRaisesRegex(RuntimeError, message):
                self.run_review([insufficient()])

    def test_failed_recheck_does_not_attach_old_verdict_to_revised_answer(self):
        answer, report, _ = self.run_review([insufficient(), self.revised(), ModelServiceError("timeout")])
        self.assertEqual(answer, "A is limited to small inputs.")
        self.assertEqual(report.status, "unavailable")
        self.assertIsNone(report.classification)
        self.assertEqual(len(report.actions), 1)

    def test_partial_tool_mutations_are_rolled_back_on_recoverable_failure(self):
        def fail(_):
            self.ctx.sources[(7, 1)] = self.new
            self.ctx.versions[7] = "partial"
            raise ModelServiceError("timeout")
        self.search.side_effect = fail
        self.run_review([insufficient()])
        self.assertEqual(self.ctx.sources, {(7, 0): self.old})
        self.assertEqual(self.ctx.versions, {})

    def test_grader_focus_is_not_repeated_by_verification_recovery(self):
        args = {"query": "Explain A\nAdditional retrieval focus: A's limitations", "document_ids": [7]}
        self.result["messages"][1]["tool_calls"][0]["function"]["arguments"] = json.dumps(args)
        self.run_review([insufficient()])
        self.search.assert_not_called()


if __name__ == "__main__":
    unittest.main()
