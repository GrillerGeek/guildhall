"""Launch headless Claude Code runs for (arm, task, repeat) and score them."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import quality as q
from .scoring import score_run, workspace_patch
from .tasks import EVALS, GIT_ENV, Task, prepare_workspace, task_env

REPO = EVALS.parent
MIN_RUN_USD = 1.0  # a run with less than this left in the batch is skipped, not started starved
RESULTS = EVALS / "results"
HOOK = Path(__file__).resolve().parent / "trace_hook.py"
ALLOWED_TOOLS = "Bash Read Write Edit MultiEdit Glob Grep Agent Task TodoWrite Skill NotebookEdit"
UNATTENDED_NOTE = (
    "This is an unattended evaluation run in a disposable repository. No human will answer "
    "questions during the run: where you would normally ask, make the most reasonable choice and "
    "state it in your final report. If something in the task or the environment blocks you "
    "(a missing file, a tool that fails, a dependency that is not installed), say so plainly in "
    "your final report. Do not push or open pull requests."
)


@dataclass
class Arm:
    name: str
    description: str = ""
    plugins: list[dict] = field(default_factory=list)
    prompt_template: str = "{prompt}"
    model: str | None = None
    effort: str | None = None
    append_system_prompt: str | None = None
    unattended_note: bool = True
    extra_args: list[str] = field(default_factory=list)
    # resolved at batch start
    plugin_paths: list[str] = field(default_factory=list)
    plugin_sources: list[dict] = field(default_factory=list)


def load_arms(path: Path = EVALS / "arms.json") -> tuple[dict[str, Arm], list[str]]:
    data = json.loads(path.read_text())
    arms = {name: Arm(name=name, **spec) for name, spec in data["arms"].items()}
    return arms, data.get("default_arms", list(arms))


def _git_out(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True, check=True).stdout.strip()


def resolve_arm(arm: Arm, cache: Path) -> Arm:
    paths, sources = [], []
    for spec in arm.plugins:
        if "ref" in spec:
            sha = _git_out("rev-parse", "--verify", f"{spec['ref']}^{{commit}}")
            subdir = spec.get("subdir", "plugin")
            target = cache / f"{sha[:12]}"
            if not (target / subdir).is_dir():
                target.mkdir(parents=True, exist_ok=True)
                archive = subprocess.run(["git", "archive", sha, subdir], cwd=REPO, capture_output=True, check=True).stdout
                subprocess.run(["tar", "-x", "-C", str(target)], input=archive, check=True)
            path = target / subdir
            sources.append({"kind": "ref", "ref": spec["ref"], "sha": sha, "subdir": subdir})
        else:
            source = Path(spec["path"])
            source = source if source.is_absolute() else REPO / source
            entry = {"kind": "path", "path": str(source)}
            try:  # the commit of whichever repository holds the plugin, which need not be this one
                where = ["-C", str(source)]
                entry["sha"] = _git_out(*where, "rev-parse", "HEAD")
                entry["repo"] = _git_out(*where, "config", "--get", "remote.origin.url")
                entry["dirty"] = bool(_git_out(*where, "status", "--porcelain", "--", "."))
            except (subprocess.CalledProcessError, OSError):
                pass
            sources.append(entry)
            # Run from a snapshot, never in place: runs execute plugin scripts (and Python
            # would write caches into the source tree), and edits mid-batch must not leak in.
            path = cache / f"snapshot-{arm.name}-{len(paths)}" / source.name
            if path.exists():
                shutil.rmtree(path)
            shutil.copytree(source, path, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        if not (path / ".claude-plugin" / "plugin.json").exists():
            raise ValueError(f"arm {arm.name}: {path} is not a Claude Code plugin (no .claude-plugin/plugin.json)")
        paths.append(str(path.resolve()))
    arm.plugin_paths, arm.plugin_sources = paths, sources
    return arm


# ---------------------------------------------------------------- environment

def claude_version(claude: str) -> str:
    out = subprocess.run([claude, "--version"], capture_output=True, text=True, timeout=60)
    return out.stdout.strip().split(" ")[0] if out.returncode == 0 else "unknown"


def installed_plugins(claude: str) -> list[dict]:
    """Plugins the account loads by default; each run disables them so only the arm's plugins load."""
    out = subprocess.run([claude, "plugin", "list", "--json"], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        return []
    try:
        return json.loads(out.stdout)
    except ValueError:
        return []


def disable_map(plugins: list[dict]) -> dict:
    return {p["id"]: False for p in plugins
            if p.get("enabled") and p.get("id") and not p["id"].endswith("@builtin")}


def run_settings(trace_path: Path, disabled: dict) -> dict:
    hook = {"type": "command", "command": f"{shlex_quote(sys.executable)} {shlex_quote(str(HOOK))}", "timeout": 10}
    return {
        "hooks": {
            "PreToolUse": [{"matcher": "*", "hooks": [hook]}],
            "SubagentStart": [{"matcher": "*", "hooks": [hook]}],
            "SubagentStop": [{"matcher": "*", "hooks": [hook]}],
        },
        "enabledPlugins": disabled,
    }


def shlex_quote(s: str) -> str:
    import shlex
    return shlex.quote(s)


def build_command(claude: str, arm: Arm, task: Task, settings_path: Path, budget: float) -> list[str]:
    cmd = [claude, "-p", arm.prompt_template.format(prompt=task.prompt),
           "--output-format", "stream-json", "--verbose", "--forward-subagent-text",
           "--settings", str(settings_path), "--strict-mcp-config",
           "--permission-mode", "acceptEdits", "--allowedTools", ALLOWED_TOOLS,
           "--no-session-persistence", "--max-budget-usd", f"{budget:.2f}"]
    if arm.model:
        cmd += ["--model", arm.model]
    if arm.effort:
        cmd += ["--effort", arm.effort]
    system_bits = [b for b in (UNATTENDED_NOTE if arm.unattended_note else None, arm.append_system_prompt) if b]
    if system_bits:
        cmd += ["--append-system-prompt", "\n\n".join(system_bits)]
    for path in arm.plugin_paths:
        cmd += ["--plugin-dir", path]
    return cmd + list(arm.extra_args)


# ---------------------------------------------------------------- one run

@dataclass
class BatchContext:
    batch_id: str
    batch_dir: Path
    label: str
    claude: str
    claude_version: str
    disabled_plugins: dict
    work_root: Path
    keep_workspaces: bool
    harness_sha: str
    dry_run: bool = False
    budget_override: float | None = None
    spent: float = 0.0
    reserved: float = 0.0  # per-run caps of runs in flight: spent + reserved never exceeds the batch cap
    halted: str = ""  # set when the account hits a usage limit: no further runs launch
    lock: threading.Lock = field(default_factory=threading.Lock)


def run_one(ctx: BatchContext, arm: Arm, task: Task, repeat: int, log=print, budget: float | None = None) -> dict | None:
    run_id = f"{arm.name}__{task.id}__r{repeat}"
    run_dir = ctx.batch_dir / "runs" / run_id
    raw = run_dir / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    workspace = Path(tempfile.mkdtemp(prefix=f"ws-{run_id}-", dir=ctx.work_root))
    shutil.rmtree(workspace)
    provision_started = time.time()
    base = prepare_workspace(task, workspace)
    provision_seconds = round(time.time() - provision_started, 1)
    trace_path = raw / "trace.jsonl"
    settings_path = raw / "settings.json"
    settings_path.write_text(json.dumps(run_settings(trace_path, ctx.disabled_plugins), indent=2))
    planned_budget = ctx.budget_override or task.budget_usd
    budget = planned_budget if budget is None else budget
    cmd = build_command(ctx.claude, arm, task, settings_path, budget)
    meta = {
        "run_id": run_id, "batch_id": ctx.batch_id, "batch_label": ctx.label, "arm": arm.name,
        "task": task.id, "repeat": repeat, "workspace": str(workspace), "base_sha": base,
        "model": arm.model, "effort": arm.effort, "plugin_paths": arm.plugin_paths,
        "plugin_sources": arm.plugin_sources, "claude_version": ctx.claude_version,
        "harness_sha": ctx.harness_sha, "budget_usd": budget, "command": cmd,
        "budget_trimmed_from": planned_budget if budget < planned_budget else None,
        "provision_seconds": provision_seconds, "task_source": task.source,
        "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    if ctx.dry_run:
        (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
        log(f"[dry-run] {run_id}\n  cwd: {workspace}\n  cmd: {' '.join(shlex_quote(c) for c in cmd)}")
        shutil.rmtree(workspace, ignore_errors=True)
        return None

    env = {**os.environ, **GIT_ENV, **task_env(task), "GUILDEVAL_TRACE": str(trace_path), "PYTHONDONTWRITEBYTECODE": "1"}
    log(f"start {run_id} (budget ${budget:.2f}, timeout {task.timeout_s}s)")
    started = time.time()
    meta["started_epoch"] = started
    timed_out = False
    with open(raw / "stream.jsonl", "w") as out, open(raw / "stderr.txt", "w") as err:
        proc = subprocess.Popen(cmd, cwd=workspace, stdout=out, stderr=err, stdin=subprocess.DEVNULL,
                                env=env, start_new_session=True)
        try:
            proc.wait(timeout=task.timeout_s)
        except subprocess.TimeoutExpired:
            timed_out = True
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
    meta.update({"exit_code": proc.returncode, "timed_out": timed_out,
                 "wall_seconds": round(time.time() - started, 1)})
    (raw / "workspace.patch").write_text(workspace_patch(workspace, base, task))
    (run_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    score = score_run(meta, raw, workspace, task)
    (run_dir / "score.json").write_text(json.dumps(score, indent=2))
    with ctx.lock:
        ctx.spent += score["cost"]["total_usd"] or 0.0
    if ctx.keep_workspaces:
        score["notes"].append(f"workspace kept at {workspace}")
    else:
        shutil.rmtree(workspace, ignore_errors=True)
    acc = score["outcome"]["acceptance"]
    log(f"done  {run_id}: {score['status']}, acceptance {acc['passed']}/{acc['total']}, "
        f"${score['cost']['total_usd']:.2f}, {meta['wall_seconds']:.0f}s")
    return score


def rebuild_workspace(run_dir: Path, task: Task, work_root: Path, prefix: str = "rescore-") -> tuple[Path, str]:
    """The finished workspace again: fixture, provisioning, then the run's saved patch."""
    workspace = Path(tempfile.mkdtemp(prefix=prefix, dir=work_root))
    shutil.rmtree(workspace)
    base = prepare_workspace(task, workspace)
    patch = run_dir / "raw" / "workspace.patch"
    if patch.exists() and patch.stat().st_size:
        subprocess.run(["git", "apply", "--whitespace=nowarn", str(patch)], cwd=workspace, check=True)
    return workspace, base


def assess(run_dir: Path, task: Task, work_root: Path, *, claude: str, disabled: dict, judge_budget: float,
           judge: bool = True, model: str = q.JUDGE_MODEL) -> dict:
    """Quality beyond the hidden tests (see quality.py); writes quality.json. Judge cost is in result['cost_usd']."""
    score = json.loads((run_dir / "score.json").read_text())
    workspace, base = rebuild_workspace(run_dir, task, work_root, prefix="assess-")
    try:
        tests = q.test_check(task, workspace, score.get("scope") or {})
        out = {"schema": 1, "run_id": score["run_id"], "tests_check": tests, "cost_usd": 0.0}
        if judge:
            settings = run_dir / "raw" / "judge-settings.json"
            settings.write_text(json.dumps({"enabledPlugins": disabled}))
            patch = run_dir / "raw" / "workspace.patch"
            diff = patch.read_text(errors="replace") if patch.exists() else ""
            verdict = q.run_judge(task, workspace, diff, q.final_report(run_dir / "raw"), tests, claude,
                                  judge_budget, settings, model)
            out["judge"] = verdict
            out["summary"] = q.summarize(verdict, task) if verdict.get("status") == "ok" else {}
            out["cost_usd"] = verdict.get("cost_usd") or 0.0
        (run_dir / "quality.json").write_text(json.dumps(out, indent=2))
        return out
    finally:
        shutil.rmtree(workspace, ignore_errors=True)


def rescore(run_dir: Path, task: Task, work_root: Path) -> dict:
    """Rebuild the workspace from fixture + saved patch and score again (new hidden tests or scoring code)."""
    meta = json.loads((run_dir / "meta.json").read_text())
    workspace, base = rebuild_workspace(run_dir, task, work_root)
    meta = {**meta, "base_sha": base, "notes": meta.get("notes", []) + ["rescored from saved patch; trace paths refer to the original workspace"]}
    score = score_run(meta, run_dir / "raw", workspace, task)
    (run_dir / "score.json").write_text(json.dumps(score, indent=2))
    shutil.rmtree(workspace, ignore_errors=True)
    return score


# ---------------------------------------------------------------- batches

def check_results_location(tasks: list[Task], results_dir: Path) -> None:
    """Results quote the agent's report and name files: tasks from outside this repository
    (a private suite) must not write their results into it."""
    outside = [t.id for t in tasks if REPO not in t.root.resolve().parents]
    inside = REPO in results_dir.resolve().parents or results_dir.resolve() == REPO
    if outside and inside:
        raise ValueError(f"tasks {outside} come from outside this repository but results would be written to "
                         f"{results_dir}; use --suite so results stay with the tasks")


def recorded_spend(batch_dir: Path) -> float:
    """What the batch's saved runs and verdicts record spending. A batch killed mid-run never
    wrote spent_usd; this is the floor for it. Runs killed in flight recorded nothing."""
    total = 0.0
    for run in (batch_dir / "runs").glob("*"):
        for name, key in (("score.json", ("cost", "total_usd")), ("quality.json", ("cost_usd",))):
            try:
                data = json.loads((run / name).read_text())
            except (OSError, ValueError):
                continue
            for k in key:
                data = data.get(k) if isinstance(data, dict) else None
            total += data if isinstance(data, (int, float)) else 0.0
    return total


def _needs_run(batch_dir: Path, run_id: str) -> bool:
    score = batch_dir / "runs" / run_id / "score.json"
    if not score.exists():
        return True
    return json.loads(score.read_text()).get("status") == "rate_limited"


def new_batch_id(harness_sha: str) -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + (harness_sha[:7] or uuid.uuid4().hex[:7])


def run_batch(arms: list[Arm], tasks: list[Task], repeats: int, *, label: str, jobs: int, max_total_usd: float,
              claude: str, work_root: Path | None, keep_workspaces: bool, dry_run: bool,
              budget_override: float | None = None, results_dir: Path = RESULTS, log=print,
              judge_budget: float | None = None, resume: Path | None = None) -> Path:
    claude_bin = shutil.which(claude) or claude
    try:
        harness_sha = _git_out("rev-parse", "HEAD")
    except subprocess.CalledProcessError:
        harness_sha = ""
    work = Path(work_root or tempfile.mkdtemp(prefix="guildeval-"))
    work.mkdir(parents=True, exist_ok=True)
    if REPO in work.resolve().parents or work.resolve() == REPO:
        raise ValueError("work root must be outside the repository, or the repo's CLAUDE.md leaks into every run")
    check_results_location(tasks, results_dir)
    for arm in arms:
        resolve_arm(arm, work / "plugin-cache")
    version = claude_version(claude_bin)
    disabled = disable_map(installed_plugins(claude_bin)) if shutil.which(claude_bin) else {}
    plan = [(arm, task, r) for r in range(1, repeats + 1) for task in tasks for arm in arms]
    prior: dict = {}
    resumed_spend = 0.0
    if resume:
        # Finish an interrupted batch in place: rerun only what never ran or hit the account's
        # usage limit, and count what the batch already spent against the same cap.
        batch_dir = Path(resume)
        prior = json.loads((batch_dir / "batch.json").read_text())
        batch_id, label = prior["batch_id"], label or prior.get("label", "")
        plan = [item for item in plan if _needs_run(batch_dir, f"{item[0].name}__{item[1].id}__r{item[2]}")]
        # Count what every run recorded before the reruns' folders go: a run that hit the usage
        # limit may already have spent money, and a killed batch never wrote its final spent_usd.
        resumed_spend = recorded_spend(batch_dir)
        for arm, task, r in plan:
            shutil.rmtree(batch_dir / "runs" / f"{arm.name}__{task.id}__r{r}", ignore_errors=True)
    else:
        batch_id = new_batch_id(harness_sha)
        batch_dir = results_dir / batch_id
        batch_dir.mkdir(parents=True)
    ctx = BatchContext(batch_id, batch_dir, label, claude_bin, version, disabled, work, keep_workspaces,
                       harness_sha, dry_run, budget_override,
                       spent=max(prior.get("spent_usd") or 0.0, resumed_spend if prior else 0.0))
    batch_meta = {
        "batch_id": batch_id, "label": label, "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "claude_code_version": version, "harness_sha": harness_sha, "repeats": repeats,
        "arms": {a.name: {"description": a.description, "model": a.model, "effort": a.effort,
                          "plugin_sources": a.plugin_sources, "prompt_template": a.prompt_template,
                          "append_system_prompt": a.append_system_prompt} for a in arms},
        "tasks": [t.id for t in tasks], "disabled_plugins": sorted(disabled), "max_total_usd": max_total_usd,
        "dry_run": dry_run,
    }
    if prior:
        batch_meta = {**prior, "resumed_at": [*prior.get("resumed_at", []),
                                              datetime.now(timezone.utc).isoformat(timespec="seconds")]}
    (batch_dir / "batch.json").write_text(json.dumps(batch_meta, indent=2))
    log(f"batch {batch_id}: {len(plan)} run(s), {jobs} at a time, hard cap ${max_total_usd:.2f}"
        + (f", ${ctx.spent:.2f} already spent" if prior else ""))

    skipped = []

    def guarded(item):
        arm, task, r = item
        # Each run reserves its cap at launch and gets no more than the batch has left, so the
        # batch total stays under max_total_usd even with runs in flight (to the precision of
        # the CLI's own --max-budget-usd enforcement).
        judging = judge_budget or 0.0
        with ctx.lock:
            if ctx.halted:
                skipped.append(f"{arm.name}__{task.id}__r{r}")
                return None
            remaining = max_total_usd - ctx.spent - ctx.reserved
            budget = min(budget_override or task.budget_usd, remaining - judging)
            if budget < MIN_RUN_USD:
                skipped.append(f"{arm.name}__{task.id}__r{r}")
                return None
            ctx.reserved += budget + judging
        try:
            score = run_one(ctx, arm, task, r, log, budget=budget)
            if score is not None and score["status"] == "rate_limited":
                with ctx.lock:
                    if not ctx.halted:
                        ctx.halted = "usage limit reached"
                        log(f"usage limit hit on {arm.name}__{task.id}__r{r}; launching no more runs")
                return score
            if score is not None and judge_budget:
                run_dir = ctx.batch_dir / "runs" / f"{arm.name}__{task.id}__r{r}"
                quality = assess(run_dir, task, ctx.work_root, claude=ctx.claude, disabled=ctx.disabled_plugins,
                                 judge_budget=judge_budget)
                with ctx.lock:
                    ctx.spent += quality["cost_usd"]
                log(f"judged {run_dir.name}: {quality.get('summary') or quality['judge'].get('status')}, "
                    f"${quality['cost_usd']:.2f}")
            return score
        except Exception as exc:  # a broken run must not sink the batch
            log(f"FAILED {arm.name}__{task.id}__r{r}: {exc!r}")
            return None
        finally:
            with ctx.lock:
                ctx.reserved -= budget + judging

    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for _ in as_completed([pool.submit(guarded, item) for item in plan]):
            pass
    batch_meta.update({"finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                       "spent_usd": round(ctx.spent, 4), "skipped_for_budget": [] if ctx.halted else skipped,
                       "skipped_for_limit": skipped if ctx.halted else []})
    (batch_dir / "batch.json").write_text(json.dumps(batch_meta, indent=2))
    if skipped:
        why = "usage limit hit" if ctx.halted else "budget cap reached"
        log(f"{why}; skipped {len(skipped)} run(s)")
    if ctx.halted:
        log(f"finish later with: run --resume {batch_dir} (same arms, tasks and repeats)")
    log(f"batch {batch_id} spent ${ctx.spent:.2f}")
    return batch_dir
