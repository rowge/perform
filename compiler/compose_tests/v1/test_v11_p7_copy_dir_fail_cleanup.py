"""Failed directory copies remove their private staging tree."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class CopyDirFailCleanup(unittest.TestCase):
    def test_unwritable_copied_child(self):
        with tempfile.TemporaryDirectory(prefix="v11-p7-") as tmp:
            work = Path(tmp)
            source = work / "case.perform"
            source.write_text('move, copy, or delete\n  copy\n  "source_dir"\n  "destination_dir"\n')
            env = dict(os.environ, PERFORM_CACHE_DIR=str(work / "cache"),
                       TMPDIR=str(work))
            built = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(source)],
                                   cwd=work, env=env, capture_output=True, timeout=90)
            self.assertEqual(built.returncode, 0, built.stderr)
            tree = work / "source_dir"
            child = tree / "a"
            child.mkdir(parents=True)
            (child / "file").write_text("payload")
            child.chmod(0o500)
            os.mkfifo(tree / "z")
            result = subprocess.run([str(work / "case")], cwd=work, env=env,
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertFalse((work / "destination_dir").exists())
            self.assertEqual((child / "file").read_text(), "payload")
            self.assertEqual(list(work.glob(".perform-dir-*")), [])


if __name__ == "__main__":
    unittest.main()
