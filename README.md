# College Score backend

## Administrators

Administrators approve written answers at `/admin` on the website. Run
`migrations/003_admins_and_review_approval.sql` once first.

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
`/admin/colleges`. Run `migrations/004_college_updates.sql` before deploying this. Each
update is a new row in `college_updates`, and the site shows the latest. Undoing one
adds another row, so nothing is ever erased.
