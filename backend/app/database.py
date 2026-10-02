import os

import psycopg
from psycopg.rows import dict_row


def connect() -> psycopg.Connection:
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def initialize_database() -> None:
    with connect() as connection:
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


def refresh_unverified_user(user_id: int, username: str, password_hash: str) -> dict:
    with connect() as connection:
        return connection.execute(
            """UPDATE users SET username = %s, password_hash = %s, updated_at = CURRENT_TIMESTAMP
               WHERE id = %s AND is_verified = FALSE
               RETURNING id, username, email, phone, birthday, is_active, is_verified""",
            (username, password_hash, user_id),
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


def store_token(user_id: int, token_hash: str, purpose: str, expires_at) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE auth_tokens SET used_at = CURRENT_TIMESTAMP WHERE user_id = %s AND purpose = %s AND used_at IS NULL",
            (user_id, purpose),
        )
        connection.execute(
            "INSERT INTO auth_tokens (user_id, token_hash, purpose, expires_at) VALUES (%s, %s, %s, %s)",
            (user_id, token_hash, purpose, expires_at),
        )


def consume_token(token_hash: str, purpose: str) -> dict | None:
    with connect() as connection:
        token = connection.execute(
            """UPDATE auth_tokens SET used_at = CURRENT_TIMESTAMP
               WHERE token_hash = %s AND purpose = %s AND used_at IS NULL AND expires_at > CURRENT_TIMESTAMP
               RETURNING user_id""",
            (token_hash, purpose),
        ).fetchone()
        return token


def verify_user(user_id: int) -> None:
    with connect() as connection:
        connection.execute("UPDATE users SET is_verified = TRUE, updated_at = CURRENT_TIMESTAMP WHERE id = %s", (user_id,))


def update_password(user_id: int, password_hash: str) -> None:
    with connect() as connection:
        connection.execute(
            "UPDATE users SET password_hash = %s, updated_at = CURRENT_TIMESTAMP WHERE id = %s",
            (password_hash, user_id),
        )


def delete_unverified_user(user_id: int) -> None:
    with connect() as connection:
        connection.execute("DELETE FROM users WHERE id = %s AND is_verified = FALSE", (user_id,))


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
