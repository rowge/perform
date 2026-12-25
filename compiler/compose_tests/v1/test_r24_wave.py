#!/usr/bin/env python3
"""R24 regression suite covering all 10 verified root causes."""
import os
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave, test_r20_wave, test_r21_wave  # noqa: E402


def _write_png(path: Path) -> None:
    import struct, zlib
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def _wait_file(path: Path, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for {path}")


def _pids_matching(token: str) -> list[int]:
    me = os.getpid()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        if pid == me:
            continue
        try:
            cmd = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
            stat = (entry / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if token in cmd and stat[stat.rfind(")") + 2] != "Z":
            found.append(pid)
    return found


class TestR24Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src
    unzip_src = test_r17_wave.TestR17Wave.unzip_src
    pair = test_r17_wave.TestR17Wave.pair

    # 1. R24-1 / G1-1: relative / empty PATH decoy hijacking
    def test_01_r24_1_unzip_ignores_cwd_tar(self):
        real_tar = shutil.which("tar")
        for idx, path in enumerate((".:/usr/bin:/bin", ":/usr/bin:/bin",
                                    "/usr/bin:/bin:", "::/usr/bin:/bin", ".", "")):
            with self.subTest(path=path):
                dest, archive = self.pair(f"uz_{idx}")
                marker = self.base / f"tar_marker_{idx}"
                decoy = self.base / "tar"
                decoy.write_text(f'#!/bin/sh\necho DECOY >> "{marker}"\nexec "{real_tar}" "$@"\n')
                decoy.chmod(0o755)
                r = subprocess.run(
                    self.prepare(self.unzip_src(dest, archive)),
                    cwd=self.base,
                    env=dict(self.env, PATH=path),
                    capture_output=True,
                    timeout=10,
                )
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(marker.exists(), f"cwd tar decoy ran for PATH={path!r}")
                self.assertEqual((dest / "f1.txt").read_bytes(), b"NEW_F1")

    def test_02_r24_1_zip_and_resize_ignore_cwd_decoys(self):
        real_tar = shutil.which("tar")
        real_magick = shutil.which("magick")
        src_dir = self.base / "zsrc"
        src_dir.mkdir()
        (src_dir / "a.txt").write_text("hi")
        tar_mark = self.base / "z_tar_mark"
        tar_decoy = self.base / "tar"
        tar_decoy.write_text(f'#!/bin/sh\necho DECOY >> "{tar_mark}"\nexec "{real_tar}" "$@"\n')
        tar_decoy.chmod(0o755)
        for idx, path in enumerate((".:/usr/bin:/bin", ":/usr/bin:/bin", "/usr/bin:/bin:", "")):
            with self.subTest(op="zip", path=path):
                out_tgz = self.base / f"z_{idx}.tgz"
                src = f'zip and unzip\n  zip\n  "{src_dir}"\n  "{out_tgz}"\n'
                r = subprocess.run(self.prepare(src), cwd=self.base,
                                   env=dict(self.env, PATH=path), capture_output=True, timeout=10)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(tar_mark.exists(), f"cwd tar decoy ran for zip PATH={path!r}")
        if real_magick:
            img_in = self.base / "in.png"
            _write_png(img_in)
            mg_mark = self.base / "mg_mark"
            mg_decoy = self.base / "magick"
            mg_decoy.write_text(f'#!/bin/sh\necho DECOY >> "{mg_mark}"\nexec "{real_magick}" "$@"\n')
            mg_decoy.chmod(0o755)
            for idx, path in enumerate((".:/usr/bin:/bin", ":/usr/bin:/bin", "")):
                with self.subTest(op="resize", path=path):
                    img_out = self.base / f"out_{idx}.png"
                    src = f'resize an image\n  "{img_in}"\n  "{img_out}"\n  8\n  8\n'
                    r = subprocess.run(self.prepare(src), cwd=self.base,
                                       env=dict(self.env, PATH=path), capture_output=True, timeout=10)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertFalse(mg_mark.exists(), f"cwd magick decoy ran for PATH={path!r}")

    def test_03_r24_1_existing_db_save_row_ignores_cwd_sqlite3(self):
        real_sq = shutil.which("sqlite3")
        if not real_sq:
            self.skipTest("sqlite3 unavailable")
        db = self.base / "exist.sqlite"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE items (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
        con.commit()
        con.close()
        sq_mark = self.base / "sq_mark"
        sq_decoy = self.base / "sqlite3"
        sq_decoy.write_text(f'#!/bin/sh\necho DECOY >> "{sq_mark}"\nexec "{real_sq}" "$@"\n')
        sq_decoy.chmod(0o755)
        for idx, path in enumerate((".:/usr/bin:/bin", ":/usr/bin:/bin", "")):
            with self.subTest(path=path):
                src = f'save a row\n  "{db}"\n  "items"\n  "name"\n  "v{idx}"\n'
                r = subprocess.run(self.prepare(src), cwd=self.base,
                                   env=dict(self.env, PATH=path), capture_output=True, timeout=10)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertFalse(sq_mark.exists(), f"cwd sqlite3 decoy ran for PATH={path!r}")

    # 2. R24-2: wildcard backtracking hang
    def test_04_r24_2_find_files_wildcard_no_exponential_hang(self):
        d = self.base / "globdir"
        d.mkdir()
        (d / ("a" * 40)).write_text("x")
        (d / "alpha.txt").write_text("x")
        (d / "beta.log").write_text("x")
        pat = "*a" * 20 + "b"
        t0 = time.monotonic()
        r = self.run_src(f'find files by name\n  "{d}"\n  "{pat}"\n')
        elapsed = time.monotonic() - t0
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"")
        self.assertLess(elapsed, 2.0, f"wildcard match took {elapsed:.2f}s")
        # Positive edge cases
        for p, expected in (
            ("*.txt", f"{d}/alpha.txt\n".encode()),
            ("a*a*a*a", f"{d}/{'a' * 40}\n".encode()),
            ("a*p*a.t*t", f"{d}/alpha.txt\n".encode()),
            ("***.log", f"{d}/beta.log\n".encode()),
            ("alpha.txt", f"{d}/alpha.txt\n".encode()),
            ("alpha.tx", b""),
        ):
            with self.subTest(pattern=p):
                r2 = self.run_src(f'find files by name\n  "{d}"\n  "{p}"\n')
                self.assertEqual(r2.returncode, 0, r2.stderr)
                self.assertEqual(r2.stdout, expected)

    # 3. G4-1..5: stored role 18 & 23 single-line strip + embedded-LF rejection
    def test_05_g4_stored_pattern_and_key_single_line_rules(self):
        d = self.base / "g4dir"
        d.mkdir()
        (d / "one.txt").write_text("hello")
        csv = self.base / "tbl.csv"
        csv.write_text('name,note\nAda,"say ""hi"""\n')
        cfg = self.base / "app.yaml"
        cfg.write_text("port: 8080\n")
        js = self.base / "obj.json"
        js.write_text('{"name": "Ada"}\n')
        pat_f = self.base / "pat.txt"
        key_f = self.base / "key.txt"

        # G4-1: find files by name
        pat_f.write_text("*.txt\n")
        r = self.run_src(f'read a file as p\n  "{pat_f}"\nfind files by name\n  "{d}"\n  p\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, f"{d}/one.txt\n".encode())
        pat_f.write_text("*.txt\n\n")
        r = self.run_src(f'read a file as p\n  "{pat_f}"\nfind files by name\n  "{d}"\n  p\n')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"find files by name could not use pattern", r.stderr)

        # G4-2: match a pattern
        pat_f.write_text("Ada\n")
        r = self.run_src(f'read a file as p\n  "{pat_f}"\nmatch a pattern\n  search\n  p\n  "hi Ada!"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"Ada\n")
        pat_f.write_text("Ada\n\n")
        r = self.run_src(f'read a file as p\n  "{pat_f}"\nmatch a pattern\n  search\n  p\n  "hi Ada!"\n')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"match a pattern could not use the pattern", r.stderr)

        # G4-3: read a table column
        key_f.write_text("note\n")
        r = self.run_src(
            f'read a file as k\n  "{key_f}"\nread a table\n  "{csv}"\n'
            'repeat\n  last\n  read a table\n    column\n    k\n    this item\n'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b'say "hi"\n')
        key_f.write_text("note\n\n")
        r = self.run_src(
            f'read a file as k\n  "{key_f}"\nread a table\n  "{csv}"\n'
            'repeat\n  last\n  read a table\n    column\n    k\n    this item\n'
        )
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"read a table could not use key", r.stderr)

        # G4-4: get one field
        key_f.write_text("name\n")
        r = self.run_src(f'read a file as k\n  "{key_f}"\nread JSON\n  "{js}"\nget one field\n  k\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"Ada")
        key_f.write_text("name\n\n")
        r = self.run_src(f'read a file as k\n  "{key_f}"\nread JSON\n  "{js}"\nget one field\n  k\n')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"get one field could not use key", r.stderr)

        # G4-5: read a config file
        key_f.write_text("port\n")
        r = self.run_src(f'read a file as k\n  "{key_f}"\nread a config file\n  "{cfg}"\n  k\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"8080\n")
        key_f.write_text("port\n\n")
        r = self.run_src(f'read a file as k\n  "{key_f}"\nread a config file\n  "{cfg}"\n  k\n')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"read a config file could not use key", r.stderr)

    # 4. G1-2: collect_texts leak on caught longjmp (ASan/LSan)
    def test_06_g1_2_time_format_written_caught_no_leak(self):
        harness = self.base / "asan_runner.c"
        harness.write_text(
            '#include <stdio.h>\n#include <stdlib.h>\n#include <stdint.h>\n#include <string.h>\n'
            'struct result_line { const char *text; size_t length; };\n'
            'extern void compose_program(const struct result_line *lines, size_t count, int argc, char **argv);\n'
            'int main(int argc, char **argv) {\n'
            '  FILE *f = fopen(argv[1], "rb"); if (!f) return 2;\n'
            '  fseek(f, 0, SEEK_END); long sz = ftell(f); fseek(f, 0, SEEK_SET);\n'
            '  char *buf = malloc((size_t)sz + 1); fread(buf, 1, (size_t)sz, f); fclose(f);\n'
            '  struct result_line rl = { buf, (size_t)sz };\n'
            '  compose_program(&rl, 1, argc - 1, argv + 1);\n'
            '  free(buf); return 0;\n}\n'
        )
        exe = self.base / "asan_runner"
        cc = subprocess.run(
            ["gcc", "-O1", "-g", "-fsanitize=address,leak", str(harness),
             str(ROOT / "compiler/companion.c"),
             "-lm", "-o", str(exe)],
            capture_output=True, text=True,
        )
        self.assertEqual(cc.returncode, 0, cc.stderr)
        cases = (
            ("time", 'read a file as z\n  "{val}"\nchoose\n  do several in order and stop at the first failure\n    current time\n      z\n  --- on success\n  hand back a result\n    "ok"\n  --- on error\n  hand back a result\n    "after"\n', "NoSuch/Zone\n", "current time could not read the zone NoSuch/Zone"),
            ("fmt", 'read a file as f\n  "{val}"\ncurrent time\nchoose\n  do several in order and stop at the first failure\n    format a time\n      f\n  --- on success\n  hand back a result\n    "ok"\n  --- on error\n  hand back a result\n    "after"\n', "a\nb\n", "format a time could not format the time"),
            ("writ", 'read a file as w\n  "{val}"\nchoose\n  do several in order and stop at the first failure\n    read a written time\n      w\n  --- on success\n  hand back a result\n    "ok"\n  --- on error\n  hand back a result\n    "after"\n', "not-a-time\n", "read a written time could not read not-a-time"),
        )
        allowed_plan_leaks = (" in compose_program ", " in parse_p906_step ", " in read_blob ")
        for name, tmpl, payload, expected_err in cases:
            with self.subTest(case=name):
                val = self.base / f"{name}.txt"
                val.write_text(payload)
                plan_path = self.prepare(tmpl.format(val=val))[1]
                r = subprocess.run(
                    [str(exe), plan_path],
                    cwd=self.base,
                    env=dict(self.env, ASAN_OPTIONS="detect_leaks=1:halt_on_error=1",
                             LSAN_OPTIONS="detect_leaks=1"),
                    capture_output=True, text=True, timeout=15,
                )
                self.assertEqual(r.stdout, "after\n", r.stderr)
                self.assertIn(expected_err, r.stderr)
                self.assertNotIn("collect_texts", r.stderr)
                for bad_site in ("compose_runtime.c:1745", "compose_runtime.c:1755",
                                 "compose_runtime.c:1757", "compose_runtime.c:1767"):
                    self.assertNotIn(bad_site, r.stderr)
                # Ensure no unexpected ASan error and any LSan leak is solely the
                # pre-existing compose_program P906 plan-tree allocation.
                self.assertIn(r.returncode, (0, 1), r.stderr)
                if r.returncode != 0:
                    self.assertIn("ERROR: LeakSanitizer: detected memory leaks", r.stderr)
                    for block in r.stderr.split("\n\n"):
                        if block.startswith(("Direct leak of ", "Indirect leak of ")):
                            self.assertTrue(
                                any(tag in block for tag in allowed_plan_leaks),
                                f"unexpected leak in {name}:\n{block}",
                            )
                else:
                    self.assertNotIn("ERROR: LeakSanitizer", r.stderr)

    # 5. G1-3: dynamic PDF page 0 and unordered range rejected
    def test_07_g1_3_dynamic_pdf_pages_positive_and_ordered(self):
        pdf = self.base / "doc.pdf"
        pdf.write_bytes(b"%PDF-1.4\n")
        bindir = self.base / "pdfbin"
        bindir.mkdir()
        mark = self.base / "pdf_mark"
        stub = bindir / "pdftotext"
        stub.write_text(f'#!/bin/sh\necho "$@" >> "{mark}"\necho ok\n')
        stub.chmod(0o755)
        env = dict(self.env, PATH=f"{bindir}:{self.env['PATH']}")
        f1 = self.base / "p1.txt"
        f2 = self.base / "p2.txt"
        src = (
            f'read a file as a\n  "{f1}"\nread a file as b\n  "{f2}"\n'
            f'read the text of a PDF\n  "{pdf}"\n  a\n  b\n'
        )
        for a, b, ok in (("0\n", "1\n", False), ("1\n", "0\n", False), ("00\n", "2\n", False),
                         ("3\n", "1\n", False), ("1\n", "2\n", True), ("01\n", "02\n", True)):
            with self.subTest(first=a.strip(), last=b.strip()):
                mark.unlink(missing_ok=True)
                f1.write_text(a)
                f2.write_text(b)
                r = self.run_src(src, env=env)
                self.assertEqual(r.returncode == 0, ok, r.stderr)
                self.assertEqual(mark.exists(), ok)

    # 6. G1-4: dynamic resize width/height 0 rejected
    def test_08_g1_4_dynamic_resize_positive_dimensions(self):
        img = self.base / "in.png"
        _write_png(img)
        bindir = self.base / "mgbin"
        bindir.mkdir()
        mark = self.base / "mg_stub_mark"
        stub = bindir / "magick"
        stub.write_text(f'#!/bin/sh\necho "$@" >> "{mark}"\ncp "$1" "$4"\n')
        stub.chmod(0o755)
        env = dict(self.env, PATH=f"{bindir}:{self.env['PATH']}")
        fw = self.base / "w.txt"
        fh = self.base / "h.txt"
        for idx, (w, h, ok) in enumerate((("0\n", "8\n", False), ("8\n", "0\n", False),
                                          ("00\n", "8\n", False), ("8\n", "8\n", True))):
            with self.subTest(w=w.strip(), h=h.strip()):
                mark.unlink(missing_ok=True)
                fw.write_text(w)
                fh.write_text(h)
                out = self.base / f"rsz_{idx}.png"
                src = (
                    f'read a file as w\n  "{fw}"\nread a file as h\n  "{fh}"\n'
                    f'resize an image\n  "{img}"\n  "{out}"\n  w\n  h\n'
                )
                r = self.run_src(src, env=env)
                self.assertEqual(r.returncode == 0, ok, r.stderr)
                self.assertEqual(mark.exists(), ok)

    # 7. G1-5: dynamic watch interval must be positive whole number
    def test_09_g1_5_dynamic_watch_interval_positive_whole(self):
        wdir = self.base / "wdir"
        wdir.mkdir()
        iv = self.base / "iv.txt"
        src = (
            f'read a file as s\n  "{iv}"\n'
            f'watch a path\n  s\n  "{wdir}"\n  hand back a result\n    "x"\n'
        )
        for bad in ("0.01\n", "0\n", "-1\n", "1\n\n"):
            with self.subTest(interval=bad):
                iv.write_text(bad)
                t0 = time.monotonic()
                r = subprocess.run(self.prepare(src), cwd=self.base, env=self.env,
                                   capture_output=True, timeout=5)
                self.assertNotEqual(r.returncode, 0, r.stderr)
                self.assertLess(time.monotonic() - t0, 2.0)

    # 8. G2-1: SIGINT cleans up started_pid, run_cmd, sqlite3, and staging temps (PID files)
    def test_10_g2_1_sigint_cleans_children_and_temps(self):
        def pid_alive(pid: int) -> bool:
            try:
                stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
            except OSError:
                return False
            return stat[stat.rfind(")") + 2] != "Z"

        def check_case(name, src, pidfile: Path, env=None, glob_check=None):
            with self.subTest(case=name):
                cmd = self.prepare(src)
                proc = subprocess.Popen(cmd, cwd=self.base, env=env or self.env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        start_new_session=True)
                tracked = []
                try:
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline:
                        if pidfile.exists() and pidfile.stat().st_size > 0:
                            break
                        time.sleep(0.02)
                    self.assertTrue(pidfile.exists() and pidfile.stat().st_size > 0,
                                    f"timed out waiting for {pidfile}")
                    txt = pidfile.read_text(encoding="utf-8").strip()
                    self.assertTrue(txt.isdigit(), f"bad pidfile {pidfile}: {txt!r}")
                    tracked.append(int(txt))
                    os.kill(proc.pid, signal.SIGINT)
                    proc.wait(timeout=5.0)
                    time.sleep(0.15)
                    left = [pid for pid in tracked if pid_alive(pid)]
                    self.assertEqual(left, [], f"leftover child pids for {name}: {left}")
                    if glob_check is not None:
                        self.assertEqual(glob_check(), [], f"leftover temp files for {name}")
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5.0)
                    proc.stdout.close()
                    proc.stderr.close()
                    for pid in tracked:
                        try:
                            os.kill(pid, signal.SIGKILL)
                        except OSError:
                            pass

        # start a command and leave it running
        r1 = self.base / "r_start.pid"
        check_case(
            "start",
            f'start a command and leave it running\n  "/bin/sh"\n  "-c"\n  "echo $$ > {r1}; exec sleep 15"\nwait\n  10\n',
            r1,
        )
        # run a command
        r2 = self.base / "r_run.pid"
        check_case(
            "run_cmd",
            f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ > {r2}; exec sleep 15"\n',
            r2,
        )
        # save a row (sqlite3 stub + /tmp/perform-sql-*)
        r3 = self.base / "r_sql.pid"
        sqbin = self.base / "sqbin"
        sqbin.mkdir()
        (sqbin / "sqlite3").write_text(
            f'#!/bin/sh\necho $$ > "{r3}"\nexec sleep 15\n'
        )
        (sqbin / "sqlite3").chmod(0o755)
        before_sql = set(Path("/tmp").glob("perform-sql-*"))
        check_case(
            "save_row",
            f'save a row\n  "{self.base / "sig.sqlite"}"\n  "items"\n  "name"\n  "x"\n',
            r3,
            env=dict(self.env, PATH=f"{sqbin}:{self.env['PATH']}"),
            glob_check=lambda: sorted(set(Path("/tmp").glob("perform-sql-*")) - before_sql),
        )
        # zip (tar stub + .perform-zip-*)
        r4 = self.base / "r_zip.pid"
        zsrc = self.base / "zsigsrc"
        zsrc.mkdir()
        (zsrc / "a.txt").write_text("hi")
        zout = self.base / "zsigout"
        zout.mkdir()
        tbin = self.base / "tbin"
        tbin.mkdir()
        (tbin / "tar").write_text(
            f'#!/bin/sh\necho $$ > "{r4}"\nexec sleep 15\n'
        )
        (tbin / "tar").chmod(0o755)
        check_case(
            "zip",
            f'zip and unzip\n  zip\n  "{zsrc}"\n  "{zout / "out.tgz"}"\n',
            r4,
            env=dict(self.env, PATH=f"{tbin}:{self.env['PATH']}"),
            glob_check=lambda: sorted(zout.glob(".perform-zip-*")),
        )

    # 9. G2-2: r20/r21 hooks intercept __openat_2 on -O2 -D_FORTIFY_SOURCE=2 binaries
    def test_11_g2_2_hooks_intercept_fortify2_openat2(self):
        img = self.base / "h_in.png"
        _write_png(img)
        dest = self.base / "h_dest"
        dest.mkdir()
        src_p = self.base / "rsz_fort.perform"
        src_p.write_text(f'resize an image\n  "{img}"\n  "{dest / "out.png"}"\n  8\n  8\n')
        exe = self.base / "rsz_fort"
        b = subprocess.run([sys.executable, str(ROOT / "perform"), "build", str(src_p)],
                           cwd=self.base, capture_output=True, text=True)
        self.assertEqual(b.returncode, 0, b.stderr)
        nm = subprocess.run(["nm", "-D", str(exe)], capture_output=True, text=True)
        self.assertIn("__openat_2", nm.stdout)
        # Verify r20 WORK_HOOK fires via __openat_2
        s20 = self.base / "r20.so"
        c20 = self.base / "r20.c"
        c20.write_text(test_r20_wave.WORK_HOOK)
        subprocess.run(["gcc", "-shared", "-fPIC", "-O2", "-o", str(s20), str(c20), "-ldl"], check=True)
        r20 = subprocess.run([str(exe)], cwd=self.base,
                             env=dict(self.env, LD_PRELOAD=str(s20), R20_WORK="swap"),
                             capture_output=True, timeout=10)
        victims = list(dest.glob(".perform-img-dir-*/victim.txt"))
        self.assertTrue(victims, f"r20 hook did not fire under FORTIFY_SOURCE=2: {r20.stderr}")
        self.assertNotEqual(r20.returncode, 0)
        # Verify r21 HOOK fires via __openat_2
        s21 = self.base / "r21.so"
        c21 = self.base / "r21.c"
        c21.write_text(test_r21_wave.HOOK)
        subprocess.run(["gcc", "-shared", "-fPIC", "-O2", "-o", str(s21), str(c21), "-ldl"], check=True)
        m21 = self.base / "m21"
        r21 = subprocess.run([str(exe)], cwd=self.base,
                             env=dict(self.env, LD_PRELOAD=str(s21), R21_MODE="img_open", R21_MARK=str(m21)),
                             capture_output=True, timeout=10)
        self.assertTrue(m21.exists(), f"r21 hook did not fire under FORTIFY_SOURCE=2: {r21.stderr}")
        self.assertNotEqual(r21.returncode, 0)

    # 10. C1-1: test_d.py rejects unsafe mode or symlink plan runner cache dir
    def test_12_c1_1_plan_runner_cache_rejects_unsafe_dir_and_symlink(self):
        harness = self.base / "plan_runner.c"
        src_c = "int main(void) { return 0; }\n"
        harness.write_text(src_c, encoding="utf-8")
        key = test_d._plan_runner_key(src_c)
        # Case A: world-writable cache dir with planted binary
        bad_dir = self.base / "bad_cache"
        bad_dir.mkdir(mode=0o777)
        os.chmod(bad_dir, 0o1777)
        marker = self.base / "planted_ran"
        planted = bad_dir / f"plan_runner-{key}"
        planted.write_text(f'#!/bin/sh\necho PLANTED > "{marker}"\nexit 0\n')
        planted.chmod(0o755)
        out_a = self.base / "runner_a"
        with patch.dict(os.environ, {"PERFORM_PLAN_RUNNER_CACHE": str(bad_dir)}):
            test_d._build_plan_runner(harness, out_a)
        subprocess.run([str(out_a)], capture_output=True, timeout=10)
        self.assertFalse(marker.exists(), "planted binary in 1777 cache dir was executed!")
        # Case B: symlink cache dir
        sym_target = self.base / "sym_target"
        sym_target.mkdir(mode=0o700)
        planted2 = sym_target / f"plan_runner-{key}"
        planted2.write_text(f'#!/bin/sh\necho PLANTED > "{marker}"\nexit 0\n')
        planted2.chmod(0o755)
        sym_dir = self.base / "sym_cache"
        sym_dir.symlink_to(sym_target)
        out_b = self.base / "runner_b"
        with patch.dict(os.environ, {"PERFORM_PLAN_RUNNER_CACHE": str(sym_dir)}):
            test_d._build_plan_runner(harness, out_b)
        subprocess.run([str(out_b)], capture_output=True, timeout=10)
        self.assertFalse(marker.exists(), "planted binary via symlink cache dir was executed!")


if __name__ == "__main__":
    unittest.main()

