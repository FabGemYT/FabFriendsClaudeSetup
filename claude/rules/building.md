---
description: The build mistakes that repeated most across every project's PR history, mined in December 2026. A second copy of a rule, a field wired at one end only, a failure read as "nothing to do", a button with no route behind it, copy and numbers that promise what is not real, docs trusted over the running system. Loads with application code; read it before planning any feature.
paths:
  - "**/*.ts"
  - "**/*.tsx"
  - "**/*.js"
  - "**/*.jsx"
  - "**/*.mjs"
---

# Building: the mistakes that kept coming back (mined from the PR history, December 2026)

None of these is about a library. They are the root causes that showed up most often, in two
or three products each, and the first three kept happening after they were known. Before a
change ships, name its twins and its readers out loud. Each PR number names its project.

## The three that never stopped

**1. Keep one copy of every rule, and derive every list and count from the data.** The most
repeated defect anywhere: one surface is fixed and its twin is forgotten, or a copied value
drifts. Cap defaults lived in four places. One security function was hardened and its twin left
open. Only one file read the gift column, so 34 of 37 gifted players were shown the free plan
(a live web game #59, #126, #158, #171, #173, #196, #206, #242, #251, #259, and 13 more: #302, #313,
#314, #332, #346, #376, #474, #482, #497, #499, #525, #530, #543). An escape helper was added
while ten files still did it by hand, and a repricing left hardcoded prices behind (an online store
#11, #34, #42, #43, #48, #53, #64, #65, #71, #72, #76, #87, #91, #160, #178, #187, #258, #261,
#265). A voice path copied the answer pipeline with a thinner prompt and no grounding, so
spoken answers were far worse than typed ones, and the first fix copied more instead of
sending voice through the one pipeline (a live mobile app #24, #48, #49, #60, #75, #80, #94, #114, #137,
#187). Put each rule in one module and import it everywhere, send every way of asking through
the one function, interpolate numbers into prompts
and copy, and add a test that every surface uses the shared helper.

**2. Wire both ends of every field.** A setting never reached the model. 602 descriptions were
stored and never selected. 818 story hooks were written under a category nothing read. 533
paid-for results could never surface (a live web game #98, #114, #122, #123, #172, #188, #232, #279,
#285, and 8 more: #287, #288, #326, #340, #396, #473, #534, #539; an online store #10, #16, #37, #41,
#84, #141, #185, #205, #217). For every new field, trace it in a test from the input to the
final prompt or screen. Scan for writes with no reader and reads with no writer, and spread
database rows instead of copying fields by hand.

**3. A failure must never look like "nothing to do".** Swallowed errors, empty answers,
unchecked inserts and mail that was never sent, each read as a quiet success (a live web game #115,
#126, #129, #141, #170, #197, #231, #244, #245, #255, #260, #281; an online store #16, #22, #34, #35,
#45, #124, #263, #265). One scheduled email sent nothing for six weeks: its first candidate
threw, the error was discarded, and "sent 0" looked exactly like "nobody was due" (an online store
#263, #265, #266). Log and alert on the failure path. Have every scheduled sender say why each
candidate was sent or skipped, and alert when candidates are due and nothing goes out.

## What people see

**4. Every button calls a route that exists, and never shows success from a swallowed error.**
"Delete account" posted to a route that was never built while the Terms promised deletion.
"Request export" showed "Export queued" and posted to nothing, because the 404 went into an
empty `.catch` (a live web game #129, #244). Keep a test that matches every `fetch('/api/...')` to a
route file and fails on a discarded error.

**5. Every promise matches what the product does.** An email promised a discount that did not
exist. Terms promised cancellation and deletion that were not built. Pricing said 7-day refunds
while the policy said 3 (a live web game #61, #66, #80, #85, #129, #132, #155, #199, #228; an online store
#9, #15, #49, #71, #144, #187, #236, #241, #253). Keep a list of every surface that states a
price, a term or a feature (pricing, FAQ, emails, Terms, store notes, partner pages) and search
all of them in the PR that changes the behaviour.

**6. No count, rating or review that is not read from real data.** A made-up player counter
shipped, and fabricated counts later surfaced during a payment provider's risk review (a live web game
#20, #156, #223). Invented or hardcoded ratings, reviews and counts shipped in ten more PRs on
a second product (an online store #7, #10, #11, #17, #20, #43, #55, #64, #107, #201). Wire every
number to a query, or remove the element before merge.

**7. When a call fails or is slow, keep what the person typed and tell them what happened.** A
timeout reset a setup form and wiped five answers. Failed turns still cost a daily turn. 26
people pressed a closed checkout 113 times with no message (a live web game #50, #71, #176, #223, #265,
#272, #273). Preserve input on error, refund what was charged when nothing was produced, send
heartbeats on long streams, reuse one attempt id on retry, and show a closed state with its
reason.

**8. Grey out a control that is unavailable, and make a tap explain why.** When there was
nothing to undo, the Undo button vanished. A player read that as the feature being removed and
ruined a story the owner cared about (a live web game #299, #315). Keep the control in place, dimmed, and
show the rule on tap.

## In the code

**9. The running system wins over the docs.** A project file said to trust the PRD over reality
and stayed wrong on nine points. A stale TODO nearly stripped a site's search names (a live web game
#157, #171, #189, #224, #228, #263). Check a doc against live tables, env and code, never
against an earlier doc, and update it in the PR that changes the behaviour.

**10. In React, read live values from refs inside timers and callbacks.** A stale closure kept
a flag permanently false, scored a mini-game 0 out of 10 every time, and let a timed refetch
overwrite the screen with an old row (a live web game #32, #56, #71, #98, #120). Use refs for values
read in intervals and stream handlers.

*Docs check, 26 Dec 2026.* React 19.2 has a hook for exactly this. Put the code that must read the
latest props or state in `useEffectEvent` and call it from the Effect; it is left out of the
Effect's dependencies on purpose. Refs stay the answer for callbacks started outside an Effect.
(react.dev/reference/react/useEffectEvent)

**11. An automatic retry treats every complete answer as final.** A screen's retry read a JSON
200 answer as a dropped stream and re-sent the same move every few seconds for two minutes,
each send charged; one player lost 125 turns (a live web game #339, #410). List every shape the
endpoint can return and stop retrying on each final one.

**12. A dry-run or no-send rule lives inside the one function every send goes through.** A
first dry run sent ten real payment reminders, because only one of four senders honoured the
flag (an online store #172, #173, #265). Put dry-run, test-order and opt-out checks in the shared
send function, and test that every caller respects them.

**13. A feature switched off on purpose keeps a named flag and its reason.** A control was
removed for a business reason and came back from a leftover no-op stub, which then pinned
visitors to a wrong setting for weeks (an online store #21, #57, #58, #87). Switch off with a named
constant and a comment saying why, and delete the helpers instead of leaving them inert.

**14. After a port, every inherited constant is a decision nobody made.** The chat saw only three
earlier messages because the old app did, the compass code came over unchecked and was wrong,
and a carried-over dialog layer hid every menu opened inside a dialog (a live mobile app #104, #154,
#219). List inherited constants and device or sign-in code in the migration plan, and measure
each against real use before calling the port done.

## Shipping

**15. Before calling work done, check it against the approved design line by line.** A feature
shipped counting one item where the approved design counted all, and a fix approved on 15
October was still unbuilt on 28 October (a live web game #466, #500, #530). Keep the approved spec in
the repo and tick each line against the preview before opening the PR.

**16. When a required check stops running on this machine, move it to CI or the preview the
same day.** A local build broke, so a page-by-page snapshot stayed weeks old while five PRs
shipped without it (an online store #124, #189, #205, #207, #223, #227, #236, #248).

**17. Preview-only work is a draft PR.** A PR titled "PREVIEW (do not merge)" was merged and
put two pages live with a price the PR itself called wrong (an online store #55, #56, #122, #175). A
title does not stop a merge; the draft state does.

**18. Alarm on the age of the oldest unanswered item, not on each arrival.** 31 reports waited
up to 268 hours against a published 24-hour promise, and an unanswered refund request became
the account's first chargeback (a live web game #313, #342, #581). Check the oldest open item in each
queue daily.

**19. A reply to a customer goes out from the product's address.** Four support replies went
out from the owner's personal Gmail (a live web game #365). Send through the mail API from the product
address, threaded on the customer's message.

**20. Never run `npm audit fix --force` unread.** It would have installed a framework version
five majors back (an online store #39). Upgrade the affected package by hand within its major.

**21. After a merge, read which commit production is serving.** One project had never been linked
to GitHub, so every deploy had been run by hand and the live build was 13 hours stale while a
review form pointed at it. Another merge landed on main and its deploy trigger was missed (a
small web game #4; a live mobile app #23). Compare the production deployment's commit with main, and
say "live" only on a match.

**22. Trial-merge open PRs together before asking for merges.** Two PRs that each passed were
merged in the same minute and left main red, and a clean merge put a new chapter second in an
ordered list, because a merge keeps a list's entries, not their order (a live mobile app #203, #205,
#215). When several PRs are open, merge them into a scratch branch, run the checks there, and
keep any order that matters in one named, tested list. `git merge-tree --write-tree` shows
whether two branches merge cleanly without touching either.

Seen again in a third product (a live mobile app): rule 2 in #86, #94, #116; rule
3 in #55, #82, #89, #119, #124, #140, #153, #156; rule
4 in #17; rule 5 in #21, #85, #122, #126, #172, #188; rule
6 in #126, #188; rule 7 in #94, #159; rule 9 in #52, #72; rule 18 in
#158.

Seen again in the smaller repos: rule 1 in the content suite #18, #46, #58, #62, #63, #66, #87;
rule 2 in the content suite #54, #55, #64, #65, #82, #83, #93; rule 5 in a course site #34,
#38, a digital store #6, #15 and a second online store #20; rule 6 in a live mobile app #5, #13 and
a course site #23, #26; rule 9 in the harness #42, #53, #58.
