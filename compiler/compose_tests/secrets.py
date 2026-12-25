from .common import expect


def comparison(folder):
        fails = 0
        # The compare-a-secret example. A match keeps yes. A miss keeps nothing.
        fails += expect(
            folder, "secret-match",
            """name a value
  left
  "same"
name a value
  right
  "same"
compare a secret
  left
  right
""",
            b"yes\n",
            b"",
            0,
        )
        # A later step reads the match through the text.
        fails += expect(
            folder, "secret-text",
            """name a value
  left
  "same"
name a value
  right
  "same"
compare a secret
  left
  right
hand back a result
  last
""",
            b"yes\n",
            b"",
            0,
        )
        # The same letters as the example, kept beside it.
        fails += expect(
            folder, "secret-yes",
            """name a value
  left
  "same"
name a value
  right
  "same"
compare a secret
  left
  right
""",
            b"yes\n",
            b"",
            0,
        )
        fails += expect(
            folder, "secret-miss",
            """name a value
  left
  "same"
name a value
  right
  "other"
compare a secret
  left
  right
""",
            b"",
            b"",
            0,
        )
        fails += expect(
            folder, "secret-empty",
            """name a value
  left
  ""
name a value
  right
  ""
compare a secret
  left
  right
""",
            b"",
            b"",
            0,
        )
        fails += expect(
            folder, "choose-secret-yes",
            """name a value
  left
  "same"
name a value
  right
  "same"
choose
  compare a secret
    left
    right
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
            folder, "choose-secret-miss",
            """name a value
  left
  "same"
name a value
  right
  "other"
choose
  compare a secret
    left
    right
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
