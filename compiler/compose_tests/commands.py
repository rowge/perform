from .common import expect


def propagation(folder):
        fails = 0
        # D331. A hand back that is not the last root still lets the next step run.
        # The command's own output stays in the flow. The mark shows it ran,
        # and the later hand back still writes.
        fails += expect(
            folder, "hand-mid-write",
            """hand back a result
  "first"
run a command
  "/bin/sh"
  "-c"
  "echo second >> mark-hand-mid"
hand back a result
  "third"
""",
            b"first\nthird\n",
            b"",
            0,
        )
        hand_mark = folder / "mark-hand-mid"
        if not hand_mark.is_file() or hand_mark.read_bytes() != b"second\n":
            got = hand_mark.read_bytes() if hand_mark.is_file() else None
            print("FAIL hand-mid-write mark", got)
            fails += 1
        else:
            print("ok  hand-mid-write mark")
        # D332. A plain last root command with a status other than 0 exits 1.
        # No status line is written.
        fails += expect(
            folder, "command-last-fail",
            """run a command
  "/bin/false"
""",
            b"",
            b"",
            1,
        )
        # The last command's own output is still written. D332 only drops
        # the status line.
        fails += expect(
            folder, "command-last-output",
            """run a command
  "/bin/sh"
  "-c"
  "echo hi; exit 3"
""",
            b"hi\n",
            b"",
            1,
        )
        # The same command at the end of a choose path still writes its
        # own output. The root step is the choose, not the command.
        fails += expect(
            folder, "choose-command-output",
            """choose
  "yes"
  ---
  run a command
    "/bin/sh"
    "-c"
    "echo hi; exit 3"
  ---
  nothing
""",
            b"hi\n",
            b"",
            1,
        )
        # D339. An earlier command on the path does not stop the later one.
        # The screen is the last command's output.
        fails += expect(
            folder, "choose-two-commands",
            """choose
  "yes"
  ---
  run a command
    "/bin/sh"
    "-c"
    "echo mid; exit 2"
  run a command
    "/bin/sh"
    "-c"
    "echo end; exit 7"
  ---
  nothing
""",
            b"end\n",
            b"",
            1,
        )
        # The choose is not the last root. It does not decide the exit.
        fails += expect(
            folder, "choose-command-then",
            """choose
  "yes"
  ---
  run a command
    "/bin/sh"
    "-c"
    "echo hi; exit 3"
  ---
  nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        # A retry of that choose fails the try. The command's output stays off
        # the screen. The mark shows all three tries ran.
        fails += expect(
            folder, "retry-choose-command",
            """retry a step
  "3"
  choose
    "yes"
    ---
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-retry-choose; echo hi; exit 3"
    ---
    nothing
""",
            b"",
            b"run a command finished with status 3 /bin/sh\n",
            1,
        )
        retry_mark = folder / "mark-retry-choose"
        if not retry_mark.is_file() or retry_mark.read_bytes() != b"try\ntry\ntry\n":
            got = retry_mark.read_bytes() if retry_mark.is_file() else None
            print("FAIL retry-choose-command mark", got)
            fails += 1
        else:
            print("ok  retry-choose-command mark")
        # The same choose inside an in-order block stops the block.
        fails += expect(
            folder, "order-choose-command",
            """do several in order and stop at the first failure
  choose
    "yes"
    ---
    run a command
      "/bin/sh"
      "-c"
      "echo hi; exit 3"
    ---
    nothing
  hand back a result
    "should not run"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 3 /bin/sh\n",
            1,
        )
        # A direct retry still writes the status line and not the command's output.
        fails += expect(
            folder, "retry-command-output",
            """retry a step
  "1"
  run a command
    "/bin/sh"
    "-c"
    "echo hi; exit 3"
""",
            b"",
            b"run a command finished with status 3 /bin/sh\n",
            1,
        )
        # A repeat still runs the next member. The command is not a rejected pass.
        fails += expect(
            folder, "repeat-choose-command",
            """repeat
  "a"
  "b"
  choose
    "yes"
    ---
    run a command
      "/bin/sh"
      "-c"
      "echo x >> mark-repeat-choose; exit 3"
    ---
    nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        repeat_mark = folder / "mark-repeat-choose"
        if not repeat_mark.is_file() or repeat_mark.read_bytes() != b"x\nx\n":
            got = repeat_mark.read_bytes() if repeat_mark.is_file() else None
            print("FAIL repeat-choose-command mark", got)
            fails += 1
        else:
            print("ok  repeat-choose-command mark")
        # D339. A nested choose that is not the last root does not skip
        # the later step. No status line. The root after it still runs.
        fails += expect(
            folder, "nested-choose-root",
            """choose
  "yes"
  ---
  choose
    "yes"
    ---
    run a command
      "/bin/sh"
      "-c"
      "echo hi; exit 3"
    ---
    nothing
  hand back a result
    "after choose"
  ---
  nothing
hand back a result
  "after"
""",
            b"after choose\nafter\n",
            b"",
            1,
        )
        # A repeat between the choose and the block keeps every pass.
        # The block does not stop, and it does not write a status line.
        fails += expect(
            folder, "order-repeat-choose",
            """do several in order and stop at the first failure
  repeat
    "a"
    "b"
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo pass >> mark-order-repeat; exit 3"
      ---
      nothing
  hand back a result
    "block goes on"
hand back a result
  "after"
""",
            b"block goes on\nafter\n",
            b"",
            1,
        )
        order_repeat = folder / "mark-order-repeat"
        if not order_repeat.is_file() or order_repeat.read_bytes() != b"pass\npass\n":
            got = order_repeat.read_bytes() if order_repeat.is_file() else None
            print("FAIL order-repeat-choose mark", got)
            fails += 1
        else:
            print("ok  order-repeat-choose mark")
        # The same repeat with the command itself, and no choose, matches.
        fails += expect(
            folder, "order-repeat-command",
            """do several in order and stop at the first failure
  repeat
    "a"
    "b"
    run a command
      "/bin/sh"
      "-c"
      "echo pass >> mark-order-repeat-command; exit 3"
  hand back a result
    "block goes on"
hand back a result
  "after"
""",
            b"block goes on\nafter\n",
            b"",
            1,
        )
        order_repeat_command = folder / "mark-order-repeat-command"
        if (
            not order_repeat_command.is_file()
            or order_repeat_command.read_bytes() != b"pass\npass\n"
        ):
            got = (
                order_repeat_command.read_bytes()
                if order_repeat_command.is_file() else None
            )
            print("FAIL order-repeat-command mark", got)
            fails += 1
        else:
            print("ok  order-repeat-command mark")
        # A retry of that repeat does not fail the try.
        fails += expect(
            folder, "retry-repeat-choose",
            """retry a step
  "3"
  repeat
    "a"
    "b"
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-retry-repeat; exit 3"
      ---
      nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        retry_repeat = folder / "mark-retry-repeat"
        if not retry_repeat.is_file() or retry_repeat.read_bytes() != b"try\ntry\n":
            got = retry_repeat.read_bytes() if retry_repeat.is_file() else None
            print("FAIL retry-repeat-choose mark", got)
            fails += 1
        else:
            print("ok  retry-repeat-choose mark")
        # A choose whose path ends on a repeat does not take the status.
        fails += expect(
            folder, "choose-repeat-command",
            """choose
  "yes"
  ---
  repeat
    "a"
    "b"
    run a command
      "/bin/sh"
      "-c"
      "echo pass >> mark-choose-repeat; exit 3"
  ---
  nothing
""",
            b"",
            b"",
            1,
        )
        choose_repeat = folder / "mark-choose-repeat"
        if not choose_repeat.is_file() or choose_repeat.read_bytes() != b"pass\npass\n":
            got = choose_repeat.read_bytes() if choose_repeat.is_file() else None
            print("FAIL choose-repeat-command mark", got)
            fails += 1
        else:
            print("ok  choose-repeat-command mark")
        # The same shape inside a block. Both passes run, and the block goes on.
        fails += expect(
            folder, "order-choose-repeat",
            """do several in order and stop at the first failure
  choose
    "yes"
    ---
    repeat
      "a"
      "b"
      run a command
        "/bin/sh"
        "-c"
        "echo pass >> mark-order-choose-repeat; exit 3"
    ---
    nothing
  hand back a result
    "block goes on"
hand back a result
  "after"
""",
            b"block goes on\nafter\n",
            b"",
            1,
        )
        order_choose_repeat = folder / "mark-order-choose-repeat"
        if (
            not order_choose_repeat.is_file()
            or order_choose_repeat.read_bytes() != b"pass\npass\n"
        ):
            got = (
                order_choose_repeat.read_bytes()
                if order_choose_repeat.is_file() else None
            )
            print("FAIL order-choose-repeat mark", got)
            fails += 1
        else:
            print("ok  order-choose-repeat mark")
        # how long something took does not pass a command's status to a retry.
        # A choose around it is the same try.
        fails += expect(
            folder, "retry-howlong-command",
            """retry a step
  "3"
  how long something took
    run a command
      "/bin/sh"
      "-c"
      "echo try >> mark-howlong; exit 3"
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        howlong_mark = folder / "mark-howlong"
        if not howlong_mark.is_file() or howlong_mark.read_bytes() != b"try\n":
            got = howlong_mark.read_bytes() if howlong_mark.is_file() else None
            print("FAIL retry-howlong-command mark", got)
            fails += 1
        else:
            print("ok  retry-howlong-command mark")
        fails += expect(
            folder, "retry-choose-howlong",
            """retry a step
  "3"
  choose
    "yes"
    ---
    how long something took
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-choose-howlong; exit 3"
    ---
    nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        choose_howlong = folder / "mark-choose-howlong"
        if not choose_howlong.is_file() or choose_howlong.read_bytes() != b"try\n":
            got = choose_howlong.read_bytes() if choose_howlong.is_file() else None
            print("FAIL retry-choose-howlong mark", got)
            fails += 1
        else:
            print("ok  retry-choose-howlong mark")
        # A block inside one at-once member stops. The step after that
        # block still runs. The member itself finishes.
        fails += expect(
            folder, "atonce-order-choose",
            """do several at once
  "1"
  repeat
    "one"
    do several in order and stop at the first failure
      choose
        "yes"
        ---
        run a command
          "/bin/sh"
          "-c"
          "echo x >> mark-atonce-inside; exit 3"
        ---
        nothing
      run a command
        "/usr/bin/touch"
        "mark-atonce-should-not"
    run a command
      "/usr/bin/touch"
      "mark-atonce-after"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 3 /bin/sh\n",
            0,
        )
        atonce_inside = folder / "mark-atonce-inside"
        atonce_should_not = folder / "mark-atonce-should-not"
        atonce_after = folder / "mark-atonce-after"
        if (
            not atonce_inside.is_file()
            or atonce_inside.read_bytes() != b"x\n"
            or atonce_should_not.exists()
            or not atonce_after.is_file()
        ):
            print(
                "FAIL atonce-order-choose marks",
                atonce_inside.read_bytes() if atonce_inside.is_file() else None,
                atonce_should_not.exists(),
                atonce_after.is_file(),
            )
            fails += 1
        else:
            print("ok  atonce-order-choose marks")
        # D339, amended. An inner choose earlier on the outer path does
        # not stop the later steps. The block goes on. No status line.
        # That matches a command in the same place.
        fails += expect(
            folder, "order-nested-choose",
            """do several in order and stop at the first failure
  choose
    "yes"
    ---
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo x >> mark-nested-order; exit 3"
      ---
      nothing
    run a command
      "/usr/bin/touch"
      "mark-nested-later"
    ---
    nothing
  hand back a result
    "block goes on"
hand back a result
  "after"
""",
            b"block goes on\nafter\n",
            b"",
            1,
        )
        nested_order = folder / "mark-nested-order"
        nested_later = folder / "mark-nested-later"
        if (
            not nested_order.is_file()
            or nested_order.read_bytes() != b"x\n"
            or not nested_later.is_file()
        ):
            print(
                "FAIL order-nested-choose marks",
                nested_order.read_bytes() if nested_order.is_file() else None,
                nested_later.is_file(),
            )
            fails += 1
        else:
            print("ok  order-nested-choose marks")
        # The inner choose is the last step of the outer path, so the
        # block stops. That matches a command at the end of the path.
        fails += expect(
            folder, "order-nested-choose-last",
            """do several in order and stop at the first failure
  choose
    "yes"
    ---
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo x >> mark-nested-last; exit 3"
      ---
      nothing
    ---
    nothing
  run a command
    "/usr/bin/touch"
    "mark-nested-last-later"
hand back a result
  "after"
""",
            b"after\n",
            b"run a command finished with status 3 /bin/sh\n",
            1,
        )
        nested_last = folder / "mark-nested-last"
        nested_last_later = folder / "mark-nested-last-later"
        if (
            not nested_last.is_file()
            or nested_last.read_bytes() != b"x\n"
            or nested_last_later.exists()
        ):
            print(
                "FAIL order-nested-choose-last marks",
                nested_last.read_bytes() if nested_last.is_file() else None,
                nested_last_later.exists(),
            )
            fails += 1
        else:
            print("ok  order-nested-choose-last marks")
        # The same inner choose under a retry is one try. The later
        # step runs, and the retry does not write a status line.
        fails += expect(
            folder, "retry-choose-nested",
            """retry a step
  "3"
  choose
    "yes"
    ---
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-retry-nested; exit 3"
      ---
      nothing
    run a command
      "/usr/bin/touch"
      "mark-retry-nested-later"
    ---
    nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        retry_nested = folder / "mark-retry-nested"
        retry_nested_later = folder / "mark-retry-nested-later"
        if (
            not retry_nested.is_file()
            or retry_nested.read_bytes() != b"try\n"
            or not retry_nested_later.is_file()
        ):
            print(
                "FAIL retry-choose-nested marks",
                retry_nested.read_bytes() if retry_nested.is_file() else None,
                retry_nested_later.is_file(),
            )
            fails += 1
        else:
            print("ok  retry-choose-nested marks")
        # A choose inside how long does not fail the block around it.
        fails += expect(
            folder, "order-howlong-choose",
            """do several in order and stop at the first failure
  how long something took
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-order-howlong-choose; exit 3"
      ---
      nothing
  hand back a result
    "block goes on"
hand back a result
  "after"
""",
            b"block goes on\nafter\n",
            b"",
            1,
        )
        order_howlong_choose = folder / "mark-order-howlong-choose"
        if (
            not order_howlong_choose.is_file()
            or order_howlong_choose.read_bytes() != b"try\n"
        ):
            got = (
                order_howlong_choose.read_bytes()
                if order_howlong_choose.is_file() else None
            )
            print("FAIL order-howlong-choose mark", got)
            fails += 1
        else:
            print("ok  order-howlong-choose mark")
        # The same choose inside how long is one try of the retry.
        fails += expect(
            folder, "retry-howlong-choose",
            """retry a step
  "3"
  how long something took
    choose
      "yes"
      ---
      run a command
        "/bin/sh"
        "-c"
        "echo try >> mark-retry-howlong-choose; exit 3"
      ---
      nothing
hand back a result
  "after"
""",
            b"after\n",
            b"",
            1,
        )
        retry_howlong_choose = folder / "mark-retry-howlong-choose"
        if (
            not retry_howlong_choose.is_file()
            or retry_howlong_choose.read_bytes() != b"try\n"
        ):
            got = (
                retry_howlong_choose.read_bytes()
                if retry_howlong_choose.is_file() else None
            )
            print("FAIL retry-howlong-choose mark", got)
            fails += 1
        else:
            print("ok  retry-howlong-choose mark")
        # A failed retry is not a failed last command. The directory stays put.
        fails += expect(
            folder, "retry-not-command-output",
            """working directory
  "."
retry a step
  "1"
  do several in order and stop at the first failure
    run a command
      "/bin/no-such-perform-command"
    hand back a result
      "after"
""",
            b"",
            b"run a command could not start /bin/no-such-perform-command\n",
            1,
        )
        return fails
