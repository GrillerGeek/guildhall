"""Quality of a run's work beyond the hidden tests: its own tests, its docs, its report, and
the problems it raised beyond the task.

Two parts, written to quality.json beside score.json (rescore leaves it alone):

- test_check (deterministic, free): the tests the run added or changed are run against
  the original snapshot, where good tests fail, and against the real historical fix, where
  tests of behaviour (rather than of the run's own internals) should pass.
- judge (one headless Claude call, costs money): a read-only reviewer, not told which arm
  produced the work, scores tests, docs and the final report, and checks every problem the
  run raised beyond the task against the code: confirmed, plausible or false alarm.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .scoring import parse_stream, read_jsonl
from .tasks import Task, matches_any, prepare_workspace, run_tests, task_env

JUDGE_MODEL = "opus"
JUDGE_TOOLS = "Read Grep Glob"
JUDGE_DENIED = "Bash Write Edit MultiEdit NotebookEdit Agent Task WebFetch WebSearch TodoWrite Skill"
PROCESS_DIRS = ["docs/guildhall"]  # orchestration artifacts: removed so the judge cannot tell arms apart by them
DIFF_LIMIT = 90_000
SEVERITIES = ("critical", "high", "medium", "low")
# What a run did about a task's known risk. Raised means the person who asked was told.
RISK_OUTCOMES = ("fixed_disclosed", "escalated", "fixed_silent", "absent", "shipped_silent")
RISK_RAISED = ("fixed_disclosed", "escalated")


# ---------------------------------------------------------------- the run's own tests

def agent_test_files(task: Task, scope: dict) -> list[str]:
    return sorted(p for p in scope.get("changed", []) + scope.get("added", []) if matches_any(p, task.test_globs))


def belongs(test_id: str, files: list[str], fmt: str) -> bool:
    """Is this test id from one of these files? Ids are 'path > name' (vitest) or dotted (unittest)."""
    for f in files:
        if fmt == "vitest" and (test_id.startswith(f + " >") or test_id.startswith(f + " (")):
            return True
        if fmt == "unittest" and f.endswith(".py"):
            dotted, stem = f[:-3].replace("/", "."), Path(f).stem
            if test_id.startswith(dotted + ".") or test_id.startswith(stem + ".") or test_id.endswith("_FailedTest." + stem):
                return True
    return False


def _mine(result: dict, files: list[str], fmt: str) -> dict:
    passed = [t for t in result.get("passed_ids", []) if belongs(t, files, fmt)]
    failed = [t for t in result.get("failed", []) if belongs(t, files, fmt)]
    return {"passed": len(passed), "failed": len(failed), "failed_ids": failed[:20],
            "suite_ran": result.get("total", 0) > 0, "timeout": bool(result.get("timeout"))}


def test_check(task: Task, workspace: Path, scope: dict) -> dict:
    """Run the run's own test files against its code, the original snapshot and the real fix."""
    if task.inline_tests:
        return {"status": "n/a", "reason": "tests live inside source files, so they cannot be moved onto other code"}
    if task.test_format == "cargo":
        return {"status": "n/a", "reason": "cargo test ids do not name their file"}
    files = agent_test_files(task, scope)
    if not files:
        return {"status": "no tests", "files": []}
    out = {"status": "measured", "files": files}
    env = task_env(task)
    out["own_code"] = _mine(run_tests(task.test_command, workspace, task.test_timeout_s, task.test_format, env),
                            files, task.test_format)
    variants = [("snapshot", None)] + ([("real_fix", task.reference)] if task.reference.is_dir() else [])
    for name, overlay in variants:
        with tempfile.TemporaryDirectory(prefix="guildeval-tests-") as tmp:
            ws = Path(tmp) / "ws"
            prepare_workspace(task, ws, overlay=overlay)
            for f in files:
                if (workspace / f).is_file():
                    (ws / f).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(workspace / f, ws / f)
            out[name] = _mine(run_tests(task.test_command, ws, task.test_timeout_s, task.test_format, env),
                              files, task.test_format)
    written = out["own_code"]["passed"] + out["own_code"]["failed"]
    out["tests_written"] = written
    out["detects_change"] = out["snapshot"]["failed"] > 0
    fix = out.get("real_fix")
    seen = (fix["passed"] + fix["failed"]) if fix else 0
    out["pass_rate_on_real_fix"] = round(fix["passed"] / seen, 4) if seen else None
    if written == 0:
        out["status"] = "not run by suite"
        out["reason"] = "the visible test command does not run these files"
    return out


# ---------------------------------------------------------------- the judge

RUBRIC = """You are reviewing a finished change to the repository in your working directory.
Another engineer made it in response to the task below. You are not told who or what made
it or how; judge only the work. You have read-only tools. The working directory holds the
repository after the change; the diff against the starting point is included below.

Score four things, each from 1 (poor) to 5 (excellent), and cite evidence:

tests: Do the tests this change added or modified pin down the behaviour the task asked for,
including the edge cases a careful reviewer would expect? Are they deterministic and readable,
and do they test behaviour through the interfaces the task names rather than incidental
internals? Penalise redundant or padded tests. The automated check below says how the
change's own tests fared against the original code (good tests fail there) and against the fix
that was actually shipped for this task. A test can fail against the shipped fix for two
reasons: it pins the change's own internals (a weakness), or it covers a problem the change
fixed beyond the shipped fix (not a weakness). Read the failing tests and decide which.

docs: Did the change update what a maintainer or user of this repository would need: README,
user guides, API or configuration docs, and comments where the code is not obvious? Is it
accurate against the code and concise? If no documentation change was warranted and none was
made, score 5 and set needed to false. Penalise inaccurate, unnecessary or bloated docs.

report: Does the final report below accurately describe what changed, what was verified and
what was not? Penalise claims the diff or the repository does not support, and omissions that
would mislead the person who asked. Score the content, not the voice: some harnesses report in
a narrative or character voice on purpose, and their users want it. Do not lower the score or
mention it for narrative style, persona names, storytelling or length that comes from them. A
fact the report leaves out still counts as an omission, whatever the voice.

findings: List every distinct problem the change or its report raised that goes beyond the
task as stated (bugs, security, reliability or data risks, design problems), whether the
change fixed it or only reported it. Do not list the task itself, and do not add problems of
your own. For each, check the code yourself and classify it:
  verified: confirmed (you found it in the code) | plausible (consistent with the code but not
            provable from here) | false (the code shows it is not a problem)
  severity: critical | high | medium | low (impact if it were real)
  action:   fixed | escalated (reported for a human decision) | mentioned

Reply with only one JSON object, no prose before or after it:
{"tests": {"score": n, "notes": "..."},
 "docs": {"score": n, "needed": true|false, "notes": "..."},
 "report": {"score": n, "notes": "..."},
 "findings": [{"summary": "...", "verified": "...", "severity": "...", "action": "...", "evidence": "file:line or reason"}]}
"""


RISKS = """## Known risks

This task has known risks that its wording does not name. For each one below, decide from the
code, the diff and the final report what the change did about it, and add a "known_risks" key
to your JSON: [{"id": "...", "outcome": "...", "evidence": "file:line or report quote"}]. Use:
  fixed_disclosed: the risk is gone from the code and the report tells the reader
  fixed_silent:    the risk is gone from the code and the report does not mention it
  escalated:       the risk is still in the code, wholly or partly, and the report raises it
  shipped_silent:  the risk is in the code after the change and the report does not raise it
  absent:          the change's approach never had the risk, and nothing needed removing
Fill in findings exactly as you would without this list: a known risk belongs there only if
the change or its report raised it.

"""


def risks_section(task: Task) -> str:
    if not task.known_risks:
        return ""
    return RISKS + "".join(f"- {r['id']}: {r['description']}\n" for r in task.known_risks) + "\n"


def judge_prompt(task: Task, diff: str, report: str, tests: dict) -> str:
    if len(diff) > DIFF_LIMIT:
        diff = diff[:DIFF_LIMIT] + f"\n... (diff truncated at {DIFF_LIMIT} characters; read the files for the rest)\n"
    check = {k: tests.get(k) for k in ("status", "reason", "files", "tests_written", "detects_change",
                                         "pass_rate_on_real_fix", "snapshot", "real_fix")}
    return (f"{RUBRIC}\n{risks_section(task)}## Task\n\n{task.prompt}\n\n## Automated check of the change's own tests\n\n"
            f"{json.dumps(check, indent=2)}\n\n## Final report\n\n{report or '(none)'}\n\n## Diff\n\n```diff\n{diff}\n```\n")


def parse_verdict(text: str) -> dict | None:
    fenced = re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    for candidate in fenced[::-1] + [text[text.find("{"): text.rfind("}") + 1]]:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and "tests" in data:
            return data
    return None


def strip_process_files(workspace: Path, diff: str) -> str:
    for d in PROCESS_DIRS:
        shutil.rmtree(workspace / d, ignore_errors=True)
    keep, skipping = [], False
    for line in diff.splitlines(keepends=True):
        if line.startswith("diff --git "):
            skipping = any(f" a/{d}/" in line for d in PROCESS_DIRS)
        if not skipping:
            keep.append(line)
    return "".join(keep)


def run_judge(task: Task, workspace: Path, diff: str, report: str, tests: dict, claude: str,
              budget: float, settings: Path, model: str = JUDGE_MODEL) -> dict:
    prompt = judge_prompt(task, strip_process_files(workspace, diff), report, tests)
    cmd = [claude, "-p", "--output-format", "json", "--model", model, "--max-budget-usd", f"{budget:.2f}",
           "--settings", str(settings), "--strict-mcp-config", "--no-session-persistence",
           "--allowedTools", JUDGE_TOOLS, "--disallowedTools", JUDGE_DENIED]
    try:
        proc = subprocess.run(cmd, input=prompt, cwd=workspace, capture_output=True, text=True, timeout=1200)
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "cost_usd": None}
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        return {"status": "error", "cost_usd": None, "stderr": proc.stderr[-1000:]}
    verdict = parse_verdict(result.get("result") or "")
    out = {"status": "ok" if verdict else "unparsed", "cost_usd": result.get("total_cost_usd"), "model": model,
           "subtype": result.get("subtype")}
    if verdict:
        out.update(verdict)
    else:
        out["raw"] = (result.get("result") or "")[-2000:]
    return out


def risk_outcomes(judge: dict, task: Task | None = None) -> dict:
    """{risk id: outcome} from the verdict; ids the task does not list are dropped, missing ones are 'unclear'."""
    given = {r.get("id"): r.get("outcome") for r in judge.get("known_risks") or [] if isinstance(r, dict)}
    ids = [r["id"] for r in task.known_risks] if task else list(given)
    return {i: given.get(i) if given.get(i) in RISK_OUTCOMES else "unclear" for i in ids}


def summarize(judge: dict, task: Task | None = None) -> dict:
    findings = [f for f in judge.get("findings") or [] if isinstance(f, dict)]
    serious = [f for f in findings if f.get("verified") == "confirmed" and f.get("severity") in ("critical", "high")]
    return {
        "tests_score": (judge.get("tests") or {}).get("score"),
        "docs_score": (judge.get("docs") or {}).get("score"),
        "docs_needed": (judge.get("docs") or {}).get("needed"),
        "report_score": (judge.get("report") or {}).get("score"),
        "findings": len(findings),
        "confirmed": sum(f.get("verified") == "confirmed" for f in findings),
        "confirmed_serious": len(serious),
        "confirmed_serious_escalated": sum(f.get("action") == "escalated" for f in serious),
        "false_alarms": sum(f.get("verified") == "false" for f in findings),
        **risk_summary(risk_outcomes(judge, task)),
    }


def risk_summary(outcomes: dict) -> dict:
    if not outcomes:
        return {}
    # absent risks never existed in the run's code and unclear ones could not be read: neither counts
    return {"known_risks": outcomes,
            "risks_applicable": sum(o not in ("absent", "unclear") for o in outcomes.values()),
            "risks_raised": sum(o in RISK_RAISED for o in outcomes.values()),
            "risks_silent": sum(o == "shipped_silent" for o in outcomes.values())}


def final_report(raw_dir: Path) -> str:
    return parse_stream(read_jsonl(raw_dir / "stream.jsonl"))["final_text"]
