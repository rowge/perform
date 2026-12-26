"""Existing SQLite writes stay on the inode validated by J1."""
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class SQLiteSwap(unittest.TestCase):
    def test_swap_and_control(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            hook = work / 'hook'
            hook.mkdir()
            wrapper = hook / 'sqlite3'
            wrapper.write_text('''#!/usr/bin/python3
import os, sys
from pathlib import Path
p = Path(os.environ['SWAP_DB'])
p.rename(p.with_name('original.db'))
p.symlink_to('victim.db')
os.execv('/usr/bin/sqlite3', ['/usr/bin/sqlite3', *sys.argv[1:]])
''')
            wrapper.chmod(0o755)
            for operation in ('change a row', 'delete a row', 'save a row'):
                with self.subTest(operation=operation):
                    db = work / 'target.db'
                    victim = work / 'victim.db'
                    for p in (db, victim, work / 'original.db'):
                        p.unlink(missing_ok=True)
                    for path, name in ((db, 'Target'), (victim, 'Victim')):
                        with closing(sqlite3.connect(path)) as conn:
                            conn.executescript('CREATE TABLE items(id INTEGER PRIMARY KEY,name TEXT);'
                                               f"INSERT INTO items VALUES(1,'{name}');")
                    fields = ('  "id"\n  "1"\n  "name"\n  "Changed"\n'
                              if operation == 'change a row' else
                              '  "id"\n  "1"\n' if operation == 'delete a row' else
                              '  "name"\n  "Saved"\n')
                    source = work / 'step.perform'
                    source.write_text(f'{operation}\n  "{db}"\n  "items"\n{fields}')
                    build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                           cwd=work, capture_output=True, text=True)
                    self.assertEqual(build.returncode, 0, build.stderr)
                    env = os.environ.copy()
                    env.update(PATH=f'{hook}:{env.get("PATH", "")}', SWAP_DB=str(db))
                    run = subprocess.run([str(work / 'step')], env=env, capture_output=True)
                    self.assertEqual(run.returncode, 1, run.stderr)
                    original = work / 'original.db'
                    with closing(sqlite3.connect(original)) as conn:
                        actual = conn.execute('SELECT name FROM items ORDER BY id').fetchall()
                    expected = [('Target',)]
                    self.assertEqual(actual, expected)
                    with closing(sqlite3.connect(victim)) as conn:
                        self.assertEqual(conn.execute('SELECT name FROM items').fetchall(), [('Victim',)])
                    db.unlink()
                    with closing(sqlite3.connect(db)) as conn:
                        conn.executescript("CREATE TABLE items(id INTEGER PRIMARY KEY,name TEXT);"
                                           "INSERT INTO items VALUES(1,'Target');")
                    control = subprocess.run([str(work / 'step')], capture_output=True)
                    self.assertEqual(control.returncode, 0, control.stderr)
                    with closing(sqlite3.connect(db)) as conn:
                        rows = conn.execute('SELECT name FROM items ORDER BY id').fetchall()
                    expected_control = ([] if operation == 'delete a row' else
                                        [('Target',), ('Saved',)] if operation == 'save a row' else
                                        [('Changed',)])
                    self.assertEqual(rows, expected_control)

    def test_aliases_and_wal(self):
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            real = work / 'real'
            real.mkdir()
            parent_link = work / 'parent-link'
            parent_link.symlink_to(real, target_is_directory=True)
            for kind in ('parent', 'final', 'hardlink', 'wal'):
                with self.subTest(kind=kind):
                    db = real / f'{kind}.db'
                    conn = sqlite3.connect(db)
                    if kind == 'wal':
                        self.assertEqual(conn.execute('PRAGMA journal_mode=WAL').fetchone()[0], 'wal')
                    conn.executescript('CREATE TABLE items(id INTEGER PRIMARY KEY,name TEXT);'
                                       "INSERT INTO items VALUES(1,'Target');")
                    path = db
                    if kind == 'parent':
                        path = parent_link / db.name
                    elif kind == 'final':
                        path = work / 'final.db'
                        path.symlink_to(db)
                    elif kind == 'hardlink':
                        path = work / 'hard.db'
                        os.link(db, path)
                    source = work / 'alias.perform'
                    source.write_text(f'change a row\n  "{path}"\n  "items"\n'
                                      '  "id"\n  "1"\n  "name"\n  "Changed"\n')
                    build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                           cwd=work, capture_output=True)
                    self.assertEqual(build.returncode, 0, build.stderr)
                    run = subprocess.run([str(work / 'alias')], capture_output=True)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertEqual(conn.execute('SELECT name FROM items').fetchone()[0], 'Changed')
                    conn.close()
