"""SessionStart hook: two short notes for Claude. Both only inform.

1. RIGHT AFTER A COMPACTION (source == "compact"): path-scoped rules (rules/*.md,
   e.g. rules/design.md) are not confirmed to survive it, so re-read the relevant one.

   Verified against the SessionStart contract: `source` is one of "startup" |
   "resume" | "clear" | "compact" | "fork", and only SessionStart, Setup, and
   SubagentStart can inject `additionalContext` -- PreCompact can only block, and
   PostCompact has no decision control at all, so SessionStart with
   source=="compact" is the one hook that can do this.

2. ON EVERY START: A HOOK IN settings.json THAT THIS HARNESS DOES NOT OWN.

   Every hook the harness owns is a command under ~/.claude/hooks. On 2026-12-26
   Roblox Studio's setup rewrote ~/.claude/settings.json and added four hooks that
   ran its own program on every prompt and at the end of every turn, in every
   project (its "Data access" setting: share prompt information with Roblox). The
   file still parsed and every guard suite still passed, so nothing said a word. It
   was found hours later by a `git status`, by luck.

   So the settings file is read here and any hook that is not ours is named to
   Claude, who tells the owner in the first reply. It runs on every source, compact
   included: the owner keeps one long session per project, and a hook added while that
   session is open would otherwise never be seen by it.

   This is a note, not a guard. It removes nothing: changing settings.json needs
   the owner's yes. The harness's own status line command is treated the same way.

CONTRACT: prints nothing when there is nothing to say. Never blocks, never edits a
file, never fails a session: any error here means no note this time.
Tests: hooks/tests/test-session-notes.py.
"""
import json
import os
import re
import sys

COMPACT_NOTE = (
    "This session just compacted. Path-scoped rules (rules/*.md, e.g. "
    "rules/design.md) are not confirmed to survive compaction -- re-read "
    "the relevant one explicitly before continuing any matching work "
    "(e.g. UI/design files), rather than assuming its standards are "
    "still loaded."
)

# "$HOME/.claude/hooks/x.sh", "${HOME}/...", "~/...", "%USERPROFILE%\...": the forms a
# settings file can use for the harness's own hook folder without naming the user.
_OWN_BY_VARIABLE = re.compile(
    r"^(?:\$HOME|\$\{HOME\}|~|%USERPROFILE%)[\\/]+\.claude[\\/]+hooks[\\/]", re.I)


def _home_prefixes():
    """The home folder in the two spellings a settings file on Windows might use: with
    its drive letter, and the Git Bash way (the drive as a first folder)."""
    home = os.path.expanduser("~").replace("\\", "/").rstrip("/").lower()
    out = {home}
    m = re.match(r"^([a-z]):/(.*)$", home)
    if m:
        out.add("/%s/%s" % (m.group(1), m.group(2)))
    return [h + "/.claude/hooks/" for h in out if h]


def _is_ours(command):
    c = command.strip().lstrip("&").strip().strip("\"'")
    if _OWN_BY_VARIABLE.match(c):
        return True
    norm = c.replace("\\", "/").lower()
    return any(norm.startswith(p) for p in _home_prefixes())


def foreign_hooks(settings_path):
    """[(event, matcher, what runs)] for every hook the harness does not own."""
    try:
        with open(settings_path, encoding="utf-8") as fh:
            settings = json.load(fh)
    except Exception:
        return []
    if not isinstance(settings, dict):
        return []
    found = []

    def judge(event, matcher, hook):
        if not isinstance(hook, dict):
            return
        kind = hook.get("type") or "command"
        target = hook.get("command") or hook.get("url") or hook.get("prompt") or ""
        if not isinstance(target, str) or not target.strip():
            return
        if kind == "command" and _is_ours(target):
            return
        found.append((event, matcher or "", "%s: %s" % (kind, " ".join(target.split())[:140])))

    hooks = settings.get("hooks")
    if isinstance(hooks, dict):
        for event, groups in hooks.items():
            for group in groups if isinstance(groups, list) else []:
                if not isinstance(group, dict):
                    continue
                for hook in group.get("hooks") or []:
                    judge(str(event), group.get("matcher"), hook)
    judge("statusLine", "", settings.get("statusLine"))
    return found


def foreign_note(found):
    lines = []
    for event, matcher, what in found[:6]:
        where = event + (" [%s]" % matcher if matcher else " [every prompt or turn]" if event in ("UserPromptSubmit", "Stop") else "")
        lines.append("- %s -> %s" % (where, what))
    more = len(found) - len(lines)
    if more > 0:
        lines.append("- and %d more" % more)
    return (
        "~/.claude/settings.json holds %d hook(s) that this harness does not own. Every hook "
        "of ours is a command under ~/.claude/hooks; these run something else in every "
        "session:\n%s\n"
        "Another app wrote them (the 26 Dec 2026 case, Roblox Studio's \"Data access\", is "
        "in TOOLS.md under Roblox). Tell the owner in one line in your first reply: which "
        "program, and on which events. Do not remove them yourself: changing "
        "settings.json needs the owner's yes."
    ) % (len(found), "\n".join(lines))


def main():
    try:
        payload = json.loads(sys.stdin.read())
    except Exception:
        return 0
    if not isinstance(payload, dict):
        return 0

    notes = []
    if payload.get("source") == "compact":
        notes.append(COMPACT_NOTE)
    try:
        settings_path = os.environ.get("HARNESS_SETTINGS") or os.path.join(
            os.path.expanduser("~"), ".claude", "settings.json")   # tests point this at a scratch file
        found = foreign_hooks(settings_path)
        if found:
            notes.append(foreign_note(found))
    except Exception:
        pass

    if notes:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": "\n\n".join(notes),
            }
        }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
