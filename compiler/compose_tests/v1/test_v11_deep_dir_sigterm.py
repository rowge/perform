"""Signals remove deep directory-copy staging trees without touching symlink targets."""
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[3]


class DeepDirectorySignal(unittest.TestCase):
    def setUp(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required")
        temp = tempfile.TemporaryDirectory(prefix="v11-deep-dir-")
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        source = self.work / "repro.perform"
        source.write_text('move, copy, or delete\n  copy\n  "deep_source"\n  "deep_dest"\n')
        result = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                                cwd=self.work, capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.binary = self.work / "repro"
        self.outside = self.work / "outside"
        self.outside.write_text("untouched")

    def make_tree(self, depth):
        tree = self.work / "deep_source"
        tree.mkdir()
        bottom = tree
        for _ in range(depth):
            bottom = bottom / "d"
            bottom.mkdir()
        (tree / "outside_link").symlink_to(self.outside)
        for i in range(2500):
            (bottom / f"f{i:04d}").write_bytes(b"x" * 1024)
        return bottom

    def staged_depth(self, stage):
        fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY)
        depth = 0
        try:
            while True:
                names = os.listdir(fd)
                name = next((n for n in names if n == "d" or n.startswith(".perform-dir-")), None)
                if name is None:
                    return depth
                try:
                    child = os.open(name, os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
                except FileNotFoundError:
                    return depth
                os.close(fd)
                fd = child
                depth += 1
        finally:
            os.close(fd)

    def test_interrupted_deep_copies_and_completion(self):
        for depth, sig in ((2, signal.SIGTERM), (70, signal.SIGTERM),
                           (200, signal.SIGINT)):
            with self.subTest(depth=depth, signal=sig):
                bottom = self.make_tree(depth)
                proc = subprocess.Popen([str(self.binary)], cwd=self.work,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    deadline = time.monotonic() + 8
                    staged = None
                    while time.monotonic() < deadline and proc.poll() is None:
                        stages = list(self.work.glob(".perform-dir-*"))
                        if stages and self.staged_depth(stages[0]) >= min(depth, 66):
                                staged = stages[0]
                                break
                        time.sleep(0.001)
                    self.assertIsNotNone(staged, "copy completed before staging reached bottom")
                    proc.send_signal(sig)
                    self.assertIn(proc.wait(timeout=15), (-sig, 128 + sig))
                    self.assertEqual(list(self.work.glob(".perform-dir-*")), [])
                    self.assertFalse((self.work / "deep_dest").exists())
                    self.assertEqual(self.outside.read_text(), "untouched")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    shutil.rmtree(self.work / "deep_source", ignore_errors=True)
                    for stage in self.work.glob(".perform-dir-*"):
                        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(self.work / "deep_source", ignore_errors=True)
        bottom = self.make_tree(70)
        result = subprocess.run([str(self.binary)], cwd=self.work,
                                capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.work / "deep_dest" / bottom.relative_to(self.work / "deep_source") / "f2499").exists())
        self.assertEqual(list(self.work.glob(".perform-dir-*")), [])
        self.assertEqual(self.outside.read_text(), "untouched")


if __name__ == "__main__":
    unittest.main()
