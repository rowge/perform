#!/usr/bin/env python3
"""Security regressions for zip and unzip."""
import io
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


class Zeros:
    def read(self, size):
        return b"\0" * size


class ZipSecurityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="perform-zip-security-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)

    def build(self, mode, folder, archive, name="program"):
        source = self.base / (name + ".perform")
        source.write_text(f'zip and unzip\n  {mode}\n  "{folder}"\n  "{archive}"\n')
        result = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(source)],
                                cwd=self.base, capture_output=True, text=True,
                                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.base / name

    def run_program(self, exe, env=None, timeout=20):
        proc = subprocess.Popen([str(exe)], cwd=self.base, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, env=env,
                                start_new_session=True)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            # Perform starts tar in a separate process group. Reap the exact
            # FIFO test's tar children as well when proving the old hang.
            rows = subprocess.check_output(["ps", "-eo", "pid=,args="], text=True)
            for row in rows.splitlines():
                fields = row.strip().split(None, 1)
                if len(fields) == 2 and fields[1].startswith("tar --force-local -tzf ") \
                        and str(self.base / "archive.fifo") in fields[1]:
                    os.kill(int(fields[0]), signal.SIGKILL)
            proc.communicate()
            raise
        return subprocess.CompletedProcess([str(exe)], proc.returncode, stdout, stderr)

    def test_pack_tar_cannot_swap_shared_temp_for_symlink(self):
        shared = self.base / "shared"
        shared.mkdir(mode=0o777)
        os.chmod(shared, 0o777)
        folder = self.base / "input"
        folder.mkdir()
        (folder / "file").write_text("contents")
        victim = self.base / "victim"
        victim.write_text("safe")
        tools = self.base / "tools"
        tools.mkdir()
        tar = tools / "tar"
        tar.write_text("#!/bin/sh\nfor f in .perform-zip-*; do\n"
                       "  if [ -f \"$f\" ]; then rm \"$f\"; ln -s \"$ZIP_VICTIM\" \"$f\"; fi\n"
                       "done\nexec /usr/bin/tar \"$@\"\n")
        tar.chmod(0o755)
        exe = self.build("zip", folder, shared / "out.tgz")
        result = self.run_program(exe, {**os.environ, "PATH": str(tools) + ":/usr/bin:/bin",
                                        "ZIP_VICTIM": str(victim)})
        self.assertEqual(victim.read_bytes(), b"safe")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((shared / "out.tgz").is_file())

    def test_fifo_archive_rejected_without_waiting(self):
        fifo = self.base / "archive.fifo"
        os.mkfifo(fifo)
        exe = self.build("unzip", self.base / "dest", fifo)
        result = self.run_program(exe, timeout=3)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("could not unpack", result.stderr)

    def test_escaping_links_rejected_but_in_tree_link_allowed(self):
        for target, accepted in (("/tmp/outside", False), ("../../../outside", False),
                                 ("../../file", True)):
            with self.subTest(target=target):
                archive = self.base / ("link" + str(abs(hash(target))) + ".tgz")
                with tarfile.open(archive, "w:gz") as tf:
                    for directory in ("root", "root/sub"):
                        info = tarfile.TarInfo(directory)
                        info.type = tarfile.DIRTYPE
                        info.mode = 0o755
                        tf.addfile(info)
                    info = tarfile.TarInfo("root/file")
                    info.size = 1
                    tf.addfile(info, io.BytesIO(b"x"))
                    info = tarfile.TarInfo("root/sub/link")
                    info.type = tarfile.SYMTYPE
                    info.linkname = target
                    tf.addfile(info)
                dest = self.base / ("dest" + str(abs(hash(target))))
                exe = self.build("unzip", dest, archive, "unzip" + str(abs(hash(target))))
                result = self.run_program(exe)
                self.assertEqual(result.returncode == 0, accepted, result.stderr)
                if accepted:
                    self.assertEqual(os.readlink(dest / "root/sub/link"), target)
                else:
                    self.assertFalse((dest / "root/sub/link").is_symlink())

    def test_expanded_size_cap_before_extracting(self):
        archive = self.base / "bomb.tgz"
        with tarfile.open(archive, "w:gz") as tf:
            info = tarfile.TarInfo("large")
            info.size = 257 * 1024 * 1024
            tf.addfile(info, Zeros())
        dest = self.base / "dest"
        exe = self.build("unzip", dest, archive)
        result = self.run_program(exe)
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((dest / "large").exists())


if __name__ == "__main__":
    unittest.main()
