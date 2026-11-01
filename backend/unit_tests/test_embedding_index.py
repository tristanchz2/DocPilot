import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app import database as db
from app.core.embedding_identity import embedding_identity, valid_vector
from app.core.embedding_input import document_embedding_profile
from app.services.rag import indexing_service as indexing, embedding_service as embeddings


SETTINGS = dict(embedding_provider='online', embedding_model='model-a', embedding_base_url='https://example.test/v1')
DOC = dict(id=7, project_id=3, status='ready', processing_stage='completed', updated_at='v1')
CHUNKS = [dict(id=11, chunk_index=0, content='first'), dict(id=12, chunk_index=1, content='second')]


class EmbeddingIndexTests(unittest.TestCase):
    def test_identity_detects_same_dimension_different_models_and_endpoints(self):
        identity = embedding_identity(SETTINGS, 2)
        self.assertNotEqual(identity, embedding_identity({**SETTINGS, 'embedding_model': 'model-b'}, 2))
        self.assertNotEqual(identity, embedding_identity({**SETTINGS, 'embedding_base_url': 'https://other.test'}, 2))
        self.assertEqual(identity, embedding_identity({**SETTINGS, 'embedding_api_key': 'secret'}, 2))
        self.assertNotIn('secret', str(identity))
        self.assertNotIn('https://', str(identity))

    def test_invalid_vectors_are_rejected(self):
        for vector in [None, [], [0, 0], [True, 1], [float('nan')], [float('inf')], ['1']]:
            self.assertFalse(valid_vector(vector), vector)
        self.assertTrue(valid_vector([.1, -.2]))
        with patch.object(embeddings, 'generate_single_embedding', return_value=[float('nan')]):
            self.assertIsNone(embeddings.generate_query_embedding('q', SETTINGS))
            self.assertEqual(embeddings.generate_embeddings_for_chunks(['text'], SETTINGS), [None])

    def context(self, vectors):
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(patch.object(db, 'get_project_document', return_value=DOC))
        settings = stack.enter_context(patch.object(db, 'get_user_settings', return_value=SETTINGS))
        stack.enter_context(patch.object(db, 'get_document_chunks', return_value=CHUNKS))
        stack.enter_context(patch.object(indexing, 'generate_embeddings_for_chunks', return_value=vectors))
        write = stack.enter_context(patch.object(db, 'replace_chunk_embeddings'))
        return write, settings

    def test_complete_rebuild_preserves_chunk_identities(self):
        write, _ = self.context([[1., 0.], [0., 1.]])
        result = indexing.reindex_document(3, 7, 2)
        self.assertTrue(result['success'])
        self.assertEqual(write.call_args.args[3], 'v1')
        self.assertEqual(write.call_args.args[4], CHUNKS)
        self.assertEqual(result['profile'], document_embedding_profile(SETTINGS, 2))

    def test_failed_or_mixed_dimension_batch_never_writes(self):
        for vectors in [[[1., 0.], None], [[1., 0.], [1., 0., 0.]], []]:
            with self.subTest(vectors=vectors):
                write, _ = self.context(vectors)
                with self.assertRaises(indexing.ReindexUnavailable):
                    indexing.reindex_document(3, 7, 2)
                write.assert_not_called()

    def test_settings_change_never_commits_stale_generation(self):
        write, settings = self.context([[1., 0.], [0., 1.]])
        settings.side_effect = [SETTINGS, {**SETTINGS, 'embedding_model': 'new-model'}]
        with self.assertRaisesRegex(RuntimeError, 'settings changed'):
            indexing.reindex_document(3, 7, 2)
        write.assert_not_called()

    def test_deleted_or_other_project_document_is_rejected(self):
        with patch.object(db, 'get_project_document', return_value=DOC):
            with self.assertRaises(LookupError):
                indexing.reindex_document(99, 7, 2)

    def test_unknown_legacy_profile_requires_rebuild(self):
        with patch.object(db, 'get_project_document', return_value=DOC), \
             patch.object(db, 'get_user_settings', return_value=SETTINGS), \
             patch.object(db, 'document_embedding_inventory', return_value=[
                 dict(profile=None, status='unknown', has_vector=True, chunks=2)]):
            result = indexing.index_status(3, 7, 2)
        self.assertTrue(result['reindex_required'])
        self.assertFalse(result['dimension_verified'])

    def test_mismatch_blocks_dense_but_keeps_sparse(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        coverage = SimpleNamespace(fetchone=lambda: dict(total=2, compatible=0))
        sparse = SimpleNamespace(fetchall=lambda: [dict(id=11, content='first', score=1.)])
        connection.execute.side_effect = [coverage, sparse]
        info = {}
        with patch.object(db, 'connect', return_value=connection):
            rows = db.hybrid_search_chunks(3, 2, 'first', [1., 0.],
                query_profile=embedding_identity(SETTINGS, 2), diagnostics=info)
        self.assertEqual(info['active_branches'], ['sparse'])
        self.assertEqual(rows[0]['dense_rank'], None)
        self.assertIn('embedding_reindex_required', info['warnings'])
        self.assertNotIn('<=>', connection.execute.call_args.args[0])

    def test_dense_only_mismatch_is_failure_not_empty(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = dict(total=2, compatible=0)
        with patch.object(db, 'connect', return_value=connection):
            with self.assertRaises(db.RetrievalSearchError):
                db.hybrid_search_chunks(3, 2, 'first', [1., 0.], sparse_weight=0,
                                        query_profile=embedding_identity(SETTINGS, 2))

    def test_stale_document_blocks_atomic_update(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = {**DOC, 'updated_at': 'v2'}
        with patch.object(db, 'connect', return_value=connection):
            with self.assertRaisesRegex(RuntimeError, 'Document changed'):
                db.replace_chunk_embeddings(7, 3, 2, 'v1', CHUNKS, [[1., 0.], [0., 1.]],
                                            document_embedding_profile(SETTINGS, 2))
        self.assertFalse(any('UPDATE document_chunks' in call.args[0] for call in connection.execute.call_args_list))


if __name__ == '__main__':
    unittest.main()
