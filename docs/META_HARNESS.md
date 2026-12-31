# Meta-harness

**Status: Partial. An early prototype; don't rely on it to change SILVIA.**

The meta-harness tries to improve SILVIA's configuration by experiment:
measure, change one setting, measure again, and keep the change if it helped.
Code: `silvia/meta_harness/experiment.py` (`MetaHarness`).

## What it does today

```mermaid
flowchart LR
    B[baseline benchmark<br/>routing · instruction_following · permissions] --> P{propose one change}
    P -->|a model is online| LLM[ask the orchestrator or worker<br/>for a JSON change]
    P -->|no model| HEU[heuristic:<br/>EXECUTION_PROFILE=worker_first]
    LLM --> C[candidate benchmark<br/>with the change applied to silvia.config]
    HEU --> C
    C --> D{improvement > 2 points?}
    D -->|yes| ACC[ACCEPTED]
    D -->|no| REJ[REJECTED]
    ACC --> SAVE[(.meta_harness/exp_id.json)]
    REJ --> SAVE
```

| Command | Behaviour |
|---|---|
| `silvia meta-harness run [--iterations N]` | runs N experiments (default `META_MAX_ITERATIONS`, 5) and saves each |
| `silvia meta-harness status` | lists past experiments with baseline, candidate, delta and status |
| `silvia meta-harness promote <id>` | for an ACCEPTED experiment, sets its values on `silvia.config` **in the running process only** |
| `silvia meta-harness rollback <id>` | marks the experiment REJECTED with a note |

Each experiment record holds the baseline and candidate benchmark results, the
proposed change and its rationale, the scores and the timestamps.

## Limitations (read before using)

- **Promotion does not persist.** `promote` edits module attributes of the CLI
  process, which then exits. No `.env` or file is written. To adopt a change,
  set the variable yourself.
- **Rollback restores nothing.** It only re-labels the experiment.
- **Only `config.py` attributes can be changed**, and only ones read at call
  time take effect. The docstring's targets (system prompts, tool
  descriptions, routing policies) are not implemented.
- **The heuristic proposal is a no-op.** `worker_first` behaves exactly like
  `full_routing` (see [ORCHESTRATION.md](ORCHESTRATION.md#execution-profiles)).
- **Narrow evaluation.** By default only the routing, instruction-following and
  permission categories run: 9 tasks, 5 of which need no model. One run per
  side at the configured temperature is noisy, so the 2-point threshold can
  accept noise.
- **No isolation.** Benchmarks run against the live tree with no approver, as
  in [BENCHMARKING.md](BENCHMARKING.md#unattended-execution).
- `META_TOKEN_BUDGET` and `META_EXPERIMENT_TIMEOUT` are defined but not
  enforced.
- No experiments have been run on this machine (`.meta_harness/` is empty).

The harness improvements of December 2026 were made the manual way instead:
- benchmark snapshots of both variants against the same tree;
- repeats at temperature 0;
- a written record of what was adopted and what was rejected
  ([OPENCODE_HARNESS_COMPARISON.md](../OPENCODE_HARNESS_COMPARISON.md)).

That procedure is what Phase 3 of the [ROADMAP](ROADMAP.md) would automate.

## Planned (Phase 3)

- Persist promoted changes to `.env` with a backup, and make rollback restore
  the previous values.
- Candidate changes to prompts and tool descriptions, evaluated in an isolated
  git worktree or package snapshot, not the live tree.
- Repeated runs with variance estimates and a significance threshold, over the
  full model-backed suite.
- Token and time budgets enforced per experiment.
- Human approval before anything is promoted. That part is already the
  design: nothing is applied automatically.
