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
from harness.scoring import analyze_trace, parse_stream, score_run  # noqa: E402
from harness.tasks import check_task, glob_to_regex, load_tasks, matches_any, parse_unittest, prepare_workspace  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
