"""Fatal signals stop the privilege helper and its descendants."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


class RaiseSignal(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "case.perform"
        source.write_text('raise privileges\n  "/bin/sleep"\n  "30"\n')
        built = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                               cwd=self.work, capture_output=True, text=True, timeout=30)
        self.assertEqual(built.returncode, 0, built.stderr)
        self.exe = source.with_suffix("")
        stub = self.work / "pkexec"
        stub.write_text('#!/bin/sh\n'
                        'printf "%s\\n" "$$" > "$RAISE_PIDFILE"\n'
                        'if [ -n "$RAISE_EXIT" ]; then exit "$RAISE_EXIT"; fi\n'
                        'exec /bin/sleep 30\n')
        stub.chmod(0o755)
        self.pidfile = self.work / "pid"
        self.env = {**os.environ, "PATH": str(self.work) + os.pathsep + os.environ["PATH"],
                    "RAISE_PIDFILE": str(self.pidfile)}

    def test_fatal_signals_stop_helper(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGQUIT):
            with self.subTest(signal=sig.name):
                self.pidfile.unlink(missing_ok=True)
                proc = subprocess.Popen([str(self.exe)], cwd=self.work, env=self.env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                child = None
                try:
                    for _ in range(200):
                        if self.pidfile.exists():
                            child = int(self.pidfile.read_text())
                            break
                        time.sleep(.01)
                    self.assertIsNotNone(child, "helper did not start")
                    os.kill(proc.pid, sig)
                    self.assertEqual(proc.wait(timeout=5), -sig)
                    with self.assertRaises(ProcessLookupError):
                        os.kill(child, 0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    if child is not None:
                        try:
                            os.kill(child, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    proc.stdout.close()
                    proc.stderr.close()

    def test_normal_and_cancel_exit(self):
        for code in (0, 126, 127):
            with self.subTest(code=code):
                run = subprocess.run([str(self.exe)], cwd=self.work,
                                     env={**self.env, "RAISE_EXIT": str(code)},
                                     capture_output=True, timeout=5)
                self.assertEqual(run.returncode, 0 if code == 0 else 1)
                if code == 126:
                    self.assertIn(b"was cancelled", run.stderr + run.stdout)
                if code == 127:
                    self.assertIn(b"had nobody to answer", run.stderr + run.stdout)


if __name__ == "__main__":
    unittest.main()
