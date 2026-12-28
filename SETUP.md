# SETUP: instructions for Claude

You are Claude Code on a friend's computer. Its owner asked you to set up this shared Claude
setup. **The owner is not technical.** Do every step yourself. They should never have to work
out a command: the few things they type or paste are named in this file, and you hand them the
exact words.

## Rules while setting up

- **Ask the owner only for clicks that are truly theirs:** signing in, an "Allow" or
  "Authorize", a Windows "Do you want to allow this app to make changes?" (they click Yes),
  creating an account, adding the Chrome extension, a Mac password, restarting Claude Code.
  When you need one, say exactly what to click, in one line.
- **"Restart Claude Code" means this, and tell them in these words:** close every terminal
  window, open a new one in the same folder, type `claude -c` (it reopens this chat), and say
  "continue setup". If a restart lands you in a new chat with no memory of this one, ask them
  to paste their first message again, so their permission is in this chat too. The progress
  note below and this file then tell you where to carry on.
- **Started in the desktop app? Move to the terminal at the first restart.** The app does not
  give the owner the `claude` command, and this setup is built and tested in the terminal.
  After step 1, which installs the command, have them quit the app, make a folder of their own
  (a new `ClaudeSetup` folder in Downloads is fine), open a terminal in it, type `claude`,
  sign in, and paste the same message they started with, both paragraphs. A new chat has not
  seen their permission, and every step is safe to run twice.
- **If auto mode refuses a step, do not work around it.** Tell the owner in one line what was
  refused, and give them the exact sentence to type, one that names the action and its target
  ("Yes, run the Scoop installer from get.scoop.sh"). A bare "yes" may not clear it. Then try
  again. After three refusals in a row Claude Code shows them a Yes/No question instead: they
  pick Yes.
- **Check every install command is still current before you run it** (`winget show <id>`,
  `brew info <name>`, or the tool's own docs). Tools change; if one did, use the current way
  and say what changed.
- **Windows commands come first, Mac second.** Until Git is installed, use PowerShell on Windows.
- **A tool installed a minute ago is not on this session's PATH yet,** on either system. Call
  it by its full path, put its folder on the PATH inside the same command (on a Mac:
  `eval "$(/opt/homebrew/bin/brew shellenv)"` first), or do the restart first and carry on
  after it.
- **A brand-new Windows laptop needs two things first** (each from the tool's own docs,
  December 2026). PowerShell blocks scripts until you run
  `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`: Scoop's installer
  asks for it, and `npm` in PowerShell needs it. And winget wants
  `--accept-source-agreements --accept-package-agreements` the first time.
- **Keep a progress note** at `~/claude-setup/.setup-progress` (one line per finished step), so
  "continue setup" after a restart picks up exactly where you stopped.
- Every step can be run twice safely. If a step is already done, say so and move on.

## 0. Look around

Note the operating system, `claude --version`, and which of git, node, python, gh, pnpm and
Chrome already exist. Note also whether this chat runs in a terminal or inside the Claude
desktop app (see the rule above). Ask the owner which Claude plan they are on if they know
(Pro or higher is needed for Claude Code).

In a terminal chat, write `About this folder.txt` now, in the folder this chat runs in. Two
lines: this folder is for setting up and updating Claude ("update my setup", "is everything
working?"), and every project gets a folder of its own. The `new-project` skill looks for it.
After a move from the desktop app, write it in the terminal chat's folder instead.

## 1. Install the tools

**Windows (PowerShell):**
```powershell
winget install -e --id Git.Git               # git, and Git Bash, which Claude Code uses as its shell
winget install -e --id OpenJS.NodeJS.LTS     # Node.js
winget install -e --id Python.Python.3.13    # Python 3: the safety guards NEED it
winget install -e --id GitHub.cli            # gh
winget install -e --id pnpm.pnpm             # pnpm
winget install -e --id Gyan.FFmpeg           # ffmpeg, for the video and audio skills
winget install -e --id Google.CloudSDK       # gcloud, for Search Console later
irm get.scoop.sh | iex                       # Scoop, needed for the Supabase CLI
scoop install supabase poppler               # Supabase CLI; poppler lets Claude read PDFs
```

**Mac (Terminal).** [Homebrew](https://brew.sh) comes first, and its installer asks for the Mac
password at a prompt your shell cannot show. So that one line is the owner's: give them the
install line from brew.sh and ask them to open a second Terminal window, paste it, type their
Mac password when asked (nothing shows while they type), press Return when it says "Press
RETURN/ENTER to continue", and wait until it finishes. On an Apple Silicon Mac, then put
Homebrew on the PATH yourself: add `eval "$(/opt/homebrew/bin/brew shellenv)"` at the end of
`~/.zprofile` (new terminals read it; this session needs the rule above). Then:
```bash
brew install node python git gh pnpm ffmpeg poppler supabase/tap/supabase
brew install --cask google-cloud-sdk
```

**Both:**
```bash
npm install -g vercel resend-cli @sentry/cli eas-cli firebase-tools agent-browser @playwright/cli typescript-language-server typescript
npx playwright install
```

**Claude Code for the terminal, when `claude` is not a command there yet.** That is the case
when this chat was started in the desktop app, which does not install it. Install it, then put
its folder on the PATH: the installer only prints that line under "Setup notes" and does not
change the PATH itself.
```text
# Windows, in PowerShell
irm https://claude.ai/install.ps1 | iex
$p=[Environment]::GetEnvironmentVariable('PATH','User'); if ($p -notlike '*\.local\bin*') {[Environment]::SetEnvironmentVariable('PATH',"$p;$env:USERPROFILE\.local\bin",'User')}

# Mac
curl -fsSL https://claude.ai/install.sh | bash
echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
```
It keeps itself up to date. The first time the owner types `claude` in a terminal they sign in
once in the browser.

Then ask the owner to **restart Claude Code** (new tools need a fresh start; the words to use
are in the rules above).

## 2. Get this setup

```bash
git clone https://github.com/FabGemYT/FabFriendsClaudeSetup ~/claude-setup
```
It is public, so no login is needed. If `~/claude-setup` already exists, run
`git -C ~/claude-setup pull --ff-only` instead.

## 3. Install it

```bash
node ~/claude-setup/install.mjs
```
Read the last lines:
- **`INSTALLED`, `safety guards: ON`, and every guard check `N/N`:** good. Anything it replaced
  in an existing `~/.claude` was saved first in `~/.claude/backups/setup-<date>/`.
- **`PYTHON 3 IS MISSING`:** install Python (step 1), then run it again.
- **`A GUARD CHECK FAILED`:** stop and tell the owner in one line; do not continue.

Then ask the owner to **restart Claude Code** so the new rules, settings and guards load, and to
say "continue setup".

## 4. Check it is live

Run `bash ~/.claude/skills/health/scripts/health.sh` (about four minutes). Every FAIL line names
its fix. Right after setup, expect exactly these, which the next steps clear: a FAIL for the
missing `SUPABASE_ACCESS_TOKEN` (step 7), and three WARNs: GitHub is not signed in yet
(step 7), Search Console is not set up (step 8), and the leftover sweep has not run yet (it
runs by itself from the next session). Anything else is real: fix it before going on.

## 5. Get to know the owner

Ask in plain words, a few questions at a time (AskUserQuestion): their name, what they want to
build, their Claude plan, and the phone they use. Fill in `~/.claude/about-me.md`; it is theirs
and updates never touch it. Every session reads it.

## 6. Claude's own browser

This comes before the accounts, because the next step signs in and makes tokens through it.

- Install Chrome if it is missing (`winget install -e --id Google.Chrome`, or
  `brew install --cask google-chrome`).
- Make a separate Chrome profile named **Claude Agent**: **The owner clicks** the profile icon,
  Add, then signs in with their Google account. If Chrome says that account already has a
  profile, they make the new profile without signing in to Chrome, and sign in to Google on
  the web inside it instead.
- In that profile, add **Claude in Chrome** from the Chrome Web Store: **"Add to Chrome", then
  "Add extension"**, then they sign in to it with their Claude account.
- Then the owner types `/chrome` in Claude Code and picks the option that turns Chrome on by
  default, so every chat can use that browser. The choice is saved on this computer
  (`~/.claude.json`), which is why no settings file here can make it for them. If this chat
  still has no browser tools after that, ask for one more restart.

## 7. Their accounts

Do every sign-in inside the Claude Agent profile, with your browser tools, so the owner signs
in once per service and stays signed in there: choose "Sign in with Google" or "with GitHub"
wherever offered, and tick "Remember me". Never ask them to log in to something that profile
is already signed in to. Record each account in `~/.claude/about-me.md` ("Accounts") and every
credential in `~/.claude/rules/secrets-map.md` (names and places, never values).

- **GitHub.** No account yet: open github.com/signup; **creating the account is theirs**. Then
  run `gh auth login --web --git-protocol https`. It prints a link and a one-time code and
  then waits, so run it in the background and read both from its output. **They enter the
  code and click Authorize.** Then `gh auth setup-git`.
- **Vercel.** vercel.com/signup, **"Continue with GitHub"**. Then `vercel login`, which also
  prints a link and waits for their click. Create a token at vercel.com/account/tokens and
  file it as `VERCEL_TOKEN` in `~/.claude/.env.local`.
- **Supabase.** supabase.com/dashboard/sign-up, **"Continue with GitHub"**. Create an access
  token at supabase.com/dashboard/account/tokens and file it as `SUPABASE_ACCESS_TOKEN` in
  `~/.claude/.env.local`. That token is the sign-in: every session loads it from that file
  when it starts (from the next restart on), and `supabase login` without it refuses to run
  in a shell that has no keyboard.
- **Tell auto mode whose accounts these are,** so it treats them as the owner's own and not as
  strangers'. Write `~/.claude/my-settings.json` like this, with their real names, then run
  `node ~/claude-setup/install.mjs` again to merge it:
  ```json
  {
    "autoMode": { "environment": [
      "Organization: <name>, a solo founder building <what they build>. One person, no team.",
      "Source control: github.com/<username> and every repository under it. All of them are the owner's own. Pushing branches and opening pull requests there is routine; merging to main is the owner's button.",
      "Cloud provider(s): Vercel (team <team>), Supabase (organization <org>).",
      "Trusted internal domains: <their domains, or none yet>, and the Vercel preview URLs of the team above."
    ] },
    "permissions": { "allow": [] }
  }
  ```

## 8. Later, when it is needed (not now)

- **Search Console, when their first site is live.** Run `gcloud auth login` (**they click
  Allow**), then:
  ```bash
  gcloud projects create <short-name>-seo --name="SEO"
  gcloud services enable searchconsole.googleapis.com --project=<short-name>-seo
  gcloud iam service-accounts create gsc-reader --project=<short-name>-seo
  gcloud iam service-accounts keys create ~/.claude/secrets/gsc-service-account.json \
    --iam-account=gsc-reader@<short-name>-seo.iam.gserviceaccount.com --project=<short-name>-seo
  ```
  Put `GSC_SERVICE_ACCOUNT_PATH=<that file>` in `~/.claude/.env.local`, add the service-account
  email as a **Full** user on the property (Search Console, Settings, Users and permissions),
  and check with `py -3 ~/.claude/bin/gsc.py properties` (`python3` on a Mac). Free, no billing.
- **The Hormozi books.** If the owner has the three *$100M* PDFs, they go in a folder named
  `Alex Hormozi Books` inside Downloads. `rules/the-goal.md` reads them from there. Never copy
  them into a project or upload them anywhere.
- **Mobile apps.** An Apple Developer account ($99 a year) and a Google Play account ($25 once)
  are the owner's to create and pay for; Claude does the rest (TOOLS.md).

## 9. Finish: the phone, then the daily loop

**The phone, once.** Skip it if the owner does not want Claude on their phone.
- The owner installs the Claude app, signs in with the same account, and allows notifications.
- This setup turns Remote Control on for every chat. If Claude Code asks them to confirm it,
  they say yes. Their chats then show in the phone app under Code. If a chat is missing there,
  they type `/remote-control` in it once.
- Alerts on the phone: the owner types `/config`, finds "Push when Claude decides" and "Push
  when actions required", and switches each one off and on again. Both already show as on,
  but Claude Code saves the choice to their account only when the row is changed (Anthropic's
  docs, December 2026).

**The daily loop.** Teach it in these words, then let them try it:
1. One folder per project. Make a new folder (Downloads is fine), open a terminal in it, and
   type `claude`. On Windows: right-click the folder, "Open in Terminal". On a Mac: open
   Terminal, type `cd` and a space, drag the folder in, press Enter.
2. Say what you want in plain words, for example "Make me a website for my bakery".
3. `/rename bakery` gives the chat a name. That name is what they see on the phone.
4. Coming back: open a terminal in the same folder and type `claude -c`. It reopens the same
   chat. `claude -r` shows a list of that folder's chats to pick from.
5. Claude sends a preview link. They check it on their phone. If it is right, they merge.
   Merging a pull request is the one button that puts things live, and it is theirs.

Nothing to pick for the model or the effort. Claude Code starts on the plan's default model
(the newest Opus on every paid plan, December 2026), and this setup saves effort `xhigh` for
the Opus models. `/effort max` raises it for one chat and is never saved.

Then tell the owner, in three short lines: what is set up, what to say next, and that the
folder this chat runs in is where they say "update my setup" later.

---

## Update (The owner says "update my setup")

1. `git -C ~/claude-setup pull --ff-only` (if the folder is missing, clone it as in step 2).
2. `node ~/claude-setup/install.mjs`, and read its summary.
3. Say in plain words what is new: `git -C ~/claude-setup log --oneline -10`.
4. If `CLAUDE.md`, `settings.json` or anything in `hooks/` changed, ask them to restart Claude Code.
5. If the pull fails because the repository is private right now, say: "The person who shares
   this setup has paused it for now. Nothing on your side changed. Try again later."

Their own files are never touched by an update: `about-me.md`, `rules/secrets-map.md`,
`.env.local`, `my-settings.json`, and everything in `secrets/`.

## If something goes wrong

- **Every command is blocked with "no working Python 3 interpreter":** install Python 3, then run
  the installer again.
- **Something broke after an update:** the previous version of every replaced file is in
  `~/.claude/backups/setup-<date>/`. Put the broken one back, and tell the owner to let the
  person who shares this setup know.
- **A chat is not on the phone:** the owner types `/remote-control` in it. Remote Control needs
  the claude.ai sign-in (`/login`) on a paid plan; it does not work with an API key.
- **`claude` is not found in a new terminal:** its folder (`~/.local/bin`) is not on the PATH.
  Add it with the line in step 1, then open a new terminal.
- **Never delete `~/.claude`:** it also holds their sign-in and their history.
