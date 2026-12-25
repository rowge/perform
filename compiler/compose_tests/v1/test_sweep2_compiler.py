"""PER-129 compiler and reader regressions."""
import importlib.util
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
COMPILER = ROOT / "compiler" / "compile.py"
READER = ROOT / "reader" / "read.py"
SCRATCH = ROOT.parent / "scratch"


def load_compiler():
    spec = importlib.util.spec_from_file_location("sweep2_compile", COMPILER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Sweep2Compiler(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=SCRATCH, prefix="sweep2-")
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)

    def build(self, source, name="job"):
        listing = self.work / (name + ".perform")
        listing.write_text(source)
        env = os.environ.copy()
        if not shutil.which("clang"):
            local_clang = ROOT.parents[1] / "bin" / "clang"
            if local_clang.is_file():
                env["PATH"] = str(local_clang.parent) + os.pathsep + env.get("PATH", "")
        result = subprocess.run([sys.executable, str(COMPILER), str(listing)],
                                cwd=self.work, capture_output=True, timeout=20, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.work / name

    def test_equal_stored_delimiter(self):
        split = ('name a value\n  equal\n  ","\n'
                 'split and join lines\n  "a,b"\n  ---\n  equal\n')
        binary = self.build(split, "split")
        result = subprocess.run([binary], capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout), (0, b"a\nb\n"))
        sort = ('name a value\n  equal\n  ","\n'
                'read a file\n  standard input\n'
                'sort lines\n  smallest first\n  equal\n  1\n')
        binary = self.build(sort, "sort")
        result = subprocess.run([binary], input=b"2,b\n1,a\n", capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout), (0, b"1,a\n2,b\n"), result.stderr)

    def test_stale_cleanup_preserves_replacement(self):
        compiler = load_compiler()
        binary = self.work / "old"
        binary.write_bytes(b"\x7fELFold")
        old = binary.stat()
        expected = (old.st_dev, old.st_ino, old.st_size, old.st_mtime_ns)
        real_lstat = os.lstat
        calls = [0]
        fired = [False]

        def swap_on_second_check(path, *args, **kwargs):
            result = real_lstat(path, *args, **kwargs)
            if Path(path) == binary:
                calls[0] += 1
                if calls[0] == 2:
                    binary.rename(self.work / "held")
                    binary.write_bytes(b"replacement")
                    fired[0] = True
            return result

        with mock.patch.object(compiler.os, "lstat", side_effect=swap_on_second_check):
            self.assertTrue(compiler._unlink_stale_locked(binary, expected))
        self.assertTrue(fired[0], "swap hook did not fire")
        self.assertEqual(binary.read_bytes(), b"replacement")
        # Control: the same cleanup removes an unchanged stale ELF.
        (self.work / "held").replace(binary)
        self.assertTrue(compiler._unlink_stale_locked(binary, expected))
        self.assertFalse(binary.exists())

    def test_linker_symlink_is_not_published_or_chmodded(self):
        compiler = load_compiler()
        listing = self.work / "job.perform"
        listing.write_text('hand back a result\n  "ok"\n')
        binary = self.work / "job"
        victim = self.work / "victim"
        victim.write_text("private")
        victim.chmod(0o600)
        fired = [False]

        def fake_link(command):
            output = Path(command[command.index("-o") + 1])
            output.unlink()
            output.symlink_to(victim)
            fired[0] = True
            return subprocess.CompletedProcess(command, 0, b"", b"")

        with mock.patch.object(compiler, "linux_triple", return_value="x86_64-pc-linux-gnu"), \
             mock.patch.object(compiler, "_companion_object", return_value=None), \
             mock.patch.object(compiler, "program_ir", return_value="; test"), \
             mock.patch.object(compiler, "run", side_effect=fake_link):
            result = compiler.write_binary(listing, binary, [], listing_bytes=listing.read_bytes(),
                                           ir_dir=self.work, use_dest_lock=False)
        self.assertTrue(fired[0], "linker substitution did not fire")
        self.assertNotEqual(result, 0)
        self.assertFalse(binary.is_symlink())
        self.assertEqual(stat.S_IMODE(victim.stat().st_mode), 0o600)
        # Control: a regular linker output can still be published.
        def regular_link(command):
            Path(command[command.index("-o") + 1]).write_bytes(b"\x7fELF")
            return subprocess.CompletedProcess(command, 0, b"", b"")
        with mock.patch.object(compiler, "linux_triple", return_value="x86_64-pc-linux-gnu"), \
             mock.patch.object(compiler, "_companion_object", return_value=None), \
             mock.patch.object(compiler, "program_ir", return_value="; test"), \
             mock.patch.object(compiler, "run", side_effect=regular_link):
            self.assertEqual(compiler.write_binary(listing, binary, [], listing_bytes=listing.read_bytes(),
                                                    ir_dir=self.work, use_dest_lock=False), 0)
        self.assertTrue(binary.is_file())

    def test_fifo_listing_rejected_without_blocking(self):
        fifo = self.work / "stuck.perform"
        os.mkfifo(fifo)
        for command in ([sys.executable, str(READER), str(fifo)],
                        [sys.executable, str(COMPILER), str(fifo)]):
            with self.subTest(command=command[1]):
                try:
                    result = subprocess.run(command, cwd=self.work, capture_output=True, timeout=2)
                except subprocess.TimeoutExpired:
                    self.fail("FIFO listing blocked")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b"regular file", result.stderr)
        # Control: a regular listing remains readable.
        regular = self.work / "normal.perform"
        regular.write_text('hand back a result\n  "ok"\n')
        result = subprocess.run([sys.executable, str(READER), str(regular)],
                                capture_output=True, timeout=2)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
