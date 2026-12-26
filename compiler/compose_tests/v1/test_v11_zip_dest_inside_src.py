"""A repeated zip must leave the previous archive out of its input."""
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class ZipDestinationInsideSource(unittest.TestCase):
    def test_repeated_and_outside_destinations(self):
        if not shutil.which("clang") or not shutil.which("tar"):
            self.skipTest("clang and tar required")
        with tempfile.TemporaryDirectory(prefix="v11-zip-dest-") as directory:
            work = Path(directory)
            source = work / "input"
            source.mkdir()
            (source / "real.txt").write_text("real contents")
            (source / "sub[1]").mkdir()
            (source / "sub[1]" / "more.txt").write_text("more contents")
            for label, archive, expected in (
                ("inside", source / "backup.tgz", {".", "./real.txt", "./sub[1]", "./sub[1]/more.txt"}),
                ("nested", source / "sub[1]" / "backup.tgz",
                 {".", "./real.txt", "./sub[1]", "./sub[1]/more.txt", "./backup.tgz"}),
                ("outside", work / "outside.tgz",
                 {".", "./real.txt", "./sub[1]", "./sub[1]/more.txt",
                  "./backup.tgz", "./sub[1]/backup.tgz"}),
            ):
                with self.subTest(label=label):
                    program = work / (label + ".perform")
                    program.write_text(f'zip and unzip\n  zip\n  "{source}"\n  "{archive}"\n')
                    built = subprocess.run([sys.executable, str(ROOT / "compiler" / "compile.py"),
                                            str(program)], cwd=work, capture_output=True, timeout=60)
                    self.assertEqual(built.returncode, 0, built.stderr)
                    for run in range(2):
                        result = subprocess.run([str(program.with_suffix(""))], cwd=work,
                                                capture_output=True, timeout=20)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        with tarfile.open(archive, "r:gz") as packed:
                            names = set(packed.getnames())
                            self.assertEqual(names, expected)
                            self.assertEqual(packed.extractfile("./real.txt").read(), b"real contents")
                            self.assertEqual(packed.extractfile("./sub[1]/more.txt").read(), b"more contents")


if __name__ == "__main__":
    unittest.main()
