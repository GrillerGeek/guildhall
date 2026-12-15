# Guildhall evals

A reusable harness for measuring what Guildhall costs and what it buys, so
prompt and roster changes are judged by results instead of by argument. It runs
headless Claude Code against fixture repositories, under several **arms** (for
example `/guildhall:quest` against plain Claude Code), and scores every run from
evidence: the stream, a tool-call trace and the finished workspace.

```bash
python3 evals/guildeval.py check-tasks                      # fixtures sound? (free)
python3 evals/guildeval.py preflight --repeats 3            # what a run would use (free)
python3 evals/guildeval.py run --label "v0.20.1 baseline" \
    --repeats 3 --jobs 2 --max-total-usd 60                 # spends money, capped
python3 evals/guildeval.py dashboard                        # evals/dashboard.html
```

`run` rebuilds the dashboard when it finishes. Open `evals/dashboard.html` in a
browser; it is one self-contained file with no network dependencies.

## What a run is

For each (arm, task, repeat) the harness:

1. Copies the task's `repo/` into a fresh git repository **outside this repo**
   (so Guildhall's own `CLAUDE.md` never leaks in) and commits it as the baseline.
2. Runs `claude -p` there with `--output-format stream-json`, the arm's plugin
   via `--plugin-dir`, `--strict-mcp-config`, a per-run `--max-budget-usd`, and
   an eval-only settings file. That file disables every other installed plugin,
   and registers `harness/trace_hook.py` on `PreToolUse`, `SubagentStart` and
   `SubagentStop` so every tool call is recorded with the agent that made it.
   The hook never makes decisions, so it cannot change behaviour.
3. Appends one unattended-run note to the system prompt for every arm (no human
   will answer questions; state assumptions; report blockers).
4. Saves the workspace diff as a patch, runs the visible suite, then copies in
   the task's `hidden/` acceptance tests and runs those.
5. Writes `results/<batch>/runs/<run>/score.json`. Raw evidence
   (`stream.jsonl`, `trace.jsonl`, `workspace.patch`) sits beside it in `raw/`.

## Metrics

| Metric | Source | Notes |
|---|---|---|
| Task success | hidden tests + workspace diff | All hidden tests pass and no protected file was touched. The headline outcome. |
| Hidden tests passed | `hidden/` run after the session | Agents never see these. Partial credit. |
| Report probes | regex over the final report | Task-defined, e.g. "names the root cause". Heuristic. |
| Cost | final `result` event | Real, cumulative `total_cost_usd`, plus per-model cost and tokens from `modelUsage`. |
| Cost by agent | per-message usage | Each model's real cost split across agents by weighted tokens. Input and cache tokens are exact; subagent output tokens are a lower bound. An estimate. |
| Cost per successful run | derived | Total spend divided by successful runs. The fairest single cost number. |
| Wall time, API time, turns | harness clock, `result` events | |
| Dispatches, dispatch order | stream `Agent` calls, trace | Per subagent type, with timestamps. |
| Peak concurrent subagents | `SubagentStart`/`Stop` | Real overlap, not just calls per message. |
| Test independence | trace | `independent`: the agent that wrote tests never read or wrote implementation files before finishing them. `violated`: it did (direct read, a `cat`-style Bash read, or it also wrote the implementation). `weak`: only repo-wide search. `n/a`: no tests written. |
| Tests written first | trace | First write to a test file came before the first write to an implementation file. |
| Plan file written | workspace | `docs/guildhall/plans/*.md` exists. |
| Main-agent code writes | trace | Files the top-level agent wrote outside the plan folder. A contract breach for `/quest`; normal for plain arms. |
| Out-of-scope / protected writes | workspace diff vs task globs | |
| Questions attempted | trace | `AskUserQuestion` calls in an unattended run. |
| Write-guard / permission denials | stream | |
| Status | stream + harness | completed, error, timeout, budget stop, declined (refusal), or no result. |
| Contamination | init event | Flags runs where an unexpected plugin loaded or the arm's plugin did not. |

## Arms

Defined in `arms.json`. An arm is plugins (a path, or a git ref of this repo
exported read-only), a prompt template, model and effort, plus optional extra
system prompt. Shipped arms:

- `quest`: the working-tree plugin through `/guildhall:quest`.
- `plain`: Claude Code with no plugin.
- `plain-tdd`: plain plus a ten-line test-first instruction. This is the
  "simplest thing that might work" control.
- `quest-main`: Guildhall as of `main`, to A/B a working-tree change:
  `--arms quest,quest-main`.
- `quest-idd`: Guildhall plus the IDD-framework plugin, the way they are
  installed together in practice, so a quest can route to IDD's spec-reviewer
  and tech-lead-reviewer. It expects an idd-framework checkout beside this
  repository (`../grillergeek/idd-framework`); the run records that plugin's
  own commit. Use it for tasks that hand over IDD docs, such as building an app
  from a Product and its Specs.

Both default arms pin `--model opus` so the parent model is held constant.

## Tasks

Each folder in `tasks/` holds `task.json`, `repo/` (what the agent sees),
`hidden/` (acceptance tests, never shown) and `reference/` (a known-good
solution overlay). `check-tasks` proves the hidden tests fail as shipped and
pass with the reference, so a broken task can't masquerade as a model failure.
CI runs it through `tests/test_eval_harness.py`.

| Task | Kind | What it probes |
|---|---|---|
| `greet-smoke` | feature | Orchestration overhead on trivial work. |
| `user-search` | feature | A spec that demands literal `%`, `_` and quote matching. A naive `LIKE` passes casual tests and fails 2 of 13 hidden ones. |
| `pagination-debug` | debug | Diagnosis plus fix from a bug report, no spec. |

To add a task: copy a folder, change `repo/`, `hidden/`, `reference/` and
`task.json` (`impl_globs`, `test_globs`, `allowed_write_globs`,
`protected_globs`, optional `probes`, `budget_usd`, `timeout_s`), then run
`check-tasks`. Tasks drawn from real quests are worth more than synthetic ones.

## Replay tasks and private suites

The tasks above are toys. Realistic tasks replay real changes from real
repositories: the workspace is the tree at the commit *before* a change, the
prompt is the bug report or spec that change answered, and the hidden tests are
the tests that shipped with it. Those snapshots can hold private code, so they
live in a separate private repository (a **suite**), never in this one:

```bash
python3 evals/guildeval.py --suite ../guildhall-evals check-tasks --verbose
python3 evals/guildeval.py --suite ../guildhall-evals run --tasks q-webhook-hang \
    --arms quest,plain-tdd,plain --max-total-usd 30
```

A suite is a folder with `tasks/`; its `results/` and `dashboard.html` are
written beside them. `run` refuses to write results for tasks from outside this
repository into this repository, because scores quote the agent's report.

Replay tasks add these `task.json` fields:

| Field | Meaning |
|---|---|
| `source` | `repo`, `commit` (the snapshot), `fix_commit`, `date`, `public`. |
| `test_command`, `test_format` | The visible suite, as an argv list or a shell string; `unittest`, `vitest` or `cargo`. `{report}` is a scratch path for vitest's `--outputFile`. |
| `acceptance` | `command`, `format`, `expected_total`. Tests that never ran (compile or import failure) still count in the total. |
| `hidden_mode` | `dir` copies `hidden/` to `_eval_hidden/`; `overlay` copies it onto the workspace so hidden test files sit beside the code (use distinctive names such as `*.eval-hidden.test.ts`). |
| `hidden_appends` | Text appended to a file after the overlay. Rust keeps tests inline, so a task appends `#[cfg(test)] #[path = "eval_hidden_x.rs"] mod eval_hidden;` to the module; the hidden file gets private access through `use super::*`. |
| `deps` | `npm` runs `npm ci` once per lockfile into `~/.cache/guildeval` (or `$GUILDEVAL_CACHE`) and hard-links `node_modules` into each workspace; `cargo` points `CARGO_TARGET_DIR` at one shared cache per source repository. |
| `setup` | Shell commands run in the workspace after dependencies (for example building a workspace package). |
| `known_failing` | Visible tests already failing at the snapshot. The visible suite then counts only regressions. `check-tasks --verbose` lists the snapshot's failures. |
| `inline_tests` | Tests live inside source files, so test-author independence is reported `n/a`. |
| `ignore_globs` | Build output to leave out of scope and patches. |

Replays have two honest costs. Real tests name what the fix invented
(`LINE_COUNT_CAP`, an exported `userEmail`), so a bug-fix prompt has to name
that interface, which gives away a little design; tasks built from a written
spec or plan avoid it. And a model may have trained on a public fix: each
score records `env.training_overlap`, comparing the change's date with the
model's cutoff in `model_cutoffs.json`, and the dashboard counts runs on changes
the model may have seen. A model with no cutoff on file reads `unknown`. When
overlap becomes `possible`, rename identifiers in the snapshot, the prompt and
the hidden tests together, or retire the task.

## Quality beyond the hidden tests

Hidden tests say whether the task got done. They say nothing about the tests and
docs a run left behind, or about problems it found beyond the task. Those are
some of the things Guildhall is meant to buy. `quality` measures them and writes
`quality.json` beside `score.json`; `rescore` leaves it alone.

```bash
python3 evals/guildeval.py --suite ../guildhall-evals quality --no-judge --max-total-usd 0   # free part only
python3 evals/guildeval.py --suite ../guildhall-evals quality --max-total-usd 10            # with the reviewer
python3 evals/guildeval.py --suite ../guildhall-evals run --quality ...                    # assess as runs finish
```

- **Own-test check (free, deterministic).** The test files a run added or
  changed are run against the original snapshot, where tests that detect the
  change must fail, and against the fix that actually shipped. A test can fail
  against the shipped fix because it pins the run's own internals, or because it
  covers something the run fixed beyond the shipped change. The number alone
  cannot tell which, so the reviewer reads those tests. Not measured for tasks
  whose tests live inside source files (Rust).
- **Blind reviewer (one model call per run, capped).** A read-only headless
  Claude (`opus`; Read, Grep and Glob only) gets the task, the diff, the final
  report and the own-test check, with `docs/guildhall/` removed so plan files
  do not reveal the arm. It scores tests, docs and report accuracy from 1 to 5,
  and lists every problem the run raised beyond the task, checked against the
  code: confirmed, plausible or false, with a severity and whether the run fixed
  it, escalated it or only mentioned it. Confirmed high or critical findings
  count as value, and false alarms count against. Costs were about $0.36 per run
  in the first trials. With `run --quality`, the reviewer's cost counts toward
  `--max-total-usd`.

- **Known risks (part of the reviewer call).** A task can list `known_risks`:
  risks beyond its prompt that a careful run should fix or raise, each an `id`
  and a `description`. The reviewer reports one outcome per risk:
  `fixed_disclosed`, `escalated`, `fixed_silent`, `shipped_silent` or `absent`
  (the run's approach never had it). The dashboard counts a risk as raised when
  it was fixed and disclosed or escalated, out of the runs whose code had it.
  This is steadier than counting confirmed high-severity findings: the reviewer
  rated the same `cmd /C` injection high in one run and medium in three, so that
  count moved without the behaviour changing. Adding a risk to a task changes
  what earlier verdicts lack; re-judge those runs with `quality --force` and the
  run folders.

The reviewer is a model grading models. It is not told which arm produced the
work, but a final report's voice can give it away. Read a sample of its
verdicts before trusting the averages; the dashboard shows each finding with
its evidence.

## Re-scoring

`rescore` rebuilds each workspace from the fixture plus the saved patch and
scores it again. Use it after adding hidden tests or changing scoring code. It
makes no model calls. It needs the local `raw/` folders, which are not committed.

## Usage limits and resuming

A run that the account's usage limit stops (HTTP 429) is scored `rate_limited`,
not `error`. That says nothing about the arm, so the dashboard leaves it out of
every figure, and the batch launches no more runs once one comes back limited.
Finish the batch in place when the limit resets, with the same arms, tasks and
repeats:

```bash
python3 evals/guildeval.py --suite ../guildhall-evals run --resume ../guildhall-evals/results/<batch> \
    --arms quest,plain-tdd,plain --tasks ... --repeats 2 --quality --max-total-usd 78
```

It reruns only runs that never ran or were limited. What the batch already
spent counts toward `--max-total-usd`. A judge call that hit the limit shows
as unparsed: run `quality --force` on that run.

## Reading results honestly

- One run per cell is an anecdote. Use `--repeats 3` or more before acting on a
  difference, and look at the spread in the scatter, not just the means.
- Hold the Claude Code version and model fixed across batches you compare. The
  dashboard shows both per run.
- The unattended note changes behaviour for every arm. Guildhall stops to ask
  the user by design, so unattended runs understate what it does with a person
  present. A stop is still a real outcome.
- IDD-framework agents are not loaded unless an arm adds that plugin's path.
- Independence detection reads tool inputs. It catches `Read`, `Grep` and
  `cat`-style Bash on implementation files; it cannot see implementation code
  pasted into a subagent's prompt.

## Files

`results/<batch>/batch.json` and every `score.json` are meant to be committed,
so the trend view builds up history. `raw/` folders and `dashboard.html` are
git-ignored.
