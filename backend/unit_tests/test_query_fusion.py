"""Unit tests of the optional fusion helper, not an enabled retrieval pipeline."""
import unittest
from copy import deepcopy
from app.services.rag.query_fusion_service import fuse_query_results


def row(i):
    return dict(id=i, document_id=7, chunk_index=i, filename='a.md', content=str(i), rrf_score=.1)


class QueryFusionHelperTests(unittest.TestCase):
    def test_fuses_duplicate_evidence_without_mutation(self):
        pools = {'original': [row(1), row(2)], 'expanded': [row(2), row(3)]}
        before = deepcopy(pools)
        results = fuse_query_results(pools, 3)
        self.assertEqual([r['id'] for r in results], [2, 1, 3])
        self.assertAlmostEqual(results[0]['rrf_score'], 1/62 + 1/61)
        self.assertEqual(pools, before)

    def test_rejects_changed_or_duplicate_evidence(self):
        with self.assertRaises(ValueError):
            fuse_query_results({'original': [row(1), row(1)]}, 5)
        with self.assertRaises(RuntimeError):
            fuse_query_results({'original': [row(1)], 'expanded': [{**row(1), 'content': 'changed'}]}, 5)

    def test_pool_is_bounded(self):
        results = fuse_query_results({'original': [row(i) for i in range(20)],
                                      'expanded': [row(i) for i in range(20, 40)]}, 20)
        self.assertEqual(len(results), 20)
        self.assertEqual([r['id'] for r in results[:4]], [0, 20, 1, 21])
