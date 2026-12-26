"""A committed delete reports success for TEXT primary keys."""
from pathlib import Path
from contextlib import closing
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class SQLiteTextId(unittest.TestCase):
    def test_text_and_integer_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            for value in ('alpha', "quo'te", 'line\nbreak', 'é', '123', 1):
                with self.subTest(value=value):
                    db = work / 'rows.db'
                    db.unlink(missing_ok=True)
                    with closing(sqlite3.connect(db)) as conn, conn:
                        conn.execute(f'CREATE TABLE items(id {"INTEGER" if isinstance(value, int) else "TEXT"} PRIMARY KEY, name TEXT)')
                        conn.execute('INSERT INTO items VALUES (?, ?)', (value, 'A'))
                    source = work / 'step.perform'
                    source.write_text(f'delete a row\n  "{db}"\n  "items"\n  "name"\n  "A"\n')
                    build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                           cwd=work, capture_output=True, text=True)
                    self.assertEqual(build.returncode, 0, build.stderr)
                    run = subprocess.run([str(work / 'step')], capture_output=True)
                    self.assertEqual((run.returncode, run.stderr), (0, b''))
                    with closing(sqlite3.connect(db)) as conn, conn:
                        self.assertEqual(conn.execute('SELECT COUNT(*) FROM items').fetchone()[0], 0)
