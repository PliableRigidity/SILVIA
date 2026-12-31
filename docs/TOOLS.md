# Tools

The model can only act on the computer through tools. Tools are registered in
`silvia/tools/registry.py` (`ToolRegistry`) from the modules in `silvia/tools/`.
Every call goes through the same execution path: name repair, argument repair,
schema validation, permission checks, a timeout, and output limits.

`silvia tools list [--category C]` and `/tools` in the TUI show the live set.

## The 17 tools

| Category | Tool | What it does | Asks first¹ | Timeout | Status |
|---|---|---|---|---|---|
| filesystem | `read_file(path, offset?, limit?)` | text with line numbers; up to 2,000 lines per call, continue with `offset` | no | 30 s | Working |
| filesystem | `list_directory(path?, max_items?)` | folders first, then files with sizes | no | 30 s | Working |
| filesystem | `glob(pattern, base_path?, limit?)` | recursive file-name search; skips `.git`, `node_modules`, venvs, caches | no | 30 s | Working |
| filesystem | `grep(pattern, path?, file_glob?, context_lines?, ignore_case?, max_results?)` | regex search inside files, `path:line: text`; case-insensitive by default; skips binaries | no | 30 s | Working |
| filesystem | `write_file(path, content)` | create or replace a whole file; creates folders | no² | 30 s | Working |
| filesystem | `edit_file(path, old_string, new_string, replace_all?)` | exact, unique text replacement; on failure the error shows the closest lines | no² | 30 s | Working |
| process | `execute_command(command, working_directory?, timeout?, background?)` | run a shell command: `cmd.exe` on Windows, `/bin/sh` elsewhere. Default timeout 60 s, max 600. `background=true` for servers | **yes** | up to 630 s | Working |
| process | `process_status(pid, tail_lines?)` | state and output tail of a background process | no | 30 s | Working |
| process | `stop_process(pid)` | stop a background process and its children | no | 30 s | Working |
| system | `system_info()` | CPU, RAM, GPUs with VRAM, disks, OS, and which local model sizes fit. Read-only | no | 40 s | Working |
| research | `web_fetch(url, timeout?)` | readable text of a page (BeautifulSoup); content marked untrusted; refuses `localhost`, `127.0.0.1`, `::1`, `10.*` and `192.168.*` hosts (other private ranges are not checked) | no | 20 s | Working |
| research | `web_search(query, num_results?)` | SearXNG search. **Only offered when `SEARXNG_URL` is set** | no | 15 s | Unverified (no SearXNG configured here) |
| coordination | `ask_user(question, choices?)` | ask the user. TUI: a menu or free text. Plain chat: a prompt. Unattended: fails with "no user available" | no | 30 s | Working |
| coordination | `delegate(agent, task, context?)` | run a subagent (see [SUBAGENTS.md](SUBAGENTS.md)). Orchestrator only | no | 900 s | Working |
| coordination | `tool_search(query, limit?)` | find tools by keyword | no | 30 s | Working |
| skills | `find_skill(query)` | search installed skills | no | 30 s | Working |
| skills | `load_skill(name)` | return a skill's full instructions | no | 30 s | Working |

¹ "Asks first" means listed in `SILVIA_CONFIRM_TOOLS`. The default is
`execute_command` only, and the prompt appears only when an approver is
attached (see [SECURITY.md](SECURITY.md)).
² `write_file` and `edit_file` are not confirmed by default, but they are
confined to `FS_WRITE_ROOTS`. Add them to `SILVIA_CONFIRM_TOOLS` to be asked.

### Which tools each model gets

`ToolRegistry.names_for_role(role)`:
- **orchestrator:** all 16 usable tools (`web_search` is left out without
  SearXNG).
- **worker:** the same minus `delegate`, so 15.
- **subagents:** their profile's allowlist, minus `delegate` and `ask_user`.

A tool that isn't offered is also refused if the model calls it anyway.

## The execution path

`ToolRegistry.execute(name, arguments)`:

1. **Name repair.** Names small models use for other agents' tools are mapped,
   and the model is told the right name in a `[note]`: `bash`/`shell`/`run` →
   `execute_command`, `cat`/`read` → `read_file`, `ls`/`dir` →
   `list_directory`, `str_replace`/`edit` → `edit_file`, `find` → `glob`,
   `search` → `grep`, `fetch` → `web_fetch`. Unknown names get a
   "did you mean" list.
2. **Argument repair** (`_coerce`):
   - numbers and booleans sent as strings are converted;
   - JSON arrays or objects sent as strings are parsed;
   - an explicit `null` for an optional argument means "use the default";
   - Windows paths whose backslashes were decoded as `\n` or `\t` are restored.
3. **Validation** against the tool's JSON schema (`jsonschema`, Draft 2020-12).
   Unknown parameters and type errors return a model-facing error with what
   was sent.
4. **Permissions:** the tool's own folder/command checks, plus the approval
   prompt for confirmed tools.
5. **Run** with the tool's timeout. A timeout, permission denial or exception
   becomes a failed `ToolResult` and is never raised into the loop.
6. **Output limit** (in the harness). Results above `SILVIA_TOOL_RESULT_CHARS`
   (12,000) are cut to head and tail. The full text goes to
   `.silvia/tool-output/<tool>_<time>.txt`, and the model is told where, so it
   can page through it with `read_file`.

Background processes started with `execute_command(background=true)` log to
`.silvia/background/`.

## Adding a tool

1. Write an async handler in the matching module (`fs.py`, `process.py`,
   `system.py`, `research.py`, `coordination.py`) or a new one. Return a
   string. **Raise** on failure: don't return an error-looking string, so the
   harness records it as failed.
2. Call the permission engine inside the handler where it touches files or
   commands: `get_permission_engine().check_read(path)`, `check_write(path)`,
   `check_command(cmd)`.
3. Register it in that module's `register_all(registry)` with a
   `ToolDefinition`:
   - `name`, `description` (with usage hints: small models follow these
     better than system-prompt rules), a JSON-schema `parameters` object,
     `category`, `tags` and `timeout_seconds`;
   - `requires_permission` is informational.
4. Decide exposure:
   - hide it from a tier in `ROLE_HIDDEN_TOOLS`;
   - make availability conditional in `_usable`;
   - add it to subagent profiles' `tools_allowed` lists.
5. Add tests in `silvia/tests/test_tools.py`, then run the worker benchmark: a
   new tool description changes what the worker sees.

Don't put benchmark answer strings (such as class names a task searches for)
into tool descriptions or tests. Benchmark tasks grep this repository, and a
stray match once broke BM-042.
