-- Migration 004: Let approved college staff update their college's information
-- Safe to run multiple times. Needs migrations 002 and 003. Do not run 002 after this.

-- ============================================================================
-- 1. Tables. Only the backend's secret key can use them.
--    college_editors: who has asked to update a college, and the decision
--    college_updates: every update, each in a new row. The latest one is shown.
-- ============================================================================
DO $$
DECLARE
  prefix TEXT;
BEGIN
  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    EXECUTE format($sql$
      CREATE TABLE IF NOT EXISTS public.%I (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id UUID NOT NULL REFERENCES auth.users (id) ON DELETE CASCADE,
        college_slug TEXT NOT NULL
          REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
        email TEXT NOT NULL,
        role TEXT NOT NULL,
        note TEXT,
        status TEXT NOT NULL DEFAULT 'pending'
          CHECK (status IN ('pending', 'approved', 'declined')),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        decided_at TIMESTAMPTZ,
        decided_by UUID,
        UNIQUE (user_id, college_slug)
      )
    $sql$, prefix || 'college_editors', prefix || 'colleges');

    EXECUTE format($sql$
      CREATE TABLE IF NOT EXISTS public.%I (
        id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        college_slug TEXT NOT NULL
          REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
        data JSONB NOT NULL,
        updated_by UUID REFERENCES auth.users (id) ON DELETE SET NULL,
        created_at TIMESTAMPTZ NOT NULL DEFAULT now()
      )
    $sql$, prefix || 'college_updates', prefix || 'colleges');
    EXECUTE format(
      'CREATE INDEX IF NOT EXISTS %I ON public.%I (college_slug, id DESC)',
      prefix || 'college_updates_latest', prefix || 'college_updates'
    );

    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', prefix || 'college_editors');
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', prefix || 'college_updates');
    EXECUTE format(
      'REVOKE ALL ON public.%I, public.%I FROM PUBLIC, anon, authenticated, service_role',
      prefix || 'college_editors', prefix || 'college_updates'
    );
    EXECUTE format('GRANT SELECT, INSERT, UPDATE ON public.%I TO service_role', prefix || 'college_editors');
    -- Updates are only ever added, so the history cannot be changed
    EXECUTE format('GRANT SELECT, INSERT ON public.%I TO service_role', prefix || 'college_updates');
  END LOOP;
END $$;

-- ============================================================================
-- 2. The merge from migration 002, with the latest college update on top.
--    An update holds every detail a college can edit. One that it left empty is
--    null, which hides any older value.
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
      LEFT JOIN (
        SELECT DISTINCT ON (college_slug) college_slug, data
        FROM %6$I ORDER BY college_slug, id DESC
      ) u ON u.college_slug = c.slug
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
    prefix || 'college_cedar', prefix || 'college_manual', prefix || 'college_updates');
  GET DIAGNOSTICS changed = ROW_COUNT;
  RETURN changed;
END $$;

REVOKE ALL ON FUNCTION public.merge_college_sources(BOOLEAN)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.merge_college_sources(BOOLEAN) TO service_role;
