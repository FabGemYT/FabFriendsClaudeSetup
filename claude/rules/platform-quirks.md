---
description: The platform lies quietly. Supabase, Vercel and Next traps that fail silently, learned across a live web game 2026-05 to 2026-10 (PostgREST 1,000-row cap, env vars need a redeploy, CDN cache keys, noindex on rewrites, RLS deny-all, 1fr grids, crashing tests, first push goes to production, the open vercel.app copy of the site). Loads when Supabase, SQL, API routes, config or scripts are touched.
paths:
  - "**/supabase/**"
  - "**/*.sql"
  - "**/app/api/**"
  - "**/pages/api/**"
  - "**/lib/**"
  - "**/scripts/**"
  - "**/middleware.*"
  - "**/proxy.*"
  - "**/next.config.*"
  - "**/vercel.json"
  - "**/robots.*"
---

# The platform lies quietly (Supabase, Vercel, Next; learned across a live web game 2026-05 to 09)

Every trap here fails SILENTLY. No error, no warning, no log line. That is what makes them worth
writing down: the code looks right, the number is simply wrong, and it stays wrong for months.

**1. THE TRANSPORT CAPS EVERY READ AT 1,000 ROWS AND SAYS NOTHING.** PostgREST answers with at
most a thousand rows, `error: null`, no truncation flag. A query asking for 277,573 rows and a
query asking for a thousand are indistinguishable from the calling code.

*Docs check, 26 Dec 2026.* The 1,000 is a Supabase project setting (max rows, in the API settings),
not a fixed limit of the transport, and Supabase advises keeping it low. A read can ask for the real
total with `count: 'exact'`, which is how a cut-off read is detected.
(supabase.com/docs/reference/javascript/select)

**NINE separate defects in one project.** Each looked like something else at the time:

| what it looked like | what it was |
| --- | --- |
| a save opened showing its OLDEST 500 turns, nothing recent | 2 rows a turn past the cap |
| a world forgetting a vow, a name, a parentage | the oldest canon dropped from memory |
| an email blast reporting 10 recipients | there were 116 |
| a weekly report saying "+$58.63 net" | the real week was **-$116.70** |

That last one told the operator the owner was profitable for as long as the report existed.

- **NEVER SUM OR COUNT IN APPLICATION CODE.** If you are adding up, counting, or taking a top ten,
  do it in SQL and return one row. Paging a quarter of a million rows into Node to total a column
  is a correct answer to the wrong question.
- Any read not scoped to a single owner needs `.limit()`, `.range()`, or an explicit paging loop.
- **A guard that names three queries is whack-a-mole.** Scan for the SHAPE: a select on a table
  that can grow, with no bound and no owner scope. Naming instances is how the tenth one gets in.

**2. AN ENV VAR IS NOT LIVE UNTIL YOU REDEPLOY** (already in FOUNDATION; it belongs here too).
Vercel bakes them in at BUILD time. `vercel redeploy <id> --target=production` rebuilds the same
commit and is not the merge gate.

**3. VERCEL KEYS ITS CDN CACHE ON THE RESOLVED PATH,** which the response reports as
`X-Matched-Path`. That is what makes a middleware rewrite safe: two visitors rewritten to
different pages get different cache entries. **Measure it with a header dump before relying on
it**, the whole geo-pricing design rests on this being true.

*Docs check, 26 Dec 2026.* Vercel documents the cache key as the method, the request URL, the host,
the deployment and the scheme, and says nothing about `X-Matched-Path` or rewrites. So separate
entries per rewrite are observed behaviour, not a promise, and the header dump stays essential. The
documented way to cache one address differently per country is a `Vary: X-Vercel-IP-Country` header
on the response. (vercel.com/docs/caching/cdn-cache/purge, vercel.com/docs/caching/cdn-cache)

**4. A `noindex` ON A REWRITE TARGET APPLIES TO THE SOURCE URL.** If `/pricing` is rewritten to
`/pricing/c/INR`, then a noindex on the second is a noindex on `/pricing` for everyone the rewrite
applies to. Use **robots.txt**, which matches the requested URL and never sees an internal
rewrite.

*Docs check, 26 Dec 2026.* robots.txt stops crawling, not indexing. Google says a blocked page can
still appear in results if other pages link to it, and a noindex on a blocked page is never seen. So
use robots.txt here only to keep crawlers off the internal address, never on a page that has to drop
out of the index. (developers.google.com/search/docs/crawling-indexing/block-indexing)

**5. RLS ON WITH NO POLICIES MEANS DENY-ALL,** which is the safe direction, but a client read
returns an empty list rather than an error, so a feature reading a service-role-only table looks
like it has no data rather than no permission.

**6. `1fr` IN A CSS GRID WILL NOT SHRINK BELOW ITS CONTENT.** It is `minmax(auto, 1fr)`. One long
string in one cell widened every card and pushed the whole page sideways, 189px of horizontal
scroll, invisible in the language it was designed in. Use `minmax(0, 1fr)`.

**7. A CRASHING TEST PRINTS NO SUMMARY, AND A SWEEP GREPPING FOR "N failed" COUNTS IT AS A PASS.**
Two suites had stopped loading entirely and the sweep reported no failures. **Absent summary is a
failure.** The cause was an `@/`-aliased import added to a module that bare Node loads, anything
a test imports directly must stay dependency-free.

**8. `NEXT_RUNTIME` is set only inside a Next server; `VERCEL` only on a deployed one.** Both
together identify "a Next server on a laptop", which is the honest way to stop a local test run
sending real email to real people. Verified rather than assumed: `NEXT_RUNTIME` is absent in a
plain `node script.mjs`.

**9. A NEW VERCEL PROJECT BUILDS ITS FIRST GIT PUSH AS PRODUCTION, WHATEVER THE BRANCH.** Measured
6 Oct 2026 (a second online store): a project linked to GitHub with no production deployment yet took the
first push of a feature branch as `target: production` and aliased it to `<project>.vercel.app`;
every later push built as a preview. So on any new project, put `main` live first (create the
project, then deploy `main` or push to it) before any branch push, or unmerged code goes live.

*Docs check, 26 Dec 2026.* Vercel now documents this: the first deployment of a new project is
always a production deployment, from Git or from the CLI, and that still holds if the first one
failed. (vercel.com/docs/deployments/environments)

**10. THE PRODUCTION `<project>.vercel.app` ADDRESS SERVES THE WHOLE SITE, OPEN TO SEARCH ENGINES.**
Measured 29 Nov 2026 (a live mobile app): `mobile-app.vercel.app` answered 200 with no
`X-Robots-Tag`, while the team address and previews get Vercel's own noindex. Canonical tags had
kept it out of the index, but it is a full copy of the site under Vercel's name. Send
`X-Robots-Tag: noindex` for that exact host from `next.config` `headers()`, with
`has: [{ type: "host", value: "<project>\\.vercel\\.app" }]`: Next matches it as `^value$`, with
the port dropped and lowercased; test it with `matchHas` from
`next/dist/shared/lib/router/utils/prepare-destination`. Not the redirect Vercel's docs also
offer: they do not say which address cron jobs are called on, and a redirect could stop them
without a word. After the deploy, `curl -sI` both hosts: noindex on the vercel.app one only.

Items 11 to 26 were mined from the PR history of every project in December 2026.

**11. Work fired after the response with a bare `void` promise may never run.** A serverless
function can be frozen the moment its response is sent. Memory writes registered inside a
stream callback never ran, a card-declined email was never sent, and 169 welcome emails, one
signup in eight, never went out; the first fix had covered billing emails and missed these
(a live web game #2, #197, #245). Register post-response work with `after()` before returning, log its
failures, and keep a test that fails on a statement-level email or push without it.

**12. Next reads route segment config without running the module.** `export const maxDuration =
A_SHARED_CONSTANT` failed every production build for an hour, so nine merged PRs did not ship.
The build had passed on a branch without that line (a live web game #258). Write `maxDuration`,
`revalidate` and the like as plain numbers, check them against the shared constant in a test,
and build the merged result before calling it done.

*Docs check, 26 Dec 2026.* On Next 16 with Cache Components switched on, the `dynamic`, `revalidate`
and `fetchCache` exports are removed altogether, and caching is set with `'use cache'` and
`cacheLife`. `maxDuration` stays.
(nextjs.org/docs/app/api-reference/file-conventions/route-segment-config)

**13. Decide per-request facts on the server, and never read a server env var in client code.**
A client component read a flag that was not `NEXT_PUBLIC_`, found `undefined`, failed open and
showed live buy buttons on a closed store. A client-side app check painted the wrong content
for a frame. `headers()` in a shared footer made the browse and pricing pages dynamic (a live web game
#136, #153, #165, #204, #223, #224). Gate in middleware (`proxy` since Next 16) for prerendered pages and pass server
flags down as required props.

*Docs check, 26 Dec 2026.* Next replaces a variable without the `NEXT_PUBLIC_` prefix with an empty
string in the browser. Put `import 'server-only'` at the top of every module that reads a server
variable: a client import of it then fails the build, and nothing fails open.
(nextjs.org/docs/app/guides/data-security)

**14. A missing production env var must fail loudly.** Production `NEXT_PUBLIC_SITE_URL` was
localhost, so the sitemap, the canonicals and the share tags all pointed at localhost. Store
credentials were never added to production, so "Restore purchases" and a daily store check did
nothing, without a word (a live web game #82, #228). For each variable a change reads, run
`vercel env ls production`, curl the live output after the deploy, and throw or alert when a
required key is missing instead of returning null.

**15. One slow loop in a cron starves everything queued behind it.** A nightly job ran fifty
7-second calls one after another, hit the 300-second limit, and the renewal emails, win-back
emails and push sweep behind it never ran (a live web game #171). Put money and messaging first, batch
slow calls a few at a time, and stop the loop on a wall clock well under the limit (the fix
ran five at a time and stopped at 240 seconds).

*Docs check, 26 Dec 2026.* 300 seconds is Vercel's default, not the ceiling: a Pro project can set a
default of up to 800. And `getDeadline()` from `@vercel/functions` returns the real cut-off time of
the running call, so a loop can stop a margin before it without a hard-coded number.
(vercel.com/docs/functions/configuring-functions/duration,
vercel.com/docs/functions/functions-api-reference/vercel-functions-package)

**16. A scheduled job that dies leaves no trace.** Two nightly jobs hit their 5-minute limit
every night from mid-October, and Vercel kept no record of it, so win-back emails, a credit
alarm and a price watch stopped without a word. The morning check then timed out too (a live web game
#516, #544). Have every job write a "finished" row as its last step, flag any day with fewer
finishes than were scheduled, and log each job's runtime.

**17. Functions run far from the database until they are pinned next to it.** Functions had run
in Washington with the database in Tokyo since launch: the turn's first word came 1.4 seconds
late and a page took 3.3 seconds instead of 1.7. Next's per-page region setting was not
honoured (a live web game #516, #517, #536). Pin cron and database-heavy routes to the database's
region in `vercel.json`, confirm it in the `x-vercel-id` header, and guard the setting with a
test. `rules/vercel-cost.md` has the cost side of regions.

*Docs check, 26 Dec 2026.* Next's per-page `preferredRegion` is deprecated, which is why it was not
honoured. Vercel's advice is to set the project's default function region next to the database
(dashboard or `vercel.json`), and to override per function only for a second data source.
(vercel.com/docs/functions/configuring-functions/region,
nextjs.org/docs/messages/preferred-region-deprecated)

**18. In middleware (`proxy` since Next 16), check the Supabase session locally.** Middleware called `getUser()`, a
network call to the Auth server, before about 280,000 requests a day and never used the result.
`getClaims()`, a local signature check with a cached key, halved the response time (a live web game
#584). Call `getUser()` only in routes that need a verified user.

*Docs check, 26 Dec 2026.* `getClaims()` is local only on a project that uses asymmetric signing
keys. On the older shared secret it calls the Auth server on every request, exactly like
`getUser()`. Check which one a project uses before counting on the saving.
(supabase.com/docs/reference/javascript/auth-getclaims)

**19. A replaced image or asset gets a new filename.** Browsers, CDNs and mail clients keep old
copies: redrawn pictures would have kept showing the old ones for up to 31 days under the same
names (a live web game #496, #545, #584). Put a version in the path whenever content changes, and never
overwrite a cached file in place.

*Docs check, 26 Dec 2026.* On Vercel, `vercel cache invalidate --srcimg <path>` marks every size of
one source image stale on the CDN. Browsers and mail clients still hold their own copies, so the new
filename stays the rule. (vercel.com/docs/caching/cdn-cache/purge)

**20. A `transform` on an ancestor captures `position: fixed`.** A sticky action bar pinned
halfway down the page because a utility class left a transform on its wrapper, and its empty
observer target would never have fired. A JS-driven entrance animation froze half-faded when
the page opened in a background tab (an online store #81, #82, #83). Render fixed elements outside
transformed wrappers, give observer targets a height, do entrances in CSS, and look at the
real render. Layers are the same family: dialogs sat on a higher layer than menus, so a list
opened inside a dialog was hidden behind it, and of the 34 people who switched that feature
on, one managed to pick a value (a live mobile app #2, #154). Keep one written layer scale with menus
above dialogs, and click a menu inside a dialog in a browser test.

**21. A network fetch at build time is retried, and a rejected promise is never cached.** A
font fetch timed out during a production build, so a merged PR did not go live until the
deploy was retried by hand (an online store #95, #105). Retry timeouts and 5xx with backoff, fail at
once on 404, and drop failed entries from the cache.

*Docs check, 26 Dec 2026.* `next/font/google` already retries each fetch three times. A font that
still breaks a build is fixed for good by keeping the file in the repo and loading it with
`next/font/local`, which needs no network at build time. (github.com/vercel/next.js,
packages/font/src/google/fetch-css-from-google-fonts.ts)

**22. A cached page whose loader swallows a database error caches the error.** During a
70-second database blip a page was cached for a day without its counts. Later 381 renders
across about 150 pages were cached as "not found", some as a 404 or `noindex`, while a search
crawler was reading them (a live mobile app #141, #184). In a cached or ISR page, throw on any database
error so Next keeps the last good copy, retry once, and test each loader with the database
switched off.

**23. An iPad says it is a Mac, and a browser can add another vendor's API.** Since iPadOS 13
an iPad reports itself to websites as a Mac, so a phone check switched a sensor feature off on
every iPad. When Chrome added Apple's motion-permission function, a page that read its presence
as "iPhone" turned an Android compass from a random zero (a live mobile app #187, #219). Detect the
capability you need (the reading itself, touch points), keep one tested helper, and re-test
when browsers update.

**24. A lockfile regenerated on Windows drops the Linux-only packages CI needs.** An install
step failed on Linux for weeks because optional platform packages were never written into a
lockfile made on Windows, and the trap came back in two later PRs (a live mobile app #65, #93, #219).
Regenerate the lockfile in a Linux job, and keep a CI preflight that fails with that
instruction. Executable bits and paths go the same way: scripts committed from Windows as 644
never ran on a Unix clone, three times, and `cap sync` on Windows wrote backslash paths into a
Swift package file (the harness #34, #48, #53; a live mobile app #33, #41). Set the bit with
`git update-index --chmod=+x`, and search generated native files for backslashes before
committing.

**25. A raw NUL byte in a source file makes Git show every diff of it as binary.** Every PR on
one core file rendered as "Binary files differ", and a revert that one PR reported had never
happened (a live mobile app #89, #92). Write control characters as escapes, and keep a test that scans
source files for any control character other than tab and newline.

**26. On prebuilt pages, the first visit after a data change gets the old page.** Refreshing a
prebuilt product page at once made it return 404 and stay that way, twice. After a restock only
three pages were refreshed, so the cart, opened for the first time three days later, showed a
size as sold out with a total of Rs 0 while 9 were in stock (a second online store #18, #21, #26).
Revalidate in the background, then have a job open every page that shows that data before
buyers and crawlers do, and test the first load after a change, not the second.

*Docs check, 26 Dec 2026.* On Next 16 this is the documented default: `revalidateTag` with the `max`
profile serves the old page while the new one builds. For stock and prices, `revalidateTag(tag, {
expire: 0 })` makes the next visit wait for fresh data, and `updateTag` does the same inside a
Server Action. With those, the warm-up job is only needed where old-page-first is kept on purpose.
(nextjs.org/docs/app/api-reference/functions/revalidateTag)

Seen again in a third product: item 11 in a live mobile app #25, #26, #99, and item 17 in a live mobile app #2.
In the smaller products: item 12 in a live mobile app #38, #39; item 14 in a course site #1, #12 and
a digital store #5; item 16 in a digital store #19, #20 and a live mobile app #80; item 20 in
a course site #26, #38 and a digital store #13.

**The general rule behind all of them: if a failure would be invisible, go and look.** Query the
live table, dump the header, replay the real function over real rows. Every number in this section
came from measuring, and several contradicted what the code's own comments claimed.
