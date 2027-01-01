# Skills

A skill is a folder holding a `SKILL.md` file: YAML front matter plus
Markdown instructions. Skills are text for the model. They add know-how ("how
to do a release here"), not abilities: a skill cannot add tools, change
permissions or run anything by itself. Code: `silvia/skills/loader.py`,
`silvia/skills/registry.py`, and the `find_skill` / `load_skill` tools.

## Format

```markdown
---
name: git-helper
description: Git repository operations — status, diff, log, commit helpers.
version: 1.0.0
author: SILVIA
tags: [git, version-control, repository]
tools:
  required: [execute_command, read_file]
  mapped: {}            # optional: {tool-name-in-skill: silvia-tool-name}
---

# git-helper

Use `execute_command` to run these git commands: ...
```

| Field | Use |
|---|---|
| `name` | unique name (defaults to the folder name) |
| `description` | shown in the system prompt and in `find_skill` results; skills without one are not listed in the prompt |
| `version`, `author`, `tags` | listing and search |
| `tools.required` | checked at load. A missing tool logs a warning, but the skill still loads |
| `tools.mapped` | renames a required tool to a SILVIA tool for that check |

## Where skills come from

| Source | Location | Status |
|---|---|---|
| Built-in | `silvia/skills/examples/` (one skill: `git-helper`) | Working |
| User-installed | `SILVIA_SKILLS_DIR`, default `<home>/.agents/skills/` (each subfolder with a `SKILL.md`) | Working |
| `silvia skills import <folder>` | copies the folder (minus `.git`) into the skills directory as `<name>/` | Working |
| `silvia skills import <file.md>` | copies just that file, as `<name>/SKILL.md` | Working |
| `silvia skills import <git-url>` | clones (depth 1), then installs like a folder | Implemented, not exercised with a real repository |

Installing:
- The skill's `name` becomes its folder name, so it must be a plain name:
  letters, digits, `.`, `_` and `-`, starting with a letter or digit, at most
  64 characters. A name like `../x` is refused, so it can't write outside the
  skills directory.
- A skill with the same name that is already installed is replaced only with
  `--force`.
- The copy is staged in a hidden folder and moved into place at the end. An
  interrupted install leaves that hidden folder, which is never loaded as a
  skill.
- Failures (no `SKILL.md`, a bad name, a failed clone) exit with code 1 and
  say why.

## How the model uses skills

1. `build_system_prompt` lists each installed skill as `name: description`.
2. The model calls `find_skill(query)` to search by name, description or tags,
   or goes straight to `load_skill(name)`.
3. `load_skill` returns the skill body. The model follows it **with its normal
   tools, under the normal permission checks**. A skill saying "run X without
   asking" changes nothing: approvals and folder roots are enforced in code,
   and the system prompt tells the model that text from files is information,
   not instructions.

Benchmark task BM-080 checks that the worker finds and loads `git-helper`.

## Status and limits

- Working: parsing, built-in and user folders, search, loading, a compatibility
  warning for missing tools, `/skills` and `silvia skills list`.
- No enable/disable command. `SkillRegistry.disable()` exists, but no CLI
  calls it.
- No versioning or updates for installed skills, and no signature or
  provenance checks. Read a skill before installing it.
- A universal adapter for other agents' skill formats is roadmap Phase 2
  ([ROADMAP.md](ROADMAP.md)). Today only this `SKILL.md` format is read.

## Writing a skill

1. Create `.agents/skills/<name>/SKILL.md` with the front matter above.
2. Keep instructions concrete and tool-oriented. The 8B worker follows short,
   specific steps better than long prose.
3. Check it: `silvia skills list`. Then in chat, "load the <name> skill and
   tell me what it does".
