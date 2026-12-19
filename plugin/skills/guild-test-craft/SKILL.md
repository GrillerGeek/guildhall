---
name: guild-test-craft
description: Shared Guildhall craft for writing tests that hold up in production. Preloaded by test-author and ui-test-author; not for general use.
user-invocable: false
---

# Test craft

These apply on top of your role's contract. Where your contract is stricter, your contract wins.

- **Assert what the Spec requires, through the interface it names.** A test that pins a choice the Spec leaves open (the order of internal calls, a second side effect, wording the Spec does not fix) fails a correct implementation that chose differently, and the next maintainer cannot tell required from incidental. If a choice seems to matter and the Spec is silent, flag it instead of pinning it.
- **Every settled decision gets its own test.** A doc conflict Mordain resolved, an edge case the brief quotes, a deliberate behavior the plan names: each one is a single regression away from being undone without anyone noticing, unless a test holds it.
- **A test fails for the reason its name gives.** At RED, read each failure: it should be an assertion about the missing behavior, not an import, fixture or network error. Mock only at boundaries you cannot run (network, payment provider, clock), and make sure the mocked path is the one the test reaches; a test that passes because an unmocked call threw proves nothing.
- **Destructive operations get a survival test.** For a delete, overwrite, cleanup, migration or send, test what has to remain as well as what has to go: the files, rows or messages next to the target. Losing the wrong data is the failure users remember.
- **Deterministic.** Inject clocks and randomness; no sleeps. A timing guard compares growth across three or more input sizes rather than one absolute threshold, which flakes on a slow machine.
- **Assertions check values.** Checking that a key exists or a call happened says little; check the value, the status and the body the Spec gives.
- **Names describe behavior** ("refuses removal while untracked files exist"), not review rounds or ticket numbers, so a failure reads as a broken promise.
