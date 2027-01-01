-- Migration 005: Reject whole reviews with a reason, and say who undid a college update
-- Safe to run multiple times. Needs migrations 003 and 004.
-- The reason is only for administrators. The site never shows it.
-- A rejected review is kept, but is not shown or counted anywhere on the site.
-- Run scripts/refresh_scores.py afterwards, to take rejected reviews out of the scores.

BEGIN;

DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['reviews', 'test_reviews']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS hidden_reason TEXT,
        ADD COLUMN IF NOT EXISTS hidden_note TEXT,
        DROP CONSTRAINT IF EXISTS reviews_hidden_reason_known,
        ADD CONSTRAINT reviews_hidden_reason_known
          CHECK (hidden_reason IN ('test', 'offensive', 'other'))
    $sql$, tbl);

    -- Only the first time: reviews decided before now, with nothing published, were
    -- rejected. All of those were tests.
    CONTINUE WHEN EXISTS (
      SELECT 1 FROM information_schema.columns
      WHERE table_schema = 'public' AND table_name = tbl AND column_name = 'rejected'
    );
    EXECUTE format($sql$
      ALTER TABLE public.%I ADD COLUMN rejected BOOLEAN NOT NULL DEFAULT false
    $sql$, tbl);
    EXECUTE format($sql$
      UPDATE public.%I SET rejected = true, hidden_reason = 'test'
      WHERE moderated_at IS NOT NULL AND NOT (
        COALESCE(show_experience, false) OR COALESCE(show_accommodations, false)
        OR COALESCE(show_challenges, false) OR COALESCE(show_positive, false)
        OR COALESCE(show_groups, false) OR COALESCE(show_identity_text, false)
      )
    $sql$, tbl);
  END LOOP;
END $$;

-- ============================================================================
-- College updates
--    undoes: the update that an administrator undid by adding this row
--    provided_at: when the college gave these details, which an undo keeps
-- ============================================================================
DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['college_updates', 'test_college_updates']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    -- The merge below needs every update to be an object
    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS undoes BIGINT,
        ADD COLUMN IF NOT EXISTS provided_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        DROP CONSTRAINT IF EXISTS college_updates_data_is_object,
        ADD CONSTRAINT college_updates_data_is_object
          CHECK (jsonb_typeof(data) = 'object')
    $sql$, tbl);
  END LOOP;
END $$;

-- ============================================================================
-- The same merge as in 004, but with a target_slug only that college is merged
-- ============================================================================
DROP FUNCTION IF EXISTS public.merge_college_sources(BOOLEAN);
CREATE OR REPLACE FUNCTION public.merge_college_sources(
  use_test_tables BOOLEAN,
  target_slug TEXT DEFAULT NULL
)
RETURNS INTEGER
LANGUAGE plpgsql
SET search_path = public
AS $$
DECLARE
  prefix TEXT := CASE WHEN use_test_tables THEN 'test_' ELSE '' END;
  changed INTEGER;
BEGIN
  IF use_test_tables IS NULL THEN
    RAISE EXCEPTION 'use_test_tables must be true or false';
  END IF;

  EXECUTE format($sql$
    WITH parts AS (
      SELECT
        c.slug,
        COALESCE(s.data, c.university_summary) AS university_summary,
        cedar.source_url AS cedar_url,
        jsonb_strip_nulls(
          COALESCE(cedar.data, '{}') || COALESCE(m.data - 'city_overview', '{}')
            || COALESCE(u.data, '{}')
        ) AS details,
        COALESCE(m.data -> 'city_overview', '{}') || jsonb_strip_nulls(
          jsonb_build_object('diversity', COALESCE(
            census.data, c.accessibility_info #> '{city_overview,diversity}'
          ))
        ) AS city
      FROM %1$I c
      LEFT JOIN %2$I s ON s.college_slug = c.slug
      LEFT JOIN %3$I census ON census.college_slug = c.slug
      LEFT JOIN %4$I cedar ON cedar.college_slug = c.slug
      LEFT JOIN %5$I m ON m.college_slug = c.slug
      LEFT JOIN LATERAL (
        SELECT data FROM %6$I WHERE college_slug = c.slug ORDER BY id DESC LIMIT 1
      ) u ON TRUE
      WHERE $1 IS NULL OR c.slug = $1
    ), merged AS (
      SELECT slug, university_summary, cedar_url, NULLIF(
        details || CASE WHEN city = '{}' THEN '{}'::jsonb
                        ELSE jsonb_build_object('city_overview', city) END,
        '{}'
      ) AS accessibility_info
      FROM parts
    )
    UPDATE %1$I c
    SET university_summary = merged.university_summary,
        accessibility_info = merged.accessibility_info,
        cedar_url = merged.cedar_url
    FROM merged
    WHERE merged.slug = c.slug
      AND (c.university_summary, c.accessibility_info, c.cedar_url)
        IS DISTINCT FROM
        (merged.university_summary, merged.accessibility_info, merged.cedar_url)
  $sql$,
    prefix || 'colleges', prefix || 'college_scorecard', prefix || 'college_census',
    prefix || 'college_cedar', prefix || 'college_manual', prefix || 'college_updates')
  USING target_slug;
  GET DIAGNOSTICS changed = ROW_COUNT;
  RETURN changed;
END $$;

REVOKE ALL ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT) TO service_role;

NOTIFY pgrst, 'reload schema';

COMMIT;
