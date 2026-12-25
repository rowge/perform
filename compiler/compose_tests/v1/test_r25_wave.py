#!/usr/bin/env python3
"""R25 regression suite covering R25-1 through R25-11."""
import os
import pty
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import tarfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave  # noqa: E402


def _write_png(path: Path) -> None:
    import struct, zlib

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", idat)
        + chunk(b"IEND", b"")
    )


def _write_pdf(path: Path, text: str) -> None:
    esc = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({esc}) Tj ET\n".encode("latin-1")
    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"endstream\nendobj\n"
        ),
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(out))
        out.extend(obj)
    xref = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode(
            "ascii"
        )
    )
    path.write_bytes(bytes(out))


def _wait_file(path: Path, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.stat().st_size > 0:
            return
        time.sleep(0.02)
    raise AssertionError(f"timed out waiting for non-empty {path}")


def _pid_alive(pid: int) -> bool:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return stat[stat.rfind(")") + 2] != "Z"


def _read_pids(*files: Path) -> list[int]:
    pids = []
    for f in files:
        if f.exists():
            txt = f.read_text(encoding="utf-8").strip()
            if txt.isdigit():
                pids.append(int(txt))
    return pids


def _kill_leftovers(pids: list[int]) -> None:
    for pid in pids:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


class TestR25Wave(test_d.StageDTestBase):
    setUp = test_r17_wave.TestR17Wave.setUp
    prepare = test_r17_wave.TestR17Wave.prepare
    run_src = test_r17_wave.TestR17Wave.run_src

    def _run_on_pty(self, exe: list[str], send_after: bytes | None = None,
                    send_sig: int | None = None, timeout: float = 5.0):
        pid, master_fd = pty.fork()
        if pid == 0:
            try:
                os.execv(exe[0], exe)
            except OSError:
                os._exit(127)
        buf = bytearray()
        sent = False
        start = time.monotonic()
        status = None
        try:
            while time.monotonic() - start < timeout:
                if not sent and (time.monotonic() - start) >= 0.35:
                    if send_after is not None:
                        os.write(master_fd, send_after)
                    if send_sig is not None:
                        os.kill(pid, send_sig)
                    sent = True
                rlist, _, _ = select.select([master_fd], [], [], 0.05)
                if rlist:
                    try:
                        chunk = os.read(master_fd, 4096)
                        if chunk:
                            buf.extend(chunk)
                    except OSError:
                        pass
                got, st = os.waitpid(pid, os.WNOHANG)
                if got == pid:
                    status = st
                    break
            if status is None:
                os.kill(pid, signal.SIGKILL)
                _, status = os.waitpid(pid, 0)
                raise AssertionError(f"PTY command hung after {timeout}s; output={bytes(buf)!r}")
        finally:
            try:
                os.close(master_fd)
            except OSError:
                pass
        return status, bytes(buf)

    # R25-1: run a command inherits foreground controlling terminal process group
    def test_01_r25_1_pty_run_command_and_sigterm(self):
        cmd_head = self.prepare('run a command\n  "head"\n  "-n"\n  "1"\n')
        st, out = self._run_on_pty(cmd_head, send_after=b"typed-line\n", timeout=5.0)
        self.assertTrue(os.WIFEXITED(st), st)
        self.assertEqual(os.WEXITSTATUS(st), 0, out)
        self.assertIn(b"typed-line", out)

        cmd_stty = self.prepare('run a command\n  "stty"\n  "sane"\nhand back a result\n  "done"\n')
        st, out = self._run_on_pty(cmd_stty, timeout=5.0)
        self.assertTrue(os.WIFEXITED(st), st)
        self.assertEqual(os.WEXITSTATUS(st), 0, out)
        self.assertIn(b"done", out)

        # Direct SIGTERM to a PTY-attached Perform kills the tty-shared child cleanly.
        pidf = self.base / "pty_sleep.pid"
        cmd_sig = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ > {pidf}; exec sleep 20"\n'
        )
        pid, master_fd = pty.fork()
        if pid == 0:
            os.execv(cmd_sig[0], cmd_sig)
        pids = []
        try:
            _wait_file(pidf, timeout=5.0)
            pids = _read_pids(pidf)
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5.0
            status = None
            while time.monotonic() < deadline:
                got, st = os.waitpid(pid, os.WNOHANG)
                if got == pid:
                    status = st
                    break
                time.sleep(0.02)
            self.assertIsNotNone(status)
            self.assertTrue(os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGTERM)
            time.sleep(0.15)
            self.assertEqual([p for p in pids if _pid_alive(p)], [])
        finally:
            _kill_leftovers(pids)
            try:
                os.close(master_fd)
            except OSError:
                pass

    # R25-2: started command inside do several at once (and nested) dies on termination signals
    def test_02_r25_2_worker_started_command_killed_on_signals(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
            for nested in (False, True):
                with self.subTest(sig=sig.name, nested=nested):
                    tag = f"{sig.name}_{int(nested)}"
                    lp = self.base / f"lead_{tag}.pid"
                    cp = self.base / f"child_{tag}.pid"
                    helper = (
                        f"sleep 30 & echo $! > {cp}; echo $$ > {lp}; wait"
                    )
                    inner = (
                        f'start a command and leave it running\n  "/bin/sh"\n  "-c"\n  "{helper}"\n'
                        f'wait\n  10\n'
                    )
                    if nested:
                        indented = "\n".join("        " + ln for ln in inner.splitlines())
                        src = (
                            f'do several at once\n  1\n  repeat\n    "x"\n'
                            f'    do several at once\n      1\n      repeat\n        "y"\n{indented}\n'
                        )
                    else:
                        indented = "\n".join("    " + ln for ln in inner.splitlines())
                        src = f'do several at once\n  1\n  repeat\n    "x"\n{indented}\n'
                    cmd = self.prepare(src)
                    proc = subprocess.Popen(
                        cmd, cwd=self.base, env=self.env,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        start_new_session=True,
                    )
                    pids = []
                    try:
                        _wait_file(lp, timeout=5.0)
                        _wait_file(cp, timeout=5.0)
                        pids = _read_pids(lp, cp)
                        self.assertEqual(len(pids), 2)
                        os.kill(proc.pid, sig)
                        proc.wait(timeout=5.0)
                        time.sleep(0.2)
                        alive = [p for p in pids if _pid_alive(p)]
                        self.assertEqual(alive, [], f"{tag} left alive PIDs: {alive}")
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=5.0)
                        proc.stdout.close()
                        proc.stderr.close()
                        _kill_leftovers(pids)

    # R25-3: deep nesting fails cleanly with line N:, no traceback, removes stale binary
    def test_03_r25_3_deep_nesting_no_traceback_drops_stale(self):
        good = self.base / "deep.perform"
        good.write_text('hand back a result\n  "hi"\n', encoding="utf-8")
        exe = self.base / "deep"
        b = subprocess.run(
            [sys.executable, str(ROOT / "perform"), "build", str(good)],
            cwd=self.base, capture_output=True, text=True,
        )
        self.assertEqual(b.returncode, 0, b.stderr)
        self.assertTrue(exe.exists())

        def make_choose(n: int) -> str:
            lines = []
            for i in range(n):
                lines.append("  " * i + "choose")
                lines.append("  " * (i + 1) + '"yes"')
                lines.append("  " * (i + 1) + "---")
            lines.append("  " * n + "hand back a result")
            lines.append("  " * (n + 1) + '"ok"')
            for i in range(n - 1, -1, -1):
                lines.append("  " * (i + 1) + "---")
                lines.append("  " * (i + 1) + "nothing")
            return "\n".join(lines) + "\n"

        cases = [
            ("choose250", make_choose(250)),
            ("choose331", make_choose(331)),
            (
                "blocks1500",
                "\n".join(
                    "  " * i + "do several in order and stop at the first failure"
                    for i in range(1500)
                )
                + "\n"
                + "  " * 1500
                + 'hand back a result\n'
                + "  " * 1501
                + '"ok"\n',
            ),
        ]
        for label, src in cases:
            with self.subTest(case=label):
                # Ensure a fresh stale binary exists before each build.
                good.write_text('hand back a result\n  "hi"\n', encoding="utf-8")
                rb = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "build", str(good)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(rb.returncode, 0, rb.stderr)
                self.assertTrue(exe.exists())

                good.write_text(src, encoding="utf-8")
                chk = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "check", str(good)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(chk.returncode, 1, chk.stderr)
                self.assertIn("line ", chk.stderr)
                self.assertNotIn("Traceback", chk.stderr)
                self.assertNotIn("RecursionError", chk.stderr)

                bld = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "build", str(good)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(bld.returncode, 1, bld.stderr)
                self.assertIn("line ", bld.stderr)
                self.assertNotIn("Traceback", bld.stderr)
                self.assertNotIn("RecursionError", bld.stderr)
                self.assertFalse(exe.exists(), f"stale binary kept for {label}")

    # R25-4: write a table append skips leading CRLF blank record
    def test_04_r25_4_write_table_append_leading_crlf_blank(self):
        csv = self.base / "crlf.csv"
        initial = b"\r\nname,age\nAda,36\n"
        csv.write_bytes(initial)

        r1 = self.run_src(f'write a table\n  "{csv}"\n  "ONLYONE"\n')
        self.assertNotEqual(r1.returncode, 0)
        self.assertEqual(csv.read_bytes(), initial)

        r2 = self.run_src(f'write a table\n  "{csv}"\n  "Grace"\n  "85"\n')
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(csv.read_bytes(), initial + b"Grace,85\n")

        rr = self.run_src(f'read a table\n  "{csv}"\n')
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertEqual(rr.stdout, b"Ada,36\nGrace,85\n")

        bare = self.base / "bare_crlf.csv"
        bare.write_bytes(b"\r\n")
        rb = self.run_src(f'write a table\n  "{bare}"\n  "a"\n')
        self.assertNotEqual(rb.returncode, 0)
        self.assertIn(b"could not read ", rb.stderr)

        cr_hdr = self.base / "cr_hdr.csv"
        cr_hdr.write_bytes(b"a\r\n")
        rc = self.run_src(f'write a table\n  "{cr_hdr}"\n  "x"\n')
        self.assertEqual(rc.returncode, 0, rc.stderr)

    # R25-5: read the text of a PDF supports dash-prefixed filenames (-v, -layout)
    def test_05_r25_5_pdf_dash_filenames(self):
        for fname, text in (("-v", "Hello PDF"), ("-layout", "LayoutName")):
            pdf = self.base / fname
            _write_pdf(pdf, text)
            for with_pages in (False, True):
                with self.subTest(fname=fname, with_pages=with_pages):
                    if with_pages:
                        src = f'read the text of a PDF\n  "{pdf}"\n  1\n  1\n'
                    else:
                        src = f'read the text of a PDF\n  "{pdf}"\n'
                    r = self.run_src(src)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertIn(text.encode("ascii"), r.stdout)

    # R25-6 / R25-7 / R25-8 / R25-9: staging temps & dirs cleaned on SIGINT
    def _check_sigint_clean(self, name, src, ready_pid: Path, env, check_leftovers):
        with self.subTest(case=name):
            cmd = self.prepare(src)
            proc = subprocess.Popen(
                cmd, cwd=self.base, env=env,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                start_new_session=True,
            )
            pids = []
            try:
                _wait_file(ready_pid, timeout=5.0)
                pids = _read_pids(ready_pid)
                os.kill(proc.pid, signal.SIGINT)
                proc.wait(timeout=5.0)
                time.sleep(0.2)
                alive = [p for p in pids if _pid_alive(p)]
                self.assertEqual(alive, [], f"{name} left alive stub PIDs: {alive}")
                left = check_leftovers()
                self.assertEqual(left, [], f"{name} left staging files/dirs: {left}")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5.0)
                proc.stdout.close()
                proc.stderr.close()
                _kill_leftovers(pids)

    def test_06_r25_6_7_8_9_staging_cleanup_on_sigint(self):
        # R25-6: member zip
        zsrc = self.base / "zsrc"
        zsrc.mkdir()
        (zsrc / "a.txt").write_text("hi")
        zout = self.base / "zout"
        zout.mkdir()
        tbin = self.base / "tbin"
        tbin.mkdir()
        tpid = self.base / "tar.pid"
        (tbin / "tar").write_text(f'#!/bin/sh\necho $$ > "{tpid}"\nexec sleep 20\n')
        (tbin / "tar").chmod(0o755)
        self._check_sigint_clean(
            "member_zip",
            f'do several at once\n  1\n  repeat\n    "x"\n    zip and unzip\n      zip\n      "{zsrc}"\n      "{zout / "out.tgz"}"\n',
            tpid,
            dict(self.env, PATH=f"{tbin}:{self.env['PATH']}"),
            lambda: sorted(zout.glob(".perform-zip-*")),
        )

        # SQLite stub for R25-7, R25-8, and R25-9 missing-db sibling
        sqbin = self.base / "sqbin"
        sqbin.mkdir()
        spid = self.base / "sqlite.pid"
        (sqbin / "sqlite3").write_text(f'#!/bin/sh\necho $$ > "{spid}"\nexec sleep 20\n')
        (sqbin / "sqlite3").chmod(0o755)
        sqenv = dict(self.env, PATH=f"{sqbin}:{self.env['PATH']}")

        # R25-7: member save a row (existing db)
        db_exist = self.base / "exist.db"
        conn = sqlite3.connect(db_exist)
        conn.execute("CREATE TABLE items (name TEXT)")
        conn.commit()
        conn.close()
        before_sql = set(Path("/tmp").glob("perform-sql-*"))
        self._check_sigint_clean(
            "member_save_existing",
            f'do several at once\n  1\n  repeat\n    "x"\n    save a row\n      "{db_exist}"\n      "items"\n      "name"\n      "x"\n',
            spid,
            sqenv,
            lambda: sorted(set(Path("/tmp").glob("perform-sql-*")) - before_sql),
        )

        # R25-7 + R25-9: member save a row (missing db) -> no sql temp AND no .perform-db-* sibling
        db_dir = self.base / "dbdir"
        db_dir.mkdir()
        if spid.exists():
            spid.unlink()
        before_sql = set(Path("/tmp").glob("perform-sql-*"))
        self._check_sigint_clean(
            "member_save_missing",
            f'do several at once\n  1\n  repeat\n    "x"\n    save a row\n      "{db_dir / "new.db"}"\n      "items"\n      "name"\n      "x"\n',
            spid,
            sqenv,
            lambda: (
                sorted(set(Path("/tmp").glob("perform-sql-*")) - before_sql)
                + sorted(db_dir.glob(".perform-db-*"))
            ),
        )

        # R25-9: parent save a row (missing db) -> no sql temp AND no .perform-db-* sibling
        if spid.exists():
            spid.unlink()
        before_sql = set(Path("/tmp").glob("perform-sql-*"))
        self._check_sigint_clean(
            "parent_save_missing",
            f'save a row\n  "{db_dir / "new2.db"}"\n  "items"\n  "name"\n  "x"\n',
            spid,
            sqenv,
            lambda: (
                sorted(set(Path("/tmp").glob("perform-sql-*")) - before_sql)
                + sorted(db_dir.glob(".perform-db-*"))
            ),
        )

        # R25-8: find a row -> no /tmp/perform-sql-*
        if spid.exists():
            spid.unlink()
        before_sql = set(Path("/tmp").glob("perform-sql-*"))
        self._check_sigint_clean(
            "find_row",
            f'find a row\n  "{db_exist}"\n  "items"\n  "name"\n  "x"\n',
            spid,
            sqenv,
            lambda: sorted(set(Path("/tmp").glob("perform-sql-*")) - before_sql),
        )

        # R25-9: download -> no .perform-dl-*
        dl_dir = self.base / "dldir"
        dl_dir.mkdir()
        cbin = self.base / "cbin"
        cbin.mkdir()
        cpid = self.base / "curl.pid"
        (cbin / "curl").write_text(f'#!/bin/sh\necho $$ > "{cpid}"\nexec sleep 20\n')
        (cbin / "curl").chmod(0o755)
        self._check_sigint_clean(
            "download",
            f'download to a file\n  "http://127.0.0.1:9/x"\n  "{dl_dir / "out.bin"}"\n  10\n',
            cpid,
            dict(self.env, PATH=f"{cbin}:{self.env['PATH']}"),
            lambda: sorted(dl_dir.glob(".perform-dl-*")),
        )

        # R25-9: resize -> no .perform-img-* and no .perform-img-dir-* (even non-empty!)
        img_in = self.base / "in.png"
        _write_png(img_in)
        img_dir = self.base / "imgdir"
        img_dir.mkdir()
        mbin = self.base / "mbin"
        mbin.mkdir()
        mpid = self.base / "magick.pid"
        (mbin / "magick").write_text(
            f'#!/bin/sh\n'
            f'for last; do :; done\n'
            f'mkdir -p "$(dirname "$last")/sub"\n'
            f'echo tmp > "$(dirname "$last")/sub/part.tmp"\n'
            f'echo $$ > "{mpid}"\n'
            f'exec sleep 20\n'
        )
        (mbin / "magick").chmod(0o755)
        self._check_sigint_clean(
            "resize",
            f'resize an image\n  "{img_in}"\n  "{img_dir / "out.png"}"\n  8\n  8\n',
            mpid,
            dict(self.env, PATH=f"{mbin}:{self.env['PATH']}"),
            lambda: sorted(img_dir.glob(".perform-img-*")),
        )

        # R25-9: unzip -> no /tmp/perform-unzip-* (even non-empty with nested subdir!)
        tgz = self.base / "arc.tgz"
        with tarfile.open(tgz, "w:gz") as tf:
            tf.add(zsrc / "a.txt", arcname="a.txt")
        uz_dir = self.base / "uzout"
        utbin = self.base / "utbin"
        utbin.mkdir()
        upid = self.base / "uztar.pid"
        (utbin / "tar").write_text(
            f'#!/bin/sh\n'
            f'case "$*" in\n'
            f'  *-tzf*) echo "a.txt"; exit 0 ;;\n'
            f'esac\n'
            f'prev=""; dest=""\n'
            f'for a in "$@"; do\n'
            f'  if [ "$prev" = "-C" ]; then dest="$a"; fi\n'
            f'  prev="$a"\n'
            f'done\n'
            f'mkdir -p "$dest/sub"\n'
            f'echo extracted > "$dest/sub/file.txt"\n'
            f'echo $$ > "{upid}"\n'
            f'exec sleep 20\n'
        )
        (utbin / "tar").chmod(0o755)
        before_uz = set(Path("/tmp").glob("perform-unzip-*"))
        self._check_sigint_clean(
            "unzip",
            f'zip and unzip\n  unzip\n  "{tgz}"\n  "{uz_dir}"\n',
            upid,
            dict(self.env, PATH=f"{utbin}:{self.env['PATH']}"),
            lambda: sorted(set(Path("/tmp").glob("perform-unzip-*")) - before_uz),
        )

    # R25-10: checker enforces runtime depth limits (blk64/rty64/hl256 ok; 65/65/257 fail)
    def test_07_r25_10_checker_depth_limits(self):
        def make_wrap(op: str, n: int) -> str:
            return (
                "\n".join("  " * i + op for i in range(n))
                + "\n"
                + "  " * n
                + "hand back a result\n"
                + "  " * (n + 1)
                + '"ok"\n'
            )

        for label, op, n_ok, n_bad in (
            ("blk", "do several in order and stop at the first failure", 64, 65),
            ("rty", "retry a step", 64, 65),
            ("hl", "how long something took", 256, 257),
        ):
            with self.subTest(limit=label):
                p_ok = self.base / f"{label}{n_ok}.perform"
                p_ok.write_text(make_wrap(op, n_ok), encoding="utf-8")
                chk_ok = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "check", str(p_ok)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(chk_ok.returncode, 0, chk_ok.stderr)
                run_ok = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "run", str(p_ok)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(run_ok.returncode, 0, run_ok.stderr)
                self.assertTrue(run_ok.stdout.startswith("ok\n"), run_ok.stdout)

                p_bad = self.base / f"{label}{n_bad}.perform"
                p_bad.write_text(make_wrap(op, n_bad), encoding="utf-8")
                chk_bad = subprocess.run(
                    [sys.executable, str(ROOT / "perform"), "check", str(p_bad)],
                    cwd=self.base, capture_output=True, text=True,
                )
                self.assertEqual(chk_bad.returncode, 1, chk_bad.stderr)
                self.assertIn("line ", chk_bad.stderr)
                self.assertNotIn("Traceback", chk_bad.stderr)

    # R25-11: wrong reason texts for dynamic watch interval and write a table columns LF
    def test_08_r25_11_reason_texts(self):
        wdir = self.base / "wdir25"
        wdir.mkdir()
        iv = self.base / "iv25.txt"
        iv.write_text("0\n", encoding="utf-8")
        rw = self.run_src(
            f'read a file as s\n  "{iv}"\n'
            f'watch a path\n  s\n  "{wdir}"\n  hand back a result\n    "x"\n'
        )
        self.assertEqual(rw.returncode, 1)
        self.assertEqual(rw.stderr, b"watch a path could not use positive number\n")

        keyf = self.base / "key25.txt"
        keyf.write_text("a\nb", encoding="utf-8")
        csv = self.base / "tbl25.csv"
        rt = self.run_src(
            f'read a file as k\n  "{keyf}"\n'
            f'write a table\n  columns\n  "{csv}"\n  k\n  "age"\n'
        )
        self.assertEqual(rt.returncode, 1)
        self.assertEqual(rt.stderr, f"write a table could not write {csv}\n".encode("utf-8"))
        self.assertFalse(csv.exists())


if __name__ == "__main__":
    unittest.main()

