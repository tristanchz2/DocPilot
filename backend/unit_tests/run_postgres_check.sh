#!/bin/sh
set -eu
# Disposable, network-isolated PostgreSQL only. No production service access.
mkdir -p /tmp/rui-pg /tmp/rui-socket
chown postgres:postgres /tmp/rui-pg /tmp/rui-socket
runuser -u postgres -- initdb -D /tmp/rui-pg -A trust >/tmp/init.log
runuser -u postgres -- pg_ctl -D /tmp/rui-pg -l /tmp/server.log -o "-k /tmp/rui-socket -c listen_addresses=''" -w start
trap 'runuser -u postgres -- pg_ctl -D /tmp/rui-pg -m fast -w stop' EXIT
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 -f /research/database/init.sql >/tmp/schema.log
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 <<'SQL'
INSERT INTO users (username,email,password_hash) VALUES ('fixture','fixture@example.invalid','mock-hash');
INSERT INTO projects (user_id,title) VALUES (1,'fixture');
INSERT INTO project_documents (project_id,user_id,filename,storage_key) VALUES (1,1,'old.md','mock-original');
DROP TABLE document_fulltexts;
SQL
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 -f /research/app/fulltext_schema.sql
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 -f /research/app/fulltext_schema.sql
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 <<'SQL'
DO $$ BEGIN
 IF (SELECT count(*) FROM project_documents) <> 1 THEN RAISE EXCEPTION 'old document was changed'; END IF;
 IF (SELECT count(*) FROM document_fulltexts) <> 0 THEN RAISE EXCEPTION 'unexpected backfill'; END IF;
END $$;
INSERT INTO document_fulltexts(document_id,version,markdown,sha256,completeness,tool,source_ranges)
VALUES(1,'v1','full markdown',repeat('a',64),'complete','mock','[{"chunk_index":0,"start":0,"end":13}]');
UPDATE document_fulltexts SET version='v2',markdown='new markdown';
DO $$ BEGIN
 IF (SELECT version FROM document_fulltexts WHERE document_id=1) <> 'v2' THEN RAISE EXCEPTION 'version update failed'; END IF;
END $$;
DELETE FROM project_documents WHERE id=1;
DO $$ BEGIN
 IF EXISTS (SELECT 1 FROM document_fulltexts) THEN RAISE EXCEPTION 'cascade failed'; END IF;
END $$;
SQL
psql -h /tmp/rui-socket -U postgres -v ON_ERROR_STOP=1 -f /research/unit_tests/scope_check.sql
printf 'POSTGRES_MIGRATION_AND_SCOPE_CHECK_PASSED\n'
