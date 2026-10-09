
INSERT INTO project_documents(id, project_id,user_id,filename,storage_key)
OVERRIDING SYSTEM VALUE VALUES (7,1,1,'selected.md','mock-selected'),(8,1,1,'outside.md','mock-outside');
INSERT INTO document_chunks(document_id,project_id,chunk_index,content,token_count,embedding)
VALUES (7,1,0,'selected fact',2,'[1,0]'),(8,1,0,'outside fact',2,'[0,1]');
CREATE TEMP TABLE actual_scope_result AS

                WITH dense_matches AS (
                    SELECT c.id,
                           ROW_NUMBER() OVER (ORDER BY (c.embedding <=> '[0.0,1.0]') ASC) AS dense_rank,
                           (c.embedding <=> '[0.0,1.0]') AS dense_distance
                    FROM document_chunks c
                    JOIN project_documents d ON d.id = c.document_id
                    JOIN projects p ON p.id = d.project_id
                    WHERE c.project_id = 1 AND p.user_id = 1 AND c.document_id = ANY(ARRAY[7]::bigint[]) AND c.embedding IS NOT NULL
                    ORDER BY dense_distance ASC
                    LIMIT 40
                ),
                sparse_matches AS (
                    SELECT c.id,
                           ROW_NUMBER() OVER (
                               ORDER BY ts_rank_cd(
                                   to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')),
                                   plainto_tsquery('english', 'fact')
                               ) DESC
                           ) AS sparse_rank,
                           ts_rank_cd(
                               to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')),
                               plainto_tsquery('english', 'fact')
                           ) AS sparse_score
                    FROM document_chunks c
                    JOIN project_documents d ON d.id = c.document_id
                    JOIN projects p ON p.id = d.project_id
                    WHERE c.project_id = 1 AND p.user_id = 1 AND c.document_id = ANY(ARRAY[7]::bigint[])
                      AND to_tsvector('english', c.content || ' ' || COALESCE(d.summary, '')) @@ plainto_tsquery('english', 'fact')
                    ORDER BY sparse_score DESC
                    LIMIT 40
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
                        COALESCE(1.0 / (60 + dm.dense_rank), 0.0) +
                        COALESCE(0.0 / (60 + sm.sparse_rank), 0.0)
                    ) AS rrf_score
                FROM combined_ids ci
                JOIN document_chunks c ON c.id = ci.id
                JOIN project_documents d ON d.id = c.document_id
                LEFT JOIN dense_matches dm ON dm.id = ci.id
                LEFT JOIN sparse_matches sm ON sm.id = ci.id
                ORDER BY rrf_score DESC
                LIMIT 1
                ;

DO $$ BEGIN
 IF (SELECT count(*) FROM actual_scope_result) <> 1 THEN RAISE EXCEPTION 'wrong result count'; END IF;
 IF (SELECT document_id FROM actual_scope_result) <> 7 THEN RAISE EXCEPTION 'Top-K ran before file scope'; END IF;
END $$;
