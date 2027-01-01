-- Migration 008: Nest branch campuses and department/graduate-school listings under their parent university
-- Safe to run multiple times (uses IF NOT EXISTS and safe existence checks).
-- Applies to both colleges and test_colleges.

BEGIN;

DO $$
DECLARE
  tbl TEXT;
BEGIN
  FOREACH tbl IN ARRAY ARRAY['colleges', 'test_colleges']
  LOOP
    CONTINUE WHEN to_regclass('public.' || tbl) IS NULL;

    EXECUTE format($sql$
      ALTER TABLE public.%I
        ADD COLUMN IF NOT EXISTS parent_slug TEXT
    $sql$, tbl);

    IF NOT EXISTS (
      SELECT 1 FROM pg_constraint
      WHERE conname = tbl || '_parent_slug_fkey'
    ) THEN
      EXECUTE format($sql$
        ALTER TABLE public.%I
          ADD CONSTRAINT %I
          FOREIGN KEY (parent_slug)
          REFERENCES public.%I (slug)
          ON DELETE SET NULL
      $sql$, tbl, tbl || '_parent_slug_fkey', tbl);
    END IF;

    EXECUTE format(
      'CREATE INDEX IF NOT EXISTS %I ON public.%I (parent_slug) WHERE parent_slug IS NOT NULL',
      tbl || '_parent_slug_idx',
      tbl
    );

    -- Link known branch campuses and department/graduate-school rows to their parent university
    -- (only updates when both child and parent rows exist in the table).
    EXECUTE format($sql$
      WITH links(child_slug, parent_slug_hint, parent_name_hint, parent_state) AS (
        VALUES
          ('marian-university-ancilla-college-plymouth-donaldson-in', 'marian-university-indianapolis-in', 'Marian University', 'IN'),
          ('ct-state-community-college-asnuntuck-enfield-ct', NULL, 'Connecticut State Community College', 'CT'),
          ('dallas-college-brookhaven-campus-farmers-branch-tx', NULL, 'Dallas College', 'TX'),
          ('dallas-college-mountain-view-campus-dallas-tx', NULL, 'Dallas College', 'TX'),
          ('vermont-state-university-castleton-castleton-vt', 'vermont-state-university-randolph-vt', 'Vermont State University', 'VT'),
          ('clarion-university-of-pennsylvania-clarion-pa', 'pennsylvania-western-university-california-pa', 'Pennsylvania Western University', 'PA'),
          ('law-golden-gate-university-san-francisco-san-francisco-ca', 'golden-gate-university-san-francisco-san-francisco-ca', 'Golden Gate University', 'CA'),
          ('university-of-illinois-chicago-school-of-law-chicago-il', 'university-of-illinois-chicago-chicago-il', 'University of Illinois Chicago', 'IL'),
          ('liu-brentwood-brentwood-ny', 'long-island-university-brookville-ny', 'Long Island University', 'NY'),
          ('liu-brooklyn-brooklyn-ny', 'long-island-university-brookville-ny', 'Long Island University', 'NY'),
          ('liu-riverhead-riverhead-ny', 'long-island-university-brookville-ny', 'Long Island University', 'NY'),
          ('commonwealth-university-lock-haven-lock-haven-pa', NULL, 'Commonwealth University of Pennsylvania', 'PA'),
          ('penn-state-dickinson-law-carlisle-pa', 'pennsylvania-state-university-main-campus-university-park-pa', 'Pennsylvania State University-Main Campus', 'PA'),
          ('minnesota-north-college---vermilion-ely-mn', 'minnesota-north-college-hibbing-mn', 'Minnesota North College', 'MN')
      ),
      resolved AS (
        SELECT
          l.child_slug,
          COALESCE(
            (SELECT p.slug FROM public.%1$I p WHERE p.slug = l.parent_slug_hint LIMIT 1),
            (SELECT p.slug FROM public.%1$I p
             WHERE lower(p.name) = lower(l.parent_name_hint)
               AND upper(p.state) = upper(l.parent_state)
               AND p.slug <> l.child_slug
             ORDER BY p.slug
             LIMIT 1)
          ) AS target_parent
        FROM links l
      )
      UPDATE public.%1$I c
      SET parent_slug = r.target_parent
      FROM resolved r
      WHERE c.slug = r.child_slug
        AND r.target_parent IS NOT NULL
        AND c.parent_slug IS DISTINCT FROM r.target_parent
    $sql$, tbl);
  END LOOP;
END $$;

NOTIFY pgrst, 'reload schema';

COMMIT;
