"""External pytest plugin; retain the project's Python and pytest entry point."""
from __future__ import annotations

import atexit
import json
import os
import sys
import time
import uuid
from pathlib import Path

import pytest


class SessionEvents:
    def __init__(self, config):
        self.identity = uuid.uuid4().hex
        self.run_id = os.environ["TESTGATE_TIMING_RUN"]
        self.path = Path(os.environ["TESTGATE_TIMING_DIR"]) / (self.identity + ".jsonl")
        self.finished = False
        self.counts = {"completed": 0, "passed": 0, "skipped": 0}
        self.emit("session_started", framework="pytest", pid=os.getpid(), metadata={
            "version": pytest.__version__, "runtime": sys.version.split()[0],
            "executable": sys.executable, "argv": list(sys.argv), "cwd": os.getcwd(),
            "arguments": list(config.invocation_params.args),
        })
        atexit.register(self.emit, "process_exiting")

    def emit(self, event, **fields):
        record = {
            "schema": 1, "run_id": self.run_id,
            "session_id": self.identity, "event": event, "time": time.monotonic(), **fields,
        }
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")


def events(config):
    if not hasattr(config, "_nexus_testgate_events"):
        config._nexus_testgate_events = SessionEvents(config)
    return config._nexus_testgate_events


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config):
    events(early_config)


def pytest_configure(config):
    state = events(config)
    if getattr(config.option, "numprocesses", None) not in (None, 0) or hasattr(config, "workerinput"):
        reason = "Testgate phase timing does not support pytest-xdist workers"
        state.emit("unsupported", reason=reason)
        raise pytest.UsageError(reason)


@pytest.hookimpl(tryfirst=True)
def pytest_runtestloop(session):
    options = session.config.option
    if not options.collectonly and not (session.testsfailed and not options.continue_on_collection_errors):
        events(session.config).emit("execution_started", counts={"selected": session.testscollected})


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    counts = events(item.config).counts
    if report.when == "teardown":
        counts["completed"] += 1
    if report.when == "call" and report.passed:
        counts["passed"] += 1
    if report.skipped:
        counts["skipped"] += 1


@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session, exitstatus):
    state = events(session.config)
    state.emit("tests_finished", counts={
        **state.counts, "selected": session.testscollected, "failed_reports": session.testsfailed,
    })


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_unconfigure(config):
    yield
    state = events(config)
    if not state.finished:
        state.finished = True
        state.emit("session_finished")
