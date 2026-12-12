@echo off
rem claude-alt -- this same harness on another model (PowerShell/cmd).
rem Twin of the bash script beside this file; all the logic is in claude-alt.py.
rem Run "claude-alt --help"; the reasons are in hq\CLAUDE_ALT_PLAN.md.
py -3 "%~dp0claude-alt.py" %*
