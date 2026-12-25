from .common import expect


def counts(folder):
        fails = 0
        # The stop example. The first pass hands back its member, then stops,
        # so the second member does not run. The later hand back still runs.
        fails += expect(
            folder, "stop-example",
            """repeat
  "a"
  "b"
  hand back a result
    last
  stop
hand back a result
  "after"
""",
            b"a\nafter\n",
            b"",
            0,
        )
        # The drop-repeated example. The second a is not next to the first.
        fails += expect(
            folder, "drop-example",
            """split and join lines
  "a"
  "b"
  "a"
drop repeated lines
""",
            b"a\nb\n",
            b"",
            0,
        )
        # The same letters as the example, kept beside it. A neighbor-only drop would keep the second a.
        fails += expect(
            folder, "drop-repeated",
            """split and join lines
  "a"
  "b"
  "a"
drop repeated lines
""",
            b"a\nb\n",
            b"",
            0,
        )
        # The count-each-group example. b was seen first.
        fails += expect(
            folder, "count-example",
            """split and join lines
  "b"
  "a"
  "b"
count each group
""",
            b"2 b\n1 a\n",
            b"",
            0,
        )
        # The same letters as the example, kept beside it. Alphabetical order would put a first.
        fails += expect(
            folder, "count-groups",
            """split and join lines
  "b"
  "a"
  "b"
count each group
""",
            b"2 b\n1 a\n",
            b"",
            0,
        )
        return fails


def sort_field(folder):
        fails = 0
        fails += expect(
            folder, "sort-mixed",
            """split and join lines
  "b"
  "10"
  "a"
  "9"
sort lines
  a to z
""",
            b"10\n9\na\nb\n",
            b"",
            0,
        )
        fails += expect(
            folder, "sort-numbers",
            """split and join lines
  "10"
  "9"
  "2"
sort lines
  a to z
""",
            b"2\n9\n10\n",
            b"",
            0,
        )
        fails += expect(
            folder, "field-comma",
            """split and join lines
  "x,y,z"
  "q"
take a field
  ","
  "2"
""",
            b"y\n\n",
            b"",
            0,
        )
        return fails
