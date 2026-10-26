"""Unified mistake evidence, with independent status for each attempt/question."""
from ... import database as db

SQL = """
WITH mistakes AS (
 SELECT i.kind AS source, a.id AS attempt_id, i.id AS question_id,
        i.concept_id, c.name AS concept_name, i.payload,
        a.response, NULL::jsonb AS marking, a.created_at
 FROM study_attempts a JOIN study_items i ON i.id=a.item_id
 JOIN concepts c ON c.id=i.concept_id JOIN projects p ON p.id=i.project_id
 WHERE i.project_id=%(project)s AND p.user_id=%(user)s AND a.user_id=%(user)s AND NOT a.correct
 UNION ALL
 SELECT 'assessment', a.id, q.id, q.concept_id, COALESCE(c.name,'Assessment'), q.payload,
        jsonb_build_object('answer',a.answers->q.id::text),
        (a.marking->q.id::text) || jsonb_build_object('total',q.marks),
        COALESCE(a.submitted_at,a.started_at)
 FROM assessment_attempts a JOIN assessments x ON x.id=a.assessment_id
 JOIN assessment_questions q ON q.assessment_id=x.id
 JOIN projects p ON p.id=x.project_id LEFT JOIN concepts c ON c.id=q.concept_id
 WHERE x.project_id=%(project)s AND p.user_id=%(user)s AND a.user_id=%(user)s
   AND a.status IN ('submitted','marked')
   AND CASE WHEN jsonb_typeof(a.marking->q.id::text->'awarded')='number'
       THEN (a.marking->q.id::text->>'awarded')::numeric < q.marks ELSE FALSE END
)
SELECT m.*,COALESCE(r.status,'not_reviewed') AS review_status,r.updated_at AS reviewed_updated_at
FROM mistakes m LEFT JOIN mistake_review_status r
 ON r.project_id=%(project)s AND r.user_id=%(user)s AND r.source=m.source
 AND r.attempt_id=m.attempt_id AND r.question_id=m.question_id
WHERE (%(source)s='all' OR m.source=%(source)s)
 AND (%(attempt)s::bigint IS NULL OR m.attempt_id=%(attempt)s)
 AND (%(question)s::bigint IS NULL OR m.question_id=%(question)s)
ORDER BY m.created_at DESC,m.source,m.attempt_id DESC,m.question_id DESC
LIMIT %(limit)s OFFSET %(offset)s
"""


def list_mistakes(project_id, user_id, source='all', offset=0, limit=20, attempt_id=None, question_id=None):
    with db.connect() as connection:
        return connection.execute(SQL, {'project': project_id, 'user': user_id, 'source': source,
            'offset': offset, 'limit': limit, 'attempt': attempt_id, 'question': question_id}).fetchall()


def update_status(project_id, user_id, source, attempt_id, question_id, status):
    with db.connect() as connection:
        # Lock the owning project while authorizing and updating its status record.
        owner = connection.execute('SELECT id FROM projects WHERE id=%s AND user_id=%s FOR KEY SHARE',
                                   (project_id,user_id)).fetchone()
        if not owner:
            raise LookupError('Project not found')
        rows = connection.execute(SQL, {'project': project_id, 'user': user_id, 'source': source,
            'offset': 0, 'limit': 1, 'attempt': attempt_id, 'question': question_id}).fetchall()
        if not rows:
            raise LookupError('Mistake not found')
        result = connection.execute("""INSERT INTO mistake_review_status
            (project_id,user_id,source,attempt_id,question_id,status) VALUES(%s,%s,%s,%s,%s,%s)
            ON CONFLICT(project_id,user_id,source,attempt_id,question_id) DO UPDATE
            SET status=EXCLUDED.status,updated_at=CASE WHEN mistake_review_status.status=EXCLUDED.status
                THEN mistake_review_status.updated_at ELSE CURRENT_TIMESTAMP END
            RETURNING status AS review_status,updated_at AS reviewed_updated_at""",
            (project_id,user_id,source,attempt_id,question_id,status)).fetchone()
        return {**rows[0],**result}
