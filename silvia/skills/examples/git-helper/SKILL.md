---
name: git-helper
description: Git repository operations — status, diff, log, commit helpers.
version: 1.0.0
author: SILVIA
tags: [git, version-control, repository]
tools:
  required: [execute_command, read_file]
---

# git-helper

This skill provides common Git repository operations.

## Available commands

Use `execute_command` to run these git commands:

- **Status**: `git status`
- **Diff**: `git diff` or `git diff --staged`
- **Log**: `git log --oneline -20`
- **Stage files**: `git add <file>`
- **Commit**: `git commit -m "message"`
- **Branch**: `git branch -a`
- **Stash**: `git stash` / `git stash pop`

## Safety guidelines

- Never force-push to main/master without explicit user approval
- Always run `git status` before committing to verify staged changes
- Never amend published commits
- Check `git log` to understand recent history before making changes

## Example workflows

### Reviewing changes before commit
1. Run `git status` to see modified files
2. Run `git diff <file>` on key files
3. Stage only intended files with `git add <file>`
4. Commit with a meaningful message

### Investigating a bug
1. Run `git log --oneline -30` to see recent commits
2. Use `git show <commit>` to inspect a specific commit
3. Use `git blame <file>` to find when a line was last changed
