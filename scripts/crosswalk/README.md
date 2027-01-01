# Crosswalk & Enrichment ETL Prototype

Offline tooling for aligning CollegeScore's `colleges` table with external datasets using canonical IDs rather than fragile runtime name matching.

## Architecture

1. **Canonical Backbone (`ipeds_unitid`)**: Anchor every school on its 6-digit IPEDS `UNITID` (plus 8-digit `opeid` and `lat`/`lon`) from the College Scorecard API.
2. **Geographic Linkage (`place_fips`, `county_fips`, `cbsa_code`)**: Resolve each campus's `(lat, lon)` once via the free US Census Geocoder API, then fetch ACS **5-year** (`acs/acs5`) demographics (which covers smaller college towns under 65k population) with automatic county fallback for unincorporated campuses.
3. **External Crosswalk (`matcher.py`)**: For non-federal datasets (e.g., CeDaR) or multi-campus Clery Act files, score candidates offline using:
   - Exact `UNITID` match (`1.0`)
   - Exact host domain + state match (`0.96`)
   - 6-digit `OPEID` / root domain / city + normalized name similarity
   - Ambiguity detection: if the top two candidates are within `0.05` (common for branch campuses), the match is flagged `needs_review` instead of auto-accepted.

## Usage

### Enrich colleges from Scorecard + Census (dry-run by default)

```bash
# Requires SCORECARD_API_KEY, SUPABASE_URL, SUPABASE_SECRET_KEY in .env
# Optional: CENSUS_API_KEY (recommended for higher Census rate limits)
python -m scripts.crosswalk.enrich_colleges --limit 10      # preview
python -m scripts.crosswalk.enrich_colleges --all --apply   # save every college
```

- Run `migrations/002_college_sources.sql` first. Data goes in `college_scorecard` and `college_census`, and is then merged into `colleges`.
- `USE_TEST_TABLES` decides which tables are used. Writing to the real `colleges` table also requires `--real-tables`. Back it up first.
- Colleges that already have this data are skipped, so if a run stops, run the same command again to continue. Use `--refresh` to update them anyway.
- `SKIP` means Scorecard has no matching school. `REVIEW` means the ID belongs to a school in another state, so nothing was saved. `ERROR` rows are retried on the next run.

### Generate a reviewable CeDaR / Clery crosswalk CSV

Use `build_crosswalk()` and `write_crosswalk_csv()` from `scripts/crosswalk/matcher.py` to output a CSV with `status` (`auto_accepted`, `needs_review`, `unmatched`) for human spot-checking before loading into Supabase.

### Load programs for students with intellectual disabilities

Run `migrations/010_id_programs.sql` and `migrations/011_think_college.sql` once, then:

```bash
# The date is the day you saved Think College's pages
python -m scripts.id_programs ../cpeds --think-college-saved 2027-01-01            # preview
python -m scripts.id_programs ../cpeds --think-college-saved 2027-01-01 --apply    # save
```

`scripts/id_programs.py` explains the files it needs.
