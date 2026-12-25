#!/usr/bin/env python3
"""R15 regression tests covering all R15 bugs fixed on stage-f-wip."""
import http.server
import io
import os
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

import compile as compiler  # noqa: E402
import spec_check  # noqa: E402
from compose_tests.v1 import test_d  # noqa: E402


def make_tgz(path, entries):
    """entries: list of (arcname, bytes_or_None, mode, linkname_or_None)."""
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


class TestR15WaveRegressions(test_d.StageDTestBase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="per47-r15-")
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

    def run_src(self, src, data=b"", env=None, timeout=15, cwd=None):
        return subprocess.run(
            self.prepare(src),
            cwd=self.base if cwd is None else cwd,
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

    # --- Lane A: zip_and_unzip & download_to_a_file ---

    def test_01_unzip_into_dot_preserves_cwd(self):
        work = self.base / "cwd_target"
        work.mkdir()
        tgz = self.base / "a.tgz"
        make_tgz(tgz, [("x.txt", b"hello-dot\n", 0o644, None)])
        before_ino = work.stat().st_ino
        r = self.run_src(
            f'zip and unzip\n  unzip\n  "."\n  "{tgz}"\n'
            'read a file\n  "x.txt"\n'
            'hand back a result\n  last\n',
            cwd=work,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"hello-dot\n")
        self.assertEqual(work.stat().st_ino, before_ino)

    def test_02_unzip_into_ro_parent_and_untouched_0000(self):
        parent = self.base / "ro_parent"
        parent.mkdir()
        dest = parent / "dest"
        dest.mkdir()
        secret = dest / "untouched"
        secret.write_bytes(b"cant-read")
        secret.chmod(0o000)
        self.addCleanup(lambda: secret.exists() and secret.chmod(0o644))
        self.addCleanup(lambda: parent.exists() and parent.chmod(0o755))
        tgz = self.base / "b.tgz"
        make_tgz(tgz, [("new.txt", b"updated\n", 0o644, None)])
        parent.chmod(0o555)
        r = self.run_src(
            f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n'
        )
        parent.chmod(0o755)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((dest / "new.txt").read_bytes(), b"updated\n")
        secret.chmod(0o644)
        self.assertEqual(secret.read_bytes(), b"cant-read")

    def test_03_unzip_missing_dir_respects_umask(self):
        dest = self.base / "fresh_dir"
        tgz = self.base / "u.tgz"
        make_tgz(tgz, [("f.txt", b"ok\n", 0o644, None)])
        cmd = self.prepare(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        def set_umask():
            os.umask(0o022)
        r = subprocess.run(cmd, cwd=self.base, env=self.env,
                           capture_output=True, timeout=10, preexec_fn=set_umask)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(stat.S_IMODE(dest.stat().st_mode), 0o755)
        self.assertEqual((dest / "f.txt").read_bytes(), b"ok\n")

    def test_04_unzip_preserves_existing_destination_symlink(self):
        dest = self.base / "sym_dest"
        dest.mkdir()
        actual = dest / "actual"
        actual.write_bytes(b"OLD_CONTENT")
        link = dest / "link"
        link.symlink_to("actual")
        tgz = self.base / "sym.tgz"
        make_tgz(tgz, [("link", b"NEW_CONTENT", 0o644, None)])
        r = self.run_src(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(link.is_symlink(), "destination symlink was replaced!")
        self.assertEqual(os.readlink(link), "actual")
        self.assertEqual(actual.read_bytes(), b"NEW_CONTENT")

    def test_05_download_http_only_and_rejects_redirects(self):
        out = self.base / "dl.bin"
        out.write_bytes(b"ORIG_BYTES")
        self.write_stub("curl", """
import sys, urllib.request, urllib.error
args = sys.argv[1:]
url = args[-1]
out = args[args.index("--output") + 1]
if "--proto" in args:
    allowed = set(args[args.index("--proto") + 1].lstrip("=").split(","))
    scheme = url.split("://", 1)[0].lower()
    if scheme not in allowed:
        sys.stdout.write("000")
        sys.exit(1)
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None
opener = urllib.request.build_opener(NoRedir)
try:
    with opener.open(url, timeout=2) as resp:
        open(out, "wb").write(resp.read())
        sys.stdout.write(str(resp.status))
except urllib.error.HTTPError as e:
    sys.stdout.write(str(e.code))
    sys.exit(22)
except Exception:
    sys.stdout.write("000")
    sys.exit(1)
""")
        r_file = self.run_src(
            f'download to a file\n  "file:///etc/hostname"\n  "{out}"\n  2\n'
        )
        self.assertEqual(r_file.returncode, 1)
        self.assertIn(b"download to a file could not reach ", r_file.stderr)
        self.assertEqual(out.read_bytes(), b"ORIG_BYTES")
        r_ftp = self.run_src(
            f'download to a file\n  "ftp://127.0.0.1/x"\n  "{out}"\n  2\n'
        )
        self.assertEqual(r_ftp.returncode, 1)
        self.assertEqual(out.read_bytes(), b"ORIG_BYTES")

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path == "/redir":
                    self.send_response(301)
                    self.send_header("Location", "/ok")
                    self.end_headers()
                elif self.path == "/ok":
                    body = b"FRESH_200"
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()
            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        self.addCleanup(srv.shutdown)
        self.addCleanup(srv.server_close)

        r_301 = self.run_src(
            f'download to a file\n  "http://127.0.0.1:{port}/redir"\n  "{out}"\n  2\n'
        )
        self.assertEqual(r_301.returncode, 1)
        self.assertEqual(out.read_bytes(), b"ORIG_BYTES")
        self.assertEqual(list(self.base.glob(".perform-dl-*")), [])

        r_200 = self.run_src(
            f'download to a file\n  "http://127.0.0.1:{port}/ok"\n  "{out}"\n  2\n'
        )
        self.assertEqual(r_200.returncode, 0, r_200.stderr)
        self.assertEqual(out.read_bytes(), b"FRESH_200")

    # --- Lane B: j1_publish_temp, R15-C5 pt 2, R15-C6, sol-sec #4 ---

    def test_06_j1_publish_and_pipe_split_source_checks(self):
        cmds = (ROOT / "compiler/runtime/commands.inc").read_text(encoding="utf-8")
        # Existing targets are published with RENAME_EXCHANGE so a target swapped
        # in after the identity check is detected (sweep #2 staged-write fix).
        self.assertIn("renameat2(temp_dirfd, temp_leaf, dirfd, dst_leaf, RENAME_EXCHANGE)", cmds)
        self.assertIn("renameat2(temp_dirfd, temp_leaf, dirfd, dst_leaf, RENAME_NOREPLACE)", cmds)
        self.assertIn("if (pipe(out_pipe) != 0)", cmds)
        self.assertNotIn("if (pipe(out_pipe) != 0 || pipe(err_pipe) != 0)", cmds)
        self.assertNotIn("run a command could not use argument", cmds)

    def test_07_sigpipe_reset_in_raise_privileges_and_run_fetch(self):
        mark = self.base / "sig_pk.txt"
        pk = self.base / "pkexec"
        pk.write_text(
            "#!/bin/sh\n"
            f"awk '/^SigIgn:/ {{print $2}}' /proc/self/status > '{mark}'\n"
            "exec \"$@\"\n",
            encoding="utf-8",
        )
        pk.chmod(0o755)
        r_priv = self.run_src('raise privileges\n  "/bin/sh"\n  "-c"\n  "yes | head -n1"\n')
        self.assertEqual(r_priv.returncode, 0, r_priv.stderr)
        self.assertEqual(r_priv.stderr, b"")
        self.assertTrue(mark.exists(), "pkexec stub never ran!")
        sigign = int(mark.read_text(encoding="utf-8").strip(), 16)
        self.assertEqual(sigign & (1 << 12), 0, f"pkexec inherited SIGPIPE=SIG_IGN: 0x{sigign:x}")

        mark2 = self.base / "sig_curl.txt"
        cl = self.base / "curl"
        cl.write_text(
            "#!/bin/sh\n"
            f"awk '/^SigIgn:/ {{print $2}}' /proc/self/status > '{mark2}'\n"
            "out=''\n"
            "while [ $# -gt 0 ]; do\n"
            "  if [ \"$1\" = \"--output\" ]; then out=\"$2\"; shift 2; else shift; fi\n"
            "done\n"
            "printf ok > \"$out\"\n"
            "printf 200\n",
            encoding="utf-8",
        )
        cl.chmod(0o755)
        out = self.base / "fetched.bin"
        r_dl = self.run_src(
            f'download to a file\n  "http://127.0.0.1:9/x"\n  "{out}"\n  2\n'
        )
        self.assertEqual(r_dl.returncode, 0, r_dl.stderr)
        self.assertEqual(out.read_bytes(), b"ok")
        sigign2 = int(mark2.read_text(encoding="utf-8").strip(), 16)
        self.assertEqual(sigign2 & (1 << 12), 0, f"curl inherited SIGPIPE=SIG_IGN: 0x{sigign2:x}")

    def test_08_run_command_nul_arg_uses_spec_message(self):
        nul_file = self.base / "nul.bin"
        nul_file.write_bytes(b"a\x00b")
        r = self.run_src(
            'read a file\n  "nul.bin"\n'
            'run a command\n  "echo"\n  last\n'
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"run a command could not start echo", r.stderr)
        self.assertNotIn(b"could not use argument", r.stderr)

    # --- Lane C: retry a step FD_CLOEXEC, memfd/RO-TMPDIR, flush on exit ---

    def test_09_retry_does_not_leak_saved_err_to_grandchild(self):
        t0 = time.monotonic()
        r = self.run_src(
            'retry a step\n  2\n'
            '  run a command\n    "sh"\n    "-c"\n    "sleep 20 >/dev/null 2>&1 &"\n',
            timeout=5,
        )
        dt = time.monotonic() - t0
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(dt, 3.0, f"retry leaked stderr fd to grandchild ({dt:.2f}s)")

    def test_10_retry_works_with_unwritable_tmpdir_and_flushes_fatal_exit(self):
        ro_tmp = self.base / "ro_tmp"
        ro_tmp.mkdir()
        ro_tmp.chmod(0o555)
        self.addCleanup(lambda: ro_tmp.exists() and ro_tmp.chmod(0o755))
        env = dict(self.env, TMPDIR=str(ro_tmp))
        r = self.run_src(
            'retry a step\n  2\n'
            '  read a file\n    "does-not-exist-r15.txt"\n',
            env=env,
        )
        self.assertEqual(r.returncode, 1)
        self.assertIn(b"does-not-exist-r15.txt", r.stderr)
        self.assertNotIn(b"out of memory", r.stderr)
        rt = (ROOT / "compiler/compose_runtime.c").read_text(encoding="utf-8")
        self.assertIn("F_DUPFD_CLOEXEC", rt)
        self.assertIn("MFD_CLOEXEC", rt)
        self.assertIn("flush_active_retry_err", rt)
        self.assertNotIn("do several at once could not start a member", rt)

    # --- Lane D: FIFO read, JSON surrogates, table growth, HTTP reqline & NUL ---

    def test_11_read_file_rejects_fifo_without_hanging(self):
        fifo = self.base / "in.fifo"
        os.mkfifo(fifo)
        t0 = time.monotonic()
        r = self.run_src(f'read a file\n  "{fifo}"\n', timeout=3)
        dt = time.monotonic() - t0
        self.assertEqual(r.returncode, 1)
        self.assertLess(dt, 2.0)

    def test_12_json_rejects_lone_surrogates_accepts_pair(self):
        for bad in (r'"\uD800"', r'"\uDC00"', r'"\uD800x"', r'"\uDC00\uD800"'):
            p = self.base / "j.json"
            p.write_text(bad, encoding="utf-8")
            r = self.run_src(f'read JSON\n  "{p}"\n')
            self.assertEqual(r.returncode, 1, f"accepted lone surrogate {bad}: {r.stdout} {r.stderr}")
        ok = self.base / "ok.json"
        ok.write_text(r'"\uD83D\uDE00"', encoding="utf-8")
        r_ok = self.run_src(f'read JSON\n  "{ok}"\n')
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)

    def test_13_table_growth_multi_mb_and_cap_in_source(self):
        tbl = self.base / "big.csv"
        lines = ["name,val"] + [f"row{i:05d},value_{i:05d}_padding_0123456789abcdef" for i in range(60000)]
        tbl.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertGreater(tbl.stat().st_size, 2 * 1024 * 1024)
        r = self.run_src(
            f'read a table as rows\n  "{tbl}"\nhand back a result\n  last\n',
            timeout=10,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"row59999", r.stdout)
        tj = (ROOT / "compiler/runtime/table_json.inc").read_text(encoding="utf-8")
        self.assertIn("append_table_input", tj)
        self.assertNotIn("256ULL * 1024 * 1024", tj)
        self.assertIn("SIZE_MAX - *length", tj)
        self.assertIn("SIZE_MAX / 2", tj)

    def test_14_listen_rejects_bad_request_lines_and_header_nul_allows_body_nul(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()
        src = (
            f'listen for HTTP\n  {port}\n'
            '  GET\n  "/route"\n  hand back a result\n    "OK"\n'
            '  POST\n  "/echo"\n  hand back a result\n    last\n'
        )
        proc = subprocess.Popen(
            self.prepare(src),
            cwd=self.base, env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        def cleanup():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
            proc.stdout.close()
            proc.stderr.close()
        self.addCleanup(cleanup)

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                c = socket.create_connection(("127.0.0.1", port), timeout=0.2)
                c.close()
                break
            except OSError:
                time.sleep(0.05)

        def send_raw(payload):
            with socket.create_connection(("127.0.0.1", port), timeout=2) as sock:
                sock.sendall(payload)
                sock.settimeout(1.0)
                data = b""
                try:
                    while True:
                        chunk = sock.recv(4096)
                        if not chunk:
                            break
                        data += chunk
                except socket.timeout:
                    pass
                return data

        for bad in (
            b"GET /route\r\n\r\n",
            b"GET /route HTTP/9.9\r\nHost: x\r\n\r\n",
            b"GET /route HTTP/1.1 EXTRA\r\nHost: x\r\n\r\n",
            b"GET /route HTTP/1.1\r\nHost: x\r\nX-N: a\x00b\r\n\r\n",
            b"GET /ro\x00ute HTTP/1.1\r\nHost: x\r\n\r\n",
        ):
            resp = send_raw(bad)
            self.assertNotIn(b"200 OK", resp, f"bad request got 200 OK: {bad!r} -> {resp!r}")

        # Valid HTTP/1.1 and HTTP/1.0 still work
        r11 = send_raw(b"GET /route HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertIn(b"HTTP/1.1 200", r11)
        r10 = send_raw(b"GET /route HTTP/1.0\r\n\r\n")
        self.assertIn(b"200", r10)

        # NUL bytes inside POST body are still allowed
        body = b"ab\x00cd"
        r_body = send_raw(
            f"POST /echo HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        self.assertIn(b"200", r_body)
        self.assertTrue(r_body.endswith(body + b"\n"), r_body)

    # --- Lane E: write_binary dirfd & spec_check.py §C mutation ---

    def test_15_write_binary_uses_dirfd_and_spec_check_catches_c_mutation(self):
        cp = (ROOT / "compiler/compile.py").read_text(encoding="utf-8")
        self.assertIn("os.replace(tmp_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)", cp)
        spec = spec_check.DEFAULT_LOCKED_SPEC
        self.assertTrue(spec.exists(), f"missing locked spec: {spec}")
        text = spec.read_text(encoding="utf-8")
        mut = self.base / "mutated-spec.md"
        mut.write_text(text.replace("## C. Source grammar and layout\n",
                                    "## C. Source grammar and layout\nMUTATED_RULE\n", 1),
                       encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(ROOT / "compiler/spec_check.py"), "--strict", "--spec", str(mut)],
            cwd=ROOT, capture_output=True, text=True,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"),
        )
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("§C", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
