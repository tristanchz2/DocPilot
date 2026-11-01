import os
import unittest
from copy import deepcopy
from unittest.mock import patch

from app.services.rag import reranker_service as ranking, retrieval_service as retrieval


def candidates():
    return [dict(id=i, document_id=7, project_id=3, filename='a.md', chunk_index=i,
                 content=text, token_count=8, rrf_score=1 / (61 + i))
            for i, text in enumerate(['Bananas are yellow fruit.', 'Paris is the capital of France.'])]


class RerankerTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {'RERANKER_ENABLED': 'true'})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_original_content_and_rrf_scores_are_preserved(self):
        pool = candidates()
        before = deepcopy(pool)
        with patch.object(ranking, 'load_ranker'), patch.object(ranking, 'score', return_value=[
                {'id': 1, 'score': .9, 'text': 'untrusted replacement'}, {'id': 0, 'score': .1}]):
            rows, info = ranking.rerank('capital of France', pool, 1)
        self.assertEqual(info['status'], 'applied')
        self.assertEqual(rows[0]['content'], before[1]['content'])
        self.assertEqual(rows[0]['rrf_score'], before[1]['rrf_score'])
        self.assertEqual(rows[0]['rerank_score'], .9)
        self.assertEqual(pool, before)

    def test_bad_model_output_falls_back_to_rrf(self):
        for output in [[{'id': 0, 'score': 1}],
                       [{'id': 0, 'score': 1}, {'id': 0, 'score': 2}],
                       [{'id': 99, 'score': 1}, {'id': 0, 'score': 2}],
                       [{'id': 1, 'score': float('nan')}, {'id': 0, 'score': 2}]]:
            with self.subTest(output=output), patch.object(ranking, 'load_ranker'), \
                 patch.object(ranking, 'score', return_value=output):
                rows, info = ranking.rerank('question', candidates(), 1)
                self.assertEqual(rows, candidates()[:1])
                self.assertEqual(info['status'], 'unavailable')

    def test_missing_weights_are_explicit(self):
        with patch.object(ranking, 'load_ranker', side_effect=FileNotFoundError):
            rows, info = ranking.rerank('question', candidates(), 1)
        self.assertEqual(info['reason'], 'FileNotFoundError')
        self.assertEqual(rows, candidates()[:1])

    def test_disabled_and_empty_do_not_load_model(self):
        with patch.object(ranking, 'load_ranker') as loader:
            self.assertEqual(ranking.rerank('q', [], 5)[1]['status'], 'skipped')
            with patch.dict(os.environ, {'RERANKER_ENABLED': 'false'}):
                self.assertEqual(ranking.rerank('q', candidates(), 1)[1]['status'], 'disabled')
            loader.assert_not_called()

    def test_candidate_pool_bounds(self):
        self.assertEqual(ranking.candidate_count(5), 20)
        self.assertEqual(ranking.candidate_count(50), 100)
        self.assertEqual(ranking.candidate_count(1000), 100)

    def test_service_uses_original_query_and_returns_final_k(self):
        with patch.object(retrieval, 'get_user_settings', return_value={}), \
             patch.object(retrieval, 'hybrid_search_chunks', return_value=candidates()) as search, \
             patch.object(ranking, 'load_ranker'), \
             patch.object(ranking, 'score', return_value=[{'id': 1, 'score': .9}, {'id': 0, 'score': .1}]) as scorer:
            result = retrieval.retrieve_project_chunks(3, 2, 'capital?', top_k=1,
                                                       mode='sparse', expansion_terms=('France',))
        self.assertEqual(search.call_args.kwargs['limit'], 20)
        self.assertEqual(scorer.call_args.args[1], 'capital?')
        self.assertEqual(result.total_retrieved, 1)
        self.assertEqual(result.chunks[0].id, 1)
        self.assertEqual(result.reranking['status'], 'applied')

    def test_service_reports_unavailable_reranker(self):
        with patch.object(retrieval, 'get_user_settings', return_value={}), \
             patch.object(retrieval, 'hybrid_search_chunks', return_value=candidates()), \
             patch.object(ranking, 'load_ranker', side_effect=ImportError):
            result = retrieval.retrieve_project_chunks(3, 2, 'q', mode='sparse')
        self.assertEqual(result.status, 'degraded')
        self.assertIn('reranker_unavailable', result.warnings)

    @unittest.skipUnless(os.getenv('TEST_REAL_RERANKER') == 'true', 'explicit local-model smoke test')
    def test_real_model_prefers_relevant_passage(self):
        rows, info = ranking.rerank('What is the capital of France?', candidates(), 1)
        self.assertEqual(info['status'], 'applied', info)
        self.assertEqual(rows[0]['id'], 1)


if __name__ == '__main__':
    unittest.main()
