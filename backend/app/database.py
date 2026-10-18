import os
import re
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
    from .services.cancellable_chat_service import CURRENT_TRANSPORT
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
                role VARCHAR(20) NOT NULL DEFAULT 'update' CHECK (role IN ('base', 'update')),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS project_documents_project_idx ON project_documents (project_id, created_at DESC)"
        )
        connection.execute("ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'update'")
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
                    embedding TEXT,
                    summary TEXT,
                    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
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
                source VARCHAR(20) NOT NULL DEFAULT 'document' CHECK (source IN ('document', 'note')),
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
                explanation TEXT NOT NULL DEFAULT '',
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS requirement_versions (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                number INT NOT NULL,
                trigger VARCHAR(40) NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                summary JSONB NOT NULL DEFAULT '{}'::jsonb,
                snapshot JSONB NOT NULL,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (project_id, number)
            )
            """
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
            "CREATE INDEX IF NOT EXISTS requirement_versions_project_idx ON requirement_versions (project_id, number DESC)"
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS assessment_attempts_assessment_idx
                ON assessment_attempts (assessment_id, started_at DESC);
            """
        )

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
    role: str = "update",
) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO project_documents (
                   project_id, user_id, filename, file_size, content_type,
                   storage_key, total_chunks, status, processing_stage, error_message, summary, role
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, project_id, user_id, filename, file_size, content_type,
                         storage_key, total_chunks, status, processing_stage, error_message,
                         summary, role, created_at, updated_at""",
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
                role,
            ),
        ).fetchone()


def list_project_documents(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.file_size,
                      d.content_type, d.storage_key, d.total_chunks, d.status,
                      d.processing_stage, d.error_message, d.summary, d.role, d.created_at, d.updated_at
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = %s AND p.user_id = %s
               ORDER BY d.created_at ASC""",
            (project_id, user_id),
        ).fetchall()


def get_project_document(document_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.file_size,
                      d.content_type, d.storage_key, d.total_chunks, d.status,
                      d.processing_stage, d.error_message, d.summary, d.role, d.created_at, d.updated_at
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s""",
            (document_id, user_id),
        ).fetchone()


def set_document_role(document_id: int, project_id: int, user_id: int, role: str) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE project_documents d
               SET role = %s, updated_at = CURRENT_TIMESTAMP
               FROM projects p
               WHERE d.id = %s AND d.project_id = %s AND p.id = d.project_id AND p.user_id = %s
               RETURNING d.id, d.project_id, d.user_id, d.filename, d.file_size,
                         d.content_type, d.storage_key, d.total_chunks, d.status,
                         d.processing_stage, d.error_message, d.summary, d.role, d.created_at, d.updated_at""",
            (role, document_id, project_id, user_id),
        ).fetchone()


def base_documents(project_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT id, filename, status
               FROM project_documents
               WHERE project_id = %s AND role = 'base'
               ORDER BY created_at ASC, id ASC""",
            (project_id,),
        ).fetchall()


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
                            summary, created_at, updated_at"""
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
                         summary, created_at, updated_at""",
            (document_id,),
        ).fetchone()
        if document:
            connection.execute("DELETE FROM document_chunks WHERE document_id = %s", (document_id,))
            connection.execute("DELETE FROM requirements WHERE document_id = %s", (document_id,))
            if connection.execute("SELECT to_regclass('document_fulltexts') AS name").fetchone()["name"]:
                connection.execute("DELETE FROM document_fulltexts WHERE document_id = %s", (document_id,))
        return document


def delete_project_document(document_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        doc = connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.storage_key
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s""",
            (document_id, user_id),
        ).fetchone()
        if not doc:
            return None
        _lock_project(connection, doc["project_id"])
        connection.execute(
            "DELETE FROM project_documents WHERE id = %s",
            (document_id,),
        )
        _prune_ungrounded_study_data(connection, doc["project_id"])
        _apply_decisions(connection, doc["project_id"])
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
            embedding = chunk.get("embedding")
            summary = chunk.get("summary")

            if embedding and isinstance(embedding, list):
                vec_str = f"[{','.join(str(float(x)) for x in embedding)}]"
            else:
                vec_str = None

            row = connection.execute(
                """INSERT INTO document_chunks (
                       document_id, project_id, chunk_index, content, token_count, embedding, summary
                   ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (document_id, project_id, chunk_index, content, token_count, vec_str, summary),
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
           WHERE l.project_id = %s AND l.resolution = 'keep_source' AND r.id = l.target_id""",
        (project_id,),
    )
    connection.execute(
        """UPDATE requirements r SET status = 'superseded', superseded_by = l.target_id
           FROM requirement_links l
           WHERE l.project_id = %s AND l.resolution = 'keep_target' AND r.id = l.source_id""",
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


def save_document_concepts(project_id: int, document_id: int, concepts: list[dict]) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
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
                       i.starred, i.mistake, i.verified, i.verification, i.created_at,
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
                      c.content, c.token_count, c.summary, c.created_at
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
                          c.content, c.token_count, d.filename, d.summary AS document_summary,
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


def sparse_query(text: str) -> str:
    terms = []
    for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9'-]*", text or ""):
        word = token.strip("'-").lower()
        if len(word) > 1 and word not in SPARSE_STOPWORDS and word not in terms:
            terms.append(word)
    return " | ".join(terms[:24])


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
    clean_query = sparse_query(query_text)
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
                                   to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')),
                                   to_tsquery('english', %s)
                               ) DESC
                           ) AS sparse_rank,
                           ts_rank_cd(
                               to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')),
                               to_tsquery('english', %s)
                           ) AS sparse_score
                    FROM document_chunks c
                    JOIN project_documents d ON d.id = c.document_id
                    JOIN projects p ON p.id = d.project_id
                    WHERE c.project_id = %s AND p.user_id = %s{scope_sql}
                      AND to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')) @@ to_tsquery('english', %s)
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
                    d.filename,
                    d.summary AS document_summary,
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
                          c.content, c.token_count, d.filename, d.summary AS document_summary,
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
                                      to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')),
                                      to_tsquery('english', %s)
                                  ) AS score
                           FROM document_chunks c
                           JOIN project_documents d ON d.id = c.document_id
                           JOIN projects p ON p.id = d.project_id
                           WHERE c.project_id = %s AND p.user_id = %s{scope_sql}
                             AND to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')) @@ to_tsquery('english', %s)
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
                        target = (c["content"] + " " + (c.get("document_summary") or "")).lower()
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


def replace_document_requirements(project_id: int, document_id: int, requirements: list[dict]) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute("DELETE FROM requirements WHERE document_id = %s", (document_id,))
        for position, requirement in enumerate(requirements):
            requirement_id = connection.execute(
                """INSERT INTO requirements (project_id, document_id, code, title, text, kind, priority, feature, position, embedding)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                   RETURNING id""",
                (
                    project_id,
                    document_id,
                    requirement["code"],
                    requirement["title"],
                    requirement["text"],
                    requirement["kind"],
                    requirement["priority"],
                    requirement["feature"],
                    position,
                    _vector_literal(requirement.get("embedding")),
                ),
            ).fetchone()["id"]
            for chunk_id in requirement["chunk_ids"]:
                connection.execute(
                    "INSERT INTO requirement_chunks (requirement_id, chunk_id) VALUES (%s, %s) ON CONFLICT DO NOTHING",
                    (requirement_id, chunk_id),
                )


REQUIREMENT_SELECT = """SELECT r.id, r.project_id, r.document_id, r.source, r.status, r.superseded_by, COALESCE(d.filename, '') AS filename, r.code, r.title,
                      r.text, r.kind, r.priority, r.feature, r.position, r.created_at,
                      COALESCE(ARRAY_AGG(rc.chunk_id ORDER BY rc.chunk_id) FILTER (WHERE rc.chunk_id IS NOT NULL), '{}')
                          AS chunk_ids
               FROM requirements r
               JOIN projects p ON p.id = r.project_id
               LEFT JOIN project_documents d ON d.id = r.document_id
               LEFT JOIN requirement_chunks rc ON rc.requirement_id = r.id"""
REQUIREMENT_ORDER = "ORDER BY (r.document_id IS NULL) ASC, d.created_at ASC NULLS LAST, d.id ASC NULLS LAST, r.position ASC, r.created_at ASC, r.id ASC"


def list_project_requirements(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            f"""{REQUIREMENT_SELECT}
               WHERE r.project_id = %s AND p.user_id = %s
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


def create_requirement_note(project_id: int, title: str, text: str, kind: str, feature: str, code: str, embedding) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO requirements (project_id, document_id, source, code, title, text, kind, priority, feature, position, embedding)
               VALUES (%s, NULL, 'note', %s, %s, %s, %s, '', %s, 0, %s)
               RETURNING id""",
            (project_id, code, title, text, kind, feature, _vector_literal(embedding)),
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


def list_requirement_documents(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id AS document_id, d.filename, d.status, d.processing_stage, d.error_message, d.role,
                      (SELECT COUNT(*) FROM requirements r WHERE r.document_id = d.id) AS count
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.project_id = %s AND p.user_id = %s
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
                WHERE d.project_id = %s AND p.user_id = %s AND d.status = 'ready' {scope}
                ORDER BY d.created_at ASC, d.id ASC""",
            params,
        ).fetchall()


def find_requirement(requirement_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT r.id, r.project_id, r.document_id, r.code, r.title, r.text, r.kind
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
                      COALESCE(d.filename, 'Note') AS filename, COALESCE(d.role, 'update') AS role, r.analysed_at,
                      (r.embedding IS NOT NULL) AS embedded
               FROM requirements r
               LEFT JOIN project_documents d ON d.id = r.document_id
               WHERE r.project_id = %s
               {REQUIREMENT_ORDER}""",
            (project_id,),
        ).fetchall()


def embedding_neighbours(project_id: int, requirement_id: int, limit: int) -> list[int]:
    with connect() as connection:
        try:
            rows = connection.execute(
                """SELECT n.id
                   FROM requirements r
                   JOIN requirements n ON n.project_id = r.project_id AND n.id <> r.id
                   WHERE r.id = %s AND r.project_id = %s AND r.embedding IS NOT NULL AND n.embedding IS NOT NULL AND n.status = 'active'
                   ORDER BY n.embedding <=> r.embedding ASC
                   LIMIT %s""",
                (requirement_id, project_id, limit),
            ).fetchall()
        except Exception:
            connection.rollback()
            return []
    return [row["id"] for row in rows]


def count_unanalysed_requirements(project_id: int) -> int:
    with connect() as connection:
        return connection.execute(
            "SELECT COUNT(*) AS total FROM requirements WHERE project_id = %s AND analysed_at IS NULL AND status = 'active'",
            (project_id,),
        ).fetchone()["total"]


def reset_requirement_analysis(project_id: int) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        connection.execute("UPDATE requirements SET analysed_at = NULL WHERE project_id = %s", (project_id,))


def replace_requirement_links(project_id: int, requirement_ids: list[int], links: list[dict]) -> None:
    with connect() as connection:
        _lock_project(connection, project_id)
        decided = connection.execute(
            """SELECT source_id, target_id, relation, resolution, resolution_note, resolved_at
               FROM requirement_links
               WHERE project_id = %s AND resolution <> ''
                 AND (source_id = ANY(%s::bigint[]) OR target_id = ANY(%s::bigint[]))""",
            (project_id, requirement_ids, requirement_ids),
        ).fetchall()
        decisions = {(frozenset((row["source_id"], row["target_id"])), row["relation"]): row for row in decided}
        connection.execute(
            """DELETE FROM requirement_links
               WHERE project_id = %s AND (source_id = ANY(%s::bigint[]) OR target_id = ANY(%s::bigint[]))
                 AND NOT (resolution = 'keep_source' AND target_id <> ALL(%s::bigint[]))
                 AND NOT (resolution = 'keep_target' AND source_id <> ALL(%s::bigint[]))""",
            (project_id, requirement_ids, requirement_ids, requirement_ids, requirement_ids),
        )
        for link in links:
            kept = decisions.get((frozenset((link["source_id"], link["target_id"])), link["relation"]))
            connection.execute(
                """INSERT INTO requirement_links (project_id, source_id, target_id, relation, explanation, resolution, resolution_note, resolved_at)
                   SELECT %s, %s, %s, %s, %s, %s, %s, %s
                   WHERE EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                     AND EXISTS (SELECT 1 FROM requirements WHERE id = %s AND project_id = %s)
                   ON CONFLICT (source_id, target_id) DO UPDATE SET
                       relation = EXCLUDED.relation,
                       explanation = EXCLUDED.explanation,
                       resolution = EXCLUDED.resolution,
                       resolution_note = EXCLUDED.resolution_note,
                       resolved_at = EXCLUDED.resolved_at,
                       created_at = CURRENT_TIMESTAMP""",
                (
                    project_id, link["source_id"], link["target_id"], link["relation"], link["explanation"],
                    kept["resolution"] if kept else "", kept["resolution_note"] if kept else "", kept["resolved_at"] if kept else None,
                    link["source_id"], project_id, link["target_id"], project_id,
                ),
            )
        connection.execute(
            "UPDATE requirements SET analysed_at = CURRENT_TIMESTAMP WHERE project_id = %s AND id = ANY(%s::bigint[])",
            (project_id, requirement_ids),
        )
        _apply_decisions(connection, project_id)


def list_requirement_links(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT l.id, l.source_id, l.target_id, l.relation, l.explanation, l.resolution, l.resolution_note, l.resolved_at, l.created_at
               FROM requirement_links l
               JOIN projects p ON p.id = l.project_id
               JOIN requirements s ON s.id = l.source_id
               JOIN requirements t ON t.id = l.target_id
               WHERE l.project_id = %s AND p.user_id = %s
                 AND (l.resolution <> '' OR (s.status = 'active' AND t.status = 'active'))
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
               RETURNING l.id, l.source_id, l.target_id, l.relation, l.explanation, l.resolution, l.resolution_note, l.resolved_at, l.created_at""",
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


def latest_requirement_version(project_id: int, connection=None) -> dict | None:
    query = """SELECT id, number, trigger, label, summary, snapshot, created_at
               FROM requirement_versions
               WHERE project_id = %s
               ORDER BY number DESC
               LIMIT 1"""
    if connection is not None:
        return connection.execute(query, (project_id,)).fetchone()
    with connect() as fresh:
        return fresh.execute(query, (project_id,)).fetchone()


def insert_requirement_version(project_id: int, number: int, trigger: str, label: str, summary: dict, snapshot: dict, connection=None) -> dict:
    query = """INSERT INTO requirement_versions (project_id, number, trigger, label, summary, snapshot)
               VALUES (%s, %s, %s, %s, %s, %s)
               RETURNING id, number, trigger, label, summary, snapshot, created_at"""
    params = (project_id, number, trigger, label, Jsonb(summary), Jsonb(snapshot))
    if connection is not None:
        return connection.execute(query, params).fetchone()
    with connect() as fresh:
        return fresh.execute(query, params).fetchone()


def list_requirement_versions(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT v.id, v.number, v.trigger, v.label, v.summary, v.snapshot, v.created_at
               FROM requirement_versions v
               JOIN projects p ON p.id = v.project_id
               WHERE v.project_id = %s AND p.user_id = %s
               ORDER BY v.number DESC""",
            (project_id, user_id),
        ).fetchall()


def get_requirement_version(version_id: int, project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT v.id, v.number, v.trigger, v.label, v.summary, v.snapshot, v.created_at
               FROM requirement_versions v
               JOIN projects p ON p.id = v.project_id
               WHERE v.id = %s AND v.project_id = %s AND p.user_id = %s""",
            (version_id, project_id, user_id),
        ).fetchone()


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
