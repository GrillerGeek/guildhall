# Guildhall

*A gathering place for adventurers.*

A TDD-ordered coding agent harness for Claude Code, with a portable skill for
Claude and Codex. Mordain uses the model configured for the parent session.

## The guild

**Mordain the Keeper** — the Guildmaster — is embodied in the `/quest` command itself. He is not a dispatchable adventurer. When you issue a quest, Mordain is the one planning, picking mode, dispatching adventurers, and verifying their handoffs. His `Write` access is scoped narrowly to the quest's plan file at `docs/guildhall/plans/*.md` — a forcing function that keeps him from doing the adventurers' code-writing work.

The eighteen adventurers:

| Adventurer | Agent | Role | Model |
|---|---|---|---|
| **Aldric Stonemap** *(optional)* | `architecture-reviewer` | Cartographer. 2–3 alternatives with trade-offs; recommends one. | Opus |
| **Seraphine Dawnveil** | `test-author` | Oracle. Red tests from the Spec; never reads implementation. | Sonnet |
| **Bruga Ironseam** | `feature-implementer` | Smith. Green code from the blueprint. No scope creep. | Sonnet |
| **Tink Whiffletree** *(optional)* | `refactorer` | Enchanter. Narrow scoped refactors; preserves behavior. | Haiku |
| **Vera Nightwhistle** *(gated: UI)* | `ui-test-author` | Playwright. Drives Playwright E2E tests against the running app. | Sonnet |
| **Oriana the Watcher** | `security-reviewer` | Sentinel. Always-on. Reviews diff for authn / authz / secrets / injection. | Opus |
| **Cassian Inkwell** | `docs-writer` | Scribe. Always-on. Updates named doc surfaces + docstrings on touched code. | Sonnet |
| **Vance Quillmark** *(gated: server runtime code)* | `observability-reviewer` | Chronicler. Reviews log structure, error capture, redaction, silent failures. | Sonnet |
| **Thalia Stormgale** *(gated: I/O / concurrency)* | `reliability-reviewer` | Stormwarden. Reviews timeouts, retries, idempotency, degradation. | Opus |
| **Cassia Thornquick** *(gated: DB / hot paths)* | `performance-reviewer` | Smith of cycles. Reviews N+1, unbounded loops, hot-path allocations. | Sonnet |
| **Garran Dunwall** *(gated: deployed service)* | `ops-readiness-reviewer` | Quartermaster. Produces deploy plan / alerts / rollback / on-call notes that Rook folds into the PR. | Sonnet |
| **Ysolde Hollowmoor** *(gated: schema / migrations)* | `migration-safety-reviewer` | Gravedigger. Reviews migrations for lock contention, irreversibility, backfill safety. | Opus |
| **Lior Brightpath** *(gated: UI; pairs with Vera)* | `accessibility-reviewer` | Lampbearer. Reviews UI for keyboard, focus, ARIA, contrast, alt text, motion. | Sonnet |
| **Rook Mossbrook** | `pr-author` | Herald. PR title + body to stdout; never creates the PR itself. | Sonnet |
| **Tabs Grinspoon** *(optional)* | `plugin-validator` | Apprentice. Mechanical lint of Claude Code plugins. | Haiku |
| **Pip Quickfoot** | `prototype-builder` | Scout. Fast spikes, no tests, disposable code. | Sonnet |
| **Kael the Tracker** | `debug-investigator` | Ranger. Finds root cause; does NOT fix. | Sonnet |
| **Wren Mistwalker** *(gated: fog + exploration lineage)* | `fog-cartographer` | Wayfinder. Writes quest-discovered unknowns back to the linked IDD Exploration. | Haiku |

These Model entries mirror native Claude frontmatter defaults. Explicit supported
user model choices can override dispatch settings.

Plus one diagnostic: **`model-echo`** — dispatched only when you ask for a model
diagnostic, requested on a model different from its frontmatter to collect an
unverified hint. Its self-report cannot establish
which model executed or which host setting took precedence. Trusted host
metadata is required; otherwise observed identity stays `unknown`.

Full character sheets in [`CHARACTERS.md`](CHARACTERS.md).

## Installation

Version **0.19.0 adds collaborative planning review**. Optional Jev-assisted
routing and its setup skill, removed in 0.18.0, remain absent.
The [installation guide](https://github.com/GrillerGeek/guildhall/blob/main/docs/installation.md)
covers this repository's Codex, Claude and standalone routes, updates and removal.
The separate marketplace below is not updated by this change.

### From the marketplace (recommended)

Guildhall is distributed through the [grillergeek-plugins marketplace](https://github.com/GrillerGeek/skills). Run these once inside any Claude Code session:

```
/plugin marketplace add GrillerGeek/skills
/plugin install guildhall@grillergeek-plugins
```

### From a local clone

```bash
# Replace <path-to-repo> with the directory where you cloned guildhall
claude --plugin-dir <path-to-repo>/plugin
```

### Keeping up to date

Restart Claude Code to pick up the latest version. If using `--plugin-dir`, pull first:

```bash
cd <path-to-repo>
git pull
```

## Flow at a glance

For a feature quest, Mordain runs: **(optional Aldric) → Seraphine → Bruga → (optional Tink) → parallel fan-out (Oriana + Cassian always; Vance / Thalia / Cassia / Garran / Ysolde / Vera / Lior gated by trigger) → Rook** — with a committed `plan.md` opening the quest and a PR draft closing it. The plan file's `## Reviewers selected` section records which gated reviewers fired and why.

Prototype mode skips to Pip. Debug mode starts with Kael.

## Issuing a quest

```
/quest <task description>
```

Examples:

```
/quest Build a Python CLI that polls Recreation.gov availability for a campground ID.
/quest Implement the reservation feature from spec docs/specs/2026-04-18-reservations.md
/quest The /api/reservations endpoint is returning 500s — figure out why.
```

The orchestrator picks the mode (prototype / feature / debug) and dispatches the right worker(s) in TDD order.

## Quests on a schedule

`/quest` composes with Claude Code's loop primitives — no extra configuration needed:

```
# Babysit a PR: re-run every 30 minutes until you cancel
/loop 30m /quest Address new review comments on PR #12 and fix any failing CI.

# Recurring maintenance as a scheduled cloud routine
/schedule a nightly routine that runs: /quest Apply patch-level dependency bumps and verify the full suite stays green.
```

Two rules of thumb keep scheduled quests cheap and safe:

1. **Give the task text a verifiable stop condition** ("until CI is green", "only patch-level bumps") — Mordain's gates handle correctness within a run, but the loop needs to know when a run has nothing to do.
2. **Match the interval to how often the underlying state actually changes.** A PR that gets one human review a day does not need a five-minute loop.

Docs-fast-lane and debug quests loop cheaply. Full feature quests on a schedule are best reserved for well-defined recurring work (dependency upgrades, triage sweeps) — the spec-or-route-to-`spec-author` rule still applies on every iteration.

## Design principles

1. **Each adventurer has ONE job.** No multi-purpose coder.
2. **Prototype-mode ≠ feature-mode.** Different ceremony, different bars.
3. **Independence as a guardrail.** test-author is independent of feature-implementer. debug-investigator does NOT fix.
4. **Consume IDD artifacts directly.** test-author and feature-implementer both read IDD Spec files (Expectations, Boundaries) as first-class inputs.
5. **Literal-friendly for Opus-tier models.** Prompts state the contract explicitly — inputs, outputs, in-scope, out-of-scope. No hand-waves. (The prompt style was tuned on Opus 4.8 and carries forward.)
6. **Hard rules get hooks, not just prose.** Mordain's plan-file-only `Write` rule is enforced by a deterministic plugin hook, not only by instructions (see below).

## Hooks the plugin installs

Installing Guildhall registers two small hooks (`plugin/hooks/`), both stdlib-Python and both inert outside quests:

- **`quest_flag.py`** (UserPromptSubmit) — marks the session "quest in flight" when you submit `/quest` (or `/guildhall:quest`), and clears the mark on your next non-quest prompt.
- **`quest_write_guard.py`** (PreToolUse on `Write`) — while a quest is in flight, denies any **main-agent** `Write` outside `docs/guildhall/plans/*.md`, with a message steering Mordain to dispatch an adventurer instead. Adventurers (subagents) are never touched — their write access is governed by each agent's own tool list.

This is the deterministic backstop for the design rule that Mordain plans and dispatches but never writes code himself. Ordinary (non-quest) sessions are unaffected. Hooks load at session start, so the guard first takes effect in the next session after installing or updating the plugin.

## Integration with IDD-framework

Guildhall is the implementation-side complement to the [IDD-framework](https://github.com/grillergeek/idd-framework) plugin. IDD handles specs (Intentions → Expectations → Spec → review); Guildhall handles code (plan → test → implement → refactor) from those specs. For how the two map onto the broader seven-stage AI coding workflow (Grill → Research → Prototype → PRD/Plan → Issues/Tasks → Implement → Review), see [How Guildhall fits the AI coding workflow](https://github.com/GrillerGeek/guildhall/blob/main/README.md#how-guildhall-fits-the-ai-coding-workflow).

## Cost posture

The orchestrator inherits the parent session model. The roster supplies native
worker defaults; Fable remains forbidden for Claude adventurers. Assess model
changes by completed-task quality, retries and measured usage, not token price
alone. Plan records retain evidence, but requested settings and model self-reports
do not establish execution identity or billing. Missing usage/cost stays unknown;
subscription usage cannot be converted into an assumed API bill.

Supported explicit per-dispatch user selections take precedence over role model
choices and native roster/frontmatter defaults. Portable workers use supported
host/user settings without inventing equivalents for Claude aliases. Host
settings may override or substitute a request; record trusted observed settings
separately or `unknown`. Model-echo self-reports are diagnostic hints, not proof
of execution identity or cost.

## Portable quest skill

Version 0.19.0 ships `skills/guildhall-quest/SKILL.md` for capable
non-Claude hosts. It bundles its role references and uses host-native independent
workers. The Claude command/agent/hook route documented above is preserved;
standalone installation does not register those native Claude components.

## Following a quest

Every planned quest keeps a progress record beside its plan,
`docs/guildhall/plans/<slug>/progress.json`, so you can see how far along it is
and how much is left without reading the plan. Mordain seeds it with the
quest's milestones, marks the ones that may repeat (and how many passes are
planned), and lists every point where he expects to need you. He updates it as
work moves, through the bundled `progress.py` helper only.

Three ways to watch the same record:

- **Claude Code:** the `guildhall-tavern` pane draws the journey, the current
  milestone's card and your next checkpoint above the adventurer tree.
- **Any terminal** (an AgentPanel or tmux split next to Codex, for example):

  ```bash
  python3 <plugin>/skills/guildhall-quest/scripts/progress.py --root . watch
  ```

- **A browser** (Codex desktop, Claude desktop or anything else):
  `… progress.py --root . watch --web` prints a local `127.0.0.1` address.

`watch` follows the newest active quest and waits when none is running, so one
pane can stay open all day. The installed path carries the version number, so a
shell shortcut that always picks the newest installed helper (Codex or Claude)
saves retyping it after upgrades. Add to `~/.zshrc` (or `~/.bashrc`):

```bash
quest-watch() {
  local helper
  helper=$(ls -d ~/.codex/plugins/cache/*/guildhall/*/skills/guildhall-quest/scripts/progress.py \
                 ~/.claude/plugins/cache/*/guildhall/*/skills/guildhall-quest/scripts/progress.py 2>/dev/null \
           | awk -F/ '{for(i=1;i<=NF;i++) if($i=="guildhall"){print $(i+1)"\t"$0; break}}' \
           | sort -t$'\t' -k1,1V | tail -1 | cut -f2)
  [ -n "$helper" ] || { echo "quest-watch: no Guildhall progress helper found" >&2; return 1; }
  python3 "$helper" --root "${QUEST_ROOT:-$PWD}" watch "$@"
}
```

Then run `quest-watch` (or `quest-watch --web`) from the project root.

Colors carry one meaning each: green done, blue working, violet repeating,
amber waiting on you. A quest whose helper is unavailable carries on without a
record; the plan notes why.

## Collaborative planning review

Mordain discovers review tools available in Cassian's actual worker context.
Prefer a native Claude artifact or editable Codex Space Page, then the optional
OpenCode/Pi local companion, then portable Markdown/HTML plus conversation.
An `Artifact` allowlist entry does not establish account access. Missing tools
must be reported; no native feature or hook equivalence is inferred.

Cassian's explicit **review-document** mode receives bounded approved inputs,
named outputs, creation permission and the selected surface/authority. It owns
those review documents and hosted output; its post-green mode stays separate.
Mordain still writes only the plan (and the progress record, through `progress.py`). The review helper is scoped bookkeeping/transport,
not an adventurer or a way around that rule. Portable role scopes remain
instructions unless the host actually enforces them.

One stable, private-by-default workspace accompanies each plan. Review prose,
standalone HTML and bounded decision records live beside it; runtime tokens,
bindings, request journals and raw logs stay outside the repository. Reconcile
on save/proceed, handoff, resume and closure. Preserve conflicts and partial
saves; an uncertain hosted save never authorizes creating another Page.

Only the designated owner, otherwise the initiating user, supplies acceptance.
AI replies and controls are proposals; checkpoint completion means synchronization.
Changed IDD inputs return to their authoring/review workflow. Keep review HTML,
solution proposals and Page chats out of Seraphine's Spec/API/test handoff.

Native supported file/host tools can save the portable record without Python.
The optional POSIX Python helper, limits and recovery procedure are documented in
[installation](../docs/installation.md#optional-planning-review-helper) and the
[canonical contract](portable/references/collaborative-planning.md). Review-specific
live acceptance for all four hosts remains pending; synthetic transports and
packaging checks establish only their recorded scope.
