"""Offline tests of the shared ingestion/reindex embedding contract."""
import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault('STORAGE_BACKEND', 'local')
os.environ.setdefault('LOCAL_UPLOAD_DIR', '/tmp/rui-unit-originals')
from app.core.embedding_input import build_embedding_input, document_embedding_profile
from app.services.documents import ingestion_service as documents
from app.services.rag import indexing_service as indexing

SETTINGS = {'embedding_model': 'test'}
DOC = dict(id=7, project_id=3, status='ready', processing_stage='completed', updated_at='v1')
CHUNKS = [dict(id=11, chunk_index=0, content=' body ', summary=' context ', context_header=' # Heading ')]


class ContextualIndexTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('psycopg.connect', side_effect=AssertionError('Unexpected database call')))
        self.stack.enter_context(patch('urllib.request.urlopen', side_effect=AssertionError('Unexpected network call')))
        self.stack.enter_context(patch.object(indexing.db, 'get_project_document', return_value=DOC))
        self.settings = self.stack.enter_context(patch.object(indexing.db, 'get_user_settings', return_value=SETTINGS))
        self.chunks = self.stack.enter_context(patch.object(indexing.db, 'get_document_chunks', return_value=CHUNKS))
        self.replace = self.stack.enter_context(patch.object(indexing.db, 'replace_chunk_embeddings'))

    def test_input_format_and_empty_context(self):
        self.assertEqual(build_embedding_input(' body ', ' context ', ' # Heading '),
                         '【Context】context\n\n# Heading\n\nbody')
        self.assertEqual(build_embedding_input(' body ', '', None), 'body')
        self.assertEqual(build_embedding_input(' body ', '  ', ' # Heading '), '# Heading\n\nbody')

    def test_upload_and_rebuild_send_identical_text(self):
        raw = SimpleNamespace(text=' body ', token_count=2, context_header=' # Heading ', start_index=0, end_index=6)
        for name, value in [('get_user_settings', SETTINGS), ('feature_enabled', False),
                            ('run_preprocessing', SimpleNamespace(markdown=' body ')),
                            ('chunk_markdown_with_chonkie', [raw]), ('check_llm_configured', (True, '')),
                            ('generate_chunk_summaries', [' context ']), ('find_project_by_id', {'expert': 'basic'})]:
            self.stack.enter_context(patch.object(documents, name, return_value=value))
        self.stack.enter_context(patch.object(documents.storage_service, 'download_file', return_value=b'body'))
        status = self.stack.enter_context(patch.object(documents, 'update_project_document_status'))
        save = self.stack.enter_context(patch.object(documents, 'save_document_chunks'))
        upload = self.stack.enter_context(patch.object(documents, 'generate_embeddings_for_chunks', return_value=[[1., 0.]]))
        documents.process_document(7, 3, 2, 'original', 'a.md', 512)
        self.assertEqual(status.call_args.kwargs['status'], 'ready')
        saved = save.call_args.args[2]
        self.chunks.return_value = [dict(saved[0], id=11)]
        with patch.object(indexing, 'generate_embeddings_for_chunks', return_value=[[0., 1.]]) as rebuild:
            indexing.reindex_document(3, 7, 2)
        self.assertEqual(upload.call_args.args[0], rebuild.call_args.args[0])
        self.assertEqual(saved[0]['content'], raw.text)
        self.assertEqual(saved[0]['summary'], ' context ')
        self.assertEqual(saved[0]['start_index'], 0)
        self.assertEqual(saved[0]['embedding_profile'], self.replace.call_args.args[-1])

    def test_invalid_or_partial_generation_does_not_write(self):
        for vectors in ([], [None], [[0., 0.]], [[float('nan'), 1.]]):
            with self.subTest(vectors=vectors), patch.object(indexing, 'generate_embeddings_for_chunks', return_value=vectors):
                with self.assertRaises(indexing.ReindexUnavailable):
                    indexing.reindex_document(3, 7, 2)
        self.replace.assert_not_called()

    def test_mixed_dimensions_do_not_write(self):
        self.chunks.return_value = CHUNKS + [dict(CHUNKS[0], id=12, chunk_index=1)]
        with patch.object(indexing, 'generate_embeddings_for_chunks', return_value=[[1., 0.], [1., 0., 0.]]):
            with self.assertRaises(indexing.ReindexUnavailable):
                indexing.reindex_document(3, 7, 2)
        self.replace.assert_not_called()

    def test_transport_exception_does_not_write(self):
        with patch.object(indexing, 'generate_embeddings_for_chunks', side_effect=RuntimeError('transport failed')):
            with self.assertRaises(indexing.ReindexUnavailable):
                indexing.reindex_document(3, 7, 2)
        self.replace.assert_not_called()

    def test_empty_index_is_not_reported_current(self):
        with patch.object(indexing.db, 'document_embedding_inventory', return_value=[]):
            self.assertTrue(indexing.index_status(3, 7, 2)['reindex_required'])

    def test_upload_rejects_mixed_dimensions_before_writing(self):
        with self.assertRaisesRegex(ValueError, 'dimensions changed'):
            indexing.db.save_document_chunks(7, 3, [{'embedding': [1., 0.]}, {'embedding': [1., 0., 0.]}])

    def test_retrieval_passes_model_identity_and_rejects_invalid_vector(self):
        from app.services.rag import retrieval_service as retrieval
        with patch.object(retrieval, 'get_user_settings', return_value=SETTINGS), patch.object(
            retrieval, 'generate_query_embedding', return_value=[1., 0.]
        ) as embed, patch.object(retrieval, 'hybrid_search_chunks', return_value=[]) as search:
            retrieval.retrieve_project_chunks(3, 2, 'question')
            self.assertEqual(search.call_args.kwargs['query_profile'], document_embedding_profile(SETTINGS, 2))
            embed.return_value = [float('nan'), 1.]
            retrieval.retrieve_project_chunks(3, 2, 'question')
            self.assertIsNone(search.call_args.kwargs['query_vector'])
            self.assertNotIn('query_profile', search.call_args.kwargs)

    def test_settings_change_does_not_write(self):
        self.settings.side_effect = [SETTINGS, {'embedding_model': 'changed'}]
        with patch.object(indexing, 'generate_embeddings_for_chunks', return_value=[[1., 0.]]):
            with self.assertRaisesRegex(RuntimeError, 'settings changed'):
                indexing.reindex_document(3, 7, 2)
        self.replace.assert_not_called()

    def test_status_requires_matching_input_and_profile(self):
        good = dict(profile=document_embedding_profile(SETTINGS, 2), status='ready', has_vector=True, input_matches=True, chunks=1)
        groups = [good, dict(good, input_matches=False), dict(good, profile=None, status='unknown')]
        with patch.object(indexing.db, 'document_embedding_inventory', return_value=groups):
            status = indexing.index_status(3, 7, 2)
        self.assertEqual(status['configured_model_chunks'], 1)
        self.assertTrue(status['reindex_required'])

    def test_index_http_routes_and_errors(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from app.dependencies import current_user
        app = FastAPI()
        from app.routers.documents import router
        app.include_router(router)
        app.dependency_overrides[current_user] = lambda: {'id': 2}
        path = '/api/projects/3/documents/7/embedding-index'
        with TestClient(app) as client:
            with patch.object(indexing, 'index_status', return_value={'reindex_required': True}):
                self.assertTrue(client.get(path).json()['reindex_required'])
            with patch.object(indexing, 'reindex_document', return_value={'success': True}) as rebuild:
                self.assertEqual(client.post(path + '/rebuild').status_code, 200)
                rebuild.assert_called_once_with(3, 7, 2)
            for error, code in [(LookupError('missing'), 404), (RuntimeError('changed'), 409),
                                (indexing.ReindexUnavailable('unavailable'), 503)]:
                with patch.object(indexing, 'reindex_document', side_effect=error):
                    self.assertEqual(client.post(path + '/rebuild').status_code, code)


if __name__ == '__main__':
    unittest.main()
