"""Integration test restricted to a disposable contextual_index_test database."""
import os
import unittest
from unittest.mock import patch
import psycopg
from psycopg.rows import dict_row
from app import database as db
from app.core.embedding_input import document_embedding_profile


@unittest.skipUnless(os.getenv('TEST_CONTEXTUAL_DATABASE_URL'), 'requires disposable PostgreSQL')
class ContextualPostgresTests(unittest.TestCase):
    def test_atomic_replacement_and_context_change(self):
        def connect():
            connection = psycopg.connect(os.environ['TEST_CONTEXTUAL_DATABASE_URL'], row_factory=dict_row)
            self.assertEqual(connection.info.dbname, 'contextual_index_test')
            return connection
        profile = document_embedding_profile({}, 2)
        with connect() as c:
            c.execute('CREATE EXTENSION vector')
            c.execute('CREATE TABLE projects (id bigint PRIMARY KEY, user_id bigint)')
            c.execute('''CREATE TABLE project_documents (id bigint PRIMARY KEY, project_id bigint,
                status text, processing_stage text, updated_at timestamptz DEFAULT now(), deleted_at timestamptz, filename text DEFAULT 'a.md')''')
            c.execute('''CREATE TABLE document_chunks (id bigserial PRIMARY KEY, document_id bigint,
                project_id bigint, chunk_index integer, content text, token_count integer,
                start_index integer, end_index integer, context_header text, summary text,
                embedding vector, embedding_profile jsonb, embedding_status text, embedding_input_hash text)''')
            c.execute('INSERT INTO projects VALUES (3,2)')
            c.execute("INSERT INTO project_documents (id,project_id,status,processing_stage) VALUES (7,3,'ready','completed')")
        chunk = dict(chunk_index=0, content=' body ', token_count=2, start_index=0, end_index=6,
                     summary=' context ', context_header='# Heading', embedding=[1., 0.], embedding_profile=profile)
        with patch.object(db, 'connect', side_effect=connect):
            db.save_document_chunks(7, 3, [chunk, dict(chunk, chunk_index=1)])
            with connect() as c:
                chunks = c.execute('SELECT * FROM document_chunks ORDER BY chunk_index,id').fetchall()
                version = c.execute('SELECT updated_at FROM project_documents WHERE id=7').fetchone()['updated_at']
                c.execute("UPDATE document_chunks SET summary='changed' WHERE chunk_index=1")
            with self.assertRaisesRegex(RuntimeError, 'context changed'):
                db.replace_chunk_embeddings(7, 3, 2, version, chunks, [[0., 1.]] * 2, profile)
            with connect() as c:
                self.assertEqual([r['v'] for r in c.execute('SELECT embedding::text AS v FROM document_chunks').fetchall()], ['[1,0]'] * 2)
                c.execute('UPDATE document_chunks SET summary=%s', (' context ',))
                # Fail the second write after the first succeeds: transaction must roll back both.
                c.execute('ALTER TABLE document_chunks ADD CHECK (chunk_index=0 OR embedding::text <> \'[0,1]\')')
            with self.assertRaises(psycopg.errors.CheckViolation):
                db.replace_chunk_embeddings(7, 3, 2, version, chunks, [[0., 1.]] * 2, profile)
            with connect() as c:
                self.assertEqual([r['v'] for r in c.execute('SELECT embedding::text AS v FROM document_chunks').fetchall()], ['[1,0]'] * 2)
            db.replace_chunk_embeddings(7, 3, 2, version, chunks, [[1., 1.]] * 2, profile)
            groups = db.document_embedding_inventory(7, 2)
            self.assertEqual(groups[0]['chunks'], 2)
            self.assertTrue(groups[0]['input_matches'])
            self.assertEqual(db.document_embedding_inventory(7, 99), [])
            with connect() as c:
                after = c.execute('SELECT * FROM document_chunks ORDER BY chunk_index,id').fetchall()
            for before, saved in zip(chunks, after):
                for field in ('id', 'content', 'summary', 'context_header', 'start_index', 'end_index'):
                    self.assertEqual(before[field], saved[field])
            with self.assertRaisesRegex(RuntimeError, 'Document changed'):
                db.replace_chunk_embeddings(7, 3, 2, version, chunks, [[1., 1.]] * 2, profile)

            # One mixed-dimension row cannot break retrieval of compatible vectors.
            with connect() as c:
                c.execute("UPDATE document_chunks SET embedding='[1,0,0]' WHERE chunk_index=1")
                c.execute("INSERT INTO project_documents (id,project_id,status,processing_stage,deleted_at) VALUES (8,3,'ready','completed',now()), (9,3,'processing','embedding',NULL)")
            for document_id in (8, 9):
                db.save_document_chunks(document_id, 3, [chunk])
            db.save_document_chunks(7, 3, [dict(chunk, chunk_index=2, embedding_profile=None)])
            db.save_document_chunks(7, 3, [dict(chunk, chunk_index=3, embedding_profile=document_embedding_profile({'embedding_model': 'other'}, 2))])
            dense = db.hybrid_search_chunks(3, 2, 'body', [1., 0.], sparse_weight=0, query_profile=profile)
            self.assertEqual([r['id'] for r in dense], [chunks[0]['id']])
            hybrid = db.hybrid_search_chunks(3, 2, 'body', [1., 0.], query_profile=profile, limit=10)
            self.assertEqual(len(hybrid), 4)
            self.assertEqual([r['id'] for r in hybrid if r['dense_rank'] is not None], [chunks[0]['id']])
            self.assertTrue(all(r['document_id'] == 7 for r in hybrid))
            with self.assertRaises(db.RetrievalSearchError):
                db.hybrid_search_chunks(3, 2, 'body', None, sparse_weight=0, query_profile=profile)
