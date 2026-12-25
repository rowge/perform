import os

from .common import expect


def commands(folder):
        fails = 0
        # The environment example. MARK=blue sets the name for this command.
        os.environ.pop("MARK", None)
        fails += expect(
            folder, "env-mark",
            """run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK="blue"
""",
            b"blue\n",
            b"",
            0,
        )
        # D342. A missing name fails before the command runs.
        os.environ.pop("MARK", None)
        fails += expect(
            folder, "env-missing",
            """run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK
""",
            b"",
            b"environment variable MARK is not set\n",
            1,
        )
        # A NAME=value line sets the name when it was not set.
        fails += expect(
            folder, "env-set",
            """run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK="blue"
""",
            b"blue\n",
            b"",
            0,
        )
        # The same line overrides a value that was already set.
        os.environ["MARK"] = "old"
        try:
            fails += expect(
                folder, "env-override",
                """run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK="blue"
""",
                b"blue\n",
                b"",
                0,
            )
            if os.environ.get("MARK") != "old":
                print("FAIL env-override changed the parent environment")
                fails += 1
            else:
                print("ok  env-override parent")
        finally:
            os.environ.pop("MARK", None)
        # The value after = may be a stored name.
        fails += expect(
            folder, "env-resolved",
            """name a value
  color
  "blue"
run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK=color
""",
            b"blue\n",
            b"",
            0,
        )
        # Inside a block, the missing name stops the block. The later step runs.
        fails += expect(
            folder, "env-missing-block",
            """do several in order and stop at the first failure
  run a command
    "/bin/printenv"
    "MARK"
    environment
      MARK
  hand back a result
    "ran"
hand back a result
  "after"
""",
            b"after\n",
            b"environment variable MARK is not set\n",
            1,
        )
        # A stored name that resolves to an empty name fails before the
        # command. A literal =blue line is rejected when the listing is read.
        fails += expect(
            folder, "env-empty",
            """name a value
  pair
  "=blue"
run a command
  "/bin/sh"
  "-c"
  "echo ran > env-empty-mark"
  environment
    pair
""",
            b"",
            b"environment variable name is empty\n",
            1,
        )
        if (folder / "env-empty-mark").exists():
            print("FAIL env-empty command ran")
            fails += 1
        else:
            print("ok  env-empty mark")
        # A quoted value is those letters. The quote marks are not part of it.
        os.environ.pop("MARK", None)
        fails += expect(
            folder, "env-quoted",
            """run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK="blue"
""",
            b"blue\n",
            b"",
            0,
        )
        # A quoted value that matches a stored name stays those letters.
        fails += expect(
            folder, "env-quoted-name",
            """name a value
  color
  "navy"
run a command
  "/bin/printenv"
  "MARK"
  environment
    MARK="color"
""",
            b"color\n",
            b"",
            0,
        )
        # A missing name leaves no earlier status. The choose sees a miss.
        os.environ.pop("NOPE_UNSET_X", None)
        fails += expect(
            folder, "env-stale-status",
            """run a command
  "/bin/echo"
  "hi"
do several in order and stop at the first failure
  run a command
    "/bin/printenv"
    "NOPE_UNSET_X"
    environment
      NOPE_UNSET_X
choose
  command status
  ---
  hand back a result
    "status held"
  ---
  hand back a result
    "status missed"
""",
            b"status missed\n",
            b"environment variable NOPE_UNSET_X is not set\n",
            1,
        )
        # The same miss is what a command that cannot start already does.
        fails += expect(
            folder, "env-stale-status-nostart",
            """run a command
  "/bin/echo"
  "hi"
do several in order and stop at the first failure
  run a command
    "/nonexistent/cmd"
choose
  command status
  ---
  hand back a result
    "status held"
  ---
  hand back a result
    "status missed"
""",
            b"status missed\n",
            b"run a command could not start /nonexistent/cmd\n",
            1,
        )
        # A missing name leaves no earlier output. The phrase stays letters.
        fails += expect(
            folder, "env-stale-output",
            """run a command
  "/bin/echo"
  "hi"
do several in order and stop at the first failure
  run a command
    "/bin/printenv"
    "NOPE_UNSET_X"
    environment
      NOPE_UNSET_X
hand back a result
  "the last lines of the command"
""",
            b"the last lines of the command\n",
            b"environment variable NOPE_UNSET_X is not set\n",
            1,
        )
        fails += expect(
            folder, "env-stale-output-nostart",
            """run a command
  "/bin/echo"
  "hi"
do several in order and stop at the first failure
  run a command
    "/nonexistent/cmd"
hand back a result
  "the last lines of the command"
""",
            b"the last lines of the command\n",
            b"run a command could not start /nonexistent/cmd\n",
            1,
        )
        # A start that does not start also leaves no earlier status.
        fails += expect(
            folder, "start-stale-status",
            """run a command
  "/bin/echo"
  "hi"
do several in order and stop at the first failure
  start a command and leave it running
    "/bin/printenv"
    "MARK"
    environment
      NOPE_UNSET_X
choose
  command status
  ---
  hand back a result
    "status held"
  ---
  hand back a result
    "status missed"
""",
            b"status missed\n",
            b"environment variable NOPE_UNSET_X is not set\n",
            1,
        )
        # A start that does start leaves the earlier command status in place.
        fails += expect(
            folder, "start-keeps-status",
            """run a command
  "/bin/echo"
  "hi"
start a command and leave it running
  "/bin/true"
stop a running command
choose
  command status
  ---
  hand back a result
    "status held"
  ---
  hand back a result
    "status missed"
""",
            b"status held\n",
            b"",
            0,
        )
        # NAME=value is for that command. The next command does not see it.
        os.environ.pop("MARK", None)
        fails += expect(
            folder, "env-child-only",
            """run a command
  "/bin/sh"
  "-c"
  "printf '%s\\\\n' \\"$MARK\\" > env-child.txt"
  environment
    MARK="blue"
run a command
  "/bin/sh"
  "-c"
  "printf '%s\\\\n' \\"${MARK-unset}\\" > env-parent.txt"
""",
            b"",
            b"",
            0,
        )
        child_mark = folder / "env-child.txt"
        parent_mark = folder / "env-parent.txt"
        if (
            not child_mark.is_file()
            or child_mark.read_bytes() != b"blue\n"
            or not parent_mark.is_file()
            or parent_mark.read_bytes() != b"unset\n"
        ):
            print(
                "FAIL env-child-only",
                child_mark.read_bytes() if child_mark.is_file() else None,
                parent_mark.read_bytes() if parent_mark.is_file() else None,
            )
            fails += 1
        else:
            print("ok  env-child-only files")
        # The same rules apply under start a command. A missing name
        # does not start it. A value is visible to that command.
        os.environ.pop("MARK", None)
        fails += expect(
            folder, "start-env-missing",
            """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo ran > env-start-miss"
  environment
    MARK
""",
            b"",
            b"environment variable MARK is not set\n",
            1,
        )
        if (folder / "env-start-miss").exists():
            print("FAIL start-env-missing command ran")
            fails += 1
        else:
            print("ok  start-env-missing mark")
        fails += expect(
            folder, "start-env-set",
            """start a command and leave it running
  "/bin/sh"
  "-c"
  "printf '%s\\\\n' \\"$MARK\\" > env-start.txt"
  environment
    MARK="blue"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s env-start.txt ] && [ \\"$i\\" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
stop a running command
read a file
  "env-start.txt"
""",
            b"blue\n",
            b"",
            0,
        )
        return fails
