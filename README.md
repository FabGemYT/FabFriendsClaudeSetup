# A Claude Code setup that does the work for you

You describe what you want. Claude builds it, tests it, puts it online as a preview, and hands
you one button: **merge**. This is the setup a non-technical founder runs every day to build and
operate real products: websites, apps, games, payments, emails, store listings. It is shared
here so friends can have the same thing.

**What you get**
- Claude does the whole job, not just the code: GitHub, Vercel, Supabase, emails, domains, store
  uploads, search setup. No homework, no "go to this dashboard and click".
- Safety guards that cannot be talked around: Claude can never push straight to your live site,
  merge on its own, deploy to production without your merge, or leak a password or key.
- A standing goal for everything your customers see: found on Google and in AI answers, offers
  built on Alex Hormozi's playbook, words a 12-year-old reads easily, nothing that sounds like AI.
- 78 skills (SEO, design, copywriting, ads, video, mobile, payments) and three reviewers.
- It updates itself from the original setup whenever you ask.

## Set it up (about an hour, mostly waiting)

You need a paid Claude plan (Pro or higher; the free plan does not include Claude Code). Then
you do four small things. Claude does everything else.

1. **Install Claude Code.** Two pastes, one after the other.
   - **Windows:** open the Start menu, type `PowerShell`, and open it. Paste this and press
     Enter:

     ```text
     irm https://claude.ai/install.ps1 | iex
     ```

     When it finishes, paste this and press Enter. It tells Windows where `claude` is:

     ```text
     $p=[Environment]::GetEnvironmentVariable('PATH','User'); if ($p -notlike '*\.local\bin*') {[Environment]::SetEnvironmentVariable('PATH',"$p;$env:USERPROFILE\.local\bin",'User')}
     ```
   - **Mac:** open the Terminal app. Paste this and press Enter:

     ```text
     curl -fsSL https://claude.ai/install.sh | bash
     ```

     When it finishes, paste this and press Enter. It tells your Mac where `claude` is:

     ```text
     echo 'export PATH="$HOME/.local/bin:$PATH"' >> ~/.zshrc
     ```

   Then close that window.
2. **Make a folder and open a terminal in it.** A new folder in Downloads named `ClaudeSetup`
   is fine. On Windows, right-click the folder and pick "Open in Terminal". On a Mac, open
   Terminal, type `cd` and a space, drag the folder into the window, press Enter.
3. **Type `claude`, press Enter, and sign in** when the browser opens. Say yes when it asks to
   trust the folder. Then paste this message:

   ```text
   Set up my computer with my friend's Claude setup. I'm not technical, so do everything
   yourself and only ask me when a click is truly mine (a login, an "Allow", creating an
   account). Clone https://github.com/FabGemYT/FabFriendsClaudeSetup into a folder named
   claude-setup in my home folder, then read its SETUP.md and follow it step by step. If this
   computer has no Git yet, install it first (on Windows: winget install -e --id Git.Git
   --accept-source-agreements --accept-package-agreements).

   I want everything that guide does, so you have my yes for all of this: installing the
   tools it lists with their official installers (winget, Scoop from get.scoop.sh, Homebrew
   from brew.sh, npm, Claude Code from claude.ai); letting PowerShell run scripts for my user
   (RemoteSigned) and adding the new tools to my PATH; running that repository's install.mjs,
   which replaces my Claude Code settings, permissions, hooks and CLAUDE.md with the setup's;
   signing the GitHub and Vercel command-line tools in to my accounts; making access tokens
   in my Vercel and Supabase accounts and saving them in ~/.claude/.env.local; and writing
   ~/.claude/my-settings.json so auto mode knows which accounts are mine.
   ```

   The second part is your permission, in plain words, for what the setup does. Without it
   Claude stops and asks at each of those steps.
4. **Do the few clicks it asks for.**
   - Say "Yes" when Windows asks to allow an install.
   - On a Mac, click Install or Allow when asked. Claude gives you one line to paste into a
     second Terminal window: type your Mac password when it asks (nothing shows while you
     type), then press Return when it asks.
   - Sign in to GitHub, Vercel and Supabase when Claude opens them, and add the Claude
     extension to Chrome.
   - If Claude says a step was blocked, type the line it gives you, word for word. If a
     Yes/No question shows up in the terminal, pick Yes.
   - Restart Claude Code when it says so: close the terminal, open it in the same folder
     again, type `claude -c`, and say "continue setup".

Keep the `ClaudeSetup` folder. It is where you say "update my setup" later.

**If something does not work**
- *`claude` is not found:* close the terminal, open a new one, and try again. Still not found?
  Paste the second box of step 1 for your computer again, then open a new terminal.
- *After a restart Claude does not know what "continue setup" means:* paste the message from
  step 3 again. It picks up where it stopped.
- *New to the terminal?* Anthropic's
  [terminal guide](https://code.claude.com/docs/en/terminal-guide) walks through each step.
- *Already use the Claude desktop app?* Start in the terminal anyway. This setup is built and
  tested there, and the daily steps below use it.

## Your first project

1. **Make a new folder for it.** One folder per project. Downloads is fine.
2. **Open a terminal in that folder and type `claude`.**
3. **Say what you want:** *"Make me a website for my bakery."* Claude asks a few questions,
   shows you a plan, builds it, and sends a preview link.
4. **Coming back later?** Open a terminal in the same folder and type `claude -c`. You are back
   in the same chat, with everything it knows about the project.

## Every day

- **Ask for what you want, in plain words.** Claude plans it, shows you the plan, builds it,
  and sends a preview link.
- **Check the preview on your phone. If it's right, merge.** Merging is the button that puts it
  live, and it is always yours.
- **Work from your phone.** Put the Claude app on your phone and sign in with the same account.
  Your chats show up there under Code. Type `/rename bakery` in a chat to give it a name you
  will know on the phone.
- **"Update my setup"** pulls the latest version of this setup. Your own files are never touched.
- **"Is everything working?"** runs a full health check (about four minutes).

## What stays yours

- **Merging** (it puts things live), **the final App Store or Play Store submit**, and
  **spending money**.
- **Things Anthropic keeps human** for everyone: typing passwords, ID or card numbers, creating
  accounts, and solving CAPTCHAs. Claude signs in with Google wherever a site allows it, so
  password logins are rare.

## Private by design

Nothing personal of the person who shares this setup is in it, and nothing of yours ever comes
back here: your notes, keys and accounts live only on your computer. Every update is built
automatically, scanned for personal details and secrets, and tested before it is published.

## Credits

The skills come from open-source projects by many people; [CREDITS.md](CREDITS.md) names each
one and its licence. The Hormozi playbook rule works best with the three *$100M* books on your
computer (in a `Downloads/Alex Hormozi Books` folder); buy them from the author. They are never
included here.
