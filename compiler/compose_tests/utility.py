import time

from .common import compile_one, expect, expect_compiler_reject, run_one, write_listing


def prove_utility_fixes(folder):
    fails = 0
    # Called inside the existing TZ=UTC try/finally in runs().
    fails += expect(folder, "format-computed", """read a written time
  "2024-01-01 01:00"
math
  last
  "3600"
  subtract
name a value
  calculated
format a time
  "%Y-%m-%d %H:%M"
hand back a result
  calculated
  last
  last
""", b"1704067200\n2024-01-01 00:00\n1704070800\n", b"", 0)
    fails += expect(folder, "format-epoch", """math
  "1"
  "1"
  subtract
format a time
  "%Y-%m-%d"
""", b"1970-01-01\n", b"", 0)
    for name, data in (("word", b"oops\n"), ("two", b"0\n\n"), ("empty", b"")):
        (folder / "seconds.txt").write_bytes(data)
        fails += expect(folder, "format-stale-" + name, """read a written time
  "2024-01-01"
read a file
  "seconds.txt"
format a time
  "%Y"
""", b"", b"format a time could not format the time\n", 1)

    error = b"format a time could not format the time\n"
    chain = """read a written time
  "2020-01-31"
format a time
  "%Y"
{}format a time
  "%Y-%m-%d"
"""
    fails += expect(folder, "format-after-format", chain.format(""), b"", error, 1)
    named = chain.format("name a value\n  stamp\n  last\n")
    fails += expect(folder, "format-after-year-name", named, b"", error, 1)
    fails += expect(folder, "format-after-date-name",
                    named.replace('  "%Y"\n', '  "%Y-%m-%d"\n'), b"", error, 1)
    reloaded = chain.format('math\n  the time\n  "0"\n  add\n')
    fails += expect(folder, "format-reloaded", reloaded, b"2020-01-31\n", b"", 0)
    empty = chain.format('read a written time\n  "2021-01-01"\n').replace('  "%Y-%m-%d"', '  ""')
    fails += expect(folder, "format-empty-form", empty, b"\n", b"", 0)
    fails += expect(folder, "format-negative", """math
  "0"
  "1"
  subtract
format a time
  "%Y-%m-%d %H:%M:%S"
""", b"1969-12-31 23:59:59\n", b"", 0)
    # Allow either endpoint if daylight saving changes during the run.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    zone = "America/Los_Angeles"
    name = "format-zone-math"
    path = write_listing(folder, name, f"""current time
  "{zone}"
math
  last
  "0"
  add
format a time
  "%Z"
""")
    built = compile_one(folder, path)
    before = int(time.time())
    ran = run_one(folder / name) if built and built.returncode == 0 else None
    after = int(time.time())
    names = {(datetime.fromtimestamp(t, ZoneInfo(zone)).tzname() + "\n").encode()
             for t in (before, after)}
    ok = ran is not None and ran.returncode == 0 and ran.stderr == b"" and ran.stdout in names
    print("ok " if ok else "FAIL ", name, ran and (ran.returncode, ran.stdout, ran.stderr))
    fails += int(not ok)
    (folder / "seconds.txt").write_bytes(b"0\n")
    file_epoch = """read a file
  "seconds.txt"
format a time
  "%Y-%m-%d"
"""
    fails += expect(folder, "format-file", file_epoch, b"1970-01-01\n", b"", 0)
    fails += expect(folder, "format-literal", """hand back a result
  "0"
format a time
  "%Y-%m-%d"
""", b"0\n1970-01-01\n", b"", 0)
    fails += expect(folder, "format-count", """read a written time
  "2020-01-31"
count
  "count of keep lines"
format a time
  "%Y-%m-%d"
""", b"", error, 1)
    fails += expect(folder, "format-echo", """read a written time
  "2020-01-31"
format a time
  "%Y"
hand back a result
  last
format a time
  "%Y-%m-%d"
""", b"2020\n", error, 1)
    choose = """read a written time
  "2020-01-31"
choose
  {}
  ---
  format a time
    "%Y-%m-%d"
  ---
  hand back a result
    "miss"
"""
    fails += expect(folder, "format-captured-year", choose.format('format a time\n    "%Y"'),
                    b"", error, 1)
    fails += expect(folder, "format-captured-math",
                    choose.format('math\n    "0"\n    "1"\n    add'),
                    b"1970-01-01\n", b"", 0)
    fails += expect(folder, "format-captured-hand", choose.format('hand back a result\n    "1"'),
                    b"1970-01-01\n", b"", 0)
    fails += expect(folder, "format-outer",
                    choose.format('compare\n    format a time\n      "%Y"\n    "2020"\n    equal'),
                    b"2020-01-31\n", b"", 0)

    fails += expect(folder, "literal-name", """name a value
  grams
  "123"
hand back a result
  "grams"
  grams
""", b"grams\n123\n", b"", 0)
    (folder / "weights.csv").write_bytes(b"ingredient,grams\nflour,220\nsugar,50\n")
    fails += expect(folder, "literal-column", """read a table
  "weights.csv"
repeat
  last
  read a table
    column
    "grams"
    last
  name a value
    grams
  hand back a result
    grams
""", b"220\n50\n", b"", 0)

    fails += expect(folder, "literal-alias", """name a value
  grams
  "123"
name a value
  alias
  "grams"
hand back a result
  alias
""", b"grams\n", b"", 0)
    fails += expect(folder, "literal-compare", """name a value
  grams
  "123"
compare
  "grams"
  grams
  not equal
""", b"yes\n", b"", 0)
    fails += expect(folder, "literal-argument", """name a value
  grams
  "123"
run a command
  "/bin/echo"
  "grams"
""", b"grams\n", b"", 0)

    draw = """math
  "1"
  "0"
  add
name a value
  size
random number
  size
"""
    fails += expect(folder, "draw-name", draw, b"0\n", b"", 0)
    fails += expect(folder, "draw-phrase", draw.rsplit("size", 1)[0] + "the text\n",
                    b"0\n", b"", 0)
    fails += expect(folder, "draw-zero-name", draw.replace('"1"', '"0"'),
                    b"", b"random number could not draw 0\n", 1)
    fails += expect(folder, "draw-invalid-name", """name a value
  size
  "many"
random number
  size
""", b"", b"random number could not draw many\n", 1)
    fails += expect(folder, "draw-quoted-digit", """name a value
  "1"
  "0"
random number
  "1"
""", b"0\n", b"", 0)
    literal = 'random number\n  "{}"\n'
    fails += expect(folder, "draw-leading", literal.format('"000000000000000000001"'),
                    b"0\n", b"", 0)
    for name, limit in (("unknown", "typo"), ("decimal", '"1.0"'),
                        ("overflow", '"9223372036854775808"'), ("sign", '"+1"')):
        fails += expect_compiler_reject(
            folder, "draw-" + name, literal.format(limit),
            b"line 6: random number has a limit that is not a whole number. "
            b"Use a quoted positive whole number, a stored name or a result phrase.\n")
    fails += expect_compiler_reject(
        folder, "draw-zero-literal", literal.format('"0"'),
        b"line 6: random number has a limit of zero or less. "
        b"The result is a whole number from zero up to, and not including, that limit.\n")

    table = folder / "meals.csv"
    column = """read a table
  "meals.csv"
repeat
  last
  read a table
    column
    "meal"
    last
"""
    for name, data, out in (
        ("empty-last", b'id,meal\n1,""\n', b""),
        ("one-quote", b'id,meal\n1,""""\n', b'"\n'),
        ("crlf", b"id,meal\r\n1,cake\r\n", b"cake\n"),
        ("mixed", b"id,meal\n1,cake\r\n2,pie\n3,tea", b"cake\npie\ntea\n"),
        ("quotes", b'id,meal\n1,"say ""hi"""\n2,"a""b, c"\n', b'say "hi"\na"b, c\n'),
        ("skip", b'id,meal\n"say ""hi"", ok",cake\n', b"cake\n"),
        ("bare", b'id,meal\n1,a""b\n2,pie\r', b'a""b\npie\r\n'),
    ):
        table.write_bytes(data)
        fails += expect(folder, "csv-" + name, column, out, b"", 0)
    table.write_bytes(b'\r\nid,"me""al"\r\n\r\n1,"a""b"\r\n')
    fails += expect(folder, "csv-key", column.replace("    meal\n", '    "me\\"al"\n'),
                    b'a"b\n', b"", 0)
    fails += expect(folder, "csv-rows", "read a table\n  \"meals.csv\"\n",
                    b'1,"a""b"\n', b"", 0)
    fails += expect(folder, "csv-roundtrip", r'''write a table
  columns
  "back.csv"
  "meal"
write a table
  "back.csv"
  "say \"hi\", please"
read a table
  "back.csv"
repeat
  last
  read a table
    column
    "meal"
    last
''', b'say "hi", please\n', b"", 0)
    fails += expect(folder, "format-handled-nested-block", """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  math
    math
      "1"
      "1"
      add
    "0"
    divide
choose
  block failed
  ---
  format a time
    "%Y"
  ---
  nothing
""", b"", b"math could not divide by zero\nformat a time could not format the time\n", 1)
    fails += expect(folder, "format-unhandled-nested-block", """math
  "0"
  "1"
  add
do several in order and stop at the first failure
  math
    math
      "1"
      "1"
      add
    "0"
    divide
format a time
  "%Y"
""", b"", b"math could not divide by zero\nformat a time could not format the time\n", 1)
    fails += expect(folder, "format-exhausted-retry", """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
format a time
  "%Y"
""", b"", b"read a file could not read nonexistent\nformat a time could not format the time\n", 1)
    fails += expect(folder, "format-exhausted-retry-hand", """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
format a time
  "%Y"
hand back a result
  last
""", b"", b"read a file could not read nonexistent\nformat a time could not format the time\n", 1)
    fails += expect(folder, "format-failed-retry-choose", """math
  "1704067200"
  "0"
  add
choose
  retry a step
    read a file
      "nonexistent"
  ---
  nothing
  ---
  format a time
    "%Y"
""", b"2024\n", b"read a file could not read nonexistent\n", 0)
    (folder / "out-of-range.txt").write_bytes(b"9223372036854775807\n")
    fails += expect(folder, "format-empty-out-of-range", """read a file
  "out-of-range.txt"
format a time
  ""
""", b"", b"format a time could not format the time\n", 1)
    (folder / "llong-min.txt").write_bytes(b"-9223372036854775808\n")
    fails += expect(folder, "format-empty-llong-min", """read a file
  "llong-min.txt"
format a time
  ""
""", b"", b"format a time could not format the time\n", 1)
    (folder / "valid-seconds.txt").write_bytes(b"1704067200\n")
    fails += expect(folder, "format-empty-valid", """read a file
  "valid-seconds.txt"
format a time
  ""
""", b"\n", b"", 0)
    return fails
