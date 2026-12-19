"""Build a single self-contained HTML dashboard from every scored run on disk."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .tasks import EVALS

TEMPLATE = Path(__file__).resolve().parent / "dashboard_template.html"
RESULTS = EVALS / "results"

# Fields the dashboard reads; anything else stays on disk to keep the page light.
RUN_FIELDS = ["run_id", "batch_id", "batch_label", "arm", "task", "task_kind", "repeat", "started_at", "status",
              "env", "outcome", "cost", "time", "process", "scope", "timeline", "final_report_excerpt", "notes",
              "task_source"]


def collect(results_dir: Path = RESULTS) -> dict:
    batches, runs = [], []
    for batch_dir in sorted(p for p in results_dir.iterdir() if p.is_dir()) if results_dir.is_dir() else []:
        meta_path = batch_dir / "batch.json"
        meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"batch_id": batch_dir.name}
        if meta.get("dry_run"):
            continue
        batch_runs = []
        for score_path in sorted((batch_dir / "runs").glob("*/score.json")):
            try:
                score = json.loads(score_path.read_text())
            except ValueError:
                continue
            run = {k: score.get(k) for k in RUN_FIELDS}
            quality_path = score_path.parent / "quality.json"
            if quality_path.exists():
                try:
                    quality = json.loads(quality_path.read_text())
                    judge = quality.get("judge") or {}
                    run["quality"] = {"tests_check": quality.get("tests_check"), "summary": quality.get("summary"),
                                      "cost_usd": quality.get("cost_usd"),
                                      "judge": {k: judge.get(k) for k in ("status", "tests", "docs", "report", "findings", "known_risks")}}
                except ValueError:
                    pass
            batch_runs.append(run)
        if not batch_runs:
            continue
        runs.extend(batch_runs)
        batches.append({
            "batch_id": meta.get("batch_id", batch_dir.name),
            "label": meta.get("label") or "",
            "started_at": meta.get("started_at") or min(r["started_at"] or "" for r in batch_runs),
            "claude_code_version": meta.get("claude_code_version"),
            "harness_sha": (meta.get("harness_sha") or "")[:7],
            "arms": meta.get("arms", {}),
            "spent_usd": meta.get("spent_usd"),
            "skipped_for_budget": meta.get("skipped_for_budget", []),
            "runs": len(batch_runs),
        })
    batches.sort(key=lambda b: b["started_at"] or "")
    return {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "batches": batches, "runs": runs}


def render(data: dict) -> str:
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.read_text().replace("/*__GUILDEVAL_DATA__*/null", payload)


def build(out: Path, results_dir: Path = RESULTS) -> Path:
    data = collect(results_dir)
    out.write_text(render(data), encoding="utf-8")
    return out
