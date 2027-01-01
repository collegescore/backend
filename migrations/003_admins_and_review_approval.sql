-- Migration 003: Administrators, and approval of written answers
-- Safe to run multiple times. Needs migrations 001 and 002.
-- To add an administrator, see "Administrators" in README.md.

-- ============================================================================
-- 1. Administrators. Only the backend's secret key can read or change this.
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.admins (
  user_id UUID PRIMARY KEY REFERENCES auth.users (id) ON DELETE CASCADE,
  added_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE public.admins ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.admins FROM PUBLIC, anon, authenticated;
GRANT ALL ON public.admins TO service_role;

-- ============================================================================
-- 2. Review approval
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  -- The test table's column was misspelled
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'test_reviews'
      AND column_name = 'reviewd_by_mod'
  ) AND NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'test_reviews'
      AND column_name = 'reviewed_by_mod'
  ) THEN
    ALTER TABLE public.test_reviews RENAME COLUMN reviewd_by_mod TO reviewed_by_mod;
  END IF;

  FOREACH tbl IN ARRAY ARRAY['reviews', 'test_reviews']
  LOOP
    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS reviewed_by_mod BOOLEAN DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS moderated_at TIMESTAMPTZ,
        ADD COLUMN IF NOT EXISTS moderated_by UUID,
        -- Older written answers were public by default. New ones now wait for
        -- approval. Reviews that are already here keep their settings.
        ALTER COLUMN show_accommodations SET DEFAULT FALSE,
        ALTER COLUMN show_challenges SET DEFAULT FALSE,
        ALTER COLUMN show_positive SET DEFAULT FALSE,
        ALTER COLUMN show_groups SET DEFAULT FALSE
    $sql$, tbl);
    -- Reviews are only written through the backend, so nobody can skip approval
    EXECUTE format(
      'REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON public.%I FROM anon, authenticated',
      tbl
    );
  END LOOP;
END $$;
