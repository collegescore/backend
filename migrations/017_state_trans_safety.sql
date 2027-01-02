-- Migration 017: State-level transgender safety & policy context
--
-- Adds `state_trans_safety` (and `test_state_trans_safety`), keyed by 2-letter
-- US state/territory code. Holds Movement Advancement Project (MAP) Gender
-- Identity Policy Tally and/or Erin in the Morning's Anti-Trans Legislative
-- Risk Assessment Map tiers.
--
-- Safe to run again.

BEGIN;

DO $$
DECLARE
  prefix TEXT;
BEGIN
  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    EXECUTE format($sql$
      CREATE TABLE IF NOT EXISTS public.%I (
        state TEXT PRIMARY KEY,
        data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
        collected_at TIMESTAMPTZ NOT NULL
      )
    $sql$, prefix || 'state_trans_safety');
    EXECUTE format(
      'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',
      prefix || 'state_trans_safety'
    );
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM anon, authenticated',
      prefix || 'state_trans_safety'
    );
    EXECUTE format(
      'GRANT ALL ON public.%I TO service_role',
      prefix || 'state_trans_safety'
    );
  END LOOP;
END $$;

COMMIT;

NOTIFY pgrst, 'reload schema';
