---
description: Online store lessons mined from the PR history in December 2026. Prices and carts that sell below cost, currencies by country, discount and referral codes, what a charge is called, catalogue data that drives templates, claims that go out of date, and order forms open to abuse. Payment provider mechanics are in rules/payments.md. Loads when cart, checkout, pricing, currency, referral or catalogue code is touched.
paths:
  - "**/cart/**"
  - "**/checkout/**"
  - "**/*pricing*"
  - "**/*price*"
  - "**/*currency*"
  - "**/*coupon*"
  - "**/*referral*"
  - "**/*affiliate*"
  - "**/products/**"
  - "**/*catalog*"
---

# Online stores (mined from the PR history, December 2026)

Each PR number names its project.

**1. Check every price step and every possible cart against delivered cost.** A flat discount
ladder gave away more at five units than combining orders saved, and an order worth less than
its own shipping was possible for four months (an online store #51, #213, #216, #237). Assert in the
pricing harness that no step falls below delivered cost plus a margin, and enforce a minimum
order where shipping exceeds an item's price.

**2. After a price change, search for every place a price is written down.** A repricing did
not look for hardcoded prices, and one page went on quoting an old total far below the new one
(an online store #51, #52, #53). Prices are read from the data everywhere; a test fails on a number
written into a page.

**3. Map country to currency with a maintained library, and test from several countries.** A
visitor in the US was quoted in pounds. A hand list of 46 countries lacked the US, so the API
said null and the browser guessed from the phone's language. The first fix had been checked
from one country only, one already in the list (an online store #57, #87). Keep "location unknown"
apart from "no local currency", round by significant figures, and derive a unit price from the
rounded total.

**4. Never use a real, redeemable value as placeholder text.** A code box's example was a live
approved code, so anyone who typed the example got the discount and booked a commission. Codes
with special meaning were detected by prefix, so an ordinary code starting the same way would
have been read as special (an online store #22, #27, #129, #236). Use a neutral placeholder, and
refuse to create a code that matches a reserved word or prefix.

**5. A referral lives in one place with a real expiry, and only the code applied in this cart
is sent.** A stored code applied itself on every visit. A "30-day window" was a cookie plus a
second copy with no expiry. A code the buyer had cleared still reached the server and booked a
commission. Four months after a rule changed, partner emails and pages still promised the old
one (an online store #16, #58, #236). Search every partner-facing message in the PR that changes
the rule.

**6. A charge is described as the goods that are shipped, in one constant every message
reads.** A description that named only a bundled extra led the payment provider to freeze
settlements, and a message to buyers still quoted the old wording months later (an online store #31,
#36, #71). Generate the description from the order's real line items.

**7. A product's class is a field in the data, and nothing defaults to the common class.** A
classifier defaulted anything off a short list to the most common class and matched by exact
slug, so other product forms were mislabelled on their pages and on 15 documents; a second copy
of the list had drifted (an online store #55, #56, #116, #258, #261). Give every product an explicit
class, let other forms inherit their parent's, make templates branch on it, and fail the check
on an unclassified product.

**8. A claim that can go out of date carries the date it was last checked.** Two pages went on
saying "not approved" after the regulator had approved the product, one of them written three
months after the approval (an online store #56, #147, #247, #253). Read the source of truth when the
page is written and on a schedule, and keep the check date beside the claim.

**9. An open order form is capped and rate-limited before its input reaches an email.** A
scanner placed nine fake orders through a form, one for 999 units, and each emailed the owner.
A crafted field could forge a second total line (an online store #18, #118). Cap every free-text
field, turn line breaks into spaces, rate-limit the route, and alert only on orders inside
sane limits.

**10. When a sales or ad channel is dropped, everything it installed goes in the same change.**
After one ad channel stopped, the site still reported every paid order to it, other tags
stayed, and the privacy policy still listed it. Two payment callbacks stayed live months after
their checkouts closed (an online store #118, #240, #241). Keep a list of every tag, server call,
token and policy line per channel.

**11. After sending anything to an ad platform, read back what it stored.** An upload returned
200 and the platform kept 9.37 of 14.67 seconds of video. A conversion event is answered 200
with "events_received: 1" for an email that was not lowercased, and matches nothing (an online store
#77, #79, #80, #86). Compare what was stored with the local file, normalise conversion
payloads, and test them on real rows.

**12. Funnel events ship before launch.** Three days after a store went live there were no
orders, no started checkouts, and no numbers except search clicks. Another site had page views
only, and a tracker that matched only checkout links would have read zero the day payments
closed (a second online store #27; a course site #26, #38). Send add-to-cart, checkout-opened and
order-placed events through one shared listener before the domain goes public, and update them
whenever a button's target changes.

Seen again in other products: rule 3 in a live mobile app #79; rule 6 in a digital store #3; rule 11
in the content suite #60, #68 and a digital store #12.

## What worked, and was reused

- A pricing harness that asserts rules (ladder depth, size order, floors) and not named
  prices, plus a tested revert script (an online store #51, #52, #202, #217, #259).
- One contact file plus a guard, which made a blocked contact channel a one-line swap and back
  (an online store #91, #103, #106, #182).
- Features built switched off behind two settings that refuse to run unless both are set
  (an online store #164, #238).
- Replaying real carts to prove an order message byte for byte (an online store #118, #129, #136).
- First-touch attribution and weekly reports counted in SQL, used to correct claims made
  without evidence (an online store #136, #137, #176, #264).
