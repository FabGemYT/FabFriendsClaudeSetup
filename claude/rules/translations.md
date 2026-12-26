---
description: Translated products, mined from the PR history in December 2026. A translator that rewrites committed files, pages that fall back to English, visitors who read through their browser's own translation, numbers and names that must survive a translation, text matching that breaks outside English, how a site decides its language (one standard for every site, one store-only exception), how a user's language is decided, right-to-left pages and locale links. Loads when locale, message or translation files are touched; read it before planning any multilingual feature. The cost side of translated pages is in rules/vercel-cost.md.
paths:
  - "**/i18n/**"
  - "**/locales/**"
  - "**/messages/**"
  - "**/dictionaries/**"
  - "**/*translat*"
  - "**/*locale*"
  - "**/*i18n*"
---

# Translated products (mined from the PR history, December 2026)

Each PR number names its project. The first three cost the most.

## The translation run

**1. A translation run only adds new keys, and every hand fix is pinned.** The translator wrote
each language file whole from its cache, so anything the cache did not hold was dropped and
anything fixed by hand came back as the old text. Eleven hand-fixed Dutch lines returned as
West Frisian when an unrelated PR ran it. One run with a product filter deleted 256,667 lines.
A merge dropped 38 translated values that then showed English on live pages (an online store #111,
#115, #120, #121, #185, #212, #215, #217, #221, #225, #235, #247, #248, #253, #255). Merge only
new keys into the committed files. Write every hand fix into the cache and into a pin list
that covers product content as well as interface text. Compare every language file with main,
key by key, and fail on any value lost.

**2. Let one open PR at a time own the large generated files.** Two PRs that each re-ran the
translator over all 18 language files clashed with main twice, and a line-by-line merge of the
product data file cut product objects in half (an online store #120, #121, #255, #258, #259, #263).
Merge such files entry by entry, keyed by id, and chain the PRs instead of opening them side
by side.

**3. When the English changes, translate the change in the same PR.** The text layer shows
English for any field whose English source changed. New products shipped English-only on 18
language versions for days, and one run left 62 lines in English (an online store #94, #95, #140,
#184, #205, #210, #253). Re-translate every edited source line before merge, and keep a render
check that counts English fallbacks per language, so a stale field fails the build.

**4. Check what the translator returned.** All 17 new Spanish lines came back in Chinese and
passed, because the script check only looked at non-Latin languages (a live web game #359, #389, #468).
Eleven lines on a live Dutch site were West Frisian, and Russian words carried a hidden Latin
letter; every script check passed them (an online store #110, #111, #114, #120, #121). Require each
line to be mostly in its language's script, Latin languages included. Run a dictionary pass
where one exists and a mixed-script scan everywhere. Pin the translation client to tested
hosts, and test the checker itself on real tricky lines.

**5. Every number and every code in the source survives unchanged.** A translated certificate
printed a rating sentence in a pH row, one language changed an amino-acid count, and a model
turned a product code into the name of a different compound (an online store #95, #110, #121, #144,
#217, #221, #256). Refuse a translation that changes or drops a number, never send a code-only
name to the model, and replay any change to the number check over the whole corpus first.

**6. Give the translator a glossary, and pass UI labels into sentences as placeholders.** A
button's name came out as a different word from the button itself in eight languages, and one
phrase was read as people in seven (a live web game #416, #467, #507, #545; an online store #101, #102, #129,
#212, #215). Keep a glossary of product words per language, pass button names in as
placeholders, and read new lines in each language before shipping.

## The reader

**7. Some visitors read through their browser's own translation.** A customer reading the
English site through Chrome's translation hit the error page at Add to Cart every time, and
nobody knew. Page translation also rewrote 18 of 142 prices (an online store #124, #125, #126).
Install a translation-resilience layer before hydration, mark every price `translate="no"`,
make the error page report what it caught, and test checkout under a real translator. The store
then went one step further and lands outside arrivals in their phone's language, so the browser
has nothing to translate. That step is an exception with conditions, not the default: see "How a
site decides its language" below.

**8. A user's language comes from their own typed words.** Emails were nearly sent in English
to players who play in French and Traditional Chinese. Canned lines stored in the same column
as typed text made everyone look English. A dash ban that suits English would have broken
French and Spanish dialogue, where the dash marks speech (a live web game #128, #191, #197, #211).
Sample only the user's own input, leave out system and button text, decide by script first,
and scope punctuation rules to the language they belong to. It kept happening: hidden English
lines and English notes set the wrong language in 8 more PRs (a live web game #375, #448, #450, #451,
#455, #456, #570, #579).

**9. On a right-to-left page, isolate every left-to-right run.** English quotes inside Arabic
pages read backwards, and the official phone number printed backwards (an online store #95, #96,
#100, #175). Wrap numbers, codes and quoted English in `dir="ltr"` or `dir="auto"`, and look at
a rendered Arabic page before merge.

**10. Locale routing swaps every link in the same PR.** Every link on the German, Spanish and
other language pages led back to English for a day: the locale-aware link was built and 47
files stayed on the plain one (an online store #93, #99, #100). Replace every link import in the
routing PR, and add a render check that fails when a localized page links to an unprefixed
page that has a localized version.

## How a site decides its language

The three translated products were built months apart and looked different. They are one
system, checked on the live sites on 26 December 2026. Use it for every new site.

**The base, on every site.**
- Each language has its own address (`/de/pricing`). English keeps the addresses it always had.
- The address decides the language. Nobody is sent anywhere by country, ever. A price may
  follow the country; the language never does.
- Every version lists every version and a default, in both directions (`rules/site-basics.md`,
  item 11, and the command checks it).
- A one-line bar offers the reader's language, written in that language, and a switch is always
  in reach. A choice is remembered and beats everything else.
- A screen with one address for everyone (the game, the app shell, checkout, the account) takes
  its words from the remembered choice, then from the device's language. Its address does not
  change.
- A native app opens in the phone's language the first time. It has no address bar to choose
  from.
- A crawler gets the page its address names. Google's crawler sends no language header, so this
  holds without keeping a list of crawlers.

a live web game is the plain form of this. a live mobile app is the same with no server code.

**The one exception: a store whose customers were reading it through their browser's
translator.** an online store lands a visitor who arrives from outside in their phone's language, by a
temporary redirect. The owner decided it on 22 October 2026, the day after page translation
crashed the cart and rewrote prices (rule 7). It is narrow on purpose:
- only a real browser opening a page from outside the site: typed, a bookmark, another app or
  another site. A click inside the site never changes the language;
- by the phone's language, never by country;
- a language the visitor chose wins over the phone's, for a year;
- only pages that exist in every language, and never a crawler or a link-preview fetch;
- temporary and never cached, so one visitor's answer is never served to the next.

Google's general advice is against language redirects, because people and crawlers might then
not reach every version. Here they do, and the numbers held. Two months in, translated pages
took more search clicks than English ones, and the top search page was a Korean product page
(Search Console, the four weeks to 24 December 2026). Ten kinds of visitor were replayed
against the live site that day, and all ten got the page this section says they get.

**Do not remove the store's redirect, and do not add one to another site, without numbers from
that site and the owner's yes.** What it costs is real: an address typed by hand in another
language bounces back to the phone's language until the visitor uses the switch.
(developers.google.com/search/docs/specialty/international/managing-multi-regional-sites)

## The code

**11. Text matching must work outside English.** A key normaliser that kept only `[a-z0-9_]`
turned Chinese skill names into empty strings, so a player could never gain a skill. `\b` failed
on "décédé" because JavaScript word boundaries are ASCII-only. `\bsex\b` missed "sexual", and
`read` matched "already" (a live web game #124, #128, #209, #245, #251, #275; an online store #33, #71, #72,
#114, #256). Use `\p{L}\p{N}` with the `u` flag, compare whole list entries and not substrings,
and keep a must-match and a must-not-match list of real strings for every pattern.

*Docs check, 26 Dec 2026.* For languages written without spaces (Chinese, Japanese, Thai) no
boundary pattern finds a word. Split with `Intl.Segmenter(locale, { granularity: 'word' })` and
compare whole segments.
(developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/Intl/Segmenter)

**12. Store a language-neutral value and translate only on display.** Choice chips were stored
in the screen's language, so a Vietnamese player's choice reached the model in Vietnamese. A
script passed a raw "fr-FR" to an exact-id lookup, so French, Spanish and Arabic readers got an
apology in English (a live web game #420, #440; an online store #23, #26, #100, #137). Save enum keys, and
resolve locales through one shared function. The same holds for counting: a metric that found
an outcome by matching its message text would have shown a perfect score forever once the
message was reworded (a live mobile app #64, #90). Count by a stored code, or match the old and the new
wording.

**13. Before changing the language a model writes in, list every piece of code that reads that
text.** Asking a writer to use the story's language also switched status lines that a death
check reads. That check understands 8 languages, so dead characters could have walked again in
four others. It was caught in testing (a live web game #455). Widen the reader first, or keep the
field in a language it parses.

Seen again in a third product (a live mobile app): rule 2 in #203, #215; rule 3 in #143, #159, #160;
rule 4 in #121, #151; rule 5 in #142, #144; rule 9 in #29, #51, #143; rule 10 in #142, #163,
#213; rule 11 in #117.

## What worked, and was reused

- A translation pipeline with a spend ceiling, one measured language first, a cheap-model
  bake-off and a second read (a live web game #357, #359, #406, #407; an online store #95, #100, #101, #115,
  #147, #207, #225, #253).
- A page-by-page snapshot of the English site against a stored fixture, so a translation or
  refactor PR proves English unchanged (an online store #93, #94, #95, #97, #98, #99, #100, #101,
  #102, #108, #227).
- Building the whole translated site switched off, then going live with a one-line change
  (an online store #93, #94, #95, #96).
- Text stored as sentences with placeholders, so a data refresh needs no translator and costs
  nothing (an online store #102, #121).
