#!/usr/bin/env python3
"""R16 regression tests covering all R16 fixes on stage-f-wip."""
import io
import os
import re
import socket
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for d in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if d not in sys.path:
        sys.path.insert(0, d)

import compile as compiler  # noqa: E402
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


def _raw_http(port, payload, read_timeout=1.5, require_close=False):
    with socket.create_connection(("127.0.0.1", port), timeout=3) as s:
        s.settimeout(read_timeout)
        s.sendall(payload)
        chunks = []
        try:
            while True:
                data = s.recv(4096)
                if not data:
                    break
                chunks.append(data)
        except socket.timeout:
            if require_close:
                raise AssertionError(f"HTTP listener left request open: {payload!r}")
        return b"".join(chunks)


def _start_http_server(test_case, src_fn):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    cmd = test_case.prepare(src_fn(port))
    proc = subprocess.Popen(
        cmd,
        cwd=test_case.base,
        env=test_case.env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    ready = False
    for _ in range(80):
        if proc.poll() is not None:
            break
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                ready = True
                break
        except OSError:
            time.sleep(0.05)
    if not ready:
        proc.terminate()
        out, err = proc.communicate(timeout=5)
        test_case.fail(f"server failed to bind port {port}: rc={proc.returncode} out={out} err={err}")
    return port, proc


class TestR16WaveRegressions(test_d.StageDTestBase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="per47-r16-")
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
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
        )

    def _is_asan_runner(self):
        return "asan" in str(self.plan_runner).lower()

    def test_01_r16_s1_unzip_rejects_dest_symlink_dir_escape(self):
        dest = self.base / "dest"
        outside = self.base / "outside"
        dest.mkdir()
        outside.mkdir()
        sym = dest / "sub"
        sym.symlink_to(outside)
        tgz = self.base / "evil.tgz"
        make_tgz(
            tgz,
            [
                ("sub", None, 0o755, None),
                ("sub/pwn.txt", b"ESCAPED", 0o644, None),
            ],
        )
        r = self.run_src(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"zip and unzip could not unpack the archive", r.stderr)
        self.assertTrue(sym.is_symlink(), "destination symlink must remain untouched")
        self.assertEqual(Path(os.readlink(sym)), outside)
        self.assertFalse((outside / "pwn.txt").exists(), "must not escape outside destination")

    def test_02_r16_t2_1_compiled_binary_mode_respects_umask(self):
        prog = self.base / "mode.perform"
        prog.write_text('hand back a result\n  "ok"\n', encoding="utf-8")
        out_bin = self.base / "mode"
        env_022 = dict(self.env)
        r1 = subprocess.run(
            [sys.executable, str(ROOT / "compiler/compile.py"), str(prog)],
            cwd=self.base,
            env=env_022,
            umask=0o022,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertEqual(stat.S_IMODE(out_bin.stat().st_mode), 0o755)

        # Rebuilding over an existing binary keeps 0755 under umask 022.
        r2 = subprocess.run(
            [sys.executable, str(ROOT / "compiler/compile.py"), str(prog)],
            cwd=self.base,
            env=env_022,
            umask=0o022,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        self.assertEqual(r2.returncode, 0, r2.stderr)
        self.assertEqual(stat.S_IMODE(out_bin.stat().st_mode), 0o755)

        # Under umask 077, binary mode must be 0700.
        r3 = subprocess.run(
            [sys.executable, str(ROOT / "compiler/compile.py"), str(prog)],
            cwd=self.base,
            env=env_022,
            umask=0o077,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=30,
        )
        self.assertEqual(r3.returncode, 0, r3.stderr)
        self.assertEqual(stat.S_IMODE(out_bin.stat().st_mode), 0o700)

    def test_03_r16_t3_2_failed_unzip_no_partial_overwrite_or_stray_dirs(self):
        dest = self.base / "dest"
        dest.mkdir()
        first = dest / "a_first.txt"
        first.write_bytes(b"OLD_A")
        (dest / "b_dir").mkdir()
        tgz = self.base / "partial.tgz"
        make_tgz(
            tgz,
            [
                ("a_first.txt", b"NEW_A", 0o644, None),
                ("new_sub", None, 0o755, None),
                ("new_sub/created.txt", b"STRAY", 0o644, None),
                ("b_dir", b"COLLIDE_DIR", 0o644, None),
            ],
        )
        r = self.run_src(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"zip and unzip could not unpack the archive", r.stderr)
        self.assertEqual(first.read_bytes(), b"OLD_A")
        self.assertFalse((dest / "new_sub").exists(), "newly created dir must be rolled back")
        leftovers = [p.name for p in dest.iterdir() if p.name.startswith(".perform-unzip-")]
        self.assertEqual(leftovers, [], f"stray temp files: {leftovers}")

    def test_04_r16_t3_2_unzip_symlink_collision_with_dir_rolls_back(self):
        dest = self.base / "dest"
        dest.mkdir()
        first = dest / "01_ok.txt"
        first.write_bytes(b"OLD_01")
        (dest / "02_link").mkdir()
        tgz = self.base / "symcollide.tgz"
        make_tgz(
            tgz,
            [
                ("01_ok.txt", b"NEW_01", 0o644, None),
                ("02_link", None, 0o777, "some_target"),
            ],
        )
        r = self.run_src(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        self.assertNotEqual(r.returncode, 0, r.stderr)
        self.assertEqual(first.read_bytes(), b"OLD_01")
        self.assertTrue((dest / "02_link").is_dir())
        leftovers = [p.name for p in dest.iterdir() if p.name.startswith(".perform-unzip-")]
        self.assertEqual(leftovers, [])

    def test_05_r16_t3_1_b5_j1_publish_temp_cleanup_and_callers(self):
        commands = (ROOT / "compiler/runtime/commands.inc").read_text(encoding="utf-8")
        self.assertIn("j1_publish_temp_at", commands)
        self.assertIn("temp_origin_dirfd", commands)
        self.assertIn("unlinkat(temp_origin_dirfd, temp_leaf, 0)", commands)
        self.assertIn("unlinkat(temp_dirfd, temp_leaf, 0)", commands)
        self.assertIn("!moved", commands)

        services = (ROOT / "compiler/runtime/services.inc").read_text(encoding="utf-8")
        # Callers must rely on j1_publish_temp's identity-safe cleanup rather than blind unlink.
        self.assertEqual(
            services.count("/* j1_publish_temp performs identity-safe cleanup on failure. */"), 3
        )
        self.assertIn("/* j1_publish_temp already performed identity-safe cleanup. */", services)

    def test_06_r16_s2_b6_flock_eintr_retry_and_close(self):
        services = (ROOT / "compiler/runtime/services.inc").read_text(encoding="utf-8")
        m = re.search(r"while\s*\(flock\(fd,\s*LOCK_EX\)\s*!=\s*0\)\s*\{[^}]*EINTR[^}]*close\(fd\)", services)
        self.assertIsNotNone(m, "symlink publish must retry flock on EINTR and close fd on error")

    def test_07_r16_t4_1_table_no_arbitrary_256mib_cap(self):
        tj = (ROOT / "compiler/runtime/table_json.inc").read_text(encoding="utf-8")
        self.assertNotIn("256ULL * 1024 * 1024", tj)
        self.assertIn("SIZE_MAX - *length", tj)
        self.assertIn("SIZE_MAX / 2", tj)
        csv_file = self.base / "rows.csv"
        lines = ["k,v"] + [f"k{i:05d},v_{i:05d}_0123456789abcdef0123456789" for i in range(60000)]
        csv_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.assertGreater(csv_file.stat().st_size, 2 * 1024 * 1024)
        r = self.run_src(f'read a table as rows\n  "{csv_file}"\nhand back a result\n  last\n', timeout=15)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b"k59999", r.stdout)

    def test_08_r16_t4_2_open_retry_err_fallback_on_eperm(self):
        rt = (ROOT / "compiler/compose_runtime.c").read_text(encoding="utf-8")
        m = re.search(r"static int open_retry_err\(void\)\s*\{([\s\S]*?)\n\}", rt)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertNotIn("ENOSYS", body)
        self.assertIn("if (fd >= 0)", body)
        self.assertIn("mkostemp(path, O_CLOEXEC)", body)
        self.assertIn("errno = saved_errno;", body)

        if self._is_asan_runner():
            return
        # Live LD_PRELOAD proof: force memfd_create to fail with EPERM.
        c_src = self.base / "deny_memfd.c"
        so = self.base / "deny_memfd.so"
        c_src.write_text(
            "#include <errno.h>\n"
            "#include <stddef.h>\n"
            "int memfd_create(const char *name, unsigned int flags) {\n"
            "    (void)name; (void)flags; errno = EPERM; return -1;\n"
            "}\n",
            encoding="utf-8",
        )
        cc = subprocess.run(
            ["gcc", "-shared", "-fPIC", "-O2", str(c_src), "-o", str(so)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self.assertEqual(cc.returncode, 0, cc.stderr)
        tmpdir = self.base / "rtmp"
        tmpdir.mkdir()
        env = dict(self.env, LD_PRELOAD=str(so), TMPDIR=str(tmpdir))
        r = self.run_src(
            'retry a step\n  2\n  run a command\n    "/bin/sh"\n    "-c"\n    "echo OK"\nhand back a result\n  last\n',
            env=env,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"OK\n")

    def test_09_r16_b2_nested_retry_flush_source_and_behavior(self):
        rt = (ROOT / "compiler/compose_runtime.c").read_text(encoding="utf-8")
        m = re.search(r"static void flush_active_retry_err\(void\)\s*\{([\s\S]*?)\n\}", rt)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("while (f != NULL)", body)
        self.assertIn("lseek(2, 0, SEEK_END)", body)
        self.assertIn("close(f->err_fd)", body)
        self.assertIn("close(f->saved_fd)", body)

        # Compile a tiny harness verifying nested unwind order (OUTER before INNER).
        if self._is_asan_runner():
            return
        harness = self.base / "flush_test.c"
        bin_path = self.base / "flush_test"
        copy_m = re.search(r"static int copy_retry_err\(int fd\)\s*\{([\s\S]*?)\n\}", rt)
        self.assertIsNotNone(copy_m)
        harness.write_text(
            "#include <errno.h>\n#include <fcntl.h>\n#include <stdio.h>\n#include <string.h>\n#include <unistd.h>\nstatic int write_all(int fd, const char *b, size_t n) { size_t off = 0; while (off < n) { ssize_t w = write(fd, b + off, n - off); if (w < 0 && errno == EINTR) continue; if (w <= 0) return -1; off += (size_t)w; } return 0; }\n"
            "struct retry_err_frame { int err_fd; int saved_fd; struct retry_err_frame *prev; };\n"
            "static struct retry_err_frame *retry_err_top = NULL;\n"
            "static pid_t retry_err_owner_pid = 0;\n"
            + copy_m.group(0) + "\n"
            + m.group(0) + "\n"
            "int main(void) {\n"
            "  int out_p[2]; if (pipe(out_p) != 0) return 2;\n"
            "  int orig_saved = fcntl(2, F_DUPFD_CLOEXEC, 3);\n"
            "  if (dup2(out_p[1], 2) < 0) return 3;\n"
            "  close(out_p[1]);\n"
            "  FILE *f_out = tmpfile(); int outer_fd = dup(fileno(f_out)); fclose(f_out);\n"
            "  FILE *f_in = tmpfile(); int inner_fd = dup(fileno(f_in)); fclose(f_in);\n"
            "  retry_err_owner_pid = getpid();\n"
            "  int saved_outer = fcntl(2, F_DUPFD_CLOEXEC, 3);\n"
            "  dup2(outer_fd, 2);\n"
            "  const char *a = \"OUTER\\n\"; if (write(2, a, strlen(a)) < 0) return 4;\n"
            "  struct retry_err_frame outer = { outer_fd, saved_outer, NULL };\n"
            "  retry_err_top = &outer;\n"
            "  int saved_inner = fcntl(2, F_DUPFD_CLOEXEC, 3);\n"
            "  dup2(inner_fd, 2);\n"
            "  const char *b = \"INNER\\n\"; if (write(2, b, strlen(b)) < 0) return 5;\n"
            "  struct retry_err_frame inner = { inner_fd, saved_inner, &outer };\n"
            "  retry_err_top = &inner;\n"
            "  flush_active_retry_err();\n"
            "  dup2(orig_saved, 2); close(orig_saved);\n"
            "  char buf[64]; ssize_t n = read(out_p[0], buf, sizeof buf - 1);\n"
            "  if (n < 0) return 6;\n  buf[n] = 0;\n"
            "  fputs(buf, stdout);\n"
            "  return 0;\n"
            "}\n",
            encoding="utf-8",
        )
        cc = subprocess.run(["gcc", "-Wall", "-Wextra", str(harness), "-o", str(bin_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        rr = subprocess.run([str(bin_path)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
        self.assertEqual(rr.returncode, 0, rr.stderr)
        self.assertEqual(rr.stdout, b"OUTER\nINNER\n")

    def test_10_r16_b3_retry_capture_failure_uses_compose_oom(self):
        rt = (ROOT / "compiler/compose_runtime.c").read_text(encoding="utf-8")
        self.assertNotIn("retry a step could not capture stderr", rt)
        idx = rt.index("int attempt_err = open_retry_err();")
        window = rt[idx:idx + 500]
        self.assertIn("compose_oom();", window)

    def test_11_r16_http_strict_crlf_ctl_htab_and_body_binary(self):
        port, proc = _start_http_server(
            self,
            lambda p: (
                f'listen for HTTP\n  {p}\n'
                '  GET\n  "/r"\n  hand back a result\n    "OK"\n'
                '  POST\n  "/e"\n  hand back a result\n    last\n'
            ),
        )
        try:
            bad_cases = [
                b"GET /r HTTP/1.1\r\nHost: x\nX-B: 1\r\n\r\n",
                b"GET /r HTTP/1.1\r\nHost: x\n\n",
                b"GET /r HTTP/1.1\r\nHost: x\r\nX-B: a\rb\r\n\r\n",
                b"GET /r HTTP/1.1\r\nHost: x\r\nX-H: a\x07b\r\n\r\n",
                b"GET /r HTTP/1.1\r\nHost: x\r\nX-H: a\x7fb\r\n\r\n",
                b"GET /r HTTP/1.1\r\nHost: x\r\nX H: 1\r\n\r\n",
                b"POST /e HTTP/1.1\r\nHost: x\r\nContent-Length: 1\r\nContent-Length: 2\r\n\r\nab",
            ]
            for raw in bad_cases:
                resp = _raw_http(port, raw, read_timeout=6.5, require_close=True)
                self.assertTrue(not resp or (resp.startswith(b"HTTP/") and
                                not resp.split(b"\r\n", 1)[0].split()[1].startswith(b"2")),
                                f"should reject {raw!r}, got {resp!r}")

            # HTAB inside header field value is allowed per RFC 9110 §5.5.
            resp_tab = _raw_http(port, b"GET /r HTTP/1.1\r\nHost: x\r\nX-H: a\tb\r\n\r\n")
            self.assertIn(b"200 OK", resp_tab, resp_tab)

            # Identical duplicate Content-Length is allowed per RFC 9112 §6.3 bullet 4.
            resp_dup = _raw_http(
                port,
                b"POST /e HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\nContent-Length: 2\r\n\r\nhi",
            )
            self.assertIn(b"200 OK", resp_dup, resp_dup)
            self.assertTrue(resp_dup.endswith(b"hi") or resp_dup.endswith(b"hi\n"), resp_dup)

            # Binary body bytes including NUL, CTL, CR, LF, DEL remain untouched.
            body = b"\x00\x07\r\n\x7fZ"
            req = (
                b"POST /e HTTP/1.1\r\nHost: x\r\n"
                + f"Content-Length: {len(body)}\r\n\r\n".encode()
                + body
            )
            resp_bin = _raw_http(port, req)
            self.assertIn(b"200 OK", resp_bin, resp_bin)
            self.assertTrue(resp_bin.endswith(body) or resp_bin.endswith(body + b"\n"), resp_bin)
        finally:
            proc.terminate()
            proc.wait(timeout=5)

    def test_12_processes_inc_raise_privileges_split_pipe(self):
        psrc = (ROOT / "compiler/runtime/processes.inc").read_text(encoding="utf-8")
        idx = psrc.index("int raise_privileges(")
        fn = psrc[idx:idx + 2000]
        self.assertNotIn("pipe(out_pipe) != 0 || pipe(err_pipe) != 0", fn)
        self.assertIn("if (pipe(out_pipe) != 0)", fn)
        self.assertIn("if (pipe(err_pipe) != 0)", fn)

    def test_13_r16_unzip_preserves_symlink_to_file_write_through(self):
        dest = self.base / "dest"
        dest.mkdir()
        target = self.base / "real.txt"
        target.write_bytes(b"BEFORE")
        link = dest / "item.txt"
        link.symlink_to(target)
        tgz = self.base / "good.tgz"
        make_tgz(tgz, [("item.txt", b"AFTER", 0o644, None)])
        r = self.run_src(f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(link.is_symlink())
        self.assertEqual(target.read_bytes(), b"AFTER")


if __name__ == "__main__":
    unittest.main()

