from .common import NOTES, expect


def choose(folder):
        fails = 0
        fails += expect(
            folder, "choose-flow",
            """read a file
  "notes.txt"
choose
  compare
    last
    ""
    not equal
  ---
  hand back a result
    last
  ---
  fail with a short message
    "the file is empty"
""",
            NOTES.encode(), b"", 0,
        )
        fails += expect(
            folder, "choose-search",
            """read a file
  "notes.txt"
choose
  search text
    "keep"
  ---
  hand back a result
    last
  ---
  hand back a result
    "no keep line"
""",
            b"keep this line\n", b"", 0,
        )
        fails += expect(
            folder, "choose-nothing-flow",
            """read a file
  "notes.txt"
choose
  compare
    last
    ""
    not equal
  ---
  nothing
  ---
  hand back a result
    "missed"
hand back a result
  last
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "sorted-name",
            """read a file
  "notes.txt"
sort lines
  a to z
hand back a result
  last
""",
            b"alpha\nbeta\ngamma\nkeep this line\n", b"", 0,
        )
        fails += expect(
            folder, "kept-name",
            """read a file
  "notes.txt"
keep lines
  first
  "2"
hand back a result
  last
""",
            b"alpha\nbeta\n", b"", 0,
        )
        fails += expect(
            folder, "third-part",
            """read a file
  "date.txt"
match a pattern
  search
  "([0-9]+)-([0-9]+)-([0-9]+)"
  last
hand back a result
  "the third part"
""",
            b"02\n", b"", 0,
        )
        # The match example. The pattern keeps go. The whole line is go now.
        fails += expect(
            folder, "match-example",
            """match a pattern
  search
  "([a-z]+)"
  "go now"
""",
            b"go\n",
            b"",
            0,
        )

        return fails


def output(folder):
        fails = 0
        fails += expect(
            folder, "choose-name-quiet",
            """read a file
  "notes.txt"
choose
  compare
    last
    ""
    not equal
  ---
  name a value
    saved
  ---
  fail with a short message
    "no"
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "choose-name-hand",
            """read a file
  "notes.txt"
choose
  compare
    last
    ""
    not equal
  ---
  name a value
    saved
  ---
  fail with a short message
    "no"
hand back a result
  saved
""",
            NOTES.encode(), b"", 0,
        )
        fails += expect(
            folder, "choose-search-name",
            """read a file
  "notes.txt"
choose
  search text
    "keep"
  ---
  name a value
    saved
  ---
  name a value
    other
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "order-name-quiet",
            """read a file
  "notes.txt"
do several in order and stop at the first failure
  search text
    "keep"
  name a value
    saved
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "order-name-hand",
            """do several in order and stop at the first failure
  read a file
    "notes.txt"
  name a value
    saved
hand back a result
  saved
""",
            NOTES.encode(), b"", 0,
        )
        fails += expect(
            folder, "order-name-search",
            """do several in order and stop at the first failure
  read a file
    "notes.txt"
  name a value
    saved
  search text
    "keep"
""",
            b"keep this line\n", b"", 0,
        )
        fails += expect(
            folder, "retry-order-name",
            """read a file
  "notes.txt"
retry a step
  "2"
  do several in order and stop at the first failure
    search text
      "keep"
    name a value
      saved
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "repeat-choose-hand",
            """read a file
  "notes.txt"
choose
  compare
    last
    ""
    not equal
  ---
  repeat
    "a"
    "b"
    read a file
      "notes.txt"
    hand back a result
      last
  ---
  fail with a short message
    "no"
""",
            b"a\nb\n", b"", 0,
        )
        fails += expect(
            folder, "order-repeat-hand",
            """do several in order and stop at the first failure
  read a file
    "notes.txt"
  repeat
    "a"
    "b"
    read a file
      "notes.txt"
    hand back a result
      last
""",
            b"a\nb\n", b"", 0,
        )
        fails += expect(
            folder, "retry-repeat-hand",
            """retry a step
  "2"
  repeat
    "a"
    "b"
    read a file
      "notes.txt"
    hand back a result
      last
""",
            b"a\nb\n", b"", 0,
        )
        return fails


def phrase(folder):
        fails = 0
        fails += expect(
            folder, "phrase-stored-name",
            """name a value
  last
  "mine"
hand back a result
  last
""",
            b"mine\n",
            b"",
            0,
        )
        return fails


def stored(folder):
        fails = 0
        fails += expect(
            folder, "repeat-stored-name",
            """name a value
  fruits
  "apple"
name a value
  fruits
  "pear"
repeat
  fruits
  hand back a result
    last
""",
            b"apple\npear\n",
            b"",
            0,
        )
        fails += expect(
            folder, "wait-stored-zero",
            """name a value
  d
  "0"
do several in order and stop at the first failure
  wait
    d
  hand back a result
    "skipped"
choose
  block failed
  ---
  hand back a result
    block failed
  ---
  hand back a result
    "finished"
""",
            b"1\n",
            b"wait could not pause for 0\n",
            0,
        )
        fails += expect(
            folder, "choose-bad-date",
            """choose
  read a written time
    "2021-02-29"
  ---
  hand back a result
    "good date"
  ---
  hand back a result
    "bad date"
""",
            b"bad date\n",
            b"read a written time could not read 2021-02-29\n",
            0,
        )
        fails += expect(
            folder, "secret-never-stored",
            """choose
  "no"
  ---
  name a value
    right
    "x"
  ---
  nothing
name a value
  left
  "x"
compare a secret
  left
  right
""",
            b"",
            b"compare a secret could not use the stored name right\n",
            1,
        )
        return fails
