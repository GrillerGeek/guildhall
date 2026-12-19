#!/usr/bin/env python3
"""Guildhall eval harness.

  check-tasks   prove each task is sound: hidden tests fail as shipped, pass with the reference (no model calls)
  preflight     show the CLI version, the plugins each run will disable, and the resolved arms (no model calls)
  run           run arms x tasks x repeats headlessly and score every run (spends money; capped)
  rescore       re-score saved runs from their patches (new hidden tests or scoring code; no model calls)
  quality       check each run's own tests and have a blind reviewer judge tests, docs, report and
                the problems it raised (the reviewer is a model call: capped)
  dashboard     build evals/dashboard.html from every scored run

Typical loop:
  python3 evals/guildeval.py run --label "v0.20.1 baseline" --repeats 3 --max-total-usd 60
  python3 evals/guildeval.py dashboard

A suite is a folder holding tasks/ and, once runs exist, results/ and dashboard.html.
The default suite is evals/ (the public toy tasks). Point --suite at a private
checkout (for example ../guildhall-evals) to run replay tasks; their results stay
there, never in this repository.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness.dashboard import build  # noqa: E402
from harness.runner import (assess, claude_version, disable_map, installed_plugins, load_arms,  # noqa: E402
                            rescore, resolve_arm, run_batch)
from harness.tasks import EVALS, check_task, load_tasks  # noqa: E402


def tasks_dir(args) -> Path:
    return Path(args.suite) / "tasks"


def results_dir(args) -> Path:
    return Path(args.results) if args.results else Path(args.suite) / "results"


def dashboard_path(args, value: str | None) -> Path:
    return Path(value) if value else Path(args.suite) / "dashboard.html"


def cmd_check(args) -> int:
    bad = 0
    for task in load_tasks(args.tasks, tasks_dir(args)):
        r = check_task(task)
        ship, ref = r["acceptance_shipped"], r.get("acceptance_reference", {})
        vis = r["visible_suite_shipped"]
        print(f"{task.id:28} {'ok' if r['ok'] else 'PROBLEM'}  hidden as shipped {ship['passed']}/{ship['total']}, "
              f"with reference {ref.get('passed', '-')}/{ref.get('total', '-')}; "
              f"visible suite {vis['passed']}/{vis['total']}, failing at snapshot {len(vis['failed'])}")
        if args.verbose:
            for f in vis["failed"]:
                print(f"    snapshot failure: {f}")
        for p in r["problems"]:
            print(f"    - {p}")
        bad += not r["ok"]
    return 1 if bad else 0


def cmd_preflight(args) -> int:
    claude = shutil.which(args.claude)
    print(f"claude: {claude or 'NOT FOUND'}")
    if claude:
        print(f"version: {claude_version(claude)}")
        disabled = disable_map(installed_plugins(claude))
        print(f"plugins disabled for every run: {', '.join(sorted(disabled)) or 'none'}")
    arms, default = load_arms()
    names = args.arms.split(",") if args.arms else default
    cache = Path(tempfile.mkdtemp(prefix="guildeval-preflight-"))
    for name in names:
        arm = resolve_arm(arms[name], cache)
        print(f"arm {name}: model={arm.model or 'default'} effort={arm.effort or 'default'} "
              f"plugins={[s.get('ref') or s.get('path') for s in arm.plugin_sources] or 'none'}")
    shutil.rmtree(cache, ignore_errors=True)
    tasks = load_tasks(args.tasks, tasks_dir(args))
    print(f"tasks: {', '.join(t.id for t in tasks)}")
    worst = sum(t.budget_usd for t in tasks) * len(names) * args.repeats
    print(f"worst case for {len(names)} arm(s) x {len(tasks)} task(s) x {args.repeats} repeat(s): ${worst:.2f} "
          "(sum of per-run caps; real runs usually cost far less)")
    return 0 if claude else 1


def cmd_run(args) -> int:
    arms, default = load_arms()
    names = args.arms.split(",") if args.arms else default
    unknown = [n for n in names if n not in arms]
    if unknown:
        print(f"unknown arm(s): {unknown}; defined: {sorted(arms)}", file=sys.stderr)
        return 2
    tasks = load_tasks(args.tasks, tasks_dir(args))
    batch_dir = run_batch([arms[n] for n in names], tasks, args.repeats, label=args.label, jobs=args.jobs,
                          max_total_usd=args.max_total_usd, claude=args.claude,
                          work_root=Path(args.work_root) if args.work_root else None,
                          keep_workspaces=args.keep_workspaces, dry_run=args.dry_run,
                          budget_override=args.run_budget_usd, results_dir=results_dir(args),
                          judge_budget=args.judge_budget_usd if args.quality else None,
                          resume=Path(args.resume) if args.resume else None)
    print(f"results: {batch_dir}")
    if not args.dry_run and not args.no_dashboard:
        out = build(dashboard_path(args, args.dashboard), results_dir(args))
        print(f"dashboard: {out}")
    return 0


def cmd_rescore(args) -> int:
    tasks = {t.id: t for t in load_tasks("all", tasks_dir(args))}
    work = Path(tempfile.mkdtemp(prefix="guildeval-rescore-"))
    targets = []
    for p in args.paths or [str(results_dir(args))]:
        path = Path(p).resolve()  # later steps run git in other directories
        targets += [path] if (path / "meta.json").exists() else sorted(d.parent for d in path.rglob("meta.json"))
    for run_dir in targets:
        meta = json.loads((run_dir / "meta.json").read_text())
        if "started_epoch" not in meta:
            continue  # dry-run record
        score = rescore(run_dir, tasks[meta["task"]], work)
        acc = score["outcome"]["acceptance"]
        print(f"{meta['run_id']}: acceptance {acc['passed']}/{acc['total']}")
    shutil.rmtree(work, ignore_errors=True)
    return 0


def run_dirs(args) -> list[Path]:
    targets = []
    for p in args.paths or [str(results_dir(args))]:
        path = Path(p).resolve()  # later steps run git in other directories
        targets += [path] if (path / "meta.json").exists() else sorted(d.parent for d in path.rglob("meta.json"))
    return [t for t in targets if (t / "score.json").exists()]


def cmd_quality(args) -> int:
    tasks = {t.id: t for t in load_tasks("all", tasks_dir(args))}
    claude = shutil.which(args.claude) or args.claude
    disabled = disable_map(installed_plugins(claude)) if shutil.which(claude) else {}
    work = Path(tempfile.mkdtemp(prefix="guildeval-quality-"))
    spent = 0.0
    for run_dir in run_dirs(args):
        if (run_dir / "quality.json").exists() and not args.force:
            print(f"{run_dir.name}: already assessed (use --force to redo)")
            continue
        judge = not args.no_judge
        if judge and spent + args.judge_budget_usd > args.max_total_usd:
            print(f"{run_dir.name}: skipped, the cap leaves ${args.max_total_usd - spent:.2f}")
            continue
        meta = json.loads((run_dir / "meta.json").read_text())
        out = assess(run_dir, tasks[meta["task"]], work, claude=claude, disabled=disabled,
                     judge_budget=args.judge_budget_usd, judge=judge)
        spent += out["cost_usd"]
        tc = out["tests_check"]
        print(f"{run_dir.name}: tests {tc['status']}"
              + (f" ({tc['tests_written']} written, detect change {tc['detects_change']}, "
                 f"pass on real fix {tc['pass_rate_on_real_fix']})" if tc["status"] == "measured" else "")
              + (f"; judge {out.get('summary') or out['judge'].get('status')}" if judge else "")
              + f"; ${out['cost_usd']:.2f}")
    shutil.rmtree(work, ignore_errors=True)
    print(f"spent ${spent:.2f}")
    return 0


def cmd_dashboard(args) -> int:
    out = build(dashboard_path(args, args.out), results_dir(args))
    print(out)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--suite", default=str(EVALS), help="folder holding tasks/ and results/ (default evals/)")
    p.add_argument("--results", help="results folder (default <suite>/results)")
    sub = p.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check-tasks", help="verify task fixtures (no model calls)")
    c.add_argument("--tasks", default="all")
    c.add_argument("--verbose", action="store_true", help="list every visible-suite failure at the snapshot")
    c.set_defaults(fn=cmd_check)

    c = sub.add_parser("preflight", help="show what a run would use (no model calls)")
    c.add_argument("--arms")
    c.add_argument("--tasks", default="all")
    c.add_argument("--repeats", type=int, default=1)
    c.add_argument("--claude", default="claude")
    c.set_defaults(fn=cmd_preflight)

    c = sub.add_parser("run", help="run and score a batch (spends money)")
    c.add_argument("--arms", help="comma-separated arm names (default: arms.json default_arms)")
    c.add_argument("--tasks", default="all", help="comma-separated task ids, or all")
    c.add_argument("--repeats", type=int, default=1, help="runs per arm x task; 3+ to see variance")
    c.add_argument("--jobs", type=int, default=1, help="runs in parallel")
    c.add_argument("--label", default="", help="batch label shown on the dashboard, e.g. 'pre-cleanup'")
    c.add_argument("--max-total-usd", type=float, required=True, help="hard cap: each run gets at most what the batch has left after runs in flight")
    c.add_argument("--run-budget-usd", type=float, help="override every task's per-run cap")
    c.add_argument("--claude", default="claude")
    c.add_argument("--work-root", help="where disposable workspaces go (must be outside the repo)")
    c.add_argument("--keep-workspaces", action="store_true")
    c.add_argument("--dry-run", action="store_true", help="prepare workspaces and print commands without running")
    c.add_argument("--no-dashboard", action="store_true")
    c.add_argument("--dashboard", help="dashboard path (default <suite>/dashboard.html)")
    c.add_argument("--quality", action="store_true", help="assess each run after it finishes (see quality); "
                   "the judge's cost counts toward --max-total-usd")
    c.add_argument("--judge-budget-usd", type=float, default=2.0, help="cap per judge call")
    c.add_argument("--resume", metavar="BATCH_DIR", help="finish an interrupted batch in place: rerun runs that "
                   "never ran or hit a usage limit; its spend so far counts toward --max-total-usd")
    c.set_defaults(fn=cmd_run)

    c = sub.add_parser("rescore", help="re-score saved runs (no model calls)")
    c.add_argument("paths", nargs="*", help="run or batch folders (default: every run)")
    c.set_defaults(fn=cmd_rescore)

    c = sub.add_parser("quality", help="assess saved runs: own-test checks plus a blind reviewer (capped)")
    c.add_argument("paths", nargs="*", help="run or batch folders (default: every run)")
    c.add_argument("--max-total-usd", type=float, required=True, help="hard cap on judge spending")
    c.add_argument("--judge-budget-usd", type=float, default=2.0, help="cap per judge call")
    c.add_argument("--no-judge", action="store_true", help="only the deterministic test checks (free)")
    c.add_argument("--force", action="store_true", help="assess runs that already have quality.json")
    c.add_argument("--claude", default="claude")
    c.set_defaults(fn=cmd_quality)

    c = sub.add_parser("dashboard", help="build the HTML dashboard")
    c.add_argument("--out", help="output path (default <suite>/dashboard.html)")
    c.set_defaults(fn=cmd_dashboard)

    args = p.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
