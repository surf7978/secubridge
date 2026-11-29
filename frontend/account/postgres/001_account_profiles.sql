-- 수동 검토·적용용. 앱 시작 시 자동 실행하지 않는다.
BEGIN;
CREATE TABLE IF NOT EXISTS public.sb_account_profiles (
    issuer TEXT NOT NULL CHECK (length(btrim(issuer)) > 0),
    subject TEXT NOT NULL CHECK (length(btrim(subject)) > 0),
    display_name TEXT NOT NULL CHECK (
        char_length(btrim(display_name)) BETWEEN 1 AND 40
        AND display_name !~ '[[:cntrl:]]'
    ),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (issuer, subject)
);
ALTER TABLE public.sb_account_profiles ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.sb_account_profiles FROM PUBLIC, anon, authenticated;
GRANT SELECT, INSERT ON public.sb_account_profiles TO service_role;
COMMIT;
