# Changelog

## 0.24.0 — Unreleased

- Dispatch adventurers in the foreground. Current Claude Code runs subagents in the background by default, and a Sonnet parent dispatched every adventurer that way, waited on completion notifications and sometimes scheduled fallback wakeups. A wakeup that fired after the quest report replaced the report as Mordain's final message. With foreground dispatch, four Sonnet-parent eval runs made 14 to 21 parent calls instead of 29 to 40, and Shed v3 cost about a third less with all planted doc conflicts still reported. Foreground calls in one message still run together, so the review fan-out stays parallel.
- Add shared craft skills, preloaded through agent frontmatter: `guild-test-craft` (test-author, ui-test-author), `guild-docs-craft` (docs-writer, pr-author) and `guild-review-craft` (the seven post-green reviewers). Each role keeps its own contract; the skill applies on top of it. The portable bundle links a copy from each role. Mordain routes stale user-facing text that docs-writer lists into the review fix round.
- Resolve contract drift found by `/doctor prompt-audit`: the runbook goes to pr-author's own `## Runbook` section and Mordain's body check includes it; Vera has a gating row; pr-author detects the platform itself unless named; contradictory rules in model-echo, test-author, feature-implementer, performance-reviewer, migration-safety-reviewer and plugin-validator become one rule each; prototype-builder addresses the user rather than a named person and no longer promises a mid-dispatch question; remaining capitalized emphasis and fossil migration sentences are removed.
- Eval harness: `quality` and `rescore` accept relative run paths; Sonnet-parent arms compare the working tree with main.

## 0.23.0

Ships 0.21.0 and 0.22.0 below, which were never released on their own.

- Add a doc consistency check to `/quest` feature mode, before RED. Mordain compares the spec with the IDD documents it was derived from. It checks the copied Expectations against their files, each edge case against its own description, and the Product's decisions and glossary against the spec, including decisions no spec repeats. It also checks the Product against itself. The spec is corrected through `docs-writer` before tests are written. Conflicts in higher-ranked documents go to the user as open items. Every disagreement is recorded in the plan and reported at quest close. In three runs of the Shed v3 eval task, an Opus parent already did this without being told to (15 of 15 planted conflicts reported, against 13 of 15 for plain Claude Code). Writing it down keeps the behavior from depending on the parent model.
- Settle an unclear Expectation from the documents above the spec, or ask the user, instead of routing it to `spec-reviewer`, which reviews finished output against a spec.
- Make the same rule hold where an adventurer returns an ambiguous spec, and in Bruga's own process, which no longer routes to `spec-reviewer`.
- `docs-writer` accepts a list of corrections in place of a diff for pre-RED spec and plan corrections.
- Judge a gate by its own output, not by the exit status of a command that also carries a progress update, since a refused update exits 2.
- Eval harness: a grep of any directory above the implementation counts as reading it; resume counts what rate-limited runs already spent; the dashboard shows the known-risk verdicts.

## 0.22.0 — shipped in 0.23.0

- Write rules as plain statements with their reasons: remove capitalized emphasis (MUST, NEVER, ONLY, Do NOT and similar) from `/quest` and every agent prompt. No rule was added or dropped.
- Remove the prose `EFFORT:` lines from agent prompts. They set nothing; a real effort setting would change cost and is left for its own measured change.
- Drop the instructions to quote the Expectations back to oneself (Mordain) and before deviating (Bruga); Bruga now stops and reports a conflict instead.
- Choose the mode from what the user wants at the end instead of a keyword table.
- Remove the "more than 3× a comparable quest" cost rule: Mordain cannot see token cost, so it could not apply it.
- Remove stale model tuning notes (an Opus 5 recommendation for Mordain's seat, "literal interpretation" reasoning for the handoff template).

## 0.21.0 — shipped in 0.23.0

- Stop dispatching `model-echo` on every quest; it runs only when the user asks for a model diagnostic. Its reply was never evidence of the executing model.
- Batch progress-record updates: one `progress.py` chain per handoff, attached to a command Mordain is already running, instead of a standalone turn per event. Every Mordain turn re-reads the whole quest context, so these turns were the largest avoidable cost in measured runs.
- Narrow two gated reviewer triggers to deployed services: observability (Vance) fires for server request handlers, jobs, workers and webhooks, or a diff that changes logging or telemetry; ops-readiness (Garran) fires for behavior of a deployed service, not desktop apps, CLIs, libraries or plugins. The bias to fire on ambiguity is unchanged.

## 0.20.1

- Shorten the Claude plugin marketplace description to meet the 500-character limit.
- Add a plugin validator check that rejects descriptions longer than 500 characters.

## 0.18.0 — Unreleased

- Remove Jev-assisted model routing, its setup skill, policy/approval helpers, catalogs, qualification studies and bundled routing resources.
- Restore ordinary host dispatch with explicit supported user/role choices and native Claude roster defaults; preserve specialist roles, hooks and workflow gates.
- Stop reading legacy global/project routing policies or requiring routing credentials. Existing personal configuration files remain untouched.

## 0.17.5 — Unreleased

- Add a pre-RED drift check: when commits since the spec's approval base (`approved_at`, or the last commit touching the spec) touch named paths, Mordain reports stale lines, moved targets, flipping tests, changed counts and design drift, and routes corrections through docs-writer before RED. Briefs quote API names from the spec or plan, never from memory.
- Quote the spec's edge cases verbatim in every brief; post-green reviewers check them before calling a path dead, and Mordain rejects findings that contradict a quoted row, recording the rejection in the plan.
- State commit authority in every writing role: test-author, feature-implementer, refactorer, ui-test-author and docs-writer commit only their own files by pathspec and return the SHA (unless Boundaries forbid commits); fog-cartographer does not commit. Mordain verifies each commit's file set.
- Require multi-size hostile-input timing guards for regex/parser Expectations on untrusted input; security and performance reviewers flag overlapping quantifiers `high` unless such a test exists, and review-fix rounds that touch these patterns are re-reviewed and stay open until the probe passes.
- Default task preparation to unknown context requirements unless the handoff establishes a hard minimum, on Claude and Codex.
- Explain candidate exclusions in local routing receipts without paid diagnostics; preserve hard constraints and legacy receipts.

## 0.17.4 — Unreleased

- Add documented Sonnet 5.5 preferences to both Claude catalogs without changing native aliases.
- Bind optional reviewed alias versions and default effort to control approval; preserve unknown mappings and legacy v5 packets.
- Refresh supported Claude profiles without studies or automatic effort overrides; keep Codex catalog discovery unchanged.
- Integrate the already-approved routing stack into main after its PRs merged into their intermediate base branches.

## 0.17.3 — Unreleased

- Add bounded handoff chunks and host-visible completeness checks with budgeted recovery.
- Exclude incomplete/unknown live inputs before optional grading and model comparisons.
- Record ordinary-work feedback without extra model calls, automatic training or policy changes.

## 0.17.2 — Unreleased

- Make Dynamic routing the ordinary automatic-selection wizard path on Codex and Claude.
- Separate intentional role locks from reviewed default/role fallbacks; preserve Claude roster defaults.
- Ship complete independent setup/quest integration, migration and outbound-data guidance.

## 0.17.1 — Unreleased

- Supply Jev with controlled task briefs and distinct reviewed profile preferences.
- Pin host-scoped catalogs; preserve unknown measurements and exclude unsupported profiles.
- Keep model identities, arbitrary catalog prose and provenance local.

## 0.17.0 — Unreleased

- Add schema-v5 dynamic routing with control-based approval and no study requirement.
- Preserve legacy qualified routing, scope precedence, explicit overrides and quest budgets.
- Require a valid fallback and suspend when observed router identity changes.

## 0.16.0 — Unreleased

- Add `guildhall-routing-setup`, a conversational wizard for global/project setup, settings changes, diagnosis and disabling.
- Suggest shadow mode for new users and preview supported profiles, scope, outbound data and prerequisites before activation.
- Ship complete independent quest/setup skills generated from shared routing resources, and verify both installation routes.

## 0.15.0 — Unreleased

- Add global per-host routing defaults, optional full project overrides and explicit opt-out.
- Persist source-bound activation across projects and sessions with host/evidence checks, expiry and revocation.
- Bundle offline configuration preview, preparation and status with atomic conflict-checked writes.
- Preserve legacy policies, qualification and quest-local state; deleting a project policy now restores global inheritance.

## 0.14.0 — Unreleased

- Make all 18 specialists eligible through explicit schema-v4 role allowlists.
- Preserve legacy schemas, qualification gates, role contracts and off defaults.
- Add installed role matrix, migration instructions and synthetic study fixture seeds.

## 0.13.0 — Unreleased

- Add development headroom diagnostics before paid holdout work.
- Add isolated study worktrees, non-replaying claims, actual artifact grading and frozen exports.
- Separate quality, missing-evidence and efficiency outcomes without relaxing qualification.

## 0.12.0 — Unreleased

- Add read-only preflight and task-owned Claude/Codex capture inspection.
- Separate configuration and execution evidence in explicit routing schema v3.
- Bind qualification to objective and detect host/alias/evidence drift.
- Document desktop capture limitations without treating requests as observation.

## 0.11.0 — Unreleased

- Add offline, scoped subscription-usage normalization with replay and retry accounting.
- Add explicit routing schema v2 for role/category measurement facts; retain v1.
- Ship subscription setup and unknown-cost examples without fabricated billing.

## 0.10.1 — Unreleased

- Bundle the routing guide and evaluator for standalone installations.
- Enforce Python 3.12 before routing requests, preserving trusted quest state.
- Replace policy candidate IDs with opaque transport labels.
- Verify installed tools and links after source removal.

## 0.10.0 — Unreleased

- Add optional Jev-assisted specialist model routing through one bundled helper
  shared by native Claude and portable Claude/Codex. Off is the default; shadow
  retains baseline dispatch and adaptive is limited to evaluated docs/PR roles.
- Add strict policy/request schemas, off-mode examples, explicit activation,
  host/profile evidence checks, bounded requests, per-quest failure state and
  decision receipts. User selections retain precedence within host constraints.
- Add an offline evaluator comparing static, deterministic and Jev records per
  role/category. Synthetic results never qualify profiles or enable routing.
- Correct model-echo guidance: self-report is a diagnostic hint, not proof of
  executed model, routing precedence or cost. Frontmatter tiers remain defaults.
- Document setup, data sharing, fallback and disabling. Enabled routing requires
  Python 3.12+ and external calls need the host's `TYPESAFE_API_KEY`; ordinary
  off-mode dispatch remains independent of Jev and the routing runtime.

No live-qualified profile, measured savings or live Jev/host qualification ships
with this release. See the [verification report](docs/reviews/2026-09-21-jev-routing.md)
for offline tests, installation evidence and remaining limits. This candidate
becomes available through the repository's `main` installation routes after merge;
the separate external marketplace is not updated here.
