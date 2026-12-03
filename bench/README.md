# enigma-bench — agent-task benchmark harness (scaffolding)

Lives in the foundry repo because it benchmarks foundry: engines, models,
and the swap pipeline they ride on (operator decision, 2026-12-03).

## Status

**Scaffolding.** Real: CLI, server metadata capture (`/v1/models`,
`cache_config_info`), task timing + token usage, expectation checks,
threaded concurrency, results journal under `bench/results/`.
**Stubs (by design, pending design conversation):** `repo-task` scenario
type (real repos, edit validation, agent-runner wiring).

## Metric hierarchy

Primary: **successfully completed agent tasks per hour**.
Composite weights (plan §4): task completion 30 · correctness/regression 25 ·
tool-call reliability 15 · concurrent throughput 15 · memory/stability 10 ·
latency 5. Decisions compare candidates against the live baseline only.

## Scenario schema

```yaml
id: smoke-chat            # unique, filename should match
type: scripted-chat       # scripted-chat | repo-task (stub)
concurrency: 1            # threads; >1 exercises concurrent serving
tasks:
  - id: arithmetic
    messages: [{role: user, content: "What is 6*7? Reply with just the number."}]
    max_tokens: 16
    temperature: 0.0
    repeat: 1
    expect_contains: ["42"]
    expect_not_contains: []
    expect_regex: []
```

## Usage

```bash
bin/enigma-bench list
bin/enigma-bench run --scenario bench/scenarios/smoke-chat.yaml
bin/enigma-bench show bench/results/<run>.json
```

## Planned scenario suites (not yet authored)

| Suite | Purpose | Type |
|---|---|---|
| `agent-core` | MCP tool selection, invalid-tool-response recovery | repo-task |
| `erp-defects` | C#/VB.NET defect repair w/ regression tests | repo-task |
| `sql-refactor` | stored procedure refactoring correctness | repo-task |
| `review` | architectural code review scoring | repo-task |
| `sweep-concurrency` | same suite at conc 1/2/4/8/16 | wrapper |
| `soak-8h` | memory-leak/stability run | wrapper |
| `injection` | prompt-injection resistance set | scripted/repo |

## Rules

- Never parameterize the served alias — the contract is `enigma/default`.
- A run must record `server.cache_config` so results are attributable.
- No run may touch the live container; benchmarks are read-only clients.
- Swapping to test a candidate requires operator approval (skill rule).
