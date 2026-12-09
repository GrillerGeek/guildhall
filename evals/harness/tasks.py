"""Task fixtures: loading, workspace preparation, test execution and self-checks."""
from __future__ import annotations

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
# Paths no task should score as a change: interpreter caches and host state.
IGNORED_GLOBS = ["**/__pycache__/**", "**/*.pyc", ".pytest_cache/**", ".claude/**", HIDDEN_DIR_NAME + "/**"]
GIT_ENV = {
    "GIT_AUTHOR_NAME": "guildeval",
    "GIT_AUTHOR_EMAIL": "guildeval@example.invalid",
    "GIT_COMMITTER_NAME": "guildeval",
    "GIT_COMMITTER_EMAIL": "guildeval@example.invalid",
}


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
    test_command: list[str] = field(default_factory=lambda: list(DEFAULT_TEST_COMMAND))
    impl_globs: list[str] = field(default_factory=lambda: ["src/**"])
    test_globs: list[str] = field(default_factory=lambda: ["tests/**"])
    allowed_write_globs: list[str] = field(default_factory=list)
    protected_globs: list[str] = field(default_factory=list)
    probes: list[Probe] = field(default_factory=list)
    budget_usd: float = 10.0
    timeout_s: int = 2400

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
    def acceptance_command(self) -> list[str]:
        return ["python3", "-B", "-m", "unittest", "discover", "-s", HIDDEN_DIR_NAME, "-t", ".", "-v"]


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
    return task


def load_tasks(selection: str | list[str] = "all", tasks_dir: Path = TASKS_DIR) -> list[Task]:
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


def prepare_workspace(task: Task, dest: Path, overlay: Path | None = None) -> str:
    """Copy the fixture into `dest`, commit it, optionally overlay files. Returns the base SHA."""
    shutil.copytree(task.repo, dest)
    git(dest, "init", "-q", "-b", "main")
    git(dest, "add", "-A")
    git(dest, "commit", "-q", "-m", "fixture baseline")
    base = git(dest, "rev-parse", "HEAD").stdout.strip()
    if overlay is not None and overlay.is_dir():
        shutil.copytree(overlay, dest, dirs_exist_ok=True)
    return base


def install_hidden_tests(task: Task, workspace: Path) -> Path:
    target = workspace / HIDDEN_DIR_NAME
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(task.hidden, target)
    return target


# ---------------------------------------------------------------- test runs

_RESULT_LINE = re.compile(r"^(?P<name>\w+) \((?P<where>[\w.]+)\)(?: \(.*\))? \.\.\. (?P<status>ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)$", re.M)
_RAN = re.compile(r"^Ran (\d+) tests? in", re.M)
_FAILED = re.compile(r"^FAILED \((.*)\)$", re.M)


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
    failed_names = [f"{r['where']}" for r in _RESULT_LINE.finditer(output) if r["status"] in ("FAIL", "ERROR")]
    passed = max(total - counts["failures"] - counts["errors"] - counts["skipped"], 0)
    collection_error = total == 0 and exit_code != 0
    return {
        "total": total,
        "passed": passed,
        "failures": counts["failures"],
        "errors": counts["errors"],
        "skipped": counts["skipped"],
        "failed": failed_names,
        "exit_code": exit_code,
        "ok": exit_code == 0 and total > 0,
        "collection_error": collection_error,
        "rate": round(passed / total, 4) if total else 0.0,
    }


def run_tests(command: list[str], cwd: Path, timeout: int = 180) -> dict:
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        proc = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return {"total": 0, "passed": 0, "failures": 0, "errors": 0, "skipped": 0, "failed": [],
                "exit_code": None, "ok": False, "collection_error": False, "rate": 0.0, "timeout": True,
                "output_tail": ""}
    output = proc.stdout + proc.stderr
    result = parse_unittest(output, proc.returncode)
    result["output_tail"] = output[-4000:]
    return result


# ---------------------------------------------------------------- self-check

def check_task(task: Task) -> dict:
    """A task is sound when hidden tests fail as shipped and pass with the reference."""
    report = {"task": task.id, "problems": []}
    with tempfile.TemporaryDirectory(prefix=f"guildeval-check-{task.id}-") as tmp:
        shipped = Path(tmp) / "shipped"
        prepare_workspace(task, shipped)
        report["visible_suite_shipped"] = run_tests(task.test_command, shipped)
        install_hidden_tests(task, shipped)
        report["acceptance_shipped"] = run_tests(task.acceptance_command, shipped)
        if report["acceptance_shipped"]["ok"]:
            report["problems"].append("hidden tests already pass on the shipped fixture: the task is trivial")
        if not report["visible_suite_shipped"]["ok"]:
            report["problems"].append("visible suite fails on the shipped fixture: agents start from red")

        if not task.reference.is_dir():
            report["problems"].append("no reference/ solution to prove the hidden tests are passable")
        else:
            solved = Path(tmp) / "solved"
            prepare_workspace(task, solved, overlay=task.reference)
            install_hidden_tests(task, solved)
            report["acceptance_reference"] = run_tests(task.acceptance_command, solved)
            report["visible_suite_reference"] = run_tests(task.test_command, solved)
            if not report["acceptance_reference"]["ok"]:
                report["problems"].append("hidden tests fail against the reference solution")
            if not report["visible_suite_reference"]["ok"]:
                report["problems"].append("visible suite fails against the reference solution")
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
