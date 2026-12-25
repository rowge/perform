from .common import expect


def ids(folder):
        fails = 0
        # The new user id example. jane.doe is already taken, so the
        # step keeps jane.doe2. A later hand back is that username.
        # A first name of only an apostrophe cannot be folded.
        fails += expect(
            folder, "user-id",
            """name a value
  taken
  "jane.doe"
new user id
  "Jane"
  "Doe"
  taken
""",
            b"jane.doe2\n",
            b"",
            0,
        )
        fails += expect(
            folder, "user-id-kept",
            """name a value
  taken
  "jane.doe"
new user id
  "Jane"
  "Doe"
  taken
hand back a result
  last
""",
            b"jane.doe2\n",
            b"",
            0,
        )
        fails += expect(
            folder, "user-id-fail",
            """name a value
  taken
  "jane.doe"
new user id
  "'"
  "Doe"
  taken
""",
            b"",
            b"new user id could not make a username\n",
            1,
        )
        return fails


def taken(folder):
        fails = 0
        fails += expect(
            folder, "user-id-taken-two",
            """name a value
  taken
  "jane.doe"
name a value
  taken
  "jane.doe2"
new user id
  "Jane"
  "Doe"
  taken
""",
            b"jane.doe3\n",
            b"",
            0,
        )
        fails += expect(
            folder, "user-id-taken-419",
            """run a command
  "/bin/sh"
  "-c"
  "echo jane.doe; i=2; while [ $i -le 419 ]; do echo jane.doe$i; i=$((i+1)); done"
name a value
  taken
new user id
  "Jane"
  "Doe"
  taken
""",
            b"jane.doe420\n",
            b"",
            0,
        )
        fails += expect(
            folder, "user-id-taken-420",
            """run a command
  "/bin/sh"
  "-c"
  "echo jane.doe; i=2; while [ $i -le 420 ]; do echo jane.doe$i; i=$((i+1)); done"
name a value
  taken
new user id
  "Jane"
  "Doe"
  taken
""",
            b"",
            b"new user id could not make a username\n",
            1,
        )
        fails += expect(
            folder, "user-id-taken-again",
            """name a value
  taken
  "jane.doe"
new user id
  "Jane"
  "Doe"
  taken
name a value
  got
name a value
  taken
  got
new user id
  "Jane"
  "Doe"
  taken
""",
            b"jane.doe3\n",
            b"",
            0,
        )
        return fails
