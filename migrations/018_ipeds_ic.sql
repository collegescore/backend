-- Migration 018: IPEDS Institutional Characteristics (IC) disability & student support data
--
-- Adds `college_ipeds_ic` (in the same style as migrations 010-016), merged
-- into `accessibility_info.ipeds_ic`. Captures:
--   - Formal undergraduate disability registration (`DISAB` / `DISABPCT`)
--   - On-campus housing (`ROOM`)
--   - Distance / online courses and programs (`DISTCRS`, `DISTPGS`, `DISTNCED`)
--   - Student support services (`STUSRV1`, `STUSRV2`, `STUSRV8`)
--
-- Needs migration 016. Applies to both production and test_ tables, and is safe
-- to run again.

BEGIN;

DO $$
DECLARE
  prefix TEXT;
BEGIN
  IF to_regclass('public.college_sidewalk_maps') IS NULL THEN
    RAISE EXCEPTION 'Run migration 016 first';
  END IF;

  FOREACH prefix IN ARRAY ARRAY['', 'test_']
  LOOP
    CONTINUE WHEN to_regclass('public.' || prefix || 'colleges') IS NULL;

    EXECUTE format($sql$
      CREATE TABLE IF NOT EXISTS public.%I (
        college_slug TEXT PRIMARY KEY
          REFERENCES public.%I (slug) ON UPDATE CASCADE ON DELETE CASCADE,
        data JSONB NOT NULL CHECK (jsonb_typeof(data) = 'object'),
        source_url TEXT,
        collected_at TIMESTAMPTZ NOT NULL
      )
    $sql$, prefix || 'college_ipeds_ic', prefix || 'colleges');
    EXECUTE format(
      'ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY',
      prefix || 'college_ipeds_ic'
    );
    EXECUTE format(
      'REVOKE ALL ON public.%I FROM anon, authenticated',
      prefix || 'college_ipeds_ic'
    );
    EXECUTE format(
      'GRANT ALL ON public.%I TO service_role',
      prefix || 'college_ipeds_ic'
    );
  END LOOP;
END $$;

-- Same as migration 016, with college_ipeds_ic merged into accessibility_info.ipeds_ic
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
          COALESCE(cedar.data - 'has_disability_cultural_center', '{}')
            || CASE WHEN COALESCE(ctp.college_slug, tc.college_slug) IS NULL THEN '{}'::jsonb
                    ELSE '{"has_intellectual_disability_program": true}' END
            || CASE WHEN dcc.college_slug IS NULL THEN '{}'::jsonb
                    ELSE '{"has_disability_cultural_center": true}' END
            || CASE WHEN sds.college_slug IS NULL THEN '{}'::jsonb
                    ELSE '{"has_disability_studies_program": true}' END
            || CASE WHEN ipeds.college_slug IS NULL THEN '{}'::jsonb
                    ELSE jsonb_build_object('ipeds_ic', ipeds.data) END
            || COALESCE(m.data - 'city_overview', '{}')
            || COALESCE(u.data, '{}')
        ) AS details,
        COALESCE(m.data -> 'city_overview', '{}') || jsonb_strip_nulls(
          jsonb_build_object(
            'diversity', COALESCE(
              NULLIF(census.data - 'dhh_community', '{}'::jsonb),
              c.accessibility_info #> '{city_overview,diversity}'
            ),
            'dhh_community', COALESCE(
              census.data -> 'dhh_community',
              c.accessibility_info #> '{city_overview,dhh_community}'
            ),
            'air_quality', COALESCE(
              aqi.data,
              c.accessibility_info #> '{city_overview,air_quality}'
            ),
            'terrain', COALESCE(
              terrain.data,
              c.accessibility_info #> '{city_overview,terrain}'
            ),
            'walkability', COALESCE(
              walk.data,
              c.accessibility_info #> '{city_overview,walkability}'
            ),
            'sidewalk_maps', COALESCE(
              sw.data,
              c.accessibility_info #> '{city_overview,sidewalk_maps}'
            )
          )
        ) AS city
      FROM %1$I c
      LEFT JOIN %2$I s ON s.college_slug = c.slug
      LEFT JOIN %3$I census ON census.college_slug = c.slug
      LEFT JOIN %4$I cedar ON cedar.college_slug = c.slug
      LEFT JOIN %7$I ctp ON ctp.college_slug = c.slug
      LEFT JOIN %8$I tc ON tc.college_slug = c.slug
      LEFT JOIN %9$I aqi ON aqi.college_slug = c.slug
      LEFT JOIN %10$I dcc ON dcc.college_slug = c.slug
      LEFT JOIN %11$I sds ON sds.college_slug = c.slug
      LEFT JOIN %12$I terrain ON terrain.college_slug = c.slug
      LEFT JOIN %13$I walk ON walk.college_slug = c.slug
      LEFT JOIN %14$I sw ON sw.college_slug = c.slug
      LEFT JOIN %15$I ipeds ON ipeds.college_slug = c.slug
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
    prefix || 'college_ctp', prefix || 'college_thinkcollege',
    prefix || 'college_air_quality', prefix || 'college_dcc', prefix || 'college_sds',
    prefix || 'college_terrain', prefix || 'college_walkability',
    prefix || 'college_sidewalk_maps', prefix || 'college_ipeds_ic')
  USING target_slug;
  GET DIAGNOSTICS changed = ROW_COUNT;
  RETURN changed;
END $$;

REVOKE ALL ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT)
  FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.merge_college_sources(BOOLEAN, TEXT) TO service_role;

COMMIT;

NOTIFY pgrst, 'reload schema';
