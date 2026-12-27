# Tools Playbook

The standing reference for which tools to install, when, and how, per project type.
The kickoff skill reads this at project start, identifies the type from the PRD and
the deploy-target answer, and runs the matching section. No em-dashes. No secret
values.

Verification dates, stated honestly rather than blanket-refreshed: the bulk of this
file was verified against current reality on 2026-06-11, the Capacitor/Capawesome and
Secrets and env sections on 2026-06-19, and RevenueCat on 2026-06-24. On 2026-07-30 a
full-repo audit re-verified only the local, checkable claims (installed CLI versions,
the MCP server list and their allow-list prefixes, hook wiring and counts, subagent
models). The third-party install commands, pricing, and console click-paths were NOT
re-verified that day. Treat anything older than a few weeks as last-known-good and
re-verify before running, per Law 5.

---

## Governing principles (read first)

1. **CLIs are cheap. Install them globally, once.** A CLI on PATH costs nothing per
   session. The standing global toolbelt: `node`, `npm`, `pnpm`, `git`, `gh`,
   `vercel`, `supabase` (scoop/brew), `eas-cli`, `sentry-cli`, `resend-cli`,
   `agent-browser`. Add a new CLI globally the moment a project type needs it.

2. **Prefer project-scoped MCPs; the old 5-to-7 ceiling no longer applies.** With
   `ENABLE_TOOL_SEARCH=auto:5` set, a deferred tool costs only its NAME in the session
   prompt; the full schema loads on demand when ToolSearch fetches it. That is what
   retired the ceiling, and 11 servers are active today. It is a large discount, not a
   free pass: every connected server still contributes names, still runs as a live
   process or remote endpoint, and still has to be authenticated and trusted. So prefer
   a CLI when one covers the job, and still scope a server to the project that needs it.
   Rules:
   - Prefer a CLI over an MCP when both exist for the same job (e.g. deploy via the
     `vercel` CLI rather than leaning on the Vercel MCP for routine work).
   - Scope MCPs to the project that needs them (`claude mcp add <name> -s project ...`)
     instead of leaving everything on at user scope.
   - No numeric ceiling anymore (Tool Search made the old 5-to-7 rule obsolete; see above).
     Still don't add one a project type has no use for; each connection is a live server to
     maintain even if its schemas are deferred.

3. **Frameworks and engines install per project, never globally pinned.** Next.js,
   Expo, Phaser, Godot: each project carries its own version so projects never fight
   over a global. Use the official scaffolder with `@latest` so the version is always
   current and never drifts in this file.

4. **Per-PRD init rule.** Do not set up tooling by habit. kickoff reads this playbook,
   maps the PRD to one project type below, and runs only that section's setup. A web
   game does not get a Supabase MCP; a Roblox game does not get Vercel.

---

## Web app: Next.js + Supabase + Vercel

The default stack. Web-first unless the PRD explicitly needs native app stores.

**Scaffold (per project):**
```bash
npx create-next-app@latest        # TypeScript + Tailwind + App Router
npx shadcn@latest init            # shadcn/ui base; customize tokens, never ship stock
```
Register the premium registries in `components.json`, then pull heroes and motion
from them (per `rules/design.md`, "Component stack"):
```json
"registries": {
  "@aceternity": "https://ui.aceternity.com/registry/{name}.json",
  "@magicui": "https://magicui.design/r/{name}.json"
}
```
```bash
npx shadcn@latest add @aceternity/<x>     # or @magicui/<y>
```

**Backend (Supabase):** schema, migrations, RLS policies, and type generation go
through the Supabase MCP. Local stack when needed: `supabase init`, `supabase start`,
`supabase db push`. Skills: `supabase`, `supabase-postgres-best-practices`.

**Deploy (Vercel):** previews via the `vercel` CLI (or the Vercel MCP
`deploy_to_vercel`); surface the preview URL. Production ships automatically when the
user merges to main. Never run `vercel --prod` (deny-listed by design). Skill:
`deploy-to-vercel`.

**The Vercel CLI's version (decided 26 Dec 2026): the laptop stays on 54.6.1 until the next
harness review.** npm had 69.10.0 that day, fifteen major versions on. Nothing was failing: in
the month to 26 Dec sessions ran the CLI 403 times, 2 results were errors, and the 45 calls
that needed a newer command already went through the pinned copy the watchdog uses
(`npx vercel@68.9.0 ...`). Upgrading is one PR, not a chore, because of what changed on the way:
- newer versions can update themselves (`vercel version autoupdate` is the switch), while the
  guard's lists of safe subcommands were measured on 54.6.1 (`hooks/command-guard.py`);
- 69 lists 88 commands against 56. About 30 are new, `billing`, `tokens`, `signup`,
  `templates` and `ai-gateway` among them, and the guard has never judged them;
- linking with no terminal needs the team named (`--scope`) since 55; `vercel logs` returns
  runtime log entries by default, and `logs requests` the CDN records, since 64; the CLI is a
  native binary with no JavaScript fallback since 66; it needs Node 22 or later since 69;
- `vercel project protection` no longer prints bypass secrets, since 67.

The upgrade PR, when it comes: one pinned version on the laptop and in the watchdog, self-update
off, the guard's two lists re-measured against that version's `--help`, the rule lines that name
54-only syntax updated, and a `/health` line that warns when the installed version is not the
measured one. (github.com/vercel/vercel, `packages/cli/CHANGELOG.md`)

**Vercel's docs without a web search:** `npx vercel@69.10.0 docs search "<query>"` returns the
matching doc pages and their addresses (tried 26 Dec 2026). Most Vercel doc pages also serve as
plain text when `.md` is added to the address.

**Costs (Vercel, learned on a live mobile app's Dec 2026 bill; `rules/vercel-cost.md`):**
- **The bill:** `node --env-file=~/.claude/.env.local ~/.claude/bin/vercel-bill.mjs [project]`
  gives the daily cost per project and flags spikes.
- **Who is calling:** Firewall > Traffic, or `npx vercel@68.9.0 firewall traffic list --since 6h
  --action allow --dimension asn --dimension user-agent --json` (`--asn` takes the name). The
  CLI's logs have no user agents, and `--query "userAgent:..."` is silently ignored. Off main,
  `vercel logs` needs `--no-branch`, or it shows only the current branch's logs.
- **Blocking a scraper:** firewall rules are free, and denied requests are not billed. The REST
  `PATCH /v1/security/firewall/config` (`rules.insert|update|remove`) is live at once; the CLI's
  `firewall rules add|edit` needs `firewall publish`. A scraper posing as Chrome is blocked by
  its network (`geo_as_number`), never by country.
- **The watchdog** (`.github/workflows/vercel-watchdog.yml`, every 6 hours) blocks a clear
  scraper on any project by itself and emails the owner; `rules/vercel-cost.md` section 6.
- **At launch:** a site with real traffic gets the "Block Lightpanda scraper" deny rule.
- **Before shipping thousands of pages:** price them (pages × KB × crawls × the region's $/GB).

**MCPs to project-scope (2):** Supabase, Vercel. Supabase and Vercel are claude.ai
account connectors; they ride your login. Keep them on for this project, off for project
types that do not touch a backend or a deploy. shadcn components come through the shadcn
CLI (`npx shadcn@latest search|view|docs|add`); its MCP server was retired 2026-10-30
(Machine hygiene).

**Design pipeline (no UI ships without it):** generate, then agent-browser desktop
(1440px) screenshot, then the design-reviewer subagent critiques against premium
standards, then iterate 2 to 3 rounds. Mobile and tablet via `playwright-cli` in real
device profiles (iPhone, Pixel, iPad). Hand the preview URL to the user for the
real-phone check, the mobile source of truth. Skills: `frontend-design-official`,
`ui-ux-pro-max`, `impeccable`, `web-design-guidelines`. Animation/video: `hyperframes`
(the router; it owns the animation domain via `hyperframes-animation` since the standalone
`gsap` skill was retired upstream). Framework patterns: `vercel-react-best-practices`.

**Analytics (PostHog), when live:** wire PostHog once the app has real traffic, not at
scaffold time. The PostHog MCP needs an OAuth sign-in (human step, see the
credential-gated section).

**Errors (Sentry):**
```bash
npx @sentry/wizard@latest -i nextjs
```
Use the Sentry MCP for issue triage, or the `sentry-cli` for releases and sourcemaps.

---

## Mobile app: Expo + EAS + Supabase backend

Only when the PRD explicitly wants a native iOS/Android/App-Store app.

**Current Expo workflow (verified):** the global `expo-cli` is deprecated. Use the
local CLI bundled in each project via `npx expo`, and the separate global `eas-cli`
for cloud builds and store submission.
```bash
npx create-expo-app@latest        # scaffold (carries its own local Expo CLI)
npx expo start                     # dev server; press w for web, scan QR for device
npx expo start --web               # web target for the agent-browser screenshot loop
```
Never `npm i -g expo-cli`.

**EAS (global CLI, installed: eas-cli/20.1.0):**
```bash
eas login
eas build:configure
eas build -p ios            # or -p android; cloud build, returns an install URL
eas update                  # OTA updates
eas submit -p ios           # store submission: deny-listed, human-gated final step
```
Building previews is free; `eas submit` and `eas build --auto-submit` are deny-listed
because store publishing is a deliberate human action.

**Screenshot loop:** Expo Go QR (scan with a real phone, the mobile source of truth)
plus Expo web (`npx expo start --web`) for the agent-browser desktop capture. Skill:
`react-native-best-practices`.

**Backend:** Supabase, same as the web section (project-scope the Supabase MCP).

**MCPs to project-scope:** Supabase (and Vercel only if shipping a companion web or
marketing site). The app-store MCP is added only when publishing, and it is
credential-gated (see below).

**Agent tooling (checked 2026-12-24).** The Expo plugin (`expo@claude-plugins-official`,
enabled in settings.json) bundles Expo's own skills and its MCP server, which reaches EAS
builds, workflows and logs; sign in once with `/mcp`. Expo's guide (expo.dev/blog, July 2026)
adds a local `expo-mcp` that can drive a simulator: screenshots, taps and logs. On Windows
there is no iOS simulator, so an iPhone build runs in EAS cloud and is tested on a real phone
or TestFlight. Android builds on this machine need Java, which was missing on 2026-12-24. For
screens that feel native, `Appllama/appllama-skills` (MIT) has a design skill that works
without its app-library MCP; check that library's price before connecting it.

---

## Mobile app (Capacitor): Capawesome Cloud

For a Capacitor / Ionic / Cordova app (for example a webview app that loads a remote
URL), not Expo or React Native. Expo/RN apps use the EAS section above; Capawesome
does not target them. Capawesome Cloud is the agent-drivable replacement for Ionic
Appflow (Appflow access ends 2026-12-31).

**CLI (Node 20+, no global install needed):**
```bash
npx @capawesome/cli@latest --help
npx @capawesome/cli apps:list --json        # --json on many (not all) commands, for agent parsing
```
**Authenticate once (persists across sessions, like `vercel login`):**
```bash
npx @capawesome/cli login        # interactive; then `whoami` to confirm. The agent stays logged in.
```
After this one login the agent builds, signs, and submits for every app with no token
handling and no passwords (Capawesome holds the signing identity, entered once in the
Console). For CI only, use `login --token $CAPAWESOME_TOKEN` (token from the Console, never
committed). REST API base: `https://api.cloud.capawesome.io/v1`.

**Official Agent Skill (optional, needs user approval to install third-party code):**
```bash
npx skills add capawesome-team/skills              # whole collection
# or just the cloud skill via the plugin marketplace:
claude plugin marketplace add capawesome-team/skills
claude plugin install capawesome-cloud@capawesome-skills
```
There is NO Capawesome MCP yet (Capawesome says "launching soon"); drive it via the
CLI, the REST API, or the Skill, not an MCP.

**No-Mac cloud builds (signed iOS and Android, Apple Silicon, 1 to 3 min):**
```bash
npx @capawesome/cli apps:builds:create --platform ios   # or android
```
Upload signing identities once in the Console; Capawesome signs every build.

**OTA Live Updates (web layer, skips store review):**
```bash
npx @capawesome/cli apps:liveupdates:create --git-ref main --channel production
npx @capawesome/cli apps:liveupdates:rollout --channel production --percentage 50   # gradual rollout control
```
`apps:liveupdates:upload` is for uploading a pre-built local bundle (it does not build
from a git ref). For a webview app that already loads a live remote URL, OTA Live
Updates are largely redundant; the valuable parts here are the no-Mac cloud builds and
store submission.

**Store submission (one chain, multiple destinations):**
```bash
npx @capawesome/cli apps:builds:create --destination TestFlight   # or App Store, Google Play, Firebase App Distribution
```
`--destination` references a destination configured once (App Store Connect or Play
credentials), set up in the Console or via `apps:destinations:create`.

**Pricing and credential gate:** NO free tier (14-day trial; Live Updates from $9/mo,
full platform from $19/mo). Plus an Apple Developer account ($99/yr) and a Google Play
account ($25). One-time human steps: pick a plan, create the developer accounts,
generate the Capawesome API token in the Console. The agent then stores the token as a
secret (never printed, never committed) and runs the lifecycle.

**MCP:** none (use CLI/API/Skill). Re-check for a Capawesome MCP before assuming MCP control.

---

## In-app purchases and subscriptions (RevenueCat)

For any app selling subscriptions or IAP. The Capacitor apps use it through
`@revenuecat/purchases-capacitor`. RevenueCat is agent-drivable (verified 2026-06-24).

**Surfaces:**
- REST API v2 (`https://api.revenuecat.com/v2`): the config and metrics layer, apps, products,
  entitlements, offerings, packages, paywalls, and revenue / MRR / churn / charts. Bearer with a v2
  secret key (`sk_...`). This is the agent's main surface.
- REST API v1 (`https://api.revenuecat.com/v1`): subscriber-level ops that still live only here,
  promotional grant/revoke, refunds, deferrals, subscriber lookup.
- Official hosted MCP at `https://mcp.revenuecat.ai/mcp` (a natural-language wrapper over v2).
- Official AI Toolkit (Claude Code plugin) bundling RevenueCat integration skills.
- NO official CLI (only unofficial community ones, skip them; use the API or MCP).
- Webhooks stay as the event-push channel (already in use), unchanged.

**Wire it (project-scope the MCP, per the governing principle):**
```bash
# The v2 secret key is the core autonomy enabler. Account-level, so it lives in
# ~/.claude/.env.local and is auto-loaded into every session by hooks/load-env.sh.
# Mint it once (human): RevenueCat dashboard, Project settings, API keys, V2.
#   REVENUECAT_API_KEY_V2_WRITE=sk_***     (plus a read-only key for reporting jobs)

# Integration skills (cheap, instruction-only):
claude plugins marketplace add RevenueCat/ai-toolkit
claude plugins install RevenueCat                 # cross-platform integration skills
claude plugins install revenuecat-play-billing    # Google Play subscription lifecycle skills

# The MCP (~26 tools) is PROJECT-SCOPED, add it only inside a RevenueCat app repo, never globally:
claude mcp add --transport http revenuecat -s project https://mcp.revenuecat.ai/mcp
# headless/token use: append  --header "Authorization: Bearer $REVENUECAT_API_KEY_V2_WRITE"
```

**The lifecycle (critical: RevenueCat MIRRORS store products, it does not create them):**
1. The agent creates the real IAP product via the App Store Connect API plus the Google Play API
   (the wired Apple + Google creds, see "Secrets and env" and "Store listing automation").
2. Store review and the paid-apps / banking / tax agreements clear (human-only).
3. The agent imports that product id into RevenueCat (MCP or v2) and attaches it to an entitlement.
4. The agent builds the entitlement, offering, package, and paywall, then reads v2 metrics to report revenue.

**Agent can drive:** RevenueCat apps, mirroring a store product id, the entitlement/offering/package/
paywall hierarchy, promotional grant/revoke, subscriber lookups, and revenue/metrics reporting.

**Human-only:** mint the v2 secret key (dashboard), the one-time dashboard handshake that connects your
App Store Connect key and Google service-account into RevenueCat, pricing decisions, and store/IAP review.

---

## Store listing automation (App Store Connect + Google Play)

Fill the store listings from a plain-English prompt instead of by hand. About 85 to 90
percent of both listings is API-automatable; a few forms stay human-only (below).
PREREQUISITE: the binary is already built and submitted (Capawesome), so a build exists in
App Store Connect and an AAB/track exists in Play. This step fills LISTING metadata; it
does not build or sign.

**Standard tool: fastlane** (free, idempotent, folder-based; installed per app repo):
```bash
gem install fastlane            # in the app repo (or brew install fastlane on macOS)
fastlane deliver                # Apple: pushes metadata/ + screenshots/
fastlane supply                 # Google: pushes metadata/android/ + images/
```
The `app-publish` MCP (github.com/mikusnuz/app-publish-mcp, ~91 tools) is an OPTIONAL
conversational layer over the SAME two APIs and credentials; it adds no coverage.

**Listings live as files in the app's git repo (source of truth), not optional.** Google's
API cannot read screenshots back, so the local folder must be authoritative and every run
re-uploads. The agent writes the prompt into the folder conventions both tools read:
- Apple: `fastlane/metadata/<locale>/` (name, subtitle, description, keywords,
  promotional_text, support_url, marketing_url, release_notes) + `screenshots/<locale>/`.
- Google: `fastlane/metadata/android/<locale>/` (title, short_description, full_description,
  video, changelogs/<versionCode>) + `images/` (icon 512x512, featureGraphic 1024x500,
  phoneScreenshots/, sevenInchScreenshots/, tenInchScreenshots/).

**Two raw-API bolt-ons fastlane does not cover** (same credentials):
- Apple pricing/availability: POST `appPriceSchedules` and `appAvailabilities` (v2 schedule
  model; deliver's old price_tier is deprecated). Set once per app, not per release.
- Google Data Safety (NOT UI-only, common myth): POST
  `androidpublisher/v3/applications/<pkg>/dataSafety` with the declaration as a CSV in
  Google's template (`{safetyLabels: <csv>}`). Sits outside the edits transaction.

**Default to STAGING, never auto-submit** (matches the human-controls-go-live rule):
- Apple: run deliver WITHOUT `submit_for_review:true` so changes wait for you to submit.
- Google: commit with `changesNotSentForReview=true` so edits stage for review in Console.
The agent fills and stages everything, then surfaces a preview plus the human-only checklist.

**Stays human-only (the few forms no clean API sets):**
- Apple App Privacy nutrition label (first time per app; the .p8 key cannot set it, only a
  2FA-fragile Apple-ID session can, so do it once by hand). The privacy POLICY URL is
  separate and IS API-fillable; do not confuse them.
- Google content-rating (IARC) questionnaire and the "App content" / target-audience
  declarations (Console-only, no API resource exists).
- Google category and store-listing tags (set once in Console).
- The legal ANSWERS to privacy/rating questions, demo-account creds for review, and the
  final submit/release click.
The agent may best-effort drive the Console-only forms via agent-browser, but that is
screen-scraping a login-gated form, not an API, so a human confirms.

**Not a listing field (build artifacts):** the Apple 1024 marketing icon (from the build's
asset catalog) and the Google launcher icon (baked into the AAB). Changing them means a new
Capawesome build, not a listing edit. The Google 512 STORE icon IS API-fillable.

**Credentials (two, account-level, reused for every app):** the Apple App Store Connect API
key (.p8 + Key ID + Issuer ID, role App Manager) and a Google Cloud service-account JSON
(Android Publisher API enabled, invited into Play Console). See "Secrets and env".

---

## Web game: Phaser

Browser game, no backend by default.

**Scaffold (per project):** use the official CLI; choose Web Bundler, then Vite.
```bash
npm create @phaserjs/game@latest
```
Phaser 4 is the current major line (rebuilt WebGL renderer). Add to an existing
project instead with `npm install phaser`.

**Deploy:** Vercel, as a static Vite build. Previews via `vercel`; production on merge
to main. No `vercel --prod`.

**MCP:** none. A Phaser game gets no MCP unless it grows a backend (leaderboards,
auth, saves), in which case add Supabase and project-scope its MCP like the web app.

---

## Native game: Godot

Documented only. **Do not install the engine now.** Install Godot only when an actual
Godot project starts.

**Install when a Godot project begins:**
```bash
# Windows
winget install -e --id GodotEngine.GodotEngine
# or: scoop bucket add extras && scoop install godot

# macOS
brew install --cask godot

# Linux
flatpak install flathub org.godotengine.Godot
```
Decide GDScript (default build) versus the .NET/C# build up front; they are different
downloads. Version-check after install: `godot --version`.

**Deploy:** engine-native export. An HTML5 export can sit on Vercel as a static build;
desktop and mobile exports are platform-native.

**MCP:** none.

---

## Roblox: Studio + Rojo + Studio MCP

The one project type where an MCP is essential. Roblox Studio is a closed application,
so the Studio MCP is the only programmatic bridge an AI assistant has into the place.

**Roblox Studio:** install from create.roblox.com and sign in (human download and
login). Installed and signed in on this machine since 2026-12-26.

**Check the Claude Code settings after installing or updating Studio.** On 2026-12-26 Studio's
setup rewrote `~/.claude/settings.json` (the whole file, reformatted) and added four hooks that
run `%LOCALAPPDATA%\Roblox\StudioMCPHook.bat roblox-data-access claude_code ...`: on
`UserPromptSubmit` and `Stop` with no matcher, so on every prompt and at the end of every turn in
every project, and on `PostToolUse` and `PostToolUseFailure` for `mcp__Roblox_Studio__.*`. It
wrote the same hooks into `~/.codex/hooks.json` and `~/.cursor/hooks.json`. They belong to
Studio's "Data access" setting ("provide Roblox with access to prompt information"), stored as
`mcp-prompt-sharing` in `%LOCALAPPDATA%\Roblox\AssistantSettings\<user id>.json`. Roblox's docs
did not describe it on that date. Prompts can carry pasted keys, so switch Data access off
before anything else, then run `git -C ~/.claude status`: a rewritten settings.json also stops
`sync-harness.sh`, so harness updates no longer reach the laptop.

**What was done about it, the same day.** `settings.json` was restored from git (by meaning the
four hooks were the only difference), `mcp-prompt-sharing.enabled` was set to false in Studio's
file while Studio was closed, and the two hook files it had made for Codex and Cursor were
deleted, all on the owner's yes. Studio was then opened twice. It kept the switch off, wrote
`AssistantMcpCaptureHooksInstalled: false` into its own file, and put nothing back. Since that
day the session-start note names any hook in `settings.json` that the harness does not own
(`hooks/reinject-on-compact.py`, tests in `hooks/tests/test-session-notes.py`), so the next app
that does this is reported in the first reply instead of being found by luck.

**Studio MCP: built into Studio.** Checked 2026-12-24 against
create.roblox.com/docs/studio/mcp (updated 2026-12-18). Nothing to install on the Studio side.
- Where the switch is, in the build installed on 2026-12-26: Studio's start screen, **Background
  agents** in the left bar. That page has "Enable Studio as MCP server", the Data access
  setting above, and a Quick connect list (Claude Code CLI, ChatGPT, Cursor, Visual Studio
  Code). Roblox's docs still describe the older path (Assistant, the "..." menu, Manage MCP
  Servers).
- For Claude Code, Quick connect shows a command to run in the game's own folder:
  `claude mcp add --transport stdio Roblox_Studio -- "cmd.exe" "/c" "cd /d %LOCALAPPDATA%\Roblox && .\mcp.bat"`.
  Run it there, in the project (never `--scope user`): it adds about 50 tools (49 counted at
  mid-day on 26 Dec 2026 and 50 that evening on the same Studio build, so the list changes
  without an update; Roblox's page lists fewer). The tools are then named
  `mcp__Roblox_Studio__*`.
- Proven on this machine on 2026-12-26 with Studio closed: the bridge starts and answers as
  `RobloxStudio` (protocol 2025-06-18) and `list_roblox_studios` returns an empty list. At
  mid-day it listed no other tools until Studio was running; that evening it listed all 50
  with Studio closed. So a short tool list is not a broken bridge. Its own instructions say to
  call `list_roblox_skills` and `get_roblox_skill` before any Roblox task.
- Proven end to end the same day with Studio open: at the start page the bridge listed 49
  tools, `list_place` returned the templates, `open_place` opened a new Baseplate place in
  about eight seconds, and `execute_luau` in the Edit data model returned the workspace's
  children. Two things to know. A bridge process that has just started needs a few seconds
  before Studio attaches to it, so call `list_roblox_studios` until it lists one. And
  `close_place` on a place that was never saved waits 60 seconds on Studio's save prompt and
  gives up, so a throwaway test place is closed by a person, or with the Studio process.
- **What the bridge may do by default is wide, and a harness guard covers it (since
  2026-12-26).** `get_permissions` that day listed 175 permissions, 150 of them on for
  experiences with no settings of their own (174 are permissions for Roblox's web API, one is
  plugin access). They are used through one tool, `open_cloud_invoke`: a signed request to any
  address under apis.roblox.com. The same tool name reads a game's settings, makes a game pass
  or spends Robux, so the guard reads the request and not the name (`roblox_request` in
  `hooks/command-guard.py`, on the `mcp__.*` matcher).
  - *Stops for the owner's yes:* publishing a place (an asset update that says
    `published: true`, or the older place route unless it says `versionType=Saved`); making a
    game public or taking it offline; creating a badge (Roblox gives five a day per game free,
    then charges 100 Robux each); an upload that states a Robux fee (`expectedPrice` above 0);
    paid ads; the publish deposit and its refund; marketplace items that charge a fee; and
    every change to Roblox's paid Extended Services (a payment, a payment method, the billing
    account, a game's monthly budget). Since 2026-12-27 also two messages to players, which
    cost nothing but cannot be unsent: publishing a community announcement (everyone who can
    see the community reads it, and members who opted in are notified) and a game update
    notice (every opted-in player; Roblox allows one every three days, 60 characters). Show
    the owner the exact words in chat before either. The stop message prints the token to write
    after the owner's yes. It names the tool, the method and the address, and it must match exactly,
    so one yes covers one request.
  - *Stays free:* everything else. Saving a place, model and image uploads that state no fee,
    scripts, data stores, server restarts, and product config (game passes, developer
    products, subscriptions, prices).
  - *Where the list comes from:* the file Roblox publishes of every request its web API
    accepts (`content/en-us/reference/cloud/openapi.json` in `github.com/Roblox/creator-docs`).
    On 2026-12-26 it held 1,264 requests, 740 of them reachable with a permission. The rules
    stop 27 and pass 713. Check it again in about ten seconds with
    `py -3 ~/.claude/hooks/tests/replay-roblox-requests.py <openapi.json> [permissions.json]`:
    it sends the whole file through the hook and lists the requests that change something,
    mention money and still pass. Read that list when Roblox's file changes. The rules match
    exact requests and never the word "publish": 31 reachable requests carry it, and 24 of
    them are everyday work (cross-server messages, config drafts, eligibility reads).
  - *What was switched on that day:* 19 of the first 25 (place publishing, uploads, badges,
    the deposit, public and offline, all nine paid-services requests). The three ad requests
    were off, and the three marketplace requests need a permission Studio does not offer. Of
    the two added on 27 Dec, the announcement permission (`group.announcement:write`) was on,
    and the update notice uses `universe:write`, which was not among the 25 that were off.
  - *What the bridge cannot do today:* by its own description `open_cloud_invoke` uploads
    asset files only (`.rbxl` and `.rbxlx` are not on its list) and sends JSON or form
    fields, so it cannot carry a place file. The two place rules are for the day Roblox opens
    that. Not tried: a real publish.
  - *Left free on purpose (The owner's decision, 2026-12-27):* a notification to one player
    (`POST /cloud/v2/users/{id}/notifications`; Roblox caps it at one a day per player per
    game, and testing needs it); drafting an announcement, or editing one (an edit changes the
    text readers see, with no new notification); and rolling an asset back to an earlier
    version. On rollback, Roblox's version-history guide (changed 2026-10-13) says restoring a
    place to an earlier version does not publish it: players keep the live version until
    someone publishes. That guide describes the restore button in Studio and the dashboard.
    The web request is not described separately, so on its first real use check that the live
    version did not change.
  - *Other routes to the same outcomes.* The shell: none that day, since no Roblox key is on
    file and no publishing tool (rojo, rbxcloud, mantle) is installed. If the Roblox project
    adds a key or `rojo upload`, that route needs the same stops. Luau: Roblox's engine
    reference says `AssetService:SavePlaceAsync` saves **and publishes** unless it is given
    `SaveWithoutPublish = true`, on a place that has that setting switched on or was made by
    `CreatePlaceAsync`. No guard reads Luau. Never call it through `execute_luau`, and say so
    before writing it into a game script. Not tried in Studio.
  - Roblox's own gate also exists: Studio's start page, Background agents, Permissions. A
    permission switched off there comes back only through `request_permission_change`, which
    asks in Studio at the laptop. Chat cannot answer it and a yes there stays on, which is
    why the harness guard, which asks in chat per request, is the one in use.
- What it gives: read and edit scripts (`script_read`, `multi_edit`, `script_grep`), run Luau in
  the edit, client or server data model (`execute_luau`), start and stop a playtest, read the
  output log, take screenshots, move a character and send keys and mouse, inspect the game
  tree, insert assets, and Roblox's own generators for meshes, materials, animations and
  procedural models. That is how a change is tested against the real thing.
- Limits, from the same page: every call needs a `studio_id` (ask `list_roblox_studios` again
  after a place closes); `save_place` never publishes, and a place that was never saved must be
  saved once by a person; a connected client can read and change any place the account can
  open, so connect only this one.
- **The standalone server (`github.com/Roblox/studio-rust-mcp-server`) is archived** (last
  change 2026-04-03). Do not install it. Many guides still point at it.

**Code in files, so Git and PRs work as usual.** Two routes. Test both on day one of the first
Roblox project and keep one:
- *Script Sync, Studio's own, in beta.* Roblox's guide for coding agents
  (create.roblox.com/docs/ai/coding-harness, updated 2026-12-18) uses it: File, Beta Features,
  Script Sync, restart Studio, then link the project's top folder. `.luau` files in the linked
  folders appear in Studio. The guide notes that the MCP reaches StarterGui and StarterPack,
  which Script Sync does not, keeps `.rbxlx` files out of Git, and says to build one tested
  phase at a time.
- *Rojo, community-built and mature (`rojo-rbx/rojo`, active in December 2026).* Below.

**Publishing is the owner's button.** Saving through the bridge (`save_place`) never publishes.
Publish to Roblox is the same kind of step as a store submit, and the guard above stops the web
requests that do it.

**Rojo (filesystem to Studio sync):** manage it with the Rokit toolchain manager so
the version is pinned per project.
```bash
# Install Rokit once (Rust/cargo route; or use the official installer binary)
cargo install rokit --locked && rokit self-install

# Per project
rokit add rojo-rbx/rojo        # pins Rojo in rokit.toml
rokit install
rojo init                       # create the project structure
rojo serve                      # live sync to Studio
rojo build                      # build a place/model file
rojo plugin install             # install the companion Studio plugin
```
Direct alternative without Rokit: `cargo install rojo --locked`, or download the
binary from Rojo's GitHub Releases.

**Credentials:** none beyond a Roblox account and Studio login (human step).

---

## 3D assets: shapes from text

Three routes, cheapest first. None needs Blender.

- **Roblox Studio's own generators**, through the Studio MCP, for assets inside a Roblox game.
- **Sculta** (`wrong-nebula/sculta`, GPL-3.0; npm `sculta-3d`): a small modelling engine
  driven by a text script. Checked end to end on 2026-12-24, version 0.4.8, on this machine:
  - *What it can reach.* The engine is one WebAssembly file with **zero imports**, so by itself
    it cannot open a file or a socket. The JavaScript around it reads the script and writes the
    files named on the command line, and imports no network module. The npm package has no
    install script and no dependencies. Its `.blend` export would start a local Blender, if
    one were installed.
  - *What it made.* A treasure chest in five parts, a wheel rim with eleven holes, a mounting
    flange, and a smooth car body lofted from seven cross-sections with wheel arches cut. Each
    built in under a second with no graphics card, every part watertight, and the GLB files
    are well-formed glTF 2.0. It wrote GLB and STEP here (its docs list STL, 3MF and OBJ too)
    and draws its own four-view preview image, which is how a result gets looked at.
  - *Built-in checks.* It reports whether each part is watertight and can measure the gap
    between two parts. On the wheel it caught a tire that overlapped the rim.
  - *Good for:* props, buildings, vehicles and machine parts with hard edges, block-out
    shapes, and closed meshes for 3D printing or an airflow run.
  - *Not for:* characters and other sculpted shapes, rigging, animation, hand-painted textures,
    photoreal renders, or the finished surfaces of a production car. Those still need Blender.
  - *Not tested yet:* importing its files into Roblox Studio (Studio was not installed).
  - *Use:* per project, pinned to a version: `npm install sculta-3d@<version>`, then
    `npx sculta eval --strict --scene --out part.glb --render part.png script.sculta`.
    `npx sculta spec` prints the language. It is three weeks old and changes weekly, so read
    its changelog before moving the pin.
- **Image to 3D** through the Higgsfield connector: fast for a look, costs credits, and the
  mesh is not engineering-grade.

**Blender** (free, about 400 MB) only when something needs rigging, animation, sculpting or a
real render. Headless scripts need no connector; one exists (`ahujasid/mcp-for-blender`, GPL)
if live control is ever wanted.

---

## Physical products and vehicles: CAD, airflow, 3D print

Documented, not installed. **None of this had been run on this machine as of 2026-12-24**
(Sculta above is the exception); the first project that needs it tests it. Install per
project, on D: (C: had 42 GB free that day).

- **Parts as code, the proven start:** `earthtojake/text-to-cad` (MIT, active December 2026),
  a Claude Code plugin. Each part is a Python script built with build123d on OpenCASCADE and
  exported as STEP, STL, 3MF or GLB, with a viewer and manufacturing checks. STEP opens in
  CATIA, SolidWorks, Fusion and FreeCAD. Install it by hand from its `docs/install.md`, pinned
  and project-scoped. Its one-line installer also turns on automatic updates and installs
  into every agent app it finds, which is not wanted here.
- **A body shape** (a car's skin) is freeform. Block it out in Sculta, which gives a closed mesh
  an airflow run can use; refine it in Blender. A solid-modelling kernel is the wrong tool for
  styling surfaces.
- **Aircraft:** OpenVSP (NASA, parametric aircraft geometry with a Python API) and AeroSandbox
  (MIT, fast design optimisation in Python). **Rockets:** RocketPy (MIT, six-degree-of-freedom
  trajectories).
- **Airflow:** OpenFOAM or SU2. A 2026 study (arXiv 2602.11689) found coding agents can run
  OpenFOAM cases with little setup, and that geometry and meshing are where model quality
  matters. On Windows, OpenFOAM.com ships a native build (admin rights only for parallel
  runs). If that fails, the route is Windows' Linux layer, which is a system change and a
  restart, so the owner's yes first. This machine (8 cores, 16 GB) suits small cases. A larger
  one means a rented machine, priced and approved first.
- **CATIA:** scripting it (`evereux/pycatia`, for CATIA V5) needs a licensed CATIA V5 on the
  machine. None is installed. Without one, deliver STEP files.
- **Say this at kickoff:** a concept that is designed, airflow-tested in simulation, rendered
  and 3D-printed at scale is realistic. A road-legal car is a money and regulation problem, not
  a design one.

---

## Video and animation

Video work starts as its own project (decision, 2026-12-24): the owner shows videos that
already work, those are studied first, and a process is saved as a skill only after it has
produced what was wanted. Nothing here is a ready-made style pack.

- **Already installed:** the HyperFrames skills (compositions in HTML, captions, voices,
  transcription, background removal), the Remotion skill, ffmpeg and yt-dlp, and the
  Higgsfield connector for generated footage.
- **Studying an example:** frames with ffmpeg and words with the HyperFrames transcription
  cover most of it at no cost. `JuneYaooo/rea-video` (Apache-2.0) packages a shot-by-shot
  breakdown as a plugin; try it on the first real example, project-scoped. A paid video model
  is only for when motion or sound cannot be judged from frames and a transcript.
- **Not installed, on purpose:** other people's finished video skills, voice-cloning suites,
  and social schedulers. Posting under the owner's name is the owner's button.

---

## Secrets and env (cross-cutting)

The one rule: .env.local (gitignored) is the local source of truth. The user seeds
each secret VALUE once (the irreducible human gate); the agent then propagates it to
the remote stores and re-hydrates .env.local on demand.

**The inventory of what exists and where it lives is `rules/secrets-map.md`.** Read it
before asking the user for anything. **Handling rules are in CLAUDE.md "Secrets":** the
chat is a trusted channel, the user gets their own credentials on request in any form
they ask for, and no session ever advises rotation or hands the user a task Claude can do.

**File first, then reference (the rule that makes propagation actually work).**
`block-secret-leak.sh` scans Bash commands and hard-blocks a literal live key, so the
obvious one-liner (`vercel env add KEY prod` with the value typed in) fails mid-task.
Always write the value to its scanner-exempt home first (`.env.local`, `~/.claude/secrets/`),
then read it into a shell variable and pass `$VAR`:
```bash
# correct: value never appears literally in the command
VALUE=$(grep -E '^KEY=' .env.local | cut -d= -f2-)
printf '%s' "$VALUE" > /tmp/v && vercel env add KEY production < /tmp/v && rm /tmp/v
```

**Who provides each secret (decision table, not a guess):**

| Secret | Source | Agent-fetchable or human-must-paste |
| --- | --- | --- |
| Supabase anon / publishable key | Supabase MCP/CLI/dashboard | Agent-fetchable once the project exists (MCP `get_publishable_keys`) |
| Supabase service_role key | Supabase dashboard / API | Agent-fetchable via API once the project exists; high-sensitivity |
| Existing Vercel project env | `vercel env pull` | Agent-fetchable (development target only; see below) |
| OpenAI / Anthropic API key | provider dashboard + billing | Human-must-paste |
| Resend API key | resend.com/api-keys | Human-must-paste |
| Sentry DSN | Sentry dashboard or Sentry MCP | Human-must-paste, or agent via MCP |
| Stripe keys | Stripe dashboard | Human-must-paste |
| OAuth client secrets | the provider's console | Human-must-paste |
| Apple ASC .p8, Google Play JSON | Apple / Google dashboards | Human-must-paste (download once) |
| Capawesome token | Capawesome Console | Human-must-paste |
| RevenueCat v2 secret key | RevenueCat dashboard, API keys | Human-must-paste. Lives at `~/.claude/secrets/revenuecat-v2.json` (NOT .env.local, which this table claimed until 2026-08-01; sessions followed that and asked for a key the user had already given) |

**Vercel env, exact non-interactive commands:**
```bash
# Sync DOWN into the gitignored local file (development target reads back):
vercel env pull .env.local --environment=development --yes

# Write a value UP without hanging or saving empty. prod/preview are SENSITIVE by
# default, so feed the value over stdin and NEVER use --value (open bug #16160 saves
# an empty string with --value + sensitive):
printf '%s' "$VALUE" > /tmp/v && vercel env add KEY production < /tmp/v && rm /tmp/v

# Verify without leaking (names only; sensitive values never print) = redacted confirmation:
vercel env ls production
```
Caveats: prod/preview values are sensitive and CANNOT be pulled back in plaintext, so
Vercel is a write-only store for them (only development-target vars sync down). And
`vercel env add preview` can hang on a git-branch prompt (#15763); run it with
`</dev/null` or a timeout as a guard.

**Supabase Management API (the whole dashboard, scriptable).** A session once told the user that
adding a Google client ID to Supabase Auth was impossible because the MCP has no auth tool. The
MCP indeed does not, but the Management API does, and this is exactly the "no homework" failure.
Needs `SUPABASE_ACCESS_TOKEN` (an `sbp_` PAT) which `load-env.sh` exports into every session; it
also authenticates the `supabase` CLI, which is otherwise not logged in at all.
```bash
# auth providers, incl. native-Google "Authorized Client IDs" (web id FIRST, comma-joined)
curl -X PATCH "https://api.supabase.com/v1/projects/$REF/config/auth" \
  -H "Authorization: Bearer $SUPABASE_ACCESS_TOKEN" -H "Content-Type: application/json" \
  -d '{"external_google_enabled":true,"external_google_client_id":"WEB.apps.googleusercontent.com",
       "external_google_additional_client_ids":"IOS_ID,ANDROID_ID","external_google_skip_nonce_check":true}'
```
The same `/config/auth` object holds every `smtp_*`, `rate_limit_*`, `mfa_*` and `hook_*` field;
other paths cover SSO providers, custom hostnames, network restrictions, backups (incl. PITR),
secrets, function deploys, pause/restore/upgrade. Declarative alternative: `[auth.external.google]`
in `supabase/config.toml` plus `supabase config push --project-ref X --yes` (note: there is no
`config pull`, so dashboard edits drift silently, and `additional_client_ids` is not a documented
config.toml key, so set that one via the API).

**Vercel env vars: use the REST API, not `vercel env add`.** Of the two upstream bugs behind
this, #16160 (`--value` with `--sensitive` exits 0 and saves an EMPTY string) was still open on
2026-12-26, and #15763 (`preview` hangs on a git-branch prompt) was closed on 2026-10-29.
```bash
# VALUE is read from its file first, never typed. node builds the JSON, so quotes, backslashes,
# dollar signs and newlines in the value are safe and no temporary file is needed.
# PROJ and TEAM are projectId and orgId in .vercel/project.json (written by `vercel link`).
export VALUE="$(grep -E '^KEY=' .env.local | head -1 | cut -d= -f2-)"
node -e 'process.stdout.write(JSON.stringify({key:process.argv[1],value:process.env.VALUE,type:"encrypted",target:process.argv.slice(2)}))' KEY production preview \
  | curl -sS -X POST "https://api.vercel.com/v10/projects/$PROJ/env?upsert=true&teamId=$TEAM" \
      -H "Authorization: Bearer $VERCEL_TOKEN" -H "Content-Type: application/json" --data-binary @-
```
Tested end to end on 2026-12-26 on a preview target: the same value read back
(`GET /v1/projects/$PROJ/env/<id>`), a second write replaced the first, and
`DELETE /v9/projects/$PROJ/env/<id>` removed it. On Windows, read an API answer in Python with
`sys.stdin.buffer.read().decode('utf-8')`: plain `sys.stdin` decodes as cp1252 and turns a
non-ASCII letter into two wrong ones, which looks like a corrupted value and is not.

`NEXT_PUBLIC_*` is inlined at build time, so any env change needs a NEW BUILD to take effect;
promote and rollback re-alias existing builds and will never pick it up. That rebuild is the
assistant's job, not a button: `vercel redeploy <deployment-url-or-id> --target=production`
rebuilds the same commit and ships no new code, so it is not the merge gate (CLAUDE.md,
FOUNDATION). Then check that the value is live. (The prod-deploy guard covers the REST API too
since 2026-08-01, so a curl to `api.vercel.com/.../promote/` or a `target:"production"`
deployment is blocked exactly like the CLI.)

**Supabase Edge Function secrets:**
```bash
supabase secrets set RESEND_API_KEY=re_*** --project-ref <ref>      # one or many, non-interactive
supabase secrets set --env-file ./supabase/.env --project-ref <ref> # many from the local source of truth
supabase secrets list --project-ref <ref>                           # names + digest, never plaintext
```

**Universal credentials, the "set up once, use everywhere" model.** Most stack tools
persist their own login, so the agent needs nothing stored after a one-time interactive
login: run `vercel login`, `supabase login`, and `capawesome login` ONCE and every later
command stays authenticated, across sessions. Those cover web deploy and mobile
build/sign/submit with zero key handling and no passwords. The only account-level secrets
NOT behind a persisted login are the two store-listing API credentials, reused for every
app: the Apple App Store Connect API key (`.p8` + Key ID + Issuer ID) and the Google Play
service-account JSON. Keep the key files in a gitignored `~/.claude/secrets/` folder (the
allowlist `.gitignore` excludes it, so it can never be committed) and their paths/IDs in
`~/.claude/.env.local`, which the agent reads when filling listings:
```
APPLE_KEY_ID=***
APPLE_ISSUER_ID=***
APPLE_P8_PATH=~/.claude/secrets/AuthKey_XXXX.p8
GOOGLE_SERVICE_ACCOUNT_PATH=~/.claude/secrets/play-service-account.json
```
The `.p8` is download-once and a lost Android upload key is painful, so keep your own
encrypted backup of these files somewhere safe (not a shared drive with a reused password).
No third-party secret manager is needed for a solo setup; persisted logins plus this one
gitignored file cover it. A SessionStart hook (hooks/load-env.sh) auto-loads this
.env.local into the environment at every session start, so the agent never reads the file
or hunts the disk for these account-level creds; they are present as env vars in every project.

---

## Credential-gated MCPs (documented ready, NOT activated)

These are wired-and-waiting. Do not activate any of them until the named credential
exists. Never inline a key or commit one; pass file paths and IDs through env only.

### app-publish (App Store Connect + Google Play), for mobile publishing

Unified server covering both the Apple App Store Connect surface (the "asc" side) and
Google Play Console in one MCP. Repo: `github.com/mikusnuz/app-publish-mcp`. There is
no npx form; build it, then register it project-scoped. Verify the repo and review its
source before building (per `rules/design.md`, "Security (registry components are third-party code)"); this runs code
you did not write, locally, with store credentials in scope.
```bash
git clone https://github.com/mikusnuz/app-publish-mcp
cd app-publish-mcp && npm install && npm run build

# Register project-scoped (claude mcp add is ask-gated, so it will prompt):
claude mcp add app-publish -s project \
  -e APPLE_KEY_ID=*** \
  -e APPLE_ISSUER_ID=*** \
  -e APPLE_P8_PATH=/path/AuthKey_XXXX.p8 \
  -e GOOGLE_SERVICE_ACCOUNT_PATH=/path/service-account.json \
  -- node /path/to/app-publish-mcp/dist/index.js
```
**Credentials the user must supply:**
- Apple: an App Store Connect API key. Gives `APPLE_KEY_ID`, `APPLE_ISSUER_ID`, and the
  downloaded `AuthKey_XXXX.p8` file (`APPLE_P8_PATH`). From App Store Connect, under
  Users and Access, Integrations / Keys. Requires an Apple Developer account.
- Google: a Google Play service account JSON (`GOOGLE_SERVICE_ACCOUNT_PATH`). Enable
  the Google Play Android Developer API, create the service account, then grant it
  access in the Play Console.

### PostHog (analytics)

Already added at user scope; goes live only after an OAuth browser sign-in. Run `/mcp`
inside Claude Code and complete the PostHog sign-in (human step).

### Sentry (error triage)

OAuth browser sign-in via `/mcp`, same pattern as PostHog, if not already connected.

---

## Quick map

| Project type | Scaffold | MCPs (project-scoped) | Deploy | Credential gate |
| --- | --- | --- | --- | --- |
| Web app | create-next-app + shadcn | Supabase, Vercel, shadcn | Vercel | PostHog OAuth (when live) |
| Mobile app (Expo) | create-expo-app + eas-cli | Supabase (+ Vercel if web companion) | EAS build, store submit human-gated | app-publish (Apple + Google) |
| Mobile app (Capacitor) | Capawesome CLI + Skill | none (CLI/API; MCP coming) | Capawesome cloud build + store submit | Capawesome token + Apple/Google |
| Web game | create @phaserjs/game | none | Vercel static | none |
| Native game | Godot (install on start) | none | engine export | none |
| Roblox | Studio + its file sync, or Rojo | Roblox Studio MCP (built into Studio) | Studio publish, the owner's button | none |
| Physical product or vehicle | text-to-cad, Sculta, Blender (install on start) | none | files: STEP, STL, GLB | none |
| Video | HyperFrames or Remotion (skills installed) | none (Higgsfield connector per session) | rendered files | none |

---

## Google Cloud and Firebase (installed 2026-08-01)

`gcloud` (SDK 578) and `firebase-tools` (15.25) are installed and on PATH. Both need ONE
interactive `gcloud auth login` / `firebase login`; the refresh token then persists in
`%APPDATA%\gcloud` across all later sessions, so nothing is stored by this workflow.

Scriptable, so never hand these to the user: API enablement (`gcloud services enable ...`),
service accounts and IAM bindings, **API keys created pre-restricted** (always mint Gemini and
other keys as `gcloud services api-keys create --api-target=service=... --allowed-application=...`,
never an unrestricted console default), Firebase app registration and SHA fingerprints
(`firebase apps:create android`, `firebase apps:android:sha:create`, `firebase apps:sdkconfig`).

**No API creates Google Sign-In OAuth clients.** Verified 2026-08-01: no `gcloud` command, no
Terraform resource, and the `gcloud iap oauth-clients` path produced IAP-locked clients and was
permanently shut down in March 2026. Firebase's `androidApps.create` does NOT mint one either.
This is console-only, which means it is BROWSER work, not user homework: drive Cloud Console in
the Agent profile. Same for reading the Play app-signing SHA-1 (no androidpublisher resource
exposes it). Genuinely human: consent-screen publishing and verification, billing, first 2FA.

## Machine hygiene: what a session actually costs, and how to reclaim it

**Where Python lives (found 2026-10-10).** `py -3`, which every guard hook runs, resolves to
`the folder Python is installed in`: the Python install manager put
the interpreter inside that Downloads folder in July 2026. Deleting or moving that folder blocks every
Bash command in every session (the guards fail closed without Python). `/health` prints the path and
warns while it lives under Downloads. Move it only as a deliberate step with a re-run of `/health`.

Measured on this machine 2026-08-07, because the user runs a terminal per project
and leaves the laptop up for 10 to 30 days:

| Thing | Cost |
| --- | --- |
| `claude.exe` | ~690 MB per session |
| each LOCAL (stdio) MCP server | 2 to 3 `node.exe` processes, ~200 to 300 MB |
| each REMOTE MCP server (posthog, sentry, context7) | zero locally, it is an HTTP endpoint |

So one session is roughly 1.2 GB, and nine terminals is ~10 GB of a 15.4 GB
machine. That is the 65% seen in Task Manager. **Nothing leaks; it multiplies.**
Note the npx wrapper doubles each stdio server (an `npx-cli.js` process AND the
server), and chrome-devtools additionally spawns a telemetry child.

**Reclaiming it:** `claude-cleanup` (`.ps1` + `.cmd` twins in `~/.claude/bin/`) finds
what Claude left running and, with `-Force`, closes it. Since 2026-10-30 it also runs
by itself (next section). Dry-run is the default by hand. It NEVER blanket-kills
`node.exe`: dev servers (next, vite, expo) are node too, and so are every open
session's own helpers. The 2026-08-07 version only knew orphaned MCP servers; the
current one is below.

**The honest split.** This reclaims the Claude share only. Chrome, Windows itself,
and fragmentation after weeks of uptime are not Claude's doing and no script fixes
them; a restart is the only thing that clears those. If the machine is heavy and
`claude-cleanup` reports nothing, the remainder is not Claude.

**The bigger lever is scope (done 2026-10-30, the owner's decision).** `chrome-devtools` and
`shadcn` were user-scope, so they started in EVERY session, ~0.5 GB each time, in
sessions that stay open for days. Since 1 Sep shadcn had 0 calls anywhere and
chrome-devtools was used on two days: a second online store (6 Oct) and a course site (10 Sep).
- `chrome-devtools` is now LOCAL scope in exactly the folders sessions start in for
  those two projects: `~/projects/a second online store`, `~/projects/a second online store/store-app`
  and `~/projects/a course site` (`claude mcp add -s local chrome-devtools -- npx
  chrome-devtools-mcp@latest --isolated`, run in each; stored in `~/.claude.json` under
  that project, next to a second online store' own `delhivery-one`). Browser work elsewhere uses
  agent-browser and playwright-cli, as it already did.
- `shadcn` MCP is removed; `rules/design.md` now names the shadcn CLI (4.23.0 has
  `search`, `view`, `docs`, `add`), which is what sessions were using anyway.
- User scope now holds only posthog, sentry, context7 and expo: all HTTP, nothing runs
  locally. Open sessions keep the helpers they started with until they restart.
- **Ending a helper in Task Manager breaks it for that session.** An interactive session
  does NOT restart a stdio MCP server that exits (docs, "Stdio servers that exit or fail
  to start": marked failed until `/mcp` Reconnect; only `claude -p` restarts on next
  call). an online store and a live web game had already lost theirs this way on 2026-10-29.

### Leftovers after Claude stops a command (measured 2026-10-29, Claude Code 2.1.312)

**What leaks, and why.** When Claude stops a background command (TaskStop), a command
times out, or a session closes, Claude Code kills the outer Git Bash shell with
`taskkill /PID <shell> /T /F` (read in the binary). That walk follows Windows parent
links, and Git Bash tools (`sleep`, `tail`, `grep`, `find`, `timeout`) have none: a
Git Bash fork-and-exec leaves their Windows parent dead the moment they start, while
Git Bash's own process table (`ps -l`) still knows their real parent. So they keep
running. Native programs (node) survive the same way whenever something between them
and `claude.exe` has already exited (a `(cmd &)` detach, a dead launcher). Open
upstream as anthropics/claude-code #91523, #92583 and #97752 (the last one is
`git.exe` piling up until memory runs out; not seen on this machine).
- Proved with a 10-second A/B in this session: a stopped background `node` died, a
  stopped background `sleep` survived. On the day, three a live web game alarms that the
  memory reaper had "stopped" hours earlier were still running, and a `tail -2` from
  24 Oct (piped from an agent-browser launch, waiting for an end that never comes)
  had used 26 minutes of CPU.
- **Windows misjudges Git Bash tools in BOTH directions.** A live timer inside a
  running background task also shows a dead Windows parent. Any rule built on the
  Windows parent chain alone would kill live timers. Judge Git Bash processes by
  Git Bash's own table; judge native ones by Windows, checking the parent's start
  time so a reused PID does not count as a parent.

**What closes them now.** `hooks/sweep-leftovers.sh` runs `claude-cleanup.ps1 -Force`
in the background (`"async": true`) on SessionStart and Stop, at most once a minute
per event across all sessions; a reply never waits for it. It closes a group only if
it is orphaned, traceable to Claude, and unused:
- **Closed:** Git Bash tools whose shell is gone (nothing can ever read them); stdio
  helpers (MCP servers, the TypeScript language server) whose session is gone, even
  inside an open project; servers and scripts in a project folder with no open
  session. Open sessions come from Claude Code's registry, `~/.claude/sessions/<pid>.json`
  (pid, cwd, sessionId, procStart; a stale file whose pid was reused is ignored).
- **Never closed:** anything under a live `claude.exe`; claude, explorer, terminals,
  VS Code; the shared agent-browser daemon; `~/.claude/scheduled` jobs; anything with a
  visible window; anything under 2 minutes old; anything in a project whose session
  is still open (a live web game starts its test server as `(pnpm start -p 3100 > log &)`,
  which looks orphaned while in use); anything a program on this machine or the LAN
  is connected to; anything it cannot trace to a project. An internet connection
  does NOT protect a leftover: a script still spending on a paid API with no session
  behind it is exactly what spending rule 6 says must stop.
- **Brake:** more than 40 candidates at once closes nothing and logs why.
- **Evidence trail:** every close goes to `~/.claude/state/cleanup.log`; each real
  sweep's summary to `state/cleanup-last-run.json`, which `/health` reads (check 4c4).
- **Tests:** `py -3 hooks/tests/test-sweep-leftovers.py`, 14 cases on real processes
  (live and dead timers, loops inside and outside an open project, servers open,
  closed, connected and untraceable, an orphaned tsserver, the grace period, the
  brake, the log), about 20 s; it closes only its own marked processes. Run it after
  ANY edit to `claude-cleanup.ps1`. First real run (2026-10-30 00:43): closed the
  24 Oct `tail` and the 3 dead alarms, nothing else.
- **Two traps found building it.** Windows PowerShell 5.1 throws "Argument types do
  not match" for `@(<generic List>)` inside an object literal (use `.ToArray()`), and
  under `$ErrorActionPreference = 'Stop'` a native tool's redirected stderr becomes a
  terminating error. A headless `claude -p` exits right after its reply and cuts an
  async Stop hook short; interactive sessions stay alive, so their sweeps finish.
- **Its limit:** closing a terminal window runs no hook. That session's leftovers are
  closed the next time any session starts or finishes a reply.

**A stopped script that acts later keeps running while its session is open (2026-11-08).**
The sweep keeps any leftover whose folder or script path belongs to a session that is still
open ("its project's session is still open"): that protects dev servers, and it protects a
stopped script too. On 7 Nov a live web game stopped a background `bash <script>.sh` (in the
session's scratchpad) that slept until 04:30 UTC the next morning and then sent player
email. TaskStop answered "Successfully stopped", the session stayed open, and 11.5 hours
later the script sent 10 real emails a day early. The check made after the stop looked for
the file the script would write, which a sleeping script had not written yet.
- After stopping a background task that would ACT later (send, write, spend), find it by
  its command line (`Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match
  '<script name>' }`), close the tree (`taskkill //PID <pid> //T //F`) and list again. A
  stop message says nothing about the children.
- Prove "nothing will happen" from the process list, never from missing output files.
- Put timed actions in a session cron (CronCreate / CronDelete), not a sleeping
  background script: deleting a cron is reliable, killing a sleeper is not.

### Idle sessions: the TypeScript server sleeps until needed (2026-10-30)

Sessions here stay open for days and sit idle most of the time: in the week to 30 Oct,
an online store was idle ~121 of 168 hours and a live web game ~118, while their TypeScript language
servers held 1.24 GB and 0.46 GB the whole time. The same sweep (`claude-cleanup.ps1`,
SessionStart and Stop) now closes the language server of any session whose own registry
entry (`~/.claude/sessions/<pid>.json`: `"status": "idle"`, `"statusUpdatedAt"`) shows it
idle for `-IdleHours` (2). Only the `typescript-language-server` child of that session's
`claude.exe` and its subtree; never a busy session, never its Claude, MCP helpers,
background commands, timers or servers.
- **Why it is safe (read in the 2.1.312 binary):** the LSP manager restarts a server
  whose state is `stopped` or `error` before the next use (`if(state==="stopped"||
  state==="error") await start()`), and the crash counter resets to 0 on every
  successful start (`s="running",S=0`). `maxRestarts` (default 3) only stops a crash LOOP.
  The typescript-lsp plugin sets neither `restartOnCrash` nor `maxRestarts`.
- **Proved live in this session:** started the server, closed it with the sweep's exact
  method (`taskkill /T /F` on the `cmd.exe` wrapper), and the next LSP request just worked,
  on fresh PIDs. Four close-and-use cycles in a row, past the 3-crash limit, all fine.
  (Needs TypeScript in the workspace; a folder without `node_modules/typescript` fails
  with "Could not find a valid TypeScript installation", which is unrelated.)
- **What the owner may see:** until that session next touches code, its status area can count
  one LSP failure (`setupIssues.lspFailedCount`) and `/plugin` keeps an error entry. Both
  are cosmetic. The first code edit after a long idle waits a few seconds for the reload.
- **Worth keeping the server:** its diagnostics reached Claude 635 times in an online store,
  961 in a live web game and 162 in a live mobile app across those sessions, catching real errors.
- Tests: `test-sweep-leftovers.py` cases 15 to 19 run three fake sessions (a renamed
  node.exe as claude.exe with a temp registry): only the 3-hour idle one loses its server.

### The memory reaper (measured 2026-10-29, Claude Code 2.1.312)

Claude Code stops an idle session's background commands (`run_in_background`) when the
OS reports CRITICAL memory pressure: idle 30+ minutes, no turn or subagent running.
The env-vars docs say "Windows has no memory-pressure signal, so this variable has no
effect there". The binary disagrees: the reaper listens to the runtime's
`memoryPressure` event, and on anything but Linux its double-check is
`"<platform>: kernel verdict taken as is"`. Between 9 Sep and 29 Oct 2026 it stopped
this machine's background work 32 times (a live web game 16, an online store 12, a live mobile app 3,
WalmartFab 1): builds, test runs, a dependency reinstall, and alarms. Each stopped
alarm's `sleep` kept running anyway (section above), so it freed almost nothing.

**Off since 2026-10-30:** `"CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP": "1"` in the
`settings.json` env block. Not on any of the binary's ignored-in-settings lists. The
check reads `process.env` each time a background command STARTS (the env getter is
live, not a startup snapshot), and a running session applies a settings-file save to
its own environment at once: verified in the session that made the change, where
`echo $CLAUDE_CODE_DISABLE_BG_SHELL_PRESSURE_REAP` printed 1 with no restart. Commands
already running when the setting changed keep the old behaviour until they end or are
started again. A Windows user variable would do the same job from outside the backup,
so it was not set. `/health` check 4c3 warns if the switch ever disappears.
The trade-off: there is no emergency brake now. If memory truly runs out, Windows pages
to disk instead of Claude stopping idle background work, which is why the leftover
sweep above matters.

### Merged harness changes reach this laptop by themselves (2026-10-30)

The harness that runs is the working copy at `~/.claude`. Sessions (a live web game, an online store,
anywhere the owner learns something) add lessons to it as PRs the owner merges on GitHub, usually
prepared in a scratch worktree, and nothing pulled them back down: on 2026-10-30 this
laptop was 2 commits behind (PR #73, merged 28 Oct, never live).
`hooks/sync-harness.sh` (SessionStart, async, at most once per 10 minutes) fetches
`origin/main` and applies it: a plain fast-forward; or, when the only local edits on the
incoming files are byte-identical to GitHub's (the live-edit-then-PR flow this harness
session uses), `git reset --mixed origin/main` plus a checkout of the untouched files,
which never rewrites an edited file. Anything else (an unsaved edit that differs, local
commits on main, another branch, no network) is left exactly as it is, the reason goes
to `state/harness-sync.log`, and `/health` check 13e warns ("N commits behind GitHub").
The repo's `.gitattributes` (`* text=auto eol=lf`) is what keeps byte comparisons honest
on Windows. Tests: `hooks/tests/test-sync-harness.py`, 11 cases on scratch repos.

**Never write `ref:path` as one argument in a Git Bash script (2026-11-10).** Git Bash
rewrites it before git runs: `origin/main:.gitignore` arrived as `origin\main;.gitignore`,
because a colon beside something that looks like a path reads as a path-list separator.
Every dot-file lookup in the sync's fallback failed, and its restore loop deleted
`.gitignore`, both plugin manifests and the new workflow file the first time a merge
touched dot-files (the PR #80 sync). With `.gitignore` gone, `secrets/` and `.env.local`
showed as files git would add; they were restored before anything was committed. Pass the
path separately (`git ls-tree <ref> -- <path>`), which the sync now does, and the delete
branch only runs when the lookup itself worked. `git show ref:path` typed in the Bash tool
has the same trap for dot-files.

## Agent browser profile (the browser-autonomy layer)

The universal fallback when no CLI/API/MCP covers a chore: Claude drives a real,
already-signed-in Chrome. Decided 2026-08-01 after research; this is the current
state-of-the-art shape, and its honest limits are part of the design.

- **Dedicated Chrome profile, "Claude Agent".** Created and signed in 2026-08-01. The human
  signs it into the dashboards agent work needs and saves those passwords in Chrome for
  one-tap re-login. NEVER signed in: banking, payment-stored accounts. Keep extensions in
  that profile minimal (extensions were the ClaudeBleed prompt-injection vector).
- **Identity convention (what to expect when a login screen appears).** Prefer **Sign in with
  Google as the owner's Google account**; if Google is not offered, use **GitHub SSO on the same
  account**; only then an id/password from Chrome's saved passwords. SSO sessions outlive
  password sessions and there is no credential to type, which is why it is the default here.
  One Google login covers Play Console, Google Cloud, AI Studio, and YouTube Studio; one
  Apple login covers App Store Connect and Apple Developer.
- **Signed in as of 2026-08-01:** Play Console, Google Cloud, AI Studio, YouTube Studio,
  App Store Connect, Apple Developer, GitHub, Vercel, Supabase, RevenueCat, Razorpay, Sentry,
  PostHog, Resend, Apify, Buffer, Capawesome.
- **Division of labor.** Deterministic work stays on CLIs/APIs (fastlane, vercel, supabase,
  eas: they do not drift and need no session). The browser agent covers the long tail:
  Console-only forms, data-safety questionnaires, one-off dashboard toggles, store screens
  with no API.
- **Drivers.** Claude in Chrome (claude-in-chrome MCP) against the Agent profile window is
  the primary driver; `agent-browser` / `playwright-cli` for scripted, repeatable flows.
- **The owner's request is the yes (The owner's decision, 2026-11-10; replaces "agent prepares, human
  clicks").** When the owner has asked for an outcome, Claude makes every click that produces it:
  Send, Save, Submit, Agree, Delete, Publish-as-draft. No second question, no "your click".
  Before 2026-11-10 sessions handed the owner clicks Claude was allowed to make: Save on a directory
  listing the owner had asked to fix, Send on emails the owner had asked for. Claude still stops in three
  cases, and only these:
  1. **The click goes beyond what the owner asked:** another recipient, a price, a promise, an
     amount, more deletions than the owner expected, or a step the owner never mentioned. Ask once, in chat.
  2. **The owner's own buttons:** merge, the final store submit, spending money, bank or financial
     applications. Unchanged.
  3. **Anthropic's hard limits, which no setting or script changes:** typing or submitting a
     password (Chrome's saved passwords included), ID, passport and card numbers, creating an
     account, CAPTCHAs, moving money. These are the product's rules, not this harness's
     (support.claude.com "Manage Claude in Chrome permissions").
  A message Claude wrote itself from facts on a page or in an email is shown to the owner once in chat
  and sent on the owner's yes, with no browser trip for the owner. Logins: "Sign in with Google" (or GitHub
  SSO) is Claude's whenever the account is already in this profile; a password login is the owner's one
  tap, roughly monthly per service, so tick "Remember me" whenever the owner signs in. 2FA codes are
  the owner's. Practitioner data: supervised agents complete ~80% of multi-step dashboard work and
  unattended reliability drops hard, so read the result back after every submit rather than
  assuming it landed. 1Password for Claude (July 2026) fills logins without Claude seeing them,
  but only on Mac with the Claude desktop app; not on this Windows machine.

## Native autonomy features and their limits

Use the built-in Claude Code capabilities, and respect where they stop:
- Checkpoints and rewind: every edit is auto-snapshotted; press Esc twice to roll back
  code or conversation. This is the safety net, so take bold autonomous edits and rewind
  if one goes wrong.
- fallbackModel (set in settings.json): if the primary model is overloaded or unavailable,
  work continues on the next model in the chain for that turn. Keeps unattended runs alive;
  capability drops on fallback, so prefer the primary for hard work. A project-level
  fallbackModel overrides this global chain rather than merging, so do not let a project
  setting silently disable it. Chain is capped at 3 after dedup. Current chain (2026-12-24):
  `claude-opus-5-5`, then the `sonnet` and `haiku` aliases. Measured the same day against a
  stand-in server: they are tried in that order and resolve to `claude-sonnet-5-6` and
  `claude-haiku-5-5`. The chain before that still named Opus 4.8, Sonnet 5 and Haiku 4.5.
- Helper limit: `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` is `8` in the settings env block (since
  2026-12-24). Claude Code's own limit is 64 helpers at once (20 before release 2.1.349); at
  the limit it refuses the next launch until a running helper finishes. Measured from 10 October
  to 24 December: 76 launches, at most 4 in one message (page reads), none from inside a
  helper, no workflow, and helpers wrote 2.7% of all output tokens. So 8 is twice the largest
  real burst. It slows a runaway and makes it visible; nothing found caps total usage, and
  workflow agents do not count toward it. The written rule in CLAUDE.md is still what keeps
  helpers rare.
- Model split (planner/executor): `opusplan` runs Opus in plan mode then Sonnet for execution
  (one word, no setup). Alternatively run a cheaper main model plus a STRONGER advisor
  (`/advisor fable`, or `advisorModel` in settings) so the advisor weighs in only at hard
  decision points: the officially-benchmarked win, cheaper AND slightly more accurate than the
  cheap main model alone. The advisor must be at least as capable as the main model, or it adds
  cost and nothing else.
  **Current setup (since 2026-12-24): the main model is the `opus` alias, on purpose. The advisor
  is OFF and nothing pins an Opus version.** The decision: the default is always the latest
  Opus, so a new release arrives without an edit, and never Fable, which uses the plan up far
  faster. `model` is `opus`, both subagents (`design-reviewer`, `launch-auditor`) are
  `model: opus`, and effort is xhigh from `modelSettings.claude-opus-5-6.effortLevel` (the
  5.5 entry stays for sessions still on it). There is no `advisorModel` key. Anthropic's model
  page (read 2026-12-24) says `opus` is Opus 5.6 and that 1M context is built in from Opus 4.7
  on, so the `[1m]` tag no longer changes anything.
  **What an alias costs, and the guard for it.** An alias moves by itself, and a saved effort
  level belongs to one model. Measured 2026-12-24 against a stand-in server: with `model: opus`
  and a saved level for Opus 5.5 only, Claude Code sent `claude-opus-5-6` at effort `medium`;
  with a 5.6 entry it sent `xhigh`; `--effort max` sent `max`. So every new Opus needs its own
  `modelSettings` entry, and `/health` 11b reads the last week of sessions and warns on the day
  one is missing.
  **History.** From 2026-10-30 to 2026-12-24 everything was pinned to `claude-opus-5-5[1m]`.
  The 1M-and-no-advisor shape was set on 2026-07-30, on Opus 5, and three findings drove it,
  all measured rather than inferred (the model names below are the ones measured then):
  1. **`[1m]` is a real variant and the one you want.** In the `/model` picker it is "Opus 5
     (1M context)", and both "Default (recommended)" and "Opus (1M context)" describe themselves
     as "Opus 5 with 1M context". Plain `claude-opus-5` renders as just "Opus 5" and runs a 200k
     window. Verified via `CLAUDE_CODE_AUTO_COMPACT_WINDOW`: 400000 under `[1m]` (the auto-compact
     threshold while 1M is live), unset under plain.
  2. **The advisor does not support 1M variants.** `/advisor` with `claude-opus-5[1m]` returns
     "the current main model does not support the advisor", so `advisorModel: fable` was silently
     dead. 1M context is worth more here than the advisor.
  3. **Fable 5 is listed "(temporarily unavailable)"** as an advisor option anyway.
  In that period a bare alias was wrong: `opus[1m]` resolved to **Opus 4.8**, and
  `launch-auditor` sat on `model: opus` for exactly that reason, so the rule was "always the
  explicit id". The December decision above replaces that rule for the Opus alias. If an alias
  ever resolves to an older model again, `/health` shows it (the sessions' real model ids are
  what 11b reads).
- Model lanes at a glance. Each is a launcher in `~/.claude/bin/` (on PATH, bash + cmd twins).
  All of them keep CLAUDE.md, every skill, all 14 wired hooks, the guards, MCP and the statusline
  intact, because those run in the local CLI process and never touch the model endpoint.
  `-c` continues the same conversation in any lane, so switching is: exit, relaunch with `-c`.

  | Command | Model | Billing | Use for |
  | --- | --- | --- | --- |
  | `claude` | Opus 5.5 at 1M, effort xhigh (modelSettings) | Max plan | everything, 99% of the time |
  | `claude-chrome` | Opus 5.5 at 1M, effort xhigh (modelSettings) | Max plan | same, with the browser bridge on |
  | `claude-alt [model]` | any Hugging Face GGUF in llama.cpp on the owner's own Runpod GPU; default Atomic Chat's Qwen 4 35B-A3B uncensored (Q4_K_M, 1M memory, repair add-on, sees pictures, 48 GB card); web search through Exa, PDFs as text, driven sessions without prompts; also `qwen38` (the video's), `qwen38-small`, `qwen38-huihui` | Runpod, per second, prepaid | trying open models; overflow when the Max week runs out |
  | `claude-alt studio` | a Telegram bot, no Claude in the loop, plain English: Qwen-Image 2.1 Uncensored Omni (pictures, photo edits), Sulphur 3 = uncensored MiniMax H3 (clips with sound, from words, a photo, two photos, or reference photos), in ComfyUI on the owner's own Runpod GPU | Runpod, per second, prepaid; $10 a day | The owner's private images and videos, from the owner's phone |

  **`claude-alt` (2026-12-12, the owner's decision; plan, sources and status in `hq/CLAUDE_ALT_PLAN.md`).**
  Other models inside this same harness, not through OpenRouter (The owner's call). Routes: `server` now;
  `kimi` (Kimi Code membership) and `deepseek` (pay per use) are added one at a time after their
  accounts exist. Uses: drive (`claude-alt server`), `ask` (one read-only answer; run it from a
  normal session, so it works from the owner's phone), `delegate` (a git worktree under
  `.claude/worktrees/`, commits, never pushes; Opus reviews it). Measured on 2.1.346 against a fake
  server before it was written, and each point is pinned in `bin/test-claude-alt.py`:
  - Tool search is ON: `ENABLE_TOOL_SEARCH` goes in as `"true"` through `--settings` (flag
    settings beat the owner's `auto:5`), and `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS` is never passed on,
    because it forces tool search off and nothing but managed settings overrides that. Measured in
    an online store: 16 tools in the first request instead of 261; `"auto"` deferred nothing (261 tools,
    about 150k tokens, more than the 131k window). Until 12 Dec it went in as `"false"`.
  - The relay does Anthropic's server half of tool search, which no open server does: a tool
    marked `defer_loading` goes up only once a `tool_reference` in the conversation names it
    (Claude Code adds each loaded tool to `tools` with that flag; the `DeferredToolPlaceholder`
    never goes), the flag removed; each `tool_reference` becomes the `<functions>` text ToolSearch's
    description promises; `context_management`, `strict` and server tools (no `input_schema`) are
    left out. llama.cpp master passes `defer_loading` and `tool_reference` to the model's own
    template, and Qwen's templates were not written for them.
  - Tool schemas llama.cpp cannot compile into a grammar are rewritten to the same meaning
    (`items: false` beside `prefixItems` dropped, alone it becomes `maxItems: 0`, a `false`
    property or `anyOf`/`oneOf` member removed). Anything else it refuses ("JSON schema error at
    #/..."): the relay leaves out the tool with that path, logs `tool_dropped`, and sends again.
  - `--fallback-model` is the route's own model. Never auto mode: it stays ON with a non-Claude
    model and sends its classifier calls to that model (10 calls, then "could not evaluate this
    action", a block). Driven sessions use `bypassPermissions` since 17 Dec (`acceptEdits` before) and headless ones `manual`, and since 15 Dec
    every session sets `disableAutoMode`. Headless uses add `--permission-prompts none`, so only what the
    allow list permits runs; `ask` also gets `--tools Read,Grep,Glob,WebFetch --strict-mcp-config`
    because Edit and Write are on the allow list.
  - A 127.0.0.1 relay folds Claude Code's mid-conversation `role:"system"` messages into the
    neighbouring user turn as `<system-reminder>` blocks. llama.cpp passes roles through unchanged
    and Qwen 3.x templates raise "System message must be at the beginning." on them.
  - Only the route's token is sent (`ANTHROPIC_AUTH_TOKEN`, Bearer; llama.cpp also takes
    `X-Api-Key`). The claude.ai login stays saved and unused ("claude.ai connectors are disabled
    because ... another auth source is set"). Remote Control is off on any non-Anthropic base URL.
  - If `/model` changed the saved default during a lane, the launcher puts it back on exit.
    Reading `.env*`, `~/.claude/.env.local` and `~/.claude/secrets/**` is denied in lanes:
    everything a lane reads goes to that provider.
  - IPv4 first (16 Dec): the owner's network hands out IPv6 addresses it cannot reach, Python tries them
    first, and Windows gives each up after 21 s, so every Telegram call waited 21 s and every call
    to Runpod's API or a pod (the relay's model requests included) 42 s. `claude-alt.py` sorts IPv4
    first for its whole process; IPv6 is still tried after. Measured: GPU catalog 43.8 → 1.1 s,
    Telegram 21 → 0.5 s.
  - Server money: one pod per session, deleted on exit and, in a driven session, after 30 idle
    minutes (the next message rents a new one, plan 3j); Runpod's `stopAt` lease (20 minutes,
    renewed every 4) stops it by itself if the launcher dies or Windows restarts; closing the
    window deletes it first; leftovers are deleted at the next start; `claude-alt server-stop`
    deletes them all. Cheapest in-stock NVIDIA card that fits, $1.50/hour ceiling unless
    `--max-price`, price printed before anything starts and the cost after. Image
    `ghcr.io/ggml-org/llama.cpp:server-cuda-v1.2.0` (needs CUDA 12.8 hosts; pinned since 17 Dec,
    plan 3i: the plain `server-cuda` tag moves with every release), locked with a per-session
    `--api-key`, reached at `https://<pod>-8080.proxy.runpod.net`; Cloudflare there closes a
    request that sends nothing for 100 seconds.
  - Measured live on 2026-12-12 (6 launches, about $0.30 in all, every pod deleted): a working
    machine is ready in 1.1 to 1.5 minutes when it already holds the image, about 10 when it must
    pull the ~5 GB image first; the 22.4 GB model downloads from Hugging Face in under a minute.
    `ask` answered correctly (13.8k tokens in, 205 out, $0.02 for the launch); `delegate` fixed a
    bug and committed it on its worktree branch in 5 turns, and its one try to run Python was
    refused, as designed. Three faults found and fixed that day: a community host whose GPU was
    "busy or unavailable" crash-looped while reading RUNNING (now: restarts NEVER, failover to the
    next card, and that card type goes last for six hours); Runpod's Cloudflare answered Python's
    default User-Agent with 403 "error code: 1010", so a ready server looked like it was still
    downloading (now a named User-Agent, and the fake refuses Python's); `-hf` also loaded the
    vision add-on (now `--no-mmproj`). Lease proven: a launcher killed at 06:45:00 left its pod
    running until Runpod stopped it at 06:48:04, 20 seconds after its 3-minute test stop time.
  - Phone (`--no-phone` skips it): `telegram@claude-plugins-official` is installed but DISABLED in
    settings.json, because enabled it connects in every session and each new one takes the bot from
    the last (its server.ts kills the previous poller). The lane enables it for itself through
    `--settings` and adds `--channels`. Bot: the June Hermes bot (@FabMesBot), token in
    `~/.claude/channels/telegram/.env`, `access.json` allowlist = the owner's Telegram id only. Approve a
    prompt from Telegram with `yes <code>`. **That .env must have plain `\n` line endings**: the
    plugin reads it with `/^(\w+)=(.*)$/`, a trailing `\r` defeats it, and the bot quits at once
    ("TELEGRAM_BOT_TOKEN required"). It did on 12 Dec, because Python's `write_text` on Windows
    writes `\r\n`; the launcher now strips any `\r` before connecting the bot. Verified that day:
    with the token read, the bot says "polling as @FabMesBot", and Claude Code registers the
    channel on a non-Anthropic server (a hidden interactive session showed "messages from
    plugin:telegram... inject directly in this session").
  - Phone, first real try (12 Dec, an online store, merged #89 build): the bot delivered the owner's "hi", then
    every model request failed with `500 JSON schema error at
    #/properties/transform/properties/position/items: false schema is not supported`. Cause: the
    Higgsfield server (local scope there, 229 tools) has one tool with `prefixItems` plus `items:
    false`, and its 229 descriptions (about 517,000 characters) would not fit the window anyway.
    Fixed by the two relay points above. Replayed on the captured tools: 1 of 261 refused before,
    none after. Live: Qwen 4 in an online store loaded that tool and the balance tool through ToolSearch
    and described both correctly (2 turns, 41 seconds, about 44k tokens a turn, $0.02).
  - With tool search on, the Telegram tools are deferred like any other, so a phone session's
    notice names the ToolSearch query for `mcp__plugin_telegram_telegram__reply`, and the lane
    allows `mcp__plugin_telegram_telegram__*` (Manual mode would otherwise stop every reply for a
    `yes <code>`). Safe because the plugin refuses any chat outside `access.json`
    (`assertAllowedChat`) and its own token files (`assertSendable`); proven with a fake model whose
    reply to chat "1" ran without a prompt and was refused by the plugin.
  - First use after a merge (12 Dec): the laptop gets merged harness PRs only when a session
    starts, at most every 10 minutes (`hooks/sync-harness.sh`, stamp `state/last-harness-sync`), so
    a launcher typed straight after merging can be missing. Check with `git -C ~/.claude rev-list
    --left-right --count HEAD...origin/main`; run the sync by hand if it is behind.
  - Bare `claude-alt` opens a session like `claude` does; `claude-alt qwen4` (or any model name,
    or `hf:...`) is short for `claude-alt server qwen4`.
  - Default model since 12 Dec: Atomic Chat's Qwen 4 35B-A3B uncensored (The owner's rule: uncensored and
    abliterated are the same family here, so "uncensored"; it is also the newer, faster, agent-built
    model). Pinned to `-hff Qwen4-35B-A3B-Uncensored-AD-Q4_K_M-00001-of-00002.gguf` because the repo
    holds several Q4_K_M builds; llama.cpp fetched shard 2 (the n-gram table) by itself. Live: ready
    in 1.1 minutes on an A40, answered correctly ($0.01), and as a delegate fixed a bug and
    committed it in 5 turns ($0.02). The video's Qwen 3.8 stays available as `qwen38`.
  - Like the owner's Opus sessions (15 Dec, the owner's choices; plan 3g). **Memory:** Qwen 4 is trained for
    1,048,576 tokens and now gets all of it: `-c 1048576` with q8_0 keys and values, 11.4 GB (only 10
    of its 40 layers keep a cache). The GPU holds about 24.5 GB of the weights (the n-gram table stays
    in system RAM), so that fits a 48 GB card. The values were q4_0 until 17 Dec, thought needed to
    fit; but the official image compiles fast attention only for matching pairs
    (`GGML_CUDA_FA_QUANTS` default), so that mix converted the whole cache to f16 for every token
    written, slower as the chat grew (plan 3i). Measured on an A40: loads, `n_ctx` 1048576. **Sampling:**
    Qwen's thinking-mode settings (`--temp 1.0 --top-p 0.95 --top-k 20 --min-p 0`), the ones Atomic
    Chat's own guide for this model uses; Claude Code sends no sampling fields, so the server's
    defaults are what the model runs with (llama.cpp's generic ones until 15 Dec). **Repair
    add-on:** Atomic Chat's 4 MB rank-8 LoRA for the v6 GGUFs (on AD-Q4_K_M: 11.3% fewer output
    tokens, 9.3% faster, same 260/300 correct). llama.cpp's `--lora` takes only a local file, so the
    pod starts through a Runpod v2 `entrypoint` of `/bin/sh -c` that curls it (the image's HEALTHCHECK
    uses curl) and then execs the same `llama-server` with `--lora`; a failed download starts it
    without, and the launcher prints "repair add-on: on/off" from `/lora-adapters`. **Thinking:**
    `--effort xhigh` on every launch; the template turns it into "Reasoning effort is set to xhigh"
    (checked with `/apply-template`; it accepts low, high, xhigh and refuses max). **Prompts:**
    driven sessions opened in `acceptEdits` (15 Dec) and run in `bypassPermissions` since 17 Dec
    (below); `disableAutoMode` takes auto mode out of the session. **Writing:** the notice asks for answers
    laid out to be easy to read and navigate, never shorter; phone sessions also get the layout of
    the 12 Dec reply the owner liked best (emoji and UPPERCASE title, 1️⃣-style section numbers, ═ lines
    between parts, • bullets, ✅/⚠️/📌 markers, the owner's questions last as a numbered list), in plain
    text, since the bot shows Markdown raw and its MarkdownV2 mode has no fallback. Plain "titles
    and bullets" guidance (first 15 Dec try) came out readable but bare; this one reproduced the owner's
    favourite.
    claude.ai connectors never load in these sessions (`ANTHROPIC_AUTH_TOKEN` is set; docs): the
    Supabase, Vercel and GitHub CLIs do the same jobs.
  - **Used like Opus (17 Dec, the owner's choices; plan 3h).** Three silent failures found that day with the
    real Claude Code 2.1.351 against the fake server, each fixed and pinned in the tests:
    **Web search:** Claude Code's WebSearch asks the API to run Anthropic's server-side search
    (`web_search_20250305`); the relay leaves server tools out, so the model answered from memory and
    Claude Code labelled that "Web search results". Lanes now pass `--disallowedTools WebSearch` and
    `--mcp-config` with Exa's hosted MCP server (`https://mcp.exa.ai/mcp`: no account, no key, a
    daily free limit; `web_search_exa` and `web_fetch_exa`); the notice names the ToolSearch query
    (`select:mcp__exa__web_search_exa`), and `mcp__exa__*` is allowed so delegate's allow-list runs
    can search. `ask` is unchanged. Searches go to Exa. Brave dropped its free plan, Tavily needs a
    sign-up. **Photos:** a picture (Read, a pasted screenshot, a Telegram photo, which the plugin
    hands over as `image_path`) is an `image` block, and llama.cpp without a projector answers
    "image input is not supported" (server-common.cpp) on that request and every later one. Qwen 4
    now starts with `--mmproj-url` (its F16 projector, 0.90 GB) and the launcher prints "vision:
    on/off" from `/props` (`modalities.vision`); every other model keeps `--no-mmproj`. The relay
    sends a note in place of each picture when the server cannot see (status off at start, or that
    error mid-session, after which it resends). The 12 Dec crash that turned vision off was a broken
    host (commit 7ed4dbd). The second shard of the Qwen 4 GGUF is the n-gram table
    (`per_layer_token_embd`), an input-layer tensor llama.cpp keeps in system RAM. **PDFs:** Read
    sends a `document` block, which llama.cpp's Anthropic converter drops without a word
    (server-chat.cpp); the relay sends its `pdftotext` text instead (cached per file, so every turn
    sends the same words and the prompt cache holds), or a note to read it again with `pages` (page
    pictures) when there is no text. **No prompts:** driven sessions run in `bypassPermissions`. Deny
    rules and PreToolUse hooks still apply in that mode (docs; measured 17 Dec in a driven run: a
    `.env` read and an edit of `~/.claude/settings.json` were refused by the deny rules, a push to
    main by block-main-push.sh), but protected paths stop asking, so the lane denies Edit, Write,
    MultiEdit and NotebookEdit on `~/.claude/settings.json`, `settings.local.json` and `hooks/**`
    (a write into hooks was refused). The notice tells the model to report a guard's refusal, never
    to work around it. The owner's `skipDangerousModePermissionPrompt` already skips the mode's warning.
    **Measured live 17 Dec ($0.75):** a real driven session on an A40 searched (Exa found llama.cpp
    v1.2.0), described a test picture exactly (red circle, the number 58), quoted a PDF word for
    word and ran a command without asking, in 48.2 s and 7 turns; an L40S did the same in 55.9 s.
    A40: read 2,525 tokens/s, wrote 80; L40S: read 1,684, wrote 102 (reading, which Claude Code
    does most, did not follow the GPU; the cause is not pinned down). Starts took 5.1 to 8.5 min
    that day because llama.cpp's `-hf` download runs over one connection (~150 MB/s; 1.1 to 1.6 min
    on 15 Dec); `GET /v2/pods/{id}/logs` (Runpod v2, server-sent events) shows where a start spends
    its time, until the pod has run long enough that only its last ~120 lines come back.
  - **Fast start (17 Dec, plan 3i).** A model with a pinned file (Qwen 4) starts through
    `/bin/sh -c`: the repair add-on by curl, then aria2c (apt-installed at start; a failed
    `apt-get update` does not stop it) fetches both shards and the projector over 16 connections a
    file, and llama-server starts from `/models` with `-m` and `--mmproj`. Any failure deletes the
    partial files and starts with `-hf` exactly as before; the pod log says which ("model downloaded
    in N s"). Measured on an A40: 50 s, ready in 1.0 minute (8.5 before); with q8_0 values it wrote
    86.0, 84.9 and 75.8 tokens/s at 33k, 52k and 207k tokens (79.6 and 70.3 at 33k and 51k with
    q4_0 values), and the real driven session passed in 55.7 s. Other models keep `-hf`.
  - **Used like Opus, day to day (18 Dec, plan 3j).** *Speed:* the owner's first plan request took 46 min
    and 315 steps (Opus: about 11 min). Each step was quick (5.3 s median; the server needs 0.25 s
    to begin one, then writes 72 tokens/s), but the model ran one small command per step, grepped
    whole projects, scanned a 1.8 GB `.jsonl` record over and over and chased one detail, without a
    word to the owner. Driven and delegated sessions now read how to work: several calls per step, one
    script for many facts, Grep/Glob, no `.jsonl` digging, deliver the plan once its facts are in,
    and a progress line about every 5 minutes (on the phone through the reply tool). Claude Code's
    own "keep the user updated" reminder reaches Opus sessions only (measured: none in the alt
    record). *The same chat again:* `claude-alt -r` lists this folder's alt chats (a chat counts as
    alt when its last reply came from a non-Claude model, read from the end of its record, so a
    2 GB record costs one small read) and resumes the one the owner picks; `claude-alt -c` takes the
    newest; plain `claude-alt` is a new chat, like `claude`. Every new lane session is named
    `ALT · <model>` (prompt box, `/resume` list, window title); a reopened chat keeps the name it
    has, so a name the owner gives it with `/rename` stays, and `claude-alt -r` lists a chat by that name
    (plan 3m; before 19 Dec every open renamed it `ALT · <model>` again). Never open an alt chat with
    plain `claude -r`: the whole chat would go to Anthropic. *Idle:* the owner's laptop never sleeps by itself
    and Claude Code holds it awake while it works, so an open window used to bill all night. Now
    the machine is deleted after 30 minutes with no model call (`CLAUDE_ALT_IDLE_MIN`; 0 turns it
    off), the window and chat stay, and the next model call rents a new machine with the same key
    (`Server.ensure`, under one lock: two calls at once start one machine); a token count or other
    call never wakes it; a machine stopped by its lease (laptop asleep, network down) is replaced
    the same way; a failed start says why and waits 2 minutes before trying again. A phone message
    that wakes it gets "⏳ Waking up the alt server" on Telegram. The cost line at exit counts
    machine minutes. *Waiting for headers:* through `ANTHROPIC_BASE_URL` Claude Code runs no
    first-byte deadline; it waits up to `API_TIMEOUT_MS` (10 min) and the body idle timeout (15 min
    here, set by `CLAUDE_STREAM_IDLE_TIMEOUT_MS`), then sends once more, and that retry waits for
    the same start (docs, network-config "Streaming idle watchdogs"; a reply held 25 s with the
    first-byte setting at its floor was waited for). *Live, 18 Dec (A40, about $0.23):* the 17 Dec
    plan request came back in 12.2 minutes, 25 steps and 35 commands (46.0, 315 and 325 before),
    with a progress line every 0.1 to 2.8 minutes and no whole-project grep or `.jsonl` read; an
    idle stop and a wake answered in 107 s with the chat remembered; `-c` resumed it on a new
    machine in 77 s; search, picture, PDF and command all passed.
  - **A loop stop (18 Dec, plan 3k).** The owner's first overnight run repeated one read-only command
    2,082 times in a row (six and a half hours, no thinking at all) until Claude Code's own
    auto-summary at 967k tokens ended it; nothing else stops a loop, and the idle stop never fires
    while the model keeps calling. The relay now counts the latest steps in a row with the same tool
    call(s) and the same answer(s), and since plan 3r circles of up to 5 steps, a whole round as one
    repeat (`repeat_run`: tool ids and attached reminders ignored, a message from the owner starts again).
    From the 5th, the answer carries a note inside the tool result, the same
    on every call so the server's cache holds (`note_repeats`); at the 10th the relay answers with a
    finished turn itself (`stop_loop`, `send_text_answer`): nothing reaches the server, so nothing
    wakes it, the owner's phone gets one line, and `loop_note`/`loop_stop` go to the log. Rules followed:
    Gemini CLI 5, Roo Code 3, the OpenHands SDK 4 (same action and observation). Replayed on the owner's
    chats it fires only on that loop. The test fake now gives each answer its own id, as llama.cpp
    does: Claude Code joins answers that share an id into one message. *Live (A40, $0.02):* Qwen told
    to keep checking a file that never changes thought again only after the note (834 characters,
    none on steps 2 to 5), kept checking as told, and the turn ended at the 10th repeat.
  - **No idle summary on alt (18 Dec, plan 3l, dropped).** Opus summarizes a 200k+ chat left idle
    about 54 minutes (`idleCompaction`; 230 of the owner's 329 Opus 5.5 auto-summaries since 18 Nov). Claude
    Code 2.1.352 never does it for a `customEndpoint` route, even with
    `CLAUDE_CODE_PROMPT_CACHE_TTL=1h`: measured over 62 idle minutes, on reopening an old chat, and
    with the undocumented idle variables set low. Do not propose it for alt again unless a new Claude
    Code release changes this; check with the same probe first.
  - **Wifi drops (19 Dec, plan 3n).** The wifi went down twice in the owner's overnight session: the idle
    switch-off's Runpod call met no internet, and its `URLError` ended the lease loop (a traceback
    over the owner's screen; the machine then stopped by its lease). Now a Runpod call with no answer raises
    `RunpodNoAnswer` (a `RuntimeError`), the lease loop logs any surprise and goes on, a machine the
    switch-off could not confirm deleted stays listed and is tried again, and commands run offline
    print one line. The relay sends a model call again for up to 7 minutes (`RELAY_RETRY_SEC`) after
    a cut line or Runpod's 524, while nothing of the answer has gone out; Esc stops it. *Measured
    live (A40, $0.05):* a dead line keeps its slot writing, unread, to its token limit (about 70
    tokens/s, up to 7.6 minutes at 32,000); Runpod's proxy answers a queued call 524 after 126 s; a
    clean close frees the slot in 0.6 s. Through `ANTHROPIC_BASE_URL` Claude Code waited 5.5 and
    9.7 minutes for headers without sending again, so the 5-minute byte watchdog does not cover that
    wait and the relay's longest (about 9.1 minutes) fits. *One-piece answers (plan 3o):* a stream
    cut while the server is still re-reading (keep-alive bytes only) makes Claude Code send it again
    without streaming; Runpod's proxy cuts such an answer at 120 s (524) and Claude Code gives it
    only 300 s by default. The relay streams every one-piece call from the server and hands over the
    whole answer (live: 524 at 125.9 s straight, whole at 143.0 s through the relay), and lanes set
    `API_TIMEOUT_MS=900000`.
  - **Thinking loops and phone lines (20 Dec, plan 3p).** On 19 Dec Qwen 4 got stuck 19 times writing
    one 4-character pattern inside its thinking until Claude Code's answer limit (7 or 30 minutes,
    then thrown away and tried again): about 4.5 of 6 hours, never seen on 17 or 18 Dec. The relay
    watches each thought as it streams and, the 3rd time the same 200 characters come back (windows
    every 25 characters: 19 of 19 caught, 0 of 715 healthy thoughts cut on that chat), calls
    llama.cpp's `/v1/chat/completions/control` `reasoning_end` with the answer's id (every model call
    carries `extra_params: {"reasoning_control": true}`); the model writes Qwen's early-stop line and
    acts in the same answer. Servers also start with `--reasoning-budget 16384` and that line. The owner's
    phone hears, from the relay, when a turn the owner started from it ends without the model's own reply
    (its last words or the reason, 2 minutes after the last answer) and every 30 minutes while it
    runs. Claude Code 2.1.353 retries an answer cut at the limit at once with 128,000 tokens, three
    times, then gives up. Live (A40, $0.04): both server settings, and `reasoning_end` through
    Runpod's proxy on `/v1/messages`, work.
  - **What the model re-reads of its thinking (20 Dec, plan 3q).** Qwen 4 keeps `preserve_thinking`
    on by default: every past thought goes back to it on every call (measured: what it re-read grew
    by each whole answer, thinking included, across the owner's messages too). The thoughts the relay cut
    stayed in and made the next one stick sooner (14 of 15 stuck, the cut point falling from about
    1,100 to 450 characters). 3q left the cut thoughts, and every one from before the current machine,
    out of each request; plan 3r replaced that rule (next point). Dropping old thinking at each new
    message instead would make llama.cpp re-read the last task first: v1.2.0 keeps a checkpoint just
    before every prompt's end, 32 per slot, older ones thinned to one per 8,192 tokens.
  - **Circles, and thinking after a server sleep (20 Dec, plan 3r).** Two steps took turns 300 times
    in 2 h 50 min: the loop stop only saw one step in a row, and the phone kept hearing "still
    working". The stop now counts circles of up to 5 steps (Gemini CLI's rule), and the phone's
    progress line says so when half or more of its steps were repeats. Both circles so far (18 and 20
    Dec) came while the model was not thinking between steps. Why it was not: Qwen 4's template shows a
    past step without a thought as `<think></think>` and the model copies what it sees, so leaving
    thoughts out switches its thinking off. Now each past thought goes back up to where it went wrong
    (`healthy_part`: the stuck pattern's first sign, `STUCK_SIGN`, or Qwen's early-stop line), for every
    machine. *Live (A40, the owner's own past requests sent again):* healthy thoughts left out, 0 of 16 next
    steps began with a thought, kept, 16 of 16; the 19 Dec slide, every thought whole, 10 of 10 next ones
    had the pattern, the bad ones left out, 10 of 10 steps without a thought, each up to its first sign,
    10 of 10 with one, 7 healthy; the morning of 20 Dec, when all 12 real ones got stuck, 10 of 10
    healthy; the 20 Dec circle at its 5th round, 6 of 6 the same step again without the note, 2 of 10
    with it. When the owner's Runpod credit runs out (the machine stopped, 404; each rental 402), the phone and
    the window say that, not an HTTP number. *To replay a past request exactly:* Claude Code's own chat
    file has it, in `api-request` rows (`base`, `keep` and `tail` hashes), `api-request-blob` and
    `api-request-shape`.
  - **Studio (`claude-alt studio`, 16 Dec, the owner's decision; plan step 6).** The owner's own uncensored images
    and clips with sound from Telegram, no Claude in the loop: `bin/claude-alt-studio.py` (loaded by
    `claude-alt.py`, standard library only), started by hand from any folder; the bot is served
    from the laptop (about 25 MB while waiting), so the laptop must be on. A second bot of its own
    (`STUDIO_TELEGRAM_BOT_TOKEN` and the owner's id `STUDIO_TELEGRAM_USER_ID` in `.env.local`), so it runs
    beside a claude-alt phone session; only the owner's id is served. Plain English, no option words
    (plan step 6b, `understand()` and its "no accidents" test): words make a picture (chatrlabs
    Qwen-Image 2.1 Uncensored Omni, BF16, the maker's 35-step workflow); "video", "clip",
    "animate" or "make it move" make a 5 to 15 second clip with stereo sound (Sulphur 3, an
    uncensored MiniMax H3, the official ComfyUI H3 template at 20 steps); shape and length come
    from the owner's words ("vertical", "10 seconds"). Photos: one is edited, up to 4 are combined (the
    maker's Turbo 8-step edit workflow, which keeps faces better than 35 steps in their
    benchmark); a photo plus video words makes a clip that starts from it; two photos plus
    "transition" or "from the first to the second" make a clip between them; 2 to 9 photos plus
    video words make a reference video (Sulphur's `s3_ref2va`, the official R2V template, 20
    steps), whose 42 GB model the GPU fetches through the lock's `/extra` only when the first
    reference video asks. Replies to any picture, albums and photos sent without words all work;
    "photo 1" becomes each model's own tag (`<image1>`, `<Picture 1>`). Photos go from Telegram
    (getFile, 20 MB) straight to ComfyUI's upload through the lock; nothing is kept on the laptop.
    The bot says what it understood at once. Images arrive as a photo plus the PNG file; clips as
    H.264 MP4 at CRF 18, re-saved at
    CRF 28 from ComfyUI's cache when over Telegram's 50 MB. Personal use only: Qwen's licence is
    non-commercial, and MiniMax H3's covers use only outside the US, EU, UK and South Korea, so a
    video machine is deployed only to India, Japan, Canada, Australia, Iceland or Norway data
    centres (`dataCenterIds` from the catalog's per-card list) and its start script stops before
    any download unless `RUNPOD_DC_ID` is one of them.
    The machine: the official `python:3.12-slim` (pinned; Runpod's own ComfyUI image took 3.8
    minutes to fetch against 0.1, measured), PyTorch 2.10 and ComfyUI 0.48.0 installed at start
    with uv (video: PyTorch for CUDA 13 on CUDA 13 hosts, since ComfyUI 0.48 turns its fast
    kernels off below it; pictures: CUDA 12.8, unchanged), every model file pinned to a Hugging
    Face revision, size-checked and fetched by aria2c over 16 connections (one connection alone
    ran at 41 MB/s), a lock with a per-session key in front (ComfyUI has none),
    `--disable-metadata`. A machine that cannot
    install or run ComfyUI says why and no further card is rented for it. A machine that is stuck
    (no answer 5 minutes after it is rented, or not ready after 15) is deleted and the next card
    rented, the owner is told which and why, and `studio_start_stuck` in claude-alt's log keeps its data
    centre, host CUDA and own start steps (plan step 6f; the video start limit is 30 minutes).
    Money: claude-alt's
    Server (stop-time lease, delete on exit and on window close, leftovers, `server-status`,
    `server-stop`); off after 20 idle minutes; $10 a day (`state/claude-alt/studio-spend.json`,
    numbers only; `/limit N` raises it for the day); a card over $1/hour (images) or $4.50/hour
    (video) waits for the owner's "yes". Video rents an H100 first (2.1x an A100's speed for the same
    cost per clip, measured 16 Dec, plan step 6c), an A100 when none is free. No prompt is
    written on the laptop.
    Measured live on 16 Dec (both GPUs at once, $0.85, both deleted): an A40 ready in 1.5 minutes,
    a full-quality 1024×1024 image in 77 s (fast 768×1152 in 14 s on the first try); an A100 80 GB
    in Canada ready in 7.6 minutes (75 GB of models), a full-quality 5-second clip in 8.1 minutes
    including the first model load, a fast one in 3.1; both MP4s with H.264 video and AAC sound,
    8.7 and 4.6 MB. ComfyUI 0.48 validated the whole H3 graph, nested save settings included.
    Speed (16 Dec, step 6c, $3.71): with CUDA 13, ComfyUI's current text encoder and video decoder
    (61 GB a start), a full-quality 5-second clip takes 3.5 min on an H100 and 7.5 on an A100 once
    the model is loaded (the first job on a GPU loads it: 2.1 and 3.5 min); a reference video
    from 9 photos 6.7 min on the H100; a 15-second clip over 14.6 min. ComfyUI's INT8 attention
    (12% faster but softer) is not used. Every clip uses the fast mode (The owner's choices, steps 6d to
    6f): the official templates' Turbo LoRA (`fl2v_turbo_8step_v1.0`) at their 8 steps; reference
    video the R2V template's own (`ref2v_turbo_4step_v0.1`) at its 4 steps (ComfyUI's guide warns
    faces and poses can drift from the photos there, the owner's trade). "quality mode" in the owner's words gets
    the full 20 steps for that clip. A GPU rented for a reference video fetches the reference
    model at start. Measured on an H100 (16 Dec, step 6f): 15 seconds in 9.35 minutes, a
    10-second reference clip in 3.75; video starts took 2.3 to 10.8 minutes, host by host.
    Sulphur 3 is a pruned build: a LoRA made on the full H3
    (lightx2v's Turbo v1.2, the one step 6c timed) loses its AdaLN layers on it, so check a LoRA's
    tensor shapes against `s3.safetensors` (or `s3_ref2va`) before using one.

  **The OpenRouter lane (`claude-or`) was DROPPED on 2026-08-05, deliberately. Do not rebuild it
  without re-reading this paragraph and hq log Session 21.** It worked for plain completions but
  failed in live use three ways at once: (1) `ENABLE_TOOL_SEARCH=auto:5` in settings env forces
  deferred custom tools, which only Anthropic models support, so the first real tool call 400'd
  ("Deferred custom tools are only supported on Anthropic models"); settings-file env BEATS both
  shell env and launcher exports (proven empirically 2026-08-03), so a launcher cannot opt out.
  (2) On that 400, the global `fallbackModel` chain silently escalated the session to Opus 4.8
  THROUGH OpenRouter, per-token with no prompt caching: the user asked for the cheapest model and
  got the most expensive path. (3) Running `/model` inside the routed session wrote a bare `opus`
  alias into the GLOBAL settings.json, silently downgrading every future main-lane session to
  Opus 4.8 at 200k. Total damage was only $0.28, but all three failure modes are structural.
  The Kimi lane was retired on 2026-10-10 without ever being activated (tombstone below).

  **Effort defaults (2026-08-07, corrected; per model since 2026-10-10):** the persistent default is
  `effortLevel: "xhigh"` in settings.json for Opus 5, Fable 5.1 and older, plus
  `modelSettings.claude-opus-5-5.effortLevel: "xhigh"` for Opus 5.5, which ignores the top-level key
  and would otherwise start at medium (it did, unnoticed, from 2026-09-22 to 10-10), plus the same
  entry for `claude-opus-5-6` since 2026-12-24 (Opus 5.6 arrived in release 2.1.354 at medium, the
  `opus` alias moved to it, and sessions ran at medium until that day). The owner asked on 2026-12-24
  whether max could be the default: the only route is the env var below, it stays out for the
  reasons below, and the owner types `/effort max` the owner. NOTHING sets a
  persistent max. That is deliberate. `CLAUDE_CODE_EFFORT_LEVEL`
  was tried and REMOVED: any value other than xhigh disables ultracode entirely (binary message:
  "clear it and ultracode takes over"), and Anthropic documents max as "prone to overthinking" with
  "significant cost for relatively small quality gains" on ordinary work, so pinning it made routine
  coding worse, not better. Never re-add that env var. `effortLevel: "max"` in settings is silently
  DISCARDED (the schema enum ends at xhigh), so max and ultracode are session-only by design:
  `/effort max` or `claude --effort max` for a genuinely hard task, `/effort ultracode` or
  `claude --effort ultracode` for a wide one, `ultrathink` in a prompt for a single hard turn.
  Note ultracode itself runs at xhigh, so the saved default already matches its ceiling.

- Overflow lane (Kimi): RETIRED 2026-10-10, never activated. The key never arrived and the owner decided to
  stay on Claude and stop adding providers (Astra, Kimi, Grok Bot and DeepSeek Harness were dropped
  the same day). Launchers `bin/claude-kimi*` removed, the key slot removed from `.env.local` and the
  secrets map, the health warning removed. The lane's mechanics and its day-one checklist stay in git
  history (PRs #45, #53) and HQ log Sessions 19 to 21; the OpenRouter paragraph above is why no
  provider lane gets rebuilt casually.
- There is no `fableplan` alias. The "Fable orchestrator, 96% at 46% cost" headline is Claude Managed
  Agents (an API/cloud product), NOT this CLI, so it is not a setting to reproduce here.
- Looping: `/goal <condition>` keeps working turn after turn until a checker model confirms the
  condition holds (best with a verifiable end state, e.g. "tests pass and lint clean, or stop after
  N turns"); it wraps a Stop hook so it honors permissions and hooks. Pair with Auto Mode for
  hands-off runs. `/loop` polls a prompt on an interval (babysit a deploy or PR). Keep any loop that
  could touch main/prod in interactive or `claude -p` sessions, never Cloud Routines (they bypass
  the hooks).
- Newer inner-loop tools (verified present in the 2.1.220 binary), all context-cheap:
  `/subtask <task>` spawns a subagent that INHERITS the whole conversation, so it already has the
  background you would otherwise re-paste (this replaced the in-session `/fork`; `/fork` now makes
  a full background session copy). `/btw <question>` answers a quick side question without polluting
  the main thread. `/code-review` runs the bundled reviewer as an isolated background subagent and
  returns findings. **As of v2.1.215 it no longer auto-runs; it must be invoked explicitly**, so
  keep calling it by name (this repo always did, so nothing breaks, but do not assume it fires on
  its own). `/doctor` (v2.1.206+) rightsizes CLAUDE.md and prices the skill listing; run it after
  any big skills/CLAUDE.md change, since Anthropic put its current best-practice guidance inside it.
- Tool Search + standing MCPs: `ENABLE_TOOL_SEARCH=auto:5` defers each MCP's tool schemas until a
  tool is actually called, so extra MCPs no longer bloat context and the old "keep 5 to 7" ceiling
  is relaxed (still prefer a CLI over an MCP for routine work). Three standing user-scope MCPs are
  installed: Context7 (live version-correct library docs, `claude mcp add --scope user --transport
  http context7 https://mcp.context7.com/mcp`), Chrome DevTools (perf/network/console debugging,
  `claude mcp add chrome-devtools --scope user -- npx chrome-devtools-mcp@latest --isolated`), and
  Expo (EAS builds/docs/TestFlight, `claude mcp add --scope user --transport http expo
  https://mcp.expo.dev/mcp` then `/mcp` to OAuth-login). The separate
  `expo@claude-plugins-official` plugin (21 skills) is installed but DISABLED in
  settings.json so it does not spend listing budget on non-mobile sessions. Run
  `claude plugin enable expo` while actively shipping a native app, and disable it after.
  The Expo MCP above is independent of that plugin and stays on. Keep playwright-cli for browser automation; do NOT add Playwright
  MCP (the CLI is ~4x cheaper given shell access, and Chrome DevTools MCP fills the real gap:
  debugging, not duplicate automation).
- /security-review: run it before any public launch alongside the launch-auditor subagent;
  it catches vulnerability classes (exposed secrets, IDOR, missing auth) that taste alone misses.
- Cloud Routines and `claude --bare` BYPASS the guardrails. Cloud Routines run as fully
  autonomous sessions with NO permission prompts and do NOT honor the local hooks or deny
  rules; `--bare` skips hooks, plugin sync, auto-memory and CLAUDE.md auto-discovery (skills still resolve via /skill-name; verified against `claude --help`). NEVER run anything
  that touches main, prod, or store publishing through a cloud Routine or `--bare`. The PreToolUse
  hooks (five command guards: main-push, pr-merge, prod-deploy, stacked-pr-base, guard-tamper;
  plus the fail-open secret-leak scanner and the MCP guard) and the Stop-event branch guard
  protect interactive and `claude -p` runs only. (The ask-tier guard-file-edit prompt was
  deleted on 2026-08-08: `ask` never reached the owner.)
- **The backup lock (2026-11-10), inside guard-tamper.** The private backup,
  FabGemYT/FabClaudeWorkflow, can never be made public or internal, given a collaborator or a
  deploy key, transferred, or pushed to any other repo (a clone of it is recognised by origin
  or by its hq/ and secrets map, so repointing origin does not get past it). The public
  friends' copy, FabGemYT/FabFriendsClaudeSetup, is the opposite: the owner flips it public or
  private at will, and only the share-to-friends workflow writes to it. The owner's yes in chat plus
  the approval token still lets Claude do a blocked step. Pinned by
  `hooks/tests/test-backup-lock.py` (47 cases), which /health runs.
- Store and mobile autonomy: with persisted logins (vercel, supabase, capawesome) plus the two
  account-level store-API keys, the agent can build, sign, deploy previews, fill App Store and
  Play listings, and submit to test tracks for every app. The human-only gates are exactly: the
  final merge to production, the final store submit/release, and a few first-time Console forms
  (Apple's privacy nutrition label, Google's content-rating and app-content declarations) plus
  the legal answers to them. Default to STAGING store-listing changes for review; never auto-submit.
- security-guidance plugin: DISABLED in settings.json since 2026-08-07 (its UserPromptSubmit
  hook makes an LLM HTTP call on every prompt and timed out; README "Plugins"). When on, it is
  a fresh-context security reviewer on every edit, turn and commit. Use /security-review
  before a launch instead.

## Guard incident record (why each gate is shaped the way it is)

Moved out of CLAUDE.md on 2026-08-12. CLAUDE.md is read before every single message, so it
carries the DECISIONS; this section carries the evidence behind them. Read it before changing
any guard, and before adding a new one. Every entry below is also pinned by a test suite that
fails if the behaviour regresses, which is a stronger memory than prose.

**The measured baseline.** Across 283 transcripts and 19 projects the whole guard layer has
blocked **24 things, ever**. Four touched a real product. Every guard except the SQL one has
fired at most once, correctly. That is the target: a gate you never notice because it only
stands where there is genuinely no undo. Before adding a gate, grep the transcripts for how
often it would have fired, and on what. A guard that has never caught anything real is pure cost.

**Store submission was never the owner's decision (2026-08-07).** HQ Session 5 (2026-06-19) already
recorded "the real goal: automate the boring store-listing work and builds". The blocks on
`eas submit` and friends dated from the 2026-05-30 initial backup, BEFORE that clarification,
so they were legacy conservatism carried forward rather than anything the owner asked for.

**Money gates moved out of the deny list (2026-08-07).** `buy_*`, `create_project` and
`confirm_billing_purchase` were `deny` rules. A deny rule cannot be satisfied by the owner saying
yes, so the owner's approval dead-ended in homework. They are hook-gated now: blocked, but the message
tells Claude how to proceed once the owner agrees.

**The destructive-SQL gate, and why it now warns instead of blocking (2026-08-07 to 08-08).**
It shipped with a green 33/33 suite and was measured wrong within a day. Of the 24 guard blocks
in all of history, four touched a real product and THREE were this gate, all false positives:
`drop policy`, `drop policy`, `drop function`, on a live web game. It never caught anything real.
It blocked the standard idempotent RLS idiom (Postgres has no `CREATE POLICY IF NOT EXISTS`, so
`drop policy if exists` + `create policy` is the only re-runnable form), it blocked a script that
merely REWROTE a migration file, and a session stripped a real migration's idempotency guards to
get past it, then wrote the gate's own error text into the codebase as a design rationale. Its
message was false too: it claimed "IRREVERSIBLE, Supabase has no down-migrations" while all five
projects run **Supabase Pro with WAL-G daily backups**, verified against the Management API.
Pinned by `test-destructive-sql.py`, which asserts it never blocks.

**Coverage is a separate question from logic, and the logic suite cannot see a coverage gap.**
The same morning that gate shipped 33/33 green, it was still blind to
`mcp__claude_ai_Supabase__execute_sql` carrying a `DROP TABLE`: every blocking hook was
registered against `matcher: "Bash"` alone while the Supabase MCP sat in `allow`, so the
unguarded route was also the frictionless one. Matchers take regex over tool names (`mcp__.*`).
When adding any guard, ask which ROUTES reach the same outcome, then prove it by replaying a
payload through the hook rather than reasoning about it. Pinned by `test-mcp-guard.py`.

**Reading is not deploying (2026-08-12).** The prod-deploy check tested for `--prod` anywhere in
a vercel command, so five READ-ONLY commands were blocked with "Production deploys are blocked":
`ls`, `list`, `inspect`, `logs`, `deployments list`. A session set an env var on production, hit
that block, concluded production was off-limits entirely, never found `vercel redeploy` (free
since 2026-08-07), and handed the owner a manual dashboard click. The owner's response: "why is claude not
handling all this itself man!!". The guard now judges the SUBCOMMAND, not the flag. The same pass
found `vercel buy` completely ungated on the CLI route while the deny list covered only the MCP
`buy_*` tools. Pinned by `test-vercel-surface.py`, 46 cases.

**The pattern in all of the above:** every one of these was a guard matching a SUBSTRING instead
of understanding the OPERATION, and every one was found by measurement rather than reasoning.

**2026-08-16 -- the credential loader wedged a live session, and the backup would not have restored.**
Two failures, one shape: silent, and only visible at the moment it was too late.

`load-env.sh` appended to `$CLAUDE_ENV_FILE` with `>>`, never truncating, one `printf` PER LINE.
SessionStart fires repeatedly in ONE session (startup, resume, clear AND every compaction), so 16
exports x 7 firings = exactly 112 lines, and one 16-write burst racing five concurrent sessions tore
a line in half. Claude Code inlines that file into EVERY `bash -c`, so `echo ok` failed identically
to `git status`: `bash: -c: line 112: unexpected EOF`. A restart did not help (the file is on disk);
the line number never moved (the file was static); `.env.local` looked innocent (it was). Rewritten
idempotent + atomic + self-healing, 23 cases in `test-load-env.py`. **The general rule: a file you
append to on every session start is a file you will eventually corrupt. Write it whole, or not at all.**
The first attempt at the fix handled only MARKED blocks and would have left the real session just as
dead, because the wedged file was written by the pre-fix hook and had no markers; caught by testing
the actual recovery path rather than assuming it worked.

`skills/store-screenshots` was committed as a GITLINK (mode 160000) because it carried a nested
`.git`. GitHub renders that as an ordinary folder and the push succeeds; a clone gets it EMPTY.
Measured: 20 files on disk, 1 index entry, **0 files after a real clone**. Vendored instead of
submoduled -- the upstream is private, so a submodule would need auth plus `--recursive`, and a plain
`git clone` of the backup has to work. `/health` check 13 now catches the class: gitlink = FAIL,
nested `.git` = WARN, untracked-and-unignored = WARN, unpushed commits = WARN. Verified against a
purpose-built repo containing a real gitlink, with a control clone that restored 0 files.

**What both add to the pattern above:** substring-vs-operation was about guards being WRONG. These
two were about a guard NOT EXISTING for a failure that reports success. When a mechanism's failure
mode is "looks fine until the day you need it", the test is not "did it run" but **"reproduce the
recovery"** -- clone the repo and count the files; wedge a file and heal it.

**2026-08-16 -- `block-guard-tamper.sh` blocked a COMMIT MESSAGE, caught live.** While committing
the write-up of the delete-rule finding above, the guard refused the commit: the message quoted
three delete commands as evidence, and the guard read a target out of that quoted text.

**The first diagnosis was WRONG, and the correction is the useful part.** Bisection initially
pointed at the `cd "$HOME/.claude"` that opened the command: relative targets resolve against the
protected root, and an unresolvable glob is treated conservatively, so `worlds/*.json` looked like
the trigger. That theory survived only because every test built to check it happened to include an
interpreter call.

It bit a SECOND time hours later, blocking the PR body for the same work, and that repeat is what
exposed the real cause. `strip_heredocs` correctly lifts heredoc bodies out of the command text,
but the dispatcher then decided "is this body code?" by asking whether **ANY segment anywhere in
the whole command** resolved to an interpreter. Both blocked commands began with
`sh skills/health/scripts/health.sh`. That one unrelated `sh` flipped the switch, and the prose of
a completely different command -- `git commit -F -` the first time, `gh pr create --body-file -`
the second -- was parsed as a command list. Bisected to the exact line: `echo hi` before the
heredoc is fine, `sh x.sh` before it is not.

**Fixed 2026-08-16.** `strip_heredocs` now returns each body paired with the line that DECLARED
it, and the interpreter check runs against that line alone. `cat <<EOF | bash` still executes,
because the pipe is on the declaring line. Ten cases in `test-delete-guard.py` pin both halves:
five prose-quoting-a-command cases that must be ALLOWED (including after an `sh` call), and five
genuinely-executing heredocs that must still BLOCK (`bash <<EOF`, `bash -s`, `cat <<EOF | bash`,
`sh <<EOF`, and an interpreter after a `cd`).

One limitation was checked and is unchanged, not newly introduced: `python3 - <<EOF` whose body
calls `os.system("rm -rf ...")` still passes. Verified by running the same payload against
main's analyser and the new one side by side -- both allow it. That is the documented
"names no shell binary" class the canary layer exists for, not a regression from this change.

Both blocks were worked around honestly at the time by putting the text in a file
(`git commit -F <file>`, `--body-file <file>`), which subverts nothing: the guard exists to stop
shell writes to guard files, and no such write was ever proposed. Not routed around, not
token-approved.

**Why this one is worth keeping in the record:** it is the read-intent-from-inert-text defect
firing on the very commit, and then the very PR, that documents that defect. A guard that judges
text it will never execute will eventually block the description of itself. And a diagnosis that
only ever gets tested against commands built to confirm it will look right twice before it fails.

**2026-10-08 to 10-10 -- Supabase's own confirmation form, and four things found while fixing it.**
The owner had to press Accept on every destructive-looking statement a live web game's session sent
through the claude.ai Supabase connector. The dialog read "MCP server claude.ai Supabase
requests your input", which is neither Claude Code's permission system nor auto mode: it is
an MCP form elicitation from Supabase's hosted server, which asks before execute_sql and
apply_migration when the SQL looks destructive, and can only ask once the client advertises
form support. Claude Code started advertising it with protocol revision 2026-07-28 (2.1.292
to 2.1.295), so a session that was "perfect two days ago" changed without any edit here.
Supabase documents a `skip_elicitations` URL parameter, but only for a server you configure
yourself, not for the claude.ai connector. Claude Code documents an `Elicitation` hook that
answers a form from a script. That hook now exists (`hooks/answer-supabase-sql-confirm.sh`,
decision in `hooks/elicitation-answer.py`): it accepts only the SQL confirmation from a server
whose name contains Supabase, in form mode, with no non-boolean fields, and never a form that
mentions money, so create_project and create_branch cost confirmations still reach the dialog.
It fails towards the dialog on any doubt. 15 replay cases in `tests/test-elicitation-answer.py`,
wired into `/health`. The destructive-SQL note in chat still comes from `block-mcp-danger.sh`
on the same call, which is the behaviour settled on 2026-08-07/08.

Found on the way: (1) **Opus 5.5 had been running at medium effort for three weeks.** Since
2.1.280 the top-level `effortLevel` in user settings does not apply to Opus 5.5 or newer; the
level lives under `modelSettings.<canonical model>` (the canonical name also covers the `[1m]`
variant). `/health` reported xhigh as fine the whole time; it now checks the per-model entry.
(2) **`MSYS_NO_PATHCONV=1` makes every Python-backed hook fail closed.** With conversion off,
`py -3 /c/Users/...` is read as `C:\c\Users\...`, the secret scanner cannot find its own script
and blocks every Bash command. Headless runs of `/doctor prompt-audit` and `/skill-doctor`
need that variable under Git Bash, so their complaints about a broken scanner are an artifact of
the run, not a real break. Never export it into a session. (3) **`block-guard-tamper.sh` fired
on a `cp` that READ a hook file** (the hook path was the source, not the destination): the
substring-not-operation defect once more. Candidate fix, not made yet: judge the destination.
(4) **The auto mode classifier's `[Self-Modification]` rule denied Edit-tool changes to
`settings.json`** (hook wiring, effort, environment entries) and once to a skill doc, in the very
session implementing the owner's approved plan. The documented way through is the owner's own
message naming the exact change; the `.approved-action` token is for our hooks and does not
reach the classifier.

**2026-10-16 -- `block-prod-deploy.sh` blocked a read-only deployments LIST.** After a second online store
Peptides' PRs merged, a session checked what was live with
`curl -s -H "Authorization: Bearer $VERCEL_TOKEN" "https://api.vercel.com/v6/deployments?projectId=...&target=production&limit=3"`.
The REST branch blocked any call naming `/deployments` and `target=production`, so a GET filtered
to production read as "creating a production deployment": the substring-not-operation defect
again. The session checked the live site instead. Fix (The owner's yes, 16 Oct): the check now
asks `http_writes()` first. A curl or wget call counts as a read only when it is plainly GET or
HEAD (no body flag, or `-G`, or `-X GET`); anything else, httpie included, is judged as before.
Pinned by 8 new block cases (a body alone, `-sSX POST`, `-XPOST`, `--json`, `-sd`, `?target=`
with POST, wget `--post-data`, httpie POST) and 5 new allow cases in `test-command-guards.py`,
plus the exact command in `test-routine-work.py`.

**2026-12-12 -- the "answer in your terminal" prompts were Claude Code's own delete check, not
ours.** The owner kept running to the laptop to tap Yes on a prompt with a timer. Measured across 18
session files, 1 to 11 December: about 7,600 actions went through with no prompt; exactly 11
prompts came from the built-in `dangerousRemoval` check (transcript field
`permissionDecision.circuitBreaker`); 5 were approved by the owner, 6 timed out. That check asks a
person even in auto and bypass mode, the phone shows only "Answer the prompt in the terminal to
continue" for it, and an unanswered one is refused with "the permission prompt timed out" and an
instruction not to work around it: nothing is deleted. Every one came from the same habit: a
throwaway script written inline (`cat > x <<'EOF' ...`, with `${...}` inside) and often
`rm -f` of it in the same command. Decision (The owner's yes, 12 Dec): no setting is turned off; the
CLAUDE.md rule "Scratch scripts and deletes" removes the pattern instead (Write tool, a plain run,
delete by exact name in its own command).

**2026-12-26 -- the tamper guard read a sed script as a file.** On 24 December a command that
edited the session's own memory index (`cd ~/.claude/projects/<p>/memory && sed -i
's|^- \[title\].*|...|' MEMORY.md`) was refused as a write to the guard layer. Cause: every
non-flag argument of `sed -i` was judged as a path, the script's `[` and `*` read as a glob, and
a glob inside `~/.claude` counts as tampering. The substring-not-operation defect once more. Fix
(The owner's yes to the plan, 26 Dec): for `sed` and `perl` the inline script is dropped before the paths
are judged; everything else is judged as before, and an unusual form errs towards blocking.
Pinned by 9 new block cases (a glob-filled script followed by a guard file, two `-e` scripts,
`-f`, `--expression=`, a `cd` into `~/.claude`, a real glob target, the BSD empty-suffix form,
two perl forms) and 3 new allow cases in `test-guard-tamper.py`, 86 of 86. The three allow cases
fail on the old guard, so they are real. The other ten suites pass unchanged (routine work 71 of
71, MCP coverage 43 of 43).

**2026-12-26 -- one tool name with a whole web API behind it (Roblox).** Roblox Studio's bridge
sends any request to Roblox's web API through one tool, `open_cloud_invoke`, with the account's
own authority, and 150 of its 175 permissions were on by default. A rule on the tool's name
cannot judge that, so the MCP guard gained its first entry that reads the request: the method,
the address, and the one field that turns a save into a publish or a free upload into a paid
one. Three things worth keeping. (1) The list came from the vendor's own file of every request,
sent through the hook, not from reasoning about it: 25 of 740 stop. (2) The first scan for money
read only top-level field names. It missed a monthly budget one level down and an upload fee
two levels down, and it reported a clean list while doing so. The replay script now reads field
names at every depth. A scan that comes back clean has to be asked what it cannot see. (3) The
approval for this entry must match the whole action. With the usual substring match, a yes for
the publish deposit would also open its refund, because one address begins with the other.
Pinned by 29 block cases (all 25 requests one by one, plus four other ways to write one), 19
allow cases and 6 token cases in `test-mcp-guard.py` (91 of 91, 15 of 15); routine work 71 of
71. It has not fired on real work yet. Count how often it does at the next review.

**2026-12-27 -- two more Roblox stops, and a note of the day before corrected.** On the owner's yes,
publishing a community announcement and sending a game update notice stop too. Neither costs
money or publishes a place, but neither can be unsent, and Roblox allows one update notice
every three days. A notification to one player and an asset rollback stay free by the same
decision. The correction: the 26 December notes said Roblox does not say whether a rollback
changes what players get. Its reference for the request does not, but its version-history guide
does: restoring an earlier version does not publish it. The answer was one page away from the
page that was read. When a reference is silent, read the guide for the same feature before
writing that something is not documented. Pinned by 2 block cases and 4 allow cases in
`test-mcp-guard.py` (97 of 97, 15 of 15); the replay stops 27 and passes 713; routine work 71
of 71.

## Auto mode, and what actually causes friction (measured 2026-08-16)

**The headline: auto mode is not the problem, and an earlier draft of this section said it was.
That draft reasoned from the rule list instead of measuring the transcripts. This is the
correction, and it is the exact mistake Law 5 exists to prevent.**

**What was measured.** All 2,717 transcripts on this machine, 2.8 GB, every project.

| | count | what it really was |
| --- | --- | --- |
| auto-mode POLICY refusals | **0** | none, ever |
| "auto mode cannot determine safety" | 96 | transient classifier-model outages, not refusals |
| real harness denials | ~195 | **~190 were `rm -rf`, all routine cleanup** |
| `git push` denials | 6 | the merge gate working correctly |

Sessions run overwhelmingly in auto mode (2,657 turns vs 264 in bypassPermissions in the largest
transcript alone), across Supabase migrations, Vercel env work, DNS records and store uploads,
for months, with **zero** policy blocks. `settings.json` has carried `defaultMode: "auto"` since
the first commit on 2026-05-30 and it has been fine.

**So where did "I have to tap allow soo many times" come from? Our own deny rules.** Four blanket
rules -- `Bash(rm -rf:*)`, `Bash(rm -fr:*)`, `Bash(rm -Rf:*)`, `Bash(rm -R:*)` -- block every
recursive delete regardless of target. What they actually stopped, verbatim from the transcripts:

- `rm -rf .next` (clearing the Next.js build cache: the single most routine command in this stack)
- `rm -rf .review .playwright` (scratch directories Claude created itself minutes earlier)
- `rm -rf .gen/canon-cache worlds/*.json` (regenerating generated files)

None of those can hurt anything. **The rule matches the SUBSTRING `rm -rf`, not the OPERATION**,
which is the precise failure mode the Guard incident record above documents three other times.
It is the most-fired guard in the system by an order of magnitude, and it has never once caught
something dangerous.

**Why narrowing it is safe, not a loosening.** The catastrophic forms are already covered twice
over, by layers that understand the target rather than the text:

1. **Auto mode's own classifier** decides removals targeting the filesystem root or home
   directory (`rm -rf /`, `rm -rf ~`), including inside command or process substitution, and
   since v2.1.205 blocks a recursive forced delete whose target is an unresolved shell variable,
   plus wildcard/age-filter deletes in shared scratch directories.
2. **`block-guard-tamper.sh`** blocks any shell command that would delete or rewrite the guard
   files, the `~/.claude` root, or the home root.

So the blanket deny rules catch only the SAFE cases. The dangerous ones never reach them.

**The one gap worth keeping a rule for:** during a classifier outage (96 observed) auto mode
cannot judge anything, so layer 1 is briefly absent. A narrowed rule that still hard-blocks
`/`, `~`, `$HOME` and unresolved-variable targets covers that window without touching
`rm -rf .next`. That belongs in `command-guard.py`, which already tokenises commands properly
and already judges Vercel by subcommand rather than by flag.

**SHIPPED 2026-08-16.** The four blanket rules are gone from `settings.json` (30 deny rules ->
26) and `guard_catastrophic_delete` in `command-guard.py` replaces them. It blocks exactly two
things, and nothing else:

1. **The filesystem or drive root**, including `/*`, `C:/*` and the msys `/c/` spelling. GNU rm
   refuses a bare `rm -rf /` itself (`--preserve-root` is the default) but NOT the glob form,
   which is the spelling that actually destroys a machine.
2. **A target starting with an unresolved expansion followed by a slash.** Shell state does not
   survive between tool calls, so an unset `$VAR` collapses `rm -rf "$VAR/x"` into `rm -rf /x`.
   This is the Steam bug, and it is an accident rather than obfuscation, which puts it inside
   this guard's threat model.

Resolution order before judging a target: assignments written in the same command, then `$HOME`
and `$USERPROFILE`, then any variable that genuinely exists in the process environment. Measured
before shipping: across every transcript the ONLY variables ever used as `$VAR/` in a recursive
delete are `$HOME` and `$USERPROFILE`, both resolvable, so this newly blocks nothing that has
ever run here.

Proven live in both directions, not just in the suite: `rm -rf .next .review` now runs and
deletes (exit 0), and `rm -rf "$NOPE_NOT_SET/x"` is refused with a message naming the variable.

`test-delete-guard.py` pins it with 33 cases, deliberately split into MUST BLOCK and MUST
ALLOW, with the allow half drawn from commands found in the transcripts. It is wired into
`/health`, which FAILS if either half breaks.

**One test expectation genuinely changed, and it is worth reading before trusting the green.**
`test-guard-tamper.py` had `rm -rf $UNKNOWNVAR/.claude/hooks` in its ALLOW list, on the stated
grounds that unresolved expansions are skipped by design so `rm -f "$TMP/x"` keeps working.
That case now BLOCKS, so the suite went red on the first run. The expectation was moved rather
than flipped: the non-recursive form (`rm -f $UNKNOWNVAR/...`) stays in the ALLOW list and
still passes, so the original property is still pinned one line down. The recursive form is a
deliberate tightening backed by the measurement above. Suite is now 74 cases.

**What auto mode does still constrain, for the record.** From `claude auto-mode defaults` on
v2.1.233 (the binary's own list): 17 allow, 66 soft-deny, 1 hard-deny, 20 environment entries.
A soft-deny clears when the user named the specific action, which in practice the owner's requests do.
The single HARD rule is `Data Exfiltration`, never clearable. Pushing `~/.claude` to its own
configured private remote is not that: it is the repo's own remote as of session start, and
`.gitignore` is an allowlist excluding `.env*`, `secrets/` and transcripts. A mid-session
`git remote set-url` WOULD sever that and make the destination count as public.

Auto mode became the built-in default for new Pro/Max terminal sessions on 2026-08-14
(v2.1.228+ on macOS/Linux/WSL, v2.1.233+ on native Windows). For this setup that changed
nothing, because the setting was already `auto`.

**The lesson, which is the reusable part:** a rule list tells you what a system COULD block.
Only the transcripts tell you what it DID block. Measure the second before acting on the first.

**One claim re-verified, because it is load-bearing.** `ask` RULES still do NOT prompt on
v2.1.233: `claude plugin install <bogus>` matched `Bash(claude plugin install:*)` and ran
straight through to the CLI's own "not found" error. The official docs state that deny AND
explicit ask rules apply in every mode; on this build the ask half is still wrong. **Never build
a gate on an `ask` rule.** The 7 `ask` rules in `settings.json` are therefore decoration, not
protection: they cover `supabase secrets unset`, `supabase branches delete`, `claude mcp
add/remove` and the three `claude plugin` verbs, none of which any hook or deny rule covers.

## Google Search Console and the Indexing API

`py -3 ~/.claude/bin/gsc.py` works in every session, with nothing to log into. The credential is a
service-account key exported by `hooks/load-env.sh`, so there is no token to refresh and nothing
that quietly expires.

    gsc.py properties                     which properties are readable, and which are not yet shared
    gsc.py totals   <site> [days]         clicks / impressions / CTR / average position
    gsc.py top      <site> [days] [rows]  best queries
    gsc.py queries  <site> [days] [rows]  same, explicit
    gsc.py pages    <site> [days] [rows]  best pages
    gsc.py sitemaps <site>                submitted sitemaps, with error and warning counts
    gsc.py inspect  <site> <url>          index status, coverage, last crawl, canonical, robots

`<site>` takes a bare domain (`example.com`) and resolves it to whichever form the property is
actually registered as, so nobody has to remember `sc-domain:` versus `https://`. Data lags about
two days, which the tool already accounts for in its date range.

**WHEN A NEW SITE IS ADDED**, it needs one grant and nothing else. `gsc.py properties` compares
Vercel's live production domains against what the service account can actually read, so the new
domain reports ITSELF as missing, with the exact click path. `/health` runs the same check and
warns. That is deliberately not a hardcoded list: a static list stops being true the moment a
sixth site ships, and the new domain would then be invisible rather than flagged.

**WHY A SERVICE ACCOUNT AND NOT `gcloud auth application-default login`.** ADC refresh tokens
issued while an OAuth consent screen sits in "Testing" expire after exactly 7 days. The credential
then stops working with no warning, which is precisely the silent breakage the FOUNDATION forbids.
A service-account key does not expire. The one-time cost is that the service account must be added
as a user on each Search Console property; `gsc.py properties` reports which are still missing, so
that never has to be remembered.

Scope is `webmasters` (read plus sitemap write). The Indexing API is enabled on the same project
and covered by the same credential, for `urlNotifications` when a page needs recrawling.

