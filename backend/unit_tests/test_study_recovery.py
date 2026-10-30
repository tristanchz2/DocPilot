"""Offline generation recovery tests; no database or model requests."""
import json
import unittest
from unittest.mock import patch

from app.services.academic import study_service as study


class StudyRecoveryTests(unittest.TestCase):
    def test_generation_recovers_only_when_project_has_no_concepts(self):
        for progress, scoped, expected in (([], None, True), ([{}], None, False), ([], [1], False)):
            with patch.object(study, "study_progress", return_value=progress), \
                 patch.object(study, "recover_study_concepts") as recover, \
                 patch.object(study, "prepare_study_items", side_effect=RuntimeError("stop before save")):
                with self.assertRaisesRegex(RuntimeError, "stop before save"):
                    study.generate_study_items(1, 1, "quiz", scoped, 5, {})
                self.assertEqual(recover.called, expected)

    def test_recovery_maps_indices_to_existing_chunks_and_checks_version(self):
        from app.services.academic.concept_service import ExtractedConcept
        with patch.object(study, "check_llm_configured", return_value=(True, "")), \
             patch.object(study, "list_project_documents", return_value=[
                 {"id": 7, "status": "failed", "processing_stage": "concepts"},
                 {"id": 8, "status": "ready", "processing_stage": "completed", "updated_at": "version"}]), \
             patch.object(study, "get_document_chunks", return_value=[{"id": 42, "content": "Hash"}]) as chunks, \
             patch("app.services.academic.concept_service.extract_concepts", return_value=[ExtractedConcept("Hash", "Definition", {0})]), \
             patch.object(study, "save_document_concepts") as save:
            study.recover_study_concepts(1, 2, {})
            chunks.assert_called_once_with(8, 2)
            self.assertEqual(save.call_args.args[2][0]["chunk_ids"], [42])
            self.assertEqual(save.call_args.kwargs, {"expected_version": "version"})

    def test_empty_recovery_reports_model_failure_without_saving(self):
        with patch.object(study, "check_llm_configured", return_value=(True, "")), \
             patch.object(study, "list_project_documents", return_value=[
                 {"id": 8, "status": "ready", "processing_stage": "completed", "updated_at": "version"}]), \
             patch.object(study, "get_document_chunks", return_value=[{"id": i, "content": "Text"} for i in range(10)]), \
             patch("app.services.academic.concept_service.extract_concepts", return_value=[]) as extract, \
             patch.object(study, "save_document_concepts") as save:
            with self.assertRaisesRegex(study.StudyGenerationError, "did not return usable"):
                study.recover_study_concepts(1, 2, {})
            self.assertEqual([len(call.args[0]) for call in extract.call_args_list], [10])
            save.assert_not_called()

    def prepare(self, replies, kind="flashcard", count=1):
        self.prompts = []
        def complete(*args, **kwargs):
            self.prompts.append(args[1])
            reply = next(replies)
            if isinstance(reply, Exception):
                raise reply
            return json.dumps(reply)
        with patch.object(study, "check_llm_configured", return_value=(True, "")), \
             patch.object(study, "select_study_concepts", return_value=[{"id": 1, "name": "Hash", "description": ""}]), \
             patch.object(study, "get_concept_passages", return_value={1: [{"chunk_id": 9, "filename": "hash.md", "chunk_index": 0, "content": "Hash functions produce a fixed-size output."}]}), \
             patch.object(study, "list_study_texts", return_value={}), \
             patch.object(study, "verification_enabled", return_value=True):
            return study.prepare_study_items(1, 1, kind, [1], count, {}, complete)

    def questions(self, *names):
        return {"items": [{**self.draft("quiz")["items"][0], "question": name} for name in names]}

    def verdicts(self, *values):
        return {"items": [{"index": index, "supported": value, "reason": "Checked."} for index, value in enumerate(values)]}

    def test_partial_batch_is_refilled_to_five(self):
        result = self.prepare(iter([
            self.questions("A", "B", "C", "D"), self.verdicts(True, True, False, False),
            self.questions("C", "D", "E"), self.verdicts(True, True, True),
        ]), "quiz", count=5)
        self.assertEqual(len(result.items), 5)
        self.assertEqual(result.dropped, 2)
        self.assertIn("Generate 3 additional quiz questions", self.prompts[2])
        self.assertIn("- A", self.prompts[2])
        self.assertIn("- B", self.prompts[2])

    def test_duplicate_refills_do_not_pad_the_count(self):
        result = self.prepare(iter([
            self.questions("A", "B"), self.verdicts(True, True),
            self.questions("A", "B", "C"), self.verdicts(True),
        ]), "quiz", count=5)
        self.assertEqual([item["payload"]["question"] for item in result.items], ["A", "B", "C"])

    def test_refill_failure_keeps_accepted_items(self):
        result = self.prepare(iter([
            self.questions("A", "B"), self.verdicts(True, True), RuntimeError("Model unavailable"),
        ]), "quiz", count=5)
        self.assertEqual(len(result.items), 2)

    def test_full_batch_does_not_retry(self):
        result = self.prepare(iter([self.questions("A", "B"), self.verdicts(True, True)]), "quiz", count=2)
        self.assertEqual(len(result.items), 2)
        self.assertEqual(len(self.prompts), 2)

    def draft(self, kind="flashcard"):
        payload = {"front": "What does a hash produce?", "back": "A fixed-size output."} if kind == "flashcard" else {
            "question": "What does a hash produce?", "options": ["Fixed-size output", "No output", "A key", "A file"], "answer": 0, "explanation": "The output has a fixed size."}
        return {"items": [{"concept_id": 1, "sources": [9], **payload}]}

    def verdict(self, supported):
        return {"items": [{"index": 0, "supported": supported, "reason": "Checked against the passage."}]}

    def test_rejected_draft_can_be_corrected_with_same_question(self):
        for kind in ("flashcard", "quiz"):
            with self.subTest(kind=kind):
                result = self.prepare(iter([self.draft(kind), self.verdict(False), self.draft(kind), self.verdict(True)]), kind)
                self.assertEqual(len(result.items), 1)
                self.assertTrue(result.items[0]["verified"])
                self.assertEqual(result.dropped, 1)

    def test_empty_generation_is_retried(self):
        result = self.prepare(iter([{"items": []}, self.draft(), self.verdict(True)]))
        self.assertEqual(len(result.items), 1)

    def test_repeated_rejection_stops_without_saving_unsupported_items(self):
        with self.assertRaisesRegex(study.StudyGenerationError, "after two attempts"):
            self.prepare(iter([self.draft(), self.verdict(False), self.draft(), self.verdict(False)]))

    def test_missing_verdict_is_not_reported_as_checked(self):
        result = self.prepare(iter([self.draft(), {"items": []}]))
        self.assertFalse(result.checked)
        self.assertFalse(result.items[0].get("verified", False))


if __name__ == "__main__":
    unittest.main()
