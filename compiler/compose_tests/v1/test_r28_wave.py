#!/usr/bin/env python3
"""R28 regression suite covering R28-1..R28-5."""
import os
import pty
import random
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


def _wait_lines(path: Path, count: int, timeout: float = 5.0) -> list[int]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists():
            vals = [int(tok) for tok in path.read_text().split() if tok.isdigit()]
            if len(vals) >= count:
                return vals
        time.sleep(0.02)
    got = path.read_text() if path.exists() else "<missing>"
    raise AssertionError(f"Timed out waiting for {count} pids in {path}, got {got!r}")


def _proc_stat(pid: int) -> tuple[str, int, int] | None:
    try:
        raw = Path(f"/proc/{pid}/stat").read_text()
        fields = raw.rsplit(")", 1)[1].strip().split()
        return fields[0], int(fields[1]), int(fields[2])
    except OSError:
        return None


def _pid_alive(pid: int) -> bool:
    st = _proc_stat(pid)
    return st is not None and st[0] != "Z"


def _children_of(parent_pid: int) -> list[tuple[int, str]]:
    out = []
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        p = int(entry)
        st = _proc_stat(p)
        if st is not None and st[1] == parent_pid:
            out.append((p, st[0]))
    return out


def _kill_leftovers(pids: list[int]) -> None:
    for p in pids:
        try:
            os.kill(p, signal.SIGKILL)
        except OSError:
            pass


def _drain_fd(fd: int, buf: bytearray, timeout: float = 0.02) -> None:
    while True:
        rlist, _, _ = select.select([fd], [], [], timeout)
        if not rlist:
            break
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf.extend(chunk)
        timeout = 0.02


class R28WaveTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="r28-wave-"))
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

    def _spawn(self, exe: list[str], use_pty: bool):
        if use_pty:
            pid, fd = pty.fork()
            if pid == 0:
                os.execv(exe[0], exe)
            return pid, fd, None
        proc = subprocess.Popen(
            exe, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, start_new_session=True,
        )
        return proc.pid, None, proc

    def _teardown_proc(self, pid: int, fd, proc, extra_pids: list[int]) -> None:
        _kill_leftovers(extra_pids)
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)
        else:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    # R28-1: background grandchildren must not remain zombies under Perform.
    def test_01_r28_1_no_zombie_grandchildren_and_accumulation(self):
        # Single grandchild (PTY and pipe)
        for mode in ("pty", "pipe"):
            with self.subTest(mode=mode):
                gp_file = self.base / f"grand_{mode}.pid"
                exe = self.prepare(
                    f'run a command\n  "/bin/sh"\n  "-c"\n  "sleep 0.15 & echo $! > {gp_file}"\n'
                    f'run a command\n  "/bin/sleep"\n  "10"\n'
                )
                pid, fd, proc = self._spawn(exe, use_pty=(mode == "pty"))
                gp = None
                try:
                    gp = int(_wait_file(gp_file))
                    time.sleep(0.7)
                    st = _proc_stat(gp)
                    self.assertTrue(
                        st is None or (st[0] != "Z" and st[1] != pid),
                        f"{mode}: grandchild {gp} became zombie/remained under perform {pid}: {st}",
                    )
                    zombies = [(cp, cs) for cp, cs in _children_of(pid) if cs == "Z"]
                    self.assertEqual(zombies, [], f"{mode}: zombie children of perform {pid}: {zombies}")
                finally:
                    self._teardown_proc(pid, fd, proc, [gp] if gp else [])

        # Accumulation: 3 sequential background grandchildren + delayed exit on PTY
        acc_file = self.base / "accum.pid"
        exe_acc = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n  "sleep 0.15 & echo $! >> {acc_file}"\n'
            f'run a command\n  "/bin/sh"\n  "-c"\n  "sleep 0.20 & echo $! >> {acc_file}"\n'
            f'run a command\n  "/bin/sh"\n  "-c"\n  "sleep 0.50 & echo $! >> {acc_file}"\n'
            f'run a command\n  "/bin/echo"\n  "middle"\n'
            f'run a command\n  "/bin/sleep"\n  "10"\n'
        )
        pid, fd, proc = self._spawn(exe_acc, use_pty=True)
        gps: list[int] = []
        try:
            gps = _wait_lines(acc_file, 3)
            time.sleep(1.1)
            for gp in gps:
                st = _proc_stat(gp)
                self.assertTrue(
                    st is None or (st[0] != "Z" and st[1] != pid),
                    f"accum grandchild {gp} state under perform {pid}: {st}",
                )
            zombies = [(cp, cs) for cp, cs in _children_of(pid) if cs == "Z"]
            self.assertEqual(zombies, [], f"accum zombie children of perform {pid}: {zombies}")
        finally:
            self._teardown_proc(pid, fd, proc, gps)

        # Sanity: start a command and leave it running + do several at once unaffected
        sf = self.base / "started.pid"
        exe_mix = self.prepare(
            f'start a command and leave it running\n  "/bin/sh"\n  "-c"\n  "echo $$ > {sf}; exec sleep 10"\n'
            f'run a command\n  "/bin/sh"\n  "-c"\n  "i=0; while [ ! -s {sf} ] && [ $i -lt 200 ]; do sleep 0.01; i=$((i+1)); done"\n'
            'stop a running command\n'
            'do several at once\n'
            '  2\n'
            '  repeat\n'
            '    "a"\n'
            '    "b"\n'
            '    run a command\n'
            '      "/bin/echo"\n'
            '      "ok"\n'
        )
        r = subprocess.run(exe_mix, capture_output=True, text=True, timeout=10.0)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        sp = int(_wait_file(sf))
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and _pid_alive(sp):
            time.sleep(0.05)
        self.assertFalse(_pid_alive(sp), f"started command {sp} still alive")

    # R28-2: leftover background child from finished command survives later SIGTERM and Ctrl-C.
    def test_02_r28_2_leftover_bg_child_survives_later_sigterm_and_ctrlc(self):
        # Case A: under interactive bash -i (bash is session leader, not Perform),
        # plain background child (no nohup) must survive both SIGTERM and Ctrl-C.
        for kind in ("sigterm", "ctrlc"):
            with self.subTest(env="bash_pty", kind=kind):
                bg_file = self.base / f"bg_bash_{kind}.pid"
                cmd2_file = self.base / f"cmd2_bash_{kind}.pid"
                exe = self.prepare(
                    f'run a command\n  "/bin/sh"\n  "-c"\n  "sleep 40 & echo $! > {bg_file}"\n'
                    f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ > {cmd2_file}; exec sleep 25"\n'
                )
                bpid, fd = pty.fork()
                if bpid == 0:
                    env = dict(os.environ)
                    env["PS1"] = "PROMPT$ "
                    env["TERM"] = "dumb"
                    os.execve("/bin/bash", ["/bin/bash", "--norc", "--noprofile", "-i"], env)
                out = bytearray()
                bg = cmd2 = perf_pid = None
                try:
                    deadline = time.monotonic() + 5.0
                    while time.monotonic() < deadline and b"PROMPT$ " not in out:
                        _drain_fd(fd, out)
                    os.write(fd, f"{exe[0]}; echo EXITED=$?\n".encode())
                    bg = int(_wait_file(bg_file))
                    cmd2 = int(_wait_file(cmd2_file))
                    time.sleep(0.2)
                    c2_st = _proc_stat(cmd2)
                    self.assertIsNotNone(c2_st)
                    r_st = _proc_stat(c2_st[1])
                    self.assertIsNotNone(r_st)
                    perf_pid = r_st[1]
                    bg_before = _proc_stat(bg)
                    self.assertIsNotNone(bg_before, "leftover bg child gone before signal")
                    self.assertNotEqual(bg_before[1], perf_pid, f"leftover bg adopted by perform: {bg_before}")
                    if kind == "sigterm":
                        os.kill(perf_pid, signal.SIGTERM)
                        deadline = time.monotonic() + 5.0
                        while time.monotonic() < deadline and b"EXITED=143" not in out:
                            _drain_fd(fd, out)
                        self.assertIn("EXITED=143", out.decode(errors="replace"))
                    else:
                        os.write(fd, b"\x03")
                        deadline = time.monotonic() + 5.0
                        while time.monotonic() < deadline and _pid_alive(perf_pid):
                            _drain_fd(fd, out)
                            time.sleep(0.02)
                        self.assertFalse(_pid_alive(perf_pid), "ctrlc: perform still alive")
                        os.write(fd, b"echo AFTER=$?\n")
                        deadline = time.monotonic() + 3.0
                        while time.monotonic() < deadline and b"AFTER=130" not in out:
                            _drain_fd(fd, out)
                        self.assertIn("AFTER=130", out.decode(errors="replace"))
                    time.sleep(0.4)
                    bg_after = _proc_stat(bg)
                    self.assertIsNotNone(bg_after, f"{kind}: leftover bg child was killed under bash -i!")
                    self.assertNotEqual(bg_after[0], "Z", f"{kind}: leftover bg child is zombie: {bg_after}")
                    self.assertFalse(_pid_alive(cmd2), f"{kind}: current command {cmd2} survived signal")
                    os.write(fd, b"exit\n")
                    time.sleep(0.1)
                finally:
                    _kill_leftovers([p for p in (bg, cmd2, perf_pid, bpid) if p])
                    try:
                        os.waitpid(bpid, 0)
                    except OSError:
                        pass
                    try:
                        os.close(fd)
                    except OSError:
                        pass

        # Case B: bare PTY (Perform is session leader). Kernel sends SIGHUP to fg
        # pgrp on session-leader exit per POSIX; a HUP-ignoring leftover must
        # still survive Perform's SIGTERM and Ctrl-C (not killed by kill_cmd_tree).
        for kind in ("sigterm", "ctrlc"):
            with self.subTest(env="bare_pty_nohup", kind=kind):
                bg_file = self.base / f"bg_bare_{kind}.pid"
                cmd2_file = self.base / f"cmd2_bare_{kind}.pid"
                exe = self.prepare(
                    f'run a command\n  "/bin/sh"\n  "-c"\n  "(trap \'\' HUP; exec sleep 40) & echo $! > {bg_file}"\n'
                    f'run a command\n  "/bin/sh"\n  "-c"\n  "echo $$ > {cmd2_file}; exec sleep 25"\n'
                )
                pid, fd, proc = self._spawn(exe, use_pty=True)
                bg = cmd2 = None
                try:
                    bg = int(_wait_file(bg_file))
                    cmd2 = int(_wait_file(cmd2_file))
                    time.sleep(0.2)
                    bg_before = _proc_stat(bg)
                    self.assertIsNotNone(bg_before, "leftover bg child gone before signal")
                    self.assertNotEqual(bg_before[1], pid, f"leftover bg adopted by perform: {bg_before}")
                    if kind == "sigterm":
                        os.kill(pid, signal.SIGTERM)
                        want_sig = signal.SIGTERM
                    else:
                        os.write(fd, b"\x03")
                        want_sig = signal.SIGINT
                    deadline = time.monotonic() + 5.0
                    st = None
                    while time.monotonic() < deadline:
                        got, st_val = os.waitpid(pid, os.WNOHANG)
                        if got == pid:
                            st = st_val
                            break
                        time.sleep(0.02)
                    self.assertIsNotNone(st, f"{kind}: perform did not exit")
                    self.assertTrue(
                        os.WIFSIGNALED(st) and os.WTERMSIG(st) == want_sig,
                        f"{kind}: expected signal {want_sig.value}, got status {st}",
                    )
                    time.sleep(0.4)
                    bg_after = _proc_stat(bg)
                    self.assertIsNotNone(bg_after, f"{kind}: nohup leftover bg child was killed!")
                    self.assertNotEqual(bg_after[0], "Z", f"{kind}: leftover bg child is zombie: {bg_after}")
                    self.assertFalse(_pid_alive(cmd2), f"{kind}: current command {cmd2} survived signal")
                finally:
                    self._teardown_proc(pid, fd, proc, [p for p in (bg, cmd2) if p])

    # R28-3: terminal command killed by a signal Perform did not receive (kill -SEGV)
    # must still clean up its background descendants.
    def test_03_r28_3_command_killed_by_segv_cleans_descendants(self):
        fg_file = self.base / "k1.fg"
        bg_file = self.base / "k1.bg"
        exe = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n'
            f'  "echo $$ > {fg_file}; sleep 10 >/dev/null 2>&1 & echo $! > {bg_file}; sleep 0.3; kill -SEGV $$"\n'
            'hand back a result\n  "AFTER"\n'
        )
        bpid, master_fd = pty.fork()
        if bpid == 0:
            env = dict(os.environ)
            env["PS1"] = "PROMPT$ "
            env["TERM"] = "dumb"
            os.execve("/bin/bash", ["/bin/bash", "--norc", "--noprofile", "-i"], env)
        out = bytearray()
        bg = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and b"PROMPT$ " not in out:
                _drain_fd(master_fd, out)
            os.write(master_fd, f"{exe[0]}; echo RC=$?\n".encode())
            _wait_file(fg_file)
            bg = int(_wait_file(bg_file))
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and b"\nRC=" not in out.replace(b"\r\n", b"\n"):
                _drain_fd(master_fd, out)
            text = out.decode(errors="replace")
            self.assertIn("RC=1", text, text)
            self.assertNotIn("AFTER", text, text)
            # Sample well before the 10s sleep could finish naturally.
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and _pid_alive(bg):
                time.sleep(0.05)
            self.assertFalse(_pid_alive(bg), f"descendant {bg} survived kill -SEGV on command shell")
            os.write(master_fd, b"exit\n")
            time.sleep(0.1)
        finally:
            _kill_leftovers([bg] if bg else [])
            try:
                os.kill(bpid, signal.SIGKILL)
                os.waitpid(bpid, 0)
            except OSError:
                pass
            try:
                os.close(master_fd)
            except OSError:
                pass

    # R28-4: unlink(pattern) precedes active_sql_temp_on = 0, and SIGTERM race leaves no leaks.
    def test_04_r28_4_sql_unlink_pattern_ordering_and_sigterm_race(self):
        src = (ROOT / "compiler" / "runtime" / "services.inc").read_text()
        start = src.index("static void sql_unlink_pattern(")
        body = src[start:src.index("}", start) + 1]
        self.assertLess(
            body.index("unlink(pattern)"),
            body.index("active_sql_temp_on = 0"),
            f"sql_unlink_pattern clears flag before unlink:\n{body}",
        )

        db = self.work / "fresh.db"
        exe_save = self.prepare(f'save a row\n  "{db}"\n  "items"\n  "k"\n  "v"\n')
        exe_find = self.prepare(f'find a row\n  "{db}"\n  "items"\n  "k"\n  "v"\n')
        def sqls() -> set[str]:
            return {p.name for p in Path("/tmp").glob("perform-sql-*")}

        base = sqls()
        rnd = random.Random(2804)
        leaks = []
        for label, exe, runs, max_d in (("find", exe_find, 120, 0.006), ("save", exe_save, 120, 0.025)):
            for _ in range(runs):
                if db.exists():
                    db.unlink()
                for stray in self.work.glob(".perform-db-*"):
                    stray.unlink()
                proc = subprocess.Popen(
                    exe, cwd=self.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                d = rnd.uniform(0.0, max_d)
                time.sleep(d)
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)
                proc.wait(timeout=5.0)
                # Only count files that are STILL present after a grace window
                # (parallel run_qa.py suites share /tmp/perform-sql-* briefly).
                cand = sorted(sqls() - base)
                if cand and proc.returncode == -signal.SIGTERM:
                    time.sleep(0.35)
                    left = [
                        name for name in cand
                        if (Path("/tmp") / name).exists()
                        and (Path("/tmp") / name).stat().st_uid == os.getuid()
                    ]
                    if left:
                        leaks.append((label, round(d * 1000, 2), proc.returncode, left))
                        for name in left:
                            try:
                                (Path("/tmp") / name).unlink()
                            except OSError:
                                pass
        self.assertEqual(leaks, [], f"SQL temp leaks on SIGTERM: {leaks[:8]}")

    # R28-5: background-launched Perform ('reader &') must resume and read /dev/tty after 'fg'.
    def test_05_r28_5_background_perform_fg_reads_dev_tty(self):
        sh_pid_file = self.base / "reader_sh.pid"
        exe = self.prepare(
            f'run a command\n  "/bin/sh"\n  "-c"\n'
            f'  "echo $$ > {sh_pid_file}; read x < /dev/tty; echo got=$x"\n'
        )
        bpid, master_fd = pty.fork()
        if bpid == 0:
            env = dict(os.environ)
            env["PS1"] = "PROMPT$ "
            env["TERM"] = "dumb"
            os.execve("/bin/bash", ["/bin/bash", "--norc", "--noprofile", "-i"], env)
        out = bytearray()
        sh_pid = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline and b"PROMPT$ " not in out:
                _drain_fd(master_fd, out)
            os.write(master_fd, f"{exe[0]} &\n".encode())
            sh_pid = int(_wait_file(sh_pid_file))
            deadline = time.monotonic() + 3.0
            while time.monotonic() < deadline:
                st = _proc_stat(sh_pid)
                if st is not None and st[0] == "T":
                    break
                time.sleep(0.05)
            st = _proc_stat(sh_pid)
            self.assertIsNotNone(st)
            self.assertEqual(st[0], "T", f"expected background reader shell stopped on SIGTTIN, got {st}")
            os.write(master_fd, b"fg\n")
            time.sleep(0.3)
            _drain_fd(master_fd, out)
            os.write(master_fd, b"hello\n")
            deadline = time.monotonic() + 4.0
            while time.monotonic() < deadline and b"got=hello" not in out:
                _drain_fd(master_fd, out)
            text = out.decode(errors="replace")
            self.assertIn("got=hello", text, f"background reader hung after fg:\n{text}")
            os.write(master_fd, b"exit\n")
            time.sleep(0.1)
        finally:
            _kill_leftovers([sh_pid] if sh_pid else [])
            try:
                os.kill(bpid, signal.SIGKILL)
                os.waitpid(bpid, 0)
            except OSError:
                pass
            try:
                os.close(master_fd)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main(verbosity=2)

