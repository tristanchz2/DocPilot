CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL,
    email VARCHAR(320),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    phone VARCHAR(30),
    birthday DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique
    ON users (lower(email)) WHERE email IS NOT NULL;

CREATE TABLE IF NOT EXISTS auth_tokens (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    purpose VARCHAR(30) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS projects (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    expert VARCHAR(20) NOT NULL DEFAULT 'basic',
    is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS projects_user_updated_idx
    ON projects (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS collections (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS collections_user_updated_idx
    ON collections (user_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS collection_projects (
    collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (collection_id, project_id)
);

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
);

CREATE TABLE IF NOT EXISTS user_preprocessor_settings (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_type VARCHAR(30) NOT NULL,
    tool VARCHAR(50) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, file_type)
);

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
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS project_documents_project_idx
    ON project_documents (project_id, created_at DESC);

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
);

CREATE INDEX IF NOT EXISTS document_chunks_document_idx
    ON document_chunks (document_id, chunk_index);

CREATE INDEX IF NOT EXISTS document_chunks_project_idx
    ON document_chunks (project_id);

CREATE INDEX IF NOT EXISTS document_chunks_content_tsv_idx
    ON document_chunks USING gin(to_tsvector('english', content));

CREATE TABLE IF NOT EXISTS concept_topics (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS concepts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    name_key VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    embedding vector,
    topic_id BIGINT REFERENCES concept_topics(id) ON DELETE SET NULL,
    parent_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (project_id, name_key)
);

CREATE TABLE IF NOT EXISTS concept_chunks (
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    PRIMARY KEY (concept_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS concept_chunks_document_idx
    ON concept_chunks (document_id);

CREATE INDEX IF NOT EXISTS concept_chunks_chunk_idx
    ON concept_chunks (chunk_id);

CREATE INDEX IF NOT EXISTS concepts_topic_idx
    ON concepts (topic_id);

CREATE INDEX IF NOT EXISTS concepts_parent_idx
    ON concepts (parent_id);

CREATE TABLE IF NOT EXISTS study_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('flashcard', 'quiz')),
    payload JSONB NOT NULL,
    starred BOOLEAN NOT NULL DEFAULT FALSE,
    mistake BOOLEAN NOT NULL DEFAULT FALSE,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    verification TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS study_items_project_idx
    ON study_items (project_id, kind, created_at);

CREATE INDEX IF NOT EXISTS study_items_concept_idx
    ON study_items (concept_id);

CREATE TABLE IF NOT EXISTS study_item_sources (
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS study_item_sources_chunk_idx
    ON study_item_sources (chunk_id);

CREATE TABLE IF NOT EXISTS study_attempts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    correct BOOLEAN NOT NULL,
    response JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS study_attempts_item_idx
    ON study_attempts (item_id, created_at);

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
    rule_checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS requirements_project_idx
    ON requirements (project_id, document_id, position);

CREATE TABLE IF NOT EXISTS requirement_chunks (
    requirement_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (requirement_id, chunk_id)
);

CREATE INDEX IF NOT EXISTS requirement_chunks_chunk_idx
    ON requirement_chunks (chunk_id);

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
);

CREATE INDEX IF NOT EXISTS requirement_links_project_idx
    ON requirement_links (project_id, relation);

CREATE INDEX IF NOT EXISTS requirement_links_target_idx
    ON requirement_links (target_id);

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
);

CREATE INDEX IF NOT EXISTS requirement_rules_fr_idx
    ON requirement_rules (project_id, fr_id);

CREATE INDEX IF NOT EXISTS requirement_rules_rule_idx
    ON requirement_rules (project_id, rule_id);

CREATE UNIQUE INDEX IF NOT EXISTS requirement_rules_global_unique
    ON requirement_rules (project_id, rule_id) WHERE scope = 'global';

CREATE TABLE IF NOT EXISTS requirement_rule_overrides (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    rule_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    status VARCHAR(10) NOT NULL DEFAULT 'dismissed' CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);

CREATE INDEX IF NOT EXISTS requirement_rule_overrides_fr_idx
    ON requirement_rule_overrides (project_id, fr_id);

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
);

CREATE INDEX IF NOT EXISTS assessments_project_idx
    ON assessments (project_id, created_at DESC);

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
);

CREATE INDEX IF NOT EXISTS assessment_questions_assessment_idx
    ON assessment_questions (assessment_id, position);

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
);

CREATE INDEX IF NOT EXISTS assessment_attempts_assessment_idx
    ON assessment_attempts (assessment_id, started_at DESC);

CREATE TABLE IF NOT EXISTS concept_reviews (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    based_on INT NOT NULL DEFAULT 0,
    wrong_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS concept_reviews_concept_idx
    ON concept_reviews (concept_id, created_at DESC);



-- Additive and idempotent. Existing documents are deliberately not backfilled.
CREATE TABLE IF NOT EXISTS document_fulltexts (
    document_id BIGINT PRIMARY KEY REFERENCES project_documents(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    markdown TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    completeness TEXT NOT NULL CHECK (completeness IN ('complete', 'partial', 'unknown')),
    tool TEXT NOT NULL,
    notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_ranges JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
