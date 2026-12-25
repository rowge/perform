#!/usr/bin/env python3
"""R30 regression suite covering R30-1 (worker subreaper zombie reaping) and raw NUL bytes."""
import glob
import os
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


class R30WaveTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(tempfile.mkdtemp(prefix="r30-wave-"))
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

    def test_01_no_raw_nul_bytes_in_runtime(self):
        hits = []
        for pattern in ("*.c", "*.inc", "*.h"):
            for path_str in sorted(glob.glob(str(ROOT / "compiler" / "runtime" / pattern))):
                data = Path(path_str).read_bytes()
                count = data.count(b"\x00")
                if count:
                    rel = Path(path_str).relative_to(ROOT)
                    lines = [i for i, ln in enumerate(data.splitlines(), 1) if b"\x00" in ln]
                    hits.append((str(rel), count, lines))
        self.assertEqual(hits, [], f"raw NUL bytes in runtime sources: {hits}")

    def test_02_r30_1_worker_spawns_40_and_200_no_zombies(self):
        for n in (40, 200):
            with self.subTest(n=n):
                pid_file = self.base / f"worker_{n}.pid"
                ready_file = self.base / f"ready_{n}"
                exe = self.prepare(
                    'do several at once\n'
                    '  1\n'
                    '  repeat\n'
                    '    "a"\n'
                    '    run a command\n'
                    '      "/bin/sh"\n'
                    '      "-c"\n'
                    f'      "echo $PPID > {pid_file}; i=0; while [ $i -lt {n} ]; do (true &); i=$((i+1)); done; sleep 0.3; echo ready > {ready_file}; sleep 1.0"\n'
                )
                proc = subprocess.Popen(
                    exe, cwd=self.work,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                )
                try:
                    wpid = int(_wait_file(pid_file, timeout=5.0))
                    _wait_file(ready_file, timeout=5.0)
                    time.sleep(0.15)
                    kids = _children_of(wpid)
                    zombies = [(p, st) for p, st in kids if st == "Z"]
                    out, err = proc.communicate(timeout=10.0)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertEqual(
                        zombies, [],
                        f"n={n}: worker {wpid} kept {len(zombies)} zombies mid-command (total children={len(kids)})",
                    )
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=5.0)

    def test_03_r30_1_worker_100_cmd_loop_no_zombies(self):
        pid_file = self.base / "loop_worker.pid"
        ready_file = self.base / "loop_ready"
        items = "\n".join(f'      "{i}"' for i in range(100))
        exe = self.prepare(
            'do several at once\n'
            '  1\n'
            '  repeat\n'
            '    "w"\n'
            '    repeat\n'
            f'{items}\n'
            '      run a command\n'
            '        "/bin/sh"\n'
            '        "-c"\n'
            '        "(true &)"\n'
            '    run a command\n'
            '      "/bin/sh"\n'
            '      "-c"\n'
            f'      "echo $PPID > {pid_file}; sleep 0.3; echo ready > {ready_file}; sleep 0.8"\n'
        )
        proc = subprocess.Popen(
            exe, cwd=self.work,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            wpid = int(_wait_file(pid_file, timeout=10.0))
            _wait_file(ready_file, timeout=5.0)
            time.sleep(0.1)
            kids = _children_of(wpid)
            zombies = [(p, st) for p, st in kids if st == "Z"]
            out, err = proc.communicate(timeout=10.0)
            self.assertEqual(proc.returncode, 0, err)
            self.assertEqual(
                zombies, [],
                f"100-cmd loop: worker {wpid} kept {len(zombies)} zombies (total children={len(kids)})",
            )
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate(timeout=5.0)

    def test_04_r30_1_member_sigsegv_cleanup_and_sibling_ok(self):
        bg_file = self.base / "segv.bg"
        ok_file = self.base / "sib.ok"
        sh_script = self.base / "mix_r30.sh"
        sh_script.write_text(
            "#!/bin/sh\n"
            f"lock={self.base / 'mix_r30.lock'}\n"
            "if mkdir \"$lock\" 2>/dev/null; then\n"
            f"  sleep 20 >/dev/null 2>&1 & echo $! >> {bg_file}\n"
            f"  setsid sleep 20 >/dev/null 2>&1 & echo $! >> {bg_file}\n"
            "  kill -SEGV $$\n"
            "else\n"
            "  sleep 0.25\n"
            f"  echo sibling_ok > {ok_file}\n"
            "  grep '^SigBlk:' /proc/self/status\n"
            "fi\n"
        )
        sh_script.chmod(0o755)
        exe = self.prepare(
            'do several at once\n'
            '  2\n'
            '  repeat\n'
            '    "a"\n'
            '    "b"\n'
            '    run a command\n'
            f'      "{sh_script}"\n'
        )
        bg_pids: list[int] = []
        try:
            r = subprocess.run(exe, cwd=self.work, capture_output=True, text=True, timeout=10.0)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("run a command was stopped by a signal", r.stderr)
            self.assertTrue(ok_file.exists() and ok_file.read_text().strip() == "sibling_ok")
            self.assertIn("SigBlk:\t0000000000000000", r.stdout)
            bg_pids = _wait_lines(bg_file, 2, timeout=2.0)
            time.sleep(0.3)
            alive = [(p, _proc_stat(p)) for p in bg_pids if _pid_alive(p)]
            self.assertEqual(alive, [], f"member SIGSEGV left descendants alive: {alive}")
        finally:
            _kill_leftovers(bg_pids)

    def test_05_r30_1_already_reparented_leftover_survives_later_sigsegv(self):
        left_file = self.base / "left.bg"
        cmd2_file = self.base / "cmd2.bg"
        exe = self.prepare(
            'do several at once\n'
            '  1\n'
            '  repeat\n'
            '    "w"\n'
            '    run a command\n'
            '      "/bin/sh"\n'
            '      "-c"\n'
            f'      "sleep 25 >/dev/null 2>&1 & echo $! > {left_file}"\n'
            '    run a command\n'
            '      "/bin/sh"\n'
            '      "-c"\n'
            f'      "sleep 0.1; sleep 25 >/dev/null 2>&1 & echo $! > {cmd2_file}; kill -SEGV $$"\n'
        )
        pids: list[int] = []
        try:
            r = subprocess.run(exe, cwd=self.work, capture_output=True, text=True, timeout=10.0)
            self.assertEqual(r.returncode, 0, r.stderr)
            left_pid = int(_wait_file(left_file, timeout=2.0))
            cmd2_pid = int(_wait_file(cmd2_file, timeout=2.0))
            pids = [left_pid, cmd2_pid]
            time.sleep(0.3)
            self.assertTrue(_pid_alive(left_pid), f"already-reparented leftover {left_pid} was killed")
            self.assertFalse(_pid_alive(cmd2_pid), f"cmd2 child {cmd2_pid} survived SIGSEGV")
        finally:
            _kill_leftovers(pids)


if __name__ == "__main__":
    unittest.main()
