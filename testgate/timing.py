"""Command budgets and independent framework sessions, without project files."""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import time
import uuid
from importlib.resources import files
from itertools import islice
from pathlib import Path, PurePosixPath

from .policy import DEFAULT_PHASE_SECONDS


MAX_SESSIONS = 128
MAX_SESSION_BYTES = 65536
MAX_EVENTS = 32


class PhaseTiming:
    def __init__(self, settings):
        self.settings = {
            "startup_seconds": DEFAULT_PHASE_SECONDS,
            "execution_seconds": DEFAULT_PHASE_SECONDS,
            "scope": "command", "mode": "enforce", **settings,
        }
        self.adapters = settings.get("adapters", [settings.get("adapter")])
        self.run_id = uuid.uuid4().hex
        self.temporary = None
        self.directory = None
        self.environment = {}
        self.sessions = {}
        self._offsets = {}
        self._pending = {}
        self.issues = []
        self.execution_started = None
        self.violation_session = None
        self.command_started = None

    def prepare(self, command, report_dir, *, docker=False):
        self.temporary = tempfile.TemporaryDirectory(prefix="testgate-timing-", dir=report_dir)
        self.directory = Path(self.temporary.name)
        target = PurePosixPath("/testgate-reports") / self.directory.name if docker else self.directory
        resources = files("testgate")
        self.environment = {
            "TESTGATE_TIMING_DIR": str(target), "TESTGATE_TIMING_RUN": self.run_id,
            "TESTGATE_TIMING_ADAPTERS": json.dumps(self.adapters),
        }
        if "pytest" in self.adapters:
            name = "_nexus_testgate_pytest_" + self.run_id
            (self.directory / (name + ".py")).write_bytes(resources.joinpath("pytest_adapter.py").read_bytes())
            plugins = os.environ.get("PYTEST_PLUGINS", "") if not docker else ""
            plugins = ",".join(name for name in plugins.split(",") if not re.fullmatch(r"_nexus_testgate_pytest_[0-9a-f]{32}", name))
            self.environment["PYTEST_PLUGINS"] = ",".join(filter(None, [plugins, name]))
            path = os.environ.get("PYTHONPATH", "") if not docker else ""
            self.environment["PYTHONPATH"] = (":" if docker else os.pathsep).join(filter(None, [str(target), path]))
        if any(adapter != "pytest" for adapter in self.adapters):
            for resource in resources.joinpath("frontend").iterdir():
                if resource.name.endswith((".cjs", ".mjs")):
                    (self.directory / resource.name).write_bytes(resource.read_bytes())
            options = os.environ.get("NODE_OPTIONS", "") if not docker else ""
            previous = os.environ.get("TESTGATE_TIMING_NODE_PRELOAD") if not docker else None
            if previous:
                options = options.replace("--require " + json.dumps(previous), "", 1).strip()
            preload = str(target / "preload.cjs")
            self.environment["NODE_OPTIONS"] = (options + " --require " + json.dumps(preload)).strip()
            self.environment["TESTGATE_TIMING_NODE_PRELOAD"] = preload
        # Preserve the existing convenience of locally installed framework CLIs.
        # Arbitrary orchestration commands are never parsed or expanded.
        scripts = {"vitest": "vitest/vitest.mjs", "jest": "jest/bin/jest.js", "playwright": "@playwright/test/cli.js"}
        if command[0] in self.adapters and command[0] in scripts:
            return ["node", "node_modules/" + scripts[command[0]], *command[1:]]
        return list(command)

    def observe(self, now):
        paths = list(islice(self.directory.glob("*.jsonl"), MAX_SESSIONS + 1))
        if len(paths) > MAX_SESSIONS:
            raise ValueError("timing session limit exceeded")
        for path in paths:
            offset = self._offsets.get(path, 0)
            size = path.stat().st_size
            if size < offset:
                raise ValueError("timing event stream was truncated")
            if size > MAX_SESSION_BYTES:
                raise ValueError("timing event bytes exceeded")
            with path.open("rb") as stream:
                stream.seek(offset)
                chunk = stream.read(MAX_SESSION_BYTES + 1)
            if offset + len(chunk) > MAX_SESSION_BYTES:
                raise ValueError("timing event bytes exceeded")
            self._offsets[path] = offset + len(chunk)
            pieces = (self._pending.get(path, b"") + chunk).split(b"\n")
            self._pending[path] = pieces.pop()
            for piece in pieces:
                try:
                    self._event(json.loads(piece), max(now, time.monotonic()), path.stem)
                except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as exc:
                    raise ValueError(f"invalid timing event: {exc}") from exc

    def _event(self, event, now, identity):
        if not isinstance(event, dict) or event.get("schema") != 1 or event.get("run_id") != self.run_id:
            raise ValueError("unknown schema or run")
        if event.get("session_id") != identity or len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
            raise ValueError("invalid session identity")
        at = event["time"]
        if isinstance(at, bool) or not isinstance(at, (int, float)) or not math.isfinite(at) or at > now + 0.05:
            raise ValueError("invalid monotonic timestamp")
        if self.command_started is not None and at < self.command_started:
            raise ValueError("event predates command (incompatible monotonic clock)")
        counts = event.get("counts", {})
        if not isinstance(counts, dict) or any(type(value) is not int or value < 0 for value in counts.values()):
            raise ValueError("invalid test counts")
        kind = event["event"]
        if kind == "session_started":
            if identity in self.sessions or event["framework"] not in self.adapters:
                raise ValueError("duplicate or unexpected session")
            metadata = event.get("metadata", {})
            if not isinstance(metadata, dict) or type(event.get("pid")) is not int or event["pid"] <= 0:
                raise ValueError("invalid session metadata")
            self.sessions[identity] = {
                "id": identity, "framework": event["framework"], "pid": event["pid"],
                "started": at, "execution_started": None, "tests_finished": None,
                "session_finished": None, "process_exiting": None, "metadata": metadata,
                "counts": {}, "events": [],
            }
        session = self.sessions[identity]
        if at < session["started"] or (session["events"] and at < session["events"][-1]["time"]):
            raise ValueError("out-of-order timestamp")
        if len(session["events"]) >= MAX_EVENTS:
            raise ValueError("timing event count exceeded")
        if kind != "session_started":
            if kind not in ("execution_started", "tests_finished", "session_finished", "process_exiting", "unsupported"):
                raise ValueError("unknown lifecycle event")
            if kind == "unsupported":
                self.issues.append(str(event.get("reason", "unsupported framework session")))
            else:
                if session[kind] is not None:
                    raise ValueError("duplicate lifecycle event")
                if kind == "execution_started" and (session["session_finished"] is not None or session["tests_finished"] is not None):
                    raise ValueError("execution after session finish")
                session[kind] = at
                if kind == "execution_started" and self.execution_started is None:
                    self.execution_started = at
        session["counts"].update(counts)
        session["events"].append({"event": kind, "time": at})

    def problems(self, *, final=False):
        failures = list(self.issues)
        if self.settings["scope"] == "command" and len(self.sessions) > 1:
            failures.append("command timing requires one framework session; use timing.scope=session for multiple sessions")
        if final:
            if any(self._pending.values()):
                failures.append("incomplete timing event")
            if self.settings["mode"] == "enforce":
                observed = {session["framework"] for session in self.sessions.values()}
                for adapter in self.adapters:
                    if adapter not in observed:
                        failures.append(f"{adapter} timing did not reach test execution (no session observed)")
                for session in self.sessions.values():
                    if session["execution_started"] is None:
                        failures.append(f"{session['framework']} timing did not reach test execution")
                    elif session["session_finished"] is None:
                        failures.append(f"{session['framework']} timing session did not finish")
        return failures

    def remaining(self, now, started):
        self.violation_session = None
        if self.settings["mode"] == "observe":
            return float("inf"), None
        if self.settings["scope"] == "command":
            boundary = self.execution_started if self.execution_started is not None else now
            remaining = self.settings["startup_seconds"] - (boundary - started)
            if self.execution_started is None or remaining <= 0:
                return remaining, "startup"
            return self.settings["execution_seconds"] - (now - boundary), "execution"
        candidates = []
        for session in self.sessions.values():
            boundary = session["execution_started"]
            end = session["session_finished"] or now
            candidates.append((self.settings["startup_seconds"] - ((boundary or end) - session["started"]), "startup", session["id"]))
            if boundary is not None:
                candidates.append((self.settings["execution_seconds"] - (end - boundary), "execution", session["id"]))
        if not candidates:
            return float("inf"), None
        remaining, phase, identity = min(candidates)
        if remaining <= 0:
            self.violation_session = identity
        return remaining, phase

    def metrics(self, started, finished, *, command_complete=False):
        command_scope = self.settings["scope"] == "command" and len(self.sessions) <= 1
        boundary = self.execution_started if self.execution_started is not None else finished
        sessions = []
        for session in sorted(self.sessions.values(), key=lambda item: (item["started"], item["id"])):
            execution = session["execution_started"]
            end = session["session_finished"] or finished
            tests_end = session["tests_finished"]
            sessions.append({
                "id": session["id"], "framework": session["framework"], "pid": session["pid"],
                "metadata": session["metadata"], "counts": session["counts"],
                "complete": session["session_finished"] is not None,
                "startup_seconds": round((execution or end) - session["started"], 6),
                "execution_seconds": round(end - execution, 6) if execution is not None else None,
                "shutdown_seconds": round(end - tests_end, 6) if tests_end is not None else None,
                "last_event": session["events"][-1]["event"],
                "events": [{"event": event["event"], "seconds": round(event["time"] - started, 6)} for event in session["events"]],
            })
        return {
            "adapter": self.adapters[0] if len(self.adapters) == 1 else None,
            "adapters": self.adapters, "scope": self.settings["scope"], "mode": self.settings["mode"],
            "startup_seconds": round(boundary - started, 6) if command_scope else None,
            "execution_seconds": round(finished - boundary, 6) if command_scope and self.execution_started is not None else None,
            "command_complete": command_complete, "sessions": sessions,
            "observation": "none" if not sessions else "complete" if all(s["complete"] for s in sessions) and set(self.adapters) == {s["framework"] for s in sessions} else "partial",
            "violation_session": self.violation_session,
        }

    def close(self):
        if self.temporary is not None:
            self.temporary.cleanup()
