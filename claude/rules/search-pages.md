---
description: Search and AI-answer traffic, mined from the PR history in December 2026. Pages a crawler cannot reach, dates that do not track content, robots rules that hide the wrong page, titles cut into fragments, facts that sit only in structured data, IndexNow windows, and reading a market from clicks. rules/the-goal.md says what to aim for; this file holds what went wrong on the way. Loads when sitemap, robots, metadata or structured-data code is touched.
paths:
  - "**/sitemap*"
  - "**/robots*"
  - "**/*indexnow*"
  - "**/*metadata*"
  - "**/*seo*"
  - "**/*jsonld*"
  - "**/*json-ld*"
  - "**/*opengraph*"
  - "**/llms*.txt"
---

# Search and AI-answer pages (mined from the PR history, December 2026)

Each PR number names its project.

**1. Every page a crawler should find is reachable by a real link.** A homepage gallery used
buttons with `router.push`, so some pages were never crawled. Pages that exported their own
share tags dropped the image on 62 URLs. A sitemap listed dates for pages that did not exist
yet (a live web game #105, #134, #135, #163, #198, #217, #246; an online store #17, #20, #59, #66, #71, #75,
#99, #149). Render catalogue links as anchors, build every share-tag block through one helper,
put structured data only where its content is visible, and test that the sitemap, IndexNow and
the route folder agree.

**2. Every date a page shows or reports comes from a constant bumped in the PR that changes the
page.** 2,289 of 3,625 sitemap URLs carried the same day for six weeks while the pages changed,
and translated pages were dated before they existed. One page printed the build month. Guides
claimed a publish date older than the domain (an online store #108, #127, #128, #149, #151, #259,
#262). Keep one revision constant per page group, bump it in the PR that changes the content,
use the merge day, and fail the build when a page is dated before it existed.

**3. A robots `Disallow` is a prefix match, and it never goes together with `noindex`.**
`Disallow: /quality` blocked the public `/quality-testing` page the sitemap submitted, and an
old folder rule hid every certificate document. A crawler that cannot fetch a page never sees
its `noindex` (an online store #40, #71, #75, #108). Anchor exact paths with `$`, hide private pages
with `noindex` alone, and check that no sitemap URL is disallowed. The file is public too: it
named a private orders page, so anyone could read where it was (a small shop site #3). Protect
private pages with a key or sign-in, and send `noindex` in a header.

**4. Budget titles and descriptions by display width, and cut only at a clause boundary.** A
title clamp produced fragments and dangling prepositions, and 615 descriptions ran past what
Google shows, mostly in Japanese, Korean, Chinese and Thai (an online store #75, #101, #102, #149).
Measure width (CJK counts double), drop whole segments and then the brand before cutting, and
assert this for every title the site can emit, in every language.

**5. A fact an answer engine should cite is in the visible HTML.** Data that sat only in
structured data, or behind `noindex`, was close to unread (an online store #59, #60, #74). Every
value in structured data also appears on the visible page, and each key page opens with a
paragraph that answers its main question on its own.

**6. IndexNow gets only the pages dated in the last few days.** A daily job sent all 3,625 URLs
every morning and Bing flagged batch mode. A one-day window would have skipped any PR merged
the morning after it was written (an online store #109, #154, #156). Use a three-day window, send
nothing on a quiet day, and test the job against the real sitemap with a stubbed clock.

**7. Judge a language or a market by clicks, not by impressions.** One language was the
second-largest impression pool and earned one click in 28 days: 93% of its queries were the
same buying templates repeated per product, almost certainly a rank tracker (an online store #266).
Read the click rate and the share of template-shaped queries before calling it a market.

**8. The page's main text is in the HTML before any script runs.** A mount gate that waited for
the browser left every page's HTML empty. Moving it per route still left six main pages empty
to crawlers from June to November, and new pages under the same gate would have been empty too
(a live mobile app #18, #132, #152). Read browser-only state in effects, render content and links on
the server, and keep a test that fetches each page type without JavaScript and finds its main
text.

**9. A share image stays under about 300 KB.** The first share cards were 385 to 461 KB and
were rebuilt as small JPEGs before launch, on the belief that WhatsApp drops the picture above
about 300 KB (a second online store #9). Render share cards as JPEG, assert their size in the build, and keep prices and stock off
them, because previews are cached and forwarded.

*Docs check, 26 Dec 2026.* The 300 was never measured. WhatsApp's own page sets the image limit at
600 KB, at least 300 px wide and no wider than 4:1, wants the head with the share tags inside the
first 300 KB of the page, and needs the share title, text and address tags to be present and not
empty. Keep 300 KB as the target. 600 KB is where the picture is dropped for certain.
`bin/site-basics.mjs` checks both.
(developers.facebook.com/documentation/business-messaging/whatsapp/link-previews/)

Seen again in a third product (a live mobile app): rule 2 in #31, #126, #212; rule 4 in #127, #188;
rule 6 in #126, #151, #175. In the smaller products: rule 1 in a course site #20, and rule 2 in
a digital store #13.

## What worked, and was reused

- Local-language buying words taken from real Search Console queries (an online store #142).
- Sitemaps split by page type, so Search Console counts each (an online store #143).
- Landing visitors on their phone's language while never redirecting crawlers (an online store #126).


*Docs check, 26 Dec 2026, corrected the same day.* The last line above is the store's own
exception, not a rule for every site. Google's general advice is against redirecting people by
language, and the default on every other site is no redirect: each language on its own address
with language links both ways, a bar that offers the reader's language, and a switch. The first
version of this note told the reader to drop the store's redirect as well. That was wrong: the
owner chose it on 22 October 2026 for a measured reason, it answers Google's stated worry
(people and crawlers still reach every version), and two months later translated pages took more
search clicks than English ones. The standard, the exception and its conditions are in
`rules/translations.md`, "How a site decides its language". Googlebot crawls mostly from the US
and sends no language header.
(developers.google.com/search/docs/specialty/international/managing-multi-regional-sites)

*Measured, 26 Dec 2026.* Language links are ignored unless both pages point at each other. One
product's English home page listed none while every translated home page named it, so the home
page's links did nothing. `bin/site-basics.mjs` now checks this on every run
(`rules/site-basics.md`, item 11).
(developers.google.com/search/docs/specialty/international/localized-versions)
(developers.google.com/search/docs/specialty/international/managing-multi-regional-sites)