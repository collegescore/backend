# College Score backend

## Administrators

Administrators approve written answers at `/admin` on the website. Run
`migrations/003_admins_and_review_approval.sql` and
`migrations/005_reject_reviews_and_update_history.sql` once first.

Publishing none of a review's answers rejects the whole review. It is kept in the
database with the reason, but is not shown, and its ratings do not count.

To add someone, ask them to sign in to the website **with Google**, so that the address
is proven to be theirs. Then run this in Supabase's SQL editor:

```sql
INSERT INTO public.admins (user_id)
SELECT u.id FROM auth.users u
JOIN auth.identities i ON i.user_id = u.id AND i.provider = 'google'
WHERE lower(u.email) = lower('name@example.edu')
ON CONFLICT DO NOTHING
RETURNING user_id;
```

One row back means it worked. No rows means they have not signed in with Google yet, or
are already an administrator. To remove someone, delete their row from `admins`.

## College updates

College staff ask for access at `/colleges/<slug>/edit`, and administrators decide at
`/admin/colleges`. Run migrations 004 and 005 before deploying this. Each
update is a new row in `college_updates`, and the site shows the latest. Undoing one
adds another row, so nothing is ever erased.

## Scheduled score refresh

Scores update after 5 review changes, or once a change has waited 7 days. Vercel calls
`/v0/cron/refresh-scores` every day (see `vercel.json`) to publish the changes that have
waited. Set `CRON_SECRET` to a long random string in the Vercel project's production
settings first: without it, every run is refused.

## Accessibility & Contributing

College Score aims for **WCAG 2.2 Level AA** across the platform and follows the
[Open Source Accessibility Framework](https://github.com/open-source-accessibility/open-source-accessibility-framework).

- Read [ACCESSIBILITY.md](ACCESSIBILITY.md) for backend accessibility expectations (plain-language API errors, structured accessibility data, and accessible docs) and how to report barriers.
- Before opening a pull request, run `black --check .`, `mypy .`, and `pytest tests/ -v`, and complete the PR checklist.
