-- Additive migration. Run only after review against the intended PostgreSQL database.
CREATE TABLE IF NOT EXISTS public.sb_password_accounts (
    subject uuid PRIMARY KEY,
    username text NOT NULL UNIQUE,
    password_hash text NOT NULL,
    email text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT sb_password_username_format CHECK (username ~ '^[a-z0-9_]{4,32}$'),
    CONSTRAINT sb_password_email_length CHECK (length(email) BETWEEN 3 AND 254)
);

CREATE TABLE IF NOT EXISTS public.sb_password_sessions (
    token_hash bytea PRIMARY KEY CHECK (octet_length(token_hash) = 32),
    subject uuid NOT NULL REFERENCES public.sb_password_accounts(subject),
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE public.sb_password_accounts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.sb_password_sessions ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sb_password_accounts, public.sb_password_sessions FROM PUBLIC;

CREATE TABLE IF NOT EXISTS public.sb_password_limits (
    key_hash bytea NOT NULL,
    window_start bigint NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0),
    PRIMARY KEY (key_hash, window_start)
);
ALTER TABLE public.sb_password_limits ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sb_password_limits FROM PUBLIC;
-- Supabase default privileges can grant API roles access independently of PUBLIC.
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.sb_password_accounts, public.sb_password_sessions, public.sb_password_limits FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.sb_password_accounts, public.sb_password_sessions, public.sb_password_limits FROM authenticated;
    END IF;
END $$;
