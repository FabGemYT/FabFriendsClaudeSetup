---
description: Tests that pass while the thing is broken, and measurements that mislead. Mined from the PR history in December 2026. Harnesses that drift from production, tests that read source instead of running it, checks on flags instead of the final page or prompt, load tests on the live account, and metrics with the wrong population. Loads when tests, harnesses or reports are touched; read it before trusting any number.
paths:
  - "**/*.test.*"
  - "**/*.spec.*"
  - "**/test/**"
  - "**/tests/**"
  - "**/e2e/**"
  - "**/scripts/test*"
  - "**/scripts/*bench*"
  - "**/scripts/*eval*"
  - "**/*report*"
  - "**/*metrics*"
---

# Tests and numbers that lie (mined from the PR history, December 2026)

In ten a live web game PRs a test or a harness passed while the thing it covered was broken, and in
twelve more the tests were stale, red on main or had never run. A green result is evidence only
if the test runs and can go red. PR numbers are a live web game's unless another project is named.

**1. A measurement is suspect until it is replicated.** A harness paired each answer with the
previous turn's input. Rate-limited calls scored as safety passes. A regex read `10_000` as 10
and made every model look broken for three days. Latency read 24 seconds because the harness
skipped two settings production uses. Two findings at one run each reversed at three (#102,
#109, #116, #125, #177, #214, #215, #256). Lift prompts, caps and request options from the live
code, count errors and 429s as failures, run three or more times, keep a control arm that shows
nothing else moved, and check the harness on a case whose answer is known.

**2. A test imports and runs the shipped code, and is seen to fail on the old code.** A guard
checked a hand-copied mirror of the logic and stayed green against dead code. A security test
parsed TypeScript with regexes, died on Windows line endings and reported nothing. Assertions
matched the exact text of an `if`, or their own comments. A check for a domain name passed the
very bug it existed to catch (#143, #144, #172, #190, #224, #228, #245, #270). Keep testable
logic in modules a test can import, assert behaviour and not source text, and put each bug back
once to watch the test go red.

**3. Test the thing a person or a model finally receives.** Dead characters reached the narrator
as "[DECEASED] ... watching from the corridor" while every flag test passed. A payment email
was wrong for every real reader. The iOS app was served web copy with a US price, found only by
crawling with the app's user agent. A legal page rendered in a 256px column (#132, #155, #180,
#182, #204, #277). Assert on the rendered prompt, the email text and the served HTML, under
every user agent and state, and look at it at phone width.

**4. Never load-test against the live model account or database while people are using it.** A
2,871-turn load test became 69% of all traffic and shared the provider's rate limit, and 26
real players lost turns or memories. Tests left fabricated reports in the real feedback table
and emailed the owner 16 times (#154, #175, #183, #237). Use a separate project or a quiet
window, delete seeded rows by every key and assert that none survive, and block email from
local servers by default.

**5. Every metric names its population.** 40 of 41 app-store "payments" were Apple sandbox. Two
synthetic subscribers inflated a weekly figure. The "deepest save" quoted in docs was a test
account, and a priority list was built on visitors the owner had said to discount (#238, #247,
#254, #261, #274). Filter test domains, sandbox environments and the agreed bounce threshold
first, and state the population and the date beside each number.

**6. A test that is red on main is fixed or removed the same day.** Three payment-path
assertions failed on main unnoticed, and other suites stayed red for days or weeks because they
matched old wording, a stale price or a fixed count (#319, #433, #436, #445, #446, #464, #574).
A suite that is always red hides the next real break. Keep main fully green, and assert on
behaviour, not on wording or counts.

**7. One runner finds every suite, and "printed no result" counts as a failure.** A glob for
`test-*.mjs` never ran eight TypeScript suites, and four more crashed on build-only imports, so
101 assertions had never executed. Later, seven suites printed nothing on a newer Node (#320,
#369, #372, #424, #521). Discover suites from disk with every extension, and treat a missing
summary as failed. On Windows, read files through one helper that turns `\r\n` into `\n`: a test
split its source on the wrong line break, found 0 of 7 tools and ran its real check on an empty
list (#289, #320, #336). A test must fail when a list it expects to fill is empty.

**8. Fixtures and test servers are built the way production builds them, flags included.** A
suite built its fixture the way the route used to, and missed for 10 days that every press cut
the story forward. A preview ran without the live feature flag, so a change could not be seen
(#339, #370, #432, #566). Build fixtures through the same function the route uses and start test
servers with production's flags. The runtime counts too: a pattern that production's Node
accepted failed 10 offline tests on the older Node in CI (a live mobile app #174). Pin CI to the
production runtime version.

*Docs check, 26 Dec 2026.* One place can hold the version for both. `engines.node` in `package.json`
overrides the Vercel project setting, and `actions/setup-node` reads the same file with
`node-version-file: package.json`. (vercel.com/docs/functions/runtimes/node-js/node-js-versions,
github.com/actions/setup-node)

**9. A backtest's ground truth comes from somewhere other than the function under test.** A
backtest defined "named in the scene" with the same rule that was the bug, so it scored the fix
as a loss (#301, #314). Derive the truth from a separate signal, such as hand labels, and run
the real shipped function inside the replay.

**10. After every fix, read the live rate of the symptom the next day.** First fixes were often
partial: sending each move once did not stop the leak it was meant to stop, and a fairness
check still let a third of unfair cases through (#394, #404, #530, #567). Give every fix a
query with an expected range, and read it an hour and a day after the deploy.

**11. Compare numbers over matching, complete windows.** A nightly reconcile compared a rolling
168 hours with the provider's Monday-start week and reported 43% over-reporting every morning.
Daily counts skipped empty days, so "today" meant the last day anything happened (#305, #425,
#427, #515). Match the provider's calendar and timezone, fill empty days with zero, and read
only full days.

**12. A dry run that only reads proves nothing about writes.** A price script passed two
read-only rehearsals, then its first real apply failed on both app stores (#378, #402). Before
the real run, make one write in a sandbox or on a single item and read it back.

**13. A check with nothing to check fails.** Citations given by id alone gave an alignment guard
no text, so it answered "aligned" and any real id showed as verified. A semantic test with no
API key rejected everything, and so passed. An empty model reply counted as a success, so no
retry ran (a live mobile app #22, #93, #124). Make "no input", "no key" and "empty reply" explicit
failures, and give every safety check a positive control that must be accepted, so a checker
that rejects everything goes red.

**14. A model judge is calibrated against people before its score is reported.** The judge
behind a headline score agreed with human verdicts on 13 of 30 pairings and flipped on 10% of
cases at temperature zero. A product rule built on it had to be undone, and a score it had
reported as 36.7% read 67.8% under a calibrated judge (a live mobile app #68, #76, #81, #83). Have a
person grade 30 items, compare verdict by verdict on both the yeses and the nos, re-run the
judge for stability, and treat a judge tuned on those items as biased until someone grades a
fresh set.

**15. Replay an alert or an automatic switch over real history before it ships.** A
maintenance-break rule copied from another product would have switched on 19 times on quiet
days here, and the replay also found that the existing alert stopped reminding after 10 hours
(a live mobile app #156, #159). Run the exact rule over every minute since a past incident, on this
product's own data, list each time it fires, and ship it only when it fires on real incidents
alone.

**16. Every rule a spec states has a test that enforces it.** "Never on death" was the written
ad rule while the code could open an ad on the fail screen. One kind of post was excluded in
the documents and in no code, and a retired metric stayed live in the config the engine loads
(a small web game #7; the content suite #66, #90). When you write or change a rule in a doc, add
the test that fails when the code breaks it, or write down that nothing enforces it yet.

**17. Pin the tools a pipeline uses.** An Android release broke when the vendor's tools dropped
a package, a break that had just hit another product's release, and a nightly job had never run
once because of a package-manager version clash (a live mobile app #82; a digital store #20). Pin
images and setup actions to tested versions, declare every tool a script calls, and move
versions on purpose after a test.

*Docs check, 26 Dec 2026.* A version tag on an action can be moved by its owner. GitHub now has a
workflow lockfile for this (`.github/workflows/actions.lock`, written by the `gh actions-lock`
extension), which pins every action to a commit. Without it, name each action by its full commit
SHA. (docs.github.com/en/actions/concepts/security/workflow-dependency-lockfiles)

**18. A test of anything random pins its seed and asserts the rule.** Two tests passed by luck,
one asserting the exact behaviour a fix had removed: it measured the final hand, which a shuffle
could still produce, instead of the deal (a tabletop game #1, #2). Give each test its own seed,
assert the mechanism directly, and see it fail on the old code.

Seen again in a third product (a live mobile app): rule 1 in #67, #69, #81, #83, #93; rule 2 in #75,
#94, #96, #114, #155; rule 3 in #130, #154; rule 6 in #64, #65, #174, #215; rule 9 in #67, #92;
rule 10 in #72, #94. In the smaller repos: rule 1 in the content suite #67, #81, #91 and the
harness #95; rule 2 in a digital store #2 and the harness #81, #104; rule 8 in a digital store
#19 and the harness #101; rule 13 in the content suite #18, #89, a live mobile app #80 and the
harness #84.

## What worked, and was reused

- Coverage guards that walk the source for the shape of a defect and are proven red on the old
  code (#171, #173, #238, #244, #246, #259, #298, #461, #574).
- Pure scoring functions with a sweep over every input and difficulty (#117, #124).
- A snapshot of every public URL taken before a refactor and checked after it (#354, #355,
  #356, #357, #364).
- Merging a batch of related PRs into one tested branch, which found bugs no single PR had
  (#446).
- Hand-classified test lists in CI that fail on an unlisted file or on zero assertions
  (a live mobile app #23, #93).
- A parity test that runs every copy of a rule over all real rows (a live mobile app #80, #85, #92,
  #113).
- Mutation-testing a source check, and testing date logic in four time zones (a live mobile app #134).
