-- User-approved project context and account-level answer preferences.
-- RLS is enabled with no client policies. This table is for the backend DB connection.
CREATE TABLE IF NOT EXISTS public.user_memories (
    user_id TEXT NOT NULL CHECK (char_length(user_id) BETWEEN 1 AND 128),
    project_id TEXT NOT NULL CHECK (char_length(project_id) BETWEEN 1 AND 128),
    kind TEXT NOT NULL CHECK (kind IN ('project_context', 'answer_preference')),
    key TEXT NOT NULL CHECK (char_length(key) BETWEEN 1 AND 128),
    value TEXT NOT NULL CHECK (char_length(value) BETWEEN 1 AND 300),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, project_id, kind, key),
    CONSTRAINT user_memories_scope_matches_kind CHECK (
        (kind = 'project_context' AND project_id <> '*')
        OR (kind = 'answer_preference' AND project_id = '*')
    )
);

ALTER TABLE public.user_memories ENABLE ROW LEVEL SECURITY;
