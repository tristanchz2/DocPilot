import os
import unittest
from copy import deepcopy
from unittest.mock import Mock, patch

from app.services.rag.query_fusion_service import fuse_query_results
from app.services.rag.query_expansion_service import expansion_skip_reason, expand_query
from app.services.rag import retrieval_service as retrieval
from app.database import RetrievalSearchError


def row(i):
    return dict(id=i, document_id=7, project_id=3, filename='a.md', chunk_index=i,
                content='text '+str(i), token_count=2, rrf_score=.1, sparse_rank=1)


class QueryFusionTests(unittest.TestCase):
    def setUp(self):
        self.env=patch.dict(os.environ, {'RERANKER_ENABLED':'false'})
        self.env.start(); self.addCleanup(self.env.stop)

    def test_duplicate_evidence_combines_rank_without_mutating_inputs(self):
        pools={'original':[row(1),row(2)],'expanded':[row(2),row(3)]}
        before=deepcopy(pools)
        result=fuse_query_results(pools,3)
        self.assertEqual([r['id'] for r in result],[2,1,3])
        self.assertAlmostEqual(result[0]['rrf_score'],1/62+1/61)
        self.assertEqual(set(result[0]['query_matches']),{'original','expanded'})
        self.assertEqual(pools,before)

    def test_unique_evidence_from_both_queries_survives_bounded_fusion(self):
        pools={'original':[row(i) for i in range(20)],'expanded':[row(i) for i in range(20,40)]}
        results=fuse_query_results(pools,20)
        self.assertEqual(len(results),20)
        self.assertEqual([r['id'] for r in results[:4]],[0,20,1,21])

    def test_changed_or_duplicate_evidence_is_rejected(self):
        with self.assertRaises(ValueError):fuse_query_results({'original':[row(1),row(1)]},5)
        with self.assertRaises(RuntimeError):
            fuse_query_results({'original':[row(1)],'expanded':[{**row(1),'content':'changed'}]},5)

    def test_precise_or_constrained_queries_skip_expansion(self):
        for query in ['FR-001 audit','before 2025','only security.md','GET /api/users',
                      'must not store secrets','"waiting period"','不得存储密码']:
            self.assertIsNotNone(expansion_skip_reason(query),query)
        self.assertIsNone(expansion_skip_reason('Explain object relational mapping'))

    def test_gate_skips_model_and_concept_lookup(self):
        ctx=Mock()
        ctx.expansion_attempted=False
        ctx.config.query_expansion_enabled=True
        model=Mock()
        with patch('app.database.list_expansion_concepts') as concepts:
            self.assertEqual(expand_query(ctx,'FR-001 must not change',model),())
        model.assert_not_called();concepts.assert_not_called()

    def test_expanded_failure_preserves_original_scores(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',side_effect=[[row(1)],RetrievalSearchError('unavailable')]):
            result=retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('object relational mapping',))
        self.assertTrue(result.success)
        self.assertEqual(result.status,'degraded')
        self.assertEqual(result.chunks[0].rrf_score,.1)
        self.assertIn('expanded_retrieval_failed',result.warnings)
        self.assertFalse(result.query_retrieval['fusion_applied'])

    def test_original_failure_is_visible_even_when_expansion_succeeds(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',side_effect=[RetrievalSearchError('unavailable'),[row(1)]]):
            result=retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('mapping',))
        self.assertEqual(result.status,'degraded')
        self.assertIn('original_retrieval_failed',result.warnings)
        self.assertEqual(result.query_retrieval['variants']['original']['status'],'failed')

    def test_both_failed_is_failure(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',side_effect=RetrievalSearchError('unavailable')):
            result=retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('mapping',))
        self.assertFalse(result.success)
        self.assertEqual(result.status,'failed')

    def test_gate_applies_to_direct_service_call(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',return_value=[]) as search:
            result=retrieval.retrieve_project_chunks(3,2,'FR-001',mode='sparse',expansion_terms=('audit',))
        search.assert_called_once()
        self.assertEqual(result.query_retrieval['skip_reason'],'precise_reference')
        self.assertNotIn('expansion_terms',search.call_args.kwargs)

    def test_cancellation_propagates_instead_of_becoming_expansion_fallback(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',side_effect=[[row(1)],RuntimeError('cancelled')]):
            with self.assertRaisesRegex(RuntimeError,'cancelled'):
                retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('mapping',))

    def test_empty_scope_does_not_embed_or_expand(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'generate_query_embedding') as embed, \
             patch.object(retrieval,'hybrid_search_chunks',return_value=[]) as search:
            result=retrieval.retrieve_project_chunks(3,2,'ORM',document_ids=[],expansion_terms=('mapping',))
        embed.assert_not_called();search.assert_called_once()
        self.assertEqual(result.query_retrieval['effective_terms'],[])
        self.assertEqual(result.query_retrieval['skip_reason'],'empty_scope')

    def test_invalid_external_terms_do_not_trigger_extra_search(self):
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',return_value=[]) as search:
            result=retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('bad\nterm',))
        search.assert_called_once()
        self.assertEqual(result.query_retrieval['skip_reason'],'invalid_terms')

    def test_per_query_execution_metrics_are_retained(self):
        def search(**kwargs):
            kwargs['diagnostics'].update(active_branches=['sparse'],candidate_counts={'sparse':2},warnings=[])
            return [row(2),row(3)] if kwargs.get('expansion_terms') else [row(1),row(2)]
        with patch.object(retrieval,'get_user_settings',return_value={}), \
             patch.object(retrieval,'hybrid_search_chunks',side_effect=search):
            result=retrieval.retrieve_project_chunks(3,2,'ORM',mode='sparse',expansion_terms=('mapping',))
        self.assertEqual(result.candidate_counts,{'sparse':4})
        self.assertEqual(result.query_retrieval['fused_candidates'],3)
        self.assertEqual(result.chunks[0].id,2)
        for info in result.query_retrieval['variants'].values():
            self.assertEqual(info['returned_candidates'],2)
            self.assertGreaterEqual(info['elapsed_ms'],0)


if __name__=='__main__':unittest.main()
