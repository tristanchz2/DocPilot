import os

import psycopg
from psycopg.rows import dict_row


def connect() -> psycopg.Connection:
    url = os.environ.get(
        "DATABASE_URL",
        f"postgresql://elec5623:change-me-for-local-development@localhost:{os.environ.get('DB_PORT', '5433')}/elec5623",
    )
    try:
        return psycopg.connect(url, row_factory=dict_row)
    except psycopg.OperationalError:
        if "@db:" in url or "@db/" in url:
            port = os.environ.get("DB_PORT", "5433")
            local_url = url.replace("@db:5432", f"@localhost:{port}").replace("@db/", f"@localhost:{port}/")
            return psycopg.connect(local_url, row_factory=dict_row)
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
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_username_key")
        connection.execute("ALTER TABLE users ALTER COLUMN username TYPE TEXT")
        connection.execute("ALTER TABLE users DROP COLUMN IF EXISTS display_name")
        connection.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(320)")
        connection.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS is_verified BOOLEAN NOT NULL DEFAULT TRUE")
        connection.execute("ALTER TABLE users ALTER COLUMN is_verified SET DEFAULT TRUE")
        connection.execute("UPDATE users SET is_verified = TRUE WHERE is_verified = FALSE")
        connection.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS phone VARCHAR(30)")
        connection.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS birthday DATE")
        connection.execute("ALTER TABLE users ALTER COLUMN username SET DEFAULT ''")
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
            CREATE TABLE IF NOT EXISTS schema_migrations (
                name TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
                user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                title VARCHAR(200) NOT NULL,
                is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS is_pinned BOOLEAN NOT NULL DEFAULT FALSE")
        connection.execute("ALTER TABLE projects ADD COLUMN IF NOT EXISTS is_archived BOOLEAN NOT NULL DEFAULT FALSE")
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
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS project_documents_project_idx ON project_documents (project_id, created_at DESC)"
        )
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
        migration = connection.execute(
            """INSERT INTO schema_migrations (name) VALUES ('remove_default_test_user_v1')
               ON CONFLICT (name) DO NOTHING RETURNING name"""
        ).fetchone()
        if migration:
            connection.execute("DELETE FROM users WHERE lower(email) = 'user1@example.com'")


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


def list_projects(user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT id, title, is_pinned, is_archived, created_at, updated_at
               FROM projects
               WHERE user_id = %s
               ORDER BY is_pinned DESC, updated_at DESC, id DESC""",
            (user_id,),
        ).fetchall()


def find_project_by_id(project_id: int, user_id: int) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """SELECT id, title, is_pinned, is_archived, created_at, updated_at
               FROM projects
               WHERE id = %s AND user_id = %s""",
            (project_id, user_id),
        ).fetchone()


def create_project(user_id: int, title: str) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO projects (user_id, title)
               VALUES (%s, %s)
               RETURNING id, title, is_pinned, is_archived, created_at, updated_at""",
            (user_id, title),
        ).fetchone()


def update_project(project_id: int, user_id: int, title: str | None, is_pinned: bool | None, is_archived: bool | None) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE projects
               SET title = COALESCE(%s, title),
                   is_pinned = COALESCE(%s, is_pinned),
                   is_archived = COALESCE(%s, is_archived),
                   updated_at = CURRENT_TIMESTAMP
               WHERE id = %s AND user_id = %s
               RETURNING id, title, is_pinned, is_archived, created_at, updated_at""",
            (title, is_pinned, is_archived, project_id, user_id),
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


def create_project_document(
    project_id: int,
    user_id: int,
    filename: str,
    file_size: int,
    content_type: str,
    storage_key: str,
    total_chunks: int = 0,
    status: str = "ready",
) -> dict:
    with connect() as connection:
        return connection.execute(
            """INSERT INTO project_documents (
                   project_id, user_id, filename, file_size, content_type,
                   storage_key, total_chunks, status
               ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING id, project_id, user_id, filename, file_size, content_type,
                         storage_key, total_chunks, status, created_at, updated_at""",
            (
                project_id,
                user_id,
                filename,
                file_size,
                content_type,
                storage_key,
                total_chunks,
                status,
            ),
        ).fetchone()


def list_project_documents(project_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.file_size,
                      d.content_type, d.storage_key, d.total_chunks, d.status,
                      d.created_at, d.updated_at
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
                      d.created_at, d.updated_at
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s""",
            (document_id, user_id),
        ).fetchone()


def update_project_document_status(document_id: int, total_chunks: int, status: str) -> dict | None:
    with connect() as connection:
        return connection.execute(
            """UPDATE project_documents
               SET total_chunks = %s, status = %s, updated_at = CURRENT_TIMESTAMP
               WHERE id = %s
               RETURNING id, project_id, user_id, filename, file_size, content_type,
                         storage_key, total_chunks, status, created_at, updated_at""",
            (total_chunks, status, document_id),
        ).fetchone()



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
        connection.execute(
            "DELETE FROM project_documents WHERE id = %s",
            (document_id,),
        )
        return doc


def save_document_chunks(
    document_id: int,
    project_id: int,
    chunks: list[dict],
) -> None:
    if not chunks:
        return
    with connect() as connection:
        for chunk in chunks:
            chunk_index = chunk.get("chunk_index", 0)
            content = chunk.get("content", "")
            token_count = chunk.get("token_count", 0)
            embedding = chunk.get("embedding")

            if embedding and isinstance(embedding, list):
                vec_str = f"[{','.join(str(float(x)) for x in embedding)}]"
            else:
                vec_str = None

            connection.execute(
                """INSERT INTO document_chunks (
                       document_id, project_id, chunk_index, content, token_count, embedding
                   ) VALUES (%s, %s, %s, %s, %s, %s)""",
                (document_id, project_id, chunk_index, content, token_count, vec_str),
            )


def get_document_chunks(document_id: int, user_id: int) -> list[dict]:
    with connect() as connection:
        return connection.execute(
            """SELECT c.id, c.document_id, c.project_id, c.chunk_index,
                      c.content, c.token_count, c.created_at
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
                          c.content, c.token_count, d.filename,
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

