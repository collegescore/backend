-- Migration 001: Support revised 4-step review form and optional rich college metadata
-- Safe to run multiple times (uses IF NOT EXISTS and table-existence checks).
-- Applies to both production tables (colleges, reviews) and test tables (test_colleges, test_reviews).

-- ============================================================================
-- 1. Reviews & test_reviews table additions + safe TEXT[] -> TEXT conversion
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['reviews', 'test_reviews']
  LOOP
    IF to_regclass('public.' || tbl) IS NULL THEN
      CONTINUE;
    END IF;

    EXECUTE format($sql$
      ALTER TABLE %I
        ADD COLUMN IF NOT EXISTS relationship_to_university TEXT,
        ADD COLUMN IF NOT EXISTS attendance_years_start INTEGER,
        ADD COLUMN IF NOT EXISTS attendance_years_end INTEGER,
        ADD COLUMN IF NOT EXISTS accessibility_rating NUMERIC(3, 2),
        ADD COLUMN IF NOT EXISTS safety_rating NUMERIC(3, 2),
        ADD COLUMN IF NOT EXISTS inclusivity_rating NUMERIC(3, 2),
        ADD COLUMN IF NOT EXISTS experience_text TEXT,
        ADD COLUMN IF NOT EXISTS show_experience BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS show_identity_text BOOLEAN NOT NULL DEFAULT FALSE,
        ADD COLUMN IF NOT EXISTS topics TEXT[],
        ADD COLUMN IF NOT EXISTS category_ratings JSONB,
        ADD COLUMN IF NOT EXISTS age_category TEXT,
        ADD COLUMN IF NOT EXISTS race_ethnicity TEXT,
        ADD COLUMN IF NOT EXISTS race_ethnicity_text TEXT,
        ADD COLUMN IF NOT EXISTS first_generation_student TEXT
    $sql$, tbl);

    -- Convert legacy TEXT[] identity columns to TEXT and preserve visibility
    -- for rows that already had constrained multi-select tags.
    IF EXISTS (
      SELECT 1
      FROM information_schema.columns
      WHERE table_schema = 'public'
        AND table_name = tbl
        AND column_name = 'disability_identity'
        AND data_type = 'ARRAY'
    ) THEN
      EXECUTE format(
        'UPDATE %I SET show_identity_text = TRUE WHERE disability_identity IS NOT NULL AND cardinality(disability_identity) > 0',
        tbl
      );
      EXECUTE format(
        'ALTER TABLE %I ALTER COLUMN disability_identity TYPE TEXT USING array_to_string(disability_identity, '', '')',
        tbl
      );
    END IF;

    IF EXISTS (
      SELECT 1
      FROM information_schema.columns
      WHERE table_schema = 'public'
        AND table_name = tbl
        AND column_name = 'lgbtq_identity'
        AND data_type = 'ARRAY'
    ) THEN
      EXECUTE format(
        'UPDATE %I SET show_identity_text = TRUE WHERE lgbtq_identity IS NOT NULL AND cardinality(lgbtq_identity) > 0',
        tbl
      );
      EXECUTE format(
        'ALTER TABLE %I ALTER COLUMN lgbtq_identity TYPE TEXT USING array_to_string(lgbtq_identity, '', '')',
        tbl
      );
    END IF;
  END LOOP;
END $$;

-- ============================================================================
-- 2. Colleges & test_colleges optional rich metadata columns
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['colleges', 'test_colleges']
  LOOP
    IF to_regclass('public.' || tbl) IS NULL THEN
      CONTINUE;
    END IF;

    EXECUTE format($sql$
      ALTER TABLE %I
        ADD COLUMN IF NOT EXISTS university_type TEXT,
        ADD COLUMN IF NOT EXISTS brand_color TEXT,
        ADD COLUMN IF NOT EXISTS ipeds_unitid TEXT,
        ADD COLUMN IF NOT EXISTS opeid TEXT,
        ADD COLUMN IF NOT EXISTS county_fips TEXT,
        ADD COLUMN IF NOT EXISTS place_fips TEXT,
        ADD COLUMN IF NOT EXISTS cbsa_code TEXT,
        ADD COLUMN IF NOT EXISTS university_summary JSONB,
        ADD COLUMN IF NOT EXISTS accessibility_info JSONB,
        ADD COLUMN IF NOT EXISTS category_rating_averages JSONB
    $sql$, tbl);
  END LOOP;
END $$;
