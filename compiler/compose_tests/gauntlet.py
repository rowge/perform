from .common import expect
from .limits import expect_fsize
from .listen import prove_listen_marker
from .faults import prove_at_once_io_errors, prove_at_once_write_faults, prove_capture_faults


def retry_leak_listing():
    parts = []
    for _ in range(12):
        parts.extend([
            "read a file",
            '  "big.bin"',
            "retry a step",
            "  run a command",
            '    "/bin/false"',
            "choose",
            "  command status",
            "  ---",
            "  nothing",
            "  ---",
            "  nothing",
        ])
    return "\n".join(parts) + "\n"


def prove_gauntlet_runtime(folder):
    """Permanent regressions for the ba2202c gauntlet findings."""
    fails = 0
    (folder / "big.bin").write_bytes(b"x" * (4 * 1024 * 1024))
    fails += expect_fsize(
        folder,
        "retry-source-snap-as",
        retry_leak_listing(),
        b"",
        b"run a command finished with status 1 /bin/false\n" * 12,
        0,
        limit=40960 * 1024,
        kind="as",
    )
    fails += expect(folder, "choose-nested-status-cmp", """run a command
  "/bin/false"
choose
  compare
    command status
    choose
      "yes"
      ---
      hand back a result
        "1"
      ---
      nothing
    equal
  ---
  hand back a result
    "hit"
  ---
  nothing
""", b"hit\n", b"", 0)
    fails += expect(folder, "choose-nested-block-cmp", """do several in order and stop at the first failure
  read a file
    "nonexistent"
choose
  compare
    block failed
    choose
      "yes"
      ---
      hand back a result
        "1"
      ---
      nothing
    equal
  ---
  hand back a result
    "hit"
  ---
  nothing
""", b"hit\n", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "choose-nested-nothing-cmp", """run a command
  "/bin/true"
choose
  compare
    command status
    choose
      read a file
        "nonexistent"
      ---
      hand back a result
        "1"
      ---
      nothing
    equal
  ---
  hand back a result
    "hit"
  ---
  nothing
""", b"", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "choose-inner-status-cmp", """run a command
  "/bin/false"
choose
  compare
    choose
      "yes"
      ---
      hand back a result
        command status
      ---
      nothing
    "1"
    equal
  ---
  hand back a result
    "hit"
  ---
  nothing
""", b"hit\n", b"", 0)
    fails += expect(folder, "choose-wrap-retry-read", """do several in order and stop at the first failure
  choose
    "yes"
    ---
    retry a step
      read a file
        "nonexistent"
    ---
    nothing
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
""", b"handled\n", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "choose-wrap-retry-cmd", """do several in order and stop at the first failure
  choose
    "yes"
    ---
    retry a step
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
  nothing
""", b"handled\n", b"run a command finished with status 1 /bin/false\n", 0)
    fails += expect(folder, "choose-retry-cont", """choose
  "yes"
  ---
  retry a step
    run a command
      "/bin/false"
  hand back a result
    "after"
  ---
  nothing
""", b"after\n", b"run a command finished with status 1 /bin/false\n", 1)
    fails += expect(folder, "choose-retry-cont2", """choose
  "yes"
  ---
  retry a step
    read a file
      "nonexistent"
  hand back a result
    "next"
  ---
  nothing
""", b"next\n", b"read a file could not read nonexistent\n", 1)
    fails += expect(folder, "choose-nested-later-step", """choose
  "yes"
  ---
  choose
    "yes"
    ---
    retry a step
      read a file
        "nonexistent"
    ---
    nothing
  hand back a result
    "after"
  ---
  nothing
""", b"after\n", b"read a file could not read nonexistent\n", 1)
    fails += expect(folder, "choose-wrap-retry-unhandled", """choose
  "yes"
  ---
  retry a step
    run a command
      "/bin/false"
  ---
  nothing
hand back a result
  "after"
""", b"after\n", b"run a command finished with status 1 /bin/false\n", 1)
    fails += expect(folder, "retry-how-block", """retry a step
  how long something took
    do several in order and stop at the first failure
      hand back a result
        "once"
      read a file
        "nonexistent"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
""", b"once\nhandled\n", b"read a file could not read nonexistent\n", 0)
    fails += expect(folder, "block-how-retry", """do several in order and stop at the first failure
  how long something took
    retry a step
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
    fails += expect(folder, "how-retry-unhandled", """how long something took
  retry a step
    read a file
      "nonexistent"
hand back a result
  "after"
""", b"after\n", b"read a file could not read nonexistent\n", 1)
    fails += prove_listen_marker(
        folder,
        "listen-retry-how-block",
        """listen for HTTP
  "18110"
  GET
  "/health"
  retry a step
    how long something took
      do several in order and stop at the first failure
        append
          "marker.txt"
          "once"
        fail with a short message
          "boom"
""",
        18110,
        b"HTTP/1.1 200",
        b"once\n",
        b"boom\n",
    )
    fails += prove_listen_marker(
        folder,
        "listen-how-block",
        """listen for HTTP
  "18111"
  GET
  "/health"
  how long something took
    do several in order and stop at the first failure
      append
        "marker.txt"
        "once"
      fail with a short message
        "boom"
""",
        18111,
        b"HTTP/1.1 200",
        b"once\n",
        b"boom\n",
    )
    fails += prove_listen_marker(
        folder,
        "listen-nested-retry-silence",
        """listen for HTTP
  "18112"
  GET
  "/health"
  retry a step
    choose
      do several in order and stop at the first failure
        append
          "marker.txt"
          "once"
        fail with a short message
          "boom"
      ---
      nothing
      ---
      nothing
""",
        18112,
        b"HTTP/1.1 200",
        b"once\n",
        b"boom\n",
    )
    fails += prove_at_once_io_errors(folder)
    fails += prove_capture_faults(folder)
    fails += prove_at_once_write_faults(folder)

    def nested_order_listing(depth):
        lines = []
        for i in range(depth):
            lines.append("  " * i + "do several in order and stop at the first failure")
        lines.append("  " * depth + "hand back a result")
        lines.append("  " * (depth + 1) + '"ok"')
        return "\n".join(lines) + "\n"

    fails += expect(
        folder, "catcher-depth-64", nested_order_listing(64), b"ok\n", b"", 0
    )
    fails += expect(
        folder,
        "catcher-depth-65",
        nested_order_listing(65),
        b"",
        b"the program ran out of memory\n",
        1,
    )
    (folder / "block-outer.txt").write_bytes(b"apple\n")
    (folder / "block-inner.txt").write_bytes(b"apple\n")
    fails += expect(
        folder,
        "nested-block-read-then-replace",
        """read a file
  "block-outer.txt"
do several in order and stop at the first failure
  read a file
    "block-inner.txt"
replace text
  "apple"
  ---
  "pear"
""",
        b"pear\n",
        b"",
        0,
    )
    for path in ("block-outer.txt", "block-inner.txt"):
        got = (folder / path).read_bytes()
        if got != b"apple\n":
            print("FAIL nested-block-read-then-replace file", path, got)
            fails += 1
        else:
            print("ok  nested-block-read-then-replace file", path)
    return fails


def runtime(folder):
        fails = 0
        fails += prove_gauntlet_runtime(folder)
        return fails
