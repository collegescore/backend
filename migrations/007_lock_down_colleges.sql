-- Migration 007: Block direct access to colleges / test_colleges
-- Safe to run multiple times. Needs migration 006.
-- The site reads colleges only through the backend. Direct reads would show the counters
-- added in 006, which reveal when each review changed, and any scores that are still
-- below the review threshold.

BEGIN;

DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['colleges', 'test_colleges']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated',
      tbl
    );
    EXECUTE format('GRANT ALL ON public.%I TO service_role', tbl);
  END LOOP;
END $$;

NOTIFY pgrst, 'reload schema';

COMMIT;
