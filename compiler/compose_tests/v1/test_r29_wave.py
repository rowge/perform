#!/usr/bin/env python3
"""R29 regression suite covering R29-1..R29-4."""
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


class R29WaveTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="r29-wave-"))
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

    # R29-1: write a file (j1_stage_publish) must register its staging file for
    # signal cleanup so SIGTERM/SIGINT (including large writes) leave 0 leaks.
    def test_01_r29_1_write_file_signals_no_staging_leak(self):
        out_dir = self.work / "wr_out"
        out_dir.mkdir()
        dest = out_dir / "out.txt"
        lines_file = self.work / "items.txt"
        lines_file.write_text("".join(f"item-{i}\n" for i in range(20000)))
        exe = self.prepare(
            f'read a file\n  "{lines_file}"\n'
            f'repeat\n'
            f'  last\n'
            f'  write a file\n'
            f'    "{dest}"\n'
            f'    "hello from write a file staging race"\n'
        )
        rnd = random.Random(2901)
        for sig, runs in ((signal.SIGTERM, 200), (signal.SIGINT, 80)):
            with self.subTest(sig=sig.name):
                leaks = []
                signaled = 0
                for i in range(runs):
                    for stray in out_dir.glob(".perform-*"):
                        stray.unlink()
                    proc = subprocess.Popen(
                        exe, cwd=self.work,
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    )
                    d = rnd.uniform(0.002, 0.200)
                    time.sleep(d)
                    if proc.poll() is None:
                        proc.send_signal(sig)
                    proc.wait(timeout=5.0)
                    if proc.returncode == -sig:
                        signaled += 1
                    strays = sorted(p.name for p in out_dir.glob(".perform-*"))
                    if strays:
                        leaks.append((i, round(d * 1000, 1), proc.returncode, strays))
                        for name in strays:
                            try:
                                (out_dir / name).unlink()
                            except OSError:
                                pass
                self.assertGreater(signaled, 0, f"{sig.name}: no runs were signaled")
                self.assertEqual(leaks, [], f"{sig.name}: staging leaks: {leaks[:8]}")

        # Large (~64 MB) write interrupted mid-flight by SIGTERM leaves 0 leftovers.
        big_dir = self.work / "wr_big"
        big_dir.mkdir()
        big_in = self.work / "big64.txt"
        big_out = big_dir / "big_out.txt"
        big_in.write_bytes((b"A" * 63 + b"\n") * (1024 * 1024))
        exe_big = self.prepare(
            f'read a file as payload\n  "{big_in}"\n'
            f'repeat\n'
            f'  "1"\n  "2"\n  "3"\n  "4"\n  "5"\n'
            f'  "6"\n  "7"\n  "8"\n  "9"\n  "10"\n'
            f'  write a file\n'
            f'    "{big_out}"\n'
            f'    payload\n'
        )
        big_leaks = []
        big_signaled = 0
        for i in range(25):
            for stray in big_dir.glob(".perform-*"):
                stray.unlink()
            proc = subprocess.Popen(
                exe_big, cwd=self.work,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            d = rnd.uniform(0.01, 0.35)
            time.sleep(d)
            if proc.poll() is None:
                proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=10.0)
            if proc.returncode == -signal.SIGTERM:
                big_signaled += 1
            strays = sorted(p.name for p in big_dir.glob(".perform-*"))
            if strays:
                big_leaks.append((i, round(d * 1000, 1), proc.returncode, strays))
                for name in strays:
                    try:
                        (big_dir / name).unlink()
                    except OSError:
                        pass
        self.assertGreater(big_signaled, 0, "64MB write: no runs were signaled")
        self.assertEqual(big_leaks, [], f"64MB write staging leaks: {big_leaks[:8]}")

    # R29-2: do several at once member killed by SIGSEGV must clean up background
    # descendants, keep WIFSIGNALED §G2 exit 0/stderr, let siblings finish, and
    # SIGTERM to Perform mid-flight must kill workers and descendants.
    def test_02_r29_2_member_sigsegv_and_sigterm_cleanup(self):
        bg_file = self.base / "s1.bg"
        exe = self.prepare(
            f'do several at once\n'
            f'  2\n'
            f'  repeat\n'
            f'    "a"\n'
            f'    "b"\n'
            f'    run a command\n'
            f'      "/bin/sh"\n'
            f'      "-c"\n'
            f'      "sleep 20 >/dev/null 2>&1 & echo $! >> {bg_file}; kill -SEGV $$"\n'
        )
        bg_pids: list[int] = []
        try:
            r = subprocess.run(exe, cwd=self.work, capture_output=True, text=True, timeout=10.0)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("run a command was stopped by a signal /bin/sh", r.stderr)
            bg_pids = _wait_lines(bg_file, 2, timeout=2.0)
            time.sleep(0.3)
            alive = [(p, _proc_stat(p)) for p in bg_pids if _pid_alive(p)]
            self.assertEqual(alive, [], f"member SIGSEGV left descendants alive: {alive}")
        finally:
            _kill_leftovers(bg_pids)

        # Mixed sibling: one member dies by SIGSEGV after spawning bg sleep;
        # the other completes normally and its output is preserved.
        mix_bg2 = self.base / "mix2.bg"
        mix_ok2 = self.base / "mix2.ok"
        sh_script = self.base / "mix.sh"
        sh_script.write_text(
            "#!/bin/sh\n"
            f"lock={self.base / 'mix.lock'}\n"
            "if mkdir \"$lock\" 2>/dev/null; then\n"
            f"  sleep 20 >/dev/null 2>&1 & echo $! >> {mix_bg2}\n"
            "  kill -SEGV $$\n"
            "else\n"
            "  sleep 0.25\n"
            f"  echo sibling_ok > {mix_ok2}\n"
            "  grep '^SigBlk:' /proc/self/status\n"
            "fi\n"
        )
        sh_script.chmod(0o755)
        exe_mix2 = self.prepare(
            f'do several at once\n'
            f'  2\n'
            f'  repeat\n'
            f'    "a"\n'
            f'    "b"\n'
            f'    run a command\n'
            f'      "{sh_script}"\n'
        )
        mix_pids: list[int] = []
        try:
            r = subprocess.run(exe_mix2, cwd=self.work, capture_output=True, text=True, timeout=10.0)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("run a command was stopped by a signal", r.stderr)
            self.assertTrue(mix_ok2.exists() and mix_ok2.read_text().strip() == "sibling_ok")
            self.assertIn("SigBlk:\t0000000000000000", r.stdout)
            mix_pids = _wait_lines(mix_bg2, 1, timeout=2.0)
            time.sleep(0.3)
            alive = [(p, _proc_stat(p)) for p in mix_pids if _pid_alive(p)]
            self.assertEqual(alive, [], f"mixed member SIGSEGV left bg alive: {alive}")
        finally:
            _kill_leftovers(mix_pids)

        # SIGTERM to Perform mid-flight kills both workers and all bg descendants.
        term_bg = self.base / "term.bg"
        exe_term = self.prepare(
            f'do several at once\n'
            f'  2\n'
            f'  repeat\n'
            f'    "a"\n'
            f'    "b"\n'
            f'    run a command\n'
            f'      "/bin/sh"\n'
            f'      "-c"\n'
            f'      "sleep 25 >/dev/null 2>&1 & echo $! >> {term_bg}; sleep 25"\n'
        )
        proc = subprocess.Popen(
            exe_term, cwd=self.work,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        term_pids: list[int] = []
        try:
            term_pids = _wait_lines(term_bg, 2, timeout=5.0)
            proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5.0)
            self.assertEqual(proc.returncode, -signal.SIGTERM)
            time.sleep(0.4)
            alive = [(p, _proc_stat(p)) for p in term_pids if _pid_alive(p)]
            self.assertEqual(alive, [], f"SIGTERM left worker descendants alive: {alive}")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5.0)
            _kill_leftovers(term_pids)

    # R29-3: cap_begin() must mask termination signals across mkstemp -> register,
    # leaving 0 /tmp/perform-cap-* leaks and SigBlk == 0 afterwards.
    def test_03_r29_3_cap_begin_sigterm_no_leak_and_sigblk_zero(self):
        lines_file = self.work / "cap_items.txt"
        lines_file.write_text("".join(f"{i}\n" for i in range(20000)))
        exe = self.prepare(
            f'read a file\n  "{lines_file}"\n'
            f'repeat\n'
            f'  last\n'
            f'  random token\n'
            f'    "8"\n'
            f'    "ab"\n'
        )

        # Verify cap_begin() masks termination signals across mkstemp -> register.
        cr_src = (ROOT / "compiler" / "compose_runtime.c").read_text()
        cap_start = cr_src.index("static int cap_begin(void)")
        cap_body = cr_src[cap_start:cr_src.index("}", cap_start) + 1]
        self.assertLess(cap_body.index("block_term_sigs"), cap_body.index("mkstemp(tmpl)"))
        self.assertLess(cap_body.index("mkstemp(tmpl)"), cap_body.index("register_active_temp_file(ACTIVE_TEMP_CAP"))
        self.assertLess(cap_body.index("register_active_temp_file(ACTIVE_TEMP_CAP"), cap_body.index("restore_term_sigs"))

        # Track this process's own /proc/<pid>/fd/1 capture file so parallel
        # run_qa.py suites sharing /tmp/perform-cap-* cannot cause false positives.
        rnd = random.Random(2903)
        leaks = []
        signaled = 0
        seen_fd1 = 0
        for i in range(300):
            proc = subprocess.Popen(
                exe, cwd=self.work,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            d = rnd.uniform(0.002, 0.200)
            time.sleep(d)
            fd1 = None
            if proc.poll() is None:
                try:
                    fd1 = os.readlink(f"/proc/{proc.pid}/fd/1")
                except OSError:
                    pass
                proc.send_signal(signal.SIGTERM)
            proc.wait(timeout=5.0)
            if proc.returncode == -signal.SIGTERM:
                signaled += 1
            if fd1 and fd1.startswith("/tmp/perform-cap-"):
                seen_fd1 += 1
                fp = Path(fd1)
                if fp.exists():
                    leaks.append((i, proc.returncode, fd1))
                    try:
                        fp.unlink()
                    except OSError:
                        pass
        self.assertGreater(signaled, 0, "caprace: no runs were signaled")
        self.assertGreater(seen_fd1, 0, "caprace: never observed /tmp/perform-cap-* on fd/1")
        self.assertEqual(leaks, [], f"cap_begin SIGTERM leaks: {leaks[:8]}")

        # Verify SigBlk is completely clear after random token capture.
        exe_blk = self.prepare(
            'random token\n  "8"\n  "ab"\n'
            'run a command\n  "/bin/grep"\n  "^SigBlk:"\n  "/proc/self/status"\n'
        )
        r = subprocess.run(exe_blk, cwd=self.work, capture_output=True, text=True, timeout=5.0)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("SigBlk:\t0000000000000000", r.stdout)

    # R29-4: shim R must reap exited adopted grandchildren immediately mid-command.
    def test_04_r29_4_shim_r_no_midcommand_zombie_pileup(self):
        exe = self.prepare(
            'run a command\n'
            '  "/bin/sh"\n'
            '  "-c"\n'
            '  "i=0; while [ $i -lt 25 ]; do (true &); (sleep 0.05 &); i=$((i+1)); done; sleep 1.5"\n'
        )
        pid, fd = pty.fork()
        if pid == 0:
            os.execv(exe[0], exe)
        out = bytearray()
        try:
            time.sleep(0.8)
            _drain_fd(fd, out, timeout=0.02)
            p_children = _children_of(pid)
            p_zombies = [(cp, cs) for cp, cs in p_children if cs == "Z"]
            self.assertEqual(len(p_children), 1, f"expected 1 shim child under perform, got {p_children}")
            self.assertEqual(p_zombies, [], f"perform zombies mid-command: {p_zombies}")
            shim_pid = p_children[0][0]
            r_children = _children_of(shim_pid)
            r_zombies = [(cp, cs) for cp, cs in r_children if cs == "Z"]
            self.assertEqual(r_zombies, [], f"shim R {shim_pid} zombies mid-command: {r_zombies}")

            deadline = time.monotonic() + 5.0
            status = None
            while time.monotonic() < deadline:
                _drain_fd(fd, out, timeout=0.02)
                got, st_val = os.waitpid(pid, os.WNOHANG)
                if got == pid:
                    status = st_val
                    break
                time.sleep(0.02)
            self.assertIsNotNone(status, "rzomb perform did not exit")
            self.assertTrue(os.WIFEXITED(status) and os.WEXITSTATUS(status) == 0, f"bad exit status {status}")
        finally:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass
            try:
                os.waitpid(pid, 0)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()

