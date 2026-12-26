"""Regression for persistent checker names and branch isolation."""

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "reader"))
import check
import read


def checked(source):
    return check.check_bundle(read.parse_source_bytes(source.encode()))


class NamesLinearTests(unittest.TestCase):
    def test_flat_hardened_build_and_run(self):
        times = {}
        (ROOT / "scratch/tmp").mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=ROOT / "scratch/tmp") as directory:
            work = Path(directory)
            env = os.environ.copy()
            env["PERFORM_CACHE_DIR"] = str(work / "cache")
            env["TMPDIR"] = str(work)
            warmup = work / "warmup.perform"
            warmup.write_text('name a value\n  x\n  "x"\n')
            warm = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(warmup)],
                                  capture_output=True, text=True, env=env, cwd=work)
            self.assertEqual(warm.returncode, 0, warm.stdout + warm.stderr)
            for count in (1000, 3000):
                listing = work / f"names{count}.perform"
                listing.write_text("".join(f'name a value\n  n{i}\n  "x"\n' for i in range(count)))
                started = time.monotonic()
                build = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(listing)],
                                       capture_output=True, text=True, env=env, cwd=work)
                times[count] = time.monotonic() - started
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                run = subprocess.run([str(listing.with_suffix(""))], capture_output=True, env=env)
                self.assertEqual(run.returncode, 0, run.stderr)
        self.assertLess(times[3000], 2.5)
        self.assertLess(times[3000], times[1000] * 4)

    def test_branch_isolation_and_signature(self):
        base = check.FlowState()
        base.names["x"] = check.Binding(1, 1, frozenset({"text"}), empty_seed=True)
        sibling = base.clone()
        branch = base.clone()
        branch.names["x"] = check.replace(branch.names["x"], protected=True,
                                           time_ok=True, empty_seed=False, kinds=frozenset({"number"}))
        branch.names["y"] = check.Binding(2, 2)
        self.assertEqual(base.sig(), sibling.sig())
        self.assertNotEqual(branch.sig(), sibling.sig())
        self.assertTrue(sibling.names["x"].empty_seed)
        self.assertFalse(sibling.names["x"].protected)
        self.assertNotIn("y", sibling.names)
        merged = check._merge_states([branch, sibling], None)
        self.assertNotIn("y", merged.names)
        self.assertTrue(merged.names["x"].protected)
        self.assertFalse(merged.names["x"].time_ok)
        self.assertFalse(merged.names["x"].empty_seed)

    def test_nested_choose_repeat_many_names(self):
        prefix = "".join(f'name a value\n  n{i}\n  "x"\n' for i in range(300))
        body = ('choose\n  "yes"\n  ---\n  repeat\n    "a"\n    "b"\n'
                '    hand back a result\n      this item\n  ---\n  hand back a result\n    "z"\n')
        checked(prefix + body)


if __name__ == "__main__":
    unittest.main()
