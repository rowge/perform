from .common import expect
from .limits import expect_elapsed, expect_fsize, expect_retry_at_once_large_note


def prove_tagged_flow(folder):
    """PER-31 Commit 1. Tagged flow, stale-flow drops, and Round 4 oracles."""
    fails = 0
    fails += expect(folder, "test-then-fail", """do several in order and stop at the first failure
  choose
    math
      "1704067200"
      "0"
      add
    ---
    math
      "1"
      "0"
      divide
    ---
    nothing
choose
  block failed
  ---
  format a time
    "%Y"
  ---
  nothing
""", b"", b"math could not divide by zero\nformat a time could not format the time\n", 1)
    fails += expect(folder, "path-then-fail", """do several in order and stop at the first failure
  choose
    "yes"
    ---
    math
      "1704067200"
      "0"
      add
    math
      "1"
      "0"
      divide
    ---
    nothing
choose
  block failed
  ---
  format a time
    "%Y"
  ---
  nothing
""", b"", b"math could not divide by zero\nformat a time could not format the time\n", 1)
    fails += expect(folder, "retry-raw-one", """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
hand back a result
  last
""", b"", b"read a file could not read nonexistent\n", 1)
    fails += expect(folder, "retry-to-math", """math
  "1704067200"
  "0"
  add
retry a step
  read a file
    "nonexistent"
math
  last
  "0"
  add
format a time
  "%Y"
""", b"", b"read a file could not read nonexistent\nmath could not use \n", 1)
    fails += expect(folder, "store-after-failed-retry", """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
name a value
  kept
  last
hand back a result
  kept
""", b"", b"read a file could not read nonexistent\n", 1)
    fails += expect(folder, "math-empty-after-retry", """math
  "0"
  "1"
  add
retry a step
  read a file
    "nonexistent"
math
  last
  "0"
  add
""", b"", b"read a file could not read nonexistent\nmath could not use \n", 1)
    fails += expect(folder, "nested-format-operand", """math
  "1704067200"
  "0"
  add
math
  format a time
    "%s"
  "0"
  add
""", b"1704067200\n", b"", 0)
    fails += expect(folder, "compare-test-seconds", """math
  "1704067200"
  "0"
  add
choose
  compare
    "1"
    "1"
    equal
  ---
  format a time
    "%Y"
  ---
  nothing
""", b"2024\n", b"", 0)
    fails += expect(folder, "quoted-hand-seconds-choose", """choose
  hand back a result
    "1704067200"
  ---
  format a time
    "%Y"
  ---
  nothing
""", b"2024\n", b"", 0)
    fails += expect(folder, "last-block-cmd-fail", """do several in order and stop at the first failure
  run a command
    "/bin/sh"
    "-c"
    "printf kept; exit 1"
""", b"", b"run a command finished with status 1 /bin/sh\n", 1)
    fails += expect(folder, "last-block-hand-then-math", """do several in order and stop at the first failure
  hand back a result
    "first"
  math
    "1"
    "0"
    add
""", b"first\n1\n", b"", 0)
    fails += expect(folder, "change-malformed-span", """name a value
  "1 day"
  "bad"
read a written time
  "2024-01-01"
change a time
  "10"
  add
  "1 day"
format a time
  "%Y"
""", b"", b"change a time could not use bad\n", 1)
    fails += expect(folder, "phrase-bad-span-keeps-2020", """name a value
  "1 day"
  "bad"
read a written time
  "2020-01-01"
current time
do several in order and stop at the first failure
  change a time
    "1577836800"
    add
    "1 day"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""", b"1577836800\n", b"change a time could not use bad\n", 0)
    fails += expect(folder, "nested-span-change-reject", """name a value
  "1 day"
  "0 days"
read a written time
  "2020-01-01"
do several in order and stop at the first failure
  change a time
    read a written time
      "2024-01-01"
    add
    "1 day"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""", b"1704067200\n", b"change a time could not use 0 days\n", 0)
    fails += expect(folder, "quoted-span-bypasses-store", """name a value
  "1 day"
  "bad"
read a written time
  "2024-01-01"
change a time
  last
  add
  "1 day"
format a time
  "%Y-%m-%d"
""", b"2024-01-02\n", b"", 0)
    fails += expect(folder, "nested-operand-then-divide", """math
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
    fails += expect(folder, "order-cmd-nostart-after-math", """math
  "1704067200"
  "0"
  add
do several in order and stop at the first failure
  math
    "1"
    "0"
    add
  run a command
    "/nonexistent-perform-cmd"
format a time
  "%Y"
""", b"", b"run a command could not start /nonexistent-perform-cmd\nformat a time could not format the time\n", 1)
    fails += expect(folder, "false-then-text", """math
  "1704067200"
  "0"
  add
run a command
  "/bin/false"
choose
  command status
  ---
  nothing
  ---
  hand back a result
    last
""", b"", b"", 0)
    fails += expect(folder, "false-test-then-text", """math
  "1704067200"
  "0"
  add
choose
  run a command
    "/bin/false"
  ---
  hand back a result
    last
  ---
  hand back a result
    "miss"
""", b"miss\n", b"", 0)
    fails += expect(folder, "false-then-format", """math
  "1704067200"
  "0"
  add
run a command
  "/bin/false"
format a time
  "%Y"
""", b"", b"format a time could not format the time\n", 1)
    fails += expect(folder, "last-choose-hand-then-cmd", """choose
  "yes"
  ---
  hand back a result
    "first"
  run a command
    "/bin/sh"
    "-c"
    "printf kept; exit 1"
  ---
  nothing
""", b"first\nkept", b"", 1)
    fails += expect(folder, "last-choose-hand-then-cmd-wrap", """choose
  "yes"
  ---
  choose
    "yes"
    ---
    hand back a result
      "first"
    run a command
      "/bin/sh"
      "-c"
      "printf kept; exit 1"
    ---
    nothing
  ---
  nothing
""", b"first\nkept", b"", 1)
    fails += expect(folder, "last-repeat-math", """repeat
  "a"
  "b"
  math
    "1"
    "0"
    add
""", b"1\n1\n", b"", 0)
    fails += expect(folder, "last-repeat-named", """repeat
  "a"
  "b"
  math
    "1"
    "0"
    add
  name a value
    temp
""", b"", b"", 0)
    fails += expect(folder, "last-at-once-math", """do several at once
  "1"
  repeat
    "a"
    math
      "1"
      "0"
      add
""", b"1\n", b"", 0)
    fails += expect(folder, "retry-two-read-status", """run a command
  "/bin/false"
retry a step
  "0"
  choose
    command status
    ---
    nothing
    ---
    run a command
      "/bin/false"
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""", b"handled\n", b"run a command finished with status 1 /bin/false\n", 0)
    fails += expect(folder, "retry-literal-first-choose", """run a command
  "/bin/false"
retry a step
  "0"
  choose
    "yes"
    ---
    run a command
      "/bin/false"
    ---
    nothing
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""", b"handled\n", b"run a command finished with status 1 /bin/false\n", 1)
    fails += expect(folder, "retry-two-false-one-handler", """retry a step
  "0"
  choose
    "yes"
    ---
    run a command
      "/bin/false"
    run a command
      "/usr/bin/false"
    ---
    nothing
choose
  command status
  ---
  nothing
  ---
  hand back a result
    "handled"
""", b"handled\n", b"run a command finished with status 1 /usr/bin/false\n", 1)
    fails += expect(folder, "retry-missing-read-unhandled", """retry a step
  "0"
  read a file
    "nonexistent"
hand back a result
  "later"
""", b"later\n", b"read a file could not read nonexistent\n", 1)
    fails += expect(folder, "block-stop-handled", """do several in order and stop at the first failure
  read a file
    "nonexistent"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
""", b"handled\n", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "block-repeat-kept", """do several in order and stop at the first failure
  repeat
    "keep"
    "fail"
    choose
      compare
        last
        "keep"
        equal
      ---
      math
        "0"
        "1"
        add
      ---
      read a file
        "nonexistent"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""", b"1\n", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "block-repeat-first-fail", """do several in order and stop at the first failure
  repeat
    "a"
    read a file
      "nonexistent"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""", b"", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "block-repeat-first-fail-how-long", """do several in order and stop at the first failure
  repeat
    "a"
    how long something took
      read a file
        "nonexistent"
choose
  block failed
  ---
  hand back a result
    last
  ---
  nothing
""", b"", b"read a file could not read nonexistent\n", 0)
    fails += expect_retry_at_once_large_note(folder)
    fails += expect(folder, "zero-pass-repeat", """run a command
  "/bin/true"
repeat
  last
  hand back a result
    last
hand back a result
  "after"
""", b"after\n", b"", 0)
    fails += expect(folder, "repeat-hand-then-math", """hand back a result
  "apple"
repeat
  last
  hand back a result
    "first"
  math
    "1"
    "0"
    add
""", b"apple\nfirst\n", b"", 0)
    fails += expect(folder, "compare-false-then-math", """choose
  compare
    run a command
      "/bin/false"
    math
      "1"
      "0"
      add
    equal
  ---
  hand back a result
    "hit"
  ---
  hand back a result
    "miss"
""", b"miss\n", b"", 1)
    fails += expect(folder, "compare-math-then-false", """choose
  compare
    math
      "1"
      "0"
      add
    run a command
      "/bin/false"
    equal
  ---
  hand back a result
    "hit"
  ---
  hand back a result
    "miss"
""", b"miss\n", b"", 1)
    fails += expect(folder, "retry-discard-capture", """choose
  retry a step
    do several in order and stop at the first failure
      choose
        read a file
          "mark"
        ---
        math
          "0"
          "1"
          add
        ---
        hand back a result
          "discard"
        write a file
          "mark"
          "x"
        math
          "1"
          "0"
          divide
  ---
  hand back a result
    last
  ---
  nothing
""", b"1\n", b"", 0)
    (folder / "a.txt").write_text("apple\n")
    fails += expect(folder, "read-then-replace", """read a file
  "a.txt"
replace text
  "apple"
  ---
  "pear"
""", b"pear\n", b"", 0)
    if (folder / "a.txt").read_text() != "pear\n":
        print("FAIL read-then-replace file", (folder / "a.txt").read_text())
        fails += 1
    (folder / "a.txt").write_text("apple\n")
    fails += expect(folder, "block-cmd-then-replace", """read a file
  "a.txt"
do several in order and stop at the first failure
  run a command
    "/bin/echo"
    "banana"
  replace text
    "apple"
    ---
    "pear"
""", b"banana\n", b"", 0)
    if (folder / "a.txt").read_text() != "apple\n":
        print("FAIL block-cmd-then-replace file", (folder / "a.txt").read_text())
        fails += 1
    (folder / "a.txt").write_text("apple\n")
    fails += expect(folder, "block-choose-cmd-then-replace", """read a file
  "a.txt"
do several in order and stop at the first failure
  choose
    "yes"
    ---
    run a command
      "/bin/echo"
      "banana"
    ---
    nothing
  replace text
    "apple"
    ---
    "pear"
""", b"banana\n", b"", 0)
    if (folder / "a.txt").read_text() != "apple\n":
        print("FAIL block-choose-cmd-then-replace file", (folder / "a.txt").read_text())
        fails += 1
    fails += expect_elapsed(folder, "retry-how-long-text", """retry a step
  how long something took
    read a file
      "nonexistent"
hand back a result
  last
""", b"read a file could not read nonexistent\n", 1)
    (folder / "blocked").mkdir(exist_ok=True)
    fails += expect(folder, "retry-quiet-write-fail", """retry a step
  write a file
    "blocked"
    "x"
hand back a result
  "done"
""", b"done\n", b"write a file could not write the file blocked\n", 1)
    (folder / "rows.csv").write_text("name,n\nada,1\n")
    (folder / "more.csv").write_text("city,pop\nboston,99\n")
    fails += expect_fsize(folder, "table-write-fail-handled", """read a table
  "rows.csv"
do several in order and stop at the first failure
  read a table
    "more.csv"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
hand back a result
  last
""", b"handled\nada,1\n", b"read a table could not write the lines\n", 0)
    fails += expect_fsize(folder, "table-write-fail-retry", """read a table
  "rows.csv"
retry a step
  "0"
  read a table
    "more.csv"
hand back a result
  last
""", b"ada,1\n", b"read a table could not write the lines\n", 1)
    fails += expect(folder, "table-then-lookup", """read a table
  "rows.csv"
hand back a result
  last
""", b"ada,1\n", b"", 0)
    return fails
