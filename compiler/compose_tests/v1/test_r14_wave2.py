#!/usr/bin/env python3
"""R14 regression tests covering all 28 unique root causes (29 entries) plus FIFO hash."""
import http.client
import os
import resource
import shutil
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

import compile as compiler  # noqa: E402
from compose_tests.v1 import test_d  # noqa: E402


class TestR14Wave2Regressions(test_d.StageDTestBase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="per47-r14-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "job.perform"
        self.plan = self.base / "plan"
        self.env = dict(os.environ, PATH=str(self.base) + os.pathsep + os.environ["PATH"])

    def prepare(self, src):
        self.source.write_text(src, encoding="utf-8")
        rc, steps, _ = compiler.compile_bundle(self.source)
        self.assertEqual(rc, 0, src)
        self.plan.write_bytes(steps[0][1][0])
        return [self.plan_runner, self.plan]

    def run_src(self, src, data=b"", env=None, timeout=15):
        return subprocess.run(
            self.prepare(src),
            cwd=self.base,
            env=self.env if env is None else env,
            input=data,
            capture_output=True,
            timeout=timeout,
        )

    def write_stub(self, name, body):
        path = self.base / name
        path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
        path.chmod(0o755)
        return path

    # --- Lane A: paths.inc, commands.inc, processes.inc ---

    def test_01_delete_symlink_trailing_slash_keeps_target(self):
        target = self.base / "real_dir"
        target.mkdir()
        (target / "keep.txt").write_text("alive", encoding="utf-8")
        link = self.base / "dlnk"
        link.symlink_to(target)
        r = self.run_src('move, copy, or delete\n  delete\n  "dlnk/"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(link.is_symlink())
        self.assertTrue((target / "keep.txt").exists())
        self.assertEqual((target / "keep.txt").read_text(), "alive")

    def test_02_copy_symlink_trailing_slash_copies_link_not_tree(self):
        target = self.base / "real_dir"
        target.mkdir()
        (target / "keep.txt").write_text("alive", encoding="utf-8")
        link = self.base / "dlnk"
        link.symlink_to(target)
        dst = self.base / "dst"
        r = self.run_src('move, copy, or delete\n  copy\n  "dlnk/"\n  "dst"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(dst.is_symlink())
        self.assertEqual(os.readlink(dst), str(target))

    def test_03_move_symlink_trailing_slash_moves_link(self):
        target = self.base / "real_dir"
        target.mkdir()
        (target / "keep.txt").write_text("alive", encoding="utf-8")
        link = self.base / "dlnk"
        link.symlink_to(target)
        dst = self.base / "moved_lnk"
        r = self.run_src('move, copy, or delete\n  move\n  "dlnk/"\n  "moved_lnk"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(link.is_symlink())
        self.assertTrue(dst.is_symlink())
        self.assertEqual(os.readlink(dst), str(target))
        self.assertTrue((target / "keep.txt").exists())

    def test_04_command_returns_promptly_when_grandchild_holds_stdout(self):
        pidfile = self.base / "grandchild.pid"
        def _kill_grandchild():
            if pidfile.exists():
                try:
                    os.kill(int(pidfile.read_text().strip()), 9)
                except (OSError, ValueError):
                    pass
        self.addCleanup(_kill_grandchild)
        t0 = time.monotonic()
        r = self.run_src(
            f'run a command\n  "sh"\n  "-c"\n  "sleep 5 2>/dev/null & echo $! > {pidfile}; echo started"\n',
            timeout=3,
        )
        elapsed = time.monotonic() - t0
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"started\n")
        self.assertLess(elapsed, 2.0)

    def test_05_command_rejects_embedded_nul_in_arg_and_env(self):
        (self.base / "nul.bin").write_bytes(b"a\x00b")
        r_arg = self.run_src(
            'read a file\n  "nul.bin"\nrun a command\n  "printf"\n  "%s"\n  last\n'
        )
        self.assertEqual(r_arg.returncode, 1)
        self.assertEqual(r_arg.stdout, b"")
        self.assertTrue(r_arg.stderr)

        r_env = self.run_src(
            'read a file\n  "nul.bin"\nname a value\n  v\n  last\n'
            'run a command\n  "env"\n  environment\n    MYV=v\n'
        )
        self.assertEqual(r_env.returncode, 1)
        self.assertEqual(r_env.stdout, b"")
        self.assertTrue(r_env.stderr)

    # --- Lane B: services.inc ---

    def test_06_download_rejects_redirects_and_preserves_existing_file(self):
        dst = self.base / "out.bin"
        dst.write_bytes(b"ORIGINAL_BYTES")
        self.write_stub(
            "curl",
            """import sys
args = sys.argv[1:]
assert "-L" not in args and "--location" not in args, args
assert "--write-out" in args
out = args[args.index("--output") + 1]
open(out, "wb").write(b"")
url = args[-1]
code = url.rsplit("/", 1)[-1]
sys.stdout.write(code)
sys.exit(0 if code.startswith(("2", "3")) else 22)
""",
        )
        for status in ("301", "302", "307", "308", "404", "500"):
            r = self.run_src(
                f'download to a file\n  "http://127.0.0.1/{status}"\n  "out.bin"\n  1\n'
            )
            self.assertEqual(r.returncode, 1, (status, r.stdout, r.stderr))
            self.assertIn(b"download to a file could not reach ", r.stderr)
            self.assertEqual(dst.read_bytes(), b"ORIGINAL_BYTES", status)
            leftovers = [p.name for p in self.base.iterdir() if p.name.startswith(".perform-dl-")]
            self.assertEqual(leftovers, [], status)

    def test_07_http_headers_reject_crlf_and_trim_single_trailing_lf(self):
        seen_file = self.base / "curl_args.txt"
        self.write_stub(
            "curl",
            f"""import json, sys
open({str(seen_file)!r}, "w").write(json.dumps(sys.argv[1:]))
sys.stdout.write("200")
""",
        )
        (self.base / "tok_lf").write_bytes(b"secret123\n")
        (self.base / "tok_inj").write_bytes(b"v\r\nEvil: 1")
        (self.base / "tok_lfinj").write_bytes(b"v\nEvil: 1")

        r_ok = self.run_src(
            'read a file\n  "tok_lf"\nname a value\n  t\n  last\n'
            'HTTP request\n  GET\n  "http://127.0.0.1/x"\n  10\n  "Authorization"\n  t\n'
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        args = seen_file.read_text()
        self.assertIn("Authorization: secret123", args)
        self.assertNotIn("secret123\\n", args)

        for fname in ("tok_inj", "tok_lfinj"):
            seen_file.unlink(missing_ok=True)
            r_bad = self.run_src(
                f'read a file\n  "{fname}"\nname a value\n  t\n  last\n'
                'HTTP request\n  GET\n  "http://127.0.0.1/x"\n  10\n  "X-Test"\n  t\n'
            )
            self.assertEqual(r_bad.returncode, 1, (fname, r_bad.stdout, r_bad.stderr))
            self.assertFalse(seen_file.exists(), fname)

    def test_08_09_10_unzip_modes_dangling_colon_dash_and_atomic_failure(self):
        # Build archive with 0600 file + dangling symlink + subfolder
        src_dir = self.base / "src_tree"
        (src_dir / "sub").mkdir(parents=True)
        secret = src_dir / "sub" / "secret.txt"
        secret.write_text("topsecret", encoding="utf-8")
        secret.chmod(0o600)
        dangling = src_dir / "sub" / "dangling"
        dangling.symlink_to("/nonexistent/target/r14")

        arc_colon = self.base / "host:arc.tgz"
        r_zip = self.run_src('zip and unzip\n  zip\n  "src_tree"\n  "host:arc.tgz"\n')
        self.assertEqual(r_zip.returncode, 0, r_zip.stderr)
        self.assertTrue(arc_colon.exists())

        dst_dash = self.base / "-dest"
        dst_dash.mkdir()
        (dst_dash / "sub").mkdir()
        old_sec = dst_dash / "sub" / "secret.txt"
        old_sec.write_text("old", encoding="utf-8")
        old_sec.chmod(0o600)
        r_unzip = self.run_src('zip and unzip\n  unzip\n  "-dest"\n  "host:arc.tgz"\n')
        self.assertEqual(r_unzip.returncode, 0, r_unzip.stderr)
        self.assertEqual(old_sec.read_text(), "topsecret")
        self.assertEqual(stat.S_IMODE(old_sec.stat().st_mode), 0o600)
        self.assertTrue((dst_dash / "sub" / "dangling").is_symlink())
        self.assertEqual(os.readlink(dst_dash / "sub" / "dangling"), "/nonexistent/target/r14")

        # Failed unzip must leave earlier destination file untouched
        bad_arc = self.base / "bad.tgz"
        bad_arc.write_bytes(b"\x1f\x8bnot-a-valid-tar")
        r_fail = self.run_src('zip and unzip\n  unzip\n  "-dest"\n  "bad.tgz"\n')
        self.assertEqual(r_fail.returncode, 1)
        self.assertEqual(old_sec.read_text(), "topsecret")

    def test_11_sqlite_crlf_preserved(self):
        db = self.base / "crlf.db"
        (self.base / "crlf.txt").write_bytes(b"alpha\r\nbeta\n")
        r = self.run_src(
            'read a file\n  "crlf.txt"\n'
            'save a row\n  "crlf.db"\n  "notes"\n  "body"\n  last\n'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        with sqlite3.connect(db) as con:
            val = con.execute("SELECT body FROM notes").fetchone()[0]
        self.assertEqual(val, "alpha\r\nbeta\n")

    def test_12_sqlite_dqs_dml_disabled(self):
        db = self.base / "dqs.db"
        with sqlite3.connect(db) as con:
            con.execute("CREATE TABLE items(id INTEGER PRIMARY KEY, name TEXT)")
            con.execute("INSERT INTO items(name) VALUES ('keep')")
        r = self.run_src(
            'delete a row\n  "dqs.db"\n  "items"\n  "status"\n  "status"\n'
        )
        self.assertEqual(r.returncode, 1, (r.stdout, r.stderr))
        with sqlite3.connect(db) as con:
            rows = con.execute("SELECT name FROM items").fetchall()
        self.assertEqual(rows, [("keep",)])

    def test_13_14_parallel_save_a_row_missing_and_existing_db(self):
        # Missing DB: 4 parallel inserts must all succeed
        src = (
            'do several at once\n  4\n  repeat\n    "r1"\n    "r2"\n    "r3"\n    "r4"\n'
            '    save a row\n      "par.db"\n      "events"\n      "tag"\n      this item\n'
        )
        r1 = self.run_src(src)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        with sqlite3.connect(self.base / "par.db") as con:
            tags1 = sorted(row[0] for row in con.execute("SELECT tag FROM events").fetchall())
        self.assertEqual(tags1, ["r1", "r2", "r3", "r4"])

        # Existing DB: 4 more parallel inserts must all succeed (total 8)
        r2 = self.run_src(src)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        with sqlite3.connect(self.base / "par.db") as con:
            tags2 = sorted(row[0] for row in con.execute("SELECT tag FROM events").fetchall())
        self.assertEqual(Counter(tags2), {"r1": 2, "r2": 2, "r3": 2, "r4": 2})

    # --- Lane C: lines_clock_listen.inc, table_json.inc, find_values.inc ---

    def test_15_json_surrogate_pair_and_lone_surrogate(self):
        (self.base / "emoji.json").write_text('{"emoji":"\\ud83d\\ude00"}', encoding="utf-8")
        r = self.run_src('read JSON\n  "emoji.json"\nget one field\n  "emoji"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "\U0001f600".encode("utf-8"))

        (self.base / "lone.json").write_text('{"bad":"\\ud83d"}', encoding="utf-8")
        r_bad = self.run_src('read JSON\n  "lone.json"\nget one field\n  "bad"\n')
        self.assertEqual(r_bad.returncode, 1, (r_bad.stdout, r_bad.stderr))

    def test_16_17_18_listener_cloexec_chunked_large_body_large_headers(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        src = (
            f'listen for HTTP\n  {port}\n'
            '  POST\n  "/echo"\n  hand back a result\n    last\n'
            '  GET\n  "/fds"\n  run a command\n    "sh"\n    "-c"\n'
            '    "sleep 3 >/dev/null 2>&1 & echo ok"\n'
        )
        proc = subprocess.Popen(self.prepare(src), cwd=self.base, env=self.env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    c = socket.create_connection(("127.0.0.1", port), timeout=0.2)
                    c.close()
                    break
                except OSError:
                    time.sleep(0.05)

            # CLOEXEC: child sleep 3 must NOT hold client socket open
            t0 = time.monotonic()
            c = socket.create_connection(("127.0.0.1", port), timeout=2)
            c.sendall(b"GET /fds HTTP/1.1\r\nHost: x\r\n\r\n")
            data = b""
            while True:
                chunk = c.recv(4096)
                if not chunk:
                    break
                data += chunk
            c.close()
            self.assertIn(b"HTTP/1.1 200", data)
            self.assertLess(time.monotonic() - t0, 1.5)

            # Chunked POST body
            c = socket.create_connection(("127.0.0.1", port), timeout=2)
            c.sendall(
                b"POST /echo HTTP/1.1\r\nHost: x\r\n"
                b"Transfer-Encoding: chunked\r\n\r\n"
                b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
            )
            data = b""
            while True:
                chunk = c.recv(4096)
                if not chunk:
                    break
                data += chunk
            c.close()
            self.assertTrue(data.endswith(b"\r\n\r\nhello world\n"), data[-80:])

            # Large body (>64 KiB)
            big = b"Z" * 70000
            c = socket.create_connection(("127.0.0.1", port), timeout=3)
            c.sendall(f"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: {len(big)}\r\n\r\n".encode() + big)
            data = b""
            while True:
                chunk = c.recv(65536)
                if not chunk:
                    break
                data += chunk
            c.close()
            self.assertTrue(data.endswith(big + b"\n"), len(data))

            # Large headers (>8191 B)
            pad = b"a" * 9000
            c = socket.create_connection(("127.0.0.1", port), timeout=2)
            c.sendall(b"POST /echo HTTP/1.1\r\nHost: x\r\nX-Pad: " + pad + b"\r\nContent-Length: 2\r\n\r\nhi")
            data = b""
            while True:
                chunk = c.recv(4096)
                if not chunk:
                    break
                data += chunk
            c.close()
            self.assertTrue(data.endswith(b"\r\n\r\nhi\n"), data[-80:])
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3)
            proc.stdout.close()
            proc.stderr.close()

    def test_19_20_dynamic_wait_int64_and_reject_scientific(self):
        (self.base / "max64.txt").write_text("9223372036854775807\n", encoding="utf-8")
        with self.assertRaises(subprocess.TimeoutExpired):
            subprocess.run(
                self.prepare('read a file\n  "max64.txt"\nwait\n  last\n'),
                cwd=self.base, env=self.env, capture_output=True, timeout=0.4,
            )

        (self.base / "max64.txt").write_text("9223372036854775808\n", encoding="utf-8")
        r_overflow = self.run_src('read a file\n  "max64.txt"\nwait\n  last\n', timeout=2)
        self.assertEqual(r_overflow.returncode, 1)
        self.assertIn(b"wait could not pause", r_overflow.stderr)

        (self.base / "sci.txt").write_text("1e2\n", encoding="utf-8")
        r = self.run_src('read a file\n  "sci.txt"\nwait\n  last\n', timeout=2)
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"wait could not pause for 1e2", r.stderr)

    def test_21_read_json_deep_nesting(self):
        depth = 400
        (self.base / "deep.json").write_text("[" * depth + "1" + "]" * depth, encoding="utf-8")
        r = self.run_src('read JSON\n  "deep.json"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), ("[" * depth + "1" + "]" * depth).encode())

    def test_22_hash_fifo_does_not_hang(self):
        fifo = self.base / "pipe.fifo"
        os.mkfifo(fifo)
        r = self.run_src('hash\n  "pipe.fifo"\n', timeout=2)
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"hash could not read pipe.fifo", r.stderr)

    # --- Lane D: compose_runtime.c, reader/read.py ---

    def test_23_file_exists_reg_trailing_slash_vs_link_trailing_slash(self):
        (self.base / "reg.txt").write_text("x", encoding="utf-8")
        (self.base / "lnkf").symlink_to(self.base / "reg.txt")
        src_tpl = (
            'choose\n  file exists\n    "{p}"\n'
            '  ---\n  hand back a result\n    "YES"\n'
            '  ---\n  hand back a result\n    "NO"\n'
            '  --- on error\n  hand back a result\n    "ERR"\n'
        )
        r_reg = self.run_src(src_tpl.format(p="reg.txt/"))
        self.assertEqual((r_reg.returncode, r_reg.stdout, r_reg.stderr),
                         (0, b"ERR\n", b"file exists could not inspect reg.txt/\n"))
        r_lnk = self.run_src(src_tpl.format(p="lnkf/"))
        self.assertEqual((r_lnk.returncode, r_lnk.stdout, r_lnk.stderr),
                         (0, b"NO\n", b""))

    def test_25_count_of_lines_literal_term(self):
        (self.base / "data.txt").write_text("lines\nother\nlines\n", encoding="utf-8")
        r = self.run_src('read a file\n  "data.txt"\ncount\n  "count of lines"\n')
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, b"2\n", b""))

    def test_27_once_fd_exhaustion_reports_start_failure(self):
        src = (
            'do several at once\n  20\n  repeat\n'
            + "".join(f'    "{i}"\n' for i in range(20))
            + '    hand back a result\n      this item\n'
        )
        def limit_fds():
            resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
        r = subprocess.run(
            self.prepare(src), cwd=self.base, env=self.env,
            capture_output=True, timeout=10, preexec_fn=limit_fds,
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"do several at once could not wait for a member", r.stderr)

    def test_28_retry_discards_failed_attempt_stderr(self):
        cnt = self.base / "attempts"
        self.write_stub(
            "flaky",
            f"""import pathlib, sys
p = pathlib.Path({str(cnt)!r})
n = int(p.read_text()) if p.exists() else 0
n += 1
p.write_text(str(n))
if n < 3:
    sys.stderr.write(f"fail-{{n}}\\n")
    sys.exit(1)
sys.stderr.write("final-ok\\n")
sys.stdout.write("done\\n")
""",
        )
        r = self.run_src(
            'retry a step as rep\n  3\n  run a command\n    "flaky"\n'
            'choose\n  command status\n  ---\n  hand back a result\n    rep\n'
            '  ---\n  fail with a short message\n    "nope"\n'
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"done\n")
        self.assertEqual(r.stderr, b"final-ok\n")

    def test_29_closed_stdout_exits_1_not_sigpipe(self):
        src = 'read a file\n  standard input\nhand back a result\n  "hello"\n'
        cmd = self.prepare(src)
        proc = subprocess.Popen(cmd, cwd=self.base, env=self.env,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        proc.stdout.close()
        proc.stdin.close()
        proc.wait(timeout=5)
        err = proc.stderr.read()
        proc.stderr.close()
        self.assertEqual(proc.returncode, 1, (proc.returncode, err))

    def test_30_reader_rejects_tab_comment_and_tab_only_line(self):
        for bad in ("\t# comment\n", "\t\n"):
            p = self.base / "bad_tab.perform"
            p.write_text(bad + 'hand back a result\n  "ok"\n', encoding="utf-8")
            r = subprocess.run([ROOT / "perform", "check", p], capture_output=True, timeout=5)
            self.assertEqual(r.returncode, 1, repr(bad))
            self.assertIn(b"tab", r.stderr.lower(), r.stderr)


if __name__ == "__main__":
    unittest.main()
