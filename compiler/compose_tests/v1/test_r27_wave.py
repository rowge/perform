#!/usr/bin/env python3
"""R27 regression suite covering R27-1, R27-2, R27-3, R27-4, and R27-B1."""
import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / "reader"), str(ROOT / "compiler")):
    if directory not in sys.path:
        sys.path.insert(0, directory)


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


def _proc_state(pid: int) -> str:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text()
        return stat.rsplit(")", 1)[1].strip().split()[0]
    except OSError:
        return "gone"


def _kill_leftovers(pids: list[int]) -> None:
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass


def _drain_fd(fd: int, buf: bytearray) -> None:
    while True:
        rlist, _, _ = select.select([fd], [], [], 0.02)
        if not rlist:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf.extend(chunk)


class R27WaveTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="r27-wave-"))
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

    def _run_pty_key(self, exe: list[str], cmd_pid_file: Path, key_seq: list, timeout: float = 4.0):
        pid, master_fd = pty.fork()
        if pid == 0:
            os.execv(exe[0], exe)
        out = bytearray()
        cmd_pids = []
        st = None
        try:
            first = int(_wait_file(cmd_pid_file))
            cmd_pids.append(first)
            time.sleep(0.15)
            for item in key_seq:
                if isinstance(item, float):
                    time.sleep(item)
                else:
                    os.write(master_fd, item)
                    time.sleep(0.2)
                _drain_fd(master_fd, out)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                _drain_fd(master_fd, out)
                got, st_val = os.waitpid(pid, os.WNOHANG)
                if got == pid:
                    st = st_val
                    break
                time.sleep(0.02)
            _drain_fd(master_fd, out)
            if cmd_pid_file.exists():
                for tok in cmd_pid_file.read_text().split():
                    if tok.isdigit() and int(tok) not in cmd_pids:
                        cmd_pids.append(int(tok))
            return st, bytes(out), cmd_pids
        finally:
            if st is None:
                try:
                    os.kill(pid, signal.SIGKILL)
                    os.waitpid(pid, 0)
                except OSError:
                    pass
            _kill_leftovers(cmd_pids)
            try:
                os.close(master_fd)
            except OSError:
                pass

    # R27-1: Ctrl-Z on bare PTY + Ctrl-C exits cleanly; interactive bash -i
    # stops job and returns to prompt.
    def test_01_r27_1_ctrl_z_bare_pty_and_bash_job_control(self):
        # Case A: bare PTY Ctrl-Z followed by Ctrl-C
        pid_f = self.base / "bare_cmd.pid"
        exe = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ >> {pid_f}; exec sleep 25"\n'
        )
        st, out, cmd_pids = self._run_pty_key(exe, pid_f, [b"\x1a", 0.5, b"\x03"])
        self.assertIsNotNone(st, f"bare PTY hung after Ctrl-Z + Ctrl-C: out={out!r}")
        self.assertTrue(os.WIFSIGNALED(st) and os.WTERMSIG(st) == signal.SIGINT, (st, out))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and any(_pid_alive(p) for p in cmd_pids):
            time.sleep(0.05)
        self.assertEqual([p for p in cmd_pids if _pid_alive(p)], [])

        # Case B: interactive bash -i job control
        pid_f2 = self.base / "bash_cmd.pid"
        exe2 = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ >> {pid_f2}; exec sleep 25"\n'
        )
        bpid, master_fd = pty.fork()
        if bpid == 0:
            env = dict(os.environ)
            env["PS1"] = "PROMPT$ "
            env["TERM"] = "dumb"
            os.execve("/bin/bash", ["/bin/bash", "--norc", "--noprofile", "-i"], env)
        out2 = bytearray()
        cmd_pids2 = []
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and b"PROMPT$ " not in out2:
                _drain_fd(master_fd, out2)
            os.write(master_fd, f"{exe2[0]}; echo EXITED=$?\n".encode())
            cmd_pids2.append(int(_wait_file(pid_f2)))
            time.sleep(0.2)
            os.write(master_fd, b"\x1a")
            time.sleep(0.5)
            os.write(master_fd, b"echo BACK-AT-PROMPT\n")
            time.sleep(0.5)
            os.write(master_fd, b"\x03")
            time.sleep(0.4)
            os.write(master_fd, b"echo AFTER-CTRL-C\n")
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and b"\nAFTER-CTRL-C" not in out2 and b"AFTER-CTRL-C\r\n" not in out2:
                _drain_fd(master_fd, out2)
            text = out2.decode(errors="replace")
            self.assertIn("Stopped", text, text)
            self.assertIn("EXITED=148", text, text)
            self.assertIn("\nBACK-AT-PROMPT", text.replace("\r\n", "\n"), text)
            self.assertIn("\nAFTER-CTRL-C", text.replace("\r\n", "\n"), text)
            os.write(master_fd, b"kill -KILL %1 2>/dev/null\n")
            time.sleep(0.1)
            os.write(master_fd, b"exit\n")
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                got, _ = os.waitpid(bpid, os.WNOHANG)
                if got == bpid:
                    break
                time.sleep(0.05)
        finally:
            try:
                os.kill(bpid, signal.SIGKILL)
                os.waitpid(bpid, 0)
            except OSError:
                pass
            _kill_leftovers(cmd_pids2)
            try:
                os.close(master_fd)
            except OSError:
                pass

    # R27-2: Ctrl-C and Ctrl-\ kill Perform (signal 2 / 3) for plain sleep,
    # retry a step (no re-run), and command ignoring SIGINT/SIGQUIT.
    def test_02_r27_2_ctrl_c_and_ctrl_backslash_interrupt_perform(self):
        cases = [
            ("sleep", 'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ >> {p}; exec sleep 25"\n'),
            ("retry", 'retry a step\n  3\n  run a command\n    "/bin/sh"\n    "-c"\n    "echo $$ >> {p}; exec sleep 25"\n'),
            ("inttrap", 'run a command\n  "/bin/sh"\n  "-c"\n  "trap \'\' INT QUIT; echo $$ >> {p}; sleep 25"\n'),
        ]
        for label, tmpl in cases:
            for key, sig in ((b"\x03", signal.SIGINT), (b"\x1c", signal.SIGQUIT)):
                with self.subTest(case=label, sig=sig.name):
                    pid_f = self.base / f"r27_2_{label}_{sig.name}.pid"
                    exe = self.prepare(tmpl.format(p=pid_f))
                    st, out, cmd_pids = self._run_pty_key(exe, pid_f, [key])
                    self.assertIsNotNone(st, f"{label} {sig.name} hung: out={out!r}")
                    self.assertTrue(
                        os.WIFSIGNALED(st) and os.WTERMSIG(st) == sig,
                        f"{label} {sig.name}: expected signal {sig.value}, got st={st}, out={out!r}",
                    )
                    self.assertEqual(len(cmd_pids), 1, f"{label} {sig.name} re-ran command: {cmd_pids}")
                    deadline = time.monotonic() + 2.0
                    while time.monotonic() < deadline and any(_pid_alive(p) for p in cmd_pids):
                        time.sleep(0.05)
                    self.assertEqual([p for p in cmd_pids if _pid_alive(p)], [])

    # R27-3: /tmp/perform-cap-* capture file is removed on SIGINT and SIGTERM.
    def test_03_r27_3_cap_file_cleaned_on_signals(self):
        exe = self.prepare(
            'HTTP request\n  GET\n  "http://127.0.0.1:9/x"\n  "10"\n'
            'name a value\n  resp\n'
            'hand back a result\n  resp\n'
        )
        for sig in (signal.SIGINT, signal.SIGTERM):
            with self.subTest(sig=sig.name):
                pid_f = self.base / f"curl_cap_{sig.name}.pid"
                stub_dir = self.base / f"stub_cap_{sig.name}"
                stub_dir.mkdir(exist_ok=True)
                curl = stub_dir / "curl"
                curl.write_text(f"#!/bin/sh\necho $$ > {pid_f}\nsleep 25\n")
                curl.chmod(0o755)
                env = dict(os.environ)
                env["PATH"] = str(stub_dir) + os.pathsep + env.get("PATH", "")
                before_cap = set(Path("/tmp").glob("perform-cap-*"))
                before_http = set(Path("/tmp").glob("perform-http-*"))
                proc = subprocess.Popen(exe, cwd=self.work, env=env,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                curl_pid = None
                try:
                    curl_pid = int(_wait_file(pid_f))
                    during_cap = set(Path("/tmp").glob("perform-cap-*")) - before_cap
                    self.assertTrue(during_cap, "expected /tmp/perform-cap-* during captured HTTP request")
                    os.kill(proc.pid, sig)
                    proc.wait(timeout=5.0)
                    self.assertEqual(proc.returncode, -sig.value)
                    time.sleep(0.1)
                    after_cap = set(Path("/tmp").glob("perform-cap-*")) - before_cap
                    after_http = set(Path("/tmp").glob("perform-http-*")) - before_http
                    self.assertEqual(after_cap, set(), f"leaked cap files: {after_cap}")
                    self.assertEqual(after_http, set(), f"leaked http files: {after_http}")
                finally:
                    if curl_pid is not None:
                        _kill_leftovers([curl_pid])
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

    # R27-4: SIGTERM during first save a row leaves no .perform-db-*-journal
    # (or -wal/-shm) behind.
    def test_04_r27_4_save_row_journal_cleaned_on_sigterm(self):
        db = self.work / "fresh.db"
        exe = self.prepare(
            f'save a row\n  "{db}"\n  "items"\n  "k"\n  "v"\n'
        )
        for delay, runs in ((0.0, 5), (0.003, 10), (0.01, 10), (0.03, 5)):
            for i in range(runs):
                if db.exists():
                    db.unlink()
                for stray in self.work.glob(".perform-db-*"):
                    stray.unlink()
                proc = subprocess.Popen(exe, cwd=self.work,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                try:
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline:
                        if any(self.work.glob(".perform-db-*")):
                            break
                        if proc.poll() is not None:
                            break
                        time.sleep(0.0005)
                    if delay > 0:
                        time.sleep(delay)
                    if proc.poll() is None:
                        os.kill(proc.pid, signal.SIGTERM)
                        proc.wait(timeout=5.0)
                    time.sleep(0.05)
                    leftovers = sorted(p.name for p in self.work.glob(".perform-db-*"))
                    self.assertEqual(
                        leftovers, [],
                        f"delay={delay} run={i} left staging/journal files: {leftovers}",
                    )
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()

    # R27-B1: after successful http_request_more, ACTIVE_TEMP_HTTP_RESP/REQ are cleared
    # so a later SIGTERM does not delete an unrelated file at the reused path.
    def test_05_r27_b1_http_request_more_clears_active_temp_slots(self):
        argv_f = self.base / "okcurl.argv"
        pid_f = self.base / "after_http.pid"
        stub_dir = self.base / "stub_okcurl"
        stub_dir.mkdir()
        curl = stub_dir / "curl"
        curl.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            f"open({str(argv_f)!r}, 'w').write('\\n'.join(sys.argv[1:]))\n"
            "args = sys.argv[1:]\n"
            "out = args[args.index('--output') + 1] if '--output' in args else args[args.index('-o') + 1]\n"
            "open(out, 'wb').write(b'ok')\n"
            "sys.stdout.write('200')\n"
        )
        curl.chmod(0o755)
        exe = self.prepare(
            'HTTP request\n  GET\n  "http://127.0.0.1:9/x"\n  "10"\n  "X-A"\n  "1"\n'
            f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ > {pid_f}; exec sleep 25"\n'
        )
        env = dict(os.environ)
        env["PATH"] = str(stub_dir) + os.pathsep + env.get("PATH", "")
        proc = subprocess.Popen(exe, cwd=self.work, env=env,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        out_path = None
        child_pid = None
        try:
            child_pid = int(_wait_file(pid_f))
            argv = argv_f.read_text().splitlines()
            out_path = Path(argv[argv.index("--output") + 1] if "--output" in argv else argv[argv.index("-o") + 1])
            self.assertFalse(out_path.exists(), "temp response file should already be unlinked")
            out_path.write_text("OTHER PROCESS DATA")
            os.kill(proc.pid, signal.SIGTERM)
            proc.wait(timeout=5.0)
            self.assertEqual(proc.returncode, -signal.SIGTERM)
            self.assertTrue(out_path.exists(), "stale ACTIVE_TEMP_HTTP_RESP deleted unrelated file on SIGTERM")
            self.assertEqual(out_path.read_text(), "OTHER PROCESS DATA")
        finally:
            if out_path is not None and out_path.exists():
                out_path.unlink()
            if child_pid is not None:
                _kill_leftovers([child_pid])
            if proc.poll() is None:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    unittest.main(verbosity=2)

