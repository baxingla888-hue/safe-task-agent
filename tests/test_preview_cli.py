"""End-to-end checks for what the user sees and what actually runs."""
import contextlib
import io
import json
import os
from pathlib import Path
import select
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

try:
    import pty
except ImportError:
    pty = None

from agent import Agent, OfflinePlanner

ROOT = Path(__file__).resolve().parents[1]
CLI = [sys.executable, str(ROOT / "agent.py")]


class PreviewTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name, "observed")
        self.log = Path(tmp.name, "review.jsonl")
        self.command = "printf reviewed > " + shlex.quote(str(self.marker))
        self.task = "run: " + self.command
        self.env = dict(os.environ)
        self.env.pop("LLM_API_KEY", None)

    def cli(self, *args, stdin=""):
        return subprocess.run(CLI + list(args), input=stdin, text=True,
                              capture_output=True, cwd=ROOT, env=self.env, timeout=8)

    def test_default_and_legacy_dry_run_do_not_execute(self):
        for mode in ([], ["--dry-run"]):
            with self.subTest(mode=mode):
                out = self.cli("--task", self.task, *mode, "--log-file", str(self.log))
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertEqual(json.loads(out.stderr)["result"], "dry-run")
                self.assertFalse(self.marker.exists())
        self.assertEqual(len(self.log.read_text().splitlines()), 2)

    def test_offline_planner_overrides_remote_configuration(self):
        # An unusable non-HTTP endpoint makes accidental remote planning fail
        # deterministically without contacting any network service.
        self.env.update(LLM_API_KEY="test-only", LLM_BASE_URL="invalid://unused")
        out = self.cli("--offline-planner", "--task", self.task)
        self.assertEqual(out.returncode, 0, out.stderr)
        step = json.loads(out.stderr)
        self.assertEqual((step["command"], step["result"]), (self.command, "dry-run"))
        self.assertFalse(self.marker.exists())

    def test_offline_planner_does_not_bypass_execution_approval(self):
        self.env.update(LLM_API_KEY="test-only", LLM_BASE_URL="invalid://unused")
        out = self.cli("--offline-planner", "--execute", "--task", self.task,
                       stdin="EXECUTE\n")
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertFalse(self.marker.exists())

    def test_piped_confirmation_does_not_authorize_execution(self):
        out = self.cli("--task", self.task, "--execute", stdin="EXECUTE\n")
        self.assertEqual(out.returncode, 2, out.stderr)
        self.assertFalse(self.marker.exists())

    def test_mode_flags_cannot_be_combined(self):
        out = self.cli("--task", self.task, "--execute", "--dry-run")
        self.assertEqual(out.returncode, 2)
        self.assertFalse(self.marker.exists())

    def test_failed_step_stops_remaining_approved_steps(self):
        planner = Mock()
        planner.plan.return_value = ["exit 3", self.command]
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(Agent(planner).run("two steps", dry_run=False,
                                                approve=lambda _: True), 3)
        self.assertFalse(self.marker.exists())

    def test_api_rejects_missing_approval(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(Agent(OfflinePlanner()).run(self.task, dry_run=False), 2)
        self.assertFalse(self.marker.exists())

    def test_plan_validated_before_approval_or_any_effect(self):
        # The second line contains a blocked token, but only prints text.
        planner = Mock()
        planner.plan.return_value = [self.command, "printf reboot"]
        approve = Mock(return_value=True)
        with self.assertRaises(ValueError):
            Agent(planner).run("two steps", dry_run=False, approve=approve)
        approve.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_executes_only_the_reviewed_snapshot(self):
        mutable = [self.command]
        planner = Mock()
        planner.plan.return_value = mutable

        def approve(plan):
            self.assertEqual(plan, (self.command,))
            mutable[:] = ["printf changed"]
            return True

        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(Agent(planner).run("test", dry_run=False, approve=approve), 0)
        planner.plan.assert_called_once_with("test")
        self.assertEqual(self.marker.read_text(), "reviewed")

    def test_empty_plan_is_refused(self):
        planner = Mock()
        planner.plan.return_value = []
        with self.assertRaises(ValueError):
            Agent(planner).run("empty")

    @unittest.skipUnless(pty, "requires a POSIX pseudo-terminal")
    def test_interactive_accept_and_decline(self):
        for answer, code in (("no", 2), ("EXECUTE", 0)):
            with self.subTest(answer=answer):
                master, slave = pty.openpty()
                try:
                    proc = subprocess.Popen(CLI + ["--execute", "--task", self.task],
                                            stdin=slave, stdout=slave, stderr=slave,
                                            cwd=ROOT, env=self.env)
                    try:
                        shown = b""
                        limit = time.monotonic() + 5
                        while b" EXECUTE" not in shown and time.monotonic() < limit:
                            if select.select([master], [], [], .1)[0]:
                                shown += os.read(master, 4096)
                        self.assertIn(b" EXECUTE", shown)
                        self.assertIn(json.dumps(self.command).encode(), shown)
                        self.assertFalse(self.marker.exists(), "ran before confirmation")
                        os.write(master, (answer + "\n").encode())
                        self.assertEqual(proc.wait(timeout=5), code)
                        if code:
                            self.assertFalse(self.marker.exists())
                        else:
                            self.assertEqual(self.marker.read_text(), "reviewed")
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()
                finally:
                    os.close(slave)
                    os.close(master)

    @unittest.skipUnless(shutil.which("make"), "requires GNU make")
    def test_make_passes_task_as_data_to_preview(self):
        # Shell formatting should be preserved as data through the Make entry point.
        cmd = "printf '%s' 'two words' > " + shlex.quote(str(self.marker))
        p = subprocess.run(["make", "-s", "run", "PYTHON=" + sys.executable,
                            "TASK=run: " + cmd], cwd=ROOT, text=True,
                           capture_output=True, env=self.env, timeout=8)
        self.assertEqual(p.returncode, 0, p.stderr)
        step = json.loads(p.stderr)
        self.assertEqual((step["command"], step["result"]), (cmd, "dry-run"))
        self.assertFalse(self.marker.exists())
