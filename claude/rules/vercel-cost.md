---
description: What a $1,000 Vercel bill taught (a live mobile app, 18 Nov to 7 Dec 2026), and the watchdog that now guards every project. A scraper made 94% of all requests, and 256,000 translated pages twice their needed weight were rebuilt daily from the priciest region. Check user agents first, block scrapers for free, never block search crawlers, price a page set before shipping it, keep big objects out of client props, refresh static page sets monthly, and watch the bill. Loads when Vercel config, layouts, translations or sitemaps are touched.
paths:
  - "**/vercel.json"
  - "**/next.config.*"
  - "**/app/**/layout.tsx"
  - "**/i18n/**"
  - "**/locales/**"
  - "**/messages/**"
  - "**/dictionaries/**"
  - "**/sitemap*"
  - "**/robots*"
---

# Vercel cost: what a live mobile app's December 2026 bill taught

mobile-app cost about $0.70 a day until 17 Nov 2026. From 18 Nov it cost $23 to $82 a day,
and nobody noticed for three weeks: $460 in November and about $300 in the first six days of
December. The full investigation is `docs/plan-2026-12-vercel-cost.md` in mobile-app.

There were two causes, and the order of the sections below is the order to check them in.

## 1. When requests jump, find out who is calling before changing anything

- **Where the user agents are:** the dashboard's **Firewall > Traffic** view, and since CLI 68.9
  the same data in a terminal, with no paid add-on (Observability Plus is off by the owner's choice):

      npx vercel@68.9.0 firewall traffic list --project <p> --since 6h --action allow \
        --dimension asn --dimension user-agent --dimension bot --limit 10 --json

  - `--action allow` matters: without it the counts include requests already denied or logged.
  - `--asn` takes the network's NAME as the rows print it ("Alibaba (US) Technology Co.,
    Ltd."), not its number; a number silently matches nothing.
  - `--dimension bot` lists only VERIFIED bots (Googlebot, OAI-SearchBot ...). Check it is
    empty for a network before blocking that network.
  - Dashboard filters by URL: `/<team>/<project>/firewall/traffic?filters=clientUserAgent+eq+'<UA, URL-encoded>'`,
    or by rule: `wafRuleId+eq+'<rule id>'`.
- **What does not show them:**
  - `vercel logs --json` has no user-agent field.
  - `vercel logs --query "userAgent:X"` silently ignores the field and returns the newest
    unfiltered lines (50 per call). Every "bot" came back identical.
  - `vercel logs` also filters to the current git branch unless given `--no-branch`: on a PR
    branch, production's logs come back empty.
  - *Docs check, 26 Dec 2026.* All three are true of the CLI on the laptop (54.x; check
    `vercel --version`). From v64 on, `vercel logs` has no branch filter at all, searches with
    a KQL `--query`, and lists request records with `vercel logs requests`. After any upgrade,
    prove that a filter really narrows the result before trusting it. (vercel.com/docs/cli/logs)
- **What it was:**
  - "Lightpanda/1.0", a free headless browser, sent 15.3M of 16.2M requests a day.
  - It came through thousands of home connections (Turk Telekom, Iraqi, Uzbek, Moroccan and
    UAE carriers, at most 3,100 requests per address), one TLS fingerprint
    (JA4 `t13d1710h2_5b57614c22b0_95ca0cbbc74b`).
  - It ran the site's JavaScript, so each visit fanned out into link prefetches and API calls:
    each language's chat page about 780,000 times a day, and the private app endpoints about
    117,000 times a day.
  - It never asked the AI anything; questions stayed flat.
- **The fix, free and live in under a second, with no deploy:** a WAF custom rule. Vercel bills
  no CDN requests and no transfer for denied or challenged requests, and custom rules are free
  on every plan (40 per project on Pro). Run it watch-only first. Check that everything the rule
  matched is the target (Firewall > Traffic, filtered by the rule), then deny:

      vercel firewall rules add "Block Lightpanda scraper" --condition '{"type":"user_agent","op":"sub","value":"Lightpanda"}' --action log --yes
      vercel firewall publish --yes
      # about 10 minutes later, once the rule's matches are all the target:
      vercel firewall rules edit "Block Lightpanda scraper" --action deny --yes
      vercel firewall publish --yes

  *Docs check, 26 Dec 2026.* Those are the commands of the CLI on the laptop (54.x). From v64 on
  (the watchdog pins 68.9.0), `rules edit` is `rules update`, and `publish` takes
  `--confirm-name <project> --effects-digest <digest>` after a first run that prints the digest.
  Run `vercel firewall rules --help` and use the form that CLI prints. Vercel's page also asks an
  agent to show the staged change to a person before it confirms a publish.
  (vercel.com/docs/cli/firewall)

  a live mobile app logged 108,600 matches in 10 minutes, all Lightpanda, then denied it.
  - A scraper that renames itself keeps its JA4: add a second rule on `ja4_digest`, also
    watch-only first.
  - Never block home IP addresses: real users share them.
  - For several projects at once, the REST call applies the rule live, with no publish step:
    `PATCH /v1/security/firewall/config?projectId=<id>&teamId=<team>` with
    `{"action":"rules.insert","id":null,"value":{...}}`. Done for four sites on 7 Dec; each
    tested afterwards: scraper 403, browser and Googlebot 200.
  - The rule belongs in a new site's launch checklist: free, and Lightpanda has no legitimate
    reason to read the owner's sites.
  - **REST rule changes are live at once, with no publish step:** `rules.insert`,
    `rules.update` (`"id":"<rule id>"`, the whole rule as `value`) and `rules.remove`
    (`"value":null`), each proven on 11 Dec 2026. Two traps: a description over 256 characters
    fails with a misleading 400 "`action` should be equal to constant", and `mitigate` wants
    `rateLimit`, `redirect` and `actionDuration` present as `null`. The CLI's `firewall rules
    update` instead stages a draft that `firewall publish --confirm-name <project>
    --effects-digest <digest the first publish prints>` makes live.
- **The second scraper looked exactly like Chrome (Dec 2026).** Two days after Lightpanda was
  blocked, headless Chrome on Alibaba Cloud's Singapore network (AS45102) made 1.5M requests a
  day, 60% of the site's: the plain current Windows Chrome user agent and real Chrome's TLS
  print, so neither could be blocked without hitting people. Vercel's bot detection did not
  count it as a bot, so Bot Protection would not have stopped it.
  - **Block such a scraper by its network:** `{"type":"geo_as_number","op":"eq","value":"45102"}`,
    after checking the network sent no verified bot (`--dimension bot --asn "<name>"`) and that
    people do not browse from it (a data-centre network, not a home or phone one). Once denied
    it nearly gave up: about 1,300 requests in the next two hours, against 12,700 every 15
    minutes while it was only watched.
  - A "verified bots excepted" condition (`bot_status`) is refused with a 402 without the paid
    Priority add-on; the network check above is the free substitute.
  - Never block a whole country: people in China browse from China Telecom, Unicom and Mobile;
    the scrapers were on cloud networks (Alibaba 45102, Tencent 45090, Huawei 55990).
- **Never block search or AI-search crawlers** (Googlebot, bingbot, OAI-SearchBot,
  PerplexityBot, Claude-SearchBot): they are the reach the owner wants. Make their reads cheap instead
  (sections 2 to 4). Blocking a crawler is a last resort, only if it is shown to be the only way.

## 2. Price a page set before shipping it

- **Every crawl of a page is billed:**
  - Origin transfer: the page leaving the function region, priced per GB in that region.
  - An ISR write when the page is built (8 KB units).
  - ISR reads.
  - A CDN request even when cached.
  - Fast Data Transfer, the bytes from the CDN to the visitor or crawler, on every request.
    (Added 26 Dec 2026 from vercel.com/docs/manage-cdn-usage. Origin transfer and ISR reads
    happen only when the CDN's own copy has run out; CDN cache reads are free.)
- **The estimate:** pages × (HTML + RSC payload) × crawls a day × the region's price per GB,
  plus the writes. Measure one real page first:

      curl -s https://<site>/<page> | wc -c
      curl -s -H "rsc: 1" https://<site>/<page> | wc -c

  - a live mobile app had 256,223 sitemap pages at about 200 KB each, read daily by ChatGPT's search
    crawler (175k requests a day), GoogleOther, Bing, Amazon, ElevenLabs, Perplexity and others.
  - That came to 45 to 120 GB a day sent out of Mumbai.
- **The region is a price, and it is chosen once:** `vercel.json` `"regions"` sets where
  functions and the ISR cache live.
  - Origin transfer per GB (Vercel's regional pages, Sep 2026):

    | Region | Origin transfer per GB | ISR writes per million |
    |---|---|---|
    | Washington `iad1` | $0.06 | $4.00 |
    | Paris, London | $0.06 | $4.80 |
    | Frankfurt | $0.06 | $5.20 |
    | Mumbai `bom1` | $0.25 | $4.40 |
    | Singapore | $0.27 | $5.20 |

  - Database round trips from Mumbai (AWS, p50, cloudping): Washington about 190 ms, Paris
    107, London 113, Frankfurt 127, Singapore 65, UAE 27.
  - **Content pages cannot simply move later.**
    - Next.js on Vercel honours a per-page `preferredRegion` only on edge-runtime pages (Next 16
      docs), and pages that read a database run on Node. Next 16 now marks `preferredRegion`
      deprecated altogether (docs check, 26 Dec 2026).
    - The ISR cache follows the project's default region (Vercel docs).
    - Moving content pages therefore means moving the whole project's home and pinning every
      database-heavy route back. That pinning is undocumented for Next.js routes, and if one pin
      silently fails, the chat runs far from its database.
    - a live mobile app (Dec 2026) put this off until its bill proves the move is worth about $100 a
      month. If it is, test it on a preview first, with response headers showing which region
      answered.
  - **So decide at the start.** A site whose bill is mostly crawler traffic is cheapest with its
    database and functions together in `iad1`. Keep functions next to the database either way.
- **More pages bring more crawlers.** IndexNow and big sitemaps work; budget for it.
- **A long list of links fetches every page it lists.** Next.js prefetches each `<Link>` as it
  scrolls into view: one hadith book page, scrolled to the end, fetched 113 page payloads
  (626 KB) nobody opened, and every crawler that runs the page's script does the same, each
  fetch a billed request. Fetch on intent instead, Next 16's own pattern: `prefetch={intent ?
  null : false}`, with `intent` set on mouse enter, touch start and focus (in the App Router,
  `prefetch={false}` stops hover prefetching too).

## 3. Never pass a big object from a server component to a client component

- **What happens:** props from a server component to a client component are serialized into
  every page's HTML and into its RSC payload (the data the app fetches when it navigates and
  prefetches).
- **What it cost a live mobile app:** its `[lang]` layout handed the whole translation dictionary to a
  client provider. That was 121 KB of a 221 KB French page and 137 KB of a 161 KB chat page,
  across 212,000 translated pages.
- **The fix that held:**
  - One small client shell per language that imports its own dictionary.
  - The shells load with `next/dynamic` from a client component, with no `loading` option: no
    Suspense boundary of its own, rendered on the server and its file preloaded, so the HTML
    stays complete.
  - Importing all the shells plainly (measured from the server layout) put all eight
    dictionaries in one 1 MB browser file under Turbopack. Next's docs say a client component
    imported dynamically by a server component is not code-split either.
  - Result: French hadith page 221 KB to 100 KB, page data 157 KB to 41 KB.
  - Visible text, head tags and on-screen text are identical in all 9 languages.
- **Check after building:**
  - A string only one page uses must not appear on another page:
    `curl -s https://<site>/<lang>/<other page> | grep -c "<that string>"` must print 0.
  - Guard it with a test (mobile-app's `eval/test-page-weight.ts`).

## 4. Static page sets refresh monthly, not daily

- **Daily rebuilds were mostly billed:** a page rebuilt on `revalidate` often comes out
  byte-different, with the same words but the RSC stream in another order. Vercel bills a write
  for each changed copy; an unchanged rebuild is free. a live mobile app made 147,000 rebuilds a day, and
  14 of 21 measured came out different.
- **Text that only changes with a merge:** `export const revalidate = 2592000` (30 days, a plain
  number, since Next must read it statically). Keep a day only where the data changes outside
  deploys. Pin each route's period in a test (`eval/test-isr-refresh.ts`). With Cache
  Components switched on in Next 16 the `revalidate` export is removed and the period is set
  with `cacheLife` (docs check, 26 Dec 2026).
- **Every production deploy starts an empty ISR cache** (one cache per deployment), so every
  crawled page is rebuilt again. 96 merges in 12 days meant $21 to $25 a day in writes on
  busy days. On a big site, merge a batch in one sitting rather than spread over the day.

## 5. Watch the bill: three weeks went unnoticed

- **The daily check:**

      node --env-file=~/.claude/.env.local ~/.claude/bin/vercel-bill.mjs [project] [--days=30]

  It prints each project's daily cost and the services that moved, and flags any day above 3x
  its 14-day median. Run it when a session touches a Vercel project's caching, pages or
  regions, and on every "is everything working".
- **Money totals come from the Usage tab, not the API.**
  - The project's Usage tab shows the billing cycle's totals per service: Current or Previous
    Billing Cycle. The cycle starts on the 3rd at midnight, Pacific time.
  - The billing API applies the plan's included allowances relative to the window you ask
    for, so the same days show different dollars. 18 Nov to 6 Dec came out between $729 and
    $797 depending on the window.
  - Use the API, and `bin/vercel-bill.mjs`, for daily trends and spikes; use the Usage tab for
    what the invoice says.
  - **The API's days are Pacific days** (08:00 to 08:00 UTC in winter, 07:00 in summer),
    labelled by their date, whatever start time you give it, and it returns only days that
    have ended before `to` (measured 11 Dec 2026). A window ending at UTC midnight therefore
    leaves out the newest day; judge the newest day the response holds.
- **An alert is the owner's:** Spend Management (team Settings > Billing) can email the owner at a threshold.
  Money settings are the owner's; recommend it once, never change it.
  - A budget emails at 50%, 75% and 100%.
  - A team budget counts metered usage beyond the Pro plan's monthly credit. A budget can also
    be set for one project, call a webhook, or pause production (docs check, 26 Dec 2026:
    vercel.com/docs/spend-management).
  - A budget set after a spike trips on spend that already happened. The owner's $300 budget, set
    7 Dec, stood at $239.88 that day.
- **Flat Rate CDN (docs check, 26 Dec 2026):** Vercel now sells fixed monthly tiers for CDN
  requests and transfer. The lowest tier comes with Pro (1M requests, 1 TB), and paid tiers
  start at $20 a month for 10M requests. It does not cover origin transfer or ISR reads and
  writes. A money setting, so the owner's: mention it once. (vercel.com/docs/pricing/flat-rate-cdn)
  - *Measured on the owner's bill, 26 Dec 2026: not worth switching on.* The tiers are $20 for 10M
    requests, $100 for 50M and $300 for 150M a month. The team ran about 41.5M requests a
    month (9.7M in the week to 25 Dec), which cost about $75 to $100 on demand against $100
    for the matching tier. Past 50M the next tier is $300, where on demand would be about $120
    to $140. And it covers little of a bad month: 14% of November's bill and 23% of
    December's, because the scraper months were origin transfer, cache writes and compute.
    What it buys is a fixed price for requests in a spike, nothing more. The owner agreed that day to
    leave it off.
  - The whole bill that week ran at about $18.60 a day. Re-measure with `bin/vercel-bill.mjs`
    before quoting any of this.

## 6. The watchdog: the next scraper is caught within hours

Lightpanda ran three weeks unnoticed; the Alibaba scraper ran two days and Vercel's bot score
missed it. Since 11 Dec 2026 a GitHub Action in this repo, `.github/workflows/vercel-watchdog.yml`
running `scheduled/vercel-watchdog/run.mjs`, watches every project on the team. Approved by
The owner as the second exception to "nothing scheduled".

- **Every 6 hours** (00:17, 06:17, 12:17, 18:17 UTC) it reads each project's last 6 hours of
  allowed requests and blocks by itself only what is clearly a robot, over the bar of a
  quarter of the site's requests and 25,000 in 6 hours:
  - **a data-centre network** on its list (Alibaba, Tencent, Huawei, AWS, DigitalOcean,
    Hetzner, OVH, Linode, Vultr, Oracle, Contabo, Scaleway, Leaseweb, M247, Datacamp), with at
    least 80% of its requests posing as a browser and not one from a verified bot;
  - **a bare program name** ("Lightpanda/1.0": no platform, so not an app or a browser) that
    is not a crawler, an HTTP library or a word from one of the owner's project names.
- **How it blocks:** a watch-only (`log`) rule first; after 10 minutes it checks that what
  matched is still the target and has no verified bot, then switches the rule to deny, or
  removes it again. At most 3 blocks a run. Each block emails the owner what, how much, and how to
  undo it.
- **Never blocked:** Google (also Google Cloud, where its fetchers and agents run), Microsoft
  (Bing, OpenAI), Meta, Apple, and the networks of Apple's private relay (Cloudflare, Akamai,
  Fastly); declared crawlers; home and phone networks. A scraper hiding behind home connections
  with a browser's user agent is reported, never blocked.
- **The daily email** (00:17 UTC run, only when there is something): what is over the bar but
  not clearly a robot, any project whose newest billing day was at least double its 14-day
  median and at least $3 (with the top networks and user agents behind it), and anything it
  could not read. Run on the real history, it flags 18 Nov ($10.19 against $0.77) and
  19 Nov ($33.89), the first two days of the Lightpanda bill.
- **Undo:** switch the rule off in Firewall > Rules (or `rules.update` with `"active":false`).
  A rule that names a network or program, on or off, is never touched again: an undo stays
  undone. Delete the rule only to let the watchdog judge that traffic afresh.
- **Test it without changing anything:** `node scheduled/vercel-watchdog/run.mjs --dry-run
  --digest` (env: `VERCEL_TOKEN`, `VERCEL_TEAM_ID`, `VERCEL_TEAM_SLUG`, and `VERCEL_CLI_JS`,
  the path to an installed `vercel@68.9.0`'s `dist/vc.js`). Knobs for a real block test:
  `--only=<project> --only-ua="<made-up>/1.0" --watch-minutes=3 --tag="[test] "`, and
  `--day=YYYY-MM-DD` judges a past bill. A pull request that touches it runs the dry run.
- **The CLI runs without a shell**, because user agents are written by whoever sends the
  requests; a rule is only ever made from a token matching a strict pattern.
- **Cost:** about 2 minutes of GitHub Actions a run, ~240 minutes a month, inside the plan's
  included allowance (GitHub now states it in dollars, at $0.006 a Linux minute; docs check,
  26 Dec 2026).
