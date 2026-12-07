---
description: What a $1,000 Vercel bill taught (a live mobile app, 18 Nov to 7 Dec 2026). A scraper made 94% of all requests, and 256,000 translated pages twice their needed weight were rebuilt daily from the priciest region. Check user agents first, block scrapers for free, never block search crawlers, price a page set before shipping it, keep big objects out of client props, refresh static page sets monthly, and watch the bill. Loads when Vercel config, layouts, translations or sitemaps are touched.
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

- **Where the user agents are:** only the dashboard's **Firewall > Traffic** view shows them,
  for the last 24 hours. It lists Top User Agents, Top JA4 digests, Top AS names and Top
  paths, and needs no paid add-on (Observability Plus is off by the owner's choice).
  - Filter by URL: `/<team>/<project>/firewall/traffic?filters=clientUserAgent+eq+'<UA, URL-encoded>'`.
  - Filter by rule: `wafRuleId+eq+'<rule id>'`.
- **What does not show them:**
  - `vercel logs --json` has no user-agent field.
  - `vercel logs --query "userAgent:X"` silently ignores the field and returns the newest
    unfiltered lines (50 per call). Every "bot" came back identical.
  - `vercel logs` also filters to the current git branch unless given `--no-branch`: on a PR
    branch, production's logs come back empty.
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
- **Never block search or AI-search crawlers** (Googlebot, bingbot, OAI-SearchBot,
  PerplexityBot, Claude-SearchBot): they are the reach the owner wants. Make their reads cheap instead
  (sections 2 to 4). Blocking a crawler is a last resort, only if it is shown to be the only way.

## 2. Price a page set before shipping it

- **Every crawl of a page is billed:**
  - Origin transfer: the page leaving the function region, priced per GB in that region.
  - An ISR write when the page is built (8 KB units).
  - ISR reads.
  - A CDN request even when cached.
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
      docs), and pages that read a database run on Node.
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
  deploys. Pin each route's period in a test (`eval/test-isr-refresh.ts`).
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
- **An alert is the owner's:** Spend Management (team Settings > Billing) can email the owner at a threshold.
  Money settings are the owner's; recommend it once, never change it.
  - A budget emails at 50%, 75% and 100%.
  - It counts on-demand charges after the plan's $20 included credit.
  - A budget set after a spike trips on spend that already happened. The owner's $300 budget, set
    7 Dec, stood at $239.88 that day.
