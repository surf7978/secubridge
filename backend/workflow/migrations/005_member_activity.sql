-- Additive account activity events. Apply only to the intended PostgreSQL DB.
CREATE TABLE IF NOT EXISTS public.sb_member_activity (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    subject uuid NOT NULL REFERENCES public.sb_password_accounts(subject) ON DELETE CASCADE,
    event_code text NOT NULL CHECK (event_code IN (
        'ACCOUNT_REGISTERED', 'LOGIN_SUCCEEDED', 'LOGOUT_SUCCEEDED',
        'PROFILE_UPDATED', 'AVATAR_UPDATED', 'VIEW_DASHBOARD',
        'VIEW_FINDINGS', 'VIEW_EVIDENCE', 'VIEW_REPORTS',
        'VIEW_REMEDIATION', 'VIEW_APPROVAL'
    )),
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS sb_member_activity_recent_idx
    ON public.sb_member_activity (created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS sb_member_activity_subject_idx
    ON public.sb_member_activity (subject, id DESC);

ALTER TABLE public.sb_member_activity ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sb_member_activity FROM PUBLIC;
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='anon') THEN
        REVOKE ALL ON public.sb_member_activity FROM anon;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname='authenticated') THEN
        REVOKE ALL ON public.sb_member_activity FROM authenticated;
    END IF;
END $$;
