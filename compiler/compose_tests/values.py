import os

from .common import expect, expect_timing
from .utility import prove_utility_fixes
from .flow import prove_tagged_flow


def times(folder):
        fails = 0
        fails += expect(
            folder, "time-stays",
            """read a written time
  "2020-01-01"
current time
hand back a result
  last
""",
            b"1577836800\n", b"", 0,
        )
        fails += expect_timing(
            folder,
            "current-time-text",
            """current time
hand back a result
  last
""",
            "digits",
            spec="19.0",
        )
        fails += expect(
            folder, "written-time-phrase",
            """read a written time
  "2020-01-01"
hand back a result
  last
""",
            b"1577836800\n", b"", 0,
        )
        fails += expect(
            folder, "time-add-phrase",
            """read a written time
  "2020-01-31"
change a time
  last
  add
  "1 day"
format a time
  "%Y-%m-%d"
hand back a result
  last
""",
            b"2020-02-01\n", b"", 0,
        )
        fails += expect(
            folder, "repeat-search-line",
            """read a file
  "notes.txt"
repeat
  last
  search text
    "keep"
  hand back a result
    last
""",
            b"keep this line\n", b"", 0,
        )
        return fails


def switches(folder):
        fails = 0
        fails += expect(
            folder, "switch-dance",
            """program arguments
  "-d --dance"
  yes or no as d_dance
compare
  "the value of --dance"
  "yes"
  equal
""",
            b"yes\n", b"", 0,
            args=("-d",),
        )
        # D346. The compare example. 2 is less than 10, so the screen is yes.
        fails += expect(
            folder, "compare-example",
            """compare
  "2"
  "10"
  less than
""",
            b"yes\n",
            b"",
            0,
        )
        # A miss keeps nothing. 10 is not less than 2.
        fails += expect(
            folder, "compare-miss",
            """compare
  "10"
  "2"
  less than
""",
            b"",
            b"",
            0,
        )
        # A later choose reads the text. A miss is empty, so that path runs.
        fails += expect(
            folder, "compare-then-choose",
            """compare
  "a"
  "b"
  equal
choose
  last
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
        # A match keeps yes, so the same choose takes the path that holds.
        fails += expect(
            folder, "compare-then-choose-yes",
            """compare
  "a"
  "a"
  equal
choose
  last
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
        # The text after a miss is empty. The hand back writes nothing.
        fails += expect(
            folder, "compare-miss-text",
            """compare
  "a"
  "b"
  equal
hand back a result
  last
""",
            b"",
            b"",
            0,
        )
        # D340. On, the value is yes. Off, and left out, the value is empty.
        fails += expect(
            folder, "switch-on-word",
            """program arguments
  "-d --dance"
  yes or no as d_dance
hand back a result
  "the value of -d"
""",
            b"yes\n", b"", 0,
            args=("-d", "yes"),
        )
        fails += expect(
            folder, "switch-off",
            """program arguments
  "-d --dance"
  yes or no as d_dance
hand back a result
  "the value of -d"
""",
            b"", b"", 0,
            args=("-d", "no"),
        )
        fails += expect(
            folder, "switch-left",
            """program arguments
  "-d --dance"
  yes or no as d_dance
hand back a result
  "the value of -d"
""",
            b"", b"", 0,
        )
        fails += expect(
            folder, "choose-switch-on",
            """program arguments
  "-d"
  yes or no as d
choose
  d
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n", b"", 0,
            args=("-d",),
        )
        fails += expect(
            folder, "choose-switch-off",
            """program arguments
  "-d"
  yes or no as d
choose
  d
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n", b"", 0,
            args=("-d", "no"),
        )
        fails += expect(
            folder, "choose-switch-left",
            """program arguments
  "-d"
  yes or no as d
choose
  d
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n", b"", 0,
        )
        fails += expect(
            folder, "switch-name",
            """program arguments
  "--name"
  value as name
hand back a result
  name
""",
            b"ada\n", b"", 0,
            args=("--name", "ada"),
        )
        fails += expect(
            folder, "text-line-break",
            """read a file
  "plain.txt"
hand back a result
  last
  "is the name"
""",
            b"perform\nis the name\n", b"", 0,
        )
        return fails


def written(folder):
        fails = 0
        fails += expect(
            folder, "written-time-name",
            """name a value
  day
  "2020-01-01"
read a written time
  day
""",
            b"1577836800\n",
            b"",
            0,
        )
        return fails


def utc(folder):
        fails = 0
        saved_tz = os.environ.get("TZ")
        os.environ["TZ"] = "UTC"
        try:
            fails += prove_utility_fixes(folder)
            fails += prove_tagged_flow(folder)
            fails += expect(
                folder, "written-time-repeat-file",
                """repeat
  "2020-01-01"
  "2020-12-31"
  read a written time
    last
  format a time
    "%j"
""",
                b"001\n366\n",
                b"",
                0,
            )
            fails += expect(
                folder, "written-time-repeat-hand",
                """repeat
  "2020-01-01"
  "1970-01-01"
  read a written time
    last
  hand back a result
    last
""",
                b"1577836800\n0\n",
                b"",
                0,
            )
            fails += expect(
                folder, "written-time-switch",
                """program arguments
  "--from"
  value as from
change a time
  read a written time
    from
  add
  "1 day"
format a time
  "%Y-%m-%d"
""",
                b"2020-02-29\n",
                b"",
                0,
                args=("--from", "2020-02-28"),
            )
            fails += expect(
                folder, "written-time-repeat-line",
                """split and join lines
  "2020-02-01"
  "1970-01-02"
repeat
  last
  read a written time
    last
  format a time
    "%d/%m/%Y"
""",
                b"01/02/2020\n02/01/1970\n",
                b"",
                0,
            )
            fails += expect(
                folder, "written-time-at-once",
                """do several at once
  "1"
  repeat
    "2020-01-01"
    "1970-01-01"
    read a written time
      last
""",
                b"1577836800\n0\n",
                b"",
                0,
            )
            fails += expect(
                folder, "format-many-lines",
                """name a value
  fmt
  "%Y"
name a value
  fmt
  "%m"
read a written time
  "2020-01-31"
format a time
  fmt
""",
                b"fmt\n",
                b"",
                0,
            )
        finally:
            if saved_tz is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = saved_tz
        return fails
