#!/usr/bin/env python3
"""R26 regression suite covering R26-1..R26-4, R26-8, and C1-4."""
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)
from compose_tests.v1 import test_d, test_r17_wave  # noqa: E402
from compose_tests.v1.test_r25_wave import _write_pdf  # noqa: E402


def _wait_file(path: Path, timeout: float = 5.0) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            txt = path.read_text().strip()
            if txt:
                return txt
        time.sleep(0.02)
    raise AssertionError(f"Timed out waiting for non-empty {path}")


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        state = stat.rsplit(")", 1)[1].strip().split()[0]
        return state != "Z"
    except OSError:
        return False


def _kill_leftovers(pids: list[int]) -> None:
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass


def _proc_state(pid: int) -> str:
    stat = Path(f"/proc/{pid}/stat").read_text()
    return stat.rsplit(")", 1)[1].strip().split()[0]


class R26WaveTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="r26-wave-"))
        self.work = self.base / "work"
        self.work.mkdir()
        self.bin_idx = 0

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def prepare(self, source: str) -> list[str]:
        self.bin_idx += 1
        d = self.base / f"prog_{self.bin_idx}"
        d.mkdir()
        listing = d / "prog.perform"
        listing.write_text(source)
        env = dict(os.environ)
        env.pop("PERFORM_NO_CACHE", None)
        r = subprocess.run(
            [sys.executable, str(ROOT / "compiler" / "compile.py"), str(listing)],
            cwd=d, env=env, capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return [str(d / "prog")]

    def _make_stub_curl(self, pid_file: Path) -> Path:
        stub_dir = self.base / f"stub_{self.bin_idx}_{os.getpid()}"
        stub_dir.mkdir(exist_ok=True)
        curl = stub_dir / "curl"
        curl.write_text(
            "#!/bin/sh\n"
            f"echo $$ > {pid_file}\n"
            "sleep 25\n"
        )
        curl.chmod(0o755)
        return stub_dir

    # R26-1: PTY run a command kills HUP-ignoring grandchild on SIGTERM
    # and INT-ignoring grandchild on Ctrl-C (\x03).
    def test_01_r26_1_pty_kills_descendants_on_sigterm_and_ctrlc(self):
        # Case A: SIGTERM with HUP-ignoring grandchild
        lead_f = self.base / "lead_term.pid"
        gc_f = self.base / "gc_term.pid"
        exe = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n'
            f'  "trap \'\' HUP; sleep 25 & echo $! > {gc_f}; echo $$ > {lead_f}; wait"\n'
        )
        pid, master_fd = pty.fork()
        if pid == 0:
            os.execv(exe[0], exe)
        pids = []
        try:
            lead = int(_wait_file(lead_f))
            gc = int(_wait_file(gc_f))
            pids = [lead, gc]
            os.kill(pid, signal.SIGTERM)
            deadline = time.monotonic() + 5.0
            st = None
            while time.monotonic() < deadline:
                got, st_val = os.waitpid(pid, os.WNOHANG)
                if got == pid:
                    st = st_val
                    break
                time.sleep(0.02)
            self.assertIsNotNone(st)
            self.assertTrue(os.WIFSIGNALED(st) and os.WTERMSIG(st) == signal.SIGTERM, st)
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and any(_pid_alive(p) for p in pids):
                time.sleep(0.05)
            self.assertEqual([p for p in pids if _pid_alive(p)], [], "descendant survived SIGTERM on PTY")
        finally:
            _kill_leftovers(pids)
            try:
                os.close(master_fd)
            except OSError:
                pass

        # Case B: Ctrl-C (\x03) with INT-ignoring grandchild
        lead_f2 = self.base / "lead_int.pid"
        gc_f2 = self.base / "gc_int.pid"
        # Lead shell dies on Ctrl-C (SIGINT); grandchild ignores SIGINT.
        exe2 = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n'
            f'  "(trap \'\' INT; exec sleep 25) & echo $! > {gc_f2}; echo $$ > {lead_f2}; wait"\n'
        )
        pid2, master_fd2 = pty.fork()
        if pid2 == 0:
            os.execv(exe2[0], exe2)
        pids2 = []
        try:
            lead2 = int(_wait_file(lead_f2))
            gc2 = int(_wait_file(gc_f2))
            pids2 = [lead2, gc2]
            os.write(master_fd2, b"\x03")
            deadline = time.monotonic() + 5.0
            st2 = None
            while time.monotonic() < deadline:
                got, st_val = os.waitpid(pid2, os.WNOHANG)
                if got == pid2:
                    st2 = st_val
                    break
                time.sleep(0.02)
            self.assertIsNotNone(st2, "Ctrl-C hung waiting on INT-ignoring grandchild")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and any(_pid_alive(p) for p in pids2):
                time.sleep(0.05)
            self.assertEqual([p for p in pids2 if _pid_alive(p)], [], "grandchild survived Ctrl-C on PTY")
        finally:
            _kill_leftovers(pids2)
            try:
                os.close(master_fd2)
            except OSError:
                pass

    # R26-2: /dev/tty read works when stdin & stderr (and even stdout) are redirected.
    def test_02_r26_2_dev_tty_read_with_redirected_stdio(self):
        for redirect_stdout in (False, True):
            with self.subTest(redirect_stdout=redirect_stdout):
                tag = "all" if redirect_stdout else "in_err"
                pid_f = self.base / f"devtty_{tag}.pid"
                out_f = self.base / f"devtty_{tag}.out"
                exe = self.prepare(
                    f'run a command\n  "/bin/sh"\n  "-c"\n'
                    f'  "echo $$ > {pid_f}; read x < /dev/tty; printf \'%s\\n\' \\"$x\\" > {out_f}"\n'
                )
                pid, master_fd = pty.fork()
                if pid == 0:
                    dn = os.open("/dev/null", os.O_RDWR)
                    os.dup2(dn, 0)
                    os.dup2(dn, 2)
                    if redirect_stdout:
                        os.dup2(dn, 1)
                    if dn > 2:
                        os.close(dn)
                    os.execv(exe[0], exe)
                child_pid = None
                try:
                    child_pid = int(_wait_file(pid_f))
                    time.sleep(0.15)
                    state = _proc_state(child_pid)
                    self.assertNotEqual(state, "T", f"child stopped with SIGTTIN (state={state})")
                    os.write(master_fd, b"pw-ok\n")
                    deadline = time.monotonic() + 5.0
                    st = None
                    while time.monotonic() < deadline:
                        got, st_val = os.waitpid(pid, os.WNOHANG)
                        if got == pid:
                            st = st_val
                            break
                        time.sleep(0.02)
                    self.assertIsNotNone(st, "read from /dev/tty hung")
                    self.assertTrue(os.WIFEXITED(st) and os.WEXITSTATUS(st) == 0, st)
                    self.assertEqual(out_f.read_text(), "pw-ok\n")
                finally:
                    if child_pid is not None:
                        _kill_leftovers([child_pid])
                    try:
                        os.kill(pid, signal.SIGKILL)
                        os.waitpid(pid, 0)
                    except OSError:
                        pass
                    try:
                        os.close(master_fd)
                    except OSError:
                        pass

    # R26-3: send mail removes /tmp/perform-mail-* (holding password config) on SIGINT/SIGTERM.
    def test_03_r26_3_send_mail_cleans_temp_on_signals(self):
        secret_file = self.work / "secret.txt"
        secret_file.write_text("s3cret-audit\n")
        exe = self.prepare(
            f'read a file\n  "{secret_file}"\n'
            f'name a value\n  mailpass\n'
            f'send mail\n  "127.0.0.1:18768"\n  "a@example.com"\n  "b@example.com"\n'
            f'  "hi"\n  mailpass\n  ---\n  "body"\n'
        )
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(sig=sig.name):
                tmp_dir = self.base / f"mail_tmp_{sig.name}"
                tmp_dir.mkdir()
                pid_f = self.base / f"curl_mail_{sig.name}.pid"
                stub = self._make_stub_curl(pid_f)
                env = dict(os.environ)
                env["PATH"] = str(stub) + os.pathsep + env.get("PATH", "")
                # Note: send_mail uses /tmp directly, so snapshot /tmp/perform-mail-* before/after.
                before = set(Path("/tmp").glob("perform-mail-*"))
                proc = subprocess.Popen(exe, cwd=self.work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                curl_pid = None
                try:
                    curl_pid = int(_wait_file(pid_f))
                    os.kill(proc.pid, sig)
                    proc.wait(timeout=5.0)
                    self.assertEqual(proc.returncode, -sig.value)
                    time.sleep(0.1)
                    after = set(Path("/tmp").glob("perform-mail-*")) - before
                    self.assertEqual(after, set(), f"send mail leaked {after} on {sig.name}")
                    self.assertFalse(_pid_alive(curl_pid))
                finally:
                    if curl_pid is not None:
                        _kill_leftovers([curl_pid])
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

    # R26-4: HTTP request (GET and POST JSON) removes /tmp/perform-http-* on SIGINT/SIGTERM.
    def test_04_r26_4_http_request_cleans_temp_on_signals(self):
        json_file = self.work / "body.json"
        json_file.write_text('{"k":"v"}\n')
        exe_get = self.prepare(
            'HTTP request\n  GET\n  "http://127.0.0.1:9/x"\n  "10"\n'
        )
        exe_post = self.prepare(
            f'read JSON\n  "{json_file}"\n'
            'HTTP request\n  POST\n  "http://127.0.0.1:9/x"\n  "10"\n'
            '  "X-Test"\n  "1"\n'
        )
        for label, exe in (("GET", exe_get), ("POST_JSON", exe_post)):
            for sig in (signal.SIGINT, signal.SIGTERM):
                with self.subTest(kind=label, sig=sig.name):
                    pid_f = self.base / f"curl_http_{label}_{sig.name}.pid"
                    stub = self._make_stub_curl(pid_f)
                    env = dict(os.environ)
                    env["PATH"] = str(stub) + os.pathsep + env.get("PATH", "")
                    before = set(Path("/tmp").glob("perform-http-*"))
                    proc = subprocess.Popen(exe, cwd=self.work, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    curl_pid = None
                    try:
                        curl_pid = int(_wait_file(pid_f))
                        os.kill(proc.pid, sig)
                        proc.wait(timeout=5.0)
                        self.assertEqual(proc.returncode, -sig.value)
                        time.sleep(0.1)
                        after = set(Path("/tmp").glob("perform-http-*")) - before
                        self.assertEqual(after, set(), f"HTTP {label} leaked {after} on {sig.name}")
                        self.assertFalse(_pid_alive(curl_pid))
                    finally:
                        if curl_pid is not None:
                            _kill_leftovers([curl_pid])
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait()

    # R26-8: write a table append accepts a file that is literally '\r' (writes \r\r\nx\n)
    # while still rejecting R25-4 blank CRLF record ('\r\n').
    def test_05_r26_8_bare_cr_table_append_and_r25_4_crlf_preserved(self):
        tb_cr = self.work / "tb_cr.csv"
        tb_cr.write_bytes(b"\r")
        exe_cr = self.prepare(f'write a table\n  "{tb_cr}"\n  "x"\n')
        r_cr = subprocess.run(exe_cr, cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r_cr.returncode, 0, r_cr.stdout + r_cr.stderr)
        self.assertEqual(tb_cr.read_bytes(), b"\r\r\nx\n")

        tb_crlf = self.work / "tb_crlf.csv"
        tb_crlf.write_bytes(b"\r\n")
        exe_crlf = self.prepare(f'write a table\n  "{tb_crlf}"\n  "x"\n')
        r_crlf = subprocess.run(exe_crlf, cwd=self.work, capture_output=True, text=True)
        self.assertEqual(r_crlf.returncode, 1)
        self.assertEqual(tb_crlf.read_bytes(), b"\r\n")

    # C1-4: PDF and unzip archive literally named '-' succeed.
    def test_06_c1_4_dash_named_pdf_and_archive(self):
        if shutil.which("pdftotext") is not None:
            pdf_dir = self.base / "pdfdash"
            pdf_dir.mkdir()
            _write_pdf(pdf_dir / "-", "Hello Dash PDF")
            exe_pdf = self.prepare('read the text of a PDF\n  "-"\n')
            r_pdf = subprocess.run(exe_pdf, cwd=pdf_dir, capture_output=True, text=True)
            self.assertEqual(r_pdf.returncode, 0, r_pdf.stdout + r_pdf.stderr)
            self.assertIn("Hello Dash PDF", r_pdf.stdout)

        arc_dir = self.base / "arcdash"
        arc_dir.mkdir()
        src_dir = self.base / "arcsrc"
        src_dir.mkdir()
        (src_dir / "item.txt").write_text("dash-ok\n")
        with tarfile.open(arc_dir / "-", "w:gz") as tf:
            tf.add(src_dir / "item.txt", arcname="item.txt")
        out_dir = arc_dir / "out"
        exe_unzip = self.prepare(f'zip and unzip\n  unzip\n  "{out_dir}"\n  "-"\n')
        r_uz = subprocess.run(exe_unzip, cwd=arc_dir, capture_output=True, text=True)
        self.assertEqual(r_uz.returncode, 0, r_uz.stdout + r_uz.stderr)
        self.assertEqual((out_dir / "item.txt").read_text(), "dash-ok\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
