CREATE TABLE IF NOT EXISTS public.sb_password_profiles (
    subject uuid PRIMARY KEY REFERENCES public.sb_password_accounts(subject) ON DELETE CASCADE,
    display_name text NOT NULL CHECK (char_length(display_name) BETWEEN 2 AND 30),
    avatar bytea CHECK (avatar IS NULL OR octet_length(avatar) <= 262144),
    avatar_mime text CHECK (avatar_mime IS NULL OR avatar_mime IN ('image/png', 'image/jpeg')),
    updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.sb_password_profiles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sb_password_profiles FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.sb_password_profiles FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.sb_password_profiles FROM authenticated;
    END IF;
END $$;
