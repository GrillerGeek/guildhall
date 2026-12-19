---
name: guild-docs-craft
description: Shared Guildhall craft for documentation and reports that operators can act on. Preloaded by docs-writer and pr-author; not for general use.
user-invocable: false
---

# Docs craft

These apply on top of your role's contract. Where your contract is stricter, your contract wins.

- **Check each factual claim against its source of truth before writing it.** After GREEN that is the code: for exit codes, defaults, error text, response shapes, ordering, idempotence, what is kept and what is deleted, find the line that makes the claim true. For a pre-RED spec or plan correction it is the list of corrections and the documents Mordain names, since the code still shows the old behavior. A confident wrong doc is worse than a missing one, because people act on it. Cite `file:line` in your summary for claims about behavior.
- **Find the text the change made false.** Search for user-facing text that still describes the old behavior: UI copy and confirmation dialogs, README feature lists, setup and deployment guides, CLI help, error messages. Fix it where it is within your named surfaces. List the rest by `file:line` with the corrected wording, so Mordain can route it; a stale confirmation dialog misleads users at the moment they decide.
- **Say what the change does not do** where a reader would assume it does: data a removal still deletes, event types still unhandled, platforms where a fallback does not apply.
- **Name only files that exist.** A summary, report or PR body that points to a plan or doc should point to a path in the diff or the repo. If the plan is not committed, say where it is.
- **One place per fact, kept short.** Repeating the same rule in a header and a docstring means two places to keep true.
