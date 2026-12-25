#!/usr/bin/env python3
"""Deterministic writer between row lookup and write (PER-121 N6)."""
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(os.environ.get("PERFORM_TEST_ROOT", Path(__file__).resolve().parents[3]))
SCRATCH = Path(__file__).resolve().parents[4] / "scratch"


class SQLiteRowRace(unittest.TestCase):
    def setUp(self):
        SCRATCH.mkdir(exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=SCRATCH)
        self.addCleanup(self.tmp.cleanup)
        self.work = Path(self.tmp.name)
        self.db = self.work / "rows.db"
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE items (id INTEGER PRIMARY KEY, k TEXT, v TEXT)')
            conn.execute("INSERT INTO items VALUES (1, 'old', 'original')")
        self.bin = self.work / "bin"
        self.bin.mkdir()
        self.hook = self.work / "hook"
        self.hook.mkdir()
        wrapper = self.hook / "sqlite3"
        wrapper.write_text('''#!/usr/bin/python3
import os, sqlite3, subprocess, sys
script = sys.stdin.buffer.read()
db = os.environ["RACE_DB"]
mode = os.environ["RACE_MODE"]
def writer():
    with sqlite3.connect(db) as conn:
        if mode == "delete":
            conn.execute("DELETE FROM items WHERE id = 1")
        else:
            conn.execute("UPDATE items SET k = 'new' WHERE id = 1")
# On the baseline, inject immediately after the separate selected-id query.
# With the fix, inject before its single transaction starts.
combined = b"BEGIN IMMEDIATE;" in script
if mode != "none" and combined:
    writer()
result = subprocess.run(["/usr/bin/sqlite3", *sys.argv[1:]], input=script,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
sys.stdout.buffer.write(result.stdout)
sys.stderr.buffer.write(result.stderr)
if mode != "none" and not combined and b'SELECT "id" FROM' in script:
    writer()
sys.exit(result.returncode)
''')
        wrapper.chmod(0o755)

    def run_step(self, operation, mode="none"):
        listing = self.work / "step.perform"
        source = (f'{operation}\n  "{self.db}"\n  "items"\n  "k"\n  "old"\n')
        if operation == "change a row":
            source += '  "v"\n  "updated"\n'
        listing.write_text(source)
        build = subprocess.run([sys.executable, str(ROOT / "compiler/compile.py"), str(listing)],
                               cwd=self.bin, capture_output=True, text=True)
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
        env = os.environ.copy()
        env.update(PATH=f'{self.hook}:{env.get("PATH", "")}', RACE_DB=str(self.db), RACE_MODE=mode)
        run = subprocess.run([str(self.bin / "step")], cwd=self.work, env=env, capture_output=True)
        with sqlite3.connect(self.db) as conn:
            rows = conn.execute("SELECT id, k, v FROM items ORDER BY id").fetchall()
        return run.returncode, run.stdout, run.stderr, rows

    def test_change_after_concurrent_delete(self):
        self.assertEqual(self.run_step("change a row", "delete"), (0, b"", b"", []))

    def test_change_after_concurrent_rekey(self):
        self.assertEqual(self.run_step("change a row", "rekey"),
                         (0, b"", b"", [(1, "new", "original")]))

    def test_delete_after_concurrent_rekey(self):
        self.assertEqual(self.run_step("delete a row", "rekey"),
                         (0, b"", b"", [(1, "new", "original")]))

    def test_normal_change(self):
        self.assertEqual(self.run_step("change a row"),
                         (0, b"1\n", b"", [(1, "old", "updated")]))

    def test_normal_delete(self):
        self.assertEqual(self.run_step("delete a row"), (0, b"", b"", []))

    def test_miss_and_multiple_keep_existing_contract(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE items SET k = 'new'")
        for operation in ("change a row", "delete a row"):
            with self.subTest(operation=operation, matches=0):
                self.assertEqual(self.run_step(operation),
                                 (0, b"", b"", [(1, "new", "original")]))
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE items SET k = 'old'")
            conn.execute("INSERT INTO items VALUES (2, 'old', 'second')")
        for operation in ("change a row", "delete a row"):
            with self.subTest(operation=operation, matches=2):
                self.assertEqual(self.run_step(operation),
                                 (1, b"", f"{operation} found more than one row\n".encode(),
                                  [(1, "old", "original"), (2, "old", "second")]))


if __name__ == "__main__":
    unittest.main()
