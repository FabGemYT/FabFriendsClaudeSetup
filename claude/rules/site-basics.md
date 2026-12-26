---
description: The small things every site ships with on day one (tab icon, iPhone icon, a share image on every page, real titles, a 404 that answers 404, robots and sitemap, no starter leftovers, language links that point both ways, brand on the sign-in, payment and email screens) and the one command that checks a live or preview link for them. Loads when a layout, page, icon, share-image, manifest, robots, sitemap, not-found or email template file is touched; read it before planning a new site or a new kind of page.
paths:
  - "**/app/layout.*"
  - "**/app/**/layout.*"
  - "**/app/**/page.*"
  - "**/app/**/not-found.*"
  - "**/favicon*"
  - "**/icon.*"
  - "**/icon?.*"
  - "**/apple-icon.*"
  - "**/apple-touch-icon*"
  - "**/opengraph-image.*"
  - "**/twitter-image.*"
  - "**/*og-image*"
  - "**/manifest.*"
  - "**/site.webmanifest"
  - "**/robots.*"
  - "**/sitemap.*"
  - "**/emails/**"
---

# Site basics: the small things, checked by a command

These are the things the owner has had to ask for again on every project. The share card alone was the
subject of sixteen PRs across six sites. On 26 December 2026, with the lessons already written
down, a check of the eight live sites still found gaps on five of them, nearly all of them pages
with no share image. A list did not stop that. A command that fails does.

## Run it

    node ~/.claude/bin/site-basics.mjs <domain-or-preview-link>

- **Before a PR on a site customers see is called ready, run it on the preview.** Fix what it
  calls MISSING in that PR, or say in the PR body why it stays. Lines marked `look` are notes.
- A protected preview needs its bypass header. Read the secret from its file into a variable
  first (`rules/secrets-map.md`), then pass `--header "x-vercel-protection-bypass: $SECRET"`.
  The header goes to the checked site only.
- On a preview, addresses that name the real domain are read from the preview itself, so the
  check sees the build that was asked for.
- A site of up to sixty pages is checked whole. A bigger one is sampled, one or two pages of
  each kind. `--all` checks every page in the sitemap.
- Exit code 1 means something is missing. `node ~/.claude/bin/test-site-basics.mjs` proves the
  checker itself in about a second.

## What every site ships with, on day one

1. **A tab icon made from the real logo.** A real `favicon.ico` (16, 32 and 48 px) and a square
   PNG of 192 px or more. Never the starter's triangle, never an SVG alone, and every file is
   what its name says. The reasons and the Google check are in `rules/design.md`, "Favicon".

2. **An iPhone home-screen icon**, 180 px. In Next that is `app/apple-icon.png`.

3. **A share image on every page, not only the home page.** In Next, a page that exports its
   own `openGraph` replaces the parent's whole block, image included. That is how a set of
   pages lost theirs once (a live web game #134), and the same gap was live on four other sites in
   December. Build every page's metadata through one shared helper that always adds the image,
   or give each section an `opengraph-image` file. Then run the command, because this is the
   gap a reader of the code does not see.

4. **The share image itself:** 1200x630, a JPEG, under 300 KB, at a full `https://` address,
   with a share title, share text and share address beside it. WhatsApp's own limit is 600 KB,
   300 px wide or more, and no wider than 4:1 (`rules/search-pages.md`, rule 9).

5. **A real title and description on every page.** None left over from the starter, and none
   that only repeats the home page's.

6. **A made-up address answers 404**, on a page that looks like the site.

7. **`robots.txt` and a sitemap**, and the open `vercel.app` copy of the site closed
   (`rules/platform-quirks.md`, item 10).

8. **No starter leftovers:** the template's `public/*.svg` files, its title, its README.

9. **The brand on the screens other companies draw.** The Google sign-in screen (the app's
   name and logo on the consent screen), the payment page (name, logo, the text on the card
   statement), and every email (sender name, logo, dark mode: `rules/web-design-lessons.md`).
   The command cannot see these. Open each one once and look.

10. **The organisation and its logo in the home page's structured data.** A note, not a failure.

11. **On a site in more than one language, the language links point both ways.** Every version
    lists every version, itself included, and a default (`x-default`). Google ignores a
    language link that the other page does not return. Found by hand on 26 December 2026:
    every translated home page of a live mobile app named the English one, and the English one named
    none of them. Its body is a client component, which cannot export metadata, so it only had
    what the root layout gives every route. The fix was a small server page that sets the
    language links alone and inherits the rest. For each page it checks, the command opens the
    default version and one other and expects this page listed there. How a site picks its
    language at all is in `rules/translations.md`, "How a site decides its language".
    (developers.google.com/search/docs/specialty/international/localized-versions)

For a store app the same list reads: the full icon set, the splash screen and the store
screenshots (`kickoff`, `launch-auditor`, the `store-screenshots` skill).

## What a clean run does not prove

That the icon is the right logo (open it and look), that the 404 page looks good, or anything
about emails, sign-in and payment screens. It is a check for missing things, not a design review.
