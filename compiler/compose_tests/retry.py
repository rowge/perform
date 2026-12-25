from .common import expect


def first(folder):
        fails = 0
        fails += expect(
            folder, "order-stop",
            """do several in order and stop at the first failure
  run a command
    "/bin/false"
  run a command
    "/bin/echo"
    "should-not"
""",
            b"", b"run a command finished with status 1 /bin/false\n", 1,
        )
        fails += expect(
            folder, "status-held",
            """run a command
  "/bin/true"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not"
""",
            b"held\n", b"", 0,
        )
        fails += expect(
            folder, "status-not",
            """run a command
  "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not"
""",
            b"not\n", b"", 0,
        )
        fails += expect(
            folder, "retry-false",
            """retry a step
  run a command
    "/bin/false"
""",
            b"", b"run a command finished with status 1 /bin/false\n", 1,
        )
        fails += expect(
            folder, "retry-bare",
            """retry a step
  run a command
    "/bin/sh"
    "-c"
    "echo try >> mark-bare; exit 1"
""",
            b"", b"run a command finished with status 1 /bin/sh\n", 1,
        )
        bare = folder / "mark-bare"
        bare_text = bare.read_text() if bare.exists() else ""
        if bare_text != "try\ntry\n":
            print("FAIL retry-bare mark", repr(bare_text))
            fails += 1
        else:
            print("ok  retry-bare mark")
        # The retry example. The second try writes 2. One try would leave 1.
        fails += expect(
            folder, "retry-example",
            """retry a step
  run a command
    "/usr/bin/python3"
    "-c"
    "import pathlib; p=pathlib.Path('retry-spec-tries'); n=int(p.read_text()) if p.exists() else 0; n+=1; p.write_text(str(n)+'\\n'); raise SystemExit(0 if n>=2 else 1)"
read a file
  "retry-spec-tries"
""",
            b"2\n", b"", 0,
        )
        fails += expect(
            folder, "retry-zero",
            """retry a step
  "0"
  run a command
    "/bin/sh"
    "-c"
    "echo try >> mark-zero; exit 1"
""",
            b"", b"run a command finished with status 1 /bin/sh\n", 1,
        )
        zero = folder / "mark-zero"
        zero_text = zero.read_text() if zero.exists() else ""
        if zero_text != "try\n":
            print("FAIL retry-zero mark", repr(zero_text))
            fails += 1
        else:
            print("ok  retry-zero mark")
        fails += expect(
            folder, "retry-then-choose",
            """retry a step
  run a command
    "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "went"
""",
            b"went\n", b"run a command finished with status 1 /bin/false\n", 0,
        )
        fails += expect(
            folder, "math-plain",
            """math
  "3"
  "4"
  add
math
  last
  "1"
  add
hand back a result
  last
""",
            b"8\n", b"", 0,
        )
        fails += expect(
            folder, "order-math",
            """do several in order and stop at the first failure
  math
    "1"
    "0"
    divide
  hand back a result
    "inside"
hand back a result
  "after the block"
""",
            b"after the block\n", b"math could not divide by zero\n", 1,
        )
        fails += expect(
            folder, "retry-nested",
            """retry a step
  "3"
  do several in order and stop at the first failure
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-nested"
    do several in order and stop at the first failure
      run a command
        "/bin/false"
      run a command
        "/bin/sh"
        "-c"
        "echo leaked >> mark-nested"
    run a command
      "/bin/sh"
      "-c"
      "echo after >> mark-nested"
read a file
  "mark-nested"
hand back a result
  last
""",
            b"try\nafter\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-direct",
            """retry a step
  "3"
  do several in order and stop at the first failure
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-direct"
    run a command
      "/bin/false"
hand back a result
  "done"
""",
            b"done\n", b"run a command finished with status 1 /bin/false\n", 1,
        )
        direct = folder / "mark-direct"
        direct_text = direct.read_text() if direct.exists() else ""
        if direct_text != "try\ntry\ntry\n":
            print("FAIL retry-direct mark", repr(direct_text))
            fails += 1
        else:
            print("ok  retry-direct mark")
        fails += expect(
            folder, "retry-repeat",
            """retry a step
  "3"
  repeat
    "a"
    "b"
    do several in order and stop at the first failure
      run a command
        "/bin/sh"
        "-c"
        "echo member >> mark-repeat"
      run a command
        "/bin/false"
read a file
  "mark-repeat"
hand back a result
  last
""",
            b"member\nmember\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        return fails


def nested(folder):
        fails = 0
        fails += expect(
            folder, "retry-choose",
            """retry a step
  "3"
  choose
    "yes"
    ---
    do several in order and stop at the first failure
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-choose"
      run a command
        "/bin/false"
    ---
    hand back a result
      "other"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        mark_choose = folder / "mark-choose"
        choose_text = mark_choose.read_text() if mark_choose.exists() else ""
        if choose_text != "try\n":
            print("FAIL retry-choose mark", repr(choose_text))
            fails += 1
        else:
            print("ok  retry-choose mark")
        fails += expect(
            folder, "retry-inside-choose",
            """choose
  "yes"
  ---
  retry a step
    run a command
      "/bin/false"
  hand back a result
    "after"
  ---
  hand back a result
    "other"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-nested-choose",
            """choose
  "yes"
  ---
  choose
    "yes"
    ---
    retry a step
      run a command
        "/bin/false"
    ---
    hand back a result
      "inner-other"
  hand back a result
    "after"
  ---
  hand back a result
    "other"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-inside-repeat",
            """repeat
  "a"
  "b"
  retry a step
    run a command
      "/bin/false"
  hand back a result
    "after"
""",
            b"after\nafter\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-repeat-last",
            """repeat
  "a"
  "b"
  retry a step
    run a command
      "/bin/false"
hand back a result
  "next"
""",
            b"next\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-inside-once",
            """do several at once
  "1"
  repeat
    "a"
    "b"
    hand back a result
      "before"
    retry a step
      run a command
        "/bin/false"
""",
            b"before\nbefore\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        fails += expect(
            folder, "retry-inside-order",
            """do several in order and stop at the first failure
  retry a step
    run a command
      "/bin/false"
  hand back a result
    "inside"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-cannot-bare",
            """retry a step
  run a command
    "/no/such/cmd"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "went"
""",
            b"went\n",
            b"run a command could not start /no/such/cmd\n",
            1,
        )
        fails += expect(
            folder, "retry-cannot-compare",
            """retry a step
  run a command
    "/no/such/cmd"
choose
  compare
    command status
    "0"
    equal
  ---
  hand back a result
    "ok"
  ---
  fail with a short message
    "no"
""",
            b"",
            b"run a command could not start /no/such/cmd\nno\n",
            1,
        )
        fails += expect(
            folder, "retry-nested-quiet",
            """retry a step
  "3"
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/sh"
        "-c"
        "exit 4"
      run a command
        "/bin/true"
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-quiet; exit 5"
""",
            b"",
            b"run a command finished with status 4 /bin/sh\n"
            b"run a command finished with status 5 /bin/sh\n",
            1,
        )
        quiet = folder / "mark-quiet"
        quiet_text = quiet.read_text() if quiet.exists() else ""
        if quiet_text != "try\ntry\ntry\n":
            print("FAIL retry-nested-quiet mark", repr(quiet_text))
            fails += 1
        else:
            print("ok  retry-nested-quiet mark")
        fails += expect(
            folder, "after-fail",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  choose
    "yes"
    ---
    fail with a short message
      "boom"
    run a command
      "/bin/sh"
      "-c"
      "echo ran >> mark-after"
    ---
    hand back a result
      "no"
hand back a result
  "after"
""",
            b"after\n", b"boom\n", 1,
        )
        if (folder / "mark-after").exists():
            print("FAIL after-fail mark was written")
            fails += 1
        else:
            print("ok  after-fail mark")
        fails += expect(
            folder, "repeat-stop",
            """do several in order and stop at the first failure
  run a command
    "/bin/true"
  repeat
    "a"
    "b"
    read a file
      "missing-repeat.txt"
    hand back a result
      "ran"
hand back a result
  "after"
""",
            b"after\n",
            b"read a file could not read missing-repeat.txt\n",
            1,
        )
        return fails


def quiet(folder):
        fails = 0
        fails += expect(
            folder, "retry-quiet-repeat",
            """retry a step
  repeat
    "a"
    "b"
    retry a step
      "1"
      run a command
        "/bin/false"
hand back a result
  "done"
""",
            b"done\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "retry-quiet-missing",
            """retry a step
  repeat
    "a"
    "b"
    retry a step
      "1"
      run a command
        "/no/such/cmd"
hand back a result
  "done"
""",
            b"done\n",
            b"run a command could not start /no/such/cmd\n"
            b"run a command could not start /no/such/cmd\n",
            1,
        )
        fails += expect(
            folder, "retry-quiet-start",
            """retry a step
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/no/such/cmd"
      run a command
        "/bin/true"
    run a command
      "/bin/true"
hand back a result
  "done"
""",
            b"done\n",
            b"run a command could not start /no/such/cmd\n",
            1,
        )
        fails += expect(
            folder, "retry-quiet-once",
            """retry a step
  do several at once
    "1"
    repeat
      "a"
      "b"
      do several in order and stop at the first failure
        run a command
          "/bin/false"
        run a command
          "/bin/sh"
          "-c"
          "echo ran >> mark-quiet-once"
hand back a result
  "done"
""",
            b"done\n",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            0,
        )
        if (folder / "mark-quiet-once").exists():
            print("FAIL retry-quiet-once mark was written")
            fails += 1
        else:
            print("ok  retry-quiet-once mark")
        fails += expect(
            folder, "order-after-block",
            """choose
  "yes"
  ---
  do several in order and stop at the first failure
    run a command
      "/bin/false"
    run a command
      "/bin/sh"
      "-c"
      "echo ran >> mark-order-after"
  hand back a result
    "after"
  ---
  hand back a result
    "other"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        if (folder / "mark-order-after").exists():
            print("FAIL order-after-block mark was written")
            fails += 1
        else:
            print("ok  order-after-block mark")
        # The hand back sits after the choose. The block is the last step
        # of the inner path. The steps after the block still run.
        fails += expect(
            folder, "nested-choose-after",
            """choose
  "yes"
  ---
  choose
    "yes"
    ---
    do several in order and stop at the first failure
      run a command
        "/bin/false"
      run a command
        "/bin/true"
    ---
    nothing
  hand back a result
    "after"
  ---
  nothing
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # The same block is the whole program. Nothing follows, so it exits 1.
        fails += expect(
            folder, "order-choose-last",
            """choose
  "yes"
  ---
  do several in order and stop at the first failure
    run a command
      "/bin/false"
    hand back a result
      "0"
  ---
  nothing
""",
            b"",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        fails += expect(
            folder, "order-after-retry",
            """choose
  "yes"
  ---
  do several in order and stop at the first failure
    retry a step
      run a command
        "/bin/false"
    hand back a result
      "inside"
  hand back a result
    "after"
  ---
  hand back a result
    "other"
""",
            b"after\n",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # D330. A repeat that finishes is not a failed last step.
        fails += expect(
            folder, "retry-repeat-whole",
            """repeat
  "a"
  "b"
  retry a step
    run a command
      "/bin/false"
""",
            b"",
            b"run a command finished with status 1 /bin/false\n"
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        # The same retry, alone on the yes path, is the last root.
        fails += expect(
            folder, "retry-choose-last",
            """choose
  "yes"
  ---
  retry a step
    run a command
      "/bin/false"
  ---
  nothing
""",
            b"",
            b"run a command finished with status 1 /bin/false\n",
            1,
        )
        return fails
