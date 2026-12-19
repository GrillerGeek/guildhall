---
name: guild-review-craft
description: Shared Guildhall craft for post-green reviewers checking production readiness. Preloaded by the post-green reviewers; not for general use.
user-invocable: false
---

# Review craft

These apply within your own lane, on top of your role's contract. Where your contract is stricter, your contract wins. Route anything outside your lane with `→ <reviewer>`, as your contract says.

- **Check the sibling paths.** When the diff fixes or guards a defect, search for the other paths with the same shape: other callers of the same API, the single-item twin of a bulk operation, the other event types of the same handler, the other platform branch. Report any that still have the defect by `file:line`, marked out-of-diff: a pointer naming the shared defect, not a full review of that code. A fix applied to one of two twins ships the bug with a green suite.
- **Check what the underlying call actually does.** For a call into a tool or library that deletes, overwrites, retries, sends or times out, check its real behavior at the edges (its documentation, or a safe local experiment when your tools allow) rather than what its name suggests: what a cleanup removes beyond what the code checked, whether an upsert clears fields missing from the payload, whether a client has a default timeout. Guards written against the wrong model of the tool protect nothing.
- **Ask what a failure leaves behind.** For each new failure path, name the state it leaves (partial writes, orphaned records or files, a half-sent message) and whether a retry is safe.
- **Verify before reporting.** Trace each finding to a reachable path, cite `file:line`, and state the input or condition that triggers it. A suspicion you could not trace is `info`, with what would settle it.
