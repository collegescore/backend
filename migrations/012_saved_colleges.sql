-- Migration 012: Colleges that signed-in people save
--
-- Which colleges someone saves is private. Only the backend can read this table, and it
-- only shows people their own list. Deleting an account deletes its list.
--
-- Applies to both the production tables and the test_ tables. Safe to run again.

BEGIN;

DO $$
DECLARE
  prefix TEXT;
BEGIN
  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    CONTINUE WHEN to_regclass('public.' || prefix || 'colleges') IS NULL;

    EXECUTE format($sql$
      CREATE TABLE IF NOT EXISTS public.%I (
        user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
        college_slug TEXT NOT NULL
          REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        PRIMARY KEY (user_id, college_slug)
      )
    $sql$, prefix || 'saved_colleges', prefix || 'colleges');
    EXECUTE format(
      'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', prefix || 'saved_colleges'
    );
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated',
      prefix || 'saved_colleges'
    );
    EXECUTE format(
      'GRANT ALL ON public.%I TO service_role', prefix || 'saved_colleges'
    );
  END LOOP;
END $$;

COMMIT;

-- Let Supabase's API see the new tables straight away
NOTIFY pgrst, 'reload schema';
