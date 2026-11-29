from __future__ import annotations

import importlib.util
import json
import os
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from testgate.policy import PolicyError, load, validate
from testgate.runner import run
from testgate.timing import PhaseTiming


class SessionProtocolTests(unittest.TestCase):
    def test_policy_requires_explicit_multi_session_budget_scope(self):
        policy, _ = load()
        timing = {"adapters": ["pytest", "vitest"], "scope": "session", "mode": "observe"}
        validate({**policy, "timing": timing})
        for change in ({"scope": "command"}, {"scope": "unknown"}, {"mode": "unknown"},
                       {"adapter": "pytest"}, {"adapters": []}, {"adapters": ["pytest", "pytest"]}):
            with self.subTest(change=change), self.assertRaises(PolicyError):
                validate({**policy, "timing": {**timing, **change}})

    def populate(self, timing, identity, start, execution, finish):
        for kind, at in (("session_started", start), ("execution_started", execution), ("session_finished", finish)):
            timing._event({"schema": 1, "run_id": timing.run_id, "session_id": identity,
                           "event": kind, "time": at, "framework": "pytest", "pid": 1}, 200, identity)

    def test_parallel_sessions_keep_their_own_budgets_and_completed_clocks_stop(self):
        timing = PhaseTiming({"adapter": "pytest", "scope": "session", "startup_seconds": 2, "execution_seconds": 2})
        self.populate(timing, "a" * 32, 100, 101, 102)
        self.populate(timing, "b" * 32, 100, 101, 102)
        self.assertEqual(timing.remaining(150, 99)[0], 1)
        metrics = timing.metrics(99, 150)
        self.assertIsNone(metrics["execution_seconds"])
        self.assertEqual([session["execution_seconds"] for session in metrics["sessions"]], [1, 1])

    def test_late_completed_events_cannot_hide_a_session_budget_overrun(self):
        timing = PhaseTiming({"adapter": "pytest", "scope": "session", "execution_seconds": 1})
        self.populate(timing, "a" * 32, 100, 101, 103)
        self.assertEqual(timing.remaining(150, 99), (-1, "execution"))
        self.assertEqual(timing.violation_session, "a" * 32)

    def test_command_scope_does_not_silently_merge_two_sessions(self):
        timing = PhaseTiming({"adapter": "pytest"})
        self.populate(timing, "a" * 32, 100, 101, 102)
        self.populate(timing, "b" * 32, 103, 104, 105)
        self.assertIn("requires one framework session", timing.problems()[0])

    def test_partial_and_foreign_run_events_fail_validation(self):
        with tempfile.TemporaryDirectory() as directory:
            timing = PhaseTiming({"adapter": "pytest"})
            try:
                timing.prepare(["make", "test"], Path(directory))
                path = timing.directory / ("a" * 32 + ".jsonl")
                path.write_bytes(b'{"schema":1')
                timing.observe(100)
                self.assertIn("incomplete timing event", timing.problems(final=True))
                path.write_text('{"schema":1,"run_id":"foreign"}\n')
                timing._offsets.clear()
                timing._pending.clear()
                with self.assertRaisesRegex(ValueError, "unknown schema or run"):
                    timing.observe(100)
            finally:
                timing.close()

    def test_invalid_first_event_cannot_leave_an_unreportable_session(self):
        timing = PhaseTiming({"adapter": "pytest"})
        with self.assertRaisesRegex(ValueError, "invalid test counts"):
            timing._event({"schema": 1, "run_id": timing.run_id, "session_id": "a" * 32,
                           "event": "session_started", "time": 100, "framework": "pytest", "pid": 1,
                           "counts": {"selected": True}}, 101, "a" * 32)
        self.assertEqual(timing.metrics(99, 101)["sessions"], [])


@unittest.skipUnless(os.name == "posix" and importlib.util.find_spec("pytest"), "requires POSIX and pytest")
class PytestSessionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="testgate-sessions-")
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.project = self.directory / "project with spaces"
        self.project.mkdir()
        (self.project / "test_sample.py").write_text("def test_ok(): pass\n")
        self.pytest_command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

    def invoke(self, command, *, timing=None, total=4, environment=None):
        policy, digest = load()
        policy["limits"]["seconds"] = total
        policy["timing"] = timing or {"adapter": "pytest", "scope": "session", "execution_seconds": 1}
        with patch.dict(os.environ, {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", **(environment or {})}):
            return run(policy, digest, self.project, command, report_dir=self.directory / "reports")

    @unittest.skipUnless(shutil.which("make"), "requires make")
    def test_make_preserves_existing_plugin_path_and_reports_runtime_identity(self):
        (self.project / "existing.py").write_text("def pytest_configure(config):\n    config._existing_plugin_loaded = True\n")
        (self.project / "test_sample.py").write_text("def test_ok(pytestconfig):\n    assert pytestconfig._existing_plugin_loaded\n")
        (self.project / "Makefile").write_text("test:\n\t@" + shlex.join(self.pytest_command) + "\n")
        result, tail = self.invoke(["make", "test"], environment={"PYTEST_PLUGINS": "existing", "PYTHONPATH": str(self.project)})
        self.assertTrue(result["passed"], tail.decode())
        self.assertEqual(result["command"], ["make", "test"])
        session, = result["timing"]["sessions"]
        self.assertEqual(session["counts"]["completed"], 1)
        self.assertEqual(session["metadata"]["executable"], sys.executable)
        self.assertEqual(session["metadata"]["cwd"], str(self.project))

    def test_serial_parallel_and_inprocess_pytest_sessions(self):
        for mode in ("serial", "parallel", "inprocess"):
            with self.subTest(mode=mode):
                if mode == "inprocess":
                    source = "import pytest; " + "; ".join("assert pytest.main(['-q','-p','no:cacheprovider']) == 0" for _ in range(2))
                else:
                    launch = "subprocess.run(command, check=True)" if mode == "serial" else "subprocess.Popen(command)"
                    source = f"import subprocess; command={self.pytest_command!r}; jobs=[{launch} for _ in range(2)]; "
                    if mode == "parallel":
                        source += "assert all(job.wait() == 0 for job in jobs)"
                result, tail = self.invoke([sys.executable, "-c", source])
                self.assertTrue(result["passed"], tail.decode())
                self.assertEqual(len(result["timing"]["sessions"]), 2)
                self.assertEqual([s["counts"]["completed"] for s in result["timing"]["sessions"]], [1, 1])
                self.assertIsNone(result["timing"]["execution_seconds"])

    def test_observation_keeps_the_total_command_budget(self):
        timing = {"adapter": "pytest", "scope": "session", "mode": "observe", "startup_seconds": 0.001, "execution_seconds": 0.001}
        result, tail = self.invoke(self.pytest_command, timing=timing)
        self.assertTrue(result["passed"], tail.decode())
        result, _ = self.invoke([sys.executable, "-c", "import time; time.sleep(30)"], timing=timing, total=0.1)
        self.assertEqual(result["exit_code"], 124)
        self.assertEqual(result["violations"], ["time budget exceeded"])

    def test_completed_cases_do_not_stop_the_command_execution_budget(self):
        (self.project / "test_sample.py").write_text("import atexit, time\natexit.register(time.sleep, 30)\ndef test_ok(): pass\n")
        result, _ = self.invoke(self.pytest_command, timing={"adapter": "pytest", "execution_seconds": 0.2})
        self.assertEqual(result["exit_code"], 124)
        self.assertEqual(result["violations"], ["execution time budget exceeded"])
        session, = result["timing"]["sessions"]
        self.assertEqual(session["counts"]["completed"], 1)
        self.assertTrue(session["complete"])
        self.assertFalse(result["timing"]["command_complete"])

    def test_nested_testgate_owns_its_plugin_and_does_not_duplicate_sessions(self):
        policy, _ = load()
        policy["timing"] = {"adapter": "pytest", "execution_seconds": 1}
        policy_path = self.directory / "inner-policy.json"
        policy_path.write_text(json.dumps(policy))
        inner_result = self.directory / "inner-result.json"
        command = [sys.executable, "-m", "testgate", "--policy", str(policy_path),
                   "--json", str(inner_result), "--", *self.pytest_command]
        result, tail = self.invoke(command, timing={"adapter": "pytest", "mode": "observe"},
                                   environment={"PYTHONPATH": str(Path(__file__).resolve().parents[1])})
        self.assertTrue(result["passed"], tail.decode())
        inner = json.loads(inner_result.read_text())
        self.assertTrue(inner["passed"])
        self.assertEqual(len(inner["timing"]["sessions"]), 1)
        self.assertEqual(result["timing"]["sessions"], [])
