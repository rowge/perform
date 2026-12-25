import os

from .common import compile_one, expect, run_one, write_listing


def write(folder):
        fails = 0
        whole = '''write a table
{mode}  whole
  "whole.csv"
  columns
  "team"
  "alias"
  "name"
  row
  "ops"
  ""
  "Grace \\"Admiral\\" Hopper"
  row
  "a,b"
  "x"
  "Ada"
  row
  "c"
  "d"
  "Eve"
'''
        for mode, empty in (("  minimal quotes\n", b""), ("", b'""')):
            name = "table-whole-minimal" if empty == b"" else "table-whole-default"
            (folder / "whole.csv").write_bytes(b"old,bytes\n")
            wanted = (b'team,alias,name\nops,' + empty
                      + b',"Grace ""Admiral"" Hopper"\n"a,b",x,Ada\nc,d,Eve\n')
            fails += expect(folder, name, whole.format(mode=mode), wanted, b"", 0)
            if (folder / "whole.csv").read_bytes() != wanted:
                print("FAIL", name, "file")
                fails += 1
            else:
                print("ok ", name, "file")
        (folder / "bad-cell.txt").write_bytes(b"two\nlines\n")
        bad = '''read a file
  "bad-cell.txt"
name a value
  bad
write a table
  whole
  "whole.csv"
  columns
  "id"
  row
  "ok"
  row
  bad
'''
        for exists in (True, False):
            destination = folder / "whole.csv"
            if exists:
                destination.write_bytes(b"old,bytes\n")
            else:
                destination.unlink()
            name = "table-whole-invalid-existing" if exists else "table-whole-invalid-missing"
            fails += expect(folder, name, bad, b"", b"write a table could not write whole.csv\n", 1)
            if (destination.read_bytes() if exists else destination.exists()) != (b"old,bytes\n" if exists else False):
                print("FAIL", name, "atomic file")
                fails += 1
            else:
                print("ok ", name, "atomic file")
        destination = folder / "whole.csv"
        short_row = '''write a table
  whole
  "whole.csv"
  columns
  "id"
  "name"
  row
  "1"
  "Ada"
  row
  "2"
'''
        for exists in (True, False):
            if exists:
                destination.write_bytes(b"old,bytes\n")
            else:
                destination.unlink()
            name = "table-whole-short-existing" if exists else "table-whole-short-missing"
            built = compile_one(folder, write_listing(folder, name, short_row))
            if (built is None or built.returncode != 1 or built.stdout != b""
                    or b'row needs one cell per column' not in built.stderr
                    or (destination.read_bytes() if exists else destination.exists())
                    != (b"old,bytes\n" if exists else False)):
                print("FAIL", name, None if built is None else built.stderr)
                fails += 1
            else:
                print("ok ", name, "rejected without a write")
        # CP-3 confirmed compiler bugs. Each listing is one of those cases.
        (folder / "cp3-rows.csv").write_bytes(b"name,n\nada,1\n")
        fails += expect(
            folder, "table-write-last",
            """write a table
  "cp3-rows.csv"
  "bob"
  "3"
""",
            b"name,n\nada,1\nbob,3\n",
            b"",
            0,
        )
        (folder / "cp3-quiet.csv").write_bytes(b"name\n")
        fails += expect(
            folder, "table-write-named-quiet",
            '''write a table as updated
  "cp3-quiet.csv"
  "ada"
''',
            b"", b"", 0,
        )
        if (folder / "cp3-quiet.csv").read_bytes() != b"name\nada\n":
            print("FAIL table-write-named-quiet file")
            fails += 1
        else:
            print("ok  table-write-named-quiet file")
        fails += expect(
            folder, "table-write-columns-then-row",
            """write a table
  columns
  "cp3-new.csv"
  "a"
  "b"
write a table
  "cp3-new.csv"
  "1"
  "2"
""",
            b"a,b\n1,2\n",
            b"",
            0,
        )
        (folder / "cp3-empty.csv").write_bytes(b"name,n\n")
        fails += expect(
            folder, "table-write-empty-cell",
            """write a table
  "cp3-empty.csv"
  ""
  "5"
""",
            b'name,n\n"",5\n',
            b"",
            0,
        )
        (folder / "nl-table.txt").write_bytes(b"nl-rows.csv\n")
        (folder / "nl-rows.csv").write_bytes(b"id\n")
        fails += expect(
            folder, "table-stored-newline",
            """read a file
  "nl-table.txt"
name a value
  target
write a table
  target
  "job"
""",
            b"id\njob\n",
            b"",
            0,
        )
        if (folder / "nl-rows.csv").read_bytes() != b"id\njob\n":
            print("FAIL table-stored-newline file")
            fails += 1
        else:
            print("ok  table-stored-newline file")
        newline_names = [name for name in os.listdir(folder) if name.endswith("\n")]
        if newline_names:
            print("FAIL table-stored-newline names", newline_names)
            fails += 1
        else:
            print("ok  table-stored-newline names")
        (folder / "no-nl.csv").write_bytes(b"id")
        fails += expect(
            folder, "table-append-missing-newline",
            """write a table
  "no-nl.csv"
  "job"
""",
            b"id\njob\n",
            b"",
            0,
        )
        if (folder / "no-nl.csv").read_bytes() != b"id\njob\n":
            print("FAIL table-append-missing-newline file")
            fails += 1
        else:
            print("ok  table-append-missing-newline file")
        jobs = "\n".join(f'    "job{i}"' for i in range(24))
        listing = f"""write a table
  columns
  "parallel-rows.csv"
  "id"
do several at once
  "6"
  repeat
{jobs}
    write a table
      "parallel-rows.csv"
      last
"""
        want = ["id"] + [f"job{i}" for i in range(24)]
        for attempt in range(3):
            if (folder / "parallel-rows.csv").exists():
                (folder / "parallel-rows.csv").unlink()
            path = write_listing(folder, f"table-parallel-append-{attempt}", listing)
            built = compile_one(folder, path)
            if built is None or built.returncode != 0:
                print("FAIL compile", f"table-parallel-append-{attempt}")
                fails += 1
                continue
            ran = run_one(folder / f"table-parallel-append-{attempt}", timeout=30)
            if ran is None or ran.returncode != 0:
                print("FAIL table-parallel-append", attempt, None if ran is None else ran.returncode)
                fails += 1
                continue
            got = (folder / "parallel-rows.csv").read_text().splitlines()
            if sorted(got) != sorted(want) or len(got) != len(want):
                print("FAIL table-parallel-append rows", attempt, got)
                fails += 1
            else:
                print("ok  table-parallel-append", attempt, ran.returncode)
        return fails


def columns(folder):
        fails = 0
        (folder / "cp3-table.csv").write_bytes(b"name,n\nada,1\nbob,2\n")
        fails += expect(
            folder, "table-column-repeat",
            """read a table
  "cp3-table.csv"
repeat
  last
  read a table
    column
    "n"
    last
  hand back a result
    last
""",
            b"1\n2\n",
            b"",
            0,
        )
        (folder / "cp3-short.csv").write_bytes(b"name,n,note\nada,1\n")
        fails += expect(
            folder, "table-column-empty",
            """read a table
  "cp3-short.csv"
repeat
  last
  read a table
    column
    "zzz"
    last
  choose
    last
    ---
    hand back a result
      "full"
    ---
    hand back a result
      "empty"
  read a table
    column
    "note"
    last
  choose
    last
    ---
    hand back a result
      "full"
    ---
    hand back a result
      "empty"
""",
            b"empty\nempty\n",
            b"",
            0,
        )
        (folder / "cp3-quoted.csv").write_bytes(b'name,note\n"a,b",x\n')
        fails += expect(
            folder, "table-column-quoted",
            """read a table
  "cp3-quoted.csv"
repeat
  last
  read a table
    column
    "name"
    last
  compare
    last
    "a,b"
    equal
""",
            b"yes\n",
            b"",
            0,
        )
        return fails


def cells(folder):
        fails = 0
        (folder / "rows.csv").write_bytes(b"name,n\n")
        fails += expect(
            folder, "table-stored-cells",
            """name a value
  who
  "eve"
random number
  "1"
write a table
  "rows.csv"
  who
  last
""",
            b"name,n\neve,0\n",
            b"",
            0,
        )
        (folder / "rows.csv").write_bytes(b"name\n")
        (folder / "q.yaml").write_bytes(b'q: say "hi"\n')
        fails += expect(
            folder, "table-quoted-cell",
            """read a config file
  "q.yaml"
  "q"
write a table
  "rows.csv"
  last
""",
            b'name\n"say ""hi"""\n',
            b"",
            0,
        )
        return fails
