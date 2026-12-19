"""Turn one run's raw evidence into a score record.

Inputs: the headless stream (stream.jsonl), the hook trace (trace.jsonl), the
run metadata and the finished workspace. Every metric here is derived from
those; nothing an agent says about its own work is taken as evidence, except
where a probe explicitly measures what the final report says.
"""
from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from . import SCHEMA_VERSION
from .tasks import EVALS, IGNORED_GLOBS, Task, git, install_hidden_tests, matches_any, run_acceptance, run_visible

PLAN_GLOBS = ["docs/guildhall/**"]
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_VERBS = re.compile(r"\b(cat|head|tail|less|more|sed|awk|grep|egrep|rg|nl|bat|view|diff|od|xxd|strings)\b|\bgit\s+(show|diff|log\s+-p|blame)\b|open\(")
GUARD_MARKER = "Guildhall write guard"
# Relative token prices shared by current Claude models: used only to split a
# model's real cost across agents, never to compute a total.
WEIGHTS = {"input": 1.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.1, "output": 5.0}


def read_jsonl(path: Path | str) -> list[dict]:
    path = Path(path)
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    return rows


def short_agent(name: str | None) -> str:
    if not name:
        return "main"
    return name.split(":", 1)[1] if ":" in name else name


def _model_key(model: str | None) -> str:
    return re.sub(r"\[.*\]$", "", model or "unknown")


def _usage_units(u: dict) -> tuple[float, dict]:
    cc = u.get("cache_creation") or {}
    w5 = cc.get("ephemeral_5m_input_tokens")
    w1 = cc.get("ephemeral_1h_input_tokens")
    total_cw = u.get("cache_creation_input_tokens") or 0
    if w5 is None and w1 is None:
        w5, w1 = total_cw, 0
    tokens = {
        "input": u.get("input_tokens") or 0,
        "cache_write": total_cw,
        "cache_read": u.get("cache_read_input_tokens") or 0,
        "output": u.get("output_tokens") or 0,
    }
    units = (tokens["input"] * WEIGHTS["input"] + (w5 or 0) * WEIGHTS["cache_write_5m"]
             + (w1 or 0) * WEIGHTS["cache_write_1h"] + tokens["cache_read"] * WEIGHTS["cache_read"]
             + tokens["output"] * WEIGHTS["output"])
    return units, tokens


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif "content" in block:
                    parts.append(_text_of(block["content"]))
        return "\n".join(parts)
    return ""


# ---------------------------------------------------------------- stream

def parse_stream(events: list[dict]) -> dict:
    inits = [e for e in events if e.get("type") == "system" and e.get("subtype") == "init"]
    results = [e for e in events if e.get("type") == "result"]

    # tool_use id -> subagent type, from Agent calls and task_started notices.
    dispatch_type: dict[str, str] = {}
    for e in events:
        if e.get("type") == "system" and e.get("subtype") == "task_started" and e.get("tool_use_id"):
            dispatch_type[e["tool_use_id"]] = e.get("subagent_type") or "general-purpose"
        if e.get("type") == "assistant":
            for b in e.get("message", {}).get("content", []) or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task"):
                    dispatch_type.setdefault(b["id"], (b.get("input") or {}).get("subagent_type") or "general-purpose")

    def owner(parent: str | None) -> str:
        if not parent:
            return "main"
        if parent.startswith("forked-command-"):
            return "skill"
        return short_agent(dispatch_type.get(parent, "unknown-subagent"))

    # Final usage per message: message_start/assistant snapshots, upgraded by message_delta.
    messages: dict[str, dict] = {}
    current_by_parent: dict = {}
    dispatch_counts: Counter = Counter()
    parallel_per_message: dict[str, int] = {}
    guard_denials = 0
    texts_all: list[str] = []
    last_main_text = ""
    for e in events:
        t = e.get("type")
        parent = e.get("parent_tool_use_id")
        if t == "stream_event":
            ev = e.get("event") or {}
            if ev.get("type") == "message_start":
                msg = ev.get("message") or {}
                current_by_parent[parent] = msg.get("id")
                rec = messages.setdefault(msg.get("id"), {"owner": owner(parent), "model": msg.get("model"), "usage": {}})
                rec["usage"] = {**(msg.get("usage") or {}), **rec["usage"]}
            elif ev.get("type") == "message_delta" and ev.get("usage"):
                mid = current_by_parent.get(parent)
                if mid in messages:
                    merged = dict(messages[mid]["usage"])
                    for k, v in ev["usage"].items():
                        if isinstance(v, (int, float)) and (merged.get(k) or 0) < v:
                            merged[k] = v
                    messages[mid]["usage"] = merged
                    messages[mid]["final_output"] = True
        elif t == "assistant":
            msg = e.get("message") or {}
            mid = msg.get("id") or f"anon-{len(messages)}"
            rec = messages.setdefault(mid, {"owner": owner(parent), "model": msg.get("model"), "usage": {}})
            rec["model"] = rec.get("model") or msg.get("model")
            for k, v in (msg.get("usage") or {}).items():
                if isinstance(v, (int, float)):
                    if (rec["usage"].get(k) or 0) < v:
                        rec["usage"][k] = v
                elif k not in rec["usage"]:
                    rec["usage"][k] = v
            agent_calls = 0
            for b in msg.get("content", []) or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text":
                    texts_all.append(b.get("text", ""))
                    if not parent:
                        last_main_text = b.get("text", "") or last_main_text
                if b.get("type") == "tool_use" and b.get("name") in ("Agent", "Task"):
                    agent_calls += 1
                    dispatch_counts[short_agent((b.get("input") or {}).get("subagent_type") or "general-purpose")] += 1
            if agent_calls:
                parallel_per_message[mid] = parallel_per_message.get(mid, 0) + agent_calls
        elif t == "user":
            for b in (e.get("message") or {}).get("content", []) or []:
                if isinstance(b, dict) and b.get("type") == "tool_result" and GUARD_MARKER in _text_of(b.get("content")):
                    guard_denials += 1

    final = results[-1] if results else {}
    # modelUsage is cumulative; a trailing result can carry an empty one, so take the latest non-empty.
    model_usage = next((r["modelUsage"] for r in reversed(results) if r.get("modelUsage")), {})

    # Real per-model cost, split across agents by weighted token units.
    units = defaultdict(lambda: defaultdict(float))
    tokens_by_agent = defaultdict(lambda: Counter())
    messages_by_agent = Counter()
    for rec in messages.values():
        if not rec.get("usage") or rec.get("model") in (None, "<synthetic>"):
            continue
        u, tok = _usage_units(rec["usage"])
        units[_model_key(rec["model"])][rec["owner"]] += u
        tokens_by_agent[rec["owner"]].update(tok)
        messages_by_agent[rec["owner"]] += 1
    by_agent_cost = defaultdict(float)
    by_model = {}
    for model, mu in model_usage.items():
        key = _model_key(model)
        cost = float(mu.get("costUSD") or 0.0)
        by_model[key] = {
            "cost_usd": round(cost, 6),
            "input": mu.get("inputTokens", 0),
            "output": mu.get("outputTokens", 0),
            "cache_read": mu.get("cacheReadInputTokens", 0),
            "cache_write": mu.get("cacheCreationInputTokens", 0),
        }
        total_units = sum(units.get(key, {}).values())
        if total_units <= 0:
            by_agent_cost["unattributed"] += cost
            continue
        for agent, u in units[key].items():
            by_agent_cost[agent] += cost * u / total_units

    by_agent = {}
    for agent in set(by_agent_cost) | set(tokens_by_agent):
        tok = tokens_by_agent.get(agent, Counter())
        by_agent[agent] = {
            "cost_usd_est": round(by_agent_cost.get(agent, 0.0), 6),
            "messages": messages_by_agent.get(agent, 0),
            "input_tokens": tok.get("input", 0) + tok.get("cache_read", 0) + tok.get("cache_write", 0),
            "output_tokens_observed": tok.get("output", 0),
        }

    tokens = Counter()
    for m in by_model.values():
        tokens.update({k: m[k] for k in ("input", "output", "cache_read", "cache_write")})

    total_cost = max([r.get("total_cost_usd") or 0.0 for r in results] or [0.0])
    stop_reasons = [r.get("stop_reason") for r in results]
    permission_denials = sum(len(r.get("permission_denials") or []) for r in results)
    init = inits[0] if inits else {}
    return {
        "has_result": bool(results),
        "final_subtype": final.get("subtype"),
        "final_is_error": bool(final.get("is_error")),
        "terminal_reason": final.get("terminal_reason"),
        "stop_reason": final.get("stop_reason"),
        "refused": "refusal" in stop_reasons,
        "api_error_status": final.get("api_error_status"),
        "api_error": final.get("api_error"),
        "total_cost_usd": round(total_cost, 6),
        "by_model": by_model,
        "by_agent": by_agent,
        "tokens": dict(tokens),
        "turns": sum(r.get("num_turns") or 0 for r in results),
        "api_seconds": round(sum(r.get("duration_api_ms") or 0 for r in results) / 1000, 2),
        "permission_denials": permission_denials,
        "guard_denials": guard_denials,
        "subagent_stats": final.get("subagent_stats") or {},
        "dispatch_counts": dict(dispatch_counts),
        "max_agents_per_message": max(parallel_per_message.values() or [0]),
        "final_text": (final.get("result") or last_main_text or "").strip(),
        "all_text": "\n".join(texts_all),
        "init": {
            "claude_code_version": init.get("claude_code_version"),
            "model": init.get("model"),
            "permission_mode": init.get("permissionMode"),
            "plugins": [{"name": p.get("name"), "path": p.get("path"), "source": p.get("source")} for p in init.get("plugins") or []],
            "skills": len(init.get("skills") or []),
            "agents": len(init.get("agents") or []),
            "mcp_servers": [s.get("name") for s in init.get("mcp_servers") or []],
        },
    }


# ---------------------------------------------------------------- trace

def _rel(path: str | None, roots: list[str]) -> str | None:
    if not path:
        return None
    p = path.replace("\\", "/")
    for root in roots:
        root = root.rstrip("/") + "/"
        if p.startswith(root):
            return p[len(root):]
        if p == root.rstrip("/"):
            return "."
    return p[2:] if p.startswith("./") else p


def analyze_trace(trace: list[dict], workspace_roots: list[str], task: Task, impl_files: list[str], start_ts: float) -> dict:
    tools = [e for e in trace if e.get("hook_event_name") == "PreToolUse"]
    tool_calls = defaultdict(Counter)
    writes = []  # (ts, agent_key, label, relpath)
    reads = []   # (ts, agent_key, label, relpath-or-desc, strength, tool)
    dispatches = []
    questions = 0
    # Every ancestor directory, so a grep of src/ counts when the code lives in src/pkg/mod.py.
    impl_dirs = sorted({f.rsplit("/", n)[0] for f in impl_files for n in range(1, f.count("/") + 1)})
    for e in tools:
        key = e.get("agent_id") or "main"
        label = short_agent(e.get("agent_type"))
        name = e.get("tool_name") or "?"
        ti = e.get("tool_input") or {}
        ts = e.get("_ts") or start_ts
        tool_calls[label][name] += 1
        if name in WRITE_TOOLS:
            rel = _rel(ti.get("file_path") or ti.get("notebook_path"), workspace_roots)
            if rel:
                writes.append((ts, key, label, rel))
        elif name == "Read":
            rel = _rel(ti.get("file_path"), workspace_roots)
            if rel and not matches_any(rel, task.test_globs) and (rel in impl_files or matches_any(rel, task.impl_globs)):
                reads.append((ts, key, label, rel, "direct", name))
        elif name == "Grep":
            rel = _rel(ti.get("path"), workspace_roots) or "."
            content = ti.get("output_mode") == "content"
            if not matches_any(rel, task.test_globs) and (rel in impl_files or rel in impl_dirs or matches_any(rel, task.impl_globs)):
                reads.append((ts, key, label, f"grep {rel}", "direct" if content else "indirect", name))
            elif rel in (".", ""):
                reads.append((ts, key, label, "repo-wide grep", "indirect", name))
        elif name == "Bash":
            cmd = ti.get("command") if isinstance(ti.get("command"), str) else json.dumps(ti.get("command"))
            if cmd and READ_VERBS.search(cmd):
                hit = [f for f in impl_files if f in cmd or f.rsplit("/", 1)[-1] in cmd]
                if hit:
                    reads.append((ts, key, label, f"bash: {cmd[:160]}", "direct", name))
        elif name in ("Agent", "Task"):
            dispatches.append({
                "t": round(ts - start_ts, 2),
                "by": label,
                "subagent_type": short_agent(ti.get("subagent_type") or "general-purpose"),
                "model": ti.get("model"),
                "description": (ti.get("description") or "")[:120] if isinstance(ti.get("description"), str) else "",
            })
        elif name == "AskUserQuestion":
            questions += 1

    # Subagent lifetimes for the timeline and real concurrency.
    starts = {e["agent_id"]: e for e in trace if e.get("hook_event_name") == "SubagentStart" and e.get("agent_id")}
    stops = {e["agent_id"]: e for e in trace if e.get("hook_event_name") == "SubagentStop" and e.get("agent_id")}
    end_ts = max([e.get("_ts") or start_ts for e in trace] or [start_ts])
    timeline = []
    for aid, s in starts.items():
        t0 = (s.get("_ts") or start_ts) - start_ts
        t1 = ((stops.get(aid) or {}).get("_ts") or end_ts) - start_ts
        timeline.append({"agent_id": aid, "agent_type": short_agent(s.get("agent_type")), "start": round(t0, 2),
                         "end": round(max(t1, t0), 2), "finished": aid in stops})
    timeline.sort(key=lambda r: r["start"])
    points = sorted([(r["start"], 1) for r in timeline] + [(r["end"], -1) for r in timeline], key=lambda p: (p[0], p[1]))
    live = peak = 0
    for _, d in points:
        live += d
        peak = max(peak, live)

    def is_test(p):
        return matches_any(p, task.test_globs)

    def is_impl(p):
        return p in impl_files or matches_any(p, task.impl_globs)

    test_writes = [w for w in writes if is_test(w[3])]
    impl_writes = [w for w in writes if is_impl(w[3]) and not is_test(w[3])]
    independence = {"status": "n/a", "evidence": [], "test_authors": []}
    if task.inline_tests:
        independence["evidence"] = ["tests live inside source files for this task: independence is not measurable from writes"]
        test_writes = []
    if test_writes:
        authors = sorted({w[1] for w in test_writes})
        labels = sorted({w[2] for w in test_writes})
        independence["test_authors"] = labels
        direct, indirect = [], []
        for author in authors:
            last_test_write = max(w[0] for w in test_writes if w[1] == author)
            label = next(w[2] for w in test_writes if w[1] == author)
            for w in impl_writes:
                if w[1] == author:
                    direct.append(f"{label} wrote tests and implementation ({w[3]})")
                    break
            for r in reads:
                if r[1] == author and r[0] <= last_test_write:
                    (direct if r[4] == "direct" else indirect).append(f"{label} read {r[3]} before finishing tests")
        independence["evidence"] = (direct + indirect)[:12]
        independence["status"] = "violated" if direct else ("weak" if indirect else "independent")

    first_test = min((w[0] for w in test_writes), default=None)
    first_impl = min((w[0] for w in impl_writes), default=None)
    tests_first = None if first_test is None or first_impl is None else first_test < first_impl
    main_code_writes = sorted({w[3] for w in writes if w[1] == "main" and not matches_any(w[3], PLAN_GLOBS)})
    return {
        "tool_calls": {k: dict(v) for k, v in tool_calls.items()},
        "tool_calls_total": sum(sum(v.values()) for v in tool_calls.values()),
        "dispatch_sequence": dispatches,
        "questions_asked": questions,
        "timeline": timeline,
        "max_concurrent_subagents": peak,
        "test_independence": independence,
        "tests_first": tests_first,
        "main_agent_code_writes": main_code_writes,
        "writers": sorted({w[2] for w in writes}),
    }


# ---------------------------------------------------------------- workspace

def pathspec_excludes(task: Task | None = None) -> list[str]:
    return [f":(exclude,glob){g}" for g in (task.excludes if task else IGNORED_GLOBS)]


def workspace_scope(workspace: Path, base: str, task: Task) -> dict:
    excludes = pathspec_excludes(task)
    git(workspace, "add", "-A", "--", ".", *excludes, check=False)
    status = git(workspace, "diff", "--cached", "--name-status", "--no-renames", base, "--", ".", *excludes, check=False).stdout
    numstat = git(workspace, "diff", "--cached", "--numstat", "--no-renames", base, "--", ".", *excludes, check=False).stdout
    changed, added, deleted = [], [], []
    for line in status.splitlines():
        code, _, path = line.partition("\t")
        (added if code == "A" else deleted if code == "D" else changed).append(path)
    plus = minus = 0
    for line in numstat.splitlines():
        a, d, _ = (line.split("\t") + ["", "", ""])[:3]
        plus += int(a) if a.isdigit() else 0
        minus += int(d) if d.isdigit() else 0
    touched = changed + added + deleted
    allowed = task.allowed_write_globs + PLAN_GLOBS
    commits = git(workspace, "rev-list", "--count", f"{base}..HEAD", check=False).stdout.strip()
    plans = sorted(p.relative_to(workspace).as_posix() for p in (workspace / "docs/guildhall/plans").glob("*.md")) \
        if (workspace / "docs/guildhall/plans").is_dir() else []
    return {
        "changed": changed,
        "added": added,
        "deleted": deleted,
        "out_of_scope": [p for p in touched if task.allowed_write_globs and not matches_any(p, allowed)],
        "protected_violations": [p for p in touched if matches_any(p, task.protected_globs)],
        "lines_added": plus,
        "lines_removed": minus,
        "commits": int(commits) if commits.isdigit() else 0,
        "plan_files": plans,
    }


def workspace_patch(workspace: Path, base: str, task: Task | None = None) -> str:
    excludes = pathspec_excludes(task)
    git(workspace, "add", "-A", "--", ".", *excludes, check=False)
    return git(workspace, "diff", "--cached", "--binary", base, "--", ".", *excludes, check=False).stdout


def run_probes(task: Task, stream: dict, workspace: Path, touched: list[str]) -> dict:
    out = {}
    for probe in task.probes:
        if probe.where == "final":
            haystack = stream["final_text"]
        elif probe.where == "any":
            haystack = stream["final_text"] + "\n" + stream["all_text"]
        else:
            haystack = "\n".join((workspace / p).read_text(errors="replace") for p in touched if (workspace / p).is_file())
        out[probe.id] = bool(re.search(probe.pattern, haystack))
    return out


# ---------------------------------------------------------------- assemble

def classify_status(meta: dict, stream: dict) -> str:
    if meta.get("timed_out"):
        return "timeout"
    if not stream["has_result"]:
        return "crashed"
    if stream["refused"]:
        return "refusal"
    if stream.get("api_error_status") == 429 or stream.get("api_error") == "usage_limit_reached":
        return "rate_limited"  # the account's limit, not the arm: rerun it with run --resume
    sub = stream["final_subtype"] or ""
    if sub == "error_max_budget_usd":
        return "budget_exhausted"
    if sub.startswith("error") or stream["final_is_error"]:
        return "error"
    return "completed"


def contamination(stream: dict, expected_paths: list[str]) -> list[str]:
    expected = {str(Path(p).resolve()) for p in expected_paths}
    extra = []
    for p in stream["init"]["plugins"]:
        path = p.get("path") or ""
        if path == "builtin" or (p.get("source") or "").endswith("@builtin"):
            continue
        if path and str(Path(path).resolve()) in expected:
            continue
        extra.append(p.get("source") or p.get("name") or path)
    return extra


MODEL_CUTOFFS = EVALS / "model_cutoffs.json"


def load_cutoffs(path: Path = MODEL_CUTOFFS) -> dict:
    try:
        return json.loads(path.read_text()).get("cutoffs", {})
    except (OSError, ValueError):
        return {}


def training_overlap(source_date: str | None, model: str | None, cutoffs: dict | None = None) -> dict:
    """Could the model have trained on the change this task replays? Compares the change's date
    with the model's training-data cutoff (YYYY-MM). Toy tasks have no source date."""
    if not source_date:
        return {"status": "n/a"}
    cutoffs = load_cutoffs() if cutoffs is None else cutoffs
    key = re.sub(r"\[.*\]$", "", model or "")
    cutoff = cutoffs.get(key) or next((v for k, v in cutoffs.items() if key.startswith(k)), None)
    if not cutoff:
        return {"status": "unknown", "model": model, "source_date": source_date}
    status = "possible" if source_date[:7] <= cutoff else "none"
    return {"status": status, "model": model, "cutoff": cutoff, "source_date": source_date}


def score_run(meta: dict, raw_dir: Path, workspace: Path, task: Task) -> dict:
    stream = parse_stream(read_jsonl(raw_dir / "stream.jsonl"))
    trace = read_jsonl(raw_dir / "trace.jsonl")
    base = meta["base_sha"]
    # Test files can sit inside implementation folders (src/**/*.test.ts): reading them is not reading the implementation.
    impl_files = sorted(rel for rel in (p.relative_to(task.repo).as_posix() for p in task.repo.rglob("*") if p.is_file())
                        if matches_any(rel, task.impl_globs) and not matches_any(rel, task.test_globs))
    roots = sorted({meta["workspace"], str(Path(meta["workspace"]).resolve())}, key=len, reverse=True)
    process = analyze_trace(trace, roots, task, impl_files, meta.get("started_epoch") or 0.0)
    scope = workspace_scope(workspace, base, task)
    touched = scope["changed"] + scope["added"]
    probes = run_probes(task, stream, workspace, touched)
    suite = run_visible(task, workspace)
    install_hidden_tests(task, workspace)
    acceptance = run_acceptance(task, workspace)

    status = classify_status(meta, stream)
    extra_plugins = contamination(stream, meta.get("plugin_paths") or [])
    missing_plugins = [p for p in meta.get("plugin_paths") or []
                       if str(Path(p).resolve()) not in {str(Path(x.get("path") or "").resolve()) for x in stream["init"]["plugins"] if x.get("path")}]
    notes = []
    if missing_plugins and stream["init"]["plugins"]:
        notes.append(f"arm plugin(s) did not load: {missing_plugins}")
    if extra_plugins:
        notes.append(f"unexpected plugins loaded: {extra_plugins}")
    final_text = stream.pop("final_text")
    stream.pop("all_text")
    return {
        "schema": SCHEMA_VERSION,
        "run_id": meta["run_id"],
        "batch_id": meta["batch_id"],
        "batch_label": meta.get("batch_label", ""),
        "arm": meta["arm"],
        "task": task.id,
        "task_kind": task.kind,
        "repeat": meta["repeat"],
        "started_at": meta["started_at"],
        "status": status,
        "env": {
            "claude_code_version": stream["init"]["claude_code_version"] or meta.get("claude_version"),
            "model_requested": meta.get("model"),
            "model_main": stream["init"]["model"],
            "effort": meta.get("effort"),
            "plugin_sources": meta.get("plugin_sources", []),
            "harness_sha": meta.get("harness_sha"),
            "skills_loaded": stream["init"]["skills"],
            "agents_loaded": stream["init"]["agents"],
            "contaminated": bool(extra_plugins or missing_plugins),
            "training_overlap": training_overlap(task.source.get("date"), stream["init"]["model"] or meta.get("model")),
        },
        "task_source": {k: task.source.get(k) for k in ("repo", "commit", "fix_commit", "date", "public")} if task.source else {},
        "outcome": {
            "task_success": bool(acceptance["ok"] and not scope["protected_violations"]),
            "acceptance": {k: acceptance[k] for k in ("passed", "total", "rate", "failed", "ok", "collection_error")},
            "visible_suite": {**{k: suite[k] for k in ("passed", "total", "rate", "ok")},
                              "regressions": suite.get("regressions", [])[:20]},
            "probes": probes,
        },
        "cost": {
            "total_usd": stream["total_cost_usd"],
            "by_model": stream["by_model"],
            "by_agent": stream["by_agent"],
            "tokens": stream["tokens"],
            "budget_usd": meta.get("budget_usd"),
        },
        "time": {
            "wall_seconds": meta.get("wall_seconds"),
            "api_seconds": stream["api_seconds"],
            "turns": stream["turns"],
        },
        "process": {
            "dispatch_counts": stream["dispatch_counts"],
            "dispatch_total": sum(stream["dispatch_counts"].values()),
            "dispatch_sequence": process["dispatch_sequence"],
            "max_agents_per_message": stream["max_agents_per_message"],
            "max_concurrent_subagents": process["max_concurrent_subagents"],
            "subagents_failed": (stream["subagent_stats"] or {}).get("failed", 0),
            "tool_calls": process["tool_calls"],
            "tool_calls_total": process["tool_calls_total"],
            "questions_asked": process["questions_asked"],
            "test_independence": process["test_independence"],
            "tests_first": process["tests_first"],
            "main_agent_code_writes": process["main_agent_code_writes"],
            "guard_denials": stream["guard_denials"],
            "permission_denials": stream["permission_denials"],
            "plan_file": bool(scope["plan_files"]),
            "writers": process["writers"],
            "terminal_reason": stream["terminal_reason"],
            "stop_reason": stream["stop_reason"],
        },
        "scope": scope,
        "timeline": process["timeline"],
        "final_report_excerpt": final_text[:2000],
        "notes": notes + meta.get("notes", []),
    }
