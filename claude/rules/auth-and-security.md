---
description: Sign-in and security lessons mined from the PR history in December 2026. Identity and entitlement decided on the server, redirect targets, every shape a Supabase sign-in link can take, browser security headers, rate limits, Supabase email limits, honeypot fields and secret comparison. Loads when auth, callback, middleware (proxy on Next 16) or API route code is touched; read it before planning anything a signed-in user can do.
paths:
  - "**/auth/**"
  - "**/*auth*"
  - "**/login/**"
  - "**/signin/**"
  - "**/callback/**"
  - "**/middleware.*"
  - "**/proxy.*"
  - "**/app/api/**"
  - "**/pages/api/**"
---

# Sign-in and security (mined from the PR history, December 2026)

Database privileges are in `rules/data.md`, item 1. PR numbers are a live web game's unless another
project is named.

**1. Identity, entitlement and policy are decided on the server.** Share-card routes read with
the service role and no authorization, so they rendered any character. A content lock read
`isMobileApp` from the request body. An RPC trusted a user id the caller supplied (#85, #108,
#130, #200, #229). Derive the user from the session and the platform from a token the server
checks. Before any service-role read, check that the row is meant to be public. An id that is
hard to guess is not a permission.

**2. A redirect target is validated with the URL parser, in one shared helper.** The guard
`startsWith("/") && !startsWith("//")` let `/\evil.com`, tabs and newlines redirect off-site
after sign-in. Three copies of it existed, the login page had none, and the first replacement
also leaked (#85, #206). Resolve with `new URL(value, origin)`, accept only a same-origin
result, and run a list of hostile payloads against the shipped helper.

**3. A Supabase sign-in arrives in more shapes than one.** Guests who signed up got a new user
id and lost their progress. Email-change links arrived as `token_hash` and hit the error page.
Magic links failed PKCE when opened from a phone's mail app. Inside the iOS WebView, Google
sign-in threw the user out to Safari. Verifying with the wrong OTP type reported "expired",
which points at the clock and not at the mismatch (#54, #55, #57, #142, #144, #201). Use
`linkIdentity` or `updateUser` for guests, accept both `code` and `token_hash` in the callback,
try the correct OTP types, put the code in every email template, and inside an app WebView pass
an id token, never a cookie.

*Docs check, 26 Dec 2026.* Supabase confirms the cause: a PKCE link can only be exchanged in the
browser and on the device that asked for it, so a link opened from a phone's mail app fails by
design. A `token_hash` link verified with `verifyOtp` works from any browser, and Supabase's own
examples verify it with the `email` type. `linkIdentity` belongs to manual identity linking, which
is a project setting that has to be switched on first.
(supabase.com/docs/guides/auth/sessions/pkce-flow,
supabase.com/docs/guides/auth/auth-email-passwordless,
supabase.com/docs/guides/auth/auth-identity-linking)

**4. Send the browser security headers, and compare secrets in constant time.** The site sent
only HSTS, so any site could load it in an invisible frame over its own buttons, the cancel
and delete-account buttons included. Cron secrets were compared with `!==` while webhooks used
constant time (#207, #246). Send `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `nosniff`,
a Referrer-Policy and a Permissions-Policy that allows `payment` only where the checkout needs it, route every secret check
through one constant-time helper, and test both against a running server.

*Docs check, 26 Dec 2026.* The browser's default for `payment` is this site only. A checkout that
opens in a frame from the gateway's own origin needs that origin named in the policy, which is
narrower than opening the feature to every origin.
(developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/Permissions-Policy/payment)

**5. A token in a URL ends up in analytics.** Partner dashboard tokens carried in the address
were stored by the analytics tool in clear text, and a session recorder captured an admin page
with customer details (an online store #41, #118, #136). Mask sensitive query parameters when
analytics starts, strip them from the address bar, and keep analytics and session recording
off admin and partner pages.

**6. Prove every rate limit refuses the request over its limit.** One limiter's cleanup deleted
the other limiters' rows, so for four months the sign-in email, contact and report limits were
barely enforced (a live mobile app #107). For each limiter, test against the real table that request
N+1 is refused and that another limiter's cleanup leaves its rows alone. Cap by account or by
email, never by IP alone: an IP cap counted everyone on a shared network as one person and
could block a paying member (a live mobile app #17; a course site #42, #43).

**7. Custom SMTP on Supabase needs its own limits set.** Buyers could not sign in after
paying, because the auth email limit had stayed at 2 an hour when custom SMTP was configured,
and users created by a webhook were sent the confirm link where the form expected a code.
Later a buyer's first code request hit the per-address cooldown of about a minute and was told
they had used the wrong email (a course site #6, #33). Set `rate_limit_email_sent` the day
SMTP is configured, create server-side users with `email_confirm: true`, and show the cooldown
as a countdown, not as an error.

*Docs check, 26 Dec 2026.* Which limit a project ends up with depends on how SMTP was switched on.
In the dashboard, the limit moves to 30 emails an hour by itself. Through the Management API, it
stays at 2 an hour until `rate_limit_email_sent` is set. The gap between two emails to the same
person is 60 seconds by default. Read the live value back either way.
(supabase.com/docs/guides/auth/auth-smtp, supabase.com/docs/guides/auth/rate-limits)

*Measured, 26 Dec 2026, on a live web game.* Read the message before changing a number. Supabase uses
one error name, `over_email_send_rate_limit`, for two different limits: the project's hourly cap,
and the wait between two emails to the same person ("you can only request this after N seconds",
`smtp_max_frequency`). Raising the cap does nothing for the wait. All 29 refused emails in two
days were the wait, from people tapping again on a screen that left the button live; the busiest
hour had sent half the cap. The first diagnosis blamed the cap, and was wrong. A third limit sat
beside them unnoticed: guest accounts made on the server are counted per server address, 30 an
hour, so in busy hours new players were refused (8 one day, 43 the next) and sent to the login
page. Supabase's own fix is to forward the visitor's address (`Sb-Forwarded-For`, which needs a
secret key and the setting switched on); raising `rate_limit_anonymous_users` is the stopgap. To
see which limit fired, group the auth log by path, status, error code and message, a day at a time.
(supabase.com/docs/guides/auth/rate-limits, supabase.com/docs/guides/auth/rate-limits/ip-forwarding)

**8. A honeypot field has a name no browser autofills, and a suspected bot is stored, not
dropped.** A form took 405 visits in 36 hours and recorded one application, the owner's own
test: Chrome filled the hidden `company` field, the server took real people for bots, and it
answered "success" (a course site #42, #43). Use a field name no autofill targets, keep every
submission with a flag, and compare submissions with visits after launch.

*Docs check, 26 Dec 2026.* Vercel's BotID does this job without a hidden field. Its Basic check is
invisible, is read on the server with `checkBotId()`, and is free on every plan. Use it as the first
filter and keep the honeypot as a second signal. A flagged submission is still stored.
(vercel.com/docs/botid)

Seen again in a second product: rule 1 in an online store #7, #11, #36, and rule 4 in an online store #7,
#10, #13. Seen again in a third: rule 1 in a live mobile app #4, #56, #150, and rule 3 in a live mobile app
#107. And in the smaller products: rule 1 in a course site #34, and rule 3 in a live mobile app #41
and a course site #5.
