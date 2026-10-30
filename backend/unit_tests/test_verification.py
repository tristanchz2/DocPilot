"""Offline single-call classification tests."""
import json
import unittest
from unittest.mock import Mock, patch
from dataclasses import replace
from pydantic import ValidationError
from app.agents.config import AgentConfig
from app.agents.context import AgentContext, AgentBudgetExceeded
from app.agents.model import AgentResponseError, AgentResponseTruncated
from app.services.agent_progress import CURRENT_PROGRESS
from app.services.llm.cancellable_chat_service import ModelServiceError
from app.agents.verification import verify_answer
from app.schemas.chat import ChatRequest, ChatSourceItem
from app.schemas.retrieval import RetrievalQueryRequest


def reply(value):
    return {"role": "assistant", "content": json.dumps(value)}


def verdict(classification="supported", explanation="The sources support the answer."):
    return reply({"classification": classification, "explanation": explanation, "feedback_resolved": classification == "supported"})


def revision(answer):
    return reply({"answer": answer, "changes": ["Replaced the unsupported guarantee with the sourced statement."]})


class VerificationTests(unittest.TestCase):
    def test_failures_keep_answer_and_emit_specific_safe_progress_without_retry(self):
        cases = [
            (AgentResponseTruncated("private detail"), "response_truncated"),
            (AgentResponseError("private detail", code="empty_response"), "empty_response"),
            (AgentResponseError("private detail"), "invalid_response_structure"),
            (ModelServiceError("private detail", code="provider_timeout"), "provider_timeout"),
            (ModelServiceError("private detail", code="provider_http_error", status_code=429), "provider_http_error"),
            (AgentBudgetExceeded("private detail"), "model_budget"),
            (verdict("maybe"), "invalid_model_response"),
        ]
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for failure, code in cases:
            events = []
            token = CURRENT_PROGRESS.set(events.append)
            try:
                with self.subTest(code=code):
                    answer, report, model = self.run_verification([failure])
                    self.assertEqual(answer, "A improves accuracy.")
                    self.assertEqual(report.termination_reason, code)
                    self.assertEqual(report.status, "unavailable")
                    self.assertIsNone(report.classification)
                    self.assertIn("has not been verified", report.summary)
                    self.assertNotIn("private detail", report.model_dump_json())
                    self.assertEqual(model.call_count, 1)
                    self.assertEqual(events[-1]["status"], "failed")
                    self.assertEqual(json.loads(events[-1]["response"]), {"error_code": code})
            finally:
                CURRENT_PROGRESS.reset(token)

    def setUp(self):
        self.ctx = AgentContext(1, 1, "basic", {}, AgentConfig(verification_revisions=0))
        self.ctx.authorize = Mock()
        self.ctx.check = Mock(return_value=100)
        self.ctx.sources[(1, 0)] = ChatSourceItem(document_id=1, filename="a.md", chunk_index=0,
                                                content="A improves accuracy.", score=None)
        self.result = {"messages": [{"role": "system", "content": "Original expert"},
                                    {"role": "assistant", "content": "A improves accuracy."}], "rounds": 1}

    def run_verification(self, responses):
        model = Mock(side_effect=responses)
        answer, report = verify_answer(self.ctx, {}, "Compare A", self.result, model)
        return answer, report, model

    def test_supported_uses_one_call_with_sources_and_no_tools(self):
        answer, report, model = self.run_verification([verdict()])
        self.assertEqual(answer, "A improves accuracy.")
        self.assertEqual(report.status, "pass")
        self.assertEqual(report.claims[0].classification, "supported")
        self.assertEqual(model.call_count, 1)
        self.assertEqual(model.call_args.args[2], [])
        prompt = model.call_args.args[1][1]["content"]
        self.assertIn("Here is my answer:\n" + answer, prompt)
        self.assertIn("Here are my sources:\n[a.md | Chunk #0]\nA improves accuracy.", prompt)
        self.assertIn("Compare A", prompt)
        self.assertIn("Is this answer supported by these sources", prompt)
        self.assertEqual(report.actions, [])

    def test_all_four_results_preserve_answer_when_revision_disabled(self):
        for classification in ("supported", "partially_supported", "insufficient", "contradicted"):
            with self.subTest(classification=classification):
                answer, report, model = self.run_verification([verdict(classification)])
                self.assertEqual(answer, "A improves accuracy.")
                self.assertEqual(report.classification, classification)
                self.assertEqual(report.termination_reason, "supported" if classification == "supported" else "revision_limit")
                self.assertEqual(len(report.rounds), 1)
                self.assertEqual(report.actions, [])
                self.assertEqual(model.call_count, 1)

    def test_invalid_or_truncated_result_does_not_retry_or_replace_answer(self):
        for response in (verdict("maybe"), AgentResponseTruncated("length"), AgentBudgetExceeded("budget"),
                         {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "search_knowledge"}}]}):
            with self.subTest(response=response):
                answer, report, model = self.run_verification([response])
                self.assertEqual(answer, "A improves accuracy.")
                self.assertEqual(report.status, "unavailable")
                self.assertIsNone(report.classification)
                self.assertEqual(report.evidence_sufficiency, "undetermined")
                self.assertEqual(model.call_count, 1)

    def test_no_sources_cannot_pass_and_is_not_retried(self):
        self.ctx.sources.clear()
        _, report, model = self.run_verification([verdict()])
        self.assertEqual(report.status, "unavailable")
        self.assertEqual(model.call_count, 1)

        _, report, model = self.run_verification([verdict("insufficient")])
        self.assertEqual(report.classification, "insufficient")
        self.assertEqual(model.call_count, 1)

    def test_valid_classification_without_explanation_is_preserved(self):
        answer, report, model = self.run_verification([reply({"classification": "supported"})])
        self.assertEqual(report.classification, "supported")
        self.assertIn("did not provide an evidence explanation", report.summary)
        self.assertEqual(answer, "A improves accuracy.")
        self.assertEqual(model.call_count, 1)

    def test_specific_evidence_explanation_is_preserved(self):
        explanation = 'The source says "tracks changes"; the answer says "prevents changes". Prevention is not established.'
        _, report, model = self.run_verification([verdict("partially_supported", explanation)])
        self.assertEqual(report.summary, explanation)
        self.assertEqual(report.classification, "partially_supported")
        self.assertEqual(model.call_count, 1)

    def test_actionable_classification_returns_to_original_agent(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for classification in ("partially_supported", "contradicted"):
            with self.subTest(classification=classification):
                answer, report, model = self.run_verification([
                    verdict(classification, "The claimed guarantee is missing."),
                    revision("A may improve accuracy."), verdict()])
                self.assertEqual(answer, "A may improve accuracy.")
                self.assertEqual(report.classification, "supported")
                self.assertEqual(report.revision_count, 1)
                self.assertEqual(model.call_count, 3)
                revision_messages = model.call_args_list[1].args[1]
                self.assertEqual(revision_messages[0]["content"], "Original expert")
                self.assertIn("claimed guarantee", revision_messages[-1]["content"])
                self.assertIn("Here is my answer:\n" + answer, model.call_args.args[1][1]["content"])

    def test_three_revisions_stop_with_actual_classification_and_specific_issue(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for classification in ("partially_supported", "contradicted"):
            responses = [verdict(classification)]
            for number in range(3):
                responses.extend([revision(f"Revised answer {number + 1}"),
                                  verdict(classification, "Prevention is still not established by Chunk #0.")])
            answer, report, model = self.run_verification(responses)
            self.assertEqual(answer, "Revised answer 3")
            self.assertEqual(report.classification, classification)
            self.assertIn("Prevention", report.summary)
            self.assertEqual(report.revision_count, 3)
            self.assertEqual(len(report.rounds), 4)
            self.assertEqual(report.termination_reason, "revision_limit")
            self.assertEqual(model.call_count, 7)

    def test_default_allows_one_revision_and_recheck(self):
        self.ctx.config = AgentConfig()
        answer, report, model = self.run_verification([
            verdict("contradicted"), revision("Qualified answer."), verdict("partially_supported")])
        self.assertEqual(answer, "Qualified answer.")
        self.assertEqual(report.termination_reason, "revision_limit")
        self.assertEqual(report.revision_count, 1)
        self.assertEqual(model.call_count, 3)

    def test_insufficient_evidence_or_missing_feedback_does_not_generate_again(self):
        self.ctx.config = AgentConfig()
        for result, reason in ((verdict("insufficient"), "insufficient_evidence"),
                               (reply({"classification": "contradicted"}), "missing_feedback")):
            with self.subTest(reason=reason):
                answer, report, model = self.run_verification([result])
                self.assertEqual(answer, "A improves accuracy.")
                self.assertEqual(report.termination_reason, reason)
                self.assertEqual(model.call_count, 1)

    def test_revision_skipped_when_no_time_remains_for_recheck(self):
        self.ctx.config = AgentConfig()
        self.ctx.check.return_value = 30
        answer, report, model = self.run_verification([verdict("contradicted")])
        self.assertEqual(answer, "A improves accuracy.")
        self.assertEqual(report.termination_reason, "revision_budget")
        self.assertEqual(model.call_count, 1)

    def test_reason_is_forwarded_verbatim_to_original_agent(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        reason = ('1. The answer says definitions are missing, but [a.md | Chunk #0] contains them. '
                  'Remove this claim. 2. Keep the explanation focused on the original topic.')
        _, report, model = self.run_verification([
            reply({"classification": "contradicted", "reason": reason}),
            revision("Corrected answer."), verdict()])
        revision_prompt = model.call_args_list[1].args[1][-1]["content"]
        feedback = json.loads(revision_prompt.split("\n", 1)[1])
        self.assertEqual(feedback["reason"], reason)
        self.assertEqual(report.rounds[0].decision.summary, reason)
        self.assertEqual(report.classification, "supported")

    def test_revision_failure_preserves_last_reviewed_answer_and_issue(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for error in (AgentBudgetExceeded("budget"), AgentResponseTruncated("length"), ModelServiceError("timeout")):
            answer, report, model = self.run_verification([
                verdict("partially_supported", "The guarantee is not sourced."), error])
            self.assertEqual(answer, "A improves accuracy.")
            self.assertEqual(report.classification, "partially_supported")
            self.assertEqual(report.summary, "The guarantee is not sourced.")
            self.assertEqual(report.revision_count, 0)
            self.assertEqual(model.call_count, 2)

    def test_second_revision_timeout_preserves_latest_reviewed_answer(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        answer, report, model = self.run_verification([
            verdict("contradicted"), revision("Corrected answer"),
            verdict("partially_supported", "The example still lacks evidence."), ModelServiceError("timeout")])
        self.assertEqual(answer, "Corrected answer")
        self.assertEqual(report.classification, "partially_supported")
        self.assertEqual(report.summary, "The example still lacks evidence.")
        self.assertEqual(report.termination_reason, "revision_unavailable")
        self.assertEqual(report.revision_count, 1)
        self.assertEqual(model.call_count, 4)

    def test_review_transport_failure_does_not_apply_previous_verdict(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        answer, report, _ = self.run_verification([
            verdict("contradicted"), revision("Corrected answer"), ModelServiceError("timeout")])
        self.assertEqual(answer, "Corrected answer")
        self.assertIsNone(report.classification)
        self.assertEqual(report.status, "unavailable")

    def test_revision_cancellation_is_not_recoverable(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        with self.assertRaisesRegex(RuntimeError, "cancelled"):
            self.run_verification([verdict("contradicted"), RuntimeError("Agent request cancelled.")])

    def test_recheck_failure_does_not_apply_old_verdict_to_new_answer(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        answer, report, _ = self.run_verification([
            verdict("contradicted"), revision("New answer"), verdict("invalid")])
        self.assertEqual(answer, "New answer")
        self.assertIsNone(report.classification)
        self.assertEqual(report.rounds[0].decision.classification, "contradicted")
        self.assertEqual(report.revision_count, 1)

    def test_total_deadline_keeps_the_answer_and_marks_review_unavailable(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        self.ctx.authorize = Mock(side_effect=AgentBudgetExceeded("Agent request reached its total deadline."))
        answer, report, model = self.run_verification([verdict("contradicted")])
        self.assertEqual(answer, "A improves accuracy.")
        self.assertEqual(report.status, "unavailable")
        self.assertEqual(report.termination_reason, "model_budget")
        model.assert_not_called()

    def test_expired_deadline_is_recoverable_in_the_context(self):
        ctx = AgentContext(1, 1, "basic", {}, AgentConfig(total_seconds=10))
        ctx.started -= 11
        with self.assertRaises(AgentBudgetExceeded):
            ctx.check()

    def test_access_and_cancellation_are_not_swallowed(self):
        for message in ("Access revoked", "Agent request cancelled."):
            self.ctx.authorize.side_effect = RuntimeError(message)
            with self.assertRaises(RuntimeError):
                self.run_verification([])

    def test_unchanged_answer_is_rejected_even_with_claimed_changes(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        answer, report, model = self.run_verification([
            verdict("partially_supported"), revision("  A improves accuracy.  ")])
        self.assertEqual(answer, "A improves accuracy.")
        self.assertEqual(report.classification, "partially_supported")
        self.assertEqual(report.termination_reason, "revision_not_applied")
        self.assertEqual(report.revision_count, 0)
        self.assertEqual(model.call_count, 2)

    def test_revision_without_change_record_is_not_accepted(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for invalid in ({"answer": "New answer"}, {"answer": "New answer", "changes": [" "]}):
            answer, report, _ = self.run_verification([verdict("partially_supported"), reply(invalid)])
            self.assertEqual(answer, "A improves accuracy.")
            self.assertEqual(report.termination_reason, "revision_unavailable")

    def test_supported_revision_requires_explicit_feedback_resolution(self):
        self.ctx.config = replace(self.ctx.config, verification_revisions=3)
        for resolved in (None, False):
            _, report, model = self.run_verification([
                verdict("contradicted", "Remove the unsupported guarantee."), revision("New answer"),
                reply({"classification": "supported", "reason": "Looks fine", "feedback_resolved": resolved})])
            self.assertEqual(report.status, "unavailable")
            prompt = model.call_args.args[1][1]["content"]
            self.assertIn('"previous_answer": "A improves accuracy."', prompt)
            self.assertIn("Remove the unsupported guarantee.", prompt)
            self.assertIn("Replaced the unsupported guarantee", prompt)
            self.assertEqual(model.call_count, 3)

    def test_progress_contains_related_sources(self):
        from app.services.agent_progress import CURRENT_PROGRESS
        events = []
        token = CURRENT_PROGRESS.set(events.append)
        try:
            self.run_verification([verdict()])
        finally:
            CURRENT_PROGRESS.reset(token)
        payload = json.loads(events[0]["request"])
        self.assertEqual(payload["related_sources"][0]["content"], "A improves accuracy.")


class RetrievalMinimumTests(unittest.TestCase):
    def test_defaults_and_validation(self):
        self.assertEqual(ChatRequest(query="q").top_k, 5)
        for schema in (ChatRequest, RetrievalQueryRequest):
            for count in (1, 2, 5, 20):
                self.assertEqual(schema(query="q", top_k=count).top_k, count)
            for count in (0, -1):
                with self.assertRaises(ValidationError):
                    schema(query="q", top_k=count)

    def test_service_clamps_internal_calls_without_inventing_sources(self):
        from app.services.rag.retrieval_service import retrieve_project_chunks
        with patch("app.services.rag.retrieval_service.get_user_settings", return_value={}), \
             patch("app.services.rag.retrieval_service.hybrid_search_chunks", return_value=[]) as search:
            result = retrieve_project_chunks(1, 1, "q", top_k=1, mode="sparse")
        self.assertEqual(search.call_args.kwargs["limit"], 1)
        self.assertEqual(result.total_retrieved, 0)


if __name__ == "__main__":
    unittest.main()
