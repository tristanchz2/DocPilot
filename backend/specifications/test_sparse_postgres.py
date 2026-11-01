"""Sparse regressions against a disposable sparse_test PostgreSQL database."""
import json
import os
import unittest
from unittest.mock import patch
import psycopg
from psycopg.rows import dict_row
from app import database as db


@unittest.skipUnless(os.getenv('TEST_SPARSE_DATABASE_URL'), 'requires isolated PostgreSQL')
class SparsePostgresTests(unittest.TestCase):
    @classmethod
    def connect(cls):
        connection = psycopg.connect(os.environ['TEST_SPARSE_DATABASE_URL'], row_factory=dict_row)
        assert connection.info.dbname == 'sparse_test'
        return connection

    @classmethod
    def setUpClass(cls):
        with cls.connect() as c:
            c.execute('CREATE TABLE projects (id bigint PRIMARY KEY,user_id bigint)')
            c.execute('''CREATE TABLE project_documents (id bigint PRIMARY KEY,project_id bigint,
                      status text,processing_stage text,deleted_at timestamptz,filename text,summary text)''')
            c.execute('''CREATE TABLE document_chunks (id bigint PRIMARY KEY,document_id bigint,project_id bigint,
                      chunk_index integer,content text,token_count integer)''')
            c.execute("INSERT INTO projects VALUES (3,2),(4,9)")
            c.execute("""INSERT INTO project_documents VALUES
                (7,3,'ready','completed',NULL,'a.md','nebularsignal'),
                (8,3,'processing','embedding',NULL,'pending.md',''),
                (9,4,'ready','completed',NULL,'foreign.md',''),
                (10,3,'ready','completed',now(),'deleted.md','')""")
            texts = ['Apples are fruit.', 'A claim must be submitted within 3 days.',
                     'A claim must be submitted within 30 days.', 'FR-001 requires audit logging.',
                     'FR-0010 requires audit logging audit logging.', 'The waiting period starts after approval.',
                     'The period of waiting varies.', 'GET /api/v1/users returns users.',
                     'GET /api/v1/users/archive returns users users users.', 'Billing retry limit is 3.5.',
                     'Billing retry limit is 3.', 'The user_id must be unique.', 'The user_ids must be unique.']
            for i,text in enumerate(texts,1):
                c.execute('INSERT INTO document_chunks VALUES (%s,7,3,%s,%s,8)',(i,i-1,text))
            for i,document,project in [(100,8,3),(101,9,4),(102,10,3)]:
                c.execute('INSERT INTO document_chunks VALUES (%s,%s,%s,0,%s,8)',(i,document,project,'hiddenmagic'))
            c.execute("CREATE INDEX sparse_content_test_idx ON document_chunks USING gin(to_tsvector('english',content))")
            c.execute('ANALYZE document_chunks')

    def search(self, query, **kwargs):
        with patch.object(db,'connect',side_effect=self.connect):
            return db.hybrid_search_chunks(3,2,query,dense_weight=0,**kwargs)

    def test_summary_alone_cannot_admit_chunks(self):
        self.assertEqual(self.search('nebularsignal'),[])

    def test_single_digit_is_not_dropped(self):
        self.assertEqual(self.search('claim 3 days')[0]['id'],2)

    def test_identifier_boundaries_prevent_prefix_boost(self):
        self.assertEqual(self.search('FR-001 audit logging')[0]['id'],4)

    def test_phrase_order_is_rewarded(self):
        self.assertEqual(self.search('"waiting period"')[0]['id'],6)

    def test_api_path_is_searchable_and_not_prefix_matched(self):
        self.assertEqual(self.search('GET /api/v1/users')[0]['id'],8)

    def test_decimal_value_is_distinct(self):
        self.assertEqual(self.search('billing retry limit 3.5')[0]['id'],10)
        self.assertEqual(self.search('billing retry limit 3')[0]['id'],11)

    def test_underscore_identifier(self):
        self.assertEqual(self.search('user_id unique')[0]['id'],12)

    def test_scope_ready_and_deleted_filters_still_apply(self):
        self.assertEqual(self.search('hiddenmagic'),[])
        self.assertEqual(self.search('claim',document_ids=[8]),[])

    def test_actual_query_can_use_content_gin_index(self):
        recorded=[]
        class Recorder:
            def __enter__(inner):
                inner.connection=self.connect()
                return inner
            def __exit__(inner,*args):return inner.connection.__exit__(*args)
            def execute(inner,sql,params):
                recorded.append((sql,params))
                return inner.connection.execute(sql,params)
            def rollback(inner):inner.connection.rollback()
        with patch.object(db,'connect',side_effect=Recorder):
            db.hybrid_search_chunks(3,2,'claim',dense_weight=0)
        sql,params=recorded[-1]
        with self.connect() as c:
            # Tiny fixture: force index consideration to test eligibility, not production cost.
            c.execute('SET LOCAL enable_seqscan=off')
            plan=c.execute('EXPLAIN (FORMAT JSON) '+sql,params).fetchone()
        self.assertIn('sparse_content_test_idx',json.dumps(plan))


if __name__ == '__main__':unittest.main()
