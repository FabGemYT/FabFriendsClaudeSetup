---
description: Store apps (Capacitor shells and native builds) and purchases through the app stores, mined from the PR history in December 2026. Native configuration that no JavaScript test can see, a plugin object that must never be awaited, device-only failures, SDK calls that hang, build numbers, push, sign-in inside a WebView and on Android, store prices, restores and store product ids. Loads when native project files or purchase code are touched; read it before planning any store release.
paths:
  - "**/capacitor.config.*"
  - "**/android/**"
  - "**/ios/**"
  - "**/app.json"
  - "**/eas.json"
  - "**/*revenuecat*"
  - "**/*purchase*"
  - "**/*paywall*"
---

# Store apps and store purchases (mined from the PR history, December 2026)

Tool commands for builds and uploads are in TOOLS.md. This file holds what went wrong. Each PR
number names its project.

**1. Native configuration is invisible to JavaScript tests.** Google sign-in crashed because
Info.plist lacked the reversed client id scheme. Entitlements were missing. An upload failed
after a full build on a duplicate build number. A valid build stayed invisible to testers for
missing export compliance. A double hyphen inside an XML comment broke the plist. Android lacked
the notification permission, and the Apple push branch treated Android tokens as dead and
deleted them (a live web game #142, #148, #149, #150, #151, #227). Add static checks for plist keys,
entitlements, manifest permissions and per-platform push routing, take the build number from
the store instead of incrementing by hand, and unzip the built file to confirm what is in it.

*Docs check, 26 Dec 2026.* The export-compliance wait has a documented switch:
`ITSAppUsesNonExemptEncryption` in Info.plist answers the question for every upload, so a build
never sits hidden for it. Add it to the static plist checks.
(developer.apple.com/documentation/bundleresources/information-property-list/itsappusesnonexemptencryption)

**2. Store purchases have their own truth, and it lives in the store.** The paywall showed
hard-coded US prices in every storefront. An empty product list told a buyer the purchase had
failed. Restore said "Restored" while the server kept the account on the free plan. Play
product ids carried a `:base_plan` suffix and would have granted nothing. The daily reconcile
never looked at Apple, and delete-account told iPhone subscribers their billing had stopped
(a live web game #199, #200, #204, #227, #228). Read localized prices from the store, ask RevenueCat
from the server what the account owns after a restore, key products by each store's own ids,
and include store accounts in reconciliation and in the account-deletion copy.

*Docs check, 26 Dec 2026.* RevenueCat's webhook `product_id` carries the base-plan suffix for Google
Play, while each event also lists `entitlement_ids`. Granting on the entitlement avoids matching
product ids at all. RevenueCat's default restore also moves a purchase away from another signed-in
account, so on a TRANSFER event revoke on `transferred_from` and grant on `transferred_to`.
(revenuecat.com/docs/integrations/webhooks/event-types-and-fields,
revenuecat.com/docs/projects/restore-behavior)

**3. Set up the purchases SDK on every path that asks it for products, and ask for one-time
products by name on Android.** A lifetime product was missing on Android for months because the
plugin asks for subscriptions by default. An offer stayed hidden because only the pricing page
configured the SDK (a live web game #406, #508). Call an init that is safe to repeat, as the signed-in
user, before any product query, and query non-subscription products with their own type.

*Docs check, 26 Dec 2026.* RevenueCat's offerings and packages return subscriptions and one-time
products alike, so asking by product type is only needed when products are fetched directly. Its own
pattern is to configure the SDK once at launch and call `logIn` when the user is known.
(revenuecat.com/docs/platform-resources/non-subscriptions,
revenuecat.com/docs/customers/identifying-customers)

**4. Play signs with more than one key, and Google sign-in needs every one of them.** Sign-in
failed with "Account reauth failed" because Play signs with three keys, and the one used on
current phones sat under "Previous app signing keys" and was never registered. There had been
no Android OAuth client at all (a live web game #382, #383). Read the certificate from the APK Play
actually serves, create an Android OAuth client for each Play key and for the upload key, and
mirror them in Firebase.

**5. A Capacitor Android shell fetches pages itself.** Its page loads arrived without the app's
User-Agent token, so sign-in showed the website's buttons, and Google sign-in failed on every
tap for a month. Taps seemed to do nothing, because the shell downloads the whole page before
showing it and has no progress bar (a live web game #382, #536). Mark the app with a cookie set at
boot and read it after the User-Agent, show an app-only progress bar on taps, and test sign-in
on a real device after any native change.

**6. "Save image" works differently on each device.** On Android nothing reached the gallery,
and the first tap failed because 3.4 MB did not arrive inside the gesture window of about 4.9
seconds (a live web game #311, #321). Use the share sheet on iOS and a real download with a "find it in
Downloads" note on Android, prefetch the files when the page opens, and label the button by
what it will do.

**7. In a shell that loads the live site, web code waits for the native build.** The web bundle
ran one major version of Capacitor against a newer native shell. Share plugins added in August
reached no store build until November, and a photo button had to stay hidden on iPhone until a
build carried the camera permission (a live mobile app #34, #57, #145, #166, #170). Check
`isPluginAvailable()` before each native call, have the app name its version to the site (the
user agent, with rule 5's cookie as the backstop on Android), keep the web Capacitor version
equal to the shell's, and list every pending native change for the next release. The shell
also runs the oldest engine you support: iOS 15 to 16.3 cannot parse a regex lookbehind
(a live mobile app #108).

*Docs check, 26 Dec 2026.* Capacitor's own configuration page says the setting that loads an outside
address (`server.url`) is meant for live reload and not for production. The setup works, but its
breakages are ours to own. Apple's rule against an app that is only a repackaged website (guideline
4.2) is one more reason each native feature in the shell earns its place.
(capacitorjs.com/docs/config)

**8. Email sign-in inside a store app needs a code, not only a link.** A sign-in link opened
the Android app on its home page, and on iPhone it signed in Safari instead of the app, so
email sign-in never worked in either app for two months: of 113 people who asked for a link, 29
never got in and 12 more gave up and used Google (a live mobile app #59, #107). Send a six-digit code
in the same email, stored as a keyed hash, single use and rate-limited, and test sign-in inside
both apps before launch.

*Docs check, 26 Dec 2026.* On Supabase Auth the code is built in. Put `{{ .Token }}` in the Magic
link and Confirm sign up templates and verify it with `verifyOtp` and the `email` type. Supabase
then handles expiry, single use and the per-address cooldown. A keyed hash of our own is only for
sign-in that does not run on Supabase. (supabase.com/docs/guides/auth/auth-email-passwordless)

**9. Never await a Capacitor plugin object.** An iPhone paywall showed no prices from its first
build, and six PRs changed the store setup, the native build, the import style and the bundler
before the cause was found: the plugin proxy answers `.then`, so awaiting it, returning it from
an async function or passing it to `Promise.resolve` hangs for good (a live mobile app #44, #45,
#46, #48, #50, #51, #52). Import the plugin, call its methods and await only those, and keep a
check that no async function returns a plugin object.

**10. For a failure that only happens on the device, show the build id and the raw error
first.** The paywall hang was blamed in turn on the store, a missing plugin, a dynamic import,
the bundler and a stale cache, until a build tag on the failure screen proved which code was
running. Android Google sign-in was blamed on certificates and client ids until one line of raw
error showed the provider had never been set up (a live mobile app #44, #46, #48, #50, #51, #52,
#73, #74, #75). Before a second fix attempt, put a visible build tag and the provider's own
error code on the failure screen.

**11. Every SDK call a screen waits on has a timeout and a retry.** Apple's product request can
stall for ever and the purchases SDK has no timeout of its own, so the paywall spun with no
error. A game awaited a platform call before telling the platform it was ready, so one stuck
promise would have left the loading screen up for good, and a checkout waited for ever on a bad
connection (a live mobile app #45, #48; a small web game #3; a small shop site #3). Wrap each awaited
SDK call in a timeout sized to the step, and make the timeout path show a calm message and a
retry.

Seen again in a third product (a live mobile app): rule 1 in #19, #54, #166, and rule 6 in #57. Seen
again in a fourth (a live mobile app): rule 1 in #34, #35, #40, #47, #65, #71, #80; rule 2 in #70;
rule 3 in #77; rule 7 in #46, #76.
