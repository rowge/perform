"""Zip must not include its own publication temp inside the source tree."""
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class ZipSelf(unittest.TestCase):
    def test_archive_locations(self):
        if not shutil.which("gcc") or not shutil.which("tar"):
            self.skipTest("gcc and tar required")
        with tempfile.TemporaryDirectory(prefix="v11-zip-self-") as directory:
            work = Path(directory)
            for name, folder, archive, expected in (
                ("inside", "inside/in", "inside/in/backup.tgz", {".", "./a", "./.perform-zip-kept"}),
                ("nested", "nested/in", "nested/in/sub[1]/backup.tgz",
                 {".", "./a", "./.perform-zip-kept", "./sub[1]"}),
                ("outside", "outside/in", "outside/backup.tgz", {".", "./a", "./.perform-zip-kept"}),
            ):
                with self.subTest(name=name):
                    source_dir = work / folder
                    source_dir.mkdir(parents=True)
                    (source_dir / "a").write_text("hello")
                    (source_dir / ".perform-zip-kept").write_text("keep")
                    if name == "nested":
                        (source_dir / "sub[1]").mkdir()
                    program = work / ("zip_" + name + ".perform")
                    program.write_text(f'zip and unzip\n  zip\n  "./{folder}/"\n  "./{archive}"\n')
                    built = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(program)],
                                           cwd=work, capture_output=True, timeout=40)
                    self.assertEqual(built.returncode, 0, built.stderr)
                    result = subprocess.run([str(work / ("zip_" + name))], cwd=work, capture_output=True, timeout=10)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    with tarfile.open(work / archive, "r:gz") as packed:
                        self.assertEqual(set(packed.getnames()), expected)
                        self.assertEqual(packed.extractfile("./a").read(), b"hello")
                        self.assertEqual(packed.extractfile("./.perform-zip-kept").read(), b"keep")
                    self.assertEqual([p.name for p in (work / archive).parent.glob(".perform-zip-*")
                                      if p.name != ".perform-zip-kept"], [])


if __name__ == "__main__":
    unittest.main()
