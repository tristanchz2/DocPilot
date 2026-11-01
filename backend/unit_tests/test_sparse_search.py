import unittest
from app.core.sparse_search import sparse_features, sparse_query, sparse_score_sql


class SparseSearchTests(unittest.TestCase):
    def test_single_digits_decimals_and_identifiers_are_kept(self):
        query = sparse_query('FR-001 /api/v1/users user_id version 3.5 in 3 days')
        for term in ("'fr-001'", "'/api/v1/users'", "'user_id'", "'3.5'", '3'):
            self.assertIn(term, query.split(' | '))

    def test_expansion_does_not_displace_original(self):
        original = ' '.join('term'+str(i) for i in range(24))
        features = sparse_features(original, ('extra synonym',))
        self.assertEqual(features['expansion'], '')
        self.assertEqual(features['combined'], sparse_query(original))

    def test_synonyms_use_only_remaining_slots(self):
        features = sparse_features(' '.join('term'+str(i) for i in range(22)), ('extra one two',))
        self.assertEqual(features['expansion'], 'extra | one')

    def test_user_text_never_becomes_sql(self):
        features = sparse_features('"waiting period" FR-001; DROP TABLE chunks --')
        sql, parameters = sparse_score_sql(features)
        self.assertNotIn('waiting period', sql)
        self.assertNotIn('fr-001', sql)
        self.assertNotIn('DROP TABLE', sql)
        self.assertEqual(sql.count('%s'), len(parameters))
        self.assertNotIn('summary', sql)

    def test_phrase_and_anchor_work_is_bounded(self):
        features = sparse_features(' '.join(f'"alpha beta{i}"' for i in range(10)))
        self.assertEqual(len(features['phrases']),3)
        self.assertLessEqual(len(features['anchors']),8)

    def test_empty_or_unsupported_query_has_no_fake_terms(self):
        self.assertEqual(sparse_query('什么是学习'), '')
        self.assertEqual(sparse_query('the and or'), '')
        self.assertEqual(sparse_query('什么是学习', ('learning theory',)), 'learning | theory')


if __name__ == '__main__': unittest.main()
