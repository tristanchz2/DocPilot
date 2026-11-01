"""Run only against a disposable embedding_test database, never application data."""
import os
import unittest
from unittest.mock import patch

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from app import database as db
from app.core.embedding_input import document_embedding_profile as embedding_identity


@unittest.skipUnless(os.getenv('TEST_EMBEDDING_DATABASE_URL'), 'requires isolated PostgreSQL fixture')
class EmbeddingPostgresTests(unittest.TestCase):
    def test_mixed_dimensions_scope_and_atomic_rebuild(self):
        url = os.environ['TEST_EMBEDDING_DATABASE_URL']
        def connect():
            connection = psycopg.connect(url, row_factory=dict_row)
            self.assertEqual(connection.info.dbname, 'embedding_test')
            return connection
        profile = embedding_identity({'embedding_model': 'new'}, 2)
        old = embedding_identity({'embedding_model': 'old'}, 3)
        with connect() as c:
            c.execute('CREATE EXTENSION IF NOT EXISTS vector')
            c.execute('CREATE TABLE projects (id bigint PRIMARY KEY, user_id bigint)')
            c.execute('''CREATE TABLE project_documents (id bigint PRIMARY KEY, project_id bigint,
                         status text, processing_stage text, deleted_at timestamptz,
                         updated_at timestamptz DEFAULT now(), filename text, summary text)''')
            c.execute('''CREATE TABLE document_chunks (id bigint PRIMARY KEY, document_id bigint,
                         project_id bigint, chunk_index integer, content text, token_count integer,
                         embedding vector, embedding_profile jsonb, embedding_status text,
                         summary text, context_header text DEFAULT '', embedding_input_hash text)''')
            c.execute('INSERT INTO projects VALUES (3,2)')
            c.execute("""INSERT INTO project_documents (id,project_id,status,processing_stage,filename)
                         VALUES (7,3,'ready','completed','a.md'), (8,3,'processing','embedding','b.md')""")
            for identifier, document, vector, identity in [
                (11,7,'[1,0]',profile), (12,7,'[1,0,0]',old), (13,7,'[0,1]',None), (14,8,'[1,0]',profile)]:
                c.execute('INSERT INTO document_chunks (id,document_id,project_id,chunk_index,content,token_count,embedding,embedding_profile,embedding_status) VALUES (%s,%s,3,%s,%s,1,%s,%s,%s)',
                          (identifier,document,identifier,'fact',vector,Jsonb(identity),'ready'))
            version = c.execute('SELECT updated_at FROM project_documents WHERE id=7').fetchone()['updated_at']
            chunks = c.execute('SELECT id,content FROM document_chunks WHERE document_id=7 ORDER BY chunk_index,id').fetchall()
        with patch.object(db, 'connect', side_effect=connect):
            info = {}
            rows = db.hybrid_search_chunks(3,2,'fact',[1.,0.], sparse_weight=0,
                                          query_profile=profile, diagnostics=info)
            self.assertEqual([r['id'] for r in rows], [11])
            self.assertEqual(info['index_coverage'], {'total':3,'compatible':1})
            self.assertIn('embedding_reindex_required', info['warnings'])
            self.assertEqual(db.hybrid_search_chunks(3,99,'fact',[1.,0.],
                             sparse_weight=0,query_profile=profile), [])
            db.replace_chunk_embeddings(7,3,2,version,chunks,[[1.,0.]]*3,profile)
            info = {}
            rows = db.hybrid_search_chunks(3,2,'fact',[1.,0.],sparse_weight=0,
                                          query_profile=profile,diagnostics=info)
            self.assertEqual([r['id'] for r in rows], [11,12,13])
            self.assertEqual(info['warnings'], [])
            with self.assertRaisesRegex(RuntimeError,'Document changed'):
                db.replace_chunk_embeddings(7,3,2,version,chunks,[[0.,1.]]*3,profile)
        with connect() as c:
            saved = c.execute('SELECT id,content,embedding::text AS vector FROM document_chunks WHERE document_id=7 ORDER BY id').fetchall()
            self.assertEqual([r['id'] for r in saved],[11,12,13])
            self.assertTrue(all(r['vector']=='[1,0]' and r['content']=='fact' for r in saved))


if __name__ == '__main__':
    unittest.main()
