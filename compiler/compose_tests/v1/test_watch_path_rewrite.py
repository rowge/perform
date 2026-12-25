"""Live watch regressions for baseline and already reported files."""
import os
import select
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class TestWatchPathRewrite(unittest.TestCase):
    def run_case(self, change):
        with tempfile.TemporaryDirectory(prefix="perform-watch-rewrite-") as td:
            base = Path(td)
            watched = base / "watched"
            watched.mkdir()
            target = watched / "item"
            if change != "reported":
                target.write_bytes(b"old")
            source = base / "watch.perform"
            source.write_text(
                f'watch a path\n  1\n  "{watched}"\n'
                '  hand back a result\n    "changed"\n'
            )
            built = subprocess.run(
                [sys.executable, str(ROOT / "compiler/compile.py"), str(source)],
                cwd=base, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(built.returncode, 0, built.stderr)
            proc = subprocess.Popen([str(base / "watch")], cwd=base,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(1.2)  # The first look has recorded the starting snapshot.
                self.assertIsNone(proc.poll(), proc.stderr.read() if proc.poll() is not None else "")
                self.assertEqual(self.read_event(proc, 0.2), b"")
                if change == "baseline_rewrite":
                    target.write_bytes(b"longer contents")
                elif change == "baseline_recreate":
                    target.unlink()
                    time.sleep(1.2)  # Give the watch a look at the disappearance.
                    target.write_bytes(b"new contents")
                else:
                    target.write_bytes(b"first")
                    self.assertEqual(self.read_event(proc, 4.5), b"changed\n")
                    target.write_bytes(b"second longer")
                self.assertEqual(self.read_event(proc, 4.5), b"changed\n")
                self.assertEqual(self.read_event(proc, 1.2), b"")
            finally:
                proc.terminate()
                try:
                    proc.communicate(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate(timeout=3)

    @staticmethod
    def read_event(proc, timeout):
        ready, _, _ = select.select([proc.stdout], [], [], timeout)
        return os.read(proc.stdout.fileno(), 4096) if ready else b""

    def test_baseline_rewrite(self):
        self.run_case("baseline_rewrite")

    def test_baseline_recreated(self):
        self.run_case("baseline_recreate")

    def test_reported_rewrite(self):
        self.run_case("reported")


if __name__ == "__main__":
    unittest.main()
