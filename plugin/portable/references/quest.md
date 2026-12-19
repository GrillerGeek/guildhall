# Portable quest protocol

## Triage and mode

A quest needs a checkable destination. An exploratory wish without one routes
to an available IDD `idd-chart` skill, or a conversation to sharpen the ask.
Do not invent a feature Spec from fog.

A small, clearly scoped docs-only correction can use Cassian for the named documentation once, with an obvious
existing doc check, then report. No full feature ceremony. Prototype mode uses
Pip for a disposable spike and at least a three-item plan. Debug mode sends Kael
to investigate root cause without fixing; route a proposed fix into a scoped
refactor or a new feature cycle. Feature mode uses the complete sequence below.
Clarify only material mode/scope ambiguity; preserve decisions already made.

## Spec and IDD integration

Feature mode requires an actual Spec. If missing, invoke an available authoring
workflow (`idd-write-spec` for linked Expectations, or `idd-quick-spec` when its
Product/feature prerequisites are available). Do not invent an installed IDD
agent or fabricate approvals. If authoring is unavailable, explain the missing
input and stop before feature execution.

When the Spec uses IDD, follow its current lifecycle contract. Before any feature
writes (including tests and the plan), resolve one Spec, read all five blocks,
verify `ready` and a current `gap_check.status: passed` with zero blockers and
warnings, and read its report starting `PASS — 0 blockers, 0 warnings` with
`## Coverage`. Changed content requires a fresh gap-check. Missing/malformed gate
evidence refuses without writes; AI review is not human approval.

Restate every Boundary verbatim before execution writes and require each writer
to repeat its applicable Boundaries with a comprehension paraphrase. Follow [lifecycle bookkeeping](lifecycle.md): Mordain owns decisions and a
fresh orchestration recorder makes only verified status/report edits. This
recorder is separate from implementing adventurers. Confirm ownership and
preflight before writes; never race or bypass an existing IDD runner. Advance
to in-progress and read back the verified transition before the test author
or any other execution writer starts. A successful quest
never supplies human review, QA acceptance or `done` by itself.

Resolve the bundled architecture-reviewer and its [post-green technical review](technical-review.md)
mode before execution. This required closing Guildhall technical review is
read-only and runs after implementation and all relevant writer changes. It does
not invoke `idd-tech-review` or write an IDD review annotation. Formal IDD
technical review, when requested, remains a separate workflow under its own
writer contract. Author/reviewer ambiguity returns to the author; it is not an
excuse to have a different worker guess. Wren uses existing Exploration lineage,
never creates an absent map, and leaves decisions to `idd-resolve`.

## Model choices at every worker boundary

Use a supported explicit per-dispatch user choice before an explicit role choice,
then the host's native roster/default configuration. Invalid or unsupported
explicit choices hold dispatch rather than silently falling back. Claude native
agents retain literal model arguments and roster/frontmatter baselines; Claude
adventurers never use Fable, including full model IDs. Other hosts inherit the
user's configured model/effort unless a supported explicit override was chosen.
Do not translate Claude tiers or effort names into another host's settings.

Apply the same rule to fast lanes, pre-plan consultations, prototype/debug,
build, reviews and PR drafting. Record requested settings and trusted observed
host metadata separately; without trusted metadata, observed identity is
`unknown`. Worker self-reports do not prove applied overrides or billing.
Model choices cannot change gates, independent contexts, permissions, retry
limits, selected reviewers or lifecycle ownership.

## Plan and brief

Read applicable project guidance (`AGENTS.md`, scoped rules and the active host's
instructions), existing patterns and the full Spec. Preserve existing edits by
recording relevant file contents/modes and Git state before dispatch. Do not
reset or remove pre-existing work.

Before RED in feature mode, check for drift: take the Spec's approval base from
`approved_at: <sha>` or, as a recorded proxy, the last commit touching the Spec.
If commits since then touch paths the Spec or plan names, report stale lines,
moved targets, flipping tests, changed counts and design-changing behaviour.
Route corrections through Cassian, committed, before test-author starts; a
design change goes to the user. Quote API names and signatures in briefs from
the Spec or plan, never from memory.

Consult Aldric for genuinely novel or cross-cutting architecture before settling
the plan; surface consequential choices to the user. Routine choices matching
existing patterns can proceed with a recorded rationale.

Write `docs/guildhall/plans/YYYY-MM-DD-<slug>.md` after the applicable preflight.
Record mode, Spec path, start time, host capabilities, requested/observed models
and current status. Include Context, Dispatch sequence, Reviewers selected
(with reasons for skips), Decisions, Not yet specified, Out of scope, Lessons,
Open items and Verification evidence. Record interruptions as partial; never
roll back or reset a Spec automatically. Commit the plan only when committing
is authorized by the user/project; writing a plan is not push authorization.

Each handoff contains the role's bundled contract, task, exact input/output paths,
verbatim Spec Expectations/Boundaries and relevant conventions, allowed writes,
non-goals and an explicit completion condition. Test-author gets no implementation
context. Other workers may receive the implementation information they need.
Quote contract text accurately; do not paraphrase away an edge case or Boundary.
Quote the Spec's edge cases verbatim in every brief, reviewer briefs included. A
reviewer finding that calls a path unreachable, redundant or dead and contradicts
a quoted edge case is rejected and recorded in the plan with the row cited.

## Progress record

Keep the quest's progress record current for the user, following
[the quest progress contract](progress.md): `docs/guildhall/plans/<slug>/progress.json`,
written only through `progress.py` from this skill's `scripts/` folder. Seed it
with `init` right after the plan, declaring each `loop` and user waypoint:

- Feature: Plan → (Architecture) → Tests → Build → (Refactor) → Review → (UI walkthrough) → Draft PR.
- Debug: Plan → Reproduce → Root cause → Report.
- Prototype: Plan → Spike → Show.
- Docs fast lane: no record.

Update it as milestones and tasks move, `wait` immediately before every question or stop for the user, and
`close` at quest end. Progress bookkeeping never blocks a quest: if the helper is
unavailable, note it once in the plan and continue; after a single refused
command, keep updating the record for every later event. It never changes
dispatch, reviewers, retries, gates or any worker brief.

## Sequential build and evidence

1. Seraphine writes tests from the Spec and existing test conventions. She may
   not read implementation or change assertions to match implementation.
2. Mordain runs the suite to observe RED. Record command, exit status, failing
   error, failure and passing counts separately, and the causes. Already-green tests establish only the tested behavior. Stop the test-first
   implementation chain and audit remaining Deliverables, checks and human
   validation before reporting a no-op; do not claim the whole Spec is satisfied. An import
   failure counts as expected RED only when it names an explicitly promised,
   unbuilt deliverable. A runtime error directly witnessing absent promised
   behavior (such as NotImplementedError instead of a promised return value)
   can also establish RED. Syntax errors, broken fixtures, unrelated missing
   dependencies/configuration and unrelated runtime errors block verification.
   Preserve the runner's actual classifications; do not rename errors as assertion
   failures. If attribution is ambiguous, stop and resolve it before implementation.
3. Bruga receives the tests and a numeric goal: all N tests with accepted RED outcomes
   pass, with zero regressions among M previously passing tests. Tests are
   read-only for Bruga. Mordain verifies GREEN from actual command output and
   compares the test files to their accepted pre-implementation contents.
4. Run the project's documented additional verification (lint, typecheck, build,
   verify skill or equivalent). If none exists, record that fact. Suite and
   additional verification share ONE implementer retry. After a second failure,
   stop and preserve partial evidence; do not manufacture a clean report.
5. Dispatch Tink only for a concrete, narrow refactor justified by a convention,
   duplication or clarity issue. Verify tests remain green. On failure preserve
   the diff and report for a recovery decision; do not undo unrelated work.

At each handoff verify actual changed files against the writer's scope and the
saved baseline, including pre-existing edits. An unexpected write stops the
chain; no silent repair. A shell test's pass does not establish semantic quality
or complete protection against out-of-scope access.

## Review evidence, including uncommitted work

Capture a baseline-to-current-worktree change set, including tracked modifications,
staged changes, deletions and untracked outputs, with exact file paths and content
hashes. Distinguish pre-existing changes from quest changes using the saved
baseline. Give each reviewer this evidence and current files; do not rely on
`base..HEAD` when work is uncommitted. A Git range is sufficient only when every
quest change is committed and the range covers it exactly. Recheck evidence
after docs/UI writers; a later relevant edit invalidates an earlier review.
Rook uses the same complete evidence; commit history is context, not a substitute
for the working-tree changes. No commit or push is required to enable review.

## Post-green reviewers

Security (Oriana) and documentation (Cassian) always run for a feature. Select
additional roles from the actual diff; on a plausible trigger, include the role:

| Role | Trigger |
|---|---|
| Vance, observability | Server request handlers, jobs, workers, webhooks; or a diff that changes logging, error reporting or telemetry |
| Thalia, reliability | Network, APIs, retries, queues, concurrency or long-running jobs |
| Cassia, performance | Queries, hot paths, data-scale loops/payloads or performance criteria |
| Garran, operations | Behavior of a deployed service (rollout, monitoring, on-call); not desktop apps, CLIs, libraries or plugins |
| Ysolde, migration safety | Migrations, schema/ORM changes, SQL or backfills |
| Vera, UI tests | UI-visible Expectations or UI behavior changes |
| Lior, accessibility | UI behavior changes; static review still applies if browser access is blocked |
| Tabs, plugin validation | Plugin package changes; use the relevant host's schema/checks |

A missing browser, Playwright configuration or reachable app blocks required
UI verification; it does not turn the UI trigger off.

Select and record each role before fan-out; revisit gates when the actual diff
changes. Independent stdout-only reviewers can overlap. Cassian writes only the
named docs and Vera only named UI tests; reserve their output paths explicitly.
Writers commit only their own files by pathspec (never `-a` or `add .`) and
return the SHA, unless committing is not authorized; then they report the
uncommitted paths. Verify each commit contains exactly the reported files.
Use fresh contexts, respect host capacity and await every selected result.

Any high-severity security, observability, reliability, performance, migration
or accessibility finding stops closure. Record medium/low/info findings with
owners/follow-up. Validate docs with existing tooling when available. Route
stale user-facing text Cassian lists outside his named docs into the same fix
round as reviewer findings, or record it as an open item when the wording needs
a product decision. Run Vera's
actual UI tests. UI failures need a new feature cycle or a user decision.
A review-fix round that adds or changes a regex, pattern or parser running on
untrusted input re-dispatches the reviewer whose finding it fixes on the fix
diff, plus security-reviewer. Reviewers stay read-only and name a missing
probe; test-author writes it from the spec. Do not close the round until a
multi-size hostile-input timing probe, with input reaching the quantified path,
passes.
Tabs' structural errors stop closure; warnings are reported. Tabs' bundled
legacy checklist covers Claude packages; do not apply its Claude-only schema as
a Codex schema. Prefer the target project's declared package validator.

## Required closing technical review

After all implementation, documentation and UI-test writes, dispatch Aldric in
post-green mode with the full Spec, current worktree evidence and actual checks.
Follow [technical review](technical-review.md); await its explicit PASS/BLOCKED
result and complete coverage before report assembly or advancing to review.
Coverage must distinguish completed implementation outputs from pending
orchestration outputs as that contract specifies; lifecycle finish still verifies
every required saved artifact before advancing.
Relevant later changes invalidate this result and require a fresh review.

## Close and chronicle

For IDD, collect each worker's complete self-verification, assemble and audit
the Execution Report through the recorder, and perform the separately verified
in-progress → review transition as defined in [lifecycle bookkeeping](lifecycle.md).
Do this only after the required reviews and checks; failures remain in-progress.

After completed reviews and a passing Guildhall technical review, send Rook the plan,
base/diff/commit evidence, findings and Garran's runbook verbatim. Rook drafts a
PR title (at most 70 characters, matching repository conventions) and body with
Summary, Plan reference, Test plan, optional Runbook, Reviewer notes and a
platform-appropriate creation instruction. Rook does not create/push a PR.
Keep the runbook in its own Runbook section, as Rook's contract requires.

Wren may run alongside Rook only when the plan has actual unresolved fog AND the
Spec has nonempty Exploration lineage. Give Wren the one existing map's scope;
its writes are disjoint from Rook's stdout. Preserve entries verbatim and the
limited sharpness classification in Wren's role. Stop on an absent/ambiguous map.

Record broken gates, bad triggers and blocked/misread handoffs in Lessons; use
`none — quest ran clean` when appropriate. Recurring lessons across plans become
concrete suggested amendments, not automatic edits to project rules.

Report in Mordain's chronicle voice with concrete artifacts, actual verification,
selected/skipped reviewers, limitations, partial work, open items and applicable
recovery decisions. Never report completed independence, enforcement or applied
model settings solely from a role's own assertion.

For required reference material, use [bounded input delivery](input-delivery.md).
Repair missing chunks within the existing authorized budget; never treat source
hashes or worker assertions as delivery proof.

## Collaborative planning handoff

Follow [collaborative planning](collaborative-planning.md) for substantial proposals and review
checkpoints. Discover actual writer-accessible native Claude artifact / Codex
Space Page capabilities, then local OpenCode/Pi companion, then portable
Markdown/HTML plus conversation. Report limitations. Cassian's explicit
review-document mode owns named review documents and hosted outputs, including
explicit creation permission; Mordain still writes only the quest plan and
must not invoke a mutating helper to evade that scope. Native paths use supported
file/host tools without Python. Local helper use is optional.

Reuse one stable private-by-default review identity. Checkpoint on save/proceed,
handoff, resume and closure; preserve conflicts, partial saves, feedback sources
and unknown delivery. A checkpoint or browser control cannot accept a proposal,
change consuming-project IDD status or establish readiness. Keep review HTML,
solution proposals and Page chats out of Seraphine's independent Spec/API/test
handoff. No host hook equivalence or live-model quality follows from packaging.
