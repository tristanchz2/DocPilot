"""Document lifecycle SQL; cross-domain deletion hooks share its transaction."""
from .common import lock_project


def create_project_document(
    project_id: int, user_id: int, filename: str, file_size: int,
    content_type: str, storage_key: str, total_chunks: int = 0,
    status: str = 'ready', processing_stage: str = 'completed',
    error_message: str | None = None, summary: str | None = None,
    category: str = 'requirements', *, connection_factory,
) -> dict:
    with connection_factory() as connection:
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


def list_project_documents(project_id: int, user_id: int, *, connection_factory) -> list[dict]:
    with connection_factory() as connection:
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


def get_project_document(document_id: int, user_id: int, *, connection_factory) -> dict | None:
    with connection_factory() as connection:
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
    document_id: int, total_chunks: int, status: str,
    processing_stage: str | None = None, error_message: str | None = None,
    summary: str | None = None, *, connection_factory,
) -> dict | None:
    with connection_factory() as connection:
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


def fail_unfinished_documents(error_message: str, document_id: int | None=None, *, connection_factory) -> list[int]:
    sql = """UPDATE project_documents
             SET status = 'failed', error_message = %s, updated_at = CURRENT_TIMESTAMP
             WHERE status = 'processing'"""
    params: list = [error_message]
    if document_id is not None:
        sql += " AND id = %s"
        params.append(document_id)
    with connection_factory() as connection:
        rows = connection.execute(sql + " RETURNING id", tuple(params)).fetchall()
    return [row["id"] for row in rows]


def restart_failed_document(document_id: int, *, connection_factory) -> dict | None:
    with connection_factory() as connection:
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
    document_id: int, user_id: int, delete_rules: bool = False, delete_frs: bool = False,
    *, connection_factory, prune_ungrounded_study_data, apply_decisions,
) -> dict | None:
    """Soft-delete a document, optionally taking its requirements with it.

    The row stays behind (marked with ``deleted_at``) so anything the user chose to
    keep still knows which document it came from. The file and its chunks are gone
    either way, so the requirements can no longer be re-derived.
    """
    with connection_factory() as connection:
        doc = connection.execute(
            """SELECT d.id, d.project_id, d.user_id, d.filename, d.storage_key
               FROM project_documents d
               JOIN projects p ON p.id = d.project_id
               WHERE d.id = %s AND p.user_id = %s AND d.deleted_at IS NULL""",
            (document_id, user_id),
        ).fetchone()
        if not doc:
            return None
        lock_project(connection, doc["project_id"])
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
        prune_ungrounded_study_data(connection, doc["project_id"])
        apply_decisions(connection, doc["project_id"])
        doc["deleted_rules"] = delete_rules
        doc["deleted_frs"] = delete_frs
        return doc


def count_processing_documents(project_id: int, *, connection_factory) -> int:
    with connection_factory() as connection:
        return connection.execute(
            "SELECT COUNT(*) AS total FROM project_documents WHERE project_id = %s AND status = 'processing'",
            (project_id,),
        ).fetchone()["total"]
