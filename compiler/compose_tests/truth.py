from .common import NOTES, expect


def choose(folder):
        fails = 0
        # An earlier hand back does not hide the last step's bytes.
        fails += expect(
            folder, "hand-then-read",
            """hand back a result
  "first"
read a file
  "notes.txt"
""",
            b"first\n" + NOTES.encode(),
            b"",
            0,
        )
        # A phrase with no line break still holds. plain.txt is "perform".
        fails += expect(
            folder, "choose-text-no-nl",
            """read a file
  "plain.txt"
choose
  last
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n",
            b"",
            0,
        )
        # D337. A stored name holds when its bytes are not empty.
        fails += expect(
            folder, "choose-name-holds",
            """name a value
  greeting
  "hello"
choose
  greeting
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n",
            b"",
            0,
        )
        # The stored bytes end in a line break. They still hold.
        (folder / "hello-nl.txt").write_bytes(b"hello\n")
        fails += expect(
            folder, "choose-name-nl",
            """read a file
  "hello-nl.txt"
name a value
  greeting
choose
  greeting
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n",
            b"",
            0,
        )
        # Empty bytes do not hold.
        fails += expect(
            folder, "choose-name-empty",
            """name a value
  greeting
  ""
choose
  greeting
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n",
            b"",
            0,
        )
        # A switch value holds when the word is not empty.
        fails += expect(
            folder, "choose-switch-holds",
            """program arguments
  "--who"
  value as who
choose
  who
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n",
            b"",
            0,
            args=("--who", "bob"),
        )
        # Left out, a value switch is empty, so the line does not hold.
        fails += expect(
            folder, "choose-switch-empty",
            """program arguments
  "--who"
  value as who
choose
  who
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n",
            b"",
            0,
        )
        # Letters that did not resolve hold only for yes.
        fails += expect(
            folder, "choose-letters",
            """choose
  "perform"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n",
            b"",
            0,
        )
        fails += expect(
            folder, "choose-letters-yes",
            """choose
  "yes"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"held\n",
            b"",
            0,
        )
        # D379. A resolved line of these bytes does not hold.
        for word, name in (
            ("no", "choose-bytes-no"),
            ("0", "choose-bytes-zero"),
            ("false", "choose-bytes-false"),
            ("   ", "choose-bytes-spaces"),
        ):
            fails += expect(
                folder, name,
                """name a value
  answer
  "%s"
choose
  answer
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""" % word,
                b"missed\n",
                b"",
                0,
            )
        # compare tests the word. The stored line no matches no.
        fails += expect(
            folder, "choose-compare-word",
            """name a value
  answer
  "no"
choose
  compare
    answer
    "no"
    equal
  ---
  hand back a result
    "same"
  ---
  hand back a result
    "different"
""",
            b"same\n",
            b"",
            0,
        )
        fails += expect(
            folder, "choose-compare-other",
            """name a value
  answer
  "no"
choose
  compare
    answer
    "yes"
    equal
  ---
  hand back a result
    "same"
  ---
  hand back a result
    "different"
""",
            b"different\n",
            b"",
            0,
        )
        # D317. A quoted phrase is the letters, not the result.
        fails += expect(
            folder, "choose-quoted-text",
            """read a file
  "plain.txt"
choose
  "the text"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "not held"
""",
            b"not held\n",
            b"",
            0,
        )
        return fails
