-- Migration 010: Programs for students with intellectual disabilities
--
-- Two more sources, in the same kind of tables as migration 002:
--
--   college_ctp   Comprehensive transition and postsecondary (CTP) programs, which the
--                 U.S. Department of Education approved for federal student aid.
--                 Also turns on accessibility_info.has_intellectual_disability_program,
--                 which the search filter uses.
--   college_ihea  Programs accredited by the Inclusive Higher Education Accreditation
--                 Council, or candidates. Only shown on the college's page.
--
-- Needs migration 005. Applies to both the production tables and the test_ tables, and
-- is safe to run again. Nothing changes on the site until scripts.id_programs is run.

BEGIN;

DO $$
BEGIN
  IF to_regprocedure('public.merge_college_sources(boolean, text)') IS NULL THEN
    RAISE EXCEPTION 'Run migration 005 first';
  END IF;
END $$;

DO $$
DECLARE
  prefix TEXT;
  source TEXT;
BEGIN
  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    CONTINUE WHEN to_regclass('public.' || prefix || 'colleges') IS NULL;

    FOREACH source IN ARRAY ARRAY['ctp', 'ihea']
    LOOP
      EXECUTE format($sql$
        CREATE TABLE IF NOT EXISTS public.%I (
          college_slug TEXT PRIMARY KEY
            REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
          data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
          source_url TEXT,
          collected_at TIMESTAMPTZ NOT NULL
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
  END LOOP;
END $$;

-- The same as in migration 005, with college_ctp added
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
          COALESCE(cedar.data, '{}')
            || CASE WHEN ctp.college_slug IS NULL THEN '{}'::jsonb
                    ELSE '{"has_intellectual_disability_program": true}' END
            || COALESCE(m.data - 'city_overview', '{}')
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
      LEFT JOIN %7$I ctp ON ctp.college_slug = c.slug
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
    prefix || 'college_cedar', prefix || 'college_manual', prefix || 'college_updates',
    prefix || 'college_ctp')
  USING target_slug;
  GET DIAGNOSTICS changed = ROW_COUNT;
  RETURN changed;
END $$;

REVOKE ALL ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT) TO service_role;

COMMIT;

-- Let Supabase's API see the new tables straight away
NOTIFY pgrst, 'reload schema';
