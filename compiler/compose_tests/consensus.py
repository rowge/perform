from .common import compile_one, compile_rejected, expect, write_listing
from .listen import prove_listen_paths


def prove_consensus_hand_repeat(folder):
    """CRIT-3, CRIT-4, CRIT-5, and CRIT-10 hand-back and repeat regressions."""
    fails = 0
    fails += expect(
        folder, "hand-install-count",
        """hand back a result
  "Inst"
count
  "count of Inst lines"
""",
        b"Inst\n1\n",
        b"",
        0,
    )
    fails += expect(
        folder, "hand-install-sort",
        """split and join lines
  "old"
  "stale"
hand back a result
  "new"
sort lines
  a to z
""",
        b"new\nnew\n",
        b"",
        0,
    )
    fails += expect(
        folder, "hand-install-text",
        """hand back a result
  "x"
hand back a result
  last
""",
        b"x\nx\n",
        b"",
        0,
    )
    fails += expect(
        folder, "hand-final-once",
        """hand back a result
  "only"
""",
        b"only\n",
        b"",
        0,
    )
    fails += expect(
        folder, "hand-empty-literal",
        """hand back a result
  ""
""",
        b"\n",
        b"",
        0,
    )
    fails += expect(
        folder, "hand-empty-name",
        """name a value
  blank
  ""
hand back a result
  blank
""",
        b"",
        b"",
        0,
    )
    fails += expect(
        folder, "empty-hand-test",
        """hand back a result
  "old"
choose
  hand back a result
    "the video files"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"old\nmiss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "empty-hand-control",
        """choose
  hand back a result
    "the video files"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "empty-hand-root",
        """split and join lines
  "old"
  "stale"
hand back a result
  "the video files"
count
  "count of old lines"
""",
        b"0\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-hand-empty-literal",
        """choose
  hand back a result
    ""
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-hand-empty-literal-prior",
        """hand back a result
  "old"
choose
  hand back a result
    ""
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"old\nmiss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-empty-list-prior",
        """hand back a result
  "old"
choose
  hand back a result
    "the video files"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"old\nmiss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-nl",
        """choose
  hand back a result
    ""
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-nl-nl",
        """choose
  hand back a result
    ""
    ""
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"held\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-spaces",
        """name a value
  pad
  " "
choose
  pad
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-zero",
        """name a value
  zero
  "0"
choose
  zero
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-zero-bytes",
        """choose
  hand back a result
    "the video files"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-failed-miss",
        """choose
  read a file
    "missing-choose-failed.txt"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "miss"
""",
        b"miss\n",
        b"read a file could not read missing-choose-failed.txt\n",
        0,
    )
    mixed_hand = """repeat
  "a"
  "b"
  choose
    compare
      last
      "b"
      equal
    ---
    hand back a result
      "sent"
    ---
    math
      "1"
      "1"
      add
count
  "count of 2 lines"
"""
    mixed_hand_rev = mixed_hand.replace('"b"', '"a"', 1)
    fails += expect(folder, "repeat-mixed-hand", mixed_hand, b"sent\n1\n", b"", 0)
    fails += expect(folder, "repeat-mixed-hand-rev", mixed_hand_rev, b"sent\n1\n", b"", 0)
    named = """repeat
  "a"
  "b"
  math
    "1"
    "1"
    add
  name a value
    temp
count
  "count of 2 lines"
"""
    fails += expect(folder, "repeat-named-count", named, b"2\n", b"", 0)
    fails += expect(
        folder, "once-named-count",
        """do several at once
  "1"
  repeat
    "a"
    "b"
    math
      "1"
      "1"
      add
    name a value
      temp
count
  "count of 2 lines"
""",
        b"2\n",
        b"",
        0,
    )
    mixed_named = """repeat
  "a"
  "b"
  math
    "1"
    "1"
    add
  choose
    compare
      last
      "b"
      equal
    ---
    name a value
      temp
    ---
    math
      "1"
      "1"
      add
count
  "count of 2 lines"
"""
    fails += expect(folder, "repeat-mixed-named-count", mixed_named, b"2\n", b"", 0)
    fails += expect(
        folder, "repeat-mixed-named-count-rev",
        mixed_named.replace('"b"', '"a"', 1),
        b"2\n",
        b"",
        0,
    )
    fails += expect(
        folder, "once-mixed-named-count",
        """do several at once
  "1"
  repeat
    "a"
    "b"
    math
      "1"
      "1"
      add
    choose
      compare
        last
        "b"
        equal
      ---
      name a value
        temp
      ---
      math
        "1"
        "1"
        add
count
  "count of 2 lines"
""",
        b"2\n",
        b"",
        0,
    )
    fails += expect(
        folder, "once-mixed-named-count-rev",
        """do several at once
  "1"
  repeat
    "a"
    "b"
    math
      "1"
      "1"
      add
    choose
      compare
        last
        "a"
        equal
      ---
      name a value
        temp
      ---
      math
        "1"
        "1"
        add
count
  "count of 2 lines"
""",
        b"2\n",
        b"",
        0,
    )
    mixed_print = """repeat
  "a"
  "b"
  math
    "1"
    "1"
    add
  choose
    compare
      last
      "b"
      equal
    ---
    name a value
      temp
    ---
    math
      "1"
      "1"
      add
"""
    fails += expect(folder, "repeat-mixed-print", mixed_print, b"2\n", b"", 0)
    fails += expect(
        folder, "repeat-mixed-print-rev",
        mixed_print.replace('"b"', '"a"', 1),
        b"2\n",
        b"",
        0,
    )
    fails += expect(
        folder, "once-mixed-print",
        """do several at once
  "1"
  repeat
    "a"
    "b"
    math
      "1"
      "1"
      add
    choose
      compare
        last
        "b"
        equal
      ---
      name a value
        temp
      ---
      math
        "1"
        "1"
        add
""",
        b"2\n",
        b"",
        0,
    )
    fails += expect(
        folder, "once-mixed-print-rev",
        """do several at once
  "1"
  repeat
    "a"
    "b"
    math
      "1"
      "1"
      add
    choose
      compare
        last
        "a"
        equal
      ---
      name a value
        temp
      ---
      math
        "1"
        "1"
        add
""",
        b"2\n",
        b"",
        0,
    )
    fails += expect(
        folder, "repeat-named-silent",
        """repeat
  "a"
  "b"
  math
    "1"
    "1"
    add
  name a value
    temp
""",
        b"",
        b"",
        0,
    )
    fails += expect(
        folder, "repeat-hand-once",
        """repeat
  "a"
  "b"
  hand back a result
    last
""",
        b"a\nb\n",
        b"",
        0,
    )
    fails += expect(
        folder, "row-none-loop",
        """find a row
  "absent-row.db"
  "items"
  "id"
  "1"
repeat
  last
  hand back a result
    "visited"
""",
        b"",
        b"",
        0,
        needs="sqlite3",
    )
    fails += expect(
        folder, "row-none-once",
        """find a row
  "absent-row.db"
  "items"
  "id"
  "1"
do several at once
  "1"
  repeat
    last
    hand back a result
      "visited"
""",
        b"",
        b"",
        0,
        needs="sqlite3",
    )
    fails += expect(
        folder, "match-none-loop",
        """match a pattern
  whole
  "(z)"
  "a"
repeat
  last
  hand back a result
    "ran"
""",
        b"",
        b"",
        0,
    )
    fails += expect(
        folder, "row-many-loop",
        """save a row
  "many.db"
  "items"
  "title"
  "apple"
  "color"
  "red"
find a row
  "many.db"
  "items"
  "title"
  "apple"
repeat
  last
  hand back a result
    "visited"
""",
        b"visited\nvisited\nvisited\n",
        b"",
        0,
        needs="sqlite3",
    )
    fails += expect(
        folder, "row-many-once",
        """save a row
  "many-once.db"
  "items"
  "title"
  "apple"
  "color"
  "red"
find a row
  "many-once.db"
  "items"
  "title"
  "apple"
do several at once
  "1"
  repeat
    last
    hand back a result
      "visited"
""",
        b"visited\nvisited\nvisited\n",
        b"",
        0,
        needs="sqlite3",
    )
    fails += expect(
        folder, "quoted-row-member",
        """find a row
  "absent-row.db"
  "items"
  "id"
  "1"
repeat
  "the row"
  hand back a result
    last
""",
        b"the row\n",
        b"",
        0,
        needs="sqlite3",
    )
    fails += expect(
        folder, "blank-line-member",
        """repeat
  ""
  hand back a result
    "visited"
""",
        b"visited\n",
        b"",
        0,
    )
    fails += prove_listen_paths(
        folder,
        "empty-reply",
        """listen for HTTP
  "18121"
  GET
  "/value"
  math
    "2"
    "3"
    add
  GET
  "/empty"
  choose
    "yes"
    ---
    hand back a result
      "the video files"
    ---
    nothing
  GET
  "/direct"
  hand back a result
    "the video files"
""",
        18121,
        (
            ("/empty", b""),
            ("/value", b"5\n"),
            ("/direct", b""),
            ("/empty", b""),
        ),
    )
    fails += prove_listen_paths(
        folder,
        "reply-empty-literal",
        """listen for HTTP
  "18122"
  GET
  "/blank"
  hand back a result
    ""
""",
        18122,
        (("/blank", b"\n"),),
    )
    return fails


def prove_consensus_checker(folder):
    """G-2, G-3, G-6, CRIT-6 settled cases, and CRIT-8 checker regressions."""
    fails = 0

    def compiled(name, listing):
        work = folder / name
        work.mkdir()
        path = write_listing(work, name, listing)
        built = compile_one(work, path)
        return (
            built is not None
            and built.returncode == 0
            and (work / name).is_file()
        ), built

    def reject(name, listing, needle):
        work = folder / name
        work.mkdir()
        rejected, built = compile_rejected(work, listing, name)
        text = b""
        if built is not None:
            text = built.stdout + built.stderr
        ok = rejected and needle.encode() in text
        print(("ok " if ok else "FAIL "), name, None if built is None else built.returncode)
        if not ok:
            if built is not None:
                print(built.stdout.decode()[-400:])
                print(built.stderr.decode()[-400:])
            return 1
        return 0

    pairs = (
        (
            "compare",
            """compare
  "2"
  "10"
  "{word}"
""",
            "less than",
        ),
        (
            "math",
            """math
  "2"
  "3"
  "{word}"
""",
            "add",
        ),
        (
            "sort",
            """split and join lines
  "z"
  "a"
sort lines
  "{word}"
""",
            "a to z",
        ),
        (
            "keep",
            """split and join lines
  "z"
  "a"
keep lines
  "{word}"
  "1"
""",
            "first",
        ),
        (
            "timeop",
            """change a time
  "0"
  "{word}"
  "1 day"
""",
            "add",
        ),
        (
            "span",
            """change a time
  "0"
  add
  "{word}"
""",
            "1 day",
        ),
        (
            "nothing",
            """split and join lines
  "prior"
  "value"
choose
  "yes"
  ---
  "{word}"
  ---
  nothing
""",
            "nothing",
        ),
        (
            "zip",
            """zip and unzip
  "{word}"
  "dir"
  "file"
""",
            "zip",
        ),
        (
            "match",
            """match a pattern
  "{word}"
  "b"
  "abc"
""",
            "search",
        ),
        (
            "age",
            """find files by age
  "{word}"
  "1 day"
""",
            "older than",
        ),
        (
            "agespan",
            """find files by age
  older than
  "{word}"
""",
            "1 day",
        ),
        (
            "size",
            """find files by size
  "{word}"
  "1 KB"
""",
            "larger than",
        ),
        (
            "sizespan",
            """find files by size
  larger than
  "{word}"
""",
            "1 KB",
        ),
        (
            "mode",
            """find files by permission
  "{word}"
""",
            "owner can read",
        ),
        (
            "date",
            """read a written time
  "{word}"
""",
            "2020-01-01",
        ),
        (
            "column",
            """read a table
  "{word}"
  "name"
  "ada"
""",
            "column",
        ),
        (
            "json",
            """read JSON
  "{word}"
  "file"
""",
            "lines",
        ),
        (
            "http",
            """HTTP request
  "{word}"
  "http://127.0.0.1/"
  "1"
""",
            "GET",
        ),
        (
            "listen",
            """listen for HTTP
  "43235"
  "{word}"
  "/"
  hand back a result
    "ok"
""",
            "GET",
        ),
        (
            "copy",
            """move, copy, or delete
  "{word}"
  "a"
  "b"
""",
            "copy",
        ),
    )
    for name, template, word in pairs:
        bare, _ = compiled(name + "-u", template.format(word=word))
        quoted, _ = compiled(name + "-q", template.format(word='"' + word + '"'))
        ok = bare == quoted
        print(("ok " if ok else "FAIL "), name + "-pair", bare, quoted)
        if not ok:
            fails += 1

    fails += expect(
        folder, "compare-quoted-less",
        """compare
  "2"
  "10"
  "less than"
""",
        b"yes\n",
        b"",
        0,
    )
    fails += expect(
        folder, "nothing-quoted",
        """split and join lines
  "prior"
  "value"
choose
  "yes"
  ---
  "nothing"
  ---
  nothing
""",
        b"",
        b"",
        0,
    )
    fails += reject(
        "compare-unknown",
        """compare
  "2"
  "10"
  "sideways"
""",
        "the test word is",
    )
    fails += expect(
        folder, "json-missing-file",
        """read JSON
  lines
  "no-such-json-file"
""",
        b"",
        b"read JSON could not read no-such-json-file\n",
        1,
    )
    fails += reject(
        "date-invalid",
        """read a written time
  "not-a-date"
""",
        "is not a written time",
    )
    fails += reject(
        "span-invalid",
        """change a time
  "0"
  add
  "1 fortnight"
""",
        "has a span it cannot read",
    )
    fails += reject(
        "secret-quoted",
        """name a value
  pass
  "hidden"
compare a secret
  "pass"
  "pass"
""",
        "literal secret",
    )
    fails += reject(
        "mail-quoted-password",
        """name a value
  mailpass
  "secret"
send mail
  "127.0.0.1:1"
  "a@example.com"
  "b@example.com"
  "Hello"
  "mailpass"
  ---
  "Body"
""",
        "password written out",
    )
    fails += reject(
        "user-quoted-name",
        """name a value
  taken
  "root"
new user id
  "1000"
  "2000"
  "taken"
""",
        "quoted third line",
    )

    fails += reject(
        "g3-columns-u",
        """write a table
  columns
  "name"
""",
        "no column name",
    )
    fails += reject(
        "g3-columns-q",
        """write a table
  "columns"
  "name"
""",
        "no column name",
    )
    (folder / "people.csv").write_bytes(b"old\n")
    fails += expect(
        folder, "g3-three-u",
        """write a table
  columns
  "people.csv"
  "name"
""",
        b"name\n",
        b"",
        0,
    )
    if (folder / "people.csv").read_bytes() != b"name\n":
        print("FAIL g3-three-u file", (folder / "people.csv").read_bytes())
        fails += 1
    else:
        print("ok g3-three-u file")
    (folder / "people.csv").write_bytes(b"old\n")
    fails += expect(
        folder, "g3-three-q",
        """write a table
  "columns"
  "people.csv"
  "name"
""",
        b"name\n",
        b"",
        0,
    )
    if (folder / "people.csv").read_bytes() != b"name\n":
        print("FAIL g3-three-q file", (folder / "people.csv").read_bytes())
        fails += 1
    else:
        print("ok g3-three-q file")

    for name, left, right in (
        ("g6-00", "pic.png", "pic.png"),
        ("g6-01", "pic.png", '"pic.png"'),
        ("g6-10", '"pic.png"', "pic.png"),
        ("g6-11", '"pic.png"', '"pic.png"'),
    ):
        fails += reject(
            name,
            f"""resize an image
  "{left}"
  "{right}"
  "10"
  "10"
""",
            "same file for the original and the new file",
        )

    def dyn_resize(name, listing):
        nonlocal fails
        (folder / "pic.png").write_bytes(b"original")
        fails += expect(
            folder, name, listing,
            b"",
            b"resize an image could not use the same file pic.png\n",
            1,
        )
        if (folder / "pic.png").read_bytes() != b"original":
            print("FAIL", name, "pic.png", (folder / "pic.png").read_bytes())
            fails += 1
        else:
            print("ok", name, "kept")

    dyn_resize(
        "g6-orig-pic",
        """name a value
  orig
  "pic.png"
resize an image
  orig
  "pic.png"
  "10"
  "10"
""",
    )
    dyn_resize(
        "g6-orig-orig",
        """name a value
  orig
  "pic.png"
resize an image
  orig
  orig
  "10"
  "10"
""",
    )
    dyn_resize(
        "g6-quoted-orig",
        """name a value
  orig
  "pic.png"
resize an image
  "orig"
  "orig"
  "10"
  "10"
""",
    )
    built, result = compiled(
        "g6-phrase",
        """split and join lines
  "x"
  "y"
resize an image
  last
  "the text"
  "10"
  "10"
""",
    )
    print(("ok " if built else "FAIL "), "g6-phrase", None if result is None else result.returncode)
    if not built:
        fails += 1

    fails += reject(
        "json-one",
        """read JSON
  "object"
hand back a result
  "each row"
""",
        "each row is not a result yet",
    )
    fails += reject(
        "cell",
        """read a table
  column
  "label"
  "blue,9"
hand back a result
  last
""",
        "the rows is not a result yet",
    )
    fails += reject(
        "first-group",
        """repeat
  last
  hand back a result
    last
""",
        "the row is not a result yet",
    )
    fails += reject(
        "branch",
        """choose
  compare
    "1"
    "2"
    equal
  ---
  random number
    "1"
  ---
  hand back a result
    last
""",
        "the number is not a result yet",
    )
    built, result = compiled(
        "json-lines",
        """read JSON
  lines
  "jsonlines"
hand back a result
  "each row"
""",
    )
    print(("ok " if built else "FAIL "), "json-lines", None if result is None else result.returncode)
    if not built:
        fails += 1
    fails += expect(
        folder, "shadow-row",
        """name a value
  last
  "saved"
repeat
  last
  hand back a result
    last
""",
        b"saved\n",
        b"",
        0,
    )
    fails += expect(
        folder, "named-fallback",
        """random number
  "1"
choose
  "no"
  ---
  random number
    "1"
  ---
  nothing
hand back a result
  last
""",
        b"0\n",
        b"",
        0,
    )
    fails += reject(
        "after",
        """choose
  "no"
  ---
  random number
    "1"
  ---
  nothing
hand back a result
  last
""",
        "the number is not a result yet",
    )
    fails += reject(
        "after-miss",
        """choose
  "no"
  ---
  nothing
  ---
  random number
    "1"
hand back a result
  last
""",
        "the number is not a result yet",
    )
    fails += expect(
        folder, "after-both",
        """choose
  "no"
  ---
  random number
    "1"
  ---
  random number
    "1"
hand back a result
  last
""",
        b"0\n",
        b"",
        0,
    )
    fails += expect(
        folder, "after-before",
        """random number
  "1"
choose
  "yes"
  ---
  random number
    "1"
  ---
  nothing
hand back a result
  last
""",
        b"0\n",
        b"",
        0,
    )

    (folder / "twolines").write_bytes(b"z\na\n")
    for name, listing in (
        (
            "c8-direct",
            """read a file
  "twolines"
sort lines
  a to z
""",
        ),
        (
            "nested-yes",
            """read a file
  "twolines"
choose
  "yes"
  ---
  sort lines
    a to z
  ---
  nothing
""",
        ),
        (
            "nested-cmp",
            """read a file
  "twolines"
choose
  compare
    "1"
    "1"
    equal
  ---
  sort lines
    a to z
  ---
  nothing
""",
        ),
        (
            "order",
            """read a file
  "twolines"
do several in order and stop at the first failure
  sort lines
    a to z
""",
        ),
        (
            "retry",
            """read a file
  "twolines"
retry a step
  sort lines
    a to z
""",
        ),
    ):
        fails += expect(folder, name, listing, b"a\nz\n", b"", 0)
    fails += reject(
        "nested-first",
        """sort lines
  a to z
""",
        "There is no step before it",
    )
    fails += reject(
        "cross-branch",
        """choose
  "no"
  ---
  read a file
    "twolines"
  ---
  sort lines
    a to z
""",
        "There is no step before it",
    )
    return fails


def prove_consensus_math(folder):
    """CRIT-9. One trailing line break is allowed in a math value; two are not."""
    fails = 0
    cases = (
        ("zero", b"7"),
        ("one", b"7\n"),
        ("two", b"7\n\n"),
    )
    for breaks, data in cases:
        left = folder / f"math-left-{breaks}"
        right = folder / f"math-right-{breaks}"
        left.write_bytes(data)
        right.write_bytes(data)
        if breaks == "two":
            stdout, stderr, code = b"", b"math could not use 7\n\n", 1
        else:
            stdout, stderr, code = b"9\n", b"", 0
        fails += expect(
            folder, f"math-direct-left-{breaks}",
            f"""read a file
  "math-left-{breaks}"
math
  last
  "2"
  add
""",
            stdout, stderr, code,
        )
        fails += expect(
            folder, f"math-direct-right-{breaks}",
            f"""read a file
  "math-right-{breaks}"
math
  "2"
  last
  add
""",
            stdout, stderr, code,
        )
        fails += expect(
            folder, f"math-nested-left-{breaks}",
            f"""math
  read a file
    "math-left-{breaks}"
  "2"
  add
""",
            stdout, stderr, code,
        )
        fails += expect(
            folder, f"math-nested-right-{breaks}",
            f"""math
  "2"
  read a file
    "math-right-{breaks}"
  add
""",
            stdout, stderr, code,
        )
    return fails


def prove_consensus_crit7(folder):
    """CRIT-7. Fixed words stay letters, and every path line has the one-line limit."""
    fails = 0

    def file_is(path, data, label):
        got = path.read_bytes() if path.is_file() else None
        if got != data:
            print("FAIL", label, got)
            return 1
        print("ok ", label)
        return 0

    def file_gone(path, label):
        if path.exists():
            print("FAIL", label, "still there")
            return 1
        print("ok ", label)
        return 0

    fails += expect(
        folder, "crit7-op",
        """name a value
  add
  "multiply"
math
  "2"
  "3"
  add
""",
        b"5\n",
        b"",
        0,
    )
    fails += expect(
        folder, "crit7-op-nested",
        """name a value
  add
  "multiply"
math
  math
    "2"
    "3"
    add
  "4"
  add
""",
        b"9\n",
        b"",
        0,
    )
    fails += expect(
        folder, "crit7-direction",
        """name a value
  a to z
  "z to a"
split and join lines
  "b"
  "a"
sort lines
  a to z
""",
        b"a\nb\n",
        b"",
        0,
    )
    fails += expect(
        folder, "crit7-mode",
        """name a value
  whole
  "search"
match a pattern
  whole
  "b"
  "abc"
""",
        b"",
        b"",
        0,
    )
    (folder / "crit7-copy-a").write_bytes(b"original\n")
    fails += expect(
        folder, "crit7-copy-op",
        """name a value
  copy
  "move"
move, copy, or delete
  copy
  "crit7-copy-a"
  "crit7-copy-b"
""",
        b"",
        b"",
        0,
    )
    fails += file_is(folder / "crit7-copy-a", b"original\n", "crit7-copy-op source")
    fails += file_is(folder / "crit7-copy-b", b"original\n", "crit7-copy-op dest")

    (folder / "crit7-columns").write_bytes(b"x,y\n")
    (folder / "crit7-first").write_bytes(b"preserve\n")
    fails += expect(
        folder, "crit7-table-op",
        """name a value
  dest
  "crit7-columns"
write a table
  dest
  first
  "second"
""",
        b"x,y\nfirst,second\n",
        b"",
        0,
    )
    fails += file_is(
        folder / "crit7-columns", b"x,y\nfirst,second\n", "crit7-table-op columns"
    )
    fails += file_is(folder / "crit7-first", b"preserve\n", "crit7-table-op first")

    (folder / "crit7-target-columns").write_bytes(b"x\n")
    (folder / "crit7-target-first").write_bytes(b"preserve\n")
    fails += expect(
        folder, "crit7-table-target",
        """name a value
  dest
  "crit7-target-columns"
write a table
  dest
  first
""",
        b"x\nfirst\n",
        b"",
        0,
    )
    fails += file_is(
        folder / "crit7-target-columns", b"x\nfirst\n", "crit7-table-target columns"
    )
    fails += file_is(
        folder / "crit7-target-first", b"preserve\n", "crit7-table-target first"
    )

    (folder / "crit7-one.txt").write_bytes(b"one\n")
    fails += expect(
        folder, "crit7-copy-one-line",
        """name a value
  "crit7-src"
  "crit7-one.txt"
move, copy, or delete
  copy
  "crit7-src"
  "crit7-one-copy.txt"
""",
        b"",
        b"",
        0,
    )
    fails += file_is(folder / "crit7-one.txt", b"one\n", "crit7-copy-one-line source")
    fails += file_is(
        folder / "crit7-one-copy.txt", b"one\n", "crit7-copy-one-line dest"
    )

    (folder / "crit7-multi").write_bytes(b"kept\n")
    (folder / "crit7-two.txt").write_bytes(b"two\n")
    fails += expect(
        folder, "crit7-copy-multi-line",
        """name a value
  "crit7-multi"
  "crit7-one.txt"
name a value
  "crit7-multi"
  "crit7-two.txt"
move, copy, or delete
  copy
  "crit7-multi"
  "crit7-multi-copy.txt"
""",
        b"",
        b"",
        0,
    )
    fails += file_is(folder / "crit7-multi", b"kept\n", "crit7-copy-multi-line source")
    fails += file_is(
        folder / "crit7-multi-copy.txt", b"kept\n", "crit7-copy-multi-line dest"
    )
    fails += file_is(folder / "crit7-one.txt", b"one\n", "crit7-copy-multi-line one")

    (folder / "crit7-move-one.txt").write_bytes(b"move-one\n")
    fails += expect(
        folder, "crit7-move-one-line",
        """name a value
  "crit7-move-src"
  "crit7-move-one.txt"
move, copy, or delete
  move
  "crit7-move-src"
  "crit7-move-one-out.txt"
""",
        b"",
        b"",
        0,
    )
    fails += file_gone(folder / "crit7-move-one.txt", "crit7-move-one-line source")
    fails += file_is(
        folder / "crit7-move-one-out.txt", b"move-one\n", "crit7-move-one-line dest"
    )

    (folder / "crit7-move-multi").write_bytes(b"move-kept\n")
    fails += expect(
        folder, "crit7-move-multi-line",
        """name a value
  "crit7-move-multi"
  "crit7-move-one.txt"
name a value
  "crit7-move-multi"
  "crit7-two.txt"
move, copy, or delete
  move
  "crit7-move-multi"
  "crit7-move-multi-out.txt"
""",
        b"",
        b"",
        0,
    )
    fails += file_gone(folder / "crit7-move-multi", "crit7-move-multi-line source")
    fails += file_is(
        folder / "crit7-move-multi-out.txt",
        b"move-kept\n",
        "crit7-move-multi-line dest",
    )

    (folder / "crit7-del-one.txt").write_bytes(b"del-one\n")
    fails += expect(
        folder, "crit7-delete-one-line",
        """name a value
  "crit7-del-src"
  "crit7-del-one.txt"
move, copy, or delete
  delete
  "crit7-del-src"
""",
        b"",
        b"",
        0,
    )
    fails += file_gone(folder / "crit7-del-one.txt", "crit7-delete-one-line source")

    (folder / "crit7-del-multi").write_bytes(b"del-kept\n")
    (folder / "crit7-del-keep.txt").write_bytes(b"keep\n")
    fails += expect(
        folder, "crit7-delete-multi-line",
        """name a value
  "crit7-del-multi"
  "crit7-del-keep.txt"
name a value
  "crit7-del-multi"
  "crit7-two.txt"
move, copy, or delete
  delete
  "crit7-del-multi"
""",
        b"",
        b"",
        0,
    )
    fails += file_gone(folder / "crit7-del-multi", "crit7-delete-multi-line source")
    fails += file_is(
        folder / "crit7-del-keep.txt", b"keep\n", "crit7-delete-multi-line keep"
    )
    return fails


def checks(folder):
        fails = 0
        fails += prove_consensus_hand_repeat(folder)
        fails += prove_consensus_checker(folder)
        fails += prove_consensus_math(folder)
        fails += prove_consensus_crit7(folder)
        return fails
