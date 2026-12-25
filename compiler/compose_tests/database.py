import shutil
import subprocess

from .common import expect, note_skip


def rows(folder):
        fails = 0
        # These runs need sqlite3. A missing database does not. A miss
        # finishes. A failure of the step still exits.
        fails += expect(
            folder, "save-row-text",
            """save a row
  "rows.db"
  "people"
  "name"
  "Ada"
hand back a result
  last
""",
            b"1\n",
            b"",
            0,
            needs="sqlite3",
        )
        fails += expect(
            folder, "find-row-miss",
            """find a row
  "missing-rows.db"
  "people"
  "name"
  "Ada"
choose
  last
  ---
  hand back a result
    "found"
  ---
  hand back a result
    "missed"
""",
            b"missed\n",
            b"",
            0,
        )
        fails += expect(
            folder, "change-row-miss",
            """change a row
  "missing-rows.db"
  "people"
  "name"
  "Ada"
  "note"
  "there"
hand back a result
  last
""",
            b"",
            b"",
            0,
        )
        fails += expect(
            folder, "row-round",
            """save a row
  "round.db"
  "people"
  "name"
  "Ada"
  "note"
  "hello"
hand back a result
  last
find a row
  "round.db"
  "people"
  "name"
  "Ada"
hand back a result
  last
change a row
  "round.db"
  "people"
  "name"
  "Ada"
  "note"
  "there"
find a row
  "round.db"
  "people"
  "name"
  "Ada"
hand back a result
  last
delete a row
  "round.db"
  "people"
  "name"
  "Ada"
delete a row
  "round.db"
  "people"
  "name"
  "Ada"
find a row
  "round.db"
  "people"
  "name"
  "Ada"
choose
  last
  ---
  hand back a result
    "found"
  ---
  hand back a result
    "missed"
""",
            b"1\n1\nAda\nhello\n1\nAda\nthere\nmissed\n",
            b"",
            0,
            needs="sqlite3",
        )
        return fails


def missing(folder):
        fails = 0
        if shutil.which("sqlite3") is None:
            note_skip("save-missing-table", "sqlite3")
            note_skip("save-missing-table-block", "sqlite3")
            note_skip("find-missing-table", "sqlite3")
        else:
            subprocess.run(
                [
                    "sqlite3",
                    "rows.db",
                    "CREATE TABLE other(id INTEGER PRIMARY KEY, x TEXT);",
                ],
                cwd=folder,
                check=True,
            )
            fails += expect(
                folder, "save-missing-table",
                """save a row
  "rows.db"
  "invites"
  "code"
  "abc"
""",
                b"1\n",
                b"",
                0,
                needs="sqlite3",
            )
            (folder / "rows.db").unlink()
            subprocess.run(
                [
                    "sqlite3",
                    "rows.db",
                    "CREATE TABLE other(id INTEGER PRIMARY KEY, x TEXT);",
                ],
                cwd=folder,
                check=True,
            )
            fails += expect(
                folder, "save-missing-table-block",
                """do several in order and stop at the first failure
  save a row
    "rows.db"
    "invites"
    "code"
    "abc"
  hand back a result
    "skipped"
hand back a result
  "after"
""",
                b"skipped\nafter\n",
                b"",
                0,
                needs="sqlite3",
            )
            (folder / "rows.db").unlink()
            subprocess.run(
                [
                    "sqlite3",
                    "rows.db",
                    "CREATE TABLE other(id INTEGER PRIMARY KEY);",
                ],
                cwd=folder,
                check=True,
            )
            fails += expect(
                folder, "find-missing-table",
                """find a row
  "rows.db"
  "invites"
  "code"
  "abc"
""",
                b"",
                b"",
                0,
                needs="sqlite3",
            )
        return fails
