"""Generate the actual SQL with fixture-only parameters for an isolated PostgreSQL check."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from unittest.mock import MagicMock, patch
from app import database

connection = MagicMock()
connection.__enter__.return_value = connection
connection.execute.return_value.fetchall.return_value = [{'id': 1}]
with patch.object(database, 'connect', return_value=connection):
    database.hybrid_search_chunks(1, 1, 'fact', [0.0, 1.0], limit=1,
                                  dense_weight=1.0, sparse_weight=0.0, document_ids=[7])
sql, params = connection.execute.call_args.args

def literal(value):
    if isinstance(value, list):
        return 'ARRAY[' + ','.join(str(int(v)) for v in value) + ']'
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return str(value)

pieces = sql.split('%s')
assert len(pieces) == len(params) + 1
expanded = ''.join(part + literal(value) for part, value in zip(pieces, params)) + pieces[-1]
with open('/tmp/scope_check.sql', 'w') as output:
    output.write("""
INSERT INTO project_documents(id, project_id,user_id,filename,storage_key)
OVERRIDING SYSTEM VALUE VALUES (7,1,1,'selected.md','mock-selected'),(8,1,1,'outside.md','mock-outside');
INSERT INTO document_chunks(document_id,project_id,chunk_index,content,token_count,embedding)
VALUES (7,1,0,'selected fact',2,'[1,0]'),(8,1,0,'outside fact',2,'[0,1]');
CREATE TEMP TABLE actual_scope_result AS
""" + expanded + ";\n")
    output.write("""
DO $$ BEGIN
 IF (SELECT count(*) FROM actual_scope_result) <> 1 THEN RAISE EXCEPTION 'wrong result count'; END IF;
 IF (SELECT document_id FROM actual_scope_result) <> 7 THEN RAISE EXCEPTION 'Top-K ran before file scope'; END IF;
END $$;
""")
print('ACTUAL_SCOPE_SQL_GENERATED')
