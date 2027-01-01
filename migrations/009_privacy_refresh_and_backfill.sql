-- Migration 009: Backfill legacy share_identities opt-ins into split visibility
-- columns and add an atomic score-refresh RPC so concurrent review submissions
-- are never dropped when pending_review_updates is decremented.
-- Safe to run multiple times.

BEGIN;

-- ============================================================================
-- 1. Backfill legacy share_identities = TRUE rows defaulted to 'private' by 006
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['reviews', 'test_reviews']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format($sql$
      UPDATE public.%I
      SET
        disability_visibility = CASE
          WHEN disability_visibility = 'private' THEN 'aggregates_only'
          ELSE disability_visibility
        END,
        other_identities_visibility = CASE
          WHEN other_identities_visibility = 'private' THEN 'aggregates_only'
          ELSE other_identities_visibility
        END
      WHERE share_identities = TRUE
        AND (
          disability_visibility = 'private'
          OR other_identities_visibility = 'private'
        )
    $sql$, tbl);
  END LOOP;
END $$;

-- ============================================================================
-- 2. Atomic college score refresh (decrements only consumed pending updates)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.apply_college_score_refresh(
  use_test_tables BOOLEAN,
  target_slug TEXT,
  p_safety_overall NUMERIC,
  p_inclusivity_overall NUMERIC,
  p_a11y_overall NUMERIC,
  p_num_reviews INTEGER,
  p_category_rating_averages JSONB,
  p_identity_summary JSONB,
  p_snapshot_at TIMESTAMPTZ,
  p_consumed_pending INTEGER
)
RETURNS TABLE(slug TEXT, pending_review_updates INTEGER, last_aggregated_at TIMESTAMPTZ)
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
    SET
      safety_overall = $2,
      inclusivity_overall = $3,
      a11y_overall = $4,
      num_reviews = $5,
      category_rating_averages = $6,
      identity_summary = $7,
      last_aggregated_at = $8,
      pending_review_updates = GREATEST(
        COALESCE(pending_review_updates, 0) - GREATEST(COALESCE($9, 0), 0),
        0
      )
    WHERE slug = $1
    RETURNING slug, pending_review_updates, last_aggregated_at
  $sql$, tbl)
  USING
    target_slug,
    p_safety_overall,
    p_inclusivity_overall,
    p_a11y_overall,
    p_num_reviews,
    p_category_rating_averages,
    p_identity_summary,
    p_snapshot_at,
    p_consumed_pending;
END $$;

REVOKE ALL ON FUNCTION public.apply_college_score_refresh(
  BOOLEAN, TEXT, NUMERIC, NUMERIC, NUMERIC, INTEGER, JSONB, JSONB, TIMESTAMPTZ, INTEGER
) FROM PUBLIC, anon, authenticated;

GRANT EXECUTE ON FUNCTION public.apply_college_score_refresh(
  BOOLEAN, TEXT, NUMERIC, NUMERIC, NUMERIC, INTEGER, JSONB, JSONB, TIMESTAMPTZ, INTEGER
) TO service_role;

NOTIFY pgrst, 'reload schema';

COMMIT;
