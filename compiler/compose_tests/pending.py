from .common import expect


def prove_d383(folder):
    """D383. An unhandled failure survives a later success."""
    fails = 0
    fails += expect(
        folder, "unhandled-retry-then-hand",
        """retry a step
  run a command
    "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "handled-retry-status",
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
    "hello"
""",
        b"hello\n",
        b"run a command finished with status 1 /bin/false\n",
        0,
    )
    fails += expect(
        folder, "unhandled-block-then-hand",
        """do several in order and stop at the first failure
  run a command
    "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "handled-block-failed",
        """do several in order and stop at the first failure
  run a command
    "/bin/false"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        b"run a command finished with status 1 /bin/false\n",
        0,
    )
    fails += expect(
        folder, "repeat-unhandled-pass",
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
        folder, "unhandled-root-false-then-hand",
        """run a command
  "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"",
        1,
    )
    fails += expect(
        folder, "handled-root-false-status",
        """run a command
  "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "hello"
""",
        b"hello\n",
        b"",
        0,
    )
    fails += expect(
        folder, "mask-retry-then-true-status",
        """retry a step
  read a file
    "missing-d383.txt"
run a command
  "/bin/true"
choose
  compare
    command status
    "0"
    equal
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"read a file could not read missing-d383.txt\n",
        1,
    )
    fails += expect(
        folder, "mask-block-then-command-status",
        """do several in order and stop at the first failure
  read a file
    "missing-d383-block.txt"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"read a file could not read missing-d383-block.txt\n",
        1,
    )
    fails += expect(
        folder, "mask-download-then-retry-status",
        """download to a file
  "http://127.0.0.1:9/x"
  "d383-got.bin"
  "1"
retry a step
  run a command
    "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"download to a file could not reach http://127.0.0.1:9/x\n"
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "mask-two-retries-second-status",
        """retry a step
  run a command
    "/bin/false"
retry a step
  run a command
    "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"run a command finished with status 1 /bin/false\n"
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "shadow-command-status",
        """name a value
  command status
  "0"
run a command
  "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        1,
    )
    fails += expect(
        folder, "quoted-command-status",
        """run a command
  "/bin/false"
choose
  "command status"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-command-test-nonzero",
        """choose
  run a command
    "/bin/sh"
    "-c"
    "exit 1"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "x"
""",
        b"x\n",
        b"",
        0,
    )
    fails += expect(
        folder, "retry-choose-command-recovers",
        """retry a step
  "3"
  choose
    "yes"
    ---
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-retry-choose-recover; test $(wc -l < mark-retry-choose-recover) -eq 1 && exit 3; exit 0"
    ---
    nothing
hand back a result
  "after"
""",
        b"after\n",
        b"",
        0,
    )
    recover_mark = folder / "mark-retry-choose-recover"
    if not recover_mark.is_file() or recover_mark.read_bytes() != b"try\ntry\n":
        got = recover_mark.read_bytes() if recover_mark.is_file() else None
        print("FAIL retry-choose-command-recovers mark", got)
        fails += 1
    else:
        print("ok  retry-choose-command-recovers mark")
    fails += expect(
        folder, "retry-block-recovers",
        """retry a step
  "3"
  do several in order and stop at the first failure
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-retry-block-recover; test $(wc -l < mark-retry-block-recover) -eq 1 && exit 1; exit 0"
hand back a result
  "after"
""",
        b"after\n",
        b"",
        0,
    )
    block_mark = folder / "mark-retry-block-recover"
    if not block_mark.is_file() or block_mark.read_bytes() != b"try\ntry\n":
        got = block_mark.read_bytes() if block_mark.is_file() else None
        print("FAIL retry-block-recovers mark", got)
        fails += 1
    else:
        print("ok  retry-block-recovers mark")
    fails += expect(
        folder, "retry-inside-order-handled-by-block-failed",
        """do several in order and stop at the first failure
  retry a step
    run a command
      "/bin/false"
  hand back a result
    "inside"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        b"run a command finished with status 1 /bin/false\n",
        0,
    )
    fails += expect(
        folder, "choose-fail-test-overwrites-prior-status",
        """run a command
  "/bin/false"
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
    "after"
""",
        b"after\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "retry-overwrites-prior-status-then-recovers",
        """run a command
  "/bin/false"
retry a step
  run a command
    "/bin/sh"
    "-c"
    "echo try >> mark-retry-overwrite; test $(wc -l < mark-retry-overwrite) -eq 1 && exit 1; exit 0"
hand back a result
  "hello"
""",
        b"hello\n",
        b"",
        1,
    )
    overwrite_mark = folder / "mark-retry-overwrite"
    if not overwrite_mark.is_file() or overwrite_mark.read_bytes() != b"try\ntry\n":
        got = overwrite_mark.read_bytes() if overwrite_mark.is_file() else None
        print("FAIL retry-overwrites-prior-status-then-recovers mark", got)
        fails += 1
    else:
        print("ok  retry-overwrites-prior-status-then-recovers mark")
    fails += expect(
        folder, "repeat-last-pass-command-fails",
        """repeat
  "a"
  run a command
    "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"",
        1,
    )
    fails += expect(
        folder, "how-long-nonlast-false-then-hand",
        """how long something took
  run a command
    "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"",
        1,
    )
    fails += expect(
        folder, "nested-block-stop-then-hand",
        """do several in order and stop at the first failure
  do several in order and stop at the first failure
    run a command
      "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "retry-in-repeat-in-block-then-hand",
        """do several in order and stop at the first failure
  repeat
    "a"
    retry a step
      "1"
      run a command
        "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        b"run a command finished with status 1 /bin/false\n",
        1,
    )
    fails += expect(
        folder, "nested-block-stop-read",
        """do several in order and stop at the first failure
  do several in order and stop at the first failure
    run a command
      "/bin/false"
  choose
    block failed
    ---
    hand back a result
      "handled"
    ---
    hand back a result
      "missed"
""",
        b"handled\n",
        b"run a command finished with status 1 /bin/false\n",
        0,
    )
    fails += prove_audit_choose_deferral(folder)
    fails += prove_audit_nested_retry(folder)
    return fails


def prove_audit_choose_deferral(folder):
    """A nested block stop is recorded unless it is the direct choose test."""
    fails = 0
    status = b"run a command finished with status 1 /bin/false\n"
    fails += expect(
        folder, "choose-test-nested-block-stop",
        """choose
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-nested-block-then-yes",
        """choose
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    hand back a result
      "yes"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-repeat-nested-block-stop",
        """choose
  repeat
    "a"
    do several in order and stop at the first failure
      run a command
        "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        1,
    )
    fails += expect(
        folder, "compare-direct-block-stop",
        """compare
  do several in order and stop at the first failure
    run a command
      "/bin/false"
  "yes"
  equal
hand back a result
  "after"
""",
        b"after\n",
        status,
        1,
    )
    fails += expect(
        folder, "compare-nested-block-stop",
        """compare
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    hand back a result
      "yes"
  "yes"
  equal
hand back a result
  "after"
""",
        b"after\n",
        status,
        1,
    )
    fails += expect(
        folder, "math-nested-block-stop",
        """math
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    hand back a result
      "2"
  "3"
  add
hand back a result
  "after"
""",
        b"after\n",
        status,
        1,
    )
    fails += expect(
        folder, "time-nested-block-stop",
        """change a time
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    read a written time
      "2020-01-31"
  add
  "1 day"
format a time
  "%Y-%m-%d"
hand back a result
  "after"
""",
        b"after\n",
        status,
        1,
    )
    fails += expect(
        folder, "choose-test-compare-direct-block-stop",
        """choose
  compare
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    "yes"
    equal
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-compare-nested-block-stop",
        """choose
  compare
    do several in order and stop at the first failure
      do several in order and stop at the first failure
        run a command
          "/bin/false"
      hand back a result
        "yes"
    "yes"
    equal
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-math-block-stop",
        """choose
  math
    do several in order and stop at the first failure
      hand back a result
        "1"
      run a command
        "/bin/false"
    "2"
    add
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-math-nested-block-stop",
        """choose
  math
    do several in order and stop at the first failure
      do several in order and stop at the first failure
        run a command
          "/bin/false"
      hand back a result
        "5"
    "5"
    add
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-test-time-nested-block-stop",
        """choose
  change a time
    do several in order and stop at the first failure
      do several in order and stop at the first failure
        run a command
          "/bin/false"
      read a written time
        "2020-01-31"
    add
    "1 day"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"held\n",
        b"",
        1,
    )
    fails += expect(
        folder, "choose-direct-block",
        """choose
  do several in order and stop at the first failure
    run a command
      "/bin/false"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        status,
        0,
    )
    fails += expect(
        folder, "choose-test-nested-block-read",
        """choose
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    choose
      block failed
      ---
      hand back a result
        "yes"
      ---
      hand back a result
        "no"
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
    fails += expect(
        folder, "retry-inside-choose-test-block",
        """choose
  do several in order and stop at the first failure
    retry a step
      "1"
      run a command
        "/bin/false"
    hand back a result
      "yes"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        status,
        0,
    )
    fails += expect(
        folder, "choose-test-math-direct-block-stop",
        """choose
  math
    do several in order and stop at the first failure
      run a command
        "/bin/false"
    "3"
    add
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"math could not use \n" + status,
        0,
    )
    fails += expect(
        folder, "compare-block-operand-ok",
        """compare
  do several in order and stop at the first failure
    hand back a result
      "yes"
  "yes"
  equal
""",
        b"yes\n",
        b"",
        0,
    )
    fails += expect(
        folder, "math-block-operand-ok",
        """math
  do several in order and stop at the first failure
    hand back a result
      "2"
  "3"
  add
""",
        b"5\n",
        b"",
        0,
    )
    fails += expect(
        folder, "time-block-operand-ok",
        """change a time
  do several in order and stop at the first failure
    read a written time
      "2020-01-31"
  add
  "1 day"
format a time
  "%Y-%m-%d"
""",
        b"2020-02-01\n",
        b"",
        0,
    )
    return fails


def prove_audit_nested_retry(folder):
    """An outer retry keeps the inner retry's failure kind."""
    fails = 0
    status = b"run a command finished with status 1 /bin/false\n"
    fails += expect(
        folder, "retry-nested-command-status",
        """retry a step
  retry a step
    run a command
      "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-nested-command-status-3",
        """retry a step
  retry a step
    retry a step
      run a command
        "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-nested-block-failed",
        """retry a step
  retry a step
    do several in order and stop at the first failure
      run a command
        "/bin/false"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-nested-then-hand",
        """retry a step
  retry a step
    run a command
      "/bin/false"
hand back a result
  "hello"
""",
        b"hello\n",
        status,
        1,
    )
    fails += expect(
        folder, "retry-nested-cannot-start-status",
        """retry a step
  retry a step
    run a command
      "/nonexistent-perform-cmd"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        b"run a command could not start /nonexistent-perform-cmd\n",
        1,
    )
    fails += expect(
        folder, "retry-nested-block-wrong-status",
        """retry a step
  retry a step
    do several in order and stop at the first failure
      run a command
        "/bin/false"
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        status,
        1,
    )
    fails += expect(
        folder, "retry-choose-inner-command-status",
        """retry a step
  choose
    "yes"
    ---
    retry a step
      run a command
        "/bin/false"
    ---
    nothing
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-choose-inner-block-failed",
        """retry a step
  choose
    "yes"
    ---
    retry a step
      do several in order and stop at the first failure
        run a command
          "/bin/false"
    ---
    nothing
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-choose-inner-command-then-hand",
        """retry a step
  choose
    "yes"
    ---
    retry a step
      run a command
        "/bin/false"
    ---
    nothing
hand back a result
  "hello"
""",
        b"hello\n",
        status,
        1,
    )
    fails += expect(
        folder, "retry-choose-inner-block-then-hand",
        """retry a step
  choose
    "yes"
    ---
    retry a step
      do several in order and stop at the first failure
        run a command
          "/bin/false"
    ---
    nothing
hand back a result
  "hello"
""",
        b"hello\n",
        status,
        1,
    )
    fails += expect(
        folder, "retry-choose-inner-command-then-fail",
        """retry a step
  choose
    "yes"
    ---
    retry a step
      run a command
        "/bin/false"
    fail with a short message
      "short"
    ---
    nothing
choose
  command status
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "handled"
""",
        b"handled\n",
        status + b"short\n",
        1,
    )
    fails += expect(
        folder, "retry-block-inner-retry-block-failed",
        """retry a step
  do several in order and stop at the first failure
    retry a step
      run a command
        "/bin/false"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        status,
        0,
    )
    fails += expect(
        folder, "retry-how-long-inner-block-failed",
        """retry a step
  how long something took
    retry a step
      do several in order and stop at the first failure
        run a command
          "/bin/false"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  hand back a result
    "missed"
""",
        b"handled\n",
        status,
        0,
    )
    return fails


def history(folder):
        fails = 0
        fails += prove_d383(folder)
        return fails
