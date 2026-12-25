from .common import expect


def containment(folder):
        fails = 0
        fails += expect(
            folder, "root-fail",
            """fail with a short message
  "boom"
hand back a result
  "after"
""",
            b"", b"boom\n", 1,
        )
        fails += expect(
            folder, "http-in-block",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  HTTP request
    GET
    "http://127.0.0.1:9/nope"
    "1"
hand back a result
  "after"
""",
            b"after\n",
            b"HTTP request could not reach http://127.0.0.1:9/nope\n",
            1,
            timeout=15,
        )
        fails += expect(
            folder, "table-in-block",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  read a table
    "missing-table.csv"
hand back a result
  "after"
""",
            b"after\n",
            b"read a table could not read missing-table.csv\n",
            1,
        )
        fails += expect(
            folder, "clock-block",
            """do several in order and stop at the first failure
  clock
    every 1 second
    read a file
      "missing-clock.txt"
    hand back a result
      "tick"
  hand back a result
    "inside"
hand back a result
  "after"
""",
            b"after\n",
            b"read a file could not read missing-clock.txt\n",
            1,
            timeout=15,
        )
        return fails


def stops(folder):
        fails = 0
        # A write that fails sits before the success report. The program
        # stops with the write's own message and does not hand back "0".
        fails += expect(
            folder, "scaffold-write-fail",
            """run a command
  "/bin/true"
choose
  compare
    command status
    "0"
    equal
  ---
  write a file
    "no-such-dir/README"
    "text"
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    hand back a result
      "0"
  choose
    block failed
    ---
    hand back a result
      "failed"
    ---
    nothing
  ---
  hand back a result
    "start failed"
""",
            b"",
            b"write a file could not write the file no-such-dir/README\n",
            1,
        )
        fails += expect(
            folder, "scaffold-write-ok",
            """run a command
  "/bin/true"
choose
  compare
    command status
    "0"
    equal
  ---
  write a file
    "scaffold-out.txt"
    "hello"
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    hand back a result
      "0"
  choose
    block failed
    ---
    fail with a short message
      "the setup failed"
      "x"
    ---
    nothing
  ---
  fail with a short message
    "the start failed"
    "x"
""",
            b"0\n",
            b"",
            0,
        )
        scaffold_out = folder / "scaffold-out.txt"
        if not scaffold_out.is_file() or scaffold_out.read_bytes() != b"hello\n":
            got = scaffold_out.read_bytes() if scaffold_out.is_file() else None
            print("FAIL scaffold-write-ok file", got)
            fails += 1
        else:
            print("ok  scaffold-write-ok file")
        # D338. A write inside the block stops it. block failed holds.
        # The success line does not run.
        fails += expect(
            folder, "block-failed-write",
            """do several in order and stop at the first failure
  write a file
    "no-such-dir/out"
    "text"
  hand back a result
    "0"
choose
  block failed
  ---
  hand back a result
    "failed"
  ---
  hand back a result
    "ok"
""",
            b"failed\n",
            b"write a file could not write the file no-such-dir/out\n",
            0,
        )
        # A setup command that fails is the same test. "0" does not run.
        fails += expect(
            folder, "block-failed-command",
            """do several in order and stop at the first failure
  run a command
    "/bin/false"
  hand back a result
    "0"
choose
  block failed
  ---
  fail with a short message
    "the setup failed"
    "x"
  ---
  nothing
""",
            b"",
            b"run a command finished with status 1 /bin/false\n"
            b"the setup failed\nx\n",
            1,
        )
        # A later block that finishes replaces the answer.
        fails += expect(
            folder, "block-failed-clear",
            """do several in order and stop at the first failure
  run a command
    "/bin/false"
  hand back a result
    "no"
do several in order and stop at the first failure
  run a command
    "/bin/true"
  hand back a result
    "yes"
choose
  block failed
  ---
  hand back a result
    "failed"
  ---
  hand back a result
    "ok"
""",
            b"yes\nok\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # No block yet does not hold.
        fails += expect(
            folder, "block-failed-none",
            """choose
  block failed
  ---
  hand back a result
    "failed"
  ---
  hand back a result
    "ok"
""",
            b"ok\n",
            b"",
            0,
        )
        # A stored name of those letters is the name, not the test.
        fails += expect(
            folder, "block-failed-name",
            """name a value
  block failed
  "hello"
choose
  block failed
  ---
  hand back a result
    "name"
  ---
  hand back a result
    "test"
""",
            b"name\n",
            b"",
            0,
        )
        # D341. The first step stopped the block, so the value is 1.
        fails += expect(
            folder, "block-failed-step-one",
            """do several in order and stop at the first failure
  run a command
    "/bin/false"
  hand back a result
    "skipped"
hand back a result
  block failed
""",
            b"1\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # The second step stopped the block, so the value is 2.
        fails += expect(
            folder, "block-failed-step-two",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  run a command
    "/bin/false"
  hand back a result
    "skipped"
hand back a result
  block failed
""",
            b"2\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # A block that finishes leaves block failed empty.
        fails += expect(
            folder, "block-failed-step-ok",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  hand back a result
    "ran"
hand back a result
  block failed
""",
            b"ran\n",
            b"",
            0,
        )
        # D344. One step under the block runs, and the step after the block runs.
        fails += expect(
            folder, "order-one-step",
            """do several in order and stop at the first failure
  hand back a result
    "one"
hand back a result
  "after"
""",
            b"one\nafter\n",
            b"",
            0,
        )
        # D344. One failing command stops that block. The step after it still runs.
        fails += expect(
            folder, "order-one-fail",
            """do several in order and stop at the first failure
  run a command
    "/bin/false"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # Compare can test the step number. 2 matches, so the path holds.
        fails += expect(
            folder, "block-failed-compare",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  run a command
    "/bin/false"
choose
  compare
    block failed
    "2"
    equal
  ---
  hand back a result
    "second"
  ---
  hand back a result
    "other"
""",
            b"second\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # D343. A failing block used as the test takes the missed path.
        # The hand back inside the block does not print.
        fails += expect(
            folder, "choose-block-fail",
            """choose
  do several in order and stop at the first failure
    run a command
      "/bin/false"
    hand back a result
      "x"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
hand back a result
  "after"
""",
            b"missed\nafter\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # A block that finishes and keeps bytes takes the held path.
        # The kept bytes do not print.
        fails += expect(
            folder, "choose-block-ok",
            """choose
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    hand back a result
      "x"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
hand back a result
  "after"
""",
            b"held\nafter\n",
            b"",
            0,
        )
        # A block that finishes and keeps nothing takes the missed path.
        fails += expect(
            folder, "choose-block-empty",
            """choose
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    run a command
      "/bin/true"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
hand back a result
  "after"
""",
            b"missed\nafter\n",
            b"",
            0,
        )
        # The missed path can read the step number.
        fails += expect(
            folder, "choose-block-number",
            """choose
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    run a command
      "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    block failed
""",
            b"2\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # D343. The block keeps a line, then stops. The missed path still
        # runs, and that line does not print. block failed is step 2.
        fails += expect(
            folder, "choose-block-kept-fail",
            """choose
  do several in order and stop at the first failure
    hand back a result
      "kept"
    run a command
      "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    block failed
hand back a result
  "after"
""",
            b"2\nafter\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # A hand back used as the test does not print its own line.
        fails += expect(
            folder, "choose-hand-quiet",
            """choose
  hand back a result
    "x"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
            b"held\n",
            b"",
            0,
        )
        # D349. A stopped block takes the missed path, and that path
        # reads the result from before the choose.
        fails += expect(
            folder, "choose-fail-block-read",
            """run a command
  "/bin/echo"
  "prev"
choose
  do several in order and stop at the first failure
    run a command
      "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    last
hand back a result
  "after"
""",
            b"prev\nafter\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # D349. A retry around a block is a failed test. The missed path
        # reads the earlier result and the step number.
        fails += expect(
            folder, "choose-fail-retry-block",
            """run a command
  "/bin/echo"
  "prev"
choose
  retry a step
    "2"
    do several in order and stop at the first failure
      run a command
        "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    last
  hand back a result
    block failed
hand back a result
  "after"
""",
            b"prev\n1\nafter\n",
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        # D349. A plain step whose own rule rejects it takes the missed
        # path. The choose does not exit before that path.
        fails += expect(
            folder, "choose-fail-read",
            """run a command
  "/bin/echo"
  "prev"
choose
  read a file
    "missing-choose-test.txt"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
  hand back a result
    last
hand back a result
  "after"
""",
            b"missed\nmissed\nafter\n",
            b"read a file could not read missing-choose-test.txt\n",
            0,
        )
        # D349. A test that succeeds leaves its own bytes for the path.
        fails += expect(
            folder, "choose-hand-reads",
            """run a command
  "/bin/echo"
  "prev"
choose
  hand back a result
    "x"
  ---
  hand back a result
    last
  ---
  hand back a result
    "missed"
""",
            b"x\n",
            b"",
            0,
        )
        return fails


def failed_path(folder):
        fails = 0
        fails += expect(
            folder, "fail-on-choose-path",
            """do several in order and stop at the first failure
  choose
    "yes"
    ---
    fail with a short message
      "boom"
    ---
    nothing
  hand back a result
    "skipped"
hand back a result
  "after"
""",
            b"after\n",
            b"boom\n",
            1,
        )
        return fails
