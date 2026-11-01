"""Offline tests for retrieval isolation, failures and caller behavior."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app import database as db
from app.services.rag import retrieval_service as service, rag_service


def row(identifier=1, **metrics):
    return dict(id=identifier, document_id=7, project_id=3, chunk_index=0,
                filename='a.md', content='fact', token_count=1, **metrics)


class RetrievalRevisionTests(unittest.TestCase):
    def connection(self, responses):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.side_effect = [
            value if isinstance(value, Exception) else SimpleNamespace(fetchall=lambda value=value: value)
            for value in responses]
        return connection

    def test_disabled_branches_never_execute_or_contribute(self):
        for dense, sparse, metric, forbidden in [(1, 0, {'distance': .2}, 'to_tsquery'),
                                                  (0, 1, {'score': 1.}, '<=>')]:
            with self.subTest(dense=dense):
                conn = self.connection([[row(**metric)]])
                with patch.object(db, 'connect', return_value=conn):
                    result = db.hybrid_search_chunks(3, 2, 'fact', [1., 0.],
                                                    dense_weight=dense, sparse_weight=sparse)
                conn.execute.assert_called_once()
                self.assertNotIn(forbidden, conn.execute.call_args.args[0])
                self.assertIsNone(result[0]['sparse_rank' if dense else 'dense_rank'])
                self.assertAlmostEqual(result[0]['rrf_score'], 1 / 61)

    def test_dense_without_embedding_does_not_switch_to_sparse(self):
        with patch.object(db, 'connect') as connect:
            with self.assertRaises(db.RetrievalSearchError):
                db.hybrid_search_chunks(3, 2, 'fact', sparse_weight=0)
            connect.assert_not_called()

    def test_hybrid_missing_vector_is_explicitly_degraded(self):
        conn = self.connection([[row(score=1.)]])
        with patch.object(service, 'get_user_settings', return_value={}), \
             patch.object(service, 'generate_query_embedding', return_value=None), \
             patch.object(db, 'connect', return_value=conn):
            result = service.retrieve_project_chunks(3, 2, 'fact')
        self.assertTrue(result.success)
        self.assertEqual(result.status, 'degraded')
        self.assertEqual(result.active_branches, ['sparse'])
        self.assertIn('dense_embedding_unavailable', result.warnings)

    def test_empty_and_failed_are_distinct(self):
        for responses, status in [([[]], 'empty'),
                                  ([db.psycopg.OperationalError('unavailable')], 'failed')]:
            with self.subTest(status=status):
                conn = self.connection(responses)
                with patch.object(service, 'get_user_settings', return_value={}), \
                     patch.object(db, 'connect', return_value=conn):
                    result = service.retrieve_project_chunks(3, 2, 'fact', mode='sparse')
                self.assertEqual(result.status, status)
                self.assertEqual(result.success, status != 'failed')
                self.assertEqual(result.chunks, [])

    def test_rrf_fuses_only_bounded_branch_candidates(self):
        conn = self.connection([[row(1, distance=.1), row(2, distance=.2)],
                                [row(2, score=2.), row(3, score=1.)]])
        info = {}
        with patch.object(db, 'connect', return_value=conn):
            rows = db.hybrid_search_chunks(3, 2, 'fact', [1., 0.], limit=2, diagnostics=info)
        self.assertEqual([r['id'] for r in rows], [2, 1])
        self.assertAlmostEqual(rows[0]['rrf_score'], 1 / 62 + 1 / 61)
        self.assertEqual(info['candidate_counts'], {'dense': 2, 'sparse': 2})
        for call in conn.execute.call_args_list:
            self.assertIn('LIMIT %s', call.args[0])
            self.assertEqual(call.args[1][-1], 40)

    def test_cancellation_is_not_converted_to_empty(self):
        with patch.object(db, 'connect', side_effect=RuntimeError('cancelled')):
            with self.assertRaisesRegex(RuntimeError, 'cancelled'):
                db.hybrid_search_chunks(3, 2, 'fact', dense_weight=0)

    def test_failed_index_inspection_keeps_sparse_available(self):
        conn = self.connection([db.psycopg.OperationalError('unavailable'), [row(score=1.)]])
        info = {}
        with patch.object(db, 'connect', return_value=conn):
            result = db.hybrid_search_chunks(3, 2, 'fact', [1., 0.], query_profile={'dimension': 2}, diagnostics=info)
        self.assertEqual(result[0]['id'], 1)
        self.assertEqual(info['active_branches'], ['sparse'])
        self.assertIn('dense_index_inspection_failed', info['warnings'])

    def test_agent_receives_error_without_admitting_evidence(self):
        from app.agents.tools.documents import document_tools, Search
        ctx = SimpleNamespace(project_id=3, user_id=2, top_k=5, mode='hybrid',
                              tool_calls=2, remember=MagicMock())
        failed = SimpleNamespace(success=False, warnings=['retrieval_failed'])
        with patch('app.agents.tools.documents.retrieve_project_chunks', return_value=failed):
            tool = next(tool for tool in document_tools(ctx) if tool.name == 'search_knowledge')
            result = tool.run(Search(query='fact'))
        self.assertIn('error', result)
        self.assertEqual(result['retrieval_status'], 'failed')
        ctx.remember.assert_not_called()

    def test_rag_does_not_generate_after_retrieval_failure(self):
        with patch.object(rag_service, 'get_user_settings', return_value={}), \
             patch.object(rag_service, 'retrieve_project_chunks', return_value=SimpleNamespace(success=False)), \
             patch.object(rag_service, 'bounded_chat') as model:
            with self.assertRaisesRegex(RuntimeError, 'Retrieval failed'):
                rag_service.execute_rag_chat(3, 2, 'fact')
            model.assert_not_called()


if __name__ == '__main__':
    unittest.main()
