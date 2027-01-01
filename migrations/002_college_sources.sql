-- Migration 002: One table per outside source, merged into colleges
--
-- Each source keeps its own copy of its data, with where and when it was collected.
-- merge_college_sources() combines them into the columns of `colleges` that the site
-- reads, so the site itself does not change.
--
-- Applies to both the production tables and the test_ tables, and is safe to run
-- again until migration 004. It copies existing data into the new tables and does not change `colleges`.
--
--   college_scorecard  College Scorecard      -> university_summary
--   college_census     Census city diversity  -> accessibility_info.city_overview.diversity
--   college_cedar      CeDaR                  -> accessibility_info, cedar_url
--   college_manual     Entered by people      -> accessibility_info (wins over CeDaR)

BEGIN;

DO $$
BEGIN
  -- It would undo part of migration 004, and mistake college updates for our own
  IF to_regclass('public.college_updates') IS NOT NULL THEN
    RAISE EXCEPTION 'Migration 004 has been run, so do not run 002 again';
  END IF;
END $$;

-- ============================================================================
-- 1. Tables. Only the backend's secret key can use them: row level security is on
--    and there are no policies for the public key.
-- ============================================================================
DO $$
DECLARE
  prefix TEXT;
  source TEXT;
BEGIN
  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    CONTINUE WHEN to_regclass('public.' || prefix || 'colleges') IS NULL;

    FOREACH source IN ARRAY ARRAY['scorecard', 'census', 'cedar', 'manual']
    LOOP
      EXECUTE format($sql$
        CREATE TABLE IF NOT EXISTS public.%I (
          college_slug TEXT PRIMARY KEY
            REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
          data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
          source_url TEXT,
          collected_at TIMESTAMPTZ NOT NULL DEFAULT now()
        )
      $sql$, prefix || 'college_' || source, prefix || 'colleges');
      EXECUTE format(
        'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',
        prefix || 'college_' || source
      );
      EXECUTE format(
        'REVOKE ALL ON public.%I FROM anon, authenticated',
        prefix || 'college_' || source
      );
      EXECUTE format(
        'GRANT ALL ON public.%I TO service_role',
        prefix || 'college_' || source
      );
    END LOOP;

    -- ========================================================================
    -- 2. Copy in what `colleges` already holds
    -- ========================================================================
    EXECUTE format($sql$
      INSERT INTO public.%I (college_slug, data)
      SELECT slug, university_summary FROM public.%I
      WHERE jsonb_typeof(university_summary) = 'object'
      ON CONFLICT (college_slug) DO UPDATE SET data = EXCLUDED.data
    $sql$, prefix || 'college_scorecard', prefix || 'colleges');

    EXECUTE format($sql$
      INSERT INTO public.%I (college_slug, data)
      SELECT slug, accessibility_info #> '{city_overview,diversity}' FROM public.%I
      WHERE jsonb_typeof(accessibility_info #> '{city_overview,diversity}') = 'object'
      ON CONFLICT (college_slug) DO UPDATE SET data = EXCLUDED.data
    $sql$, prefix || 'college_census', prefix || 'colleges');

    -- Everything else was entered by people, unless it came from CeDaR. CeDaR never
    -- provides health_services, so a college that has it was filled in by hand.
    EXECUTE format($sql$
      INSERT INTO public.%I (college_slug, data)
      SELECT slug, details FROM (
        SELECT slug, jsonb_strip_nulls(
          (accessibility_info - 'city_overview') || jsonb_build_object(
            'city_overview',
            NULLIF((accessibility_info -> 'city_overview') - 'diversity', '{}')
          )
        ) AS details
        FROM public.%I
        WHERE jsonb_typeof(accessibility_info) = 'object'
          AND (cedar_url IS NULL OR accessibility_info ? 'health_services')
      ) existing
      WHERE details <> '{}'
      ON CONFLICT (college_slug) DO NOTHING
    $sql$, prefix || 'college_manual', prefix || 'colleges');
  END LOOP;
END $$;

-- ============================================================================
-- 3. The merge. Returns how many colleges changed.
--    Removing a college's CeDaR or manual row removes those details here too.
--    Scorecard and Census details are kept when they have no source row yet.
-- ============================================================================
CREATE OR REPLACE FUNCTION public.merge_college_sources(use_test_tables BOOLEAN)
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
        COALESCE(cedar.data, '{}') || COALESCE(m.data - 'city_overview', '{}')
          AS details,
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
    prefix || 'college_cedar', prefix || 'college_manual');
  GET DIAGNOSTICS changed = ROW_COUNT;
  RETURN changed;
END $$;

REVOKE ALL ON FUNCTION public.merge_college_sources(BOOLEAN)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.merge_college_sources(BOOLEAN) TO service_role;

COMMIT;

-- Let Supabase's API see the new tables straight away
NOTIFY pgrst, 'reload schema';
