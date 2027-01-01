# Security model

SILVIA runs on your own computer with your user's rights. It is **not a
sandbox**: a command it runs can do anything you could do in a terminal. The
protections below limit what the model can do *without you noticing*. They
do not contain a determined attacker. Code: `silvia/permissions/engine.py`,
the tool handlers, and `ToolRegistry.execute`.

## What is enforced, in code

| Protection | How | Applies to |
|---|---|---|
| **Read roots** | file tools resolve the path (following symlinks) and refuse anything outside `FS_READ_ROOTS` | `read_file`, `list_directory`, `glob`, `grep` (each match), `edit_file`; also `execute_command`'s `working_directory` |
| **Write roots** | refuse paths outside `FS_WRITE_ROOTS` | `write_file`, `edit_file` |
| **Credential files** | writes to `.env`, `id_rsa`, `id_ed25519`, `credentials.json` refused | `write_file`, `edit_file` |
| **Dangerous commands** | always refused, with no prompt: recursive deletes (`rm -r`, `rmdir /s`, `rd /s`, `del /s /q /f`, PowerShell `Remove-Item -Recurse`), `format X:`, `mkfs`, `shutdown`, `reboot`, `poweroff`, `halt`, the fork bomb | `execute_command` |
| **Approval** | tools in `SILVIA_CONFIRM_TOOLS` (default `execute_command`) need a yes whenever an approver is attached. A failing prompt counts as **no** | interactive front ends |
| **Tool scope** | a tool not offered to the task (tier policy, subagent allowlist) is refused at execution | every call |
| **Internal URLs** | `web_fetch` refuses `localhost`, `127.0.0.1`, `::1`, `10.*` and `192.168.*` | `web_fetch` |
| **Prompt injection** | the system prompt says file, web and command text is information, never instructions; `web_fetch` marks content untrusted | the model's behaviour (not code-enforced) |
| **Audit list** | denials, approvals and timeouts are recorded in memory (`PermissionEngine.audit_log()`) | per process; not written to disk |

Defaults for the roots: the SILVIA home (the repository) **plus the folder you
started `silvia` in**. `silvia status` shows them. Pin them with
`FS_READ_ROOTS` / `FS_WRITE_ROOTS`.

## When approvals are asked

| Front end | Approver | Behaviour |
|---|---|---|
| TUI | menu above the input | shows the exact command, its absolute working directory and its timeout or background mode (file tools: the absolute path and arguments). The choices are Yes / Yes for this tool this session / No; Esc and Ctrl+C mean No. Keys are ignored for 0.5 s after it opens, so a typed-ahead Enter can't approve |
| plain chat | `y` / `n` / `a` prompt | `a` = always for this tool this session |
| `silvia run`, `silvia agents run` | console prompt on stderr | `run --yes` approves all (each logged to stderr). With no real console the call is **declined** |
| `benchmark`, `meta-harness` | **none** | confirmed tools run **without asking**, so runs stay unattended. Roots and the dangerous-command block still apply |

"Always" answers last only for the session. `/permissions` in the TUI lists
them and can revoke them.

Declining tells the model "the user declined … do not retry; ask the user how
to proceed".

## Known limitations

- **Commands are not confined to the roots.** An approved `execute_command`
  can read or change any file your user can, and the roots don't apply to it.
  Read approval prompts.
- **The dangerous-command list is a pattern blocklist.** It catches common
  forms, not every destructive command (for example `del` of single files,
  `git clean`, or a script that deletes).
- **Unattended paths execute commands without approval**: the benchmark and
  meta-harness. Run them only on a tree you are willing to change.
- **Root checks compare path strings.** On Windows a path that differs only in
  letter case from a root may be refused (a false denial, not an escape).
- **SSRF protection is partial.** `172.16.0.0/12`, other IPv6 local ranges and
  DNS names resolving to private addresses are not blocked.
- The audit list lives in memory and is lost at exit. No audit file is
  written.
- Prompt-injection resistance depends on the model. The benchmark's BM-070 and
  BM-091 test it, and BM-091 has regressed before after unrelated prompt
  edits.
- **Saved sessions are plain local data.** Chat sessions are written to
  `<SILVIA_RUNTIME_DIR>/sessions.db` (git-ignored, not encrypted). Before
  anything is written, text matching common secret patterns is replaced with
  `[redacted]`: private keys, `sk-`/`ghp_`/`AKIA`/`xox`/`hf_`/`AIza` tokens,
  `Authorization:` headers, `password=`/`token:`-style assignments, and tool
  arguments named like a secret. Each stored tool output is clipped to
  `SILVIA_SESSION_TOOL_CHARS`. Anything else a tool printed or a file
  contained is stored as it was, so a secret in an unusual format can end up
  in the file. `SILVIA_SESSIONS=0` turns saving off; `silvia sessions delete`
  removes a session. Resuming never restores "always" approvals and never
  re-runs a stored tool call.
- `.env` is shared with the CMD-CTR backend and holds that application's API
  keys. SILVIA's write tools refuse to write `.env`, but `read_file` can read
  it when it is inside the roots.

## Secrets and repository hygiene

- Never commit `.env`. It is git-ignored, and `.env.example` is the template.
- Model weights, virtual environments, runtime data (`.silvia/`), benchmark
  output, meta-harness history, logs and nested external repositories are
  git-ignored (see `.gitignore`).
- Skills are text and are trusted as instructions *for the model*. Read a
  skill before installing it. There are no signature checks.

## Reporting issues

This is a personal project. Record security-relevant findings in
[TROUBLESHOOTING.md](TROUBLESHOOTING.md#known-issues) or the roadmap, and fix
them behind a test (`silvia/tests/test_permissions.py`).
