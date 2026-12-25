#!/usr/bin/env python3
"""Regression tests for recursive zip_stage_entries realloc use-after-free."""
import io
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def _make_tgz(path: Path, entries: list[tuple[str, bytes | None, int, str | None]]) -> None:
    with tarfile.open(path, "w:gz") as tf:
        for name, data, mode, link in entries:
            info = tarfile.TarInfo(name)
            info.mode = mode
            if link is not None:
                info.type = tarfile.SYMTYPE
                info.linkname = link
                tf.addfile(info)
            elif data is None:
                info.type = tarfile.DIRTYPE
                tf.addfile(info)
            else:
                info.size = len(data)
                tf.addfile(info, io.BytesIO(data))


class UnzipStagingUafTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="perform-test-uz-uaf-")
        self.base = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _build_unzip(self, name: str, dest: Path, tgz: Path) -> Path:
        src = self.base / f"{name}.perform"
        src.write_text(
            f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n',
            encoding="utf-8",
        )
        r = subprocess.run(
            [sys.executable, str(ROOT / "perform"), "build", str(src)],
            cwd=self.base,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        )
        self.assertEqual(r.returncode, 0, f"build failed:\n{r.stdout}\n{r.stderr}")
        exe = self.base / name
        self.assertTrue(exe.is_file(), f"missing built binary {exe}")
        return exe

    def _run_perturb(self, exe: Path, perturb: int = 17) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["GLIBC_TUNABLES"] = f"glibc.malloc.perturb={perturb}"
        return subprocess.run([str(exe)], cwd=self.base, capture_output=True, text=True, env=env)

    def test_recursive_unzip_40_plus_nested_files(self) -> None:
        entries: list[tuple[str, bytes | None, int, str | None]] = [
            ("tree", None, 0o755, None),
            ("tree/top.txt", b"top\n", 0o644, None),
            ("tree/sub", None, 0o755, None),
            ("tree/sub/nested", None, 0o755, None),
        ]
        expected: dict[str, bytes] = {"tree/top.txt": b"top\n"}
        for i in range(1, 41):
            rel = f"tree/sub/f{i}.txt"
            data = f"file {i}\n".encode()
            entries.append((rel, data, 0o644, None))
            expected[rel] = data
        for i in range(1, 25):
            rel = f"tree/sub/nested/n{i}.txt"
            data = f"nested {i}\n".encode()
            entries.append((rel, data, 0o644, None))
            expected[rel] = data
        tgz = self.base / "tree.tgz"
        _make_tgz(tgz, entries)
        dest = self.base / "out_nested"
        exe = self._build_unzip("unz_nested", dest, tgz)

        r = self._run_perturb(exe)
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        self.assertEqual(r.stderr, "")
        actual_files = {
            p.relative_to(dest).as_posix(): p.read_bytes()
            for p in dest.rglob("*")
            if p.is_file()
        }
        self.assertEqual(actual_files, expected)

    def test_recursive_unzip_realloc_boundary_15_and_16(self) -> None:
        for count in (15, 16):
            with self.subTest(count=count):
                entries: list[tuple[str, bytes | None, int, str | None]] = [
                    (f"t{count}", None, 0o755, None),
                    (f"t{count}/sub", None, 0o755, None),
                ]
                expected: dict[str, bytes] = {}
                for i in range(1, count + 1):
                    rel = f"t{count}/sub/f{i}.txt"
                    data = f"f{i}\n".encode()
                    entries.append((rel, data, 0o644, None))
                    expected[rel] = data
                tgz = self.base / f"t{count}.tgz"
                _make_tgz(tgz, entries)
                dest = self.base / f"out_{count}"
                exe = self._build_unzip(f"unz_{count}", dest, tgz)

                r = self._run_perturb(exe)
                self.assertEqual(r.returncode, 0, f"count={count} stderr={r.stderr!r}")
                actual_files = {
                    p.relative_to(dest).as_posix(): p.read_bytes()
                    for p in dest.rglob("*")
                    if p.is_file()
                }
                self.assertEqual(actual_files, expected)

    def test_recursive_unzip_multi_dir_with_symlinks(self) -> None:
        entries: list[tuple[str, bytes | None, int, str | None]] = [
            ("root", None, 0o755, None),
            ("root/a", None, 0o755, None),
            ("root/b", None, 0o755, None),
        ]
        expected: dict[str, bytes] = {}
        for d in ("a", "b"):
            for i in range(1, 14):
                rel = f"root/{d}/item{i}.txt"
                data = f"{d}-{i}\n".encode()
                entries.append((rel, data, 0o644, None))
                expected[rel] = data
        entries.append(("root/b/link.txt", None, 0o777, "item1.txt"))
        tgz = self.base / "sym.tgz"
        _make_tgz(tgz, entries)
        dest = self.base / "out_sym"
        exe = self._build_unzip("unz_sym", dest, tgz)

        r = self._run_perturb(exe)
        self.assertEqual(r.returncode, 0, f"stderr={r.stderr!r}")
        actual_files = {
            p.relative_to(dest).as_posix(): p.read_bytes()
            for p in dest.rglob("*")
            if p.is_file() and not p.is_symlink()
        }
        self.assertEqual(actual_files, expected)
        link = dest / "root/b/link.txt"
        self.assertTrue(link.is_symlink())
        self.assertEqual(os.readlink(link), "item1.txt")


if __name__ == "__main__":
    unittest.main()
