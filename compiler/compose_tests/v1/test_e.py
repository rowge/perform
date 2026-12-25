#!/usr/bin/env python3
"""Stage E comprehensive test suite for Perform v1 (PER-47).

Covers ops 70-75, Stage E forms (stdin, exact bytes, in place, strict walk,
numeric sort), §J1 symlinks/dangling links/modes/flock/R4 P2 notes 1-3,
D371 CSV bytes, §K3 SQLite sibling creation & missing DB rules, §§L-L2 CLI &
binary '--' boundary & broken pipe, single-file watch, §N cookbook (5 recipes),
and §O1 verify-backups cases (with frozen wall clock T via LD_PRELOAD shim).
"""

import hashlib
import os
import pwd
import re
import shutil
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PERFORM = ROOT / "perform"
COMPILE = ROOT / "compiler" / "compile.py"
COOKBOOK = ROOT / "examples" / "cookbook"
GATE_ROOT = ROOT / "compiler" / "compose_tests" / "gate"
ABOUT_SHA256 = "2a91c69606e98c818f23c26c46f347775b7d0bd7ee744edeb96a4c9a7858ba39"
FROZEN_T = 1766500000  # Fixed whole epoch second for deterministic age checks
DAY = 86400

_SHIM_DIR = None
_SHIM_SO = None


def _get_clock_shim() -> Path:
    global _SHIM_DIR, _SHIM_SO
    if _SHIM_SO is not None and _SHIM_SO.exists():
        return _SHIM_SO
    _SHIM_DIR = tempfile.mkdtemp(prefix="per47-e-shim-")
    src = Path(_SHIM_DIR) / "freeze_clock.c"
    so = Path(_SHIM_DIR) / "freeze_clock.so"
    src.write_text(
        r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdlib.h>
#include <time.h>
#include <sys/time.h>

static long long frozen_sec(void) {
    const char *v = getenv("PERFORM_FREEZE_T");
    if (!v || !*v) return -1;
    return atoll(v);
}

time_t time(time_t *tloc) {
    long long s = frozen_sec();
    if (s >= 0) {
        if (tloc) *tloc = (time_t)s;
        return (time_t)s;
    }
    if (tloc) *tloc = 0;
    return (time_t)0;
}

int clock_gettime(clockid_t clk, struct timespec *tp) {
    long long s = frozen_sec();
    if (clk == CLOCK_REALTIME && s >= 0 && tp) {
        tp->tv_sec = (time_t)s;
        tp->tv_nsec = 999999999L; /* Verify whole seconds ignore nsec */
        return 0;
    }
    int (*real_clock_gettime)(clockid_t, struct timespec *) = dlsym(RTLD_NEXT, "clock_gettime");
    return real_clock_gettime(clk, tp);
}
""",
        encoding="utf-8",
    )
    r = subprocess.run(
        ["clang", "-shared", "-fPIC", str(src), "-o", str(so), "-ldl"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        raise RuntimeError(f"clock shim compile failed: {r.stderr}")
    # Verify exact wall time without rounding 999999999 ns up to the next
    # second. Sleep and timeouts must still use a working monotonic clock.
    probe = subprocess.run(
        [sys.executable, "-c",
         "import time; start=time.monotonic_ns(); wall=time.time_ns(); time.sleep(0.01); "
         "print(wall, time.time_ns(), time.monotonic_ns() > start)"],
        env=dict(os.environ, LD_PRELOAD=str(so), PERFORM_FREEZE_T=str(FROZEN_T)),
        capture_output=True, timeout=5,
    )
    ns = FROZEN_T * 1_000_000_000 + 999_999_999
    if probe.returncode or probe.stdout != f"{ns} {ns} True\n".encode():
        raise RuntimeError(f"clock shim probe failed: {probe.stdout!r} {probe.stderr!r}")
    _SHIM_SO = so
    return so


def _frozen_env(extra: dict | None = None, t: int = FROZEN_T) -> dict:
    env = os.environ.copy()
    env["LD_PRELOAD"] = str(_get_clock_shim())
    env["PERFORM_FREEZE_T"] = str(t)
    if extra:
        env.update(extra)
    return env


def _compile_file(src_path: Path, cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(COMPILE), str(src_path)],
        cwd=cwd,
        capture_output=True,
    )


def _compile_and_run(
    listing: str,
    *,
    cwd: str | None = None,
    stdin: bytes = b"",
    args: list[str] | None = None,
    env: dict | None = None,
    umask: int | None = None,
) -> tuple[subprocess.CompletedProcess, subprocess.CompletedProcess]:
    own = None
    if cwd is None:
        own = tempfile.TemporaryDirectory(prefix="per47-e-")
        cwd = own.name
    try:
        src = Path(cwd) / "job.perform"
        src.write_text(listing, encoding="utf-8")
        c = _compile_file(src, cwd)
        if c.returncode != 0:
            raise AssertionError(f"compile failed ({c.returncode}):\nstdout={c.stdout!r}\nstderr={c.stderr!r}\nsrc:\n{listing}")
        bin_path = Path(cwd) / "job"
        cmd = [str(bin_path)] + (args or [])
        preexec = (lambda: os.umask(umask)) if umask is not None else None
        r = subprocess.run(cmd, cwd=cwd, input=stdin, capture_output=True, env=env, preexec_fn=preexec)
        return c, r
    finally:
        if own is not None:
            own.cleanup()


def _set_mtime(path: Path, sec: int, nsec: int = 0) -> None:
    os.utime(path, ns=(sec * 1_000_000_000 + nsec, sec * 1_000_000_000 + nsec), follow_symlinks=False)


class TestStageE1Ops70To75(unittest.TestCase):
    def test_op70_file_exists_all_cases(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-70-") as td:
            p = Path(td)
            (p / "empty").write_bytes(b"")
            (p / "unreadable").write_bytes(b"x")
            os.chmod(p / "unreadable", 0o000)
            (p / "dir").mkdir()
            (p / "link_to_file").symlink_to(p / "empty")
            (p / "dangling").symlink_to(p / "nope")
            (p / "realdir").mkdir()
            (p / "realdir" / "inside").write_bytes(b"ok")
            (p / "dirlink").symlink_to(p / "realdir")
            (p / "notdir_file").write_bytes(b"x")

            def check(target: str) -> tuple[int, bytes, bytes]:
                src = (
                    f'choose\n  file exists\n    "{target}"\n'
                    '  ---\n  hand back a result\n    "YES"\n'
                    '  ---\n  hand back a result\n    "NO"\n'
                    '  --- on error\n  hand back a result\n    "ERR"\n'
                )
                _, r = _compile_and_run(src, cwd=td)
                return r.returncode, r.stdout, r.stderr

            try:
                self.assertEqual(check("empty"), (0, b"YES\n", b""))
                self.assertEqual(check("unreadable"), (0, b"YES\n", b""))
                self.assertEqual(check("missing"), (0, b"NO\n", b""))
                self.assertEqual(check("dir"), (0, b"NO\n", b""))
                self.assertEqual(check("link_to_file"), (0, b"NO\n", b""))
                self.assertEqual(check("link_to_file/"), (0, b"NO\n", b""))
                self.assertEqual(check("dangling"), (0, b"NO\n", b""))
                self.assertEqual(check("dirlink/inside"), (0, b"YES\n", b""))
                # Empty bad path (via stored variable to exercise runtime template)
                _, r_emp = _compile_and_run(
                    'name a value\n  badp\n  ""\n'
                    'choose\n  file exists\n    badp\n'
                    '  ---\n  hand back a result\n    "YES"\n'
                    '  ---\n  hand back a result\n    "NO"\n'
                    '  --- on error\n  hand back a result\n    "ERR"\n', cwd=td)
                rc, out, err = r_emp.returncode, r_emp.stdout, r_emp.stderr
                self.assertEqual(rc, 0)
                self.assertEqual(out, b"ERR\n")
                self.assertEqual(err, b"file exists could not use the path\n")
                # ENOTDIR inspection error
                rc, out, err = check("notdir_file/child")
                self.assertEqual(rc, 0)
                self.assertEqual(out, b"ERR\n")
                self.assertEqual(err, b"file exists could not inspect notdir_file/child\n")
            finally:
                os.chmod(p / "unreadable", 0o644)

    def test_op71_same_file_contents_all_cases(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-71-") as td:
            p = Path(td)
            big = bytes(range(256)) * 600  # 153600 bytes > 64 KiB buffer
            (p / "a").write_bytes(big)
            (p / "b").write_bytes(big)
            (p / "c").write_bytes(big[:-1] + bytes([(big[-1] ^ 1)]))
            (p / "e1").write_bytes(b"")
            (p / "e2").write_bytes(b"")
            (p / "hard").hardlink_to(p / "a") if hasattr(Path, "hardlink_to") else os.link(p / "a", p / "hard")
            (p / "sym").symlink_to(p / "b")
            (p / "dangling").symlink_to(p / "missing_tgt")
            (p / "dir").mkdir()
            (p / "file_parent").write_bytes(b"x")
            (p / "unreadable").write_bytes(b"abc")
            os.chmod(p / "unreadable", 0o000)

            def run_cmp(f1: str, f2: str, opt: bool = False, sep: bool = False):
                markers = ""
                if opt:
                    markers += "    second may be missing\n"
                if sep:
                    markers += "    require separate files\n"
                src = (
                    f'choose\n  same file contents\n    "{f1}"\n    "{f2}"\n{markers}'
                    '  ---\n  hand back a result\n    "SAME"\n'
                    '  ---\n  hand back a result\n    "DIFF"\n'
                    '  --- on error\n  hand back a result\n    "ERR"\n'
                )
                _, r = _compile_and_run(src, cwd=td)
                return r.returncode, r.stdout, r.stderr

            try:
                self.assertEqual(run_cmp("a", "b"), (0, b"SAME\n", b""))
                self.assertEqual(run_cmp("a", "b", opt=True, sep=True), (0, b"SAME\n", b""))
                self.assertEqual(run_cmp("e1", "e2", sep=True), (0, b"SAME\n", b""))
                self.assertEqual(run_cmp("a", "c"), (0, b"DIFF\n", b""))
                self.assertEqual(run_cmp("a", "missing", opt=True), (0, b"DIFF\n", b""))
                self.assertEqual(run_cmp("a", "dangling", opt=True), (0, b"DIFF\n", b""))
                # Separate mode checks symlink BEFORE missing
                self.assertEqual(run_cmp("a", "dangling", opt=True, sep=True), (0, b"ERR\n", b"same file contents cannot follow a symbolic link in dangling\n"))
                self.assertEqual(run_cmp("a", "sym", sep=True), (0, b"ERR\n", b"same file contents cannot follow a symbolic link in sym\n"))
                self.assertEqual(run_cmp("a", "hard", sep=True), (0, b"ERR\n", b"same file contents requires separate files\n"))
                self.assertEqual(run_cmp("a", "missing"), (0, b"ERR\n", b"same file contents could not find missing\n"))
                self.assertEqual(run_cmp("a", "dir"), (0, b"ERR\n", b"same file contents requires a regular file dir\n"))
                self.assertEqual(run_cmp("a", "unreadable"), (0, b"ERR\n", b"same file contents could not read unreadable\n"))
                self.assertEqual(run_cmp("a", "file_parent/sub", opt=True), (0, b"ERR\n", b"same file contents could not inspect file_parent/sub\n"))
                _, re1 = _compile_and_run(
                    'name a value\n  badp\n  ""\n'
                    'choose\n  same file contents\n    badp\n    "b"\n'
                    '  ---\n  hand back a result\n    "SAME"\n'
                    '  ---\n  hand back a result\n    "DIFF"\n'
                    '  --- on error\n  hand back a result\n    "ERR"\n', cwd=td)
                self.assertEqual((re1.returncode, re1.stdout, re1.stderr), (0, b"ERR\n", b"same file contents could not use the first path\n"))
                _, re2 = _compile_and_run(
                    'name a value\n  badp\n  ""\n'
                    'choose\n  same file contents\n    "a"\n    badp\n'
                    '  ---\n  hand back a result\n    "SAME"\n'
                    '  ---\n  hand back a result\n    "DIFF"\n'
                    '  --- on error\n  hand back a result\n    "ERR"\n', cwd=td)
                self.assertEqual((re2.returncode, re2.stdout, re2.stderr), (0, b"ERR\n", b"same file contents could not use the second path\n"))
            finally:
                os.chmod(p / "unreadable", 0o644)

    def test_op72_73_74_75_lexical_paths(self):
        # 72 join path
        _, r = _compile_and_run('join path\n  "backups/"\n  "photos/image.jpg"\n')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"backups/photos/image.jpg\n", b""))
        _, r = _compile_and_run('join path\n  "/var/data/"\n  "./sub//a.txt/"\n')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"/var/data/sub/a.txt\n", b""))
        _, r = _compile_and_run('name a value\n  x\n  "/abs"\njoin path\n  "a"\n  x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"join path requires a relative component\n"))
        _, r = _compile_and_run('name a value\n  x\n  "../b"\njoin path\n  "a"\n  x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"join path cannot use a parent component\n"))
        _, r = _compile_and_run('name a value\n  x\n  ""\njoin path\n  x\n  "b"\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"join path could not use the path\n"))

        # 73 file name
        _, r = _compile_and_run('file name\n  from "downloads/photos/cat.png/"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"cat.png\n"))
        _, r = _compile_and_run('file name\n  from "a/.."\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"..\n"))
        _, r = _compile_and_run('name a value\n  x\n  "/"\nfile name\n  from x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"file name requires a final component\n"))
        _, r = _compile_and_run('name a value\n  x\n  "./."\nfile name\n  from x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"file name requires a final component\n"))
        _, r = _compile_and_run('name a value\n  x\n  ""\nfile name\n  from x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"file name could not use the path\n"))

        # 74 parent folder
        _, r = _compile_and_run('parent folder\n  from "downloads/photos/cat.png/"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"downloads/photos\n"))
        _, r = _compile_and_run('parent folder\n  from "bare.txt"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b".\n"))
        _, r = _compile_and_run('parent folder\n  from "/etc"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"/\n"))
        _, r = _compile_and_run('parent folder\n  from "/"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"/\n"))
        _, r = _compile_and_run('name a value\n  x\n  ""\nparent folder\n  from x\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"parent folder could not use the path\n"))

        # 75 relative path
        _, r = _compile_and_run('name a value\n  p\n  "downloads/east/a.tar"\nrelative path\n  from p\n  "downloads"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"east/a.tar\n"))
        _, r = _compile_and_run('name a value\n  p\n  "downloads"\nrelative path\n  from p\n  "downloads"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b".\n"))
        _, r = _compile_and_run('name a value\n  p\n  "/a/b"\nrelative path\n  from p\n  "/"\n')
        self.assertEqual((r.returncode, r.stdout), (0, b"a/b\n"))
        _, r = _compile_and_run('name a value\n  p\n  "downloads-old/a"\nrelative path\n  from p\n  "downloads"\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"relative path is outside the base\n"))
        _, r = _compile_and_run('name a value\n  p\n  "/abs"\nrelative path\n  from p\n  "rel"\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"relative path requires matching path types\n"))
        _, r = _compile_and_run('name a value\n  p\n  "a/../b"\nrelative path\n  from p\n  "a"\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"relative path cannot use a parent component\n"))
        _, r = _compile_and_run('name a value\n  p\n  ""\nrelative path\n  from p\n  "a"\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"relative path could not use the path\n"))
        _, r = _compile_and_run('name a value\n  p\n  "a"\nname a value\n  b\n  ""\nrelative path\n  from p\n  b\n')
        self.assertEqual((r.returncode, r.stderr), (1, b"relative path could not use the base\n"))


class TestStageE2FormsAndFiles(unittest.TestCase):
    def test_stdin_and_exact_bytes_round_trip(self):
        payload = b"hi\x00there\nno-final-lf"
        with tempfile.TemporaryDirectory(prefix="per47-e-io-") as td:
            out_file = Path(td) / "out.bin"
            src = (
                "read a file as raw\n"
                "  standard input\n"
                "write a file\n"
                "  exact bytes\n"
                f'  "{out_file}"\n'
                "  raw\n"
            )
            _, r = _compile_and_run(src, cwd=td, stdin=payload)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(out_file.read_bytes(), payload)
            # Empty stdin -> empty file
            _, r2 = _compile_and_run(src, cwd=td, stdin=b"")
            self.assertEqual(r2.returncode, 0, r2.stderr)
            self.assertEqual(out_file.read_bytes(), b"")
            # Second stdin read after EOF returns empty
            src2 = (
                "read a file as first_read\n  standard input\n"
                "read a file as second\n  standard input\n"
                'choose\n  second\n  ---\n  hand back a result\n    "NONEMPTY"\n  ---\n  hand back a result\n    "EMPTY"\n'
            )
            _, r3 = _compile_and_run(src2, cwd=td, stdin=b"abc")
            self.assertEqual((r3.returncode, r3.stdout), (0, b"EMPTY\n"))

    def test_read_dangling_link_on_missing_silent(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-rd-") as td:
            link = Path(td) / "dangling"
            link.symlink_to(Path(td) / "missing_target")
            src = (
                f'choose\n  read a file\n    "{link}"\n'
                '  --- on success\n  hand back a result\n    "OK"\n'
                '  --- on missing\n  hand back a result\n    "MISS"\n'
                '  --- on error\n  hand back a result\n    "ERR"\n'
            )
            _, r = _compile_and_run(src, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"MISS\n", b""))
            self.assertTrue(link.is_symlink())
            self.assertFalse((Path(td) / "missing_target").exists())

    def test_j1_symlinks_dangling_modes_and_0444(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-j1-") as td:
            p = Path(td)
            # 1. Existing symlink preserves link and mode (0755 / 0640)
            tgt = p / "real.txt"
            tgt.write_bytes(b"old\n")
            os.chmod(tgt, 0o755)
            lnk = p / "link.txt"
            lnk.symlink_to("real.txt")
            orig_lino = lnk.lstat().st_ino
            _, r = _compile_and_run(f'write a file\n  "{lnk}"\n  "new"\n', cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(lnk.is_symlink())
            self.assertEqual(os.readlink(lnk), "real.txt")
            self.assertEqual(lnk.lstat().st_ino, orig_lino)
            self.assertEqual(tgt.read_bytes(), b"new\n")
            self.assertEqual(stat.S_IMODE(tgt.stat().st_mode), 0o755)

            # 2. Dangling link created with caller umask 022 -> 0644, 077 -> 0600
            for mask, want_mode in ((0o022, 0o644), (0o077, 0o600)):
                dl = p / f"dl_{mask:o}"
                dt = p / f"dt_{mask:o}"
                dl.symlink_to(dt.name)
                dl_ino = dl.lstat().st_ino
                _, r = _compile_and_run(f'write a file\n  "{dl}"\n  "created"\n', cwd=td, umask=mask)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(dl.is_symlink())
                self.assertEqual(dl.lstat().st_ino, dl_ino)
                self.assertEqual(dt.read_bytes(), b"created\n")
                self.assertEqual(stat.S_IMODE(dt.stat().st_mode), want_mode)

            # 3. 0444 refused
            ro = p / "ro.txt"
            ro.write_bytes(b"keep\n")
            os.chmod(ro, 0o444)
            try:
                _, r = _compile_and_run(f'write a file\n  "{ro}"\n  "clobber"\n', cwd=td)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr, f"write a file could not write the file {ro}\n".encode())
                self.assertEqual(ro.read_bytes(), b"keep\n")
            finally:
                os.chmod(ro, 0o644)

            # 4. in place rejects missing target even after live read snapshot (LD_PRELOAD removes after read)
            live = p / "live.txt"
            live.write_bytes(b"alpha\n")
            hook_c = p / "rm_after_read.c"
            hook_so = p / "rm_after_read.so"
            hook_c.write_text(
                '#define _GNU_SOURCE\n'
                '#include <dlfcn.h>\n'
                '#include <stdlib.h>\n'
                '#include <unistd.h>\n'
                'static int done = 0;\n'
                'int close(int fd) {\n'
                '    int (*real_close)(int) = dlsym(RTLD_NEXT, "close");\n'
                '    const char *tgt = getenv("RM_TARGET");\n'
                '    int rc = real_close(fd);\n'
                '    if (!done && tgt && *tgt) { done = 1; unlink(tgt); }\n'
                '    return rc;\n'
                '}\n',
                encoding="utf-8",
            )
            self.assertEqual(subprocess.run(["clang", "-shared", "-fPIC", str(hook_c), "-o", str(hook_so)], capture_output=True).returncode, 0)
            src_ip = (
                f'read a file\n  "{live}"\n'
                'replace text\n  in place\n  "alpha"\n  ---\n  "beta"\n'
            )
            env_ip = os.environ.copy()
            env_ip["LD_PRELOAD"] = str(hook_so)
            env_ip["RM_TARGET"] = str(live)
            _, r = _compile_and_run(src_ip, cwd=td, env=env_ip)
            self.assertEqual(r.returncode, 1)
            self.assertFalse(live.exists())
            self.assertIn(b"replace text could not write the file", r.stderr)

    def test_parallel_appends_file_and_table_and_0300_parent(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-par-") as td:
            p = Path(td)
            # File append through two different symlinks to one target
            ftgt = p / "log.txt"
            ftgt.write_bytes(b"header\n")
            l1 = p / "l1.txt"
            l2 = p / "l2.txt"
            l1.symlink_to("log.txt")
            l2.symlink_to("log.txt")
            src_f = (
                'do several at once\n  4\n'
                '  repeat\n'
                '    "A"\n    "B"\n    "C"\n    "D"\n'
                f'    append\n      "{l1}"\n      this item\n'
            )
            _, r = _compile_and_run(src_f, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            lines = ftgt.read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "header")
            self.assertEqual(sorted(lines[1:]), ["A", "B", "C", "D"])
            # Concurrent separate processes appending to the same CSV through two symlinks
            t_csv = p / "tbl.csv"
            t_csv.write_bytes(b"id,val\n")
            tl1 = p / "tl1.csv"; tl1.symlink_to("tbl.csv")
            tl2 = p / "tl2.csv"; tl2.symlink_to("tbl.csv")
            bins = []
            for idx in range(8):
                lk = tl1 if idx % 2 == 0 else tl2
                sp = p / f"app_{idx}.perform"
                sp.write_text(f'write a table\n  "{lk}"\n  "{idx}"\n  "v{idx}"\n', encoding="utf-8")
                self.assertEqual(_compile_file(sp, td).returncode, 0)
                bins.append(p / f"app_{idx}")
            procs = [subprocess.Popen([str(b)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE) for b in bins]
            for pr in procs:
                _, perr = pr.communicate(timeout=15)
                self.assertEqual(pr.returncode, 0, perr)
            tlines = t_csv.read_text(encoding="utf-8").splitlines()
            self.assertEqual(tlines[0], "id,val")
            self.assertEqual(sorted(tlines[1:]), sorted(f"{i},v{i}" for i in range(8)))
            self.assertTrue(l1.is_symlink() and l2.is_symlink())
            # No lock or temp files left behind
            entries = sorted(os.listdir(p))
            self.assertFalse(any(n.startswith(".perform") for n in entries), entries)

            # Non-readable parent dir (0300) fails closed (R4 P2 note 1)
            nr = p / "nr"
            nr.mkdir()
            target_nr = nr / "f.txt"
            target_nr.write_bytes(b"orig\n")
            os.chmod(nr, 0o300)
            try:
                _, r = _compile_and_run(f'append\n  "{target_nr}"\n  "x"\n', cwd=td)
                self.assertEqual(r.returncode, 1)
                self.assertEqual(r.stderr, f"append could not write the file {target_nr}\n".encode())
            finally:
                os.chmod(nr, 0o755)
            self.assertEqual(target_nr.read_bytes(), b"orig\n")

    def test_csv_d371_bytes_and_crlf_completion(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-csv-") as td:
            p = Path(td)
            t1 = p / "one.csv"
            _, r = _compile_and_run(f'write a table\n  columns\n  "{t1}"\n  ""\n', cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(t1.read_bytes(), b'""\n')

            t2 = p / "two.csv"
            t2.write_bytes(b"name,n\n")
            _, r = _compile_and_run(f'write a table\n  "{t2}"\n  ""\n  "5"\n', cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(t2.read_bytes(), b'name,n\n"",5\n')

            # Embedded LF rejected
            _, r = _compile_and_run(
                'split and join lines as bad\n  "a"\n  "b"\n'
                f'write a table\n  columns\n  "{p / "bad.csv"}"\n  bad\n',
                cwd=td,
            )
            self.assertEqual(r.returncode, 1)

            # Bare final CR -> CRLF completion (h\nx\r -> h\nx\r\r\nv\n)
            for initial, expected, want_row in (
                (b"h\nx\r", b"h\nx\r\r\nv\n", b"x\r\nv\n"),
                (b"h\n\r", b"h\n\r\r\nv\n", b"\r\nv\n"),
            ):
                tc = p / "cr.csv"
                tc.write_bytes(initial)
                _, r = _compile_and_run(f'write a table\n  "{tc}"\n  "v"\n', cwd=td)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(tc.read_bytes(), expected)
                _, rr = _compile_and_run(f'read a table\n  "{tc}"\n', cwd=td)
                self.assertEqual((rr.returncode, rr.stdout), (0, want_row))

    def test_op61_numeric_sort_and_diagnostics(self):
        inp = b"10 alpha\n02 zero\n2 two\n-0 negz\n0 posz\n"
        src = (
            "read a file\n  standard input\n"
            "sort lines\n  smallest first\n  spaces\n  1\n"
        )
        _, r = _compile_and_run(src, stdin=inp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"-0 negz\n0 posz\n02 zero\n2 two\n10 alpha\n")

        src_desc = (
            "read a file\n  standard input\n"
            "sort lines\n  largest first\n  spaces\n  1\n"
        )
        _, r = _compile_and_run(src_desc, stdin=inp)
        self.assertEqual((r.returncode, r.stdout), (0, b"10 alpha\n02 zero\n2 two\n-0 negz\n0 posz\n"))
        _, rp = _compile_and_run(src, stdin=b"+2 plus\n")
        self.assertEqual((rp.returncode, rp.stderr), (1, b"sort lines expected a whole number in field 1 of input row 1\n"))

        # Bad field key exact message
        _, r = _compile_and_run(src, stdin=b"1 ok\nfoo bad\n")
        self.assertEqual((r.returncode, r.stderr), (1, b"sort lines expected a whole number in field 1 of input row 2\n"))
        # Whole-line bad key exact message
        _, r = _compile_and_run("read a file\n  standard input\nsort lines\n  smallest first\n", stdin=b"5\nxyz\n")
        self.assertEqual((r.returncode, r.stderr), (1, b"sort lines expected a whole number in input row 2\n"))

    def test_sqlite_k3_missing_db_and_dangling_create(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-db-") as td:
            p = Path(td)
            fake_bin = p / "fakebin"
            fake_bin.mkdir()
            calls_log = p / "sqlite_calls"
            fake_sql = fake_bin / "sqlite3"
            fake_sql.write_text(f"#!/bin/sh\necho called >> {calls_log}\nexit 99\n", encoding="utf-8")
            os.chmod(fake_sql, 0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"

            missing_db = p / "nope.db"
            # find a row on missing DB returns empty WITHOUT calling sqlite3
            _, r = _compile_and_run(f'find a row\n  "{missing_db}"\n  "t"\n  "k"\n  "v"\n', cwd=td, env=env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertFalse(calls_log.exists(), "find a row invoked sqlite3 on missing db")
            self.assertFalse(missing_db.exists())

            # change/delete on missing/dangling link create nothing
            dl = p / "dangling.db"
            dt = p / "real.db"
            dl.symlink_to(dt.name)
            _, r = _compile_and_run(f'change a row\n  "{dl}"\n  "t"\n  "k"\n  "v"\n  "k"\n  "w"\n', cwd=td, env=env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertFalse(dt.exists())
            _, r = _compile_and_run(f'delete a row\n  "{dl}"\n  "t"\n  "k"\n  "v"\n', cwd=td, env=env)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertFalse(dt.exists())

            # save a row through dangling link creates real target, preserves link, returns id 1
            _, r = _compile_and_run(f'save a row\n  "{dl}"\n  "items"\n  "name"\n  "alpha"\n', cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"1\n", b""))
            self.assertTrue(dl.is_symlink())
            self.assertTrue(dt.exists())
            conn = sqlite3.connect(dt)
            try:
                rows = conn.execute('SELECT "id", "name" FROM "items"').fetchall()
            finally:
                conn.close()
            self.assertEqual(rows, [(1, "alpha")])


class TestStageE3CLIAndWatch(unittest.TestCase):
    def test_cli_check_zero_writes_run_build_and_switches(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-cli-") as td:
            p = Path(td)
            prog = p / "hello.perform"
            prog.write_text('hand back a result\n  "hi"\n', encoding="utf-8")

            # perform check is silent exit 0 and writes/deletes nothing (verify with strace)
            st = subprocess.run(
                ["strace", "-e", "trace=openat,unlink,unlinkat,rename,renameat,renameat2", str(PERFORM), "check", str(prog)],
                cwd=td,
                capture_output=True,
                text=True,
            )
            self.assertEqual(st.returncode, 0, st.stderr)
            self.assertEqual(st.stdout, "")
            self.assertNotIn("O_WRONLY", st.stderr)
            self.assertNotIn("O_CREAT", st.stderr)

            # perform run preserves same-stem non-ELF file
            non_elf = p / "hello"
            non_elf.write_bytes(b"KEEP-ME")
            r = subprocess.run([str(PERFORM), "run", str(prog)], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"hi\n", b""))
            self.assertEqual(non_elf.read_bytes(), b"KEEP-ME")

            # perform build protects non-ELF on compile failure
            bad = p / "hello.perform"
            bad.write_text("bogus\n", encoding="utf-8")
            r = subprocess.run([str(PERFORM), "build", str(bad)], cwd=td, capture_output=True)
            self.assertEqual(r.returncode, 1)
            self.assertEqual(r.stdout, b"")
            self.assertIn(b"line 1:", r.stderr)
            self.assertEqual(non_elf.read_bytes(), b"KEEP-ME")

            # Binary '--' boundary
            argp = p / "args.perform"
            argp.write_text("program arguments\n", encoding="utf-8")
            r = subprocess.run(
                [str(PERFORM), "run", str(argp), "--", "-a", "--tree", "", "--"],
                cwd=td,
                capture_output=True,
            )
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"-a\n--tree\n\n--\n", b""))
            # -a before '--' prints ABOUT and skips program work
            r_a = subprocess.run([str(PERFORM), "run", str(argp), "-a", "--", "-t"], cwd=td, capture_output=True)
            self.assertEqual(r_a.returncode, 0)
            self.assertEqual(len(r_a.stdout), 390)
            self.assertEqual(hashlib.sha256(r_a.stdout).hexdigest(), ABOUT_SHA256)
            self.assertEqual(r_a.stdout[-4:], b"\xe2\x9c\x9d\n")
            # Multiple switches select help
            r_ht = subprocess.run([str(PERFORM), "run", str(argp), "-a", "-t"], cwd=td, capture_output=True)
            self.assertEqual(r_ht.returncode, 0)
            self.assertEqual(len(r_ht.stdout.splitlines()), 3)
            # Broken pipe on introspection exits 1
            bp_src = p / "bp.perform"
            bp_src.write_text('hand back a result\n  "x"\n', encoding="utf-8")
            subprocess.run([str(PERFORM), "build", str(bp_src)], cwd=td, check=True)
            bp_bin = p / "bp"
            pr, pw = os.pipe()
            os.close(pr)  # Close read end immediately so write fails with EPIPE
            r_bp = subprocess.run([str(bp_bin), "-a"], stdout=pw, stderr=subprocess.PIPE)
            os.close(pw)
            self.assertEqual(r_bp.returncode, 1)

            # Signal forwarding in perform run (SIGTERM -> 143)
            slp = p / "slp.perform"
            slp.write_text('wait\n  "30"\n', encoding="utf-8")
            proc = subprocess.Popen([str(PERFORM), "run", str(slp)], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            time.sleep(1.0)
            proc.send_signal(signal.SIGTERM)
            rc = proc.wait(timeout=10)
            self.assertEqual(rc, 143)

    def test_single_file_watch(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-wf-") as td:
            p = Path(td)
            watched = p / "target.txt"
            watched.write_bytes(b"v1\n")
            out = p / "seen.txt"
            src = (
                f'watch a path\n  "1"\n  "{watched}"\n'
                f'  write a file\n    "{out}"\n    "changed"\n'
            )
            ps = p / "w.perform"
            ps.write_text(src, encoding="utf-8")
            self.assertEqual(_compile_file(ps, td).returncode, 0)
            proc = subprocess.Popen([str(p / "w")], cwd=td, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(0.6)
                watched.write_bytes(b"v2-longer\n")
                deadline = time.time() + 6.0
                while time.time() < deadline and not out.exists():
                    time.sleep(0.15)
                self.assertTrue(out.exists(), "single-file watch did not trigger")
                self.assertEqual(out.read_bytes(), b"changed\n")
            finally:
                proc.terminate()
                proc.communicate(timeout=5)


class TestStageE4Cookbook(unittest.TestCase):
    def _run_recipe(self, name: str, cwd: str, stdin: bytes = b"", env: dict | None = None):
        listing = COOKBOOK / f"{name}.perform"
        chk = subprocess.run([str(PERFORM), "check", str(listing)], cwd=cwd, capture_output=True)
        self.assertEqual((chk.returncode, chk.stdout, chk.stderr), (0, b"", b""))
        return subprocess.run([str(PERFORM), "run", str(listing)], cwd=cwd, input=stdin, capture_output=True, env=env)

    def test_n1_patch_config(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-n1-") as td:
            p = Path(td)
            cfg = p / "config.txt"
            cfg.write_bytes(b"debug=true\nport=8080\n")
            r = self._run_recipe("patch-config", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertEqual(cfg.read_bytes(), b"debug=false\nport=8080\n")
            # Idempotent
            r = self._run_recipe("patch-config", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertEqual(cfg.read_bytes(), b"debug=false\nport=8080\n")
            # Link preserved
            real = p / "real.cfg"
            cfg.rename(real)
            real.write_bytes(b"debug=true\nport=8080\n")
            cfg.symlink_to("real.cfg")
            r = self._run_recipe("patch-config", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertTrue(cfg.is_symlink())
            self.assertEqual(real.read_bytes(), b"debug=false\nport=8080\n")
            # Missing
            cfg.unlink()
            r = self._run_recipe("patch-config", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"No config file\n", b""))
            self.assertFalse(cfg.exists())
            # Directory
            cfg.mkdir()
            r = self._run_recipe("patch-config", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"read a file could not read config.txt\n"))

    def test_n2_backup_freshness(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-n2-") as td:
            p = Path(td)
            (p / "backups/east").mkdir(parents=True)
            (p / "backups/west/db").mkdir(parents=True)
            f8 = p / "backups/east/a.tar"; f8.write_bytes(b"x"); _set_mtime(f8, FROZEN_T - 8 * DAY)
            f9 = p / "backups/west/db/b.tar"; f9.write_bytes(b"x"); _set_mtime(f9, FROZEN_T - 9 * DAY)
            f6 = p / "backups/east/fresh.tar"; f6.write_bytes(b"x"); _set_mtime(f6, FROZEN_T - 6 * DAY)
            f7 = p / "backups/west/exact7.tar"; f7.write_bytes(b"x"); _set_mtime(f7, FROZEN_T - 7 * DAY)
            r = self._run_recipe("backup-freshness", td, env=_frozen_env())
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"backups/east/a.tar\nbackups/west/db/b.tar\n", b""))
            f8.unlink(); f9.unlink()
            r = self._run_recipe("backup-freshness", td, env=_frozen_env())
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"No stale backups\n", b""))
            shutil.rmtree(p / "backups/west")
            r = self._run_recipe("backup-freshness", td, env=_frozen_env())
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"find files by age could not read backups/west\n"))

    def test_n3_log_counts(self):
        data = (
            b"01 ERROR api\n" * 9
            + b"02 INFO mail\n"
            + b"03 ERROR database\n" * 10
            + b"04 ERROR mail\n" * 2
        )
        with tempfile.TemporaryDirectory(prefix="per47-e-n3-") as td:
            r = self._run_recipe("log-counts", td, stdin=data)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"10 database\n9 api\n2 mail\n", b""))
            tied = b"01 ERROR web\n02 ERROR api\n03 ERROR api\n04 ERROR web\n"
            r = self._run_recipe("log-counts", td, stdin=tied)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"2 web\n2 api\n", b""))
            r = self._run_recipe("log-counts", td, stdin=b"")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

    def test_n4_retry_command(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-n4-") as td:
            p = Path(td)
            (p / "report.txt").write_bytes(b"ready\n")
            r = self._run_recipe("retry-command", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"ready\n", b""))

            # Controlled 3-call success + 1-call success + 3-call failure
            fbin = p / "fbin"; fbin.mkdir()
            cnt = p / "count"
            script = fbin / "cat"
            for mode, want_calls, want_rc, want_out, want_err in (
                ("third", 3, 0, b"ready\n", b""),
                ("first", 1, 0, b"ready\n", b""),
                ("fail", 3, 1, b"", b"run a command finished with status 1 cat\nReport unavailable\n"),
            ):
                if cnt.exists(): cnt.unlink()
                script.write_text(
                    f"#!/bin/sh\n"
                    f"n=0; [ -f {cnt} ] && n=$(/bin/cat {cnt}); n=$((n+1)); echo $n > {cnt}\n"
                    f"if [ {mode} = first ] || ([ {mode} = third ] && [ $n -eq 3 ]); then\n"
                    f"  printf 'ready\\n'; exit 0\n"
                    f"fi\n"
                    f"printf 'partial\\n'; exit 1\n",
                    encoding="utf-8",
                )
                os.chmod(script, 0o755)
                env = os.environ.copy()
                env["PATH"] = f"{fbin}:{env.get('PATH', '')}"
                r = self._run_recipe("retry-command", td, env=env)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (want_rc, want_out, want_err), mode)
                self.assertEqual(int(cnt.read_text().strip()), want_calls, mode)

    def test_n5_json_lines(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-n5-") as td:
            p = Path(td)
            inp = p / "input.jsonl"
            out = p / "output.jsonl"
            inp.write_bytes(b'{"name":"Ada"}\n{"name":"Lin"}\n')
            r = self._run_recipe("json-lines", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"Ada\nLin\n", b""))
            self.assertEqual(out.read_bytes(), inp.read_bytes())
            # Empty
            out.unlink()
            inp.write_bytes(b"")
            r = self._run_recipe("json-lines", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertEqual(out.read_bytes(), b"")
            # Bad second record
            out.unlink()
            inp.write_bytes(b'{"name":"Ada"}\n{bad\n')
            r = self._run_recipe("json-lines", td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"read JSON invalid JSON in input.jsonl at line 2\n"))
            self.assertFalse(out.exists())


class TestStageE5VerifyBackupsGate7(unittest.TestCase):
    def _mk_old(self, path: Path, data: bytes, age_days: int = 35):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        _set_mtime(path, FROZEN_T - age_days * DAY)

    def _run_vb(self, cwd: str, listing_text: str | None = None):
        env = _frozen_env()
        if listing_text is None:
            listing_text = (GATE_ROOT / "verify-backups.perform").read_text(encoding="utf-8")
        _, r = _compile_and_run(listing_text, cwd=cwd, env=env)
        return r

    def test_gate7_main_subset_empty_and_boundary(self):
        # Main case (exit 1)
        with tempfile.TemporaryDirectory(prefix="per47-e-g7m-") as td:
            p = Path(td)
            (p / "backups").mkdir()
            self._mk_old(p / "downloads/a.bin", b"\x00A\xff")
            (p / "backups/a.bin").write_bytes(b"\x00A\xff")
            self._mk_old(p / "downloads/b.bin", b"missing")
            self._mk_old(p / "downloads/c.bin", b"hard")
            os.link(p / "downloads/c.bin", p / "backups/c.bin")
            self._mk_old(p / "downloads/d.bin", b"sym")
            other = p / "other.bin"; other.write_bytes(b"sym")
            (p / "backups/d.bin").symlink_to(other)
            self._mk_old(p / "downloads/east/n.txt", b"line\n")
            (p / "backups/east").mkdir(parents=True)
            (p / "backups/east/n.txt").write_bytes(b"line")
            self._mk_old(p / "downloads/west/n.txt", b"")
            (p / "backups/west").mkdir(parents=True)
            (p / "backups/west/n.txt").write_bytes(b"")
            r = self._run_vb(td)
            want_out = (
                b"safe-to-delete\ndownloads/a.bin\n"
                b"not backed up\ndownloads/b.bin\n"
                b"not backed up\ndownloads/east/n.txt\n"
                b"safe-to-delete\ndownloads/west/n.txt\n"
            )
            want_err = (
                b"same file contents requires separate files\n"
                b"same file contents cannot follow a symbolic link in backups/d.bin\n"
                b"could not verify\ndownloads/c.bin\n"
                b"could not verify\ndownloads/d.bin\n"
            )
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, want_out, want_err))

        # Clean subset (exit 0)
        with tempfile.TemporaryDirectory(prefix="per47-e-g7s-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/a.bin", b"\x00A")
            (p / "backups").mkdir()
            (p / "backups/a.bin").write_bytes(b"\x00A")
            self._mk_old(p / "downloads/b.bin", b"m")
            self._mk_old(p / "downloads/east/n.txt", b"x\n")
            (p / "backups/east").mkdir()
            (p / "backups/east/n.txt").write_bytes(b"x")
            self._mk_old(p / "downloads/west/n.txt", b"")
            (p / "backups/west").mkdir()
            (p / "backups/west/n.txt").write_bytes(b"")
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, want_out, b""))

        # Empty (exit 0)
        with tempfile.TemporaryDirectory(prefix="per47-e-g7e-") as td:
            (Path(td) / "downloads").mkdir()
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

        # Boundary T-30d-1 / T-30d / T-30d+1
        with tempfile.TemporaryDirectory(prefix="per47-e-g7b-") as td:
            p = Path(td)
            (p / "downloads").mkdir()
            (p / "backups").mkdir()
            for name, delta in (("old", -1), ("equal", 0), ("new", 1)):
                df = p / "downloads" / name
                bf = p / "backups" / name
                df.write_bytes(b"same"); bf.write_bytes(b"same")
                _set_mtime(df, FROZEN_T - 30 * DAY + delta)
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"safe-to-delete\ndownloads/old\n", b""))

    def test_gate7_isolated_failures_and_variants(self):
        # Unreadable backup file
        with tempfile.TemporaryDirectory(prefix="per47-e-g7r-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/z", b"abc")
            (p / "backups").mkdir()
            bf = p / "backups/z"; bf.write_bytes(b"abc"); os.chmod(bf, 0o000)
            try:
                r = self._run_vb(td)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"same file contents could not read backups/z\ncould not verify\ndownloads/z\n"))
            finally:
                os.chmod(bf, 0o644)

        # Backup is directory
        with tempfile.TemporaryDirectory(prefix="per47-e-g7d-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/z", b"abc")
            (p / "backups/z").mkdir(parents=True)
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"same file contents requires a regular file backups/z\ncould not verify\ndownloads/z\n"))

        # Unreadable downloads/locked
        with tempfile.TemporaryDirectory(prefix="per47-e-g7l-") as td:
            p = Path(td)
            ld = p / "downloads/locked"; ld.mkdir(parents=True); os.chmod(ld, 0o000)
            try:
                r = self._run_vb(td)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"find files by age could not read downloads/locked\n"))
            finally:
                os.chmod(ld, 0o755)

        # Ignored link under downloads to old file outside
        with tempfile.TemporaryDirectory(prefix="per47-e-g7i-") as td:
            p = Path(td)
            ext = p / "ext"; self._mk_old(ext, b"old")
            (p / "downloads").mkdir()
            (p / "downloads/lnk").symlink_to(ext)
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))

        # backups/east is regular file with downloads/east/z
        with tempfile.TemporaryDirectory(prefix="per47-e-g7p-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/east/z", b"abc")
            (p / "backups").mkdir()
            (p / "backups/east").write_bytes(b"not-a-dir")
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"same file contents could not inspect backups/east/z\ncould not verify\ndownloads/east/z\n"))

        # Equal length different content
        with tempfile.TemporaryDirectory(prefix="per47-e-g7eq-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/z", b"abc")
            (p / "backups").mkdir()
            (p / "backups/z").write_bytes(b"abd")
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"not backed up\ndownloads/z\n", b""))

        # East and west subset
        with tempfile.TemporaryDirectory(prefix="per47-e-g7ew-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/east/n.txt", b"line\n")
            (p / "backups/east").mkdir(parents=True)
            (p / "backups/east/n.txt").write_bytes(b"line")
            self._mk_old(p / "downloads/west/n.txt", b"")
            (p / "backups/west").mkdir(parents=True)
            (p / "backups/west/n.txt").write_bytes(b"")
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"not backed up\ndownloads/east/n.txt\nsafe-to-delete\ndownloads/west/n.txt\n", b""))

        # Download name containing LF
        with tempfile.TemporaryDirectory(prefix="per47-e-g7nl-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/bad\nname", b"x")
            r = self._run_vb(td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"find files by age could not represent a path\n"))

        # Companion negative variant: op 75 outside base
        base_src = (GATE_ROOT / "verify-backups.perform").read_text(encoding="utf-8")
        v75 = base_src.replace('    "downloads"\n', '    "unrelated"\n', 1)
        with tempfile.TemporaryDirectory(prefix="per47-e-g7v75-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/a", b"1")
            self._mk_old(p / "downloads/b", b"2")
            r = self._run_vb(td, v75)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"relative path is outside the base\n"))

        # Companion negative variant: op 72 absolute later component via stored name
        v72 = (
            'name a value\n  abs_part\n  "/absolute"\n'
            + base_src.replace(
                '  join path as backup\n    "backups"\n    last\n',
                '  join path as backup\n    "backups"\n    abs_part\n',
            )
        )
        with tempfile.TemporaryDirectory(prefix="per47-e-g7v72-") as td:
            p = Path(td)
            self._mk_old(p / "downloads/a", b"1")
            self._mk_old(p / "downloads/b", b"2")
            r = self._run_vb(td, v72)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"join path requires a relative component\n"))




class TestStageERound1Regressions(unittest.TestCase):
    """Round 1 audit regressions + 3 remaining §O1 verify-backups cases + help/steps checks."""

    def test_find_a_row_bare_values_lf_and_missing_parent(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r1-db-") as td:
            p = Path(td)
            db = p / "app.db"
            src_save = (
                f'run a command as note\n  "printf"\n  "line1\\nline2"\n'
                f'save a row\n  "{db}"\n  "items"\n  "name"\n  "Ada"\n  "note"\n  note\n'
            )
            _, rs = _compile_and_run(src_save, cwd=td)
            self.assertEqual(rs.returncode, 0, rs.stderr)
            self.assertEqual(rs.stdout.strip(), b"1")
            src_find = f'find a row\n  "{db}"\n  "items"\n  "name"\n  "Ada"\n'
            _, rf = _compile_and_run(src_find, cwd=td)
            self.assertEqual((rf.returncode, rf.stderr), (0, b""))
            self.assertEqual(rf.stdout, b"1\nAda\nline1\nline2\n")
            self.assertNotIn(b"id = ", rf.stdout)
            no_dir = p / "missing_dir" / "app.db"
            dlink = p / "dangling_nodir.db"
            dlink.symlink_to(no_dir)
            for bad_db in (no_dir, dlink):
                _, rmiss = _compile_and_run(f'find a row\n  "{bad_db}"\n  "items"\n  "name"\n  "Ada"\n', cwd=td)
                self.assertEqual((rmiss.returncode, rmiss.stdout, rmiss.stderr), (0, b"", b""))

    def test_perform_run_preserves_caller_elf_and_ir_in_private_dir(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r1-run-") as td:
            p = Path(td)
            src = p / "job.perform"
            src.write_text('hand back a result\n  "hi"\n', encoding="utf-8")
            rb = subprocess.run([str(PERFORM), "build", str(src)], cwd=td, capture_output=True)
            self.assertEqual(rb.returncode, 0, rb.stderr)
            job_bin = p / "job"
            self.assertTrue(job_bin.exists())
            orig_bytes = job_bin.read_bytes()
            fbin = p / "fbin"; fbin.mkdir()
            ir_log = p / "ir_path.txt"
            fc = fbin / "clang"
            fc.write_text(f'#!/bin/sh\nif [ "$1" = "-dumpmachine" ]; then exec /usr/bin/clang -dumpmachine; fi\necho "$@" > {ir_log}\necho "fake clang fail" >&2\nexit 1\n', encoding="utf-8")
            fc.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fbin}:{env['PATH']}"
            rr = subprocess.run([str(PERFORM), "run", str(src)], cwd=td, env=env, capture_output=True)
            self.assertNotEqual(rr.returncode, 0)
            self.assertTrue(job_bin.exists())
            self.assertEqual(job_bin.read_bytes(), orig_bytes)
            self.assertIn("perform-run-", ir_log.read_text(encoding="utf-8"))

    def test_sqlite_bail_and_uncertain_commit_no_retry(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r1-sql-") as td:
            p = Path(td)
            db = p / "live.db"
            _, ri = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(ri.returncode, 0, ri.stderr)
            fbin = p / "fbin"; fbin.mkdir()
            calls = p / "calls.txt"
            args_log = p / "args.txt"
            fs = fbin / "sqlite3"
            fs.write_text(
                "#!/bin/sh\n"
                f'echo "$@" >> {args_log}\n'
                f'echo call >> {calls}\n'
                'if [ "${SQL_MODE:-exit1}" = "kill" ]; then kill -KILL $$; fi\n'
                'exit 1\n',
                encoding="utf-8",
            )
            fs.chmod(0o755)
            src = "retry a step\n  3\n" + f'  save a row\n    "{db}"\n    "t"\n    "k"\n    "x"\n'
            env_kill = os.environ.copy()
            env_kill["PATH"] = f"{fbin}:{env_kill['PATH']}"
            env_kill["SQL_MODE"] = "kill"
            _, rk = _compile_and_run(src, cwd=td, env=env_kill)
            self.assertEqual(rk.returncode, 1)
            self.assertEqual(len(calls.read_text(encoding="utf-8").splitlines()), 1)
            self.assertIn("-bail", args_log.read_text(encoding="utf-8"))

    def test_ops72_75_reject_cr_and_join_path_order(self):
        for name, step in (
            ("join path", 'join path\n  "a"\n  badp\n'),
            ("file name", 'file name\n  from badp\n'),
            ("parent folder", 'parent folder\n  from badp\n'),
            ("relative path", 'relative path\n  from badp\n  "a"\n'),
        ):
            src = f'run a command as badp\n  "printf"\n  "a\\rb"\n{step}'
            _, r = _compile_and_run(src)
            self.assertEqual(r.returncode, 1, name)
            self.assertEqual(r.stderr, f"{name} could not use the path\n".encode(), name)
        _, r1 = _compile_and_run('name a value\n  b\n  "x/.."\nname a value\n  l\n  "/abs"\njoin path\n  b\n  l\n')
        self.assertEqual((r1.returncode, r1.stderr), (1, b"join path requires a relative component\n"))
        _, r2 = _compile_and_run('name a value\n  b\n  "x/.."\nname a value\n  l\n  ""\njoin path\n  b\n  l\n')
        self.assertEqual((r2.returncode, r2.stderr), (1, b"join path could not use the path\n"))
        with tempfile.NamedTemporaryFile("w", suffix=".perform", delete=False) as tf:
            tf.write('join path\n  "a"\n  "/../x"\n')
            tp = tf.name
        try:
            cr = subprocess.run([str(PERFORM), "check", tp], capture_output=True)
            self.assertEqual(cr.returncode, 1)
            self.assertIn(b"join path requires a relative component", cr.stderr)
        finally:
            os.unlink(tp)

    def test_append_unreadable_file_reports_read_reason(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r1-app-") as td:
            p = Path(td)
            f = p / "locked.txt"
            f.write_bytes(b"secret\n")
            f.chmod(0o200)
            try:
                _, r = _compile_and_run(f'append\n  "{f}"\n  "more"\n', cwd=td)
                self.assertEqual(r.returncode, 1)
                self.assertIn(b"append could not read the file ", r.stderr)
            finally:
                f.chmod(0o644)

    def test_perform_help_all_75_topics_aliases_and_steps(self):
        rs = subprocess.run([str(PERFORM), "steps"], capture_output=True, text=True)
        self.assertEqual(rs.returncode, 0, rs.stderr)
        sys.path.insert(0, str(ROOT / "reader"))
        try:
            import registry
            names = [spec.name for spec in registry.OPERATIONS]
        finally:
            sys.path.remove(str(ROOT / "reader"))
        self.assertEqual(len(names), 75)
        for nm in names:
            self.assertIn(f"  {nm} ", rs.stdout)
            rh = subprocess.run([str(PERFORM), "help", nm], capture_output=True, text=True)
            self.assertEqual(rh.returncode, 0, f"help failed for {nm}: {rh.stderr}")
            self.assertIn("Contract:", rh.stdout)
            self.assertIn("Example:", rh.stdout)
        for alias in ("basename", "dirname", "numeric sort"):
            ra = subprocess.run([str(PERFORM), "help", alias], capture_output=True, text=True)
            self.assertEqual(ra.returncode, 0, f"alias failed: {alias}")
        r_read = subprocess.run([str(PERFORM), "help", "read a file"], capture_output=True, text=True)
        self.assertIn("standard input", r_read.stdout)
        self.assertIn("Missing vs unreadable files:", r_read.stdout)
        r_sort = subprocess.run([str(PERFORM), "help", "sort lines"], capture_output=True, text=True)
        self.assertNotIn("The step writes no failure line of its own", r_sort.stdout)
        self.assertRegex(r_sort.stdout, r"Signature / child order: .*smallest first / largest first")
        # Compile-check all 75 help examples
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("perform_cli", str(PERFORM))
        spec = importlib.util.spec_from_loader("perform_cli", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        self.assertEqual(len(mod.MINIMAL_EXAMPLES), 75)
        for nm, ex in mod.MINIMAL_EXAMPLES.items():
            with tempfile.NamedTemporaryFile("w", suffix=".perform", delete=False) as tf:
                tf.write(ex + "\n")
                tp = tf.name
            try:
                rc = subprocess.run([str(PERFORM), "check", tp], capture_output=True, text=True)
                self.assertEqual(rc.returncode, 0, f"help example {nm}: {rc.stderr}")
            finally:
                os.unlink(tp)

    def test_gate7_remaining_3_o1_cases(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-o1-3-") as td:
            p = Path(td)
            dl = p / "downloads"
            bk = p / "backups"
            dl.mkdir(); bk.mkdir()
            z = dl / "z"
            z.write_bytes(b"hello\n")
            (bk / "z").write_bytes(b"hello\n")
            t_old = FROZEN_T - 31 * DAY
            os.utime(z, (t_old, t_old))
            os.utime(bk / "z", (t_old, t_old))
            sys.path.insert(0, str(ROOT / "compiler"))
            try:
                from compose_tests import gate
            finally:
                sys.path.pop(0)
            hook_so = gate._shim("hook")
            self.assertIsNotNone(hook_so)
            vb = (GATE_ROOT / "verify-backups.perform").read_text(encoding="utf-8")
            # Case 1: walk inspect failure -> find files by age could not inspect downloads/z
            e_wi = _frozen_env({"O1_MODE": "walk_inspect"})
            e_wi["LD_PRELOAD"] = f"{hook_so}:{_get_clock_shim()}"
            _, r_wi = _compile_and_run(vb, cwd=td, env=e_wi)
            self.assertEqual((r_wi.returncode, r_wi.stdout, r_wi.stderr), (1, b"", b"find files by age could not inspect downloads/z\n"))
            self.assertEqual(z.read_bytes(), b"hello\n")
            # Case 2: gone before lookup -> same file contents could not find downloads/z
            e_gbl = dict(e_wi, O1_MODE="gone_before_lookup")
            _, r_gbl = _compile_and_run(vb, cwd=td, env=e_gbl)
            self.assertEqual((r_gbl.returncode, r_gbl.stdout, r_gbl.stderr), (1, b"", b"same file contents could not find downloads/z\ncould not verify\ndownloads/z\n"))
            self.assertFalse(z.exists())
            z.write_bytes(b"hello\n")
            os.utime(z, (t_old, t_old))
            # Case 3: gone during observation -> same file contents detected a change in downloads/z
            e_gdo = dict(e_wi, O1_MODE="gone_during_obs")
            _, r_gdo = _compile_and_run(vb, cwd=td, env=e_gdo)
            self.assertEqual((r_gdo.returncode, r_gdo.stdout, r_gdo.stderr), (1, b"", b"same file contents detected a change in downloads/z\ncould not verify\ndownloads/z\n"))
            self.assertFalse(z.exists())
            self.assertEqual((bk / "z").read_bytes(), b"hello\n")

    def test_single_file_watch_bare_name_and_move(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r1-sw-") as td:
            p = Path(td)
            inbox = p / "inbox"; inbox.mkdir()
            done = p / "done"; done.mkdir()
            f = inbox / "r.csv"
            f.write_bytes(b"v1\n")
            src = (
                f'watch a path\n  1\n  "{f}"\n'
                '  repeat\n    last\n'
                '    move, copy, or delete\n      move\n      this item\n      the folder\n'
                f'      "{done}"\n'
            )
            sp = p / "sw.perform"; sp.write_text(src, encoding="utf-8")
            self.assertEqual(_compile_file(sp, td).returncode, 0)
            proc = subprocess.Popen([str(p / "sw")], cwd=td, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                time.sleep(1.2)
                f.write_bytes(b"v2-updated\n")
                deadline = time.time() + 10.0
                while time.time() < deadline and not (done / "r.csv").exists():
                    time.sleep(0.1)
                self.assertTrue((done / "r.csv").exists(), "single-file watch did not move bare r.csv into done/")
                self.assertEqual((done / "r.csv").read_bytes(), b"v2-updated\n")
                # §32: the disappearance caused by the move must not end the watch.
                time.sleep(2.5)
                self.assertIsNone(proc.poll(), "single-file watch exited after the watched file was moved away")
                # A new r.csv appearing later is reported and moved as well.
                (done / "r.csv").unlink()
                f.write_bytes(b"v3-again\n")
                deadline = time.time() + 10.0
                while time.time() < deadline and (not (done / "r.csv").exists() or (done / "r.csv").read_bytes()) != b"v3-again\n":
                    time.sleep(0.1)
                self.assertEqual((done / "r.csv").read_bytes(), b"v3-again\n", "watch missed the reappearing file")
                self.assertIsNone(proc.poll(), "single-file watch exited")
            finally:
                err = b""
                if proc.poll() is None:
                    proc.terminate()
                _, err = proc.communicate(timeout=5)
                self.assertNotIn(b"could not watch", err or b"")


USER_RC = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".sqliterc"


class _UserSqliterc:
    """Temporarily install a sqlite3 init file in the passwd home directory."""

    def __init__(self, text: str):
        self.text = text
        self.saved = None

    def __enter__(self):
        if not USER_RC.parent.is_dir() or not os.access(USER_RC.parent, os.W_OK):
            raise unittest.SkipTest(f"cannot install {USER_RC}")
        if USER_RC.exists():
            self.saved = USER_RC.read_bytes()
        USER_RC.write_text(self.text, encoding="utf-8")
        return self

    def __exit__(self, *exc):
        if self.saved is None:
            USER_RC.unlink(missing_ok=True)
        else:
            USER_RC.write_bytes(self.saved)
        return False


def _rows(db: Path) -> list[tuple]:
    conn = sqlite3.connect(db)
    try:
        return conn.execute("select id, k from t order by id").fetchall()
    finally:
        conn.close()


class TestStageERound2Regressions(unittest.TestCase):
    """Round 2 audit regressions and §M reference-page examples."""

    def test_sqliterc_cannot_change_commit_acknowledgement(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-rc-") as td:
            db = Path(td) / "live.db"
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            with _UserSqliterc(".mode json\n"):
                probe = subprocess.run(
                    ["/usr/bin/sqlite3", str(db), "select 1;"], capture_output=True, text=True
                )
                self.assertIn('[{"1":1}]', probe.stdout, "sqliterc did not change sqlite3 output; test would be vacuous")
                _, r = _compile_and_run(
                    "retry a step\n  3\n" + f'  save a row\n    "{db}"\n    "t"\n    "k"\n    "x"\n', cwd=td
                )
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"2\n", b""))
            self.assertEqual(_rows(db), [(1, "seed"), (2, "x")])
            _, rf = _compile_and_run(f'find a row\n  "{db}"\n  "t"\n  "k"\n  "x"\n', cwd=td)
            with _UserSqliterc(".mode column\n.headers on\n"):
                _, rf2 = _compile_and_run(f'find a row\n  "{db}"\n  "t"\n  "k"\n  "x"\n', cwd=td)
            self.assertEqual((rf.returncode, rf.stdout), (0, b"2\nx\n"))
            self.assertEqual((rf2.returncode, rf2.stdout), (0, b"2\nx\n"))

    def _ack_then_exit_wrapper(self, p: Path) -> dict:
        fbin = p / "fbin"
        fbin.mkdir()
        fs = fbin / "sqlite3"
        fs.write_text(
            '#!/bin/sh\n'
            'tmp=$(mktemp)\n'
            'cat > "$tmp"\n'
            '/usr/bin/sqlite3 "$@" < "$tmp"\n'
            'rc=$?\n'
            'if grep -q "COMMIT;" "$tmp"; then rm -f "$tmp"; exit 1; fi\n'
            'rm -f "$tmp"\n'
            'exit $rc\n',
            encoding="utf-8",
        )
        fs.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{fbin}:{env['PATH']}"
        return env

    def test_ack_with_nonzero_helper_exit_is_uncertain_no_retry(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-ack-") as td:
            p = Path(td)
            db = p / "live.db"
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            env = self._ack_then_exit_wrapper(p)
            _, r = _compile_and_run(
                "retry a step\n  3\n" + f'  save a row\n    "{db}"\n    "t"\n    "k"\n    "x"\n', cwd=td, env=env
            )
            # §K3: confirmation needs the ACK and exit status 0 together; otherwise uncertain (§G4).
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"save a row could not run sqlite3\n"))
            self.assertEqual(_rows(db), [(1, "seed"), (2, "x")])
            _, rc = _compile_and_run(
                "retry a step\n  3\n" + f'  change a row\n    "{db}"\n    "t"\n    "id"\n    "2"\n    "k"\n    "y"\n',
                cwd=td, env=env,
            )
            self.assertEqual((rc.returncode, rc.stdout, rc.stderr), (1, b"", b"change a row could not run sqlite3\n"))
            self.assertEqual(_rows(db), [(1, "seed"), (2, "y")])

    def test_missing_sqlite_helper_reports_helper_reason(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-nosql-") as td:
            p = Path(td)
            db = p / "live.db"
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            env = os.environ.copy()
            env["PATH"] = str(p / "empty-bin")
            for target in (db, p / "fresh.db"):
                _, r = _compile_and_run(f'save a row\n  "{target}"\n  "t"\n  "k"\n  "x"\n', cwd=td, env=env)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"save a row could not run sqlite3\n"))
            self.assertFalse((p / "fresh.db").exists())
            self.assertEqual(list(p.glob(".perform-db-*")), [])
            self.assertEqual(_rows(db), [(1, "seed")])

    def test_new_database_sibling_stays_private_until_publish(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-priv-") as td:
            p = Path(td)
            fbin = p / "fbin"
            fbin.mkdir()
            modes = p / "modes.txt"
            fs = fbin / "sqlite3"
            fs.write_text(
                "#!/bin/sh\n"
                f'for f in "{p}"/.perform-db-*; do [ -e "$f" ] && stat -c %a "$f" >> "{modes}"; done\n'
                'exec /usr/bin/sqlite3 "$@"\n',
                encoding="utf-8",
            )
            fs.chmod(0o755)
            env = os.environ.copy()
            env["PATH"] = f"{fbin}:{env['PATH']}"
            db = p / "fresh.db"
            _, r = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "x"\n', cwd=td, env=env, umask=0o022)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"1\n", b""))
            seen = modes.read_text(encoding="utf-8").split()
            self.assertTrue(seen, "wrapper never saw the sibling database")
            self.assertEqual(set(seen), {"600"}, f"sibling modes during staging: {seen}")
            self.assertEqual(stat.S_IMODE(db.stat().st_mode), 0o644)

    def test_find_a_row_puts_id_first(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-id-") as td:
            db = Path(td) / "o.db"
            conn = sqlite3.connect(db)
            conn.execute("create table t(name text, ID integer primary key, note text)")
            conn.execute("insert into t values ('Ada', 1, 'n1')")
            conn.commit()
            conn.close()
            _, r = _compile_and_run(f'find a row\n  "{db}"\n  "t"\n  "name"\n  "Ada"\n', cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"1\nAda\nn1\n", b""))

    def _check(self, td: str, src: str) -> subprocess.CompletedProcess:
        f = Path(td) / "c.perform"
        f.write_text(src, encoding="utf-8")
        return subprocess.run([str(PERFORM), "check", str(f)], cwd=td, capture_output=True)

    def test_join_path_check_order_across_operands(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r2-join-") as td:
            cases = (
                ('join path\n  "x/.."\n  "/abs"\n', b"line 3: join path requires a relative component\n"),
                ('join path\n  "x/.."\n  ""\n', b"line 3: join path could not use the path\n"),
                ('join path\n  ""\n  "/abs"\n', b"line 2: join path could not use the path\n"),
                ('join path\n  "a"\n  ""\n', b"line 3: join path could not use the path\n"),
                ('join path\n  "/../x"\n  "a"\n', b"line 2: join path cannot use a parent component\n"),
                ('join path\n  "a"\n  "/../x"\n', b"line 3: join path requires a relative component\n"),
                ('join path\n  "a/.."\n  "b/.."\n', b"line 2: join path cannot use a parent component\n"),
            )
            for src, want in cases:
                cr = self._check(td, src)
                self.assertEqual((cr.returncode, cr.stdout, cr.stderr), (1, b"", want), src)

    def test_perform_steps_descriptions_match_contracts(self):
        rs = subprocess.run([str(PERFORM), "steps"], capture_output=True, text=True)
        self.assertEqual(rs.returncode, 0, rs.stderr)
        self.assertIn("  environment - set environment variables for a command\n", rs.stdout)
        self.assertIn("  working directory - change the working directory and return it\n", rs.stdout)
        self.assertIn("  new user id - make an unused username from given and family names\n", rs.stdout)
        for wrong in ("nested block", "in another folder", "system user account"):
            self.assertNotIn(wrong, rs.stdout)


# Exact 131-line text of §M, including its terminal LF.
REFERENCE_SHA256 = "296e707aec56c3e41800eff78f34728663b366a79139195c85030e399d0d74c1"
AGENT_REFERENCE = ROOT / "AGENT-REFERENCE.md"


class TestStageEReferencePage(unittest.TestCase):
    """§M: every example on the reference page, including prose fragments, is executed."""

    def setUp(self):
        self.page = AGENT_REFERENCE.read_text(encoding="utf-8")

    def _displayed(self, listing: str) -> None:
        self.assertIn(listing, self.page, "listing is not displayed on the reference page")

    def _build(self, td: str, name: str, listing: str) -> Path:
        src = Path(td) / f"{name}.perform"
        src.write_text(listing, encoding="utf-8")
        c = _compile_file(src, td)
        self.assertEqual(c.returncode, 0, f"{name}: {c.stderr!r}")
        return Path(td) / name

    def test_page_is_perform_help_and_cli_examples(self):
        rh = subprocess.run([str(PERFORM), "help"], capture_output=True)
        self.assertEqual(rh.returncode, 0)
        page = AGENT_REFERENCE.read_bytes()
        self.assertEqual(hashlib.sha256(page).hexdigest(), REFERENCE_SHA256)
        self.assertEqual(rh.stdout, page)
        self.assertEqual(len(self.page.splitlines()), 131)
        self._displayed("perform steps")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-cli-") as td:
            p = Path(td)
            (p / "job.perform").write_text('hand back a result\n  "ok"\n', encoding="utf-8")
            for line in ("perform check job.perform", 'perform run job.perform -- input.txt', 'perform help "same file contents"'):
                self._displayed(line + "\n")
            c = subprocess.run([str(PERFORM), "check", "job.perform"], cwd=td, capture_output=True)
            self.assertEqual((c.returncode, c.stdout, c.stderr), (0, b"", b""))
            r = subprocess.run([str(PERFORM), "run", "job.perform", "--", "input.txt"], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"ok\n", b""))
            h = subprocess.run([str(PERFORM), "help", "same file contents"], cwd=td, capture_output=True, text=True)
            self.assertEqual(h.returncode, 0, h.stderr)
            self.assertIn("require separate files", h.stdout)

    def test_help_references_resolve_to_language_headings(self):
        help_text = (ROOT / "compiler/help_data.py").read_text(encoding="utf-8")
        language = (ROOT / "LANGUAGE.md").read_text(encoding="utf-8")
        codes = set(re.findall(r"§[A-Z]\d*", help_text))
        headings = set(re.findall(r"^#+ .*\((§[A-Z]\d*)\)$", language, re.M))
        self.assertTrue(codes)
        self.assertLessEqual(codes, headings)

    def test_fields_retry_and_live_file_examples(self):
        fields, retry, edit = re.findall(r"```perform\n(.*?)```", self.page, re.S)
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "people.jsonl").write_bytes(
                b'{"name":"Ada","city":"London"}\n{"name":"Ben","city":"Sydney"}\n'
            )
            _, r = _compile_and_run(fields, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"Ada\nLondon\nBen\nSydney\n", b""))
            _, r = _compile_and_run(retry, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"ready\n", b"Upload failed\n"))
            cfg = Path(td) / "config.txt"
            cfg.write_bytes(b"port=80\ndebug=true\n")
            _, r = _compile_and_run(edit, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"port=80\ndebug=false\n", b""))
            self.assertEqual(cfg.read_bytes(), r.stdout)

    def test_displayed_match_captures(self):
        line = next(s for s in self.page.splitlines() if s.startswith("After match a pattern"))
        header, uses = line.removeprefix("After ").split(", use ")
        captures = uses.removesuffix(" for captures.").replace(" or ", ", ").split(", ")
        src = (header + '\n  whole\n  "(a)(bc)(d)"\n  "abcd"\nhand back a result\n'
               + "".join(f"  {capture}\n" for capture in captures))
        _, result = _compile_and_run(src)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, b"a\nbc\nd\n", b""))

    def test_search_pipeline_listing(self):
        listing = 'read a file\n  "app.log"\nsearch text as errors\n  "ERROR"\nkeep lines\n  from errors\n  last\n  2\n'
        self._displayed(listing)
        with tempfile.TemporaryDirectory(prefix="per47-e-m-log-") as td:
            (Path(td) / "app.log").write_text("ok\nERROR one\nERROR two\nfine\nERROR three\n", encoding="utf-8")
            exe = self._build(td, "pipe", listing)
            r = subprocess.run([str(exe)], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"ERROR two\nERROR three\n", b""))

    def test_quoting_a_name_uses_its_letters(self):
        self._displayed("Quoting a name silently uses its letters. Use the bare name for its value.\n")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-quote-") as td:
            _, bare = _compile_and_run('name a value\n  word\n  "value"\nhand back a result\n  word\n', cwd=td)
            _, quoted = _compile_and_run('name a value\n  word\n  "value"\nhand back a result\n  "word"\n', cwd=td)
            self.assertEqual((bare.returncode, bare.stdout), (0, b"value\n"))
            self.assertEqual((quoted.returncode, quoted.stdout), (0, b"word\n"))
            f = Path(td) / "u.perform"
            f.write_text("unknown data\n", encoding="utf-8")
            c = subprocess.run([str(PERFORM), "check", str(f)], cwd=td, capture_output=True)
            self.assertEqual(c.returncode, 1)
            self.assertEqual(c.stdout, b"")
            self.assertTrue(c.stderr.startswith(b"line 1: "), c.stderr)

    def test_count_of_error_lines_fragment(self):
        self._displayed('Use "count of ERROR lines" for a filter.\n')
        with tempfile.TemporaryDirectory(prefix="per47-e-m-count-") as td:
            src = 'read a file\n  "app.log"\nsearch text\n  "ERROR"\ncount\n  "count of ERROR lines"\n'
            _, r = _compile_and_run(src, cwd=td)
            self.assertNotEqual(r.returncode, 0) if not (Path(td) / "app.log").exists() else None
            (Path(td) / "app.log").write_text("ERROR a\nok\nERROR b\n", encoding="utf-8")
            _, r = _compile_and_run(src, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"2\n", b""))

    def test_config_repair_listing_both_outcomes_and_rejection(self):
        listing = (
            'choose\n  read a file as contents\n    "config.txt"\n  --- on success\n  replace text\n'
            '    from contents\n    "debug=true"\n    ---\n    "debug=false"\n  write a file\n'
            '    "config.txt"\n    last\n  --- on missing\n  hand back a result\n    "No config file"\n'
        )
        self._displayed(listing)
        with tempfile.TemporaryDirectory(prefix="per47-e-m-cfg-") as td:
            p = Path(td)
            exe = self._build(td, "cfg", listing)
            cfg = p / "config.txt"
            cfg.write_text("name=x\ndebug=true\n", encoding="utf-8")
            r = subprocess.run([str(exe)], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"", b""))
            self.assertEqual(cfg.read_text(encoding="utf-8"), "name=x\ndebug=false\n")
            cfg.unlink()
            r = subprocess.run([str(exe)], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"No config file\n", b""))
            self.assertFalse(cfg.exists())
            cfg.mkdir()
            r = subprocess.run([str(exe)], cwd=td, capture_output=True)
            self.assertEqual(r.returncode, 1)
            self.assertTrue(r.stderr.startswith(b"read a file could not read "), r.stderr)
            cfg.rmdir()

    def test_alternative_reread_keeps_in_place(self):
        self._displayed('Alternatively, read "config.txt" inside the success path directly above replace text and keep in place.\n')
        listing = (
            'choose\n  file exists\n    "config.txt"\n  ---\n  read a file\n    "config.txt"\n'
            '  replace text\n    in place\n    "debug=true"\n    ---\n    "debug=false"\n  ---\n  nothing\n'
        )
        with tempfile.TemporaryDirectory(prefix="per47-e-m-alt-") as td:
            p = Path(td)
            (p / "config.txt").write_text("debug=true\n", encoding="utf-8")
            exe = self._build(td, "alt", listing)
            r = subprocess.run([str(exe)], cwd=td, capture_output=True)
            self.assertEqual((r.returncode, r.stderr), (0, b""), r.stderr)
            self.assertEqual((p / "config.txt").read_text(encoding="utf-8"), "debug=false\n")

    def test_split_join_two_values_and_repeat_collect(self):
        self._displayed("repeat as report collects unwritten final results. Use split and join lines\n")
        self._displayed("with two values to collect two lines. A hand-back prints instead.\n")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-rep-") as td:
            (Path(td) / "lines.txt").write_text("a\nb\n", encoding="utf-8")
            src = (
                'read a file\n  "lines.txt"\nname a value\n  items\nrepeat as report\n  items\n'
                '  split and join lines\n    this item\n    ":"\n    "!"\nhand back a result\n  report\n'
            )
            two = src.replace('    ":"\n', '')
            _, pair = _compile_and_run(two, cwd=td)
            self.assertEqual((pair.returncode, pair.stdout, pair.stderr), (0, b"a\n!\nb\n!\n", b""))
            _, r = _compile_and_run(src, cwd=td)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, b"a\n:\n!\nb\n:\n!\n")
            src2 = 'read a file\n  "lines.txt"\nrepeat\n  last\n  hand back a result\n    this item\n'
            _, r2 = _compile_and_run(src2, cwd=td)
            self.assertEqual((r2.returncode, r2.stdout), (0, b"a\nb\n"))

    def test_name_a_value_accumulator_seed(self):
        self._displayed("name a value takes a name to save last, or a name then a value to append.\n")
        self._displayed('Seed an accumulator before repeat with its name then "". Pass locals expire.\n')
        with tempfile.TemporaryDirectory(prefix="per47-e-m-acc-") as td:
            (Path(td) / "lines.txt").write_text("a\nb\n", encoding="utf-8")
            src = (
                'name a value\n  acc\n  ""\nread a file\n  "lines.txt"\nname a value\n  items\n'
                'repeat\n  items\n  name a value\n    acc\n    this item\nhand back a result\n  acc\n'
            )
            _, r = _compile_and_run(src, cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"a\nb\n", b""))
            _, r2 = _compile_and_run('hand back a result\n  "v"\nname a value\n  saved\nhand back a result\n  saved\n', cwd=td)
            self.assertEqual((r2.returncode, r2.stdout), (0, b"v\nv\n"))

    def test_retry_restores_values_and_command_status(self):
        self._displayed("retry a step restores values and names after failure. External effects remain.\n")
        self._displayed("A choose test of command status holds for exit 0 and handles the live status.\n")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-retry-") as td:
            p = Path(td)
            src = (
                'name a value\n  n\n  "before"\nretry a step\n  2\n  do several in order and stop at the first failure\n'
                '    name a value\n      n\n      "during"\n    run a command\n      "touch"\n      "effect"\n'
                '    fail with a short message\n      "boom"\nhand back a result\n  n\n'
            )
            _, r = _compile_and_run(src, cwd=td)
            self.assertEqual(r.stdout, b"before\n", r.stderr)
            self.assertTrue((p / "effect").exists())
            _, ok = _compile_and_run('run a command\n  "true"\nchoose\n  command status\n  ---\n  hand back a result\n    "zero"\n  ---\n  hand back a result\n    "nonzero"\n', cwd=td)
            _, bad = _compile_and_run('run a command\n  "false"\nchoose\n  command status\n  ---\n  hand back a result\n    "zero"\n  ---\n  hand back a result\n    "nonzero"\n', cwd=td)
            self.assertEqual((ok.returncode, ok.stdout), (0, b"zero\n"))
            self.assertEqual(bad.stdout, b"nonzero\n")

    def test_fail_with_several_lines(self):
        self._displayed("fail with a short message accepts several lines. Unhandled failures exit 1.\n")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-fail-") as td:
            _, r = _compile_and_run('fail with a short message\n  "first"\n  "second"\n', cwd=td)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (1, b"", b"first\nsecond\n"))

    def test_choice_forms_and_file_exists(self):
        self._displayed("choose takes a test, then --- for true and --- for false. Use nothing to skip.\n")
        self._displayed("file exists returns false for a missing file or link. Handle errors separately.\n")
        with tempfile.TemporaryDirectory(prefix="per47-e-m-choose-") as td:
            p = Path(td)
            (p / "here.txt").write_text("", encoding="utf-8")
            (p / "link").symlink_to("nowhere")
            src = 'choose\n  file exists\n    "{}"\n  ---\n  hand back a result\n    "present"\n  ---\n  nothing\n'
            _, a = _compile_and_run(src.format("here.txt"), cwd=td)
            _, b = _compile_and_run(src.format("absent.txt"), cwd=td)
            _, c = _compile_and_run(src.format("link"), cwd=td)
            self.assertEqual((a.returncode, a.stdout), (0, b"present\n"))
            self.assertEqual((b.returncode, b.stdout), (0, b""))
            self.assertEqual((c.returncode, c.stdout), (0, b""))


_MALLOC_SHIM = None


def _get_malloc_shim() -> Path:
    """LD_PRELOAD shim: fail malloc/realloc of one exact size while a trigger file exists."""
    global _MALLOC_SHIM
    if _MALLOC_SHIM is not None and _MALLOC_SHIM.exists():
        return _MALLOC_SHIM
    d = tempfile.mkdtemp(prefix="per47-e-malloc-")
    src = Path(d) / "fail_malloc.c"
    so = Path(d) / "fail_malloc.so"
    src.write_text(
        r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stddef.h>
#include <stdlib.h>
#include <unistd.h>

static int should_fail(size_t size) {
    const char *trigger = getenv("PERFORM_FAIL_TRIGGER");
    const char *want = getenv("PERFORM_FAIL_SIZE");
    if (!trigger || !want || access(trigger, F_OK) != 0) return 0;
    return size == (size_t)strtoul(want, NULL, 10);
}

void *malloc(size_t size) {
    static void *(*real)(size_t) = NULL;
    if (!real) real = dlsym(RTLD_NEXT, "malloc");
    if (should_fail(size)) return NULL;
    return real(size);
}

void *realloc(void *ptr, size_t size) {
    static void *(*real)(void *, size_t) = NULL;
    if (!real) real = dlsym(RTLD_NEXT, "realloc");
    if (should_fail(size)) return NULL;
    return real(ptr, size);
}
""",
        encoding="utf-8",
    )
    r = subprocess.run(["clang", "-shared", "-fPIC", str(src), "-o", str(so), "-ldl"], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"malloc shim compile failed: {r.stderr}")
    _MALLOC_SHIM = so
    return so


class TestStageERound3Regressions(unittest.TestCase):
    """Round 3 audit regressions."""

    def _oom_env(self, p: Path, trigger: Path) -> dict:
        fbin = p / "fbin"
        fbin.mkdir(exist_ok=True)
        fs = fbin / "sqlite3"
        fs.write_text(
            '#!/bin/sh\n'
            'tmp=$(mktemp)\n'
            'cat > "$tmp"\n'
            '/usr/bin/sqlite3 "$@" < "$tmp"\n'
            'rc=$?\n'
            f'if grep -q "COMMIT;" "$tmp"; then : > "{trigger}"; fi\n'
            'rm -f "$tmp"\n'
            'exit $rc\n',
            encoding="utf-8",
        )
        fs.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{fbin}:{env['PATH']}"
        env["LD_PRELOAD"] = str(_get_malloc_shim())
        env["PERFORM_FAIL_TRIGGER"] = str(trigger)
        env["PERFORM_FAIL_SIZE"] = "3"  # id "2" + LF + NUL
        return env

    def test_post_commit_id_oom_fallback_then_later_row_step(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r3-oom-") as td:
            p = Path(td)
            db = p / "live.db"
            _, r0 = _compile_and_run(
                f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n'
                f'find a row as found\n  "{db}"\n  "t"\n  "k"\n  "x"\nhand back a result\n  found\n',
                cwd=td,
            )
            self.assertEqual(r0.returncode, 0, r0.stderr)
            trigger = p / "armed"
            env = self._oom_env(p, trigger)
            src = (
                f'save a row as saved\n  "{db}"\n  "t"\n  "k"\n  "x"\n'
                'hand back a result\n  saved\n'
                f'find a row as found\n  "{db}"\n  "t"\n  "k"\n  "x"\n'
                'hand back a result\n  found\n'
            )
            sp = p / "oom.perform"
            sp.write_text(src, encoding="utf-8")
            self.assertEqual(_compile_file(sp, td).returncode, 0)
            r = subprocess.run([str(p / "oom")], cwd=td, env=env, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stderr, b"")
            self.assertEqual(r.stdout, b"2\nx\n", r.stdout)
            self.assertEqual(_rows(db), [(1, "seed"), (2, "x")])

    def test_post_commit_id_oom_fallback_then_retry_restore(self):
        with tempfile.TemporaryDirectory(prefix="per47-e-r3-oomr-") as td:
            p = Path(td)
            db = p / "live.db"
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            trigger = p / "armed"
            env = self._oom_env(p, trigger)
            src = (
                'retry a step\n  2\n  do several in order and stop at the first failure\n'
                f'    save a row as saved\n      "{db}"\n      "t"\n      "k"\n      "x"\n'
                '    fail with a short message\n      "boom"\n'
            )
            sp = p / "oomr.perform"
            sp.write_text(src, encoding="utf-8")
            self.assertEqual(_compile_file(sp, td).returncode, 0)
            r = subprocess.run([str(p / "oomr")], cwd=td, env=env, capture_output=True)
            self.assertNotIn(b"invalid pointer", r.stderr)
            self.assertEqual(r.returncode, 1, r.stderr)
            rows = _rows(db)
            self.assertGreaterEqual(len(rows), 2)
            self.assertEqual(rows[0], (1, "seed"))


class TestStageERound4Regressions(unittest.TestCase):
    """Round 4 audit regression: two §G4 id fallbacks with another step between."""

    def test_second_post_commit_id_oom_fallback_publishes_empty(self):
        helper = TestStageERound3Regressions("_oom_env")
        with tempfile.TemporaryDirectory(prefix="per47-e-r4-oom2-") as td:
            p = Path(td)
            db = p / "live.db"
            (p / "hello.txt").write_text("hello\n", encoding="utf-8")
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            trigger = p / "armed"
            env = helper._oom_env(p, trigger)
            src = (
                f'save a row as a\n  "{db}"\n  "t"\n  "k"\n  "x"\n'
                'hand back a result\n  a\n'
                'read a file\n  "hello.txt"\n'
                f'save a row as b\n  "{db}"\n  "t"\n  "k"\n  "y"\n'
                'hand back a result\n  b\n'
            )
            sp = p / "oom2.perform"
            sp.write_text(src, encoding="utf-8")
            self.assertEqual(_compile_file(sp, td).returncode, 0)
            plain = subprocess.run([str(p / "oom2")], cwd=td, capture_output=True)
            self.assertEqual((plain.returncode, plain.stdout), (0, b"2\n3\n"), plain.stderr)
            db.unlink()
            _, r0 = _compile_and_run(f'save a row\n  "{db}"\n  "t"\n  "k"\n  "seed"\n', cwd=td)
            self.assertEqual(r0.returncode, 0, r0.stderr)
            r = subprocess.run([str(p / "oom2")], cwd=td, env=env, capture_output=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stderr, b"")
            self.assertEqual(r.stdout, b"", r.stdout)
            self.assertEqual(_rows(db), [(1, "seed"), (2, "x"), (3, "y")])


if __name__ == "__main__":
    unittest.main()

