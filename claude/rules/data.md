---
description: Supabase and Postgres data lessons mined from the PR history in December 2026. Privileges on functions, views and columns, migrations that exist only in production, unchecked errors, one-per-thing guarantees, destructive queries, what a write-path fix leaves behind, bulk repairs, write paths that never wrote, and ingests measured against their source. Loads when SQL, migrations or Supabase code are touched; read it before planning any schema or data change.
paths:
  - "**/supabase/**"
  - "**/migrations/**"
  - "**/*.sql"
  - "**/*supabase*"
  - "**/scripts/**"
---

# Data: Supabase and Postgres (mined from the PR history, December 2026)

`rules/platform-quirks.md` holds the traps that fail silently in the platform itself (the
1,000-row cap first of all). This file holds the ones in how the database is used. PR numbers
are a live web game's unless another project is named.

**1. Lock down privileges and prove both directions with the anon key.** Postgres grants new
functions to PUBLIC by default, RLS checks rows and not columns, and a view sits
outside RLS unless it is created `with (security_invoker = true)` (a materialized view always
does). One RPC first failed under RLS, then had no EXECUTE grant so the free cap never
fired for anyone, then trusted a user id the caller supplied; its twin was later found writable
by anon. Any signed-in user could set their own plan to lifetime from the browser. A per-user
spend view was readable with the public key (#2, #56, #85, #86, #171, #228, #267). For every
new function or view: revoke from public, anon and authenticated, grant only the roles that
call it, and derive the user from `auth.uid()`. Grant client UPDATE per column. Then test that
the anon key is refused and the service role still works.

*Docs check, 26 Dec 2026.* Supabase now documents a one-time setup that makes "locked" the default:
`alter default privileges` statements that revoke new tables, sequences and functions from the API
roles (and `execute` on functions from public), plus switching off "Automatically expose new tables"
in the Data API settings. After that a new object needs an explicit grant before the API can reach
it. Do it once per project, then keep the anon-key test. An ordinary view bypasses RLS by default,
which Supabase's own page spells out. (supabase.com/docs/guides/api/securing-your-api,
supabase.com/docs/guides/database/postgres/row-level-security)

**2. Every change applied to the live database gets a migration file in the same change.** Six
migrations applied through the Supabase MCP existed only in production, the security hardening
among them, so the repo could not rebuild the database (#110, #157, #228). The MCP records the
statements and creates no file. Write the file, and read the whole `migration list`. Name it
with the version the remote history records: files named `0001` to `0003` against remote
timestamps read as unapplied, so one `db push` would have re-run the first migration and
recreated four policies dropped that day (a course site #35).

*Docs check, 26 Dec 2026.* The CLI can recover the missing files itself: `supabase migration fetch`
writes them from the remote history table with the exact versions. Then compare with `supabase
migration list`. (supabase.com/docs/reference/cli/supabase-migration-fetch)

**3. Never drop a column in the deploy that stops using it.** A migration goes live at once and
code goes live on merge. One dropped a column the live code still wrote, and "delete my
account" answered 500 until the column was restored minutes later (#228). Drop it in a later
migration, after the code has shipped.

**4. Check the error on every read and write.** supabase-js returns `{ error }` and does not
throw. A narration insert had no check, so some played turns were never saved; a webhook wrote
to a misnamed column and still answered 200; test seed inserts failed and the assertions passed
for the wrong reason (#126, #129, #141, #170, #171, #231). Handle `error` on every call, and
write the main row first: never put it inside the success branch of an optional call.

*Docs check, 26 Dec 2026.* supabase-js has `.throwOnError()`, which makes a query throw, so the
check cannot be forgotten on one call. Use it on writes that must not fail silently.
(supabase.com/docs/reference/javascript/throwonerror)

**5. "Only one of these" is a unique index and an upsert.** Read-then-write loses races. A push
registration would have sent every notification twice; double taps filed duplicate reports; a
retry wrote a second turn and charged two (#145, #151, #223, #237, #273). Use a unique index
with an upsert (for a partial index, a plain insert that treats a duplicate as done), or an
idempotency key the client reuses on retry, and
test it with about a dozen concurrent requests. PostgREST cannot use an expression index as the
conflict target: an upsert on `lower(email)` wrote nothing and reported success. Index the plain
column and normalise in code.

*Docs check, 26 Dec 2026.* The limit on expression indexes covers partial ones too. An upsert
through PostgREST can only target a full unique constraint on plain columns. With a partial unique
index, do a plain insert and treat error 23505 as "already exists".
(docs.postgrest.org/en/v14/references/api/tables_views.html,
postgresql.org/docs/current/sql-insert.html)

**6. A destructive query is exactly as narrow as what the user confirmed.** A "replace your
world" commit had no LIMIT and would have deleted all seven worlds of a subscriber after a
warning that named one. A page load deleted trailing messages while the write was still
running and destroyed 5 of 20 turns (#54, #67, #196). Build the delete from the same ids the
warning shows, archive where data might come back, and keep GET and render paths read-only.

**7. A fix to how data is written leaves the existing rows broken.** A fix applied only to
worlds built after it merged, so 93% of real games still lacked what it added (#172, #175,
#192, #250, #253). In every write-path PR, say what happens to rows already written. Restore
automatically only records that are additive and stamped with when they happened; leave alone
anything that could contradict later history.

**8. A bulk change to production data runs dry first, takes a snapshot, and can be undone.** One
pass applied live from a PR that was later closed flattened 222 worlds that 185 players were in,
and its reason did not survive measurement. Dry runs of other repairs found three live bugs
before anything was written (#98, #114, #191, #192, #239, #242). Default every repair script to
a dry run with an `--apply` flag, back up the affected rows, support `--undo`, and measure the
problem on live data before fixing it.

**9. Never turn a missing value into a plausible one.** `Number(null)` made a save look stale. A
bad argument matched no function, the row came back null, and it read as zero spent. A webhook
fell back to "USD" for 27
of 44 subscribers (#291, #305, #309, #386, #387, #515). Represent unknown as null and handle it
explicitly; never default money, currency or a count, and log when a read finds nothing. A
saved default is the same trap: one setting's column default was stored for everyone, so 12,890
of 13,064 signed-in people still carried it and a real choice could not be told from it
(a live mobile app #134, #220). Store null for "not chosen", or a chosen flag, and use `??` where 0 is a
real value.

**10. A Supabase API call is cut at 8 seconds, and a timeout is not zero.** A weekly report took
28 seconds and its email silently never sent. A credit alarm's 7-day sum timed out and stayed
silent. A cost test read a timeout as "$0 spent" (#447, #515, #516, #533). Precompute heavy
reports inside the database into a table, page large repairs into small windows, and treat a
statement timeout (57014) as unknown.

*Docs check, 26 Dec 2026.* The cut-off depends on the role: 3 seconds for anon, 8 for authenticated,
and the service role inherits 8. It can be raised per role, but for a report, precomputing is still
the fix. (supabase.com/docs/guides/database/postgres/timeouts)

**11. Index what recurring queries filter and sort by, and every pointer column a delete has to
check.** Each undone fact took 2.1 seconds because a pointer column had no index, so 29 of 857
undos timed out and left facts behind. A nightly job spent over 5 seconds per player ordering
rows by time and ran out of its 5 minutes most nights (#305, #446, #516, #522, #544). Run
EXPLAIN on every cron and report query at production size, and log each job's runtime.

*Docs check, 26 Dec 2026.* Postgres never indexes a referencing column by itself. Supabase's
Performance Advisor lists every foreign key without an index (lint 0001), so read it after each
schema change and do not wait for a slow delete.
(supabase.com/docs/guides/database/database-advisors)

**12. The service role sees through RLS.** "Remove from library" hid rows through RLS only. A
server route's service-role lookup handed the removed rows back: 694 worlds of 291 players
(#398, #522, #531). Put a soft-delete filter in one shared helper used by every server path,
and test the server path, not only the client.

**13. Merge into a shared JSON column through one function.** A route replaced a row's whole
`metadata` object. A comment said it owned every key, but two other writers had since added
keys, and none of theirs survived on 3,245 rows (#329). Write JSON columns through a merge
function and test that another writer's key survives.

**14. When a write moves earlier in a request, check every reader that runs after it.** Once a
move was saved before the prompt was built, a check that asked "was the previous move a pass?"
read the move itself, and a feature misfired for 10 days. The move also reached the model twice
(#337, #370, #379, #392). After reordering, list each reader of the moved data and test it with
data built in the new order.

**15. Making an action reversible means undoing everything it wrote.** The first undo deleted
every snapshot and locked a player out. A revived character kept reading the recap of its own
death (#306, #316, #443, #449). List each table and field the action touches, test undo on a
row that has all of them, and refuse the cases that cannot be restored.

**16. A matcher built to block duplicate writes is too loose to delete with.** A repair would
have deleted real, different rows, and which one went depended on list order (#317). Use a
stricter rule for deletion, read each proposal, and pick the survivor by a fixed rule.

**17. On Vercel with postgres-js through Supabase's transaction pooler, never run queries
concurrently on one client.** Admin requests hung for 30 seconds. A client deadline, a region
pin and a connection preflight shipped first, each fixing something real but not the hang. The
cause was `Promise.all` pipelining queries on a single-connection client, which desyncs a
transaction pooler; idle timers never fire in a frozen function, and the pooler strips
`statement_timeout` (an online store #35, #36, #44, #46, #47). Await queries one at a time per
client, race a `select 1` against a short deadline before real work, and read
`pg_stat_activity` before guessing at slowness. Seen again, fixed another way (a live mobile app #15,
#174): `max: 1` queued concurrent sign-in checks into timeouts, and later each batch of merges
caused a 3 to 4 minute outage with "max client connections reached", because a frozen function
runs no timers and its idle connections never close. There the pool is larger than one with
short idle and connect timeouts, and each request is held open until its connections idle out.
Vercel's `attachDatabasePool` does that for other libraries but not for postgres.js.

*Docs check, 26 Dec 2026.* Supabase documents all of this. Transaction mode does not support query
pipelining, session settings do not carry from one query to the next (set a timeout on the role or
the function, not with `SET` in the session), and postgres.js needs `prepare: false` there.
Supabase's own serverless sample is `max: 1` with `prepare: false`.
(supabase.com/docs/guides/database/connecting-to-postgres)

**18. Prefer Drizzle's typed operators to raw `sql` templates.** A raw template cooks escape
sequences, so `\D` reached Postgres as `D` and a phone search stripped the letter D. A `LIKE`
on a uuid threw. A `Date` inside a raw template made a scheduled email sweep throw on every run
for six weeks (an online store #33, #34, #265). Use `gt`, `gte`, `eq` and friends; where raw SQL is
needed, use `[^0-9]`, cast uuids to text, pass ISO strings, and keep a source check that fails
on a `Date` in a raw template.

**19. Code that reads "the" row from a one-to-many table names which one.** Three readers took
the newest document for an order with no filter on its kind, so a document stored later would
have replaced the one the customer was sent (an online store #37, #42). Scope the read to owner and
kind with an ORDER BY, or enforce uniqueness in the schema.

**20. Count the rows of a new write path the day after it ships.** Three caches never wrote a
row, so two model calls were paid again on every question, about $27 a month, and a "mark as
read" button saved nothing to any account for a week while users wrote in twice (a live mobile app #89,
#155). After the merge, read the new table's row count and its newest rows, and keep a test
that writes and reads back through the shipped code against the real table.

**21. Measure every ingest against its source, part by part.** A parser dropped 16% of a
reference work for two months, lines were cut at a 600-character limit, and some editions were
missing a third of a book (a live mobile app #53, #91, #147, #151, #200, #209). Third-party editions
also carried footnote marks, HTML codes, rows shifted by one and text copied from a neighbour
(a live mobile app #117, #118, #151, #163), and characters the renderer read as markup (a live mobile app #45).
Compare kept counts per volume, chapter and edition with the source, check the longest text
against column limits, reject empty rows, the wrong script and text that fits a neighbour
better, and pin the totals in a test.

Seen again in a second product: unchecked errors (rule 4) in an online store #34, #35, #45, #263, and
missing values turned into plausible ones (rule 9) in an online store #77, #87, #102, #172, #242,
#263.

Seen again in a third product: missing privileges on a new table (rule 1) in a live mobile app #1, #14;
a change with no migration file (rule 2) in a live mobile app #24, #36; unchecked errors (rule 4) in
a live mobile app #89, #155; missing values (rule 9) in a live mobile app #13, #134, #184; missing indexes (rule
11) in a live mobile app #2, #33, #36; and a `Date` in a raw template (rule 18) in a live mobile app #1, #155,
#217.

Seen again in the smaller products: rule 1 in a course site #34; rule 2 in a live mobile app #4, #31
and a course site #34, #35; rule 4 in a live mobile app #53 and a course site #34; rule 5 in
a live mobile app #53 and a digital store #5.
