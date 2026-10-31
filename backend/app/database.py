import os
import re
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from .core.document_chat import feature_enabled

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb


def connect() -> psycopg.Connection:
    url = os.environ.get(
        "DATABASE_URL",
        f"postgresql://elec5623:change-me-for-local-development@localhost:{os.environ.get('DB_PORT', '5433')}/elec5623",
    )
    from .services.llm.cancellable_chat_service import CURRENT_TRANSPORT
    transport = CURRENT_TRANSPORT.get()
    kwargs = {'row_factory': dict_row}
    if transport is not None:
        if transport.stopped.is_set():
            raise RuntimeError('Document chat was cancelled.')
        # Bound connection startup and query waits in cancellable Chat workers only.
        kwargs.update(connect_timeout=2, options='-c statement_timeout=5000')
    def open_connection(target):
        connection = psycopg.connect(target, **kwargs)
        if transport is not None:
            transport.register_connection(connection)
        return connection
    try:
        return open_connection(url)
    except psycopg.OperationalError:
        if "@db:" in url or "@db/" in url:
            port = os.environ.get("DB_PORT", "5433")
            local_url = url.replace("@db:5432", f"@localhost:{port}").replace("@db/", f"@localhost:{port}/")
            return open_connection(local_url)
        raise


def initialize_database() -> None:
    with connect() as connection:
        connection.autocommit = True
        try:
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        except Exception:
            pass
        connection.autocommit = False
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                username TEXT NOT NULL DEFAULT '',
                email VARCHAR(320),
                password_hash TEXT NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                is_verified BOOLEAN NOT NULL DEFAULT TRUE,
                phone VARCHAR(30),
                birthday DATE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique ON users (lower(email)) WHERE email IS NOT NULL")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS auth_tokens (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash CHAR(64) NOT NULL UNIQUE,
                purpose VARCHAR(30) NOT NULL,
                expires_at TIMESTAMPTZ NOT NULL,
                used_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) NOT NULL,
                expert VARCHAR(20) NOT NULL DEFAULT 'basic',
                is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
                is_archived BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "ALTER TABLE projects ADD COLUMN IF NOT EXISTS expert VARCHAR(20) NOT NULL DEFAULT 'basic'"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS projects_user_updated_idx ON projects (user_id, updated_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS collections (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS collections_user_updated_idx ON collections (user_id, updated_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS collection_projects (
                collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (collection_id, project_id)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_settings (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                embedding_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
                embedding_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
                embedding_model VARCHAR(100) NOT NULL DEFAULT 'nomic-embed-text',
                embedding_dimension INT NOT NULL DEFAULT 768,
                embedding_api_key TEXT NOT NULL DEFAULT '',
                chat_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
                chat_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
                chat_model VARCHAR(100) NOT NULL DEFAULT 'llama3.2',
                chat_api_key TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS user_preprocessor_settings (
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                file_type VARCHAR(30) NOT NULL,
                tool VARCHAR(50) NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (user_id, file_type)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS project_documents (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                filename VARCHAR(255) NOT NULL,
                file_size BIGINT NOT NULL DEFAULT 0,
                content_type VARCHAR(100) NOT NULL DEFAULT 'text/markdown',
                storage_key TEXT NOT NULL,
                total_chunks INT NOT NULL DEFAULT 0,
                status VARCHAR(50) NOT NULL DEFAULT 'ready',
                processing_stage VARCHAR(50) NOT NULL DEFAULT 'completed',
                error_message TEXT,
                summary TEXT,
                category VARCHAR(20) NOT NULL DEFAULT 'requirements' CHECK (category IN ('requirements', 'supporting')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS project_documents_project_idx ON project_documents (project_id, created_at DESC)"
        )
        # Which upload channel the document came from. A 'supporting' document (policy,
        # interface, API description) never defines functional requirements; see
        # requirement_service.extract_requirements.
        connection.execute("ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS category VARCHAR(20) NOT NULL DEFAULT 'requirements'")
        # Deleting a document is a soft delete: the row survives so requirements can keep
        # pointing at the document they came from, while the file and its chunks go away.
        connection.execute("ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ")
        connection.execute("ALTER TABLE project_documents DROP COLUMN IF EXISTS scope")
        connection.execute("ALTER TABLE project_documents DROP COLUMN IF EXISTS role")
        try:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
                    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    chunk_index INT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INT NOT NULL DEFAULT 0,
                    start_index INT,
                    end_index INT,
                    context_header TEXT NOT NULL DEFAULT '',
                    embedding vector,
                    summary TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        except Exception:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS document_chunks (
                    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
                    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    chunk_index INT NOT NULL,
                    content TEXT NOT NULL,
                    token_count INT NOT NULL DEFAULT 0,
                    start_index INT,
                    end_index INT,
                    context_header TEXT NOT NULL DEFAULT '',
                    embedding TEXT,
                    summary TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
        connection.execute("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS start_index INT")
        connection.execute("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS end_index INT")
        connection.execute("ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS context_header TEXT NOT NULL DEFAULT ''")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS document_chunks_document_idx ON document_chunks (document_id, chunk_index)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS document_chunks_project_idx ON document_chunks (project_id)"
        )
        try:
            connection.execute(
                "CREATE INDEX IF NOT EXISTS document_chunks_content_tsv_idx ON document_chunks USING gin(to_tsvector('english', content))"
            )
        except Exception:
            pass
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS concepts (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name VARCHAR(80) NOT NULL,
                name_key VARCHAR(120) NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                embedding vector,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (project_id, name_key)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS concept_chunks (
                concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
                chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
                document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
                PRIMARY KEY (concept_id, chunk_id)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS concept_chunks_document_idx ON concept_chunks (document_id)"
        )
        connection.execute("CREATE INDEX IF NOT EXISTS concept_chunks_chunk_idx ON concept_chunks (chunk_id)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS concept_topics (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                name VARCHAR(80) NOT NULL,
                position INT NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "ALTER TABLE concepts ADD COLUMN IF NOT EXISTS topic_id BIGINT REFERENCES concept_topics(id) ON DELETE SET NULL"
        )
        connection.execute(
            "ALTER TABLE concepts ADD COLUMN IF NOT EXISTS parent_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL"
        )
        connection.execute("ALTER TABLE concepts ADD COLUMN IF NOT EXISTS position INT NOT NULL DEFAULT 0")
        connection.execute("CREATE INDEX IF NOT EXISTS concepts_topic_idx ON concepts (topic_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS concepts_parent_idx ON concepts (parent_id)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS study_items (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
                kind VARCHAR(20) NOT NULL CHECK (kind IN ('flashcard', 'quiz')),
                payload JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS study_items_project_idx ON study_items (project_id, kind, created_at)"
        )
        connection.execute("CREATE INDEX IF NOT EXISTS study_items_concept_idx ON study_items (concept_id)")
        connection.execute("ALTER TABLE study_items ADD COLUMN IF NOT EXISTS starred BOOLEAN NOT NULL DEFAULT FALSE")
        connection.execute("ALTER TABLE study_items ADD COLUMN IF NOT EXISTS mistake BOOLEAN NOT NULL DEFAULT FALSE")
        connection.execute("ALTER TABLE study_items ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMPTZ")
        connection.execute("""CREATE TABLE IF NOT EXISTS study_review_events (
            id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            item_id BIGINT REFERENCES study_items(id) ON DELETE SET NULL,
            question TEXT NOT NULL,
            concept_name TEXT NOT NULL,
            reviewed BOOLEAN NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        connection.execute("CREATE INDEX IF NOT EXISTS study_review_events_scope_idx ON study_review_events(project_id,user_id,id DESC)")
        connection.execute("ALTER TABLE study_items ADD COLUMN IF NOT EXISTS verified BOOLEAN NOT NULL DEFAULT FALSE")
        connection.execute("ALTER TABLE study_items ADD COLUMN IF NOT EXISTS verification TEXT NOT NULL DEFAULT ''")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS concept_reviews (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                text TEXT NOT NULL,
                based_on INT NOT NULL DEFAULT 0,
                wrong_count INT NOT NULL DEFAULT 0,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS concept_reviews_concept_idx ON concept_reviews (concept_id, created_at DESC)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS study_item_sources (
                item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
                chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
                PRIMARY KEY (item_id, chunk_id)
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS study_item_sources_chunk_idx ON study_item_sources (chunk_id)")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS study_attempts (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                correct BOOLEAN NOT NULL,
                response JSONB NOT NULL DEFAULT '{}'::jsonb,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS study_attempts_item_idx ON study_attempts (item_id, created_at)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirements (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                document_id BIGINT REFERENCES project_documents(id) ON DELETE CASCADE,
                source VARCHAR(20) NOT NULL DEFAULT 'document' CHECK (source IN ('document', 'note', 'manual', 'import')),
                status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded')),
                superseded_by BIGINT REFERENCES requirements(id) ON DELETE SET NULL,
                code VARCHAR(40) NOT NULL DEFAULT '',
                title VARCHAR(120) NOT NULL,
                text TEXT NOT NULL,
                kind VARCHAR(20) NOT NULL CHECK (kind IN ('functional', 'non_functional', 'business_rule', 'constraint', 'other')),
                priority VARCHAR(20) NOT NULL DEFAULT '',
                feature VARCHAR(80) NOT NULL DEFAULT '',
                position INT NOT NULL DEFAULT 0,
                embedding vector,
                analysed_at TIMESTAMPTZ,
                confirmed_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assessments (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) NOT NULL DEFAULT '',
                source VARCHAR(20) NOT NULL DEFAULT 'builder' CHECK (source IN ('builder', 'template')),
                template_name VARCHAR(255) NOT NULL DEFAULT '',
                blueprint JSONB NOT NULL,
                duration_minutes INT NOT NULL DEFAULT 0,
                status VARCHAR(20) NOT NULL DEFAULT 'generating' CHECK (status IN ('generating', 'ready', 'failed')),
                error_message TEXT NOT NULL DEFAULT '',
                dropped INT NOT NULL DEFAULT 0,
                checked BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS requirements_project_idx ON requirements (project_id, document_id, position)"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirement_chunks (
                requirement_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
                PRIMARY KEY (requirement_id, chunk_id)
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS requirement_chunks_chunk_idx ON requirement_chunks (chunk_id)")
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS analysed_at TIMESTAMPTZ")
        connection.execute("ALTER TABLE requirements ALTER COLUMN document_id DROP NOT NULL")
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'document'")
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS status VARCHAR(20) NOT NULL DEFAULT 'active'")
        # Functional requirements are drafted from documents and must be confirmed before
        # they are matched or retrieved; rules (and notes) are trusted on insert.
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS confirmed_at TIMESTAMPTZ")
        connection.execute("ALTER TABLE requirements DROP CONSTRAINT IF EXISTS requirements_source_check")
        connection.execute(
            "ALTER TABLE requirements ADD CONSTRAINT requirements_source_check "
            "CHECK (source IN ('document', 'note', 'manual', 'import'))"
        )
        connection.execute(
            "UPDATE requirements SET confirmed_at = created_at WHERE confirmed_at IS NULL "
            "AND source IN ('document', 'note') AND kind <> 'functional'"
        )
        connection.execute(
            "ALTER TABLE requirements ADD COLUMN IF NOT EXISTS superseded_by BIGINT REFERENCES requirements(id) ON DELETE SET NULL"
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirement_links (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                source_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                target_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                relation VARCHAR(20) NOT NULL CHECK (relation IN ('duplicate', 'refinement', 'contradiction')),
                kind VARCHAR(20) NOT NULL DEFAULT 'rule' CHECK (kind IN ('rule', 'fr_rule')),
                origin VARCHAR(20) NOT NULL DEFAULT 'model' CHECK (origin IN ('model', 'deterministic')),
                explanation TEXT NOT NULL DEFAULT '',
                needs_reconcile BOOLEAN NOT NULL DEFAULT FALSE,
                resolution VARCHAR(20) NOT NULL DEFAULT '',
                resolution_note TEXT NOT NULL DEFAULT '',
                resolved_at TIMESTAMPTZ,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (source_id, target_id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS assessments_project_idx
                ON assessments (project_id, created_at DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assessment_questions (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
                position INT NOT NULL,
                section INT NOT NULL,
                kind VARCHAR(20) NOT NULL CHECK (kind IN ('mcq', 'true_false', 'short', 'long')),
                marks INT NOT NULL DEFAULT 1,
                concept_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL,
                payload JSONB NOT NULL,
                sources JSONB NOT NULL DEFAULT '[]'::jsonb,
                verified BOOLEAN NOT NULL DEFAULT FALSE,
                verification TEXT NOT NULL DEFAULT ''
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS requirement_links_project_idx ON requirement_links (project_id, relation)"
        )
        connection.execute("CREATE INDEX IF NOT EXISTS requirement_links_target_idx ON requirement_links (target_id)")
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS resolution VARCHAR(20) NOT NULL DEFAULT ''")
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS resolution_note TEXT NOT NULL DEFAULT ''")
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS resolved_at TIMESTAMPTZ")
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS needs_reconcile BOOLEAN NOT NULL DEFAULT FALSE")
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS kind VARCHAR(20) NOT NULL DEFAULT 'rule'")
        connection.execute("ALTER TABLE requirement_links DROP CONSTRAINT IF EXISTS requirement_links_kind_check")
        connection.execute(
            "ALTER TABLE requirement_links ADD CONSTRAINT requirement_links_kind_check CHECK (kind IN ('rule', 'fr_rule'))"
        )
        connection.execute("ALTER TABLE requirement_links ADD COLUMN IF NOT EXISTS origin VARCHAR(20) NOT NULL DEFAULT 'model'")
        connection.execute("ALTER TABLE requirement_links DROP CONSTRAINT IF EXISTS requirement_links_origin_check")
        connection.execute(
            "ALTER TABLE requirement_links ADD CONSTRAINT requirement_links_origin_check CHECK (origin IN ('model', 'deterministic'))"
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS assessment_questions_assessment_idx
                ON assessment_questions (assessment_id, position)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS assessment_attempts (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                deadline TIMESTAMPTZ,
                submitted_at TIMESTAMPTZ,
                answers JSONB NOT NULL DEFAULT '{}'::jsonb,
                marking JSONB NOT NULL DEFAULT '{}'::jsonb,
                score NUMERIC(8,2),
                total INT NOT NULL DEFAULT 0,
                late BOOLEAN NOT NULL DEFAULT FALSE,
                marking_error TEXT NOT NULL DEFAULT '',
                status VARCHAR(20) NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'submitted', 'marked'))
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS assessment_attempts_assessment_idx
                ON assessment_attempts (assessment_id, started_at DESC);
            """
        )
        connection.execute("""CREATE TABLE IF NOT EXISTS mistake_review_status (
            project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            source TEXT NOT NULL CHECK(source IN ('flashcard','quiz','assessment')),
            attempt_id BIGINT NOT NULL,
            question_id BIGINT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('not_reviewed','in_progress','reviewed')),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(project_id,user_id,source,attempt_id,question_id)
        )""")
        # FR -> rule edges (business rules, non-functional requirements, constraints).
        # Independent from requirement_links because the relation semantics differ.
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS rule_checked_at TIMESTAMPTZ")
        connection.execute("ALTER TABLE requirements ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirement_rules (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                fr_id BIGINT REFERENCES requirements(id) ON DELETE CASCADE,
                rule_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                scope VARCHAR(10) NOT NULL DEFAULT 'fr' CHECK (scope IN ('fr', 'global')),
                strength VARCHAR(10) NOT NULL DEFAULT 'related' CHECK (strength IN ('must', 'should', 'related')),
                rationale TEXT NOT NULL DEFAULT '',
                origin VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (origin IN ('auto', 'user')),
                status VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'dismissed')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (fr_id, rule_id)
            )
            """
        )
        connection.execute("CREATE INDEX IF NOT EXISTS requirement_rules_fr_idx ON requirement_rules (project_id, fr_id)")
        connection.execute("CREATE INDEX IF NOT EXISTS requirement_rules_rule_idx ON requirement_rules (project_id, rule_id)")
        connection.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS requirement_rules_global_unique ON requirement_rules (project_id, rule_id) WHERE scope = 'global'"
        )
        # A project-wide rule is stored once, so switching it off for one FR needs its own
        # override row. Presence of a dismissed row means "ignore this global rule here".
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirement_rule_overrides (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                fr_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                rule_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                status VARCHAR(10) NOT NULL DEFAULT 'dismissed' CHECK (status IN ('active', 'dismissed')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (fr_id, rule_id)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS requirement_rule_overrides_fr_idx ON requirement_rule_overrides (project_id, fr_id)"
        )
        # Approximate-nearest-neighbour index for requirement embeddings. pgvector only
        # indexes columns with fixed dimensions, so this is a no-op until the column is
        # declared as vector(n); guarded so an undimensioned column never blocks startup.
        try:
            with connection.transaction():
                connection.execute(
                    "CREATE INDEX IF NOT EXISTS requirements_embedding_idx ON requirements USING hnsw (embedding vector_cosine_ops)"
                )
        except Exception:
            pass

        if feature_enabled("DOCUMENT_FULLTEXT_ENABLED") or feature_enabled("DOCUMENT_FULLTEXT_CHAT_ENABLED"):
            connection.execute(Path(__file__).with_name("fulltext_schema.sql").read_text())


def find_user_by_id(user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT id, username, email, phone, birthday, is_active, is_verified
               FROM users WHERE id = %s""",
            (user_id,),
        ).fetchone()


def find_user_by_email(email: str) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT id, username, email, phone, birthday, password_hash, is_active, is_verified
               FROM users WHERE lower(email) = lower(%s)""",
            (email,),
        ).fetchone()


def create_user(username: str, email: str, password_hash: str) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO users (username, email, password_hash, is_verified)
               VALUES (%s, lower(%s), %s, TRUE)
               RETURNING id, username, email, phone, birthday, is_active, is_verified""",
            (username, email, password_hash),
        ).fetchone()


def update_profile(user_id: int, username: str, phone: str | None, birthday) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE users
               SET username = %s, phone = %s, birthday = %s, updated_at = CURRENT_TIMESTAMP
               WHERE id = %s
               RETURNING id, username, email, phone, birthday, is_active, is_verified""",
            (username, phone, birthday, user_id),
        ).fetchone()


def verify_user(user_id: int) -> None:
    with connect() as connection:
        connection.execute("UPDATE users SET is_verified = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = %s", (user_id,))


def update_password(user_id: int, password_hash: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE users SET password_hash = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (password_hash, user_id),
        )


PROJECT_COLUMNS = "id, title, expert, is_pinned, is_archived, created_at, updated_at"


def list_projects(user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            f"""SELECT {PROJECT_COLUMNS}
                FROM projects
                WHERE user_id = %s
                ORDER BY is_pinned DESC, updated_at DESC, id DESC""",
            (user_id,),
        ).fetchall()


def find_project_by_id(project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""SELECT {PROJECT_COLUMNS}
                FROM projects
                WHERE id = %s AND user_id = %s""",
            (project_id, user_id),
        ).fetchone()


def create_project(user_id: int, title: str, expert: str = "basic") -> dict:
    with connect() as connection:
        return connection.execute(
            f"""INSERT INTO projects (user_id, title, expert)
                VALUES (%s, %s, %s)
                RETURNING {PROJECT_COLUMNS}""",
            (user_id, title, expert),
        ).fetchone()


def update_project(
    project_id: int,
    user_id: int,
    title: str | None,
    is_pinned: bool | None,
    is_archived: bool | None,
    expert: str | None = None,
) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""UPDATE projects
                SET title = COALESCE(%s, title),
                    is_pinned = COALESCE(%s, is_pinned),
                    is_archived = COALESCE(%s, is_archived),
                    expert = COALESCE(%s, expert),
                    updated_at = CURRENT_TIMESTAMP
                WHERE id = %s AND user_id = %s
                RETURNING {PROJECT_COLUMNS}""",
            (title, is_pinned, is_archived, expert, project_id, user_id),
        ).fetchone()


def delete_project(project_id: int, user_id: int) -> bool:
    with connect() as connection:
        deleted = connection.execute(
            "DELETE FROM projects WHERE id = %s AND user_id = %s RETURNING id",
            (project_id, user_id),
        ).fetchone()
        return deleted is not None


COLLECTION_COLUMNS = """c.id, c.title, c.created_at, c.updated_at,
       COALESCE(ARRAY_AGG(cp.project_id ORDER BY cp.added_at DESC)
                FILTER (WHERE cp.project_id IS NOT NULL), '{}') AS project_ids"""


def list_collections(user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            f"""SELECT {COLLECTION_COLUMNS}
                FROM collections c
                LEFT JOIN collection_projects cp ON cp.collection_id = c.id
                WHERE c.user_id = %s
                GROUP BY c.id
                ORDER BY c.updated_at DESC, c.id DESC""",
            (user_id,),
        ).fetchall()


def find_collection_by_id(collection_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""SELECT {COLLECTION_COLUMNS}
                FROM collections c
                LEFT JOIN collection_projects cp ON cp.collection_id = c.id
                WHERE c.id = %s AND c.user_id = %s
                GROUP BY c.id""",
            (collection_id, user_id),
        ).fetchone()


def create_collection(user_id: int, title: str) -> dict:
    with connect() as connection:
        collection = connection.execute(
            """INSERT INTO collections (user_id, title)
               VALUES (%s, %s)
               RETURNING id, title, created_at, updated_at""",
            (user_id, title),
        ).fetchone()
    return {**collection, "project_ids": []}


def update_collection(collection_id: int, user_id: int, title: str | None) -> dict | None:
    with connect() as connection:
        updated = connection.execute(
            """UPDATE collections
               SET title = COALESCE(%s, title), updated_at = CURRENT_TIMESTAMP
               WHERE id = %s AND user_id = %s
               RETURNING id""",
            (title, collection_id, user_id),
        ).fetchone()
    return find_collection_by_id(collection_id, user_id) if updated else None


def delete_collection(collection_id: int, user_id: int) -> bool:
    with connect() as connection:
        deleted = connection.execute(
            "DELETE FROM collections WHERE id = %s AND user_id = %s RETURNING id",
            (collection_id, user_id),
        ).fetchone()
        return deleted is not None


def add_project_to_collection(collection_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        owned = connection.execute(
            """SELECT 1 FROM collections c
               JOIN projects p ON p.user_id = c.user_id
               WHERE c.id = %s AND p.id = %s AND c.user_id = %s""",
            (collection_id, project_id, user_id),
        ).fetchone()
        if not owned:
            return False
        connection.execute(
            """INSERT INTO collection_projects (collection_id, project_id)
               VALUES (%s, %s) ON CONFLICT DO NOTHING""",
            (collection_id, project_id),
        )
        connection.execute(
            "UPDATE collections SET updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (collection_id,),
        )
        return True


def remove_project_from_collection(collection_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        owned = connection.execute(
            "SELECT 1 FROM collections WHERE id = %s AND user_id = %s",
            (collection_id, user_id),
        ).fetchone()
        if not owned:
            return False
        connection.execute(
            "DELETE FROM collection_projects WHERE collection_id = %s AND project_id = %s",
            (collection_id, project_id),
        )
        connection.execute(
            "UPDATE collections SET updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (collection_id,),
        )
        return True


def get_user_settings(user_id: int) -> dict:
    with connect() as connection:
        row = connection.execute(
            """SELECT user_id, embedding_provider, embedding_base_url, embedding_model,
                      embedding_dimension, embedding_api_key, chat_provider, chat_base_url,
                      chat_model, chat_api_key, created_at, updated_at
               FROM user_settings WHERE user_id = %s""",
            (user_id,),
        ).fetchone()
        if not row:
            row = connection.execute(
                """INSERT INTO user_settings (user_id)
                   VALUES (%s)
                   ON CONFLICT (user_id) DO UPDATE SET updated_at = CURRENT_TIMESTAMP
                   RETURNING user_id, embedding_provider, embedding_base_url, embedding_model,
                             embedding_dimension, embedding_api_key, chat_provider, chat_base_url,
                             chat_model, chat_api_key, created_at, updated_at""",
                (user_id,),
            ).fetchone()
        return row


def update_user_settings(
    user_id: int,
    embedding_provider: str,
    embedding_base_url: str,
    embedding_model: str,
    embedding_dimension: int,
    embedding_api_key: str = "",
    chat_provider: str = "ollama",
    chat_base_url: str = "http://localhost:11434",
    chat_model: str = "llama3.2",
    chat_api_key: str = "",
) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO user_settings (
                   user_id, embedding_provider, embedding_base_url, embedding_model,
                   embedding_dimension, embedding_api_key, chat_provider, chat_base_url,
                   chat_model, chat_api_key, updated_at
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
               ON CONFLICT (user_id) DO UPDATE SET
                   embedding_provider = EXCLUDED.embedding_provider,
                   embedding_base_url = EXCLUDED.embedding_base_url,
                   embedding_model = EXCLUDED.embedding_model,
                   embedding_dimension = EXCLUDED.embedding_dimension,
                   embedding_api_key = EXCLUDED.embedding_api_key,
                   chat_provider = EXCLUDED.chat_provider,
                   chat_base_url = EXCLUDED.chat_base_url,
                   chat_model = EXCLUDED.chat_model,
                   chat_api_key = EXCLUDED.chat_api_key,
                   updated_at = CURRENT_TIMESTAMP
               RETURNING user_id, embedding_provider, embedding_base_url, embedding_model,
                         embedding_dimension, embedding_api_key, chat_provider, chat_base_url,
                         chat_model, chat_api_key, created_at, updated_at""",
            (
                user_id,
                embedding_provider,
                embedding_base_url,
                embedding_model,
                embedding_dimension,
                embedding_api_key,
                chat_provider,
                chat_base_url,
                chat_model,
                chat_api_key,
            ),
        ).fetchone()


def get_preprocessor_choices(user_id: int) -> dict[str, str]:
    with connect() as connection:
        rows = connection.execute(
            "SELECT file_type, tool FROM user_preprocessor_settings WHERE user_id = %s",
            (user_id,),
        ).fetchall()
        return {row["file_type"]: row["tool"] for row in rows}


def set_preprocessor_choice(user_id: int, file_type: str, tool: str) -> None:
    with connect() as connection:
        connection.execute(
            """INSERT INTO user_preprocessor_settings (user_id, file_type, tool)
               VALUES (%s, %s, %s)
               ON CONFLICT (user_id, file_type) DO UPDATE SET
                   tool = EXCLUDED.tool,
                   updated_at = CURRENT_TIMESTAMP""",
            (user_id, file_type, tool),
        )


def create_project_document(
    project_id: int,
    user_id: int,
    filename: str,
    file_size: int,
    content_type: str,
    storage_key: str,
    total_chunks: int = 0,
    status: str = "ready",
    processing_stage: str = "completed",
    error_message: str | None = None,
    summary: str | None = None,
    category: str = "requirements",
) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO project_documents (
                   project_id, user_id, filename, file_size, content_type,
                   storage_key, total_chunks, status, processing_stage, error_message, summary, category
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, project_id, user_id, filename, file_size, content_type,
                         storage_key, total_chunks, status, processing_stage, error_message,
                         summary, category, created_at, updated_at""",
            (
                project_id,
                user_id,
                filename,
                file_size,
                content_type,
                storage_key,
                total_chunks,
                status,
                processing_stage,
                error_message,
                summary,
                category,
            ),
        ).fetchone()


def list_project_documents(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.file_size,
                      d.content_type, d.storage_key, d.total_chunks, d.status,
                      d.processing_stage, d.error_message, d.summary, d.category, d.deleted_at, d.created_at, d.updated_at
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = %s AND p.user_id = %s AND d.deleted_at IS NULL
               ORDER BY d.created_at ASC""",
            (project_id, user_id),
        ).fetchall()


def get_project_document(document_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.file_size,
                      d.content_type, d.storage_key, d.total_chunks, d.status,
                      d.processing_stage, d.error_message, d.summary, d.category, d.deleted_at, d.created_at, d.updated_at
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s AND d.deleted_at IS NULL""",
            (document_id, user_id),
        ).fetchone()


def update_project_document_status(
    document_id: int,
    total_chunks: int,
    status: str,
    processing_stage: str | None = None,
    error_message: str | None = None,
    summary: str | None = None,
) -> dict | None:
    with connect() as connection:
        updates = ["total_chunks = %s", "status = %s", "updated_at = CURRENT_TIMESTAMP"]
        params = [total_chunks, status]

        if processing_stage is not None:
            updates.append("processing_stage = %s")
            params.append(processing_stage)

        if error_message is not None:
            updates.append("error_message = %s")
            params.append(error_message)

        if summary is not None:
            updates.append("summary = %s")
            params.append(summary)

        params.append(document_id)
        sql = f"""UPDATE project_documents
                  SET {', '.join(updates)}
                  WHERE id = %s
                  RETURNING id, project_id, user_id, filename, file_size, content_type,
                            storage_key, total_chunks, status, processing_stage, error_message,
                            summary, category, created_at, updated_at"""
        return connection.execute(sql, tuple(params)).fetchone()


def fail_unfinished_documents(error_message: str, document_id: int | None = None) -> list[int]:
    sql = """UPDATE project_documents
             SET status = 'failed', error_message = %s, updated_at = CURRENT_TIMESTAMP
             WHERE status = 'processing'"""
    params: list = [error_message]
    if document_id is not None:
        sql += " AND id = %s"
        params.append(document_id)
    with connect() as connection:
        rows = connection.execute(sql + " RETURNING id", tuple(params)).fetchall()
    return [row["id"] for row in rows]


def restart_failed_document(document_id: int) -> dict | None:
    with connect() as connection:
        document = connection.execute(
            """UPDATE project_documents
               SET status = 'processing', processing_stage = 'preprocessing', error_message = NULL,
                   summary = NULL, total_chunks = 0, updated_at = CURRENT_TIMESTAMP
               WHERE id = %s AND status = 'failed'
               RETURNING id, project_id, user_id, filename, file_size, content_type,
                         storage_key, total_chunks, status, processing_stage, error_message,
                         summary, category, created_at, updated_at""",
            (document_id,),
        ).fetchone()
        if document:
            connection.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))
            connection.execute("DELETE FROM requirements WHERE document_id = %s", (document_id,))
            if connection.execute("SELECT to_regclass('document_fulltexts') AS name").fetchone()["name"]:
                connection.execute("DELETE FROM document_fulltexts WHERE document_id = %s", (document_id,))
        return document


def delete_project_document(
    document_id: int,
    user_id: int,
    delete_rules: bool = False,
    delete_frs: bool = False,
) -> dict | None:
    """Soft-delete a document, optionally taking its requirements with it.

    The row stays behind (marked with ``deleted_at``) so anything the user chose to
    keep still knows which document it came from. The file and its chunks are gone
    either way, so the requirements can no longer be re-derived.
    """
    with connect() as connection:
        doc = connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.storage_key
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s AND d.deleted_at IS NULL""",
            (document_id, user_id),
        ).fetchone()
        if not doc:
            return None
        _lock_project(connection, doc["project_id"])
        # Functional requirements (FR drafts and confirmed FRs) and rules (everything
        # else) are deleted only when the user asks for it. Rule edges cascade with the
        # rules; a dismissed edge has nothing left to point at.
        if delete_rules:
            connection.execute(
                "DELETE FROM requirements WHERE document_id = %s AND kind <> 'functional'",
                (document_id,),
            )
        if delete_frs:
            connection.execute(
                "DELETE FROM requirements WHERE document_id = %s AND kind = 'functional'",
                (document_id,),
            )
        connection.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))
        connection.execute(
            """UPDATE project_documents
               SET deleted_at = CURRENT_TIMESTAMP, status = 'deleted', updated_at = CURRENT_TIMESTAMP
               WHERE id = %s""",
            (document_id,),
        )
        _prune_ungrounded_study_data(connection, doc["project_id"])
        _apply_decisions(connection, doc["project_id"])
        doc["deleted_rules"] = delete_rules
        doc["deleted_frs"] = delete_frs
        return doc


def save_document_chunks(
    document_id: int,
    project_id: int,
    chunks: list[dict],
) -> list[int]:
    if not chunks:
        return []
    chunk_ids = []
    with connect() as connection:
        for chunk in chunks:
            chunk_index = chunk.get("chunk_index", 0)
            content = chunk.get("content", "")
            token_count = chunk.get("token_count", 0)
            start_index = chunk.get("start_index")
            end_index = chunk.get("end_index")
            context_header = chunk.get("context_header") or ""
            embedding = chunk.get("embedding")
            summary = chunk.get("summary")

            if embedding and isinstance(embedding, list):
                vec_str = f"[{','.join(str(float(x)) for x in embedding)}]"
            else:
                vec_str = None

            row = connection.execute(
                """INSERT INTO document_chunks (
                       document_id, project_id, chunk_index, content, token_count,
                       start_index, end_index, context_header, embedding, summary
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (
                    document_id,
                    project_id,
                    chunk_index,
                    content,
                    token_count,
                    start_index,
                    end_index,
                    context_header,
                    vec_str,
                    summary,
                ),
            ).fetchone()
            chunk_ids.append(row["id"])
    return chunk_ids


def _vector_literal(embedding) -> str | None:
    if embedding and isinstance(embedding, list):
        return f"[{','.join(str(float(x)) for x in embedding)}]"
    return None


def _lock_project(connection, project_id: int) -> None:
    connection.execute("SELECT pg_advisory_xact_lock(%s)", (project_id,))


@contextmanager
def project_transaction(project_id: int):
    with connect() as connection:
        _lock_project(connection, project_id)
        yield connection


def _apply_decisions(connection, project_id: int) -> None:
    connection.execute("UPDATE requirements SET status = 'active', superseded_by = NULL WHERE project_id = %s", (project_id,))
    connection.execute(
        """UPDATE requirements r SET status = 'superseded', superseded_by = l.source_id
           FROM requirement_links l
           WHERE l.project_id = %s AND l.kind = 'rule' AND l.resolution = 'keep_source' AND r.id = l.target_id""",
        (project_id,),
    )
    connection.execute(
        """UPDATE requirements r SET status = 'superseded', superseded_by = l.target_id
           FROM requirement_links l
           WHERE l.project_id = %s AND l.kind = 'rule' AND l.resolution = 'keep_target' AND r.id = l.source_id""",
        (project_id,),
    )


def _prune_ungrounded_study_data(connection, project_id: int) -> None:
    connection.execute(
        """DELETE FROM study_items i
           WHERE i.project_id = %s
             AND NOT EXISTS (SELECT 1 FROM study_item_sources s WHERE s.item_id = i.id)""",
        (project_id,),
    )
    connection.execute(
        """DELETE FROM concepts c
           WHERE c.project_id = %s
             AND NOT EXISTS (SELECT 1 FROM concept_chunks cc WHERE cc.concept_id = c.id)""",
        (project_id,),
    )
    connection.execute(
        """DELETE FROM concept_topics t
           WHERE t.project_id = %s
             AND NOT EXISTS (SELECT 1 FROM concepts c WHERE c.topic_id = t.id)""",
        (project_id,),
    )


def save_document_concepts(project_id: int, document_id: int, concepts: list[dict], *, expected_version=None) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        if expected_version is not None:
            document = connection.execute(
                "SELECT updated_at, status FROM project_documents WHERE id = %s AND project_id = %s FOR UPDATE",
                (document_id, project_id),
            ).fetchone()
            if not document or document["status"] != "ready" or document["updated_at"] != expected_version:
                raise RuntimeError("Document changed while preparing study concepts. Please retry.")
        for concept in concepts:
            concept_id = connection.execute(
                """INSERT INTO concepts (project_id, name, name_key, description, embedding)
                   VALUES (%s, %s, %s, %s, %s)
                   ON CONFLICT (project_id, name_key) DO UPDATE SET
                       description = CASE WHEN concepts.description = '' THEN EXCLUDED.description
                                          ELSE concepts.description END,
                       embedding = COALESCE(concepts.embedding, EXCLUDED.embedding),
                       updated_at = CURRENT_TIMESTAMP
                   RETURNING id""",
                (
                    project_id,
                    concept["name"],
                    concept["name_key"],
                    concept["description"],
                    _vector_literal(concept.get("embedding")),
                ),
            ).fetchone()["id"]
            for chunk_id in concept["chunk_ids"]:
                connection.execute(
                    """INSERT INTO concept_chunks (concept_id, chunk_id, document_id)
                       VALUES (%s, %s, %s)
                       ON CONFLICT DO NOTHING""",
                    (concept_id, chunk_id, document_id),
                )
        _prune_ungrounded_study_data(connection, project_id)


def list_expansion_concepts(project_id: int, user_id: int) -> list[dict]:
    """Bounded domain hints from live, authorized document-backed concepts."""
    with connect() as connection:
        return connection.execute(
            """SELECT DISTINCT c.id, LEFT(c.name, 80) AS name,
                      LEFT(c.description, 160) AS description,
                      d.id AS document_id, LEFT(d.filename, 120) AS filename
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               JOIN concept_chunks cc ON cc.concept_id = c.id
               JOIN project_documents d ON d.id = cc.document_id AND d.project_id = c.project_id
               WHERE c.project_id = %s AND p.user_id = %s AND d.deleted_at IS NULL
                 AND d.status = 'ready' AND d.processing_stage = 'completed'
               ORDER BY c.id, d.id LIMIT 20""",
            (project_id, user_id),
        ).fetchall()


def list_project_concepts(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.project_id, c.name, c.description, c.topic_id, c.parent_id, c.position,
                      COUNT(cc.chunk_id) AS chunk_count,
                      COALESCE(ARRAY_AGG(DISTINCT cc.document_id) FILTER (WHERE cc.document_id IS NOT NULL), '{}')
                          AS document_ids,
                      c.created_at, c.updated_at
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               LEFT JOIN concept_chunks cc ON cc.concept_id = c.id
               WHERE c.project_id = %s AND p.user_id = %s
               GROUP BY c.id
               HAVING COUNT(cc.chunk_id) > 0
               ORDER BY chunk_count DESC, c.name ASC""",
            (project_id, user_id),
        ).fetchall()


def list_concept_topics(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT t.id, t.project_id, t.name, t.position, t.created_at
               FROM concept_topics t
               JOIN projects p ON p.id = t.project_id
               WHERE t.project_id = %s AND p.user_id = %s
               ORDER BY t.position ASC, t.id ASC""",
            (project_id, user_id),
        ).fetchall()


def count_processing_documents(project_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            "SELECT COUNT(*) AS total FROM project_documents WHERE project_id = %s AND status = 'processing'",
            (project_id,),
        ).fetchone()["total"]


def count_unsorted_concepts(project_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            """SELECT COUNT(*) AS total
               FROM concepts c
               WHERE c.project_id = %s AND c.topic_id IS NULL
                 AND EXISTS (SELECT 1 FROM concept_chunks cc WHERE cc.concept_id = c.id)""",
            (project_id,),
        ).fetchone()["total"]


def replace_concept_tree(project_id: int, topics: list[dict]) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute("DELETE FROM concept_topics WHERE project_id = %s", (project_id,))
        connection.execute("UPDATE concepts SET parent_id = NULL, position = 0 WHERE project_id = %s", (project_id,))
        for position, topic in enumerate(topics):
            topic_id = connection.execute(
                "INSERT INTO concept_topics (project_id, name, position) VALUES (%s, %s, %s) RETURNING id",
                (project_id, topic["name"], position),
            ).fetchone()["id"]
            for placement in topic["placements"]:
                connection.execute(
                    """UPDATE concepts SET topic_id = %s, parent_id = %s, position = %s
                       WHERE id = %s AND project_id = %s""",
                    (topic_id, placement["parent_id"], placement["position"], placement["concept_id"], project_id),
                )


def find_concept(concept_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.project_id, c.name, c.description
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               WHERE c.id = %s AND c.project_id = %s AND p.user_id = %s""",
            (concept_id, project_id, user_id),
        ).fetchone()


def get_concept_chunks(concept_id: int, project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT ch.id, ch.document_id, d.filename, ch.chunk_index, ch.content, ch.token_count
               FROM concept_chunks cc
               JOIN concepts c ON c.id = cc.concept_id
               JOIN projects p ON p.id = c.project_id
               JOIN document_chunks ch ON ch.id = cc.chunk_id
               JOIN project_documents d ON d.id = ch.document_id
               WHERE cc.concept_id = %s AND c.project_id = %s AND p.user_id = %s
               ORDER BY d.created_at ASC, ch.chunk_index ASC""",
            (concept_id, project_id, user_id),
        ).fetchall()


def select_study_concepts(project_id: int, user_id: int, concept_ids: list[int]) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.name, c.description
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               WHERE c.project_id = %s AND p.user_id = %s AND c.id = ANY(%s::bigint[])
               ORDER BY array_position(%s::bigint[], c.id)""",
            (project_id, user_id, concept_ids, concept_ids),
        ).fetchall()


def get_concept_passages(project_id: int, concept_ids: list[int], limit_per_concept: int) -> dict[int, list[dict]]:
    with connect() as connection:
        rows = connection.execute(
            """SELECT cc.concept_id, ch.id AS chunk_id, ch.document_id, d.filename, ch.chunk_index, ch.content
               FROM concept_chunks cc
               JOIN document_chunks ch ON ch.id = cc.chunk_id
               JOIN project_documents d ON d.id = ch.document_id
               WHERE cc.concept_id = ANY(%s::bigint[]) AND ch.project_id = %s
               ORDER BY cc.concept_id, d.created_at ASC, ch.chunk_index ASC""",
            (concept_ids, project_id),
        ).fetchall()
    passages: dict[int, list[dict]] = {}
    for row in rows:
        group = passages.setdefault(row["concept_id"], [])
        if len(group) < limit_per_concept:
            group.append({key: value for key, value in row.items() if key != "concept_id"})
    return passages


def list_study_texts(project_id: int, concept_ids: list[int], kind: str, limit_per_concept: int) -> dict[int, list[str]]:
    with connect() as connection:
        rows = connection.execute(
            """SELECT concept_id, payload
               FROM study_items
               WHERE project_id = %s AND kind = %s AND concept_id = ANY(%s::bigint[])
               ORDER BY created_at DESC, id DESC""",
            (project_id, kind, concept_ids),
        ).fetchall()
    texts: dict[int, list[str]] = {}
    for row in rows:
        group = texts.setdefault(row["concept_id"], [])
        text = row["payload"].get("front") or row["payload"].get("question") or ""
        if text and len(group) < limit_per_concept:
            group.append(text)
    return texts


def create_study_items(project_id: int, kind: str, items: list[dict]) -> list[int]:
    item_ids = []
    with connect() as connection:
        for item in items:
            item_id = connection.execute(
                """INSERT INTO study_items (project_id, concept_id, kind, payload, verified, verification)
                   VALUES (%s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (
                    project_id,
                    item["concept_id"],
                    kind,
                    Jsonb(item["payload"]),
                    item.get("verified", False),
                    item.get("verification", ""),
                ),
            ).fetchone()["id"]
            for chunk_id in item["sources"]:
                connection.execute(
                    "INSERT INTO study_item_sources (item_id, chunk_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (item_id, chunk_id),
                )
            item_ids.append(item_id)
    return item_ids


def list_study_items(
    project_id: int,
    user_id: int,
    kind: str | None = None,
    concept_id: int | None = None,
    item_ids: list[int] | None = None,
) -> list[dict]:
    filters = ["i.project_id = %s", "p.user_id = %s"]
    params: list = [user_id, user_id, user_id, user_id, project_id, user_id]
    if kind is not None:
        filters.append("i.kind = %s")
        params.append(kind)
    if concept_id is not None:
        filters.append("i.concept_id = %s")
        params.append(concept_id)
    if item_ids is not None:
        filters.append("i.id = ANY(%s::bigint[])")
        params.append(item_ids)
    with connect() as connection:
        return connection.execute(
            f"""SELECT i.id, i.project_id, i.concept_id, c.name AS concept_name, i.kind, i.payload,
                       i.starred, i.mistake, i.reviewed_at, i.verified, i.verification, i.created_at,
                       COALESCE((SELECT json_agg(json_build_object(
                                     'chunk_id', ch.id, 'document_id', ch.document_id, 'filename', d.filename,
                                     'chunk_index', ch.chunk_index, 'content', ch.content)
                                     ORDER BY d.created_at, ch.chunk_index)
                                 FROM study_item_sources s
                                 JOIN document_chunks ch ON ch.id = s.chunk_id
                                 JOIN project_documents d ON d.id = ch.document_id
                                 WHERE s.item_id = i.id), '[]'::json) AS sources,
                       (SELECT COUNT(*) FROM study_attempts a WHERE a.item_id = i.id AND a.user_id = %s) AS attempts,
                       (SELECT COUNT(*) FROM study_attempts a WHERE a.item_id = i.id AND a.user_id = %s AND a.correct) AS correct,
                       (SELECT a.correct FROM study_attempts a WHERE a.item_id = i.id AND a.user_id = %s
                        ORDER BY a.created_at DESC, a.id DESC LIMIT 1) AS last_correct,
                       (SELECT MAX(a.created_at) FROM study_attempts a WHERE a.item_id = i.id AND a.user_id = %s) AS last_attempt_at
                FROM study_items i
                JOIN concepts c ON c.id = i.concept_id
                JOIN projects p ON p.id = i.project_id
                WHERE {' AND '.join(filters)}
                ORDER BY i.created_at ASC, i.id ASC""",
            tuple(params),
        ).fetchall()


def get_study_item(item_id: int, project_id: int, user_id: int) -> dict | None:
    rows = list_study_items(project_id, user_id, item_ids=[item_id])
    return rows[0] if rows else None


def update_study_item_flags(
    item_id: int, project_id: int, user_id: int, starred: bool | None, mistake: bool | None
) -> bool:
    with connect() as connection:
        updated = connection.execute(
            """UPDATE study_items i
               SET starred = COALESCE(%s, i.starred), mistake = COALESCE(%s, i.mistake)
               FROM projects p
               WHERE i.id = %s AND i.project_id = %s AND p.id = i.project_id AND p.user_id = %s
               RETURNING i.id""",
            (starred, mistake, item_id, project_id, user_id),
        ).fetchone()
        return updated is not None


def delete_study_item(item_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        deleted = connection.execute(
            """DELETE FROM study_items i
               USING projects p
               WHERE i.id = %s AND i.project_id = %s AND p.id = i.project_id AND p.user_id = %s
               RETURNING i.id""",
            (item_id, project_id, user_id),
        ).fetchone()
        return deleted is not None


def record_study_attempt(item_id: int, user_id: int, correct: bool, response: dict) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO study_attempts (item_id, user_id, correct, response)
               VALUES (%s, %s, %s, %s)
               RETURNING id, item_id, user_id, correct, response, created_at""",
            (item_id, user_id, correct, Jsonb(response)),
        ).fetchone()


def list_wrong_attempts(concept_id: int, project_id: int, user_id: int, limit: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT i.kind, i.payload, a.response, a.created_at
               FROM study_attempts a
               JOIN study_items i ON i.id = a.item_id
               WHERE i.concept_id = %s AND i.project_id = %s AND a.user_id = %s AND a.correct = FALSE
               ORDER BY a.created_at DESC, a.id DESC
               LIMIT %s""",
            (concept_id, project_id, user_id, limit),
        ).fetchall()


def list_quiz_review_attempts(concept_id: int, project_id: int, user_id: int, limit: int) -> list[dict]:
    """Bounded quiz evidence, including later successes, scoped to the owner."""
    with connect() as connection:
        return connection.execute(
            """SELECT a.id AS attempt_id, i.id AS item_id, a.correct,
                      i.payload, a.response, a.created_at
               FROM study_attempts a
               JOIN study_items i ON i.id = a.item_id
               JOIN concepts c ON c.id = i.concept_id AND c.project_id = i.project_id
               JOIN projects p ON p.id = i.project_id
               WHERE i.concept_id = %s AND i.project_id = %s
                 AND p.user_id = %s AND a.user_id = %s AND i.kind = 'quiz'
               ORDER BY a.created_at DESC, a.id DESC
               LIMIT %s""",
            (concept_id, project_id, user_id, user_id, limit),
        ).fetchall()


def count_concept_attempts(concept_id: int, user_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            """SELECT COUNT(*) AS total
               FROM study_attempts a
               JOIN study_items i ON i.id = a.item_id
               WHERE i.concept_id = %s AND a.user_id = %s""",
            (concept_id, user_id),
        ).fetchone()["total"]


def get_concept_review(concept_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT id, concept_id, text, based_on, wrong_count, created_at
               FROM concept_reviews
               WHERE concept_id = %s AND user_id = %s
               ORDER BY created_at DESC, id DESC
               LIMIT 1""",
            (concept_id, user_id),
        ).fetchone()


def save_concept_review(concept_id: int, user_id: int, text: str, based_on: int, wrong_count: int) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO concept_reviews (concept_id, user_id, text, based_on, wrong_count)
               VALUES (%s, %s, %s, %s, %s)
               RETURNING id, concept_id, text, based_on, wrong_count, created_at""",
            (concept_id, user_id, text, based_on, wrong_count),
        ).fetchone()


def study_progress(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id AS concept_id, c.name,
                      (SELECT COUNT(*) FROM concept_chunks cc WHERE cc.concept_id = c.id) AS chunk_count,
                      COUNT(i.id) FILTER (WHERE i.kind = 'flashcard') AS flashcards,
                      COUNT(i.id) FILTER (WHERE i.kind = 'quiz') AS quizzes,
                      COALESCE((SELECT json_agg(a.correct ORDER BY a.created_at DESC, a.id DESC)
                                FROM study_attempts a
                                JOIN study_items si ON si.id = a.item_id
                                WHERE si.concept_id = c.id AND a.user_id = %s), '[]'::json) AS results,
                      (SELECT MAX(a.created_at)
                       FROM study_attempts a
                       JOIN study_items si ON si.id = a.item_id
                       WHERE si.concept_id = c.id AND a.user_id = %s) AS last_attempt_at
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               LEFT JOIN study_items i ON i.concept_id = c.id
               WHERE c.project_id = %s AND p.user_id = %s
                 AND EXISTS (SELECT 1 FROM concept_chunks cc WHERE cc.concept_id = c.id)
               GROUP BY c.id
               ORDER BY chunk_count DESC, c.name ASC""",
            (user_id, user_id, project_id, user_id),
        ).fetchall()


def get_document_chunks(document_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                      c.content, c.token_count, c.start_index, c.end_index,
                      c.context_header, c.summary, c.created_at
               FROM document_chunks c
               JOIN project_documents d ON d.id = c.document_id
               JOIN projects p ON p.id = d.project_id
               WHERE c.document_id = %s AND p.user_id = %s
               ORDER BY c.chunk_index ASC""",
            (document_id, user_id),
        ).fetchall()


def search_project_chunks(
    project_id: int,
    user_id: int,
    query_vector: list[float],
    limit: int = 5,
) -> list[dict]:
    vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
    with connect() as connection:
        try:
            return connection.execute(
                """SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                          c.content, c.token_count, c.summary AS chunk_summary, d.filename, NULL AS document_summary,
                          (c.embedding <=> %s) AS distance
                   FROM document_chunks c
                   JOIN project_documents d ON d.id = c.document_id
                   JOIN projects p ON p.id = d.project_id
                   WHERE c.project_id = %s AND p.user_id = %s AND c.embedding IS NOT NULL
                   ORDER BY distance ASC
                   LIMIT %s""",
                (vec_str, project_id, user_id, limit),
            ).fetchall()
        except Exception:
            return []


SPARSE_STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "do", "does", "for", "from", "how", "i", "if", "in", "is", "it", "its", "me",
    "my", "of", "on", "or", "that", "the", "there", "this", "to", "was", "what", "when", "where", "which", "who", "why", "will", "with", "you", "your",
}


def sparse_query(text: str, expansion_terms: tuple[str, ...] = ()) -> str:
    terms = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", text or ""):
        word = token.strip("'-").lower()
        if len(word) > 1 and word not in SPARSE_STOPWORDS and word not in terms:
            terms.append(word)
    # Reserve at most eight slots for synonyms; preserve the original query's
    # priority and the existing 24-term cap even for long questions.
    extras = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", " ".join(expansion_terms)):
        word = token.strip("'-").lower()
        if len(word) > 1 and word not in SPARSE_STOPWORDS and word not in terms and word not in extras:
            extras.append(word)
    extras = extras[:8]
    return " | ".join(terms[:24 - len(extras)] + extras)


def hybrid_search_chunks(
    project_id: int,
    user_id: int,
    query_text: str,
    query_vector: list[float] | None = None,
    limit: int = 5,
    rrf_k: int = 60,
    dense_weight: float = 1.0,
    sparse_weight: float = 1.0,
    document_ids: list[int] | None = None,
    expansion_terms: tuple[str, ...] = (),
) -> list[dict]:
    """
    Hybrid Search combining:
    1. Dense semantic search via pgvector cosine distance (<=>)
    2. Sparse keyword full-text search across chunk content + document summary via PostgreSQL tsvector/tsquery
    3. RRF (Reciprocal Rank Fusion) ranking:
       RRF_Score = (dense_weight / (rrf_k + dense_rank)) + (sparse_weight / (rrf_k + sparse_rank))
    """
    if document_ids == []:
        return []
    scope_sql = " AND c.document_id = ANY(%s::bigint[])" if document_ids is not None else ""
    scope_args = (document_ids,) if document_ids is not None else ()
    has_vector = query_vector is not None and len(query_vector) > 0
    clean_query = sparse_query(query_text, expansion_terms)
    candidate_limit = max(limit * 5, 40)

    # 1. Attempt unified native PostgreSQL CTE hybrid search
    with connect() as connection:
        if has_vector and clean_query:
            vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
            try:
                sql = f"""
                WITH dense_matches AS (
                    SELECT c.id,
                           ROW_NUMBER() OVER (ORDER BY (c.embedding <=> %s) ASC) AS dense_rank,
                           (c.embedding <=> %s) AS dense_distance
                    FROM document_chunks c
                    JOIN project_documents d ON d.id = c.document_id
                    JOIN projects p ON p.id = d.project_id
                    WHERE c.project_id = %s AND p.user_id = %s{scope_sql} AND c.embedding IS NOT NULL
                    ORDER BY dense_distance ASC
                    LIMIT %s
                ),
                sparse_matches AS (
                    SELECT c.id,
                           ROW_NUMBER() OVER (
                               ORDER BY ts_rank_cd(
                                   to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, '')),
                                   to_tsquery('english', %s)
                               ) DESC
                           ) AS sparse_rank,
                           ts_rank_cd(
                               to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, '')),
                               to_tsquery('english', %s)
                           ) AS sparse_score
                    FROM document_chunks c
                    JOIN project_documents d ON d.id = c.document_id
                    JOIN projects p ON p.id = d.project_id
                    WHERE c.project_id = %s AND p.user_id = %s{scope_sql}
                      AND to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, '')) @@ to_tsquery('english', %s)
                    ORDER BY sparse_score DESC
                    LIMIT %s
                ),
                combined_ids AS (
                    SELECT id FROM dense_matches
                    UNION
                    SELECT id FROM sparse_matches
                )
                SELECT
                    c.id,
                    c.document_id,
                    c.project_id,
                    c.chunk_index,
                    c.content,
                    c.token_count,
                    c.summary AS chunk_summary,
                    d.filename,
                    NULL AS document_summary,
                    dm.dense_rank,
                    dm.dense_distance,
                    sm.sparse_rank,
                    sm.sparse_score,
                    (
                        COALESCE(%s / (%s + dm.dense_rank), 0.0) +
                        COALESCE(%s / (%s + sm.sparse_rank), 0.0)
                    ) AS rrf_score
                FROM combined_ids ci
                JOIN document_chunks c ON c.id = ci.id
                JOIN project_documents d ON d.id = c.document_id
                LEFT JOIN dense_matches dm ON dm.id = ci.id
                LEFT JOIN sparse_matches sm ON sm.id = ci.id
                ORDER BY rrf_score DESC
                LIMIT %s
                """
                params = (
                    vec_str, vec_str, project_id, user_id, *scope_args, candidate_limit,
                    clean_query, clean_query, project_id, user_id, *scope_args, clean_query, candidate_limit,
                    dense_weight, rrf_k,
                    sparse_weight, rrf_k,
                    limit,
                )
                results = connection.execute(sql, params).fetchall()
                if results:
                    return results
            except Exception:
                connection.rollback()  # Recover before issuing fallback SQL.

        # Fallback / Decoupled execution if CTE or syntax had edge cases
        try:
            all_chunks = connection.execute(
                f"""SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                          c.content, c.token_count, c.context_header, c.summary AS chunk_summary, d.filename, NULL AS document_summary,
                          c.embedding
                   FROM document_chunks c
                   JOIN project_documents d ON d.id = c.document_id
                   JOIN projects p ON p.id = d.project_id
                   WHERE c.project_id = %s AND p.user_id = %s{scope_sql}""",
                (project_id, user_id, *scope_args),
            ).fetchall()

            if not all_chunks:
                return []

            # 1. Rank by dense similarity
            dense_ranks = {}
            dense_distances = {}
            if has_vector:
                try:
                    vec_str = f"[{','.join(str(float(x)) for x in query_vector)}]"
                    dense_rows = connection.execute(
                        f"""SELECT c.id, (c.embedding <=> %s) AS distance
                           FROM document_chunks c
                           JOIN project_documents d ON d.id = c.document_id
                           JOIN projects p ON p.id = d.project_id
                           WHERE c.project_id = %s AND p.user_id = %s{scope_sql} AND c.embedding IS NOT NULL
                           ORDER BY distance ASC
                           LIMIT %s""",
                        (vec_str, project_id, user_id, *scope_args, candidate_limit),
                    ).fetchall()
                    for rank_idx, row in enumerate(dense_rows, 1):
                        dense_ranks[row["id"]] = rank_idx
                        dense_distances[row["id"]] = float(row["distance"])
                except Exception:
                    connection.rollback()

            # 2. Rank by sparse keyword search
            sparse_ranks = {}
            sparse_scores = {}
            if clean_query:
                try:
                    sparse_rows = connection.execute(
                        f"""SELECT c.id,
                                  ts_rank_cd(
                                      to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, '')),
                                      to_tsquery('english', %s)
                                  ) AS score
                           FROM document_chunks c
                           JOIN project_documents d ON d.id = c.document_id
                           JOIN projects p ON p.id = d.project_id
                           WHERE c.project_id = %s AND p.user_id = %s{scope_sql}
                             AND to_tsvector('english', c.content || ' ' || COALESCE(c.context_header, '') || ' ' || COALESCE(c.summary, '')) @@ to_tsquery('english', %s)
                           ORDER BY score DESC
                           LIMIT %s""",
                        (clean_query, project_id, user_id, *scope_args, clean_query, candidate_limit),
                    ).fetchall()
                    for rank_idx, row in enumerate(sparse_rows, 1):
                        sparse_ranks[row["id"]] = rank_idx
                        sparse_scores[row["id"]] = float(row["score"])
                except Exception:
                    connection.rollback()
                    q_tokens = [t.lower() for t in clean_query.split() if len(t) > 1]
                    scored = []
                    for c in all_chunks:
                        target = (c["content"] + " " + (c.get("context_header") or "") + " " + (c.get("document_summary") or "")).lower()
                        count = sum(target.count(t) for t in q_tokens)
                        if count > 0:
                            scored.append((c["id"], count))
                    scored.sort(key=lambda x: x[1], reverse=True)
                    for rank_idx, (cid, score) in enumerate(scored[:candidate_limit], 1):
                        sparse_ranks[cid] = rank_idx
                        sparse_scores[cid] = float(score)

            # 3. Calculate RRF score for every matched chunk
            scored_candidates = []
            chunk_map = {c["id"]: c for c in all_chunks}
            all_candidate_ids = set(dense_ranks.keys()) | set(sparse_ranks.keys())

            if not all_candidate_ids:
                return []

            for cid in all_candidate_ids:
                chunk = chunk_map.get(cid)
                if not chunk:
                    continue
                d_rank = dense_ranks.get(cid)
                s_rank = sparse_ranks.get(cid)

                score = 0.0
                if d_rank is not None:
                    score += dense_weight / (rrf_k + d_rank)
                if s_rank is not None:
                    score += sparse_weight / (rrf_k + s_rank)

                scored_candidates.append({
                    "id": chunk["id"],
                    "document_id": chunk["document_id"],
                    "project_id": chunk["project_id"],
                    "chunk_index": chunk["chunk_index"],
                    "content": chunk["content"],
                    "token_count": chunk["token_count"],
                    "filename": chunk["filename"],
                    "document_summary": chunk.get("document_summary"),
                    "dense_rank": d_rank,
                    "dense_distance": dense_distances.get(cid),
                    "sparse_rank": s_rank,
                    "sparse_score": sparse_scores.get(cid),
                    "rrf_score": score,
                })

            scored_candidates.sort(key=lambda x: x["rrf_score"], reverse=True)
            return scored_candidates[:limit]
        except Exception:
            return []


def _text_key(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text or "").split()).casefold()


def replace_document_requirements(project_id: int, document_id: int, requirements: list[dict]) -> None:
    """Re-read a document's requirements.

    Rules (and any functional requirement that was never confirmed) are replaced. A
    functional requirement a human confirmed — and possibly edited — is preserved: the
    document is only ever a source of FR drafts, never the authority for confirmed ones.
    """
    with connect() as connection:
        _lock_project(connection, project_id)
        preserved = connection.execute(
            """SELECT id, code, text FROM requirements
               WHERE document_id = %s AND kind = 'functional' AND confirmed_at IS NOT NULL
                 AND status = 'active'""",
            (document_id,),
        ).fetchall()
        preserved_codes = {row["code"].strip().casefold() for row in preserved if row["code"].strip()}
        preserved_texts = {_text_key(row["text"]) for row in preserved}
        connection.execute(
            "DELETE FROM requirements WHERE document_id = %s AND NOT (kind = 'functional' AND confirmed_at IS NOT NULL)",
            (document_id,),
        )
        position = connection.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM requirements WHERE document_id = %s",
            (document_id,),
        ).fetchone()["next"]
        for requirement in requirements:
            code = requirement["code"]
            if requirement["kind"] == "functional" and (
                (code and code.strip().casefold() in preserved_codes) or _text_key(requirement["text"]) in preserved_texts
            ):
                # The human-confirmed requirement already covers this statement.
                continue
            confirmed = requirement.get("confirmed", requirement["kind"] != "functional")
            requirement_id = connection.execute(
                """INSERT INTO requirements (project_id, document_id, code, title, text, kind, priority, feature, position, embedding, confirmed_at)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END)
                   RETURNING id""",
                (
                    project_id,
                    document_id,
                    code,
                    requirement["title"],
                    requirement["text"],
                    requirement["kind"],
                    requirement["priority"],
                    requirement["feature"],
                    position,
                    _vector_literal(requirement.get("embedding")),
                    confirmed,
                ),
            ).fetchone()["id"]
            for chunk_id in requirement["chunk_ids"]:
                connection.execute(
                    "INSERT INTO requirement_chunks (requirement_id, chunk_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (requirement_id, chunk_id),
                )
            position += 1


REQUIREMENT_SELECT = """SELECT r.id, r.project_id, r.document_id, r.source, r.status, r.superseded_by, COALESCE(d.filename, '') AS filename, r.code, r.title,
                      r.text, r.kind, r.priority, r.feature, r.position, r.confirmed_at, r.created_at,
                      COALESCE(ARRAY_AGG(rc.chunk_id ORDER BY rc.chunk_id) FILTER (WHERE rc.chunk_id IS NOT NULL), '{}')
                          AS chunk_ids
               FROM requirements r
               JOIN projects p ON p.id = r.project_id
               LEFT JOIN project_documents d ON d.id = r.document_id
               LEFT JOIN requirement_chunks rc ON rc.requirement_id = r.id"""
REQUIREMENT_ORDER = "ORDER BY (r.document_id IS NULL) ASC, d.created_at ASC NULLS LAST, d.id ASC NULLS LAST, r.position ASC, r.created_at ASC, r.id ASC"


def list_project_requirements(
    project_id: int,
    user_id: int,
    include_drafts: bool = False,
    include_supporting: bool = True,
) -> list[dict]:
    """The project's committed requirements.

    Unconfirmed functional requirements are drafts: they live in the FR surface until a
    human confirms them, so by default they are left out here. Pass ``include_drafts=True``
    to include them.

    Supporting documents (policy, interface, API descriptions) contribute rules to the
    matching pool but never define functional requirements, so ``include_supporting=False``
    leaves them out of the requirement set.
    """
    gate = "" if include_drafts else f" AND {FR_CONFIRMED}"
    if not include_supporting:
        gate += " AND (r.document_id IS NULL OR d.category = 'requirements')"
    with connect() as connection:
        return connection.execute(
            f"""{REQUIREMENT_SELECT}
               WHERE r.project_id = %s AND p.user_id = %s{gate}
               GROUP BY r.id, d.id
               {REQUIREMENT_ORDER}""",
            (project_id, user_id),
        ).fetchall()


def get_project_requirement(requirement_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""{REQUIREMENT_SELECT}
               WHERE r.id = %s AND r.project_id = %s AND p.user_id = %s
               GROUP BY r.id, d.id""",
            (requirement_id, project_id, user_id),
        ).fetchone()


def create_requirement_note(project_id: int, title: str, text: str, kind: str, code: str, embedding) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO requirements (project_id, document_id, source, code, title, text, kind, priority, feature, position, embedding, confirmed_at)
               VALUES (%s, NULL, 'note', %s, %s, %s, %s, '', '', 0, %s, CURRENT_TIMESTAMP)
               RETURNING id""",
            (project_id, code, title, text, kind, _vector_literal(embedding)),
        ).fetchone()


def delete_requirement_note(requirement_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        deleted = connection.execute(
            """DELETE FROM requirements r
               USING projects p
               WHERE r.id = %s AND r.project_id = %s AND p.id = r.project_id AND p.user_id = %s AND r.source = 'note'
               RETURNING r.id""",
            (requirement_id, project_id, user_id),
        ).fetchone()
        if deleted:
            _apply_decisions(connection, project_id)
        return deleted is not None


# --- Functional requirements and the FR surface ---
# Functional requirements are extracted from documents as drafts (confirmed_at IS NULL)
# and confirmed by a human on the FR panel. Confirmed ones are matched against rules.

FR_SELECT = """SELECT r.id, r.project_id, r.source, r.status, r.code, r.title, r.text, r.kind, r.priority,
                      r.feature, r.document_id, COALESCE(d.filename, '') AS filename,
                      (d.deleted_at IS NOT NULL) AS document_removed,
                      r.confirmed_at, r.created_at, r.completed_at, (r.completed_at IS NOT NULL) AS completed,
                      (SELECT COUNT(*) FROM requirement_rules rr
                        WHERE rr.project_id = r.project_id AND rr.status = 'active'
                          AND rr.fr_id = r.id) AS rule_count,
                      (SELECT COUNT(*) FROM requirement_rules rr
                        WHERE rr.project_id = r.project_id AND rr.status = 'active'
                          AND rr.scope = 'global'
                          AND NOT EXISTS (SELECT 1 FROM requirement_rule_overrides o
                                          WHERE o.project_id = rr.project_id AND o.fr_id = r.id
                                            AND o.rule_id = rr.rule_id AND o.status = 'dismissed')) AS global_rule_count,
                      (SELECT COUNT(*) FROM requirement_rules rr
                         JOIN requirements q ON q.id = rr.rule_id
                        WHERE rr.project_id = r.project_id AND rr.status = 'active'
                          AND rr.fr_id = r.id AND q.kind = 'non_functional') AS non_functional_count,
                      (SELECT COUNT(*) FROM requirement_rules rr
                         JOIN requirements q ON q.id = rr.rule_id
                        WHERE rr.project_id = r.project_id AND rr.status = 'active'
                          AND rr.fr_id = r.id AND q.kind = 'business_rule') AS business_rule_count,
                      (SELECT COUNT(*) FROM requirement_rules rr
                         JOIN requirements q ON q.id = rr.rule_id
                        WHERE rr.project_id = r.project_id AND rr.status = 'active'
                          AND rr.fr_id = r.id AND q.kind = 'constraint') AS constraint_count
               FROM requirements r
               JOIN projects p ON p.id = r.project_id
               LEFT JOIN project_documents d ON d.id = r.document_id"""


def list_project_frs(project_id: int, user_id: int) -> list[dict]:
    """The project's functional requirements, drafts first, each with its rule count."""
    with connect() as connection:
        return connection.execute(
            f"""{FR_SELECT}
                WHERE r.project_id = %s AND p.user_id = %s AND r.kind = 'functional' AND r.status = 'active'
                ORDER BY (r.confirmed_at IS NULL) DESC, r.created_at ASC, r.id ASC""",
            (project_id, user_id),
        ).fetchall()


def get_project_fr(requirement_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""{FR_SELECT}
                WHERE r.id = %s AND r.project_id = %s AND p.user_id = %s AND r.kind = 'functional'""",
            (requirement_id, project_id, user_id),
        ).fetchone()


def update_functional_requirement(requirement_id: int, project_id: int, user_id: int, changes: dict) -> dict | None:
    """Edit a draft or confirmed FR. Content edits reset relation and rule checking."""
    with connect() as connection:
        _lock_project(connection, project_id)
        current = connection.execute(
            """SELECT r.id, r.code, r.title, r.text, r.priority, r.completed_at
               FROM requirements r
               JOIN projects p ON p.id = r.project_id
               WHERE r.id = %s AND r.project_id = %s AND p.user_id = %s
                 AND r.kind = 'functional' AND r.status = 'active'""",
            (requirement_id, project_id, user_id),
        ).fetchone()
        if not current:
            return None
        updated = {key: changes.get(key, current[key]) for key in ("code", "title", "text", "priority")}
        changed = any(updated[key] != current[key] for key in ("title", "text"))
        set_completed = "completed" in changes
        new_completed = bool(changes.get("completed"))
        connection.execute(
            """UPDATE requirements
               SET code = %s, title = %s, text = %s, priority = %s,
                   completed_at = CASE WHEN %s THEN (CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END) ELSE completed_at END,
                   analysed_at = CASE WHEN %s THEN NULL ELSE analysed_at END,
                   rule_checked_at = CASE WHEN %s THEN NULL ELSE rule_checked_at END,
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = %s""",
            (updated["code"], updated["title"], updated["text"], updated["priority"], set_completed, new_completed, changed, changed, requirement_id),
        )
    return get_project_fr(requirement_id, project_id, user_id)


def delete_functional_requirement(requirement_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        _lock_project(connection, project_id)
        deleted = connection.execute(
            """DELETE FROM requirements r
               USING projects p
               WHERE r.id = %s AND r.project_id = %s AND p.id = r.project_id AND p.user_id = %s
                 AND r.kind = 'functional'
               RETURNING r.id""",
            (requirement_id, project_id, user_id),
        ).fetchone()
        if deleted:
            _apply_decisions(connection, project_id)
        return deleted is not None


def confirm_requirements(project_id: int, ids: list[int] | None = None) -> list[int]:
    """Confirm drafts (all of them when ids is None) and queue them for re-analysis."""
    scope = " AND id = ANY(%s::bigint[])" if ids else ""
    params: tuple = (project_id, ids) if ids else (project_id,)
    with connect() as connection:
        _lock_project(connection, project_id)
        rows = connection.execute(
            f"""UPDATE requirements
                   SET confirmed_at = CURRENT_TIMESTAMP, analysed_at = NULL, rule_checked_at = NULL,
                       updated_at = CURRENT_TIMESTAMP
                 WHERE project_id = %s AND kind = 'functional' AND status = 'active' AND confirmed_at IS NULL{scope}
                 RETURNING id""",
            params,
        ).fetchall()
    return [row["id"] for row in rows]


def list_requirement_documents(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id AS document_id, d.filename, d.status, d.processing_stage, d.error_message, d.deleted_at,
                      (SELECT COUNT(*) FROM requirements r
                        WHERE r.document_id = d.id AND (r.kind <> 'functional' OR r.confirmed_at IS NOT NULL)) AS count
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = %s AND p.user_id = %s
                 AND (d.deleted_at IS NULL OR EXISTS (
                       SELECT 1 FROM requirements r
                        WHERE r.document_id = d.id AND (r.kind <> 'functional' OR r.confirmed_at IS NOT NULL)))
               ORDER BY d.created_at ASC, d.id ASC""",
            (project_id, user_id),
        ).fetchall()


def select_documents_for_analysis(project_id: int, user_id: int, document_ids: list[int] | None) -> list[dict]:
    if document_ids is None:
        scope = "AND NOT EXISTS (SELECT 1 FROM requirements r WHERE r.document_id = d.id)"
        params: tuple = (project_id, user_id)
    else:
        scope = "AND d.id = ANY(%s::bigint[])"
        params = (project_id, user_id, document_ids)
    with connect() as connection:
        return connection.execute(
            f"""SELECT d.id, d.total_chunks
                FROM project_documents d
                JOIN projects p ON p.id = d.project_id
                WHERE d.project_id = %s AND p.user_id = %s AND d.status = 'ready' AND d.deleted_at IS NULL {scope}
                ORDER BY d.created_at ASC, d.id ASC""",
            params,
        ).fetchall()


def find_requirement(requirement_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT r.id, r.project_id, r.document_id, r.source, r.code, r.title, r.text, r.kind, r.feature, r.confirmed_at
               FROM requirements r
               JOIN projects p ON p.id = r.project_id
               WHERE r.id = %s AND r.project_id = %s AND p.user_id = %s""",
            (requirement_id, project_id, user_id),
        ).fetchone()


def get_requirement_chunks(requirement_id: int, project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT ch.id, ch.document_id, d.filename, ch.chunk_index, ch.content, ch.token_count
               FROM requirement_chunks rc
               JOIN requirements r ON r.id = rc.requirement_id
               JOIN projects p ON p.id = r.project_id
               JOIN document_chunks ch ON ch.id = rc.chunk_id
               JOIN project_documents d ON d.id = ch.document_id
               WHERE rc.requirement_id = %s AND r.project_id = %s AND p.user_id = %s
               ORDER BY ch.chunk_index ASC""",
            (requirement_id, project_id, user_id),
        ).fetchall()


def list_project_requirement_rows(project_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            f"""SELECT r.id, r.code, r.title, r.text, r.kind, r.feature, r.document_id, r.source, r.status, r.superseded_by,
                      COALESCE(d.filename, 'Note') AS filename, COALESCE(d.category, 'requirements') AS category, r.analysed_at, r.confirmed_at,
                      (r.embedding IS NOT NULL) AS embedded
               FROM requirements r
               LEFT JOIN project_documents d ON d.id = r.document_id
               WHERE r.project_id = %s
               {REQUIREMENT_ORDER}""",
            (project_id,),
        ).fetchall()


def embedding_neighbours(project_id: int, requirement_id: int, limit: int, kinds: tuple[str, ...] | None = None) -> list[int]:
    """Nearest requirements by embedding distance, optionally restricted to some kinds."""
    kind_filter = "AND n.kind = ANY(%s)" if kinds else ""
    params: list = [requirement_id, project_id]
    if kinds:
        params.append(list(kinds))
    params.append(limit)
    with connect() as connection:
        try:
            rows = connection.execute(
                f"""SELECT n.id
                   FROM requirements r
                   JOIN requirements n ON n.project_id = r.project_id AND n.id <> r.id
                   WHERE r.id = %s AND r.project_id = %s AND r.embedding IS NOT NULL AND n.embedding IS NOT NULL AND n.status = 'active'
                   {kind_filter}
                   ORDER BY n.embedding <=> r.embedding ASC
                   LIMIT %s""",
                tuple(params),
            ).fetchall()
        except Exception:
            connection.rollback()
            return []
    return [row["id"] for row in rows]


def count_unanalysed_requirements(project_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            """SELECT COUNT(*) AS total FROM requirements
               WHERE project_id = %s AND analysed_at IS NULL AND status = 'active'
                 AND kind <> 'functional'""",
            (project_id,),
        ).fetchone()["total"]


def reset_requirement_analysis(project_id: int) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute("UPDATE requirements SET analysed_at = NULL WHERE project_id = %s", (project_id,))


def replace_requirement_links(
    project_id: int,
    requirement_ids: list[int],
    links: list[dict],
    kind: str = "rule",
    origin: str = "model",
) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        decided = connection.execute(
            """SELECT source_id, target_id, relation, resolution, resolution_note, resolved_at
               FROM requirement_links
               WHERE project_id = %s AND kind = %s AND resolution <> ''
                 AND (source_id = ANY(%s::bigint[]) OR target_id = ANY(%s::bigint[]))""",
            (project_id, kind, requirement_ids, requirement_ids),
        ).fetchall()
        decisions = {(frozenset((row["source_id"], row["target_id"])), row["relation"]): row for row in decided}
        connection.execute(
            """DELETE FROM requirement_links
               WHERE project_id = %s AND kind = %s AND origin = %s
                 AND (source_id = ANY(%s::bigint[]) OR target_id = ANY(%s::bigint[]))
                 AND NOT (resolution = 'keep_source' AND target_id <> ALL(%s::bigint[]))
                 AND NOT (resolution = 'keep_target' AND source_id <> ALL(%s::bigint[]))""",
            (project_id, kind, origin, requirement_ids, requirement_ids, requirement_ids, requirement_ids),
        )
        for link in links:
            kept = decisions.get((frozenset((link["source_id"], link["target_id"])), link["relation"]))
            connection.execute(
                """INSERT INTO requirement_links (project_id, source_id, target_id, relation, kind, origin, explanation, needs_reconcile, resolution, resolution_note, resolved_at)
                   SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                   WHERE EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                     AND EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                   ON CONFLICT (source_id, target_id) DO UPDATE SET
                       relation = EXCLUDED.relation,
                       kind = EXCLUDED.kind,
                       origin = EXCLUDED.origin,
                       explanation = EXCLUDED.explanation,
                       needs_reconcile = EXCLUDED.needs_reconcile,
                       resolution = EXCLUDED.resolution,
                       resolution_note = EXCLUDED.resolution_note,
                       resolved_at = EXCLUDED.resolved_at,
                       created_at = CURRENT_TIMESTAMP""",
                (
                    project_id, link["source_id"], link["target_id"], link["relation"], kind, origin, link["explanation"],
                    bool(link.get("needs_reconcile")),
                    kept["resolution"] if kept else "", kept["resolution_note"] if kept else "", kept["resolved_at"] if kept else None,
                    link["source_id"], project_id, link["target_id"], project_id,
                ),
            )
        if kind == "rule":
            connection.execute(
                "UPDATE requirements SET analysed_at = CURRENT_TIMESTAMP WHERE project_id = %s AND id = ANY(%s::bigint[])",
                (project_id, requirement_ids),
            )
        _apply_decisions(connection, project_id)


def list_requirement_links(project_id: int, user_id: int, include_fr_rule: bool = True) -> list[dict]:
    fr_rule_filter = "" if include_fr_rule else "AND l.kind <> 'fr_rule'"
    with connect() as connection:
        return connection.execute(
            f"""SELECT l.id, l.source_id, l.target_id, l.relation, l.kind, l.origin, l.explanation, l.needs_reconcile, l.resolution, l.resolution_note, l.resolved_at, l.created_at
               FROM requirement_links l
               JOIN projects p ON p.id = l.project_id
               JOIN requirements s ON s.id = l.source_id
               JOIN requirements t ON t.id = l.target_id
               WHERE l.project_id = %s AND p.user_id = %s {fr_rule_filter}
                 AND (l.resolution <> '' OR (s.status = 'active' AND t.status = 'active'))
                 AND (
                     l.kind <> 'fr_rule'
                     OR (
                         EXISTS (
                             SELECT 1 FROM requirement_rules rr
                             WHERE rr.project_id = l.project_id AND rr.rule_id = l.target_id
                               AND rr.status = 'active'
                               AND (rr.scope = 'global' OR rr.fr_id = l.source_id)
                         )
                         AND NOT EXISTS (
                             SELECT 1 FROM requirement_rule_overrides o
                             JOIN requirement_rules gr
                               ON gr.project_id = o.project_id AND gr.rule_id = o.rule_id
                              AND gr.scope = 'global' AND gr.status = 'active'
                             WHERE o.project_id = l.project_id AND o.fr_id = l.source_id
                               AND o.rule_id = l.target_id AND o.status = 'dismissed'
                         )
                     )
                 )
               ORDER BY CASE l.relation WHEN 'contradiction' THEN 0 WHEN 'duplicate' THEN 1 ELSE 2 END, l.id ASC""",
            (project_id, user_id),
        ).fetchall()


def create_assessment(project_id: int, user_id: int, title: str, source: str, template_name: str, blueprint: dict, duration_minutes: int) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO assessments (project_id, user_id, title, source, template_name, blueprint, duration_minutes)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               RETURNING id, project_id, title, source, template_name, blueprint, duration_minutes, status, error_message, dropped, checked, created_at""",
            (project_id, user_id, title, source, template_name, Jsonb(blueprint), duration_minutes),
        ).fetchone()


def finish_assessment(assessment_id: int, status: str, error_message: str = "", dropped: int = 0, checked: bool = True) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE assessments SET status = %s, error_message = %s, dropped = %s, checked = %s WHERE id = %s",
            (status, error_message, dropped, checked, assessment_id),
        )


def insert_assessment_questions(assessment_id: int, questions: list[dict]) -> list[int]:
    ids = []
    with connect() as connection:
        for position, question in enumerate(questions):
            ids.append(
                connection.execute(
                    """INSERT INTO assessment_questions (assessment_id, position, section, kind, marks, concept_id, payload, sources, verified, verification)
                       VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                       RETURNING id""",
                    (
                        assessment_id, position, question["section"], question["kind"], question["marks"], question.get("concept_id"),
                        Jsonb(question["payload"]), Jsonb(question.get("sources", [])), question.get("verified", False), question.get("verification", ""),
                    ),
                ).fetchone()["id"]
            )
    return ids


ASSESSMENT_SELECT = """SELECT a.id, a.project_id, a.title, a.source, a.template_name, a.blueprint, a.duration_minutes, a.status, a.error_message,
                              a.dropped, a.checked, a.created_at,
                              (SELECT COUNT(*) FROM assessment_questions q WHERE q.assessment_id = a.id) AS question_count,
                              (SELECT COALESCE(SUM(q.marks), 0) FROM assessment_questions q WHERE q.assessment_id = a.id) AS total_marks,
                              (SELECT COUNT(*) FROM assessment_attempts t WHERE t.assessment_id = a.id AND t.user_id = p.user_id) AS attempts
                       FROM assessments a
                       JOIN projects p ON p.id = a.project_id"""


def list_assessments(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            ASSESSMENT_SELECT + """ WHERE a.project_id = %s AND p.user_id = %s ORDER BY a.created_at DESC, a.id DESC""",
            (project_id, user_id),
        ).fetchall()


def resolve_requirement_link(link_id: int, project_id: int, user_id: int, resolution: str, note: str) -> dict | None:
    with connect() as connection:
        row = connection.execute(
            """UPDATE requirement_links l
               SET resolution = %s, resolution_note = %s,
                   resolved_at = CASE WHEN %s = '' THEN NULL ELSE CURRENT_TIMESTAMP END
               FROM projects p
               WHERE l.id = %s AND l.project_id = %s AND p.id = l.project_id AND p.user_id = %s
               RETURNING l.id, l.source_id, l.target_id, l.relation, l.kind, l.origin, l.explanation, l.needs_reconcile, l.resolution, l.resolution_note, l.resolved_at, l.created_at""",
            (resolution, note if resolution else "", resolution, link_id, project_id, user_id),
        ).fetchone()
        if row:
            _apply_decisions(connection, project_id)
        return row


def requirements_near_vector(project_id: int, vector: list[float], limit: int) -> list[int]:
    literal = _vector_literal(vector)
    if literal is None:
        return []
    with connect() as connection:
        try:
            rows = connection.execute(
                """SELECT id FROM requirements
                   WHERE project_id = %s AND embedding IS NOT NULL AND status = 'active'
                   ORDER BY embedding <=> %s ASC
                   LIMIT %s""",
                (project_id, literal, limit),
            ).fetchall()
        except Exception:
            connection.rollback()
            return []
    return [row["id"] for row in rows]


RULE_KINDS = ("non_functional", "business_rule", "constraint")
MATCH_KINDS = ("functional",) + RULE_KINDS
# Functional requirements only take part in matching once a human has confirmed them;
# business rules, non-functional requirements and constraints are never gated.
FR_CONFIRMED = "(r.kind <> 'functional' OR r.confirmed_at IS NOT NULL)"

RULE_ROW_SELECT = """SELECT r.id, r.code, r.title, r.text, r.kind, r.feature, r.document_id, r.source, r.status,
                           COALESCE(d.filename, 'Note') AS filename, r.analysed_at, r.rule_checked_at, r.confirmed_at,
                           (r.embedding IS NOT NULL) AS embedded
                    FROM requirements r
                    LEFT JOIN project_documents d ON d.id = r.document_id"""


def list_requirement_rows_for_rules(project_id: int) -> list[dict]:
    """Every active, matchable requirement in the project, for FR<->rule recall and context."""
    with connect() as connection:
        return connection.execute(
            f"""{RULE_ROW_SELECT}
                WHERE r.project_id = %s AND r.status = 'active' AND r.kind = ANY(%s::text[]) AND {FR_CONFIRMED}
                ORDER BY r.id ASC""",
            (project_id, list(MATCH_KINDS)),
        ).fetchall()


def list_pending_rule_requirements(project_id: int, force: bool = False) -> list[dict]:
    """Items whose FR<->rule matching has not run yet (all of them when forced)."""
    scope = "" if force else "AND r.rule_checked_at IS NULL"
    with connect() as connection:
        return connection.execute(
            f"""{RULE_ROW_SELECT}
                WHERE r.project_id = %s AND r.status = 'active' AND r.kind = ANY(%s::text[]) AND {FR_CONFIRMED} {scope}
                ORDER BY r.id ASC""",
            (project_id, list(MATCH_KINDS)),
        ).fetchall()


def count_unmatched_requirements(project_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            f"""SELECT COUNT(*) AS total FROM requirements r
               WHERE r.project_id = %s AND r.status = 'active' AND r.kind = ANY(%s::text[])
                 AND {FR_CONFIRMED} AND r.rule_checked_at IS NULL""",
            (project_id, list(MATCH_KINDS)),
        ).fetchone()["total"]


def list_global_rule_ids(project_id: int) -> list[int]:
    """Rules already recorded as applying to the whole project (never per-FR edges)."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT DISTINCT rule_id FROM requirement_rules WHERE project_id = %s AND scope = 'global'",
            (project_id,),
        ).fetchall()
    return [row["rule_id"] for row in rows]


def reset_rule_matching(project_id: int) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute("UPDATE requirements SET rule_checked_at = NULL WHERE project_id = %s", (project_id,))


def mark_rules_checked(project_id: int, requirement_ids: list[int]) -> None:
    if not requirement_ids:
        return
    with connect() as connection:
        connection.execute(
            "UPDATE requirements SET rule_checked_at = CURRENT_TIMESTAMP WHERE project_id = %s AND id = ANY(%s::bigint[])",
            (project_id, requirement_ids),
        )


RULE_EDGE_SELECT = """SELECT rr.id, rr.project_id, rr.fr_id, rr.rule_id, rr.scope, rr.strength, rr.rationale,
                             rr.origin, rr.status, rr.created_at, rr.updated_at,
                             r.code AS rule_code, r.title AS rule_title, r.text AS rule_text,
                             r.kind AS rule_kind, r.feature AS rule_feature"""


def upsert_requirement_rules(project_id: int, edges: list[dict], replace_fr: int | None = None) -> None:
    """Write FR->rule edges, keeping human decisions (origin='user' / status='dismissed').

    ``replace_fr`` makes the write authoritative for one requirement: the automatic edges the
    previous pass produced for it are dropped first. Without that, every rebuild only ever
    adds, so the panel slowly fills with edges the model no longer stands behind and coverage
    climbs run after run. Dismissed and user-made edges are kept because those are decisions,
    not output.
    """
    if not edges and replace_fr is None:
        return
    with connect() as connection:
        _lock_project(connection, project_id)
        if replace_fr is not None:
            connection.execute(
                """DELETE FROM requirement_rules
                   WHERE project_id = %s AND fr_id = %s AND scope = 'fr'
                     AND origin = 'auto' AND status = 'active'""",
                (project_id, replace_fr),
            )
        for edge in edges:
            if edge.get("scope") == "global":
                connection.execute(
                    """INSERT INTO requirement_rules (project_id, fr_id, rule_id, scope, strength, rationale, origin)
                       SELECT %s, NULL, %s, 'global', %s, %s, 'auto'
                       WHERE EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                       ON CONFLICT (project_id, rule_id) WHERE scope = 'global' DO UPDATE SET
                           strength = EXCLUDED.strength,
                           rationale = EXCLUDED.rationale,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE requirement_rules.origin <> 'user' AND requirement_rules.status <> 'dismissed'""",
                    (project_id, edge["rule_id"], edge["strength"], edge["rationale"], edge["rule_id"], project_id),
                )
            else:
                connection.execute(
                    """INSERT INTO requirement_rules (project_id, fr_id, rule_id, scope, strength, rationale, origin)
                       SELECT %s, %s, %s, 'fr', %s, %s, 'auto'
                       WHERE EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                         AND EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                       ON CONFLICT (fr_id, rule_id) DO UPDATE SET
                           strength = EXCLUDED.strength,
                           rationale = EXCLUDED.rationale,
                           updated_at = CURRENT_TIMESTAMP
                       WHERE requirement_rules.origin <> 'user' AND requirement_rules.status <> 'dismissed'""",
                    (project_id, edge["fr_id"], edge["rule_id"], edge["strength"], edge["rationale"],
                     edge["fr_id"], project_id, edge["rule_id"], project_id),
                )


def list_project_requirement_rules(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            f"""{RULE_EDGE_SELECT}
                FROM requirement_rules rr
                JOIN projects p ON p.id = rr.project_id
                JOIN requirements r ON r.id = rr.rule_id
                WHERE rr.project_id = %s AND p.user_id = %s
                ORDER BY rr.scope ASC, rr.id ASC""",
            (project_id, user_id),
        ).fetchall()


def list_fr_rules(project_id: int, user_id: int, fr_id: int, include_dismissed: bool = False) -> list[dict]:
    """The rules attached to one functional requirement.

    ``include_dismissed`` also returns the rules the user switched off, so the FR panel can
    offer to switch them back on instead of hiding the decision forever.

    Project-wide rules are deliberately not included: they are not about this requirement,
    they are stored once (`scope='global'`) and read through ``list_global_rules``. Mixing
    them in made every requirement look matched against the same generic rules.
    """
    status = "" if include_dismissed else "AND rr.status = 'active'"
    with connect() as connection:
        return connection.execute(
            f"""{RULE_EDGE_SELECT}
                FROM requirement_rules rr
                JOIN projects p ON p.id = rr.project_id
                JOIN requirements r ON r.id = rr.rule_id
                WHERE rr.project_id = %s AND p.user_id = %s {status}
                  AND rr.fr_id = %s
                ORDER BY r.kind ASC, rr.id ASC""",
            (project_id, user_id, fr_id),
        ).fetchall()


def list_global_rules(project_id: int, user_id: int, include_dismissed: bool = False) -> list[dict]:
    """The rules that apply to the whole project, stored once rather than per requirement."""
    status = "" if include_dismissed else "AND rr.status = 'active'"
    with connect() as connection:
        return connection.execute(
            f"""{RULE_EDGE_SELECT}
                FROM requirement_rules rr
                JOIN projects p ON p.id = rr.project_id
                JOIN requirements r ON r.id = rr.rule_id
                WHERE rr.project_id = %s AND p.user_id = %s AND rr.scope = 'global' {status}
                ORDER BY r.kind ASC, rr.id ASC""",
            (project_id, user_id),
        ).fetchall()


def list_rule_overrides(project_id: int, fr_id: int) -> dict[int, str]:
    """``rule_id -> status`` overrides that apply to one functional requirement."""
    with connect() as connection:
        rows = connection.execute(
            "SELECT rule_id, status FROM requirement_rule_overrides WHERE project_id = %s AND fr_id = %s",
            (project_id, fr_id),
        ).fetchall()
    return {row["rule_id"]: row["status"] for row in rows}


def set_requirement_rule_override(project_id: int, user_id: int, fr_id: int, rule_id: int, rule_status: str) -> bool:
    """Ignore or restore a project-wide rule for one FR.

    Returns False when the rule is not a global rule of this project, so the caller can
    fall back to the per-FR edge endpoint instead of silently doing nothing.
    """
    with connect() as connection:
        edge = connection.execute(
            """SELECT 1 FROM requirement_rules rr
               JOIN projects p ON p.id = rr.project_id
               JOIN requirements f ON f.id = %s AND f.project_id = rr.project_id AND f.kind = 'functional'
               WHERE rr.project_id = %s AND rr.rule_id = %s AND rr.scope = 'global' AND p.user_id = %s
               LIMIT 1""",
            (fr_id, project_id, rule_id, user_id),
        ).fetchone()
        if not edge:
            return False
        if rule_status == "dismissed":
            connection.execute(
                """INSERT INTO requirement_rule_overrides (project_id, fr_id, rule_id, status)
                   VALUES (%s, %s, %s, 'dismissed')
                   ON CONFLICT (fr_id, rule_id) DO UPDATE SET status = 'dismissed', updated_at = CURRENT_TIMESTAMP""",
                (project_id, fr_id, rule_id),
            )
        else:
            connection.execute(
                "DELETE FROM requirement_rule_overrides WHERE project_id = %s AND fr_id = %s AND rule_id = %s",
                (project_id, fr_id, rule_id),
            )
    return True


def delete_requirement_rule(rule_id: int, project_id: int, user_id: int) -> bool:
    """Delete a rule from the project (not just from one FR).

    Edges, overrides and relation links cascade from ``requirements``.
    """
    with connect() as connection:
        row = connection.execute(
            """DELETE FROM requirements r
               USING projects p
               WHERE r.id = %s AND r.project_id = %s AND p.id = r.project_id AND p.user_id = %s
                 AND r.kind <> 'functional'
                 AND EXISTS (
                     SELECT 1 FROM requirement_rules rr
                     WHERE rr.project_id = r.project_id AND rr.rule_id = r.id
                 )
               RETURNING r.id""",
            (rule_id, project_id, user_id),
        ).fetchone()
        if row:
            # A rule that was superseded by this one must become active again.
            _apply_decisions(connection, project_id)
    return bool(row)


def list_confirmed_fr_ids(project_id: int) -> list[int]:
    with connect() as connection:
        rows = connection.execute(
            """SELECT id FROM requirements
               WHERE project_id = %s AND kind = 'functional' AND status = 'active' AND confirmed_at IS NOT NULL
               ORDER BY id ASC""",
            (project_id,),
        ).fetchall()
    return [row["id"] for row in rows]


def list_fr_rule_pairs(project_id: int) -> list[dict]:
    """Active FR -> rule pairs, with global rules expanded per FR and overrides applied."""
    with connect() as connection:
        return connection.execute(
            """SELECT f.id AS fr_id, f.code AS fr_code, f.text AS fr_text,
                      COALESCE(fd.filename, 'Note') AS fr_filename,
                      r.id AS rule_id, r.code AS rule_code, r.text AS rule_text,
                      COALESCE(rd.filename, 'Note') AS rule_filename, rr.scope
               FROM requirement_rules rr
               JOIN requirements r ON r.id = rr.rule_id
               JOIN requirements f
                 ON f.project_id = rr.project_id AND f.kind = 'functional'
                AND f.status = 'active' AND f.confirmed_at IS NOT NULL
                AND (rr.scope = 'global' OR f.id = rr.fr_id)
               LEFT JOIN project_documents fd ON fd.id = f.document_id
               LEFT JOIN project_documents rd ON rd.id = r.document_id
               LEFT JOIN requirement_rule_overrides o
                 ON o.project_id = rr.project_id AND o.fr_id = f.id
                AND o.rule_id = r.id AND o.status = 'dismissed'
                AND rr.scope = 'global'
               WHERE rr.project_id = %s AND rr.status = 'active'
                 AND r.status = 'active' AND r.kind <> 'functional'
                 AND o.id IS NULL
               ORDER BY f.id ASC, r.id ASC""",
            (project_id,),
        ).fetchall()


def clear_global_rules(project_id: int, rule_ids: list[int]) -> None:
    """Drop automatic project-wide edges for rules that turned out to be scoped.

    Triage is re-run on every forced pass, so a rule can move from global to scoped. Without
    this the stale global edge would keep it out of every requirement's pool forever.
    Human decisions are left alone.
    """
    if not rule_ids:
        return
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute(
            """DELETE FROM requirement_rules
                WHERE project_id = %s AND rule_id = ANY(%s::int[]) AND scope = 'global'
                  AND origin <> 'user' AND status <> 'dismissed'""",
            (project_id, list(rule_ids)),
        )


def list_rule_frs(project_id: int, user_id: int, rule_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT rr.id, rr.scope, rr.strength, rr.rationale, rr.origin, rr.status,
                      f.id AS fr_id, f.code AS fr_code, f.title AS fr_title, f.text AS fr_text,
                      f.kind AS fr_kind, f.feature AS fr_feature
               FROM requirement_rules rr
               JOIN projects p ON p.id = rr.project_id
               LEFT JOIN requirements f ON f.id = rr.fr_id
               WHERE rr.project_id = %s AND p.user_id = %s AND rr.rule_id = %s
               ORDER BY rr.id ASC""",
            (project_id, user_id, rule_id),
        ).fetchall()


def get_requirement_rule(edge_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            f"""{RULE_EDGE_SELECT}
                FROM requirement_rules rr
                JOIN projects p ON p.id = rr.project_id
                JOIN requirements r ON r.id = rr.rule_id
                WHERE rr.id = %s AND rr.project_id = %s AND p.user_id = %s""",
            (edge_id, project_id, user_id),
        ).fetchone()


def resolve_requirement_rule(edge_id: int, project_id: int, user_id: int, strength: str | None, status: str | None) -> dict | None:
    with connect() as connection:
        row = connection.execute(
            """UPDATE requirement_rules rr
               SET strength = COALESCE(%s, rr.strength),
                   status = COALESCE(%s, rr.status),
                   origin = 'user',
                   updated_at = CURRENT_TIMESTAMP
               FROM projects p
               WHERE rr.id = %s AND rr.project_id = %s AND p.id = rr.project_id AND p.user_id = %s
               RETURNING rr.id""",
            (strength, status, edge_id, project_id, user_id),
        ).fetchone()
    return get_requirement_rule(edge_id, project_id, user_id) if row else None


def get_assessment(assessment_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            ASSESSMENT_SELECT + """ WHERE a.id = %s AND a.project_id = %s AND p.user_id = %s""",
            (assessment_id, project_id, user_id),
        ).fetchone()


def delete_assessment(assessment_id: int, project_id: int, user_id: int) -> bool:
    with connect() as connection:
        row = connection.execute(
            """DELETE FROM assessments a USING projects p
               WHERE a.id = %s AND a.project_id = %s AND p.id = a.project_id AND p.user_id = %s
               RETURNING a.id""",
            (assessment_id, project_id, user_id),
        ).fetchone()
        return row is not None


def list_assessment_questions(assessment_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT q.id, q.assessment_id, q.position, q.section, q.kind, q.marks, q.concept_id, COALESCE(c.name, '') AS concept_name,
                      q.payload, q.sources, q.verified, q.verification
               FROM assessment_questions q
               LEFT JOIN concepts c ON c.id = q.concept_id
               WHERE q.assessment_id = %s
               ORDER BY q.position ASC""",
            (assessment_id,),
        ).fetchall()


def get_chunks_by_ids(project_id: int, chunk_ids: list[int]) -> dict[int, dict]:
    if not chunk_ids:
        return {}
    with connect() as connection:
        rows = connection.execute(
            """SELECT ch.id AS chunk_id, d.filename, ch.chunk_index, ch.content
               FROM document_chunks ch
               JOIN project_documents d ON d.id = ch.document_id
               WHERE ch.project_id = %s AND ch.id = ANY(%s::bigint[])""",
            (project_id, chunk_ids),
        ).fetchall()
    return {row["chunk_id"]: row for row in rows}


def create_assessment_attempt(assessment_id: int, user_id: int, total: int, duration_minutes: int) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO assessment_attempts (assessment_id, user_id, total, deadline)
               VALUES (%s, %s, %s, CASE WHEN %s > 0 THEN CURRENT_TIMESTAMP + make_interval(mins => %s) ELSE NULL END)
               RETURNING id, assessment_id, user_id, started_at, deadline, submitted_at, answers, marking, score, total, late, marking_error, status""",
            (assessment_id, user_id, total, duration_minutes, duration_minutes),
        ).fetchone()


def get_assessment_attempt(attempt_id: int, assessment_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT id, assessment_id, user_id, started_at, deadline, submitted_at, answers, marking, score, total, late, marking_error, status
               FROM assessment_attempts
               WHERE id = %s AND assessment_id = %s AND user_id = %s""",
            (attempt_id, assessment_id, user_id),
        ).fetchone()


def list_assessment_attempts(assessment_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT id, assessment_id, user_id, started_at, deadline, submitted_at, answers, marking, score, total, late, marking_error, status
               FROM assessment_attempts
               WHERE assessment_id = %s AND user_id = %s
               ORDER BY started_at DESC, id DESC""",
            (assessment_id, user_id),
        ).fetchall()


def save_attempt_answers(attempt_id: int, answers: dict) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE assessment_attempts SET answers = %s
               WHERE id = %s AND status = 'in_progress'
               RETURNING id, assessment_id, user_id, started_at, deadline, submitted_at, answers, marking, score, total, late, marking_error, status""",
            (Jsonb(answers), attempt_id),
        ).fetchone()


def submit_attempt(attempt_id: int, answers: dict, marking: dict, score: float | None, late: bool, marking_error: str, status: str) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE assessment_attempts
               SET answers = %s, marking = %s, score = %s, late = %s, marking_error = %s, status = %s, submitted_at = CURRENT_TIMESTAMP
               WHERE id = %s
               RETURNING id, assessment_id, user_id, started_at, deadline, submitted_at, answers, marking, score, total, late, marking_error, status""",
            (Jsonb(answers), Jsonb(marking), score, late, marking_error, status, attempt_id),
        ).fetchone()


def assessment_concepts_with_passages(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.name, c.description,
                      (SELECT COUNT(*) FROM concept_chunks cc WHERE cc.concept_id = c.id) AS chunk_count
               FROM concepts c
               JOIN projects p ON p.id = c.project_id
               WHERE c.project_id = %s AND p.user_id = %s
                 AND EXISTS (SELECT 1 FROM concept_chunks cc WHERE cc.concept_id = c.id)
               ORDER BY chunk_count DESC, c.name ASC""",
            (project_id, user_id),
        ).fetchall()


def set_quiz_reviewed(item_id: int, project_id: int, user_id: int, reviewed: bool) -> bool:
    with connect() as connection:
        row = connection.execute("""SELECT i.id,i.payload,i.reviewed_at,c.name AS concept_name
            FROM study_items i JOIN projects p ON p.id=i.project_id JOIN concepts c ON c.id=i.concept_id
            WHERE i.id=%s AND i.project_id=%s AND p.user_id=%s AND i.kind='quiz' FOR UPDATE OF i""",
            (item_id, project_id, user_id)).fetchone()
        if not row:
            return False
        if (row["reviewed_at"] is not None) == reviewed:
            return True
        connection.execute("UPDATE study_items SET reviewed_at=CASE WHEN %s THEN CURRENT_TIMESTAMP ELSE NULL END WHERE id=%s",
                           (reviewed, item_id))
        connection.execute("""INSERT INTO study_review_events(project_id,user_id,item_id,question,concept_name,reviewed)
            VALUES(%s,%s,%s,%s,%s,%s)""", (project_id, user_id, item_id, row["payload"]["question"], row["concept_name"], reviewed))
        return True


def list_study_review_events(project_id: int, user_id: int, offset: int, limit: int) -> list[dict]:
    with connect() as connection:
        return connection.execute("""SELECT e.id,e.item_id,e.question,e.concept_name,e.reviewed,e.created_at
            FROM study_review_events e JOIN projects p ON p.id=e.project_id
            WHERE e.project_id=%s AND e.user_id=%s AND p.user_id=%s
            ORDER BY e.id DESC LIMIT %s OFFSET %s""", (project_id,user_id,user_id,limit,offset)).fetchall()
