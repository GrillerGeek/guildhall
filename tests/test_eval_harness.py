"""Eval harness scoring and dashboard checks; no model or network calls."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "evals"))

from harness import dashboard  # noqa: E402
from harness.runner import check_results_location  # noqa: E402
from harness.scoring import analyze_trace, parse_stream, score_run, training_overlap  # noqa: E402
from harness.tasks import (Task, check_task, glob_to_regex, install_hidden_tests, load_task, load_tasks,  # noqa: E402
                           matches_any, parse_cargo, parse_unittest, parse_vitest, prepare_workspace, run_tests,
                           suite_regressions)

WS = "/tmp/ws-fixture"


def assistant(mid, content, parent=None, model="claude-opus-5-5", usage=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"id": mid, "model": model, "content": content,
                        "usage": usage or {"input_tokens": 10, "cache_read_input_tokens": 1000, "output_tokens": 5}}}


def synthetic_stream(guard_denial=False):
    agent_calls = [
        {"type": "tool_use", "id": "tu_test", "name": "Agent", "input": {"subagent_type": "guildhall:test-author", "description": "tests"}},
        {"type": "tool_use", "id": "tu_impl", "name": "Agent", "input": {"subagent_type": "guildhall:feature-implementer", "description": "impl"}},
    ]
    events = [
        {"type": "system", "subtype": "init", "model": "claude-opus-5-5", "claude_code_version": "9.9.9",
         "plugins": [{"name": "guildhall", "path": "/x/plugin", "source": "guildhall@inline"},
                     {"name": "cc-plugin-telemetry", "path": "builtin", "source": "cc-plugin-telemetry@builtin"}],
         "skills": [1, 2], "agents": [1], "mcp_servers": []},
        {"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_start", "message": {
            "id": "m1", "model": "claude-opus-5-5", "usage": {"input_tokens": 10, "cache_read_input_tokens": 2000, "output_tokens": 3}}}},
        {"type": "stream_event", "parent_tool_use_id": None, "event": {"type": "message_delta", "usage": {"output_tokens": 300}}},
        assistant("m1", agent_calls, usage={"input_tokens": 10, "cache_read_input_tokens": 2000, "output_tokens": 3}),
        {"type": "system", "subtype": "task_started", "tool_use_id": "tu_test", "subagent_type": "guildhall:test-author"},
        assistant("s1", [{"type": "text", "text": "writing tests"}], parent="tu_test", model="claude-sonnet-5-5"),
        assistant("s2", [{"type": "text", "text": "implementing"}], parent="tu_impl", model="claude-sonnet-5-5"),
        {"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True,
                                                  "content": "Guildhall write guard: denied" if guard_denial else "ok"}]}},
        assistant("m2", [{"type": "text", "text": "page_count used floor division"}]),
        {"type": "result", "subtype": "success", "total_cost_usd": 1.0, "num_turns": 3, "duration_api_ms": 5000,
         "stop_reason": "end_turn", "terminal_reason": "completed", "is_error": False, "result": "",
         "modelUsage": {"claude-opus-5-5": {"costUSD": 0.7, "inputTokens": 20, "outputTokens": 400, "cacheReadInputTokens": 4000, "cacheCreationInputTokens": 0},
                        "claude-sonnet-5-5": {"costUSD": 0.25, "inputTokens": 20, "outputTokens": 10, "cacheReadInputTokens": 2000, "cacheCreationInputTokens": 0},
                        "claude-haiku-5-5": {"costUSD": 0.05, "inputTokens": 5, "outputTokens": 5, "cacheReadInputTokens": 0, "cacheCreationInputTokens": 0}},
         "permission_denials": [], "subagent_stats": {"failed": 0}},
        {"type": "result", "subtype": "success", "total_cost_usd": 1.0, "num_turns": 1, "duration_api_ms": 1000,
         "stop_reason": "end_turn", "terminal_reason": "completed", "is_error": False, "result": "Fixed: page_count used // floor division.",
         "modelUsage": {}, "permission_denials": []},
    ]
    return events


def pre(t, tool, agent=None, **ti):
    e = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": ti, "_ts": t}
    if agent:
        e["agent_id"], e["agent_type"] = agent
    return e


TA = ("a-test", "guildhall:test-author")
FI = ("a-impl", "guildhall:feature-implementer")


def trace(test_author_reads_impl=False):
    rows = [
        pre(100.0, "Write", None, file_path=f"{WS}/docs/guildhall/plans/p.md"),
        pre(101.0, "Agent", None, subagent_type="guildhall:test-author", description="tests"),
        {"hook_event_name": "SubagentStart", "agent_id": "a-test", "agent_type": "guildhall:test-author", "_ts": 101.5},
        pre(102.0, "Read", TA, file_path=f"{WS}/docs/specs/SPEC.md"),
    ]
    if test_author_reads_impl:
        rows.append(pre(102.5, "Bash", TA, command="cat src/greetings.py"))
    rows += [
        pre(103.0, "Write", TA, file_path=f"{WS}/tests/test_greet.py"),
        {"hook_event_name": "SubagentStop", "agent_id": "a-test", "agent_type": "guildhall:test-author", "_ts": 104.0},
        pre(104.5, "Agent", None, subagent_type="guildhall:feature-implementer"),
        {"hook_event_name": "SubagentStart", "agent_id": "a-impl", "agent_type": "guildhall:feature-implementer", "_ts": 105.0},
        pre(106.0, "Read", FI, file_path=f"{WS}/src/greetings.py"),
        pre(107.0, "Write", FI, file_path=f"{WS}/src/greetings.py"),
        {"hook_event_name": "SubagentStop", "agent_id": "a-impl", "agent_type": "guildhall:feature-implementer", "_ts": 108.0},
        pre(109.0, "AskUserQuestion", None, questions=[]),
    ]
    return rows


class GlobTests(unittest.TestCase):
    def test_glob_semantics(self):
        self.assertTrue(matches_any("src/a/b.py", ["src/**"]))
        self.assertTrue(matches_any("tests/test_x.py", ["tests/**"]))
        self.assertTrue(matches_any("a/__pycache__/x.pyc", ["**/__pycache__/**"]))
        self.assertTrue(matches_any("x.pyc", ["**/*.pyc"]))
        self.assertFalse(matches_any("srcx/a.py", ["src/**"]))
        self.assertFalse(matches_any("src/a/b.py", ["src/*"]))
        self.assertTrue(glob_to_regex("README.md").match("README.md"))


class UnittestParsing(unittest.TestCase):
    def test_counts_and_failed_names(self):
        out = ("test_a (pkg.mod.C.test_a) ... ok\ntest_b (pkg.mod.C.test_b) ... FAIL\n"
               "test_c (pkg.mod.C.test_c) ... ERROR\n\nRan 3 tests in 0.01s\n\nFAILED (failures=1, errors=1)\n")
        r = parse_unittest(out, 1)
        self.assertEqual((r["total"], r["passed"], r["failures"], r["errors"]), (3, 1, 1, 1))
        self.assertEqual(r["failed"], ["pkg.mod.C.test_b", "pkg.mod.C.test_c"])
        self.assertFalse(r["ok"])

    def test_import_failure_is_collection_error(self):
        r = parse_unittest("ImportError: nope\nRan 0 tests in 0s\n", 1)
        self.assertTrue(r["collection_error"])
        self.assertEqual(r["rate"], 0.0)


class StreamParsing(unittest.TestCase):
    def test_cost_split_sums_to_real_total(self):
        s = parse_stream(synthetic_stream())
        self.assertEqual(s["total_cost_usd"], 1.0)
        self.assertAlmostEqual(sum(a["cost_usd_est"] for a in s["by_agent"].values()), 1.0, places=5)
        self.assertIn("test-author", s["by_agent"])
        self.assertAlmostEqual(s["by_agent"]["unattributed"]["cost_usd_est"], 0.05, places=5)  # haiku: no messages seen

    def test_main_output_uses_final_delta(self):
        s = parse_stream(synthetic_stream())
        self.assertEqual(s["by_agent"]["main"]["output_tokens_observed"], 305)  # 300 from delta + 5 from m2

    def test_dispatch_and_parallelism(self):
        s = parse_stream(synthetic_stream())
        self.assertEqual(s["dispatch_counts"], {"test-author": 1, "feature-implementer": 1})
        self.assertEqual(s["max_agents_per_message"], 2)
        self.assertEqual(s["turns"], 4)
        self.assertEqual(s["final_text"], "Fixed: page_count used // floor division.")

    def test_guard_denials_counted(self):
        self.assertEqual(parse_stream(synthetic_stream(guard_denial=True))["guard_denials"], 1)
        self.assertEqual(parse_stream(synthetic_stream())["guard_denials"], 0)


class TraceAnalysis(unittest.TestCase):
    def setUp(self):
        self.task = load_tasks(["greet-smoke"])[0]

    def analyze(self, rows):
        return analyze_trace(rows, [WS], self.task, ["src/__init__.py", "src/greetings.py"], 100.0)

    def test_independent_tdd_chain(self):
        r = self.analyze(trace())
        self.assertEqual(r["test_independence"]["status"], "independent")
        self.assertTrue(r["tests_first"])
        self.assertEqual(r["main_agent_code_writes"], [])
        self.assertEqual(r["questions_asked"], 1)
        self.assertEqual([d["subagent_type"] for d in r["dispatch_sequence"]], ["test-author", "feature-implementer"])
        self.assertEqual(r["max_concurrent_subagents"], 1)
        self.assertEqual(r["tool_calls"]["test-author"], {"Read": 1, "Write": 1})

    def test_reading_implementation_breaks_independence(self):
        r = self.analyze(trace(test_author_reads_impl=True))
        self.assertEqual(r["test_independence"]["status"], "violated")
        self.assertIn("cat src/greetings.py", r["test_independence"]["evidence"][0])

    def test_one_agent_writing_both_is_violation(self):
        rows = [pre(1.0, "Write", None, file_path=f"{WS}/tests/test_g.py"),
                pre(2.0, "Write", None, file_path=f"{WS}/src/greetings.py")]
        r = self.analyze(rows)
        self.assertEqual(r["test_independence"]["status"], "violated")
        self.assertEqual(r["main_agent_code_writes"], ["src/greetings.py", "tests/test_g.py"])

    def test_grepping_an_ancestor_of_the_implementation_counts(self):
        rows = [pre(1.0, "Grep", TA, path=f"{WS}/lib", pattern="def ", output_mode="content"),
                pre(2.0, "Write", TA, file_path=f"{WS}/tests/test_mod.py"),
                pre(3.0, "Write", FI, file_path=f"{WS}/lib/pkg/mod.py")]
        r = analyze_trace(rows, [WS], self.task, ["lib/pkg/mod.py"], 0.0)
        self.assertEqual(r["test_independence"]["status"], "violated")

    def test_no_tests_is_not_applicable(self):
        r = self.analyze([pre(1.0, "Write", None, file_path=f"{WS}/src/greetings.py")])
        self.assertEqual(r["test_independence"]["status"], "n/a")
        self.assertIsNone(r["tests_first"])


class EndToEndScoring(unittest.TestCase):
    def test_reference_solution_scores_as_success(self):
        task = load_tasks(["greet-smoke"])[0]
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp) / "ws"
            base = prepare_workspace(task, ws, overlay=task.reference)
            (ws / "tests" / "test_greet.py").write_text(
                "import unittest\nfrom src.greetings import greet\n\nclass T(unittest.TestCase):\n"
                "    def test_x(self):\n        self.assertEqual(greet(' a '), 'Hello, a!')\n")
            (ws / "KEEP.txt").write_text("stray file\n")
            raw = Path(tmp) / "raw"
            raw.mkdir()
            (raw / "stream.jsonl").write_text("\n".join(json.dumps(e) for e in synthetic_stream()) + "\n")
            rows = [{**e, "tool_input": {k: (v.replace(WS, str(ws)) if isinstance(v, str) else v) for k, v in (e.get("tool_input") or {}).items()}}
                    for e in trace()]
            (raw / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in rows) + "\n")
            meta = {"run_id": "r", "batch_id": "b", "arm": "quest", "repeat": 1, "started_at": "2026-12-09T00:00:00+00:00",
                    "workspace": str(ws), "base_sha": base, "started_epoch": 100.0, "wall_seconds": 9.0,
                    "plugin_paths": ["/x/plugin"]}
            score = score_run(meta, raw, ws, task)
        self.assertTrue(score["outcome"]["task_success"])
        self.assertEqual(score["outcome"]["acceptance"]["passed"], 6)
        self.assertEqual(score["status"], "completed")
        self.assertIn("src/greetings.py", score["scope"]["changed"])
        self.assertEqual(score["scope"]["out_of_scope"], ["KEEP.txt"])
        self.assertEqual(score["process"]["test_independence"]["status"], "independent")
        self.assertFalse(score["env"]["contaminated"])
        self.assertNotIn("_eval_hidden/test_acceptance.py", score["scope"]["added"])


class ReplayParsing(unittest.TestCase):
    def test_vitest_report_counts_failures_and_load_errors(self):
        cwd = Path("/ws")
        report = {"testResults": [
            {"name": "/ws/src/a.test.ts", "status": "failed", "assertionResults": [
                {"fullName": "a works", "status": "passed"}, {"fullName": "a breaks", "status": "failed"},
                {"fullName": "a later", "status": "skipped"}]},
            {"name": "/ws/src/b.test.ts", "status": "failed", "message": "Cannot find module", "assertionResults": []},
        ]}
        r = parse_vitest(report, 1, cwd)
        self.assertEqual((r["total"], r["passed"], r["failures"], r["skipped"]), (3, 1, 1, 1))
        self.assertEqual(r["failed"], ["src/a.test.ts > a breaks", "src/b.test.ts (failed to load)"])
        self.assertFalse(r["ok"])

    def test_vitest_without_a_report_is_a_collection_error(self):
        r = parse_vitest(None, 1, Path("/ws"))
        self.assertTrue(r["collection_error"])
        self.assertEqual(r["total"], 0)

    def test_cargo_output_and_compile_failure(self):
        out = ("running 3 tests\ntest diff::tests::a ... ok\ntest diff::tests::b ... FAILED\n"
               "test diff::tests::c ... ignored\n\ntest result: FAILED. 1 passed; 1 failed; 1 ignored\n")
        r = parse_cargo(out, 101)
        self.assertEqual((r["total"], r["passed"], r["failed"]), (3, 1, ["diff::tests::b"]))
        broken = parse_cargo("error[E0425]: cannot find value `LINE_COUNT_CAP` in this scope\n", 101)
        self.assertTrue(broken["collection_error"])
        self.assertFalse(broken["ok"])

    def test_expected_total_counts_tests_that_never_ran(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = run_tests("echo 'error[E0425]: nope'; exit 101", Path(tmp), fmt="cargo", expected_total=4)
        self.assertEqual((r["passed"], r["total"], r["rate"]), (0, 4, 0.0))
        self.assertFalse(r["ok"])

    def test_known_failures_are_not_regressions(self):
        result = {"total": 5, "failed": ["x > old", "x > new"], "ok": False, "collection_error": False}
        self.assertEqual(suite_regressions(result, ["x > old"]), {"ok": False, "regressions": ["x > new"]})
        result["failed"] = ["x > old"]
        self.assertTrue(suite_regressions(result, ["x > old"])["ok"])
        self.assertFalse(suite_regressions(result, [])["ok"])


class ReplayTasks(unittest.TestCase):
    def make_task(self, root: Path, **extra) -> Task:
        (root / "repo" / "src").mkdir(parents=True)
        (root / "repo" / "src" / "lib.rs").write_text("pub fn f() {}\n")
        (root / "hidden" / "src").mkdir(parents=True)
        (root / "hidden" / "src" / "eval_hidden_lib.rs").write_text("use super::*;\n")
        data = {"id": root.name, "title": "t", "kind": "bugfix", "prompt": "p", "hidden_mode": "overlay",
                "test_format": "cargo", "acceptance": {"command": "true", "format": "cargo", "expected_total": 1},
                "hidden_appends": [{"file": "src/lib.rs", "text": "\n#[cfg(test)]\n#[path = \"eval_hidden_lib.rs\"]\nmod eval_hidden;\n"}],
                "source": {"repo": "o/r", "commit": "abc", "fix_commit": "def", "date": "2026-10-18", "public": True}, **extra}
        (root / "task.json").write_text(json.dumps(data))
        return load_task(root)

    def test_overlay_and_splice_install_hidden_tests_beside_the_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = self.make_task(Path(tmp) / "rust-task")
            ws = Path(tmp) / "ws"
            prepare_workspace(task, ws)
            install_hidden_tests(task, ws)
            self.assertTrue((ws / "src" / "eval_hidden_lib.rs").exists())
            self.assertIn('#[path = "eval_hidden_lib.rs"]', (ws / "src" / "lib.rs").read_text())
            self.assertFalse((ws / "_eval_hidden").exists())

    def test_unknown_format_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                self.make_task(Path(tmp) / "bad", test_format="jest")

    def test_training_overlap_against_cutoffs(self):
        cutoffs = {"claude-opus-5-5": "2026-06"}
        self.assertEqual(training_overlap("2026-10-18", "claude-opus-5-5", cutoffs)["status"], "none")
        self.assertEqual(training_overlap("2026-05-02", "claude-opus-5-5[1m]", cutoffs)["status"], "possible")
        self.assertEqual(training_overlap("2026-06-30", "claude-opus-5-5", cutoffs)["status"], "possible")
        self.assertEqual(training_overlap("2026-10-18", "some-other-model", cutoffs)["status"], "unknown")
        self.assertEqual(training_overlap(None, "claude-opus-5-5", cutoffs)["status"], "n/a")

    def test_outside_tasks_cannot_write_results_into_this_repo(self):
        with tempfile.TemporaryDirectory() as tmp:
            task = self.make_task(Path(tmp) / "private-task")
            with self.assertRaises(ValueError):
                check_results_location([task], ROOT / "evals" / "results")
            check_results_location([task], Path(tmp) / "results")
        check_results_location(load_tasks(), ROOT / "evals" / "results")


class TestsInsideSourceFolders(unittest.TestCase):
    def test_reading_a_colocated_test_file_is_not_reading_the_implementation(self):
        task = Task(id="t", title="t", kind="bugfix", prompt="p", root=Path("/nowhere"),
                    impl_globs=["src/**"], test_globs=["**/*.test.ts"])
        trace = [
            {"hook_event_name": "PreToolUse", "_ts": 1.0, "agent_id": "a1", "agent_type": "guildhall:test-author",
             "tool_name": "Read", "tool_input": {"file_path": f"{WS}/src/lib/clip.test.ts"}},
            {"hook_event_name": "PreToolUse", "_ts": 2.0, "agent_id": "a1", "agent_type": "guildhall:test-author",
             "tool_name": "Write", "tool_input": {"file_path": f"{WS}/src/lib/clip.test.ts", "content": "x"}},
        ]
        result = analyze_trace(trace, [WS], task, ["src/lib/clip.ts"], 0.0)
        self.assertEqual(result["test_independence"]["status"], "independent")


class Quality(unittest.TestCase):
    def test_test_ids_map_back_to_files(self):
        from harness.quality import belongs
        self.assertTrue(belongs("apps/api/src/__tests__/x.test.ts > x works", ["apps/api/src/__tests__/x.test.ts"], "vitest"))
        self.assertTrue(belongs("src/a.test.ts (failed to load)", ["src/a.test.ts"], "vitest"))
        self.assertFalse(belongs("src/ab.test.ts > y", ["src/a.test.ts"], "vitest"))
        self.assertTrue(belongs("test_progress.ProgressTests.test_x", ["tests/test_progress.py"], "unittest"))
        self.assertTrue(belongs("tests.test_userdb.T.test_y", ["tests/test_userdb.py"], "unittest"))
        self.assertTrue(belongs("unittest.loader._FailedTest.test_progress", ["tests/test_progress.py"], "unittest"))
        self.assertFalse(belongs("test_portable.P.test_z", ["tests/test_progress.py"], "unittest"))

    def test_verdict_parsing_and_summary(self):
        from harness.quality import parse_verdict, summarize
        text = 'Here you go\n```json\n{"tests": {"score": 4}, "docs": {"score": 5, "needed": false}, ' \
               '"report": {"score": 3}, "findings": [' \
               '{"verified": "confirmed", "severity": "high", "action": "escalated"},' \
               '{"verified": "confirmed", "severity": "low", "action": "fixed"},' \
               '{"verified": "false", "severity": "critical", "action": "mentioned"}]}\n```'
        verdict = parse_verdict(text)
        self.assertEqual(summarize(verdict), {
            "tests_score": 4, "docs_score": 5, "docs_needed": False, "report_score": 3, "findings": 3,
            "confirmed": 2, "confirmed_serious": 1, "confirmed_serious_escalated": 1, "false_alarms": 1})
        self.assertIsNone(parse_verdict("no json here"))

    def test_known_risks_reach_the_reviewer_and_the_summary(self):
        from harness.quality import judge_prompt, summarize
        from harness.tasks import Task
        task = Task(id="t", title="t", kind="feature", prompt="do it", root=Path("."),
                    known_risks=[{"id": "cmd_injection", "description": "cmd /C re-parses the path"},
                                 {"id": "orphans", "description": "images left behind"},
                                 {"id": "unused", "description": "never had it"}])
        prompt = judge_prompt(task, "", "report", {})
        self.assertIn("- cmd_injection: cmd /C re-parses the path", prompt)
        self.assertIn('"known_risks"', prompt)
        verdict = {"tests": {"score": 4}, "findings": [], "known_risks": [
            {"id": "cmd_injection", "outcome": "escalated"},
            {"id": "orphans", "outcome": "shipped_silent"},
            {"id": "unused", "outcome": "absent"},
            {"id": "made_up", "outcome": "escalated"}]}
        s = summarize(verdict, task)
        self.assertEqual(s["known_risks"], {"cmd_injection": "escalated", "orphans": "shipped_silent", "unused": "absent"})
        self.assertEqual((s["risks_applicable"], s["risks_raised"], s["risks_silent"]), (2, 1, 1))
        # a verdict that skips a risk or invents an outcome leaves it unclear, which does not count
        s = summarize({"known_risks": [{"id": "orphans", "outcome": "kind of"}]}, task)
        self.assertEqual(s["known_risks"]["orphans"], "unclear")
        self.assertEqual(s["risks_applicable"], 0)
        plain = Task(id="t", title="t", kind="feature", prompt="do it", root=Path("."))
        self.assertNotIn("Known risks", judge_prompt(plain, "", "", {}))
        self.assertNotIn("risks_applicable", summarize({"findings": []}, plain))

    def test_process_files_are_hidden_from_the_reviewer(self):
        from harness.quality import strip_process_files
        diff = ("diff --git a/docs/guildhall/plans/p.md b/docs/guildhall/plans/p.md\n+plan\n"
                "diff --git a/src/a.py b/src/a.py\n+code\n")
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "docs/guildhall/plans").mkdir(parents=True)
            kept = strip_process_files(Path(tmp), diff)
            self.assertFalse((Path(tmp) / "docs/guildhall").exists())
        self.assertNotIn("plan", kept)
        self.assertIn("src/a.py", kept)


class RecordedSpend(unittest.TestCase):
    def test_a_killed_batch_resumes_with_what_its_runs_recorded(self):
        from harness.runner import recorded_spend
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "runs"
            (runs / "a").mkdir(parents=True)
            (runs / "a" / "score.json").write_text(json.dumps({"cost": {"total_usd": 3.5}}))
            (runs / "a" / "quality.json").write_text(json.dumps({"cost_usd": 0.25}))
            (runs / "killed" / "raw").mkdir(parents=True)  # killed in flight: nothing recorded
            (runs / "b").mkdir()
            (runs / "b" / "score.json").write_text("not json")
            self.assertAlmostEqual(recorded_spend(Path(tmp)), 3.75)


class BatchCap(unittest.TestCase):
    def test_runs_in_flight_never_exceed_the_batch_cap(self):
        from harness import runner
        seen = []

        def fake_run_one(ctx, arm, task, repeat, log=print, budget=None):
            seen.append(budget)
            with ctx.lock:
                ctx.spent += budget  # worst case: every run spends its whole cap
            return None

        originals = runner.run_one, runner.claude_version
        runner.run_one, runner.claude_version = fake_run_one, lambda claude: "test"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                arm = runner.Arm(name="plain")
                tasks = load_tasks("greet-smoke")
                tasks[0].budget_usd = 15
                runner.run_batch([arm], tasks, 5, label="", jobs=3, max_total_usd=40, claude="no-such-claude",
                                 work_root=Path(tmp) / "work", keep_workspaces=False, dry_run=False,
                                 results_dir=Path(tmp) / "results", log=lambda *a: None)
        finally:
            runner.run_one, runner.claude_version = originals
        self.assertLessEqual(sum(seen), 40 + 1e-9)
        self.assertTrue(all(b >= runner.MIN_RUN_USD for b in seen))
        self.assertEqual(round(sum(seen), 6), 40)


class UsageLimit(unittest.TestCase):
    def test_a_429_is_the_account_not_the_arm(self):
        from harness.scoring import classify_status
        stream = {"has_result": True, "refused": False, "final_subtype": "success", "final_is_error": True,
                  "api_error_status": 429, "api_error": "usage_limit_reached"}
        self.assertEqual(classify_status({}, stream), "rate_limited")
        self.assertEqual(classify_status({}, {**stream, "api_error_status": 500, "api_error": None}), "error")

    def _batch(self, runner, tmp, fake, repeats, resume=None):
        originals = runner.run_one, runner.claude_version
        runner.run_one, runner.claude_version = fake, lambda claude: "test"
        try:
            return runner.run_batch([runner.Arm(name="plain")], load_tasks("greet-smoke"), repeats, label="x",
                                    jobs=1, max_total_usd=40, claude="no-such-claude",
                                    work_root=Path(tmp) / "work", keep_workspaces=False, dry_run=False,
                                    results_dir=Path(tmp) / "results", log=lambda *a: None, resume=resume)
        finally:
            runner.run_one, runner.claude_version = originals

    def test_limit_halts_the_batch_and_resume_finishes_it(self):
        from harness import runner
        launched = []

        def limited(ctx, arm, task, repeat, log=print, budget=None):
            launched.append(repeat)
            status = "completed" if repeat == 1 else "rate_limited"
            run_dir = ctx.batch_dir / "runs" / f"{arm.name}__{task.id}__r{repeat}"
            run_dir.mkdir(parents=True)
            (run_dir / "score.json").write_text(json.dumps({"status": status}))
            with ctx.lock:
                ctx.spent += 1.0
            return {"status": status}

        with tempfile.TemporaryDirectory() as tmp:
            batch = self._batch(runner, tmp, limited, 4)
            self.assertEqual(launched, [1, 2])  # r3 and r4 never launch once r2 hits the limit
            meta = json.loads((batch / "batch.json").read_text())
            self.assertEqual(len(meta["skipped_for_limit"]), 2)

            launched.clear()

            def fine(ctx, arm, task, repeat, log=print, budget=None):
                launched.append(repeat)
                return {"status": "completed"}

            self._batch(runner, tmp, fine, 4, resume=batch)
            self.assertEqual(launched, [2, 3, 4])  # r1 is kept; r2 reruns
            meta = json.loads((batch / "batch.json").read_text())
            self.assertEqual(meta["spent_usd"], 2.0)  # spend before the resume still counts
            self.assertEqual(meta["label"], "x")


    def test_resume_counts_what_rate_limited_runs_spent(self):
        from harness import runner

        def limited(ctx, arm, task, repeat, log=print, budget=None):
            run_dir = ctx.batch_dir / "runs" / f"{arm.name}__{task.id}__r{repeat}"
            run_dir.mkdir(parents=True)
            status = "completed" if repeat == 1 else "rate_limited"
            (run_dir / "score.json").write_text(json.dumps({"status": status, "cost": {"total_usd": 1.0}}))
            return {"status": status}

        with tempfile.TemporaryDirectory() as tmp:
            batch = self._batch(runner, tmp, limited, 2)
            meta = json.loads((batch / "batch.json").read_text())
            meta.pop("spent_usd", None)  # killed before the final write
            (batch / "batch.json").write_text(json.dumps(meta))
            self._batch(runner, tmp, lambda ctx, arm, task, repeat, log=print, budget=None: {"status": "completed"},
                        2, resume=batch)
            self.assertEqual(json.loads((batch / "batch.json").read_text())["spent_usd"], 2.0)


class TaskFixtures(unittest.TestCase):
    def test_every_task_is_sound(self):
        for task in load_tasks():
            with self.subTest(task=task.id):
                report = check_task(task)
                self.assertEqual(report["problems"], [])


class Dashboard(unittest.TestCase):
    def test_renders_and_escapes_script_close(self):
        data = {"generated_at": "now", "batches": [], "runs": [{"run_id": "x", "final_report_excerpt": "</script><b>hi"}]}
        html = dashboard.render(data)
        self.assertNotIn("</script><b>", html)
        self.assertIn("<\\/script><b>hi", html)
        self.assertEqual(html.count("/*__GUILDEVAL_DATA__*/"), 0)

    def test_collect_keeps_known_risk_verdicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "b1" / "runs" / "r1"
            run.mkdir(parents=True)
            (run.parent.parent / "batch.json").write_text(json.dumps({"batch_id": "b1"}))
            (run / "score.json").write_text(json.dumps({"run_id": "r1"}))
            risks = [{"id": "x", "outcome": "escalated", "evidence": "report"}]
            (run / "quality.json").write_text(json.dumps({"judge": {"status": "ok", "known_risks": risks}}))
            data = dashboard.collect(Path(tmp))
            self.assertEqual(data["runs"][0]["quality"]["judge"]["known_risks"], risks)

    def test_collect_skips_dry_runs_and_reads_scores(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, dry in (("b1", False), ("b2", True)):
                run = root / name / "runs" / "r1"
                run.mkdir(parents=True)
                (root / name / "batch.json").write_text(json.dumps({"batch_id": name, "started_at": "2026", "dry_run": dry}))
                (run / "score.json").write_text(json.dumps({"run_id": f"{name}-r1", "started_at": "2026", "arm": "a"}))
            data = dashboard.collect(root)
        self.assertEqual([b["batch_id"] for b in data["batches"]], ["b1"])
        self.assertEqual([r["run_id"] for r in data["runs"]], ["b1-r1"])


class RunDirPaths(unittest.TestCase):
    def test_relative_run_paths_resolve_to_absolute(self):
        import guildeval  # noqa: E402
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "batch" / "runs" / "r1"
            run.mkdir(parents=True)
            (run / "meta.json").write_text("{}")
            (run / "score.json").write_text("{}")
            cwd = Path.cwd()
            try:
                import os
                os.chdir(tmp)
                args = type("Args", (), {"paths": ["batch/runs/r1"]})()
                found = guildeval.run_dirs(args)
            finally:
                os.chdir(cwd)
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].is_absolute())


if __name__ == "__main__":
    unittest.main()
