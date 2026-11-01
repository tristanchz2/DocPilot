"""Facade dependency binding and cross-domain transaction regression checks."""
import unittest
from unittest.mock import MagicMock, patch

from app import database as db
from app.repositories import documents, document_chunks, embedding_index


class DocumentRepositoryTests(unittest.TestCase):
    def test_facade_binds_current_connection_factory(self):
        # Existing test/instrumentation overrides must work after module import.
        with patch.object(db, 'connect') as connect, patch.object(documents, 'get_project_document', return_value={'id': 7}) as get:
            self.assertEqual(db.get_project_document(7, 2), {'id': 7})
        get.assert_called_once_with(7, 2, connection_factory=connect)

    def test_delete_hooks_receive_the_same_transaction(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = {'id': 7, 'project_id': 3}
        with patch.object(db, 'connect', return_value=connection), \
             patch.object(db, '_prune_ungrounded_study_data') as prune, \
             patch.object(db, '_apply_decisions') as decisions:
            result = db.delete_project_document(7, 2, delete_rules=True)
        prune.assert_called_once_with(connection, 3)
        decisions.assert_called_once_with(connection, 3)
        self.assertTrue(result['deleted_rules'])
        self.assertFalse(result['deleted_frs'])
        connection.__exit__.assert_called_once_with(None, None, None)

    def test_delete_hook_failure_exits_transaction_as_failure(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        connection.execute.return_value.fetchone.return_value = {'id': 7, 'project_id': 3}
        error = RuntimeError('cleanup failed')
        with patch.object(db, 'connect', return_value=connection), \
             patch.object(db, '_prune_ungrounded_study_data', side_effect=error), \
             patch.object(db, '_apply_decisions') as decisions:
            with self.assertRaisesRegex(RuntimeError, 'cleanup failed'):
                db.delete_project_document(7, 2)
        decisions.assert_not_called()
        self.assertIs(connection.__exit__.call_args.args[1], error)

    def test_invalid_chunk_batch_does_not_open_connection(self):
        connect = MagicMock()
        with self.assertRaises(ValueError):
            document_chunks.save_document_chunks(7, 3, [{'embedding': [1., 0.]}, {'embedding': [1.]}], connection_factory=connect)
        connect.assert_not_called()

    def test_index_facade_preserves_snapshot_and_profile(self):
        chunks, vectors, profile = [{'id': 11}], [[1., 0.]], {'dimension': 2}
        with patch.object(db, 'connect') as connect, patch.object(embedding_index, 'replace_chunk_embeddings') as replace:
            db.replace_chunk_embeddings(7, 3, 2, 'version', chunks, vectors, profile)
        replace.assert_called_once_with(7, 3, 2, 'version', chunks, vectors, profile, connection_factory=connect)
