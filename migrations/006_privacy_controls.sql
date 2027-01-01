-- Migration 006: Privacy controls, per-review visibility, batched score refreshes,
-- direct-access lockdown (RLS), atomic pending-change counter, and cohort waitlist.
-- Safe to run multiple times (uses IF NOT EXISTS and table-existence checks).
-- Applies to both production tables and test_* tables.

BEGIN;

-- ============================================================================
-- 1. Per-review visibility, identity-sharing consent, and direct-access lockdown
--    on reviews / test_reviews
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['reviews', 'test_reviews']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS visibility TEXT NOT NULL DEFAULT 'public',
        ADD COLUMN IF NOT EXISTS share_identities BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS disability_categories TEXT[],
        ADD COLUMN IF NOT EXISTS disability_visibility TEXT NOT NULL DEFAULT 'private',
        ADD COLUMN IF NOT EXISTS other_identities_visibility TEXT NOT NULL DEFAULT 'private',
        DROP CONSTRAINT IF EXISTS reviews_visibility_known,
        ADD CONSTRAINT reviews_visibility_known
          CHECK (visibility IN ('public', 'aggregates_only', 'withdrawn')),
        DROP CONSTRAINT IF EXISTS reviews_disability_visibility_known,
        ADD CONSTRAINT reviews_disability_visibility_known
          CHECK (disability_visibility IN ('public', 'aggregates_only', 'private')),
        DROP CONSTRAINT IF EXISTS reviews_other_identities_visibility_known,
        ADD CONSTRAINT reviews_other_identities_visibility_known
          CHECK (other_identities_visibility IN ('public', 'aggregates_only', 'private'))
    $sql$, tbl);

    EXECUTE format(
      'CREATE INDEX IF NOT EXISTS %I ON public.%I (user_id, created_at DESC)',
      tbl || '_user_id_created_at_idx',
      tbl
    );

    EXECUTE format(
      'CREATE INDEX IF NOT EXISTS %I ON public.%I (college_slug, visibility, rejected, created_at)',
      tbl || '_college_visibility_idx',
      tbl
    );

    -- Lock down direct public reads and writes: all access must go through the
    -- backend (service_role) so k-thresholds, batching, and coarsening cannot be bypassed.
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated',
      tbl
    );
    EXECUTE format('GRANT ALL ON public.%I TO service_role', tbl);
  END LOOP;
END $$;

-- ============================================================================
-- 2. Batched aggregate refresh tracking & college-level identity totals
--    on colleges / test_colleges
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['colleges', 'test_colleges']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS pending_review_updates INTEGER NOT NULL DEFAULT 0,
        ADD COLUMN IF NOT EXISTS last_aggregated_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS identity_summary JSONB
    $sql$, tbl);

    -- The site reads colleges only through the backend. Direct reads would show the
    -- counters above, and scores that are still below the review threshold.
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', tbl);
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM PUBLIC, anon, authenticated',
      tbl
    );
    EXECUTE format('GRANT ALL ON public.%I TO service_role', tbl);
  END LOOP;
END $$;

-- ============================================================================
-- 3. Atomic pending-change counter to prevent lost updates under concurrency
-- ============================================================================
CREATE OR REPLACE FUNCTION public.increment_college_pending_updates(
  use_test_tables BOOLEAN,
  target_slug TEXT
)
RETURNS TABLE(pending_review_updates INTEGER, last_aggregated_at TIMESTAMPTZ)
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
  tbl TEXT := CASE WHEN use_test_tables THEN 'test_colleges' ELSE 'colleges' END;
BEGIN
  IF use_test_tables IS NULL THEN
    RAISE EXCEPTION 'use_test_tables must be true or false';
  END IF;

  RETURN QUERY EXECUTE format($sql$
    UPDATE public.%I
    SET pending_review_updates = COALESCE(pending_review_updates, 0) + 1
    WHERE slug = $1
    RETURNING pending_review_updates, last_aggregated_at
  $sql$, tbl)
  USING target_slug;
END $$;

REVOKE ALL ON FUNCTION public.increment_college_pending_updates(BOOLEAN, TEXT)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.increment_college_pending_updates(BOOLEAN, TEXT)
  TO service_role;

-- ============================================================================
-- 4. Optional target school & direct-access lockdown on mailing list
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['emailing list', 'test_emailing list']
  LOOP
    CONTINUE WHEN to_regclass(format('public.%I', tbl)) IS NULL;

    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS target_college TEXT
    $sql$, tbl);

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
