from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path
from urllib.error import URLError

from . import __version__
from .policy import PolicyError, load
from .runner import run
from .locations import outside_project


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["codex"]:
        from .codex import main as codex_main
        return codex_main(argv[1:])
    parser = argparse.ArgumentParser(description="Enforce shared test budgets across projects.", epilog="Manage the user-level skill with: testgate codex install|update|uninstall|status")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--policy", default=os.environ.get("TESTGATE_POLICY"), help="local JSON file or HTTPS URL; default: built-in policy")
    parser.add_argument("--policy-sha256", default=os.environ.get("TESTGATE_POLICY_SHA256"))
    parser.add_argument("--cwd", type=Path, default=Path.cwd())
    parser.add_argument("--json", type=Path, help="write a machine-readable result outside the project")
    parser.add_argument("--report-dir", type=Path, help="retain reports outside the project; default: external temporary directory")
    parser.add_argument("--show-policy", action="store_true")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    def terminate(signum, frame):
        raise KeyboardInterrupt
    previous_term = signal.signal(signal.SIGTERM, terminate)
    try:
        policy, digest = load(args.policy, args.policy_sha256)
        if args.show_policy:
            print(json.dumps({"sha256": digest, "policy": policy}, ensure_ascii=False, indent=2))
            return 0
        if command and not policy.get("allow_command_override", False):
            raise PolicyError("this policy does not permit command overrides")
        if not args.cwd.is_dir():
            raise ValueError("--cwd must be an existing project directory")
        if args.json:
            args.json = outside_project(args.json, args.cwd)
        result, tail = run(policy, digest, args.cwd.resolve(), command or policy["command"], report_dir=args.report_dir)
        timing = result.get("timing")
        phase_summary = ""
        if timing is not None:
            if timing["startup_seconds"] is not None:
                execution = timing["execution_seconds"]
                execution_summary = f"{execution:.3f}s" if execution is not None else "not started"
                phase_summary = f"startup={timing['startup_seconds']:.3f}s; execution={execution_summary}; "
            phase_summary += f"{len(timing['sessions'])} sessions; {timing['scope']}/{timing['mode']}; "
        print(
            f"{'PASS' if result['passed'] else 'FAIL'}: {result['seconds']:.3f}s; "
            f"{phase_summary}"
            f"{result['output_bytes']} output bytes; {result['output_lines']} lines; "
            f"policy={result['policy']} sha256={digest[:12]}"
        )
        for violation in result["violations"]:
            print(violation)
        if not result["passed"] and timing and timing["sessions"]:
            session = next((item for item in timing["sessions"] if item["id"] == timing["violation_session"]), timing["sessions"][-1])
            print(f"session={session['id'][:8]} framework={session['framework']} "
                  f"last_event={session['last_event']} counts={session['counts']}")
        if not result["passed"] and tail:
            print("--- output tail (at most 4096 bytes; full log is not retained) ---")
            print(tail.decode("utf-8", errors="replace"), end="")
            if not tail.endswith(b"\n"):
                print()
        if args.json:
            args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return result["exit_code"]
    except (OSError, ValueError, RuntimeError, URLError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("ERROR: interrupted", file=sys.stderr)
        return 130
    finally:
        signal.signal(signal.SIGTERM, previous_term)


if __name__ == "__main__":
    raise SystemExit(main())
