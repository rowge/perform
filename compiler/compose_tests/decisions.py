from .common import expect


def prove_d375(folder):
    """D375. Inside a quoted line, \\\" is one quote mark."""
    fails = 0
    fails += expect(
        folder, "quoted-backslash",
        """hand back a result
  "a\\"b"
""",
        b'a"b\n',
        b"",
        0,
    )
    fails += expect(
        folder, "quoted-json-escaped",
        """hand back a result
  "{\\"ok\\": true}"
""",
        b'{"ok": true}\n',
        b"",
        0,
    )
    fails += expect(
        folder, "quoted-json-raw",
        """hand back a result
  "{"ok": true}"
""",
        b'{"ok": true}\n',
        b"",
        0,
    )
    fails += expect(
        folder, "quoted-other-backslash",
        """hand back a result
  "a\\\\b"
""",
        b"a\\\\b\n",
        b"",
        0,
    )
    fails += expect(
        folder, "unquoted-backslash",
        """run a command
  "/bin/echo"
  "a\\\\\\"b"
""",
        b'a\\"b\n',
        b"",
        0,
    )
    return fails


def prove_d379(folder):
    """D379. Choose truth and quoted literal tests."""
    fails = 0
    fails += expect(
        folder, "quoted-yes-shadow",
        """name a value
  yes
  "no"
choose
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
        0,
    )
    fails += expect(
        folder, "choose-unquoted-stored-yes",
        """name a value
  flag
  "yes"
choose
  flag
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
        folder, "choose-count-zero-test",
        """choose
  count
    "count of zebra lines"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        0,
    )
    return fails


def prove_d380(folder):
    """D380. A rejected choose test writes its reason, then the missed path."""
    fails = 0
    (folder / "empty-choose-miss.txt").write_bytes(b"")
    fails += expect(
        folder, "choose-fail-compare",
        """run a command
  "/bin/echo"
  "prev"
choose
  compare
    read a file
      "missing-compare-side.txt"
    "x"
    equal
  ---
  hand back a result
    "held"
  ---
  hand back a result
    last
""",
        b"prev\n",
        b"read a file could not read missing-compare-side.txt\n",
        0,
    )
    fails += expect(
        folder, "choose-fail-quiet-miss",
        """choose
  read a file
    "empty-choose-miss.txt"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"",
        0,
    )
    fails += expect(
        folder, "choose-fail-quiet-compare",
        """choose
  compare
    "a"
    "b"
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
        0,
    )
    fails += expect(
        folder, "choose-fail-retry-recovers",
        """choose
  retry a step
    "2"
    run a command
      "/bin/sh"
      "-c"
      "if [ -f d380-tried ]; then printf 'yes\\n'; else printf x > d380-tried; exit 1; fi"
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
        folder, "choose-fail-retry-exhausted",
        """choose
  retry a step
    "2"
    read a file
      "missing-retry-exhausted.txt"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        b"missed\n",
        b"read a file could not read missing-retry-exhausted.txt\n",
        0,
    )
    fails += expect(
        folder, "choose-fail-retry-outer",
        """retry a step
  "2"
  choose
    read a file
      "missing-retry-outer.txt"
    ---
    hand back a result
      "held"
    ---
    hand back a result
      "missed"
""",
        b"missed\n",
        b"read a file could not read missing-retry-outer.txt\n",
        0,
    )
    fails += expect(
        folder, "choose-fail-command-miss",
        """choose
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
        0,
    )
    return fails


def prove_d381(folder):
    """D381. Replace writes while the last successful read is still live."""
    fails = 0

    def kept(name, path, want):
        nonlocal fails
        got_path = folder / path
        got = got_path.read_bytes() if got_path.is_file() else None
        if got != want:
            print("FAIL", name, "file", got)
            fails += 1
        else:
            print("ok ", name, "file")

    (folder / "after-name.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-name",
        """read a file
  "after-name.txt"
name a value
  kept
replace text
  "alpha"
  ---
  "BETA"
""",
        b"BETA\n",
        b"",
        0,
    )
    kept("replace-after-name", "after-name.txt", b"BETA\n")

    (folder / "after-search.txt").write_bytes(b"keep this\n")
    fails += expect(
        folder, "replace-after-search",
        """read a file
  "after-search.txt"
search text
  "keep"
replace text
  "keep"
  ---
  "KEEP"
read a file
  "after-search.txt"
""",
        b"keep this\n",
        b"",
        0,
    )
    kept("replace-after-search", "after-search.txt", b"keep this\n")

    (folder / "after-choose-yes.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-choose-yes",
        """read a file
  "after-choose-yes.txt"
choose
  "yes"
  ---
  replace text
    "alpha"
    ---
    "BETA"
  ---
  nothing
read a file
  "after-choose-yes.txt"
""",
        b"BETA\n",
        b"",
        0,
    )
    kept("replace-after-choose-yes", "after-choose-yes.txt", b"BETA\n")

    (folder / "after-compare.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-compare",
        """read a file
  "after-compare.txt"
choose
  compare
    "alpha"
    "alpha"
    equal
  ---
  replace text
    "alpha"
    ---
    "BETA"
  ---
  nothing
read a file
  "after-compare.txt"
""",
        b"BETA\n",
        b"",
        0,
    )
    kept("replace-after-compare", "after-compare.txt", b"BETA\n")

    (folder / "after-search-test.txt").write_bytes(
        b"Redis is ready\nthe auth handler\nother line\n"
    )
    fails += expect(
        folder, "replace-after-search-test",
        """read a file
  "after-search-test.txt"
choose
  search text
    "Redis"
  ---
  replace text
    "the auth handler"
    ---
    "the wrapped handler"
  ---
  nothing
read a file
  "after-search-test.txt"
""",
        b"Redis is ready\nthe wrapped handler\nother line\n",
        b"",
        0,
    )
    kept(
        "replace-after-search-test",
        "after-search-test.txt",
        b"Redis is ready\nthe wrapped handler\nother line\n",
    )

    (folder / "feature-shape.txt").write_bytes(
        b"Redis is ready\nthe auth handler\n"
    )
    fails += expect(
        folder, "replace-feature-shape",
        """read a file
  "feature-shape.txt"
choose
  search text
    "Redis"
  ---
  replace text
    "the auth handler"
    ---
    "the auth handler, wrapped so it checks a rate limit on that Redis client before it runs"
  ---
  nothing
""",
        b"Redis is ready\nthe auth handler, wrapped so it checks a rate limit on that Redis client before it runs\n",
        b"",
        0,
    )
    kept(
        "replace-feature-shape",
        "feature-shape.txt",
        b"Redis is ready\nthe auth handler, wrapped so it checks a rate limit on that Redis client before it runs\n",
    )

    (folder / "nested-a.txt").write_bytes(b"alpha\n")
    (folder / "nested-b.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-compare-nested-read",
        """read a file
  "nested-a.txt"
choose
  compare
    read a file
      "nested-b.txt"
    "alpha"
    equal
  ---
  replace text
    "alpha"
    ---
    "BETA"
  ---
  nothing
""",
        b"BETA\n",
        b"",
        0,
    )
    kept("replace-after-compare-nested-read", "nested-a.txt", b"BETA\n")
    kept("replace-after-compare-nested-read", "nested-b.txt", b"alpha\n")

    (folder / "failed-a.txt").write_bytes(b"alpha\n")
    (folder / "failed-b.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-failed-test-nested-read",
        """read a file
  "failed-a.txt"
choose
  do several in order and stop at the first failure
    read a file
      "failed-b.txt"
    run a command
      "/bin/false"
  ---
  nothing
  ---
  replace text
    "alpha"
    ---
    "BETA"
""",
        b"BETA\n",
        b"run a command finished with status 1 /bin/false\n",
        0,
    )
    kept("replace-after-failed-test-nested-read", "failed-a.txt", b"BETA\n")
    kept("replace-after-failed-test-nested-read", "failed-b.txt", b"alpha\n")

    (folder / "guard-b.txt").write_bytes(b"alpha\n")
    fails += expect(
        folder, "replace-after-compare-nested-read-no-prior",
        """choose
  compare
    read a file
      "guard-b.txt"
    "alpha"
    equal
  ---
  replace text
    "alpha"
    ---
    "BETA"
  ---
  nothing
""",
        b"",
        b"",
        0,
    )
    kept(
        "replace-after-compare-nested-read-no-prior",
        "guard-b.txt",
        b"alpha\n",
    )
    return fails


def d375(folder):
        fails = 0
        fails += prove_d375(folder)
        return fails


def d379_to_381(folder):
        fails = 0
        fails += prove_d379(folder)
        fails += prove_d380(folder)
        fails += prove_d381(folder)
        return fails
