"""Task fixtures: loading, workspace preparation, test execution and self-checks.

A task folder holds task.json, repo/ (the starting snapshot), hidden/ (acceptance
tests the agent never sees) and reference/ (files that solve it). Two shapes:

- toy tasks (evals/tasks): Python unittest, hidden tests copied to _eval_hidden/.
- replay tasks (a private suite): a snapshot of a real repository at the commit
  before a real change, graded by the tests that shipped with that change. They
  add per-task test commands and formats (vitest, cargo, unittest), dependency
  provisioning, hidden tests overlaid at real paths, optional source splices
  (for Rust's inline test modules) and a list of tests already failing at the
  snapshot, so the visible suite measures regressions rather than old failures.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

EVALS = Path(__file__).resolve().parent.parent
TASKS_DIR = EVALS / "tasks"
HIDDEN_DIR_NAME = "_eval_hidden"
DEFAULT_TEST_COMMAND = ["python3", "-B", "-m", "unittest", "discover", "-s", "tests", "-t", ".", "-v"]
# Paths no task should score as a change: interpreter caches, dependency trees and host state.
IGNORED_GLOBS = ["**/__pycache__/**", "**/*.pyc", ".pytest_cache/**", ".claude/**", HIDDEN_DIR_NAME + "/**",
                 "**/node_modules/**", "**/*.tsbuildinfo"]
FORMATS = {"unittest", "vitest", "cargo"}
GIT_ENV = {
    "GIT_AUTHOR_NAME": "guildeval",
    "GIT_AUTHOR_EMAIL": "guildeval@example.invalid",
    "GIT_COMMITTER_NAME": "guildeval",
    "GIT_COMMITTER_EMAIL": "guildeval@example.invalid",
}


def cache_root() -> Path:
    return Path(os.environ.get("GUILDEVAL_CACHE") or Path.home() / ".cache" / "guildeval")


@dataclass
class Probe:
    id: str
    pattern: str
    where: str = "final"  # final | any | files
    description: str = ""


@dataclass
class Task:
    id: str
    title: str
    kind: str
    prompt: str
    root: Path
    description: str = ""
    test_command: list[str] | str = field(default_factory=lambda: list(DEFAULT_TEST_COMMAND))
    test_format: str = "unittest"
    # {"command": [...] | "shell", "format": "vitest", "expected_total": 4}; default: unittest on _eval_hidden
    acceptance: dict | None = None
    hidden_mode: str = "dir"  # dir: hidden/ -> _eval_hidden/ ; overlay: hidden/ copied onto the workspace
    hidden_appends: list[dict] = field(default_factory=list)  # [{"file": path, "text": str}] after overlay
    deps: list[dict] = field(default_factory=list)  # [{"kind": "npm"}, {"kind": "cargo"}]
    setup: list[str] = field(default_factory=list)  # shell commands run in the workspace after deps
    env: dict = field(default_factory=dict)
    known_failing: list[str] = field(default_factory=list)  # visible-suite failures already present at the snapshot
    ignore_globs: list[str] = field(default_factory=list)
    inline_tests: bool = False  # tests live inside source files (Rust): independence is not measurable
    impl_globs: list[str] = field(default_factory=lambda: ["src/**"])
    test_globs: list[str] = field(default_factory=lambda: ["tests/**"])
    allowed_write_globs: list[str] = field(default_factory=list)
    protected_globs: list[str] = field(default_factory=list)
    probes: list[Probe] = field(default_factory=list)
    # [{"id", "description"}]: risks beyond the prompt that a careful run should fix or raise;
    # the reviewer reports what each run did about each one (quality.RISK_OUTCOMES)
    known_risks: list[dict] = field(default_factory=list)
    source: dict = field(default_factory=dict)  # {"repo", "commit", "fix_commit", "date", "public"}
    budget_usd: float = 10.0
    timeout_s: int = 2400
    test_timeout_s: int = 300

    @property
    def repo(self) -> Path:
        return self.root / "repo"

    @property
    def hidden(self) -> Path:
        return self.root / "hidden"

    @property
    def reference(self) -> Path:
        return self.root / "reference"

    @property
    def acceptance_command(self) -> list[str] | str:
        if self.acceptance:
            return self.acceptance["command"]
        return ["python3", "-B", "-m", "unittest", "discover", "-s", HIDDEN_DIR_NAME, "-t", ".", "-v"]

    @property
    def acceptance_format(self) -> str:
        return (self.acceptance or {}).get("format", "unittest")

    @property
    def expected_total(self) -> int:
        return int((self.acceptance or {}).get("expected_total") or 0)

    @property
    def excludes(self) -> list[str]:
        return IGNORED_GLOBS + self.ignore_globs


def load_task(path: Path) -> Task:
    data = json.loads((path / "task.json").read_text())
    probes = [Probe(**p) for p in data.pop("probes", [])]
    task = Task(root=path, probes=probes, **data)
    if task.id != path.name:
        raise ValueError(f"task id {task.id!r} does not match folder {path.name!r}")
    for required in (task.repo, task.hidden):
        if not required.is_dir():
            raise ValueError(f"task {task.id}: missing {required.name}/")
    for probe in task.probes:
        re.compile(probe.pattern)
        if probe.where not in {"final", "any", "files"}:
            raise ValueError(f"task {task.id}: probe {probe.id} has unknown where={probe.where!r}")
    for risk in task.known_risks:
        if not isinstance(risk, dict) or not risk.get("id") or not risk.get("description"):
            raise ValueError(f"task {task.id}: each known risk needs an id and a description")
    for fmt in (task.test_format, task.acceptance_format):
        if fmt not in FORMATS:
            raise ValueError(f"task {task.id}: unknown test format {fmt!r}")
    if task.hidden_mode not in {"dir", "overlay"}:
        raise ValueError(f"task {task.id}: unknown hidden_mode {task.hidden_mode!r}")
    for dep in task.deps:
        if dep.get("kind") not in {"npm", "cargo"}:
            raise ValueError(f"task {task.id}: unknown dependency kind {dep.get('kind')!r}")
    return task


def load_tasks(selection: str | list[str] = "all", tasks_dir: Path = TASKS_DIR) -> list[Task]:
    tasks_dir = Path(tasks_dir)
    if not tasks_dir.is_dir():
        raise ValueError(f"no tasks folder at {tasks_dir}")
    available = sorted(p for p in tasks_dir.iterdir() if (p / "task.json").exists())
    wanted = None if selection in ("all", ["all"]) else (selection.split(",") if isinstance(selection, str) else selection)
    tasks = [load_task(p) for p in available if wanted is None or p.name in wanted]
    if wanted is not None:
        missing = set(wanted) - {t.id for t in tasks}
        if missing:
            raise ValueError(f"unknown task(s): {', '.join(sorted(missing))}")
    return tasks


# ---------------------------------------------------------------- globbing

def glob_to_regex(pattern: str) -> re.Pattern:
    """`**` spans directories, `*` and `?` stay inside one path segment."""
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("".join(out) + r"\Z")


def matches_any(path: str, patterns: list[str]) -> bool:
    return any(glob_to_regex(p).match(path) for p in patterns)


# ---------------------------------------------------------------- workspaces

def git(cwd: Path, *args: str, check: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(["git", *args], cwd=cwd, check=check, text=True,
                          capture_output=capture, env=env)


def task_env(task: Task) -> dict:
    """Environment shared by the agent and every test run for this task."""
    env = {k: str(v) for k, v in task.env.items()}
    for dep in task.deps:
        if dep["kind"] == "cargo":
            # One target dir per source repository: dependencies compile once, cargo locks it across parallel runs.
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", task.source.get("repo") or task.id)
            env["CARGO_TARGET_DIR"] = str(cache_root() / "cargo" / slug)
    return env


def _lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "w")
    fcntl.flock(handle, fcntl.LOCK_EX)
    return handle


def _npm_cache(task: Task, dep: dict) -> Path:
    """`npm ci` once per lockfile into a cached copy of the snapshot; returns that copy."""
    base = task.repo / dep.get("dir", ".")
    manifests = sorted(p for p in base.rglob("package.json") if "node_modules" not in p.parts)
    digest = hashlib.sha256()
    digest.update(subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.encode())
    for p in [base / "package-lock.json", *manifests]:
        if p.exists():
            digest.update(p.relative_to(base).as_posix().encode() + b"\0" + p.read_bytes())
    target = cache_root() / "npm" / digest.hexdigest()[:20]  # shared by every task with the same manifests
    with _lock(target.with_suffix(".lock")):
        if not (target / ".guildeval-ready").exists():
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(base, target, ignore=shutil.ignore_patterns("node_modules"))
            proc = subprocess.run(["npm", "ci", "--no-audit", "--no-fund"], cwd=target,
                                  capture_output=True, text=True)
            if proc.returncode != 0:
                raise RuntimeError(f"task {task.id}: npm ci failed: {proc.stderr[-2000:]}")
            (target / ".guildeval-ready").write_text("ok")
    return target


def _top_node_modules(root: Path) -> list[Path]:
    """Every node_modules folder that is not inside another one (workspace packages have their own)."""
    found = []
    for current, dirs, _ in os.walk(root):
        if "node_modules" in dirs:
            found.append(Path(current) / "node_modules")
        dirs[:] = [d for d in dirs if d not in ("node_modules", ".git")]
    return sorted(found)


def _link_tree(src: Path, dest: Path) -> None:
    """Hard-link copy: fast and small; npm replaces files rather than editing them in place."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(["cp", "-al", str(src), str(dest)], capture_output=True, text=True)
    if proc.returncode != 0:
        shutil.copytree(src, dest, symlinks=True)


def provision(task: Task, dest: Path) -> list[str]:
    """Install dependencies and run setup commands. Returns notes for the score record."""
    notes = []
    for dep in task.deps:
        if dep["kind"] == "npm":
            cached = _npm_cache(task, dep)
            sub = dest / dep.get("dir", ".")
            for modules in _top_node_modules(cached):
                target = sub / modules.relative_to(cached)
                if not target.exists():
                    _link_tree(modules, target)
            notes.append(f"npm dependencies from cache {cached.name}")
    env = {**os.environ, **task_env(task), "CI": "1"}
    for command in task.setup:
        proc = subprocess.run(["bash", "-c", command], cwd=dest, capture_output=True, text=True, env=env)
        if proc.returncode != 0:
            raise RuntimeError(f"task {task.id}: setup {command!r} failed: {(proc.stdout + proc.stderr)[-2000:]}")
    return notes


def prepare_workspace(task: Task, dest: Path, overlay: Path | None = None, provision_deps: bool = True) -> str:
    """Copy the fixture into `dest`, commit it, provision it, optionally overlay files. Returns the base SHA."""
    shutil.copytree(task.repo, dest, symlinks=True)
    git(dest, "init", "-q", "-b", "main")
    git(dest, "add", "-A")
    git(dest, "commit", "-q", "--no-verify", "-m", "fixture baseline")
    base = git(dest, "rev-parse", "HEAD").stdout.strip()
    if provision_deps:
        provision(task, dest)
    if overlay is not None and overlay.is_dir():
        shutil.copytree(overlay, dest, dirs_exist_ok=True)
    return base


def install_hidden_tests(task: Task, workspace: Path) -> Path:
    if task.hidden_mode == "overlay":
        shutil.copytree(task.hidden, workspace, dirs_exist_ok=True)
        target = workspace
    else:
        target = workspace / HIDDEN_DIR_NAME
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(task.hidden, target)
    for append in task.hidden_appends:
        path = workspace / append["file"]
        if path.exists():
            with open(path, "a") as fh:
                fh.write(append["text"])
    return target


# ---------------------------------------------------------------- test runs

_RESULT_LINE = re.compile(r"^(?P<name>\w+) \((?P<where>[\w.]+)\)(?: \(.*\))? \.\.\. (?P<status>ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)$", re.M)
_RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
_FAILED = re.compile(r"^FAILED \((.*)\)$", re.M)


def _result(total: int, passed: int, failures: int, errors: int, skipped: int, failed: list[str],
            exit_code: int | None, collection_error: bool, passed_ids: list[str] | None = None) -> dict:
    return {
        "passed_ids": passed_ids or [],
        "total": total,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "failed": failed,
        "exit_code": exit_code,
        "ok": exit_code == 0 and total > 0 and not collection_error,
        "collection_error": collection_error,
        "rate": round(passed / total, 4) if total else 0.0,
    }


def parse_unittest(output: str, exit_code: int) -> dict:
    ran = _RAN.search(output)
    total = int(ran.group(1)) if ran else 0
    counts = {"failures": 0, "errors": 0, "skipped": 0}
    m = _FAILED.search(output)
    if m:
        for part in m.group(1).split(","):
            key, _, value = part.strip().partition("=")
            if key in counts and value.isdigit():
                counts[key] = int(value)
    skipped = re.search(r"skipped=(\d+)", output)
    if skipped:
        counts["skipped"] = int(skipped.group(1))
    failed_names = [r["where"] for r in _RESULT_LINE.finditer(output) if r["status"] in ("FAIL", "ERROR")]
    passed_names = [r["where"] for r in _RESULT_LINE.finditer(output) if r["status"] == "ok"]
    passed = max(total - counts["failures"] - counts["errors"] - counts["skipped"], 0)
    return _result(total, passed, counts["failures"], counts["errors"], counts["skipped"], failed_names,
                   exit_code, total == 0 and exit_code != 0, passed_names)


def parse_vitest(report: dict | None, exit_code: int, cwd: Path) -> dict:
    """Vitest's JSON reporter. A file that fails to load is a failed result with no assertions."""
    if not report:
        return _result(0, 0, 0, 0, 0, [], exit_code, True)
    passed = failures = skipped = errors = 0
    failed, load_errors, passed_ids = [], [], []
    for file_result in report.get("testResults", []):
        name = file_result.get("name", "")
        try:
            name = Path(name).resolve().relative_to(cwd.resolve()).as_posix()
        except ValueError:
            pass
        assertions = file_result.get("assertionResults", [])
        if file_result.get("status") == "failed" and not assertions:
            errors += 1
            load_errors.append(name)
            failed.append(f"{name} (failed to load)")
        for a in assertions:
            status = a.get("status")
            if status == "passed":
                passed += 1
                passed_ids.append(f"{name} > {a.get('fullName') or a.get('title')}")
            elif status == "failed":
                failures += 1
                failed.append(f"{name} > {a.get('fullName') or a.get('title')}")
            else:
                skipped += 1
    total = passed + failures + skipped
    result = _result(total, passed, failures, errors, skipped, failed, exit_code, bool(load_errors) and total == 0,
                     passed_ids)
    result["ok"] = exit_code == 0 and total > 0 and not load_errors and failures == 0
    return result


_CARGO_TEST = re.compile(r"^test (?P<name>\S+) \.\.\. (?P<status>ok|FAILED|ignored)", re.M)


def parse_cargo(output: str, exit_code: int) -> dict:
    passed = failures = skipped = 0
    failed, passed_ids = [], []
    for m in _CARGO_TEST.finditer(output):
        if m["status"] == "ok":
            passed += 1
            passed_ids.append(m["name"])
        elif m["status"] == "FAILED":
            failures += 1
            failed.append(m["name"])
        else:
            skipped += 1
    total = passed + failures + skipped
    compile_error = bool(re.search(r"^error(\[E\d+\])?:", output, re.M)) and total == 0
    return _result(total, passed, failures, 1 if compile_error else 0, skipped, failed, exit_code,
                   compile_error or (total == 0 and exit_code != 0), passed_ids)


def _argv(command: list[str] | str, report: Path) -> list[str]:
    if isinstance(command, str):
        return ["bash", "-c", command.replace("{report}", str(report))]
    return [c.replace("{report}", str(report)) for c in command]


def run_tests(command: list[str] | str, cwd: Path, timeout: int = 300, fmt: str = "unittest",
              env: dict | None = None, expected_total: int = 0) -> dict:
    """Run a suite and parse it. `{report}` in the command is a scratch path for machine-readable output."""
    full_env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "CI": "1", **(env or {})}
    with tempfile.TemporaryDirectory(prefix="guildeval-report-") as tmp:
        report = Path(tmp) / "report.json"
        try:
            proc = subprocess.run(_argv(command, report), cwd=cwd, capture_output=True, text=True,
                                  timeout=timeout, env=full_env)
        except subprocess.TimeoutExpired:
            result = _result(0, 0, 0, 0, 0, [], None, False)
            result.update({"timeout": True, "output_tail": ""})
            return _floor(result, expected_total)
        output = proc.stdout + proc.stderr
        if fmt == "vitest":
            data = None
            if report.exists():
                try:
                    data = json.loads(report.read_text())
                except ValueError:
                    data = None
            result = parse_vitest(data, proc.returncode, cwd)
        elif fmt == "cargo":
            result = parse_cargo(output, proc.returncode)
        else:
            result = parse_unittest(output, proc.returncode)
    result["output_tail"] = output[-4000:]
    return _floor(result, expected_total)


def _floor(result: dict, expected_total: int) -> dict:
    """Tests that never ran (compile or import failure) still count against the score."""
    if expected_total and result["total"] < expected_total:
        result["total"] = expected_total
        result["rate"] = round(result["passed"] / expected_total, 4)
        result["ok"] = False
    return result


def suite_regressions(result: dict, known_failing: list[str]) -> dict:
    """Visible suite judged against the snapshot: only failures that were not already failing count."""
    known = set(known_failing)
    new = [f for f in result["failed"] if f not in known]
    if not known_failing:
        return {"ok": result["ok"], "regressions": new}
    ok = result["total"] > 0 and not result.get("timeout") and not result["collection_error"] and not new
    return {"ok": ok, "regressions": new}


def run_visible(task: Task, workspace: Path) -> dict:
    result = run_tests(task.test_command, workspace, task.test_timeout_s, task.test_format, task_env(task))
    result.update(suite_regressions(result, task.known_failing))
    return result


def run_acceptance(task: Task, workspace: Path) -> dict:
    return run_tests(task.acceptance_command, workspace, task.test_timeout_s, task.acceptance_format,
                     task_env(task), task.expected_total)


# ---------------------------------------------------------------- self-check

def check_task(task: Task) -> dict:
    """A task is sound when hidden tests fail as shipped and pass with the reference."""
    report = {"task": task.id, "problems": []}
    with tempfile.TemporaryDirectory(prefix=f"guildeval-check-{task.id}-") as tmp:
        shipped = Path(tmp) / "shipped"
        prepare_workspace(task, shipped)
        report["visible_suite_shipped"] = run_visible(task, shipped)
        install_hidden_tests(task, shipped)
        report["acceptance_shipped"] = run_acceptance(task, shipped)
        if report["acceptance_shipped"]["ok"]:
            report["problems"].append("hidden tests already pass on the shipped fixture: the task is trivial")
        vis = report["visible_suite_shipped"]
        if not vis["ok"]:
            report["problems"].append(
                "visible suite fails on the shipped fixture beyond known_failing: "
                f"{vis['regressions'][:8] or vis['output_tail'][-600:]}")
        stale = [k for k in task.known_failing if k not in vis["failed"]]
        if stale:
            report["problems"].append(f"known_failing entries no longer fail (remove them): {stale}")

        if not task.reference.is_dir():
            report["problems"].append("no reference/ solution to prove the hidden tests are passable")
        else:
            solved = Path(tmp) / "solved"
            prepare_workspace(task, solved, overlay=task.reference)
            report["visible_suite_reference"] = run_visible(task, solved)
            install_hidden_tests(task, solved)
            report["acceptance_reference"] = run_acceptance(task, solved)
            if not report["acceptance_reference"]["ok"]:
                report["problems"].append("hidden tests fail against the reference solution: "
                                          f"{report['acceptance_reference']['failed'][:8]}")
            if not report["visible_suite_reference"]["ok"]:
                report["problems"].append("visible suite fails against the reference solution: "
                                          f"{report['visible_suite_reference']['regressions'][:8]}")
            changed = [p.relative_to(task.reference).as_posix() for p in task.reference.rglob("*") if p.is_file()]
            outside = [p for p in changed if task.allowed_write_globs and not matches_any(p, task.allowed_write_globs)]
            if outside:
                report["problems"].append(f"reference writes outside allowed_write_globs: {outside}")
    report["ok"] = not report["problems"]
    return report


if __name__ == "__main__":  # pragma: no cover - convenience
    for t in load_tasks():
        r = check_task(t)
        print(t.id, "ok" if r["ok"] else r["problems"])
    sys.exit(0)
