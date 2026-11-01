"""Background orchestration and restart recovery without HTTP or external services."""
import unittest
from unittest.mock import patch

from app.services.documents import ingestion_service as ingestion


class IngestionOrchestrationTests(unittest.TestCase):
    def test_background_runs_processing_then_project_analysis(self):
        calls = []
        with patch.object(ingestion, 'process_document', side_effect=lambda *args: calls.append(('process', args))), \
             patch.object(ingestion, 'after_analysis', side_effect=lambda *args: calls.append(('after', args))), \
             patch.object(ingestion, 'fail_unfinished_documents') as fail:
            ingestion.process_document_in_background(7, 3, 2, 'key', 'a.md', 256)
        self.assertEqual(calls, [('process', (7, 3, 2, 'key', 'a.md', 256)), ('after', (3, 2))])
        fail.assert_not_called()

    def test_unexpected_failure_marks_only_this_document_before_post_analysis(self):
        calls = []
        with patch.object(ingestion, 'process_document', side_effect=RuntimeError('settings unavailable')), \
             patch.object(ingestion, 'fail_unfinished_documents', side_effect=lambda *args: calls.append(('fail', args))), \
             patch.object(ingestion, 'after_analysis', side_effect=lambda *args: calls.append(('after', args))):
            ingestion.process_document_in_background(7, 3, 2, 'key', 'a.md')
        self.assertEqual(calls[0][0], 'fail')
        self.assertEqual(calls[0][1][1], 7)
        self.assertIn('settings unavailable', calls[0][1][0])
        self.assertEqual(calls[1], ('after', (3, 2)))

    def test_startup_recovers_interrupted_documents(self):
        with patch.object(ingestion, 'fail_unfinished_documents', return_value=[7, 8]) as fail:
            ingestion.fail_interrupted_documents()
        fail.assert_called_once_with(ingestion.INTERRUPTED_MESSAGE)
