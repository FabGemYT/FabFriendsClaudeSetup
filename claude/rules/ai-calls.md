---
description: Calling AI models from product code (OpenRouter and others). Answer budgets and empty answers, JSON parsing, choosing, pinning and switching a model or host, deadlines, the cost books, prompts that hold, what a model copies from its own history, state a model writes, a host's content filter, stalled streams, saving why an answer failed, quoting sources, retrieval, caches and classifiers. Mined from the PR history in December 2026; each rule cost real players, money or days. Loads when model-calling code or prompts are touched; read it before planning any AI feature.
paths:
  - "**/*openrouter*"
  - "**/*llm*"
  - "**/ai/**"
  - "**/llm/**"
  - "**/prompts/**"
  - "**/*prompt*"
  - "**/*narrat*"
  - "**/*embedding*"
  - "**/*retriev*"
  - "**/*moderat*"
---

# Calling AI models from product code (mined from the PR history, December 2026)

Most of these failures were silent. The call "worked", the answer was empty, cut short or the
wrong shape, and the code read that as "nothing to do". PR numbers are a live web game's unless another
project is named.

## The answer budget

**1. Reasoning spends the same budget as the answer.** On a reasoning model a tight `max_tokens`
returns an empty message with finish_reason "length". Memory extraction parsed on 4 of 12 turns,
so half of all live turns wrote no memory, and a content filter capped at 4 tokens returned
empty and would have passed everything (#103, #115, #138, #184). Send
`reasoning: { enabled: false }` on every call that only reads or records (extract, classify,
judge, summarise), and throw on empty content instead of falling back to a default. It came back
in five more PRs (#369, #379, #417, #421, #423), so check it on every new call.

*Docs check, 26 Dec 2026.* Not every model can have reasoning switched off. OpenRouter's model list
marks those with `reasoning.mandatory: true`, and such a model rejects the off switch. Check that
flag first; for those models send the lowest effort it lists and a `max_tokens` with room above it.
(openrouter.ai/docs/guides/best-practices/reasoning-tokens)

**2. A cut-off answer is a failed call.** 12.3% of memory extractions and 13.2% of research
calls were cut mid-JSON, and the retry asked for less room than the call it rescued (#50, #97,
#162, #170, #202, #232). Treat finish_reason "length" as a failure whatever the content, log it,
and retry only with a larger budget. Size caps from the longest real answer: output is billed on
what is written, not on the cap.

*Docs check, 26 Dec 2026.* Billing follows what is written, but OpenRouter holds the estimated cost
of the whole cap against the balance while a call runs. An oversized `max_tokens` can therefore be
refused with a 402 when credit is low, even though the answer would have been short.
(openrouter.ai/docs/api_reference/limits)

**3. One tolerant JSON parser, and check the shape against the code that applies it.**
`response_format` is not honoured by every provider behind OpenRouter: answers came wrapped in
markdown fences and the route returned 502 (#52, #56). An extractor sent objects where the
applier needed arrays, and 27 of 33 skill writes were dropped without a word (#120, #125, #126,
#282). Strip fences and slice to the outer braces in one shared helper, validate each tool call
against the applier's schema, and log a count of rejected calls. Strict JSON mode is its own
trap for long prose: a plain quote mark made the model wrap up, so about 1 in 70 answers
stopped mid-sentence with no error, and a test cut 2 of 60 quote-heavy answers with strict mode
and 0 of 30 without (a live mobile app #74, #140). Leave strict mode off for long text inside JSON and
let the tolerant parser salvage a cut reply.

*Docs check, 26 Dec 2026.* OpenRouter has two switches for the first half of this.
`provider.require_parameters: true` keeps a call away from providers that would ignore a parameter
such as `response_format`, and the Response Healing plugin repairs broken JSON on its side. Keep our
own check of the shape. (openrouter.ai/docs/guides/routing/provider-selection,
openrouter.ai/docs/guides/features/plugins/response-healing)

**4. A refusal or "unknown" answer is checked before any default is filled in.** The world
builder returned `{"refused": true}` as instructed, nothing read the flag, and default-filling
turned 705 refusals into empty finished worlds for 637 players. A refusal detector missed curly
apostrophes and a refusal written in Chinese (#203, #208, #281). Test the sentinel and the shape
right after parsing, before defaults, and gate caching on a quality score, not on the model's own
`known` flag.

## Choosing, routing and switching a model

**5. Replay the real production call before switching a model.** A move chosen on a benchmark
made a third of turns time out at 60 seconds; a bare model slug ran a year-old checkpoint; a
pinned version sent 81 of 85 generations through the fallback. A ten-model replay of the real
call settled it in one run (#51, #56, #74, #92, #97, #208, #213). Lift the prompt,
temperature, `max_tokens` and deadline from the live code, use real inputs, measure speed, valid
output and content, and after deploy confirm the served model id in the usage log.

**6. Replay on every host in the fallback list, and check the language of the answer.** A
15-call replay all landed on one host, so a change that broke the backup host passed, and
traffic moved to that host the same afternoon. Later a host chosen for speed answered
non-English stories in English (#413, #415, #430, #448). Pin each host in turn with no
fallback, count an unreachable host as untested and not as clean, and include non-English
inputs. Hosts of one model also differ in their thinking default: a backup host ignored a low
effort setting, thought for 97 to 106 seconds and usually returned nothing, and when the first
host was rate-limited the median answer went from 28 to 71 seconds (a live mobile app #97, #105, #109,
#114). Send the thinking setting on every request, helper calls included.

*Docs check, 26 Dec 2026.* OpenRouter's model list gives each model's `reasoning` block: whether
thinking is on by default, the efforts it accepts, and whether it can be switched off. Read it and
send a value that model accepts. Defaults change between model generations.
(openrouter.ai/docs/guides/best-practices/reasoning-tokens)

**7. Judge a switch on long sessions and on signs of people fighting the output.** A model
check-up replayed single replies and passed. After the switch the undo rate went from 4.7% to
8.4% and unasked events from 44% to 72%, and nothing noticed for two weeks, because every
health row watched for breakage. Old "MUST" lines the previous model had ignored were now
obeyed (#511, #520, #525, #558, #562, #563, #564, #566). Before a switch, run long sessions old
against new. Keep
health rows for the rates that show people correcting the product, with ranges from a known
good period, and re-read every strong instruction the old model was ignoring.

**8. Pin the provider, retry unpinned, and make the fallback a different model.** OpenRouter
picks a provider per request unless one is hard-pinned, and providers differ in price, caching
and output. Production ran with no prompt caching because routing ignored the requested order;
an unpinned fallback hit a 322-second provider; a fallback to the same model retried a refusal
into another refusal; a slow call was neither an error nor empty, so the fallback never ran
(#93, #97, #103, #157, #208, #257). Hard-pin each call to a tested provider, retry unpinned on a
request error, and abort the first attempt on a wall clock that leaves the fallback time to run.
Seen again (a live mobile app #97, #105, #109): there the first attempt is pinned with
`allow_fallbacks: false` and the retry goes to a second host that was measured, with the failing
host excluded, because an unpinned retry can land on a host with other defaults.

*Docs check, 26 Dec 2026.* OpenRouter's `models` list moves to the next model by itself when a
provider is down, rate-limited or refuses on moderation. It does not cover a slow call, so the wall
clock stays in our code. Its sticky routing, which keeps a prompt cache warm by returning to the
same provider, is switched off whenever a provider order is set: one pinned provider keeps the cache
by itself, a list of several does not promise it.
(openrouter.ai/docs/guides/routing/model-fallbacks,
openrouter.ai/docs/guides/best-practices/prompt-caching)

**9. Size every deadline from the measured latency of the call it waits for.** A writer was
given "3 seconds after the story ends"; a faster model shortened the story and 49% of its
results arrived too late to be used. A wait cut to 4.5 seconds on a broken test lost up to 48%
of decided results (#360, #453, #513, #568). Set waits from production percentiles and re-check
them after any model or host change.

**10. Turn off the SDK's own retries where you have a fallback, and send the first bytes
early.** Phones showed "Connection dropped" on turns the server had completed. The server sent
nothing until its slow work was done, and the client library silently retried 429s twice,
sleeping up to 60 seconds each, before the app's own fallback ran (#331, #337). Set the
client's retries to 0 on latency-critical calls, open the stream with a heartbeat at once, and
do slow work inside it.

**11. A host's content filter is a provider failure.** One host's filter cut answers that quoted
scripture or touched an intimate question. The app threw the text away, retried on the same host
and showed a canned line about 35 times a day; another host's filter later cut 972 answers in
five days (a live mobile app #94, #97, #103, #156). OpenRouter's own failover does not help, because it
stops once part of an answer has been sent. Treat a mid-stream error and
`finish_reason: "error"` as a provider failure, never show the partial text, tell the client to
reset, and retry yourself with that host excluded.

**12. The SDK's timeout ends when the headers arrive.** 64 questions in 7 days hung until Vercel
killed them at 300 seconds, and page translations hung to their 60-second kill 65 times. The
`openai` client clears its timer when the response headers come back, and OpenRouter sends a
stream's headers at once (a live mobile app #24, #109). Pass an `AbortSignal` on every call. On a
stream, stop on no bytes for a few seconds, on no answer text by a set time, and on the total
budget, and test against a local server that stalls.

*Docs check, 26 Dec 2026.* The Vercel AI SDK now has these timers built in: `timeout: { totalMs,
stepMs, firstChunkMs, chunkMs }`, where the first-chunk timer waits for real content and ignores
headers and empty chunks. New code on that SDK should use it instead of hand-built timers. The
`openai` client still needs the `AbortSignal`. (github.com/vercel/ai,
content/docs/03-ai-sdk-core/25-settings.mdx)

**13. Save why every answer failed, and alert on the failure rate and on the backup's share.** 854
answers failed in nine hours and nobody knew for a week. The cause was lost, because Vercel
keeps detailed logs for about a day and the database saved no reason. Later a host stopped
serving the model and the backup wrote every answer for five days, 6.5% of them cut, stalled or
broken, while the alert counted only outright failures (a live mobile app #124, #156). Write each
failed attempt's route, host, cause and timing to your own table, alert on the hourly failure
rate and on the backup carrying the load two hours in a row, and keep reminding until it ends.

**14. A helper call that fails open is counted where someone will see it.** Relevance judges
were skipped on slow requests, a search probe failed open on cut-off JSON, and when one
provider refused calls for hours, 39 of 147 answers (27%) went out without their search
expansion and nothing showed it (a live mobile app #55, #82, #119). Give every helper call a second
model or host, log each skip with its reason, and alert on its daily rate like any error.

**15. An input a model cannot read is dropped without an error.** One model family has no vision
and dropped pasted screenshots without a word, and a self-hosted server dropped PDFs, so the
model guessed (the harness #45, #98). Before routing real work, send each model and host one
test image and one PDF, and check that the answer quotes them.

*Docs check, 26 Dec 2026.* Through OpenRouter, a PDF sent to a model that cannot read files is
parsed by OpenRouter and passed on as text, and a scanned one may go through a paid OCR engine (the
`file-parser` plugin chooses which). The silent drop is what happens on a self-hosted server or a
direct provider call, so the test stays. (openrouter.ai/docs/guides/overview/multimodal/pdfs)

## Cost

**16. The provider's number is the books.** Hand-kept price tables under-reported cost by 28%,
then over-reported by 23 times after a model switch. Two call types never logged at all. A
backfill spent about $70 overnight and logged nothing. The balance once fell to $0.65 with
nothing watching it (#13, #60, #92, #125, #253, #255, #260). Read `usage.cost` from every
response (it is there on streams and embeddings too), write a usage row from every call site
including scripts and retries, compare the daily total with the provider's own total, and alert
when the credit left covers fewer than 7 days of real spend.

**17. A script counts its own spend from its own calls.** Two backtests read the shared key's
total as their spend, and it moved $0.049 in 2 minutes from production traffic alone. Calls
routed through an own provider key reported $0, so about $0.14 escaped a spend stop (#431,
#433, #510, #571). Sum `usage.cost` per call inside the script, and price own-key calls from
tokens.

*Docs check, 26 Dec 2026.* The usage block names an own-key call (`is_byok`) and has
`cost_details.upstream_inference_cost`, documented as what the provider charged. Check it on one
real own-key call before trusting it over a price worked out from tokens.
(openrouter.ai/docs/cookbook/administration/usage-accounting)

**18. Watch the price and the listing of every host in the fallback chain.** A host's 85%
discount ended the night the product moved to it, which made a reply cost 6 times as much.
Another host doubled its price and then left OpenRouter (#342, #430, #512, #514, #570). Read
the endpoint list for every model and host in use each night, alert at 1.5 times the filed
price or on a missing endpoint, and order backups by real cost. The price list is not the bill:
the cheapest host on the table cost 45% more and ran 2.6 times slower because it ignored the
prompt cache, a provider name that did not exist was accepted without a word and routed
anywhere, and a listed backup had stopped answering, so the order was a list of one (a live mobile app
#78, #90). Choose a host on `usage.cost` and speed from real calls, and keep a test that calls
every configured provider name and fails when a made-up name still answers.

*Docs check, 26 Dec 2026.* Two request settings do part of this. `provider.only` limits a call to
the hosts named, so a wrong name fails and does not route anywhere. `provider.max_price` refuses any
host priced above the figure given, so a price rise fails a call and does not bill it.
(openrouter.ai/docs/guides/routing/provider-selection)

**19. Lay prompts out for caching, and measure each section before cutting.** Per-turn blocks sat
near the top of the prompt, so 14.3% of input was cached. A list moved into the user message
broke caching and took a pass from 3 seconds to 12. One line assumed to cost 40 tokens cost
1,487 (#93, #103, #127, #160, #189, #216). Keep everything byte-identical first and the
per-request parts last, cap lists in what is rendered, and measure each section's share of
tokens before optimising. Caching also needs traffic inside the provider's window, about five
minutes.

*Docs check, 26 Dec 2026.* Five minutes is the default cache life on Anthropic models, and `"ttl":
"1h"` on the cache marker extends it to an hour. OpenRouter's sticky routing lasts 60 minutes
without traffic. Claude models cache nothing without a `cache_control` marker: one at the top level
of the request lets OpenRouter place and move it, and explicit markers are limited to four.
(openrouter.ai/docs/guides/best-practices/prompt-caching)

**20. Do not pay for output nobody reads.** Every answer carried about 1,000 characters the app
always replaced with its own checked text; leaving those fields empty cut output tokens by 25%
and answered 2.5 seconds sooner (a live mobile app #216). A Stop button that only hid the text let the
model write, and bill, to the end (a live mobile app #125). For each output field, find the code that
reads it, and make Stop abort the provider call.

*Docs check, 26 Dec 2026.* Aborting stops the provider's work and the billing only on a streamed
call, and only at providers that support it. OpenRouter lists which do. A call that is not streamed
is billed to the end. (openrouter.ai/docs/api_reference/streaming)

**21. A spend cap never shuts the product for everyone.** A $250 monthly cap closed the whole site
to every user and was removed (a live mobile app #13, #99). In a live product, cap each user and each
session and alert on the total. A script or a batch job is different: it still carries its own
ceiling.

## Prompts

**22. Test a prompt change with real history in front of it.** With no history a feature fired
8 times in 8, with 20 real turns 0 in 8, and with one system line placed after the history 7 in
8 (#34, #100, #112, #236). Evaluate on real saves with tool calls included, and put a rule that
must hold every turn in a short system message just before the user's message.

**23. Nothing goes after the user's message.** A one-line reminder sent after the player's move
made the backup host recite its instructions for four hours: 96 broken turns, a rollback, an
apology email and refunds (#413, #414, #415). Build the message list in one tested function
that always ends on the user's message.

**24. Facts change what a model writes. Style rules and offers mostly do not.** About ninety
A/B runs showed style rules moving nothing, while one fact was used in 8 of 10 turns. A "use
sparingly" rule had been ignored since May, and an offer was taken 0 of 32 times (#288, #326,
#438, #439). State what must hold as a fact, enforce style in code (a trim or a checked second
pass), and ship a new prompt line only after a replay on real inputs shows it works.

**25. The model copies examples and templates.** A reader returned two of its own prompt
examples as the user's rules. A template said "third-person", and 10,670 custom worlds came out
in third person while players asked for "you" (#288, #477, #485, #537). Use neutral
placeholders or no examples, check outputs in code against the source, and after changing a
template count how many outputs still echo it. Naming example languages in a transcription
prompt made the model translate into the first one named (a live mobile app #60, #119).

**26. Change the context, because one line cannot outweigh a block of contrary text.** "You are
not the hero" still gave players the hero's family in 11 of 16 openings; rewriting the block
that said otherwise fixed it (2 of 16). English notes pulled non-English stories into English
(#440, #450, #455). When a rule fails, find the contrary context and change that.

**27. Enforce in code what must never happen.** Three PRs told a bookkeeping pass more firmly not
to charge the same wound twice. All three failed, and five players died of damage the story
never wrote (#111, #120, #128, #190). Give every state change a reason field, dedupe, cap or
floor in code, and treat the prompt line as a hint. The same goes for a detail that must be
exactly right: a person in crisis was given another country's helpline, because the model
chose it (a live mobile app #95, #165, #195). Pick phone numbers, laws and prices in code from a
checked list.

**28. Never quote the unwanted pattern back to the model.** Quoting a repeated scene made the
repetition worse; a ban list, a history scrub and a repetition penalty each raised the stock
phrases per turn. A second pass that rewrote only flagged sentences cut them by 84% (#184, #212,
#215, #216). Keep banned phrases out of the generation prompt. If needed, run a rewrite pass and
accept it only when dialogue is byte-identical and the length did not drop.

**29. A range in a prompt is read as a target.** "10 to 16 characters, 8 to 12 locations" made
31 of 49 worlds come out with exactly 12 locations, and casts were padded with the director and
the actors (#121, #160, #232). Ask for every one the source supports, never padded and never
cut, and raise `max_tokens` to match.

**30. A new question gets its own small call.** Adding a question to a working prompt pushed
English answers into French 2 runs in 8, and showing a bookkeeper extra rules cut what it
recorded by 15% (#433, #444, #455, #534, #539). Keep a working prompt byte-identical, run the
new question as a separate parallel call, and A/B any change that cannot be avoided.

**31. When a reply may also call a tool, ask for the prose first and the call in addition.**
"Call end_scene with the time that passed" produced replies that were only the tool call (#338,
#369, #379, #520). Word it as "write the scene, then at the end call X", and treat a reply with
no prose as failed.

**32. For a case the prompt must handle, detect it in code and say so beside the question.** A
system-prompt rule alone kept leaking: crude words came back in 32 of 61 answers with the rule
only, and in 13 of 61 with the rule plus a short note placed next to the question when a
detector fired (a live mobile app #95, #98, #165, #176, #177, #206). Write a tested detector, add the
note only when it fires, and measure before and after on real conversations. This sits in
tension with the rule above that nothing goes after the user's message: put the note inside or
before the question, and replay it on every host. Where a person's own words show danger, also
hold the harmful items back from what retrieval hands the model (a live mobile app #95, #98, #101,
#195).

**33. Tell the model what it was not given.** "Never say I don't know" and "at least 4
paragraphs" made the model invent names and ages. A prompt that claimed full memory while the
model saw 8 messages made it invent earlier turns, and a search miss was reported as "we do not
have this" (a live mobile app #63, #112, #162). Label grounding as a search result, say when messages
are hidden, let "the sources are silent" be a complete answer, and remove length minimums.

## What the model reads back

**34. A leak that is saved becomes the pattern.** The last twenty turns go back to the model, so
leaked planning notes repeated 12 turns in a row, and one stray tag ended 91 replies in a row
(#392, #394, #409, #419, #431, #498, #520, #529). Strip leaks before saving and before
streaming, and when a new shape of leak is found, repair every saved row too, keeping the
original on the row.

**35. Filter model machinery by marks no real text contains, not by a list of shapes seen so
far.** The filter was patched for one format after another, then a new model printed a fifth
and a sixth; about 250 turns in 15 days reached players with commands or labels the list did
not know (#419, #447, #520, #529). Key the guard on structural marks, hold the stream until it
is clean, and re-scan saved text after every model change.

**36. Hand the model the facts it needs from a long history.** Given only the last 1,200
characters, 17.5% of generated cards named people who never existed; given the cast and
retrieved scenes, invented names fell from 4 of 19 to 0 of 19. "Continue as your child"
invented a child in 48 of 52 runs (#290, #400, #458, #474). Pass the specific material the
task needs, plus "never invent", and measure invented names against the known roster.

**37. A model's verdict that would change data must quote its evidence, and code must find the
quote.** In tests the model sometimes quoted text that did not exist, and the code safely
ignored it (#288, #307, #414, #422, #441). Require a verbatim quote, confirm it is in the
input, keep the data when it is not, and test on real false positives: a real quote can still
be off the point.

**38. A rewrite of model output is replayed over real answers, and run twice.** A quote-boundary
pattern swallowed sentences in 14.5% of live answers, a scrub left half sentences, and a fix
changed 5 more answers on a second pass (a live mobile app #47, #77, #87, #96, #225). Remove only
structures whose removal always leaves a sentence, run the rewrite over all real answers and
read every change, keep must-not-change cases, and repeat it until a pass changes nothing.

## State a model writes

**39. Bookkeeping is its own cheap pass, and it never decides something irreversible.** One call
asked to write the story and keep the books dropped the books: 11% of 2,235 turns recorded any
change. A second pass fixed that, then re-scored retold events and drained one player to death
over nine turns (#35, #67, #102, #111, #128, #171, #190). Run extraction as a separate pass that
emits the engine's exact tool shape and reuses its clamps, show it its last few turns of
writes, forbid it from killing, and derive critical transitions from data, not from an optional
tool call.

**40. Do not rank or gate on a score the model gives itself.** 74.5% of stored facts were
scored 8 or higher, so the reserved slots became a lottery (#114, #167, #251). Reserve slots by
recency and by similarity to the current turn; a model score is a tiebreak at most.

**41. Never join on equality between two pieces of model-written text.** A cast list filtered on
an exact location match was empty in 61% of scenes; one antagonist was filed 32 times under the
same name; texture names matched 0 of 5,284 worlds (#114, #168, #179, #186, #242). Rank by
mention, or show the model a short numbered list and accept "number 12".

## Sources and retrieval

**42. Text quoted from a source is printed from your own copy, by id.** A verifier showed the
model's own wording under a grey "unverified" badge, and after a reader caught one misquoted
verse, a week of answers held 77 more (a live mobile app #9, #11, #62, #70, #91, #223). Let the model
point at a passage by id, render the text from your own table in plain code, replace any quoted
stretch with the stored text, and show nothing when the id is unknown. Keep that reference data
in your own database: verse cards on 59% of answers once hung on a live call to an outside
site, and an outage would have emptied them without a word (a live mobile app #91, #168).

**43. Test retrieval in every language people ask in.** The embedding model in use scored zero of
sixty in each of four languages people wrote in, and questions typed in Roman letters matched no
keyword rows (a live mobile app #63, #84, #92). Build a small gold set per language from the source,
compare embedding models on it, and search a one-language corpus in its own language.

**44. Each search arm keeps seats through fusion.** The one passage with the asked wording sat at
position 32. The reranker scored it highest of anything it saw, but fusion had cut it first,
and the app said the wording was not found (a live mobile app #84). Reserve a few seats per arm, keep a
keyword arm on the person's raw words, and test exact-wording lookups as well as topical ones.

## Caches, classifiers and published content

**45. Key a shared cache on the canonical thing, not on what the user typed, and guard the
read too.** A misspelled name went into the shared cache; "the book" was researched as a 2021
novel and served to seventeen more worlds; "not found" was never cached and was paid for again
and again (#75, #76, #159, #202, #284). Extract a canonical title first, normalise keys to
Unicode letters and digits, store "not found" with an expiry, and run the same sanity check on
reads as on writes.

**46. Measure a classifier on real rows before it may change what a user gets.** A moderation
model blocked 15 of 17 real cases wrongly. A word-list language detector wrote English players'
stories in German even after they typed "SPEAK ENGLISH". A substring rule marked 382 living
characters dead (#86, #105, #138, #187, #240, #251). Replay it over real production rows and
state its false-positive rate, decide the clear cases by rule, require repeated agreement from a
model judge, and let the user's own words win. Measure what a detector misses as well as what
it wrongly catches: of 197 real messages on one topic, the note written for them reached 17,
and a reference reader missed 516 of 634 named verses (a live mobile app #64, #195, #206, #225).

**47. Read AI-researched content against a primary source before it is published.** Across 11
batches and 167 new worlds, every batch's research had errors: 30 of 74 names invented in one
world and 32 of 39 in another (#483, #484, #485, #486, #487, #488, #489, #490, #491, #492,
#493). Check every name, date and rule against a primary
source, record what was caught, and rebuild by hand where invention runs high. Summaries of a
primary source need the same care: roughly 1 in 60 lines that passed two model checks still
carried a real error (a live mobile app #103, #148, #149, #171, #209). Keep the exact source words with
each line, drop a line whose quoted words are not in the passage, hand-read every flagged line
and a random sample, show only lines marked ok, and when a new content rule arrives, sweep what
is already live (a live mobile app #177).

Seen again in the smaller repos: rule 2 in a live mobile app #22, #25; rule 21 in a live mobile app
#4, #9, #27; rule 47 in the content suite #2, #44, #55, #59, #60, #85, #86.

## What worked, and was reused

- A bake-off that lifts prompt, caps and deadline from the live code and uses real inputs
  (#97, #202, #203, #208, #213).
- A replay harness that pins every host and counts an unreachable one as untested (#415, #430,
  #432, #448, #537).
- Long sessions, old against new, before a story, model or host change (#566, #569, #570).
- A health sweep of named numbers with expected ranges, read an hour and a day after each
  deploy (#343, #413, #425, #515, #564).
- Shipping a behaviour change in shadow mode, recording its decisions, and switching it on
  later (#327, #328).
- Cheap research first, escalating to the expensive model only on an empty or low-score answer:
  83% cheaper with better coverage (#203).
- Backtests that replay real turns as of a past turn, with a control arm (#167, #169, #177,
  #184, #282).
- Rule-first moderation built from a labelled set of real decisions, with a model only for the
  remainder (#138, #209).
- The engine decides in code and the model only writes it up (#294, #341, #405, #422, #525).
- Paid test runs that sum `usage.cost`, stop at a ceiling, can resume, and report spend against
  the approved amount (a live mobile app #95, #147, #162, #176).
- One check-up runner that sends every candidate model and host through the full pipeline
  (a live mobile app #114, #121, #156).
- Free end-to-end tests with an invalid key or a local fake model (a live mobile app #124, #125, #159).
