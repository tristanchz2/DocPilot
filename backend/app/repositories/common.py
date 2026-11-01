"""Shared SQL primitives; transaction ownership stays with the caller."""


def lock_project(connection, project_id: int) -> None:
    connection.execute("SELECT pg_advisory_xact_lock(%s)", (project_id,))


def vector_literal(embedding) -> str | None:
    if embedding and isinstance(embedding, list):
        return f"[{','.join(str(float(x)) for x in embedding)}]"
    return None
