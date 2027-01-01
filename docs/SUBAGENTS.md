# Subagents

A subagent is a separate harness run with its own fresh context, tool
allowlist, tool budget and timeout. It reports back to the agent that started
it. Code: `silvia/orchestration/agent_manager.py` (`AgentManager`,
`AGENT_PROFILES`) and the `delegate` tool in `silvia/tools/coordination.py`.

## How delegation works

```mermaid
sequenceDiagram
    participant O as Orchestrator (main harness)
    participant D as delegate tool
    participant M as AgentManager
    participant S as Subagent harness
    O->>D: delegate(agent="explorer", task="...", context="...")
    D->>M: spawn_agent(profile, task)  — checks depth and active limits
    M-->>D: agent_id
    D->>M: run_agent(agent_id)
    M->>S: Harness.run(profile prompt + task, tools=allowlist,<br/>max_tool_calls=budget, timeout)
    S-->>M: final message (the report)
    M-->>D: report
    D-->>O: <subagent-result agent=".." id=".." state="completed" tool_calls="N"> report </subagent-result>
```

- **Who can delegate:** only the orchestrator is offered `delegate`. The
  worker isn't: with a 16k window, worker-to-worker delegation only added
  latency. Subagents never get `delegate` or `ask_user`
  (`SUBAGENT_DENIED_TOOLS`), so in practice nesting stops at one level.
- **What the subagent sees:**
  - its profile's instructions;
  - a fixed framing: you are a subagent, you cannot see the earlier
    conversation, nobody can answer questions mid-task, and your final
    message is your report;
  - the session facts the main agent also gets
    (`silvia/orchestration/context.py`): the computer, working directory,
    shell, file roots and date;
  - the task, plus the optional context.

  It does not get the rest of the main system prompt or the conversation,
  so the task text must carry the goal, constraints and specific files.
  The `delegate` description tells the model so.
- **Model:** a profile's `role` picks the tier: `planner` uses the
  orchestrator, every other profile the worker.
- **Limits:**
  - `MAX_ACTIVE_SUBAGENTS` (8) running at once;
  - `MAX_DELEGATION_DEPTH` (3);
  - per profile: a tool budget and a 120 s timeout;
  - 15 iterations.

  A timeout or error is returned as `state="failed"` with the reason, never
  as a made-up answer.
- **Concurrency:** `delegate` waits for its subagent to finish, and the
  harness runs a reply's tool calls one at a time. So several `delegate`
  calls in one reply run **sequentially**: subagents do not run in parallel
  at this checkpoint.
- **Interruption:** cancelling the parent turn (Ctrl+C in the TUI) cancels
  the subagent too. It is recorded as `cancelled`.
- **Visibility:** the agent manager emits `subagent_spawn`, `subagent_status`
  and `subagent_result`. Events from the subagent's own harness carry its id
  as `source`, so the TUI shows its tool calls indented under it, and
  `/agents` lists the session's runs.

## Profiles

Shown by `silvia agents list`:

| Profile | Tier | Tool budget | Tools | Purpose |
|---|---|---|---|---|
| `general` | worker | 20 | all usable tools except `delegate`, `ask_user` (and `web_search` unless SearXNG is set) | general tasks |
| `coder` | worker | 30 | `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `execute_command` | write, debug, refactor code |
| `explorer` | worker | 25 | `read_file`, `list_directory`, `glob`, `grep` | map a repository, find things (read-only) |
| `researcher` | worker | 15 | `web_fetch` (+ `web_search` when `SEARXNG_URL` is set) | web research; content treated as untrusted |
| `file_manager` | worker | 20 | `read_file`, `write_file`, `edit_file`, `list_directory`, `glob`, `execute_command` | organise files |
| `debugger` | worker | 25 | `read_file`, `execute_command`, `glob`, `grep` | find root causes, run tests |
| `planner` | orchestrator | 0 | none | break a task into ordered steps |
| `verifier` | worker | 15 | `read_file`, `execute_command`, `grep`, `glob` | check a task was really done |

Permission checks apply to subagents exactly as to the main agent: roots, the
dangerous-command block and approvals.

## Running one directly

```powershell
silvia agents run explorer "Which file defines the PermissionEngine class? Search C:\path\to\CMD-CTR."
```

This prints the `<subagent-result>` block. The exit code is 1 if the report
says `state="failed"`.

## Status

| Feature | Status |
|---|---|
| Delegation by the orchestrator, profiles, allowlists, budgets, timeouts, result blocks | Working (tested in `test_agent_manager.py`, used live in the TUI) |
| Event tagging and TUI display of subagent activity | Working |
| Parallel subagents | Planned (the limits exist, but tool calls run sequentially) |
| Nested delegation | Not possible (denied by design); the depth limit is a safeguard |
| Per-profile token budget (`max_tokens_budget`), `output_format`, `working_directory` | Defined in `SubagentConfig`, **not enforced or used** |
| User-defined profiles | Planned (profiles are a fixed dict in code) |

## Adding a profile

Add an entry to `AGENT_PROFILES` in `agent_manager.py`:

```python
"reviewer": SubagentConfig(
    role=AgentRole.WORKER,
    objective="Review a change for bugs.",
    system_instructions="You are a code reviewer. ...",
    tools_allowed=["read_file", "grep", "glob"],   # [] = every usable tool
    max_tool_calls=20,
),
```

Then:
- the `delegate` description lists it automatically;
- `silvia agents list` and `/agents` show it;
- add a case to `test_agent_manager.py`.
