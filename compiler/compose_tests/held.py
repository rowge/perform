import os
import subprocess

from .common import compile_one, expect, write_listing


def prove_order_keeps_nothing(folder):
    """A stopped block keeps nothing when the failed step wrote nothing.

    The echo runs, then write JSON cannot write the file. The hand back
    after the block reads the text. That text is empty. A command that
    prints and then finishes with a status other than 0 keeps that print.
    """
    fails = 0
    fails += expect(
        folder, "order-stop-empty",
        """do several in order and stop at the first failure
  run a command
    "/bin/echo"
    "{\\"a\\":1}"
  write JSON
    "nodir/stopped.json"
hand back a result
  last
""",
        b"",
        b"write JSON could not write nodir/stopped.json\n",
        1,
    )
    fails += expect(
        folder, "order-stop-keeps-output",
        """do several in order and stop at the first failure
  run a command
    "/bin/echo"
    "before"
  run a command
    "/bin/sh"
    "-c"
    "echo kept; exit 1"
hand back a result
  last
""",
        b"kept\n",
        b"run a command finished with status 1 /bin/sh\n",
        1,
    )
    return fails


def indent_lines(text, spaces):
    pad = " " * spaces
    return "\n".join(
        pad + line if line else line
        for line in text.strip("\n").split("\n")
    )


def held_listing(kind, body, before=""):
    """A failing step, then a later hand back.

    A block or a retry still runs that hand back. A choose does not.
    before is a root step that runs first, such as a stored name the
    failing step reads. The wrapper itself holds one step.
    """
    step = indent_lines(body, 2)
    setup = before.strip("\n")
    setup_nl = setup + "\n" if setup else ""
    if kind == "block":
        return f"""{setup_nl}do several in order and stop at the first failure
{step}
  hand back a result
    "inside"
hand back a result
  "after"
"""
    if kind == "retry":
        return f"""{setup_nl}retry a step
{step}
hand back a result
  "after"
"""
    return f"""{setup_nl}choose
  "yes"
  ---
{step}
  hand back a result
    "inside"
  ---
  hand back a result
    "missed"
hand back a result
  "after"
"""


def expect_held_failure(folder, name, body, stderr, before="", needs=None):
    """A block or a retry contains the failure. A choose does not.

    A retry with no count runs twice. Only the last failed try writes
    the reason. A later hand back still writes. D383: the contained
    failure stays unhandled, so the process exits 1. A choose writes
    the reason once, skips the later hand back, and exits 1.
    """
    fails = 0
    for kind in ("block", "retry", "choose"):
        if kind == "choose":
            out = b""
            err = stderr
            code = 1
        else:
            out = b"after\n"
            err = stderr
            code = 1
        fails += expect(
            folder,
            f"{name}-{kind}",
            held_listing(kind, body, before),
            out,
            err,
            code,
            needs=needs,
        )
    return fails


def prove_page_contained(folder):
    """A web page that cannot be read stays inside a block or a retry.

    A choose does not contain it. The lynx stand-in exits at once, so
    the check does not open a socket.
    """
    bindir = folder / "lynx-bin-page"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text("#!/bin/sh\nexit 1\n")
    script.chmod(0o755)
    reason = b"read the text of a web page could not read http://127.0.0.1:9/\n"
    body = 'read the text of a web page\n  "http://127.0.0.1:9/"\n  "1"'
    fails = 0
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    for kind in ("block", "retry", "choose"):
        name = f"page-held-{kind}"
        path = write_listing(folder, name, held_listing(kind, body))
        built = compile_one(folder, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            fails += 1
            continue
        try:
            ran = subprocess.run(
                [str(folder / name)],
                cwd=folder,
                capture_output=True,
                timeout=10,
                env=env,
            )
        except subprocess.TimeoutExpired:
            print("FAIL", name, "timed out")
            fails += 1
            continue
        if kind == "choose":
            want_out = b""
            want_err = reason
            want_code = 1
        else:
            want_out = b"after\n"
            want_err = reason
            want_code = 1
        ok = (
            ran.returncode == want_code
            and ran.stdout == want_out
            and ran.stderr == want_err
        )
        if ok:
            print("ok ", name)
        else:
            print("FAIL", name, ran.returncode, ran.stdout, ran.stderr)
            fails += 1
    return fails


def choose_reject_runs(folder):
    """A rejected step stops the same way with or without choose yes.

    The later hand back does not run. Inside a repeat, the later pass
    does not run. D347.
    """
    fails = 0
    pairs = (
        (
            "read-reject",
            """read a file
  "missing-choose.txt"
hand back a result
  "after"
""",
            """choose
  "yes"
  ---
  read a file
    "missing-choose.txt"
  hand back a result
    "after"
  ---
  hand back a result
    "missed"
hand back a result
  "later"
""",
            b"read a file could not read missing-choose.txt\n",
        ),
        (
            "write-reject",
            """write a file
  "no-such-dir/choose-out"
  "text"
hand back a result
  "after"
""",
            """choose
  "yes"
  ---
  write a file
    "no-such-dir/choose-out"
    "text"
  hand back a result
    "after"
  ---
  hand back a result
    "missed"
hand back a result
  "later"
""",
            b"write a file could not write the file no-such-dir/choose-out\n",
        ),
        (
            "pdf-reject",
            """read the text of a PDF
  "missing-choose.pdf"
hand back a result
  "after"
""",
            """choose
  "yes"
  ---
  read the text of a PDF
    "missing-choose.pdf"
  hand back a result
    "after"
  ---
  hand back a result
    "missed"
hand back a result
  "later"
""",
            b"read the text of a PDF could not read missing-choose.pdf\n",
        ),
    )
    for name, bare, wrapped, err in pairs:
        # A missing PDF and a missing pdftotext write the same line.
        # Name the tool so that line is a skip, not a pass.
        needs = "pdftotext" if name == "pdf-reject" else None
        fails += expect(folder, f"{name}-bare", bare, b"", err, 1, needs=needs)
        fails += expect(folder, f"{name}-choose", wrapped, b"", err, 1, needs=needs)
    repeat_bare = """repeat
  "one"
  "two"
  read a file
    "missing-repeat.txt"
  hand back a result
    "after"
"""
    repeat_choose = """repeat
  "one"
  "two"
  choose
    "yes"
    ---
    read a file
      "missing-repeat.txt"
    hand back a result
      "inside"
    ---
    hand back a result
      "missed"
  hand back a result
    "after"
"""
    repeat_err = b"read a file could not read missing-repeat.txt\n"
    fails += expect(folder, "repeat-reject-bare", repeat_bare, b"", repeat_err, 1)
    fails += expect(
        folder, "repeat-reject-choose", repeat_choose, b"", repeat_err, 1
    )
    return fails


def contained_argument_runs(folder):
    """A block or a retry contains these two rejections. D348.

    The privilege command is a path that is not a program, so pkexec
    is not started. Only the last failed try writes the reason.
    """
    fails = 0
    arg_err = b"program arguments does not list nope\n"
    arg_step = """program arguments
  "-d --dance"
  yes or no as dance"""
    raise_err = (
        b"raise privileges could not start /nonexistent/raise-cmd\n"
    )
    raise_step = """raise privileges
  "/nonexistent/raise-cmd"
""".rstrip("\n")
    bare_arg = arg_step + """
hand back a result
  "after"
"""
    block_arg = """do several in order and stop at the first failure
  """ + arg_step.replace("\n", "\n  ") + """
  hand back a result
    "inside"
hand back a result
  "after"
"""
    retry_arg = """retry a step
  """ + arg_step.replace("\n", "\n  ") + """
hand back a result
  "after"
"""
    bare_raise = raise_step + """
hand back a result
  "after"
"""
    block_raise = """do several in order and stop at the first failure
  """ + raise_step.replace("\n", "\n  ") + """
  hand back a result
    "inside"
hand back a result
  "after"
"""
    retry_raise = """retry a step
  """ + raise_step.replace("\n", "\n  ") + """
hand back a result
  "after"
"""
    fails += expect(
        folder, "args-reject-bare", bare_arg, b"", arg_err, 1, args=("nope",)
    )
    fails += expect(
        folder, "args-reject-block", block_arg, b"after\n", arg_err, 1,
        args=("nope",),
    )
    fails += expect(
        folder, "args-reject-retry", retry_arg, b"after\n", arg_err,
        1, args=("nope",),
    )
    fails += expect(
        folder, "raise-reject-bare", bare_raise, b"", raise_err, 1
    )
    fails += expect(
        folder, "raise-reject-block", block_raise, b"after\n", raise_err, 1
    )
    fails += expect(
        folder, "raise-reject-retry", retry_raise, b"after\n",
        raise_err, 1,
    )
    return fails


def order(folder):
        fails = 0
        fails += prove_order_keeps_nothing(folder)
        return fails


def rejections(folder):
        fails = 0
        # A block or a retry contains the failure. The hand back after
        # that step still runs. A choose does not contain it. The later
        # hand back does not run, and the process exits 1. D347.
        fails += expect_held_failure(
            folder, "pdf-held",
            'read the text of a PDF\n  "missing.pdf"',
            b"read the text of a PDF could not read missing.pdf\n",
            needs="pdftotext",
        )
        fails += expect_held_failure(
            folder, "image-held",
            'resize an image\n  "missing.ppm"\n  "held.ppm"\n  "8"\n  "8"',
            b"resize an image could not read missing.ppm\n",
            needs="magick",
        )
        fails += expect_held_failure(
            folder, "config-held",
            'read a config file\n  "missing.yaml"\n  "color"',
            b"read a config file could not read missing.yaml\n",
        )
        # The checker accepts the name. The stored pattern is not a
        # valid expression, so the match fails while the program runs.
        fails += expect_held_failure(
            folder, "match-held",
            'match a pattern\n  search\n  bad\n  "abc"',
            b"match a pattern could not use the pattern (\n",
            before='name a value\n  bad\n  "("',
        )
        fails += expect_held_failure(
            folder, "json-held",
            'write JSON\n  "nodir/held.json"',
            b"write JSON could not write nodir/held.json\n",
            before='read JSON\n  "row.json"',
        )
        # D368. A start on a choose path that does not run still lets the
        # listing compile. The stop then fails while the program runs.
        # A block or a retry contains that failure. A choose does not.
        stop_unused = """choose
  "no"
  ---
  start a command and leave it running
    "/bin/sleep"
    "30"
  ---
  nothing
"""
        stop_reason = b"stop a running command could not stop the running command\n"
        fails += expect(
            folder, "stop-held-block",
            stop_unused + """do several in order and stop at the first failure
  stop a running command
  hand back a result
    "inside"
hand back a result
  "after"
""",
            b"after\n",
            stop_reason,
            1,
        )
        fails += expect(
            folder, "stop-held-retry",
            stop_unused + """retry a step
  stop a running command
hand back a result
  "after"
""",
            b"after\n",
            stop_reason,
            1,
        )
        fails += expect(
            folder, "stop-held-choose",
            stop_unused + """choose
  "yes"
  ---
  stop a running command
  hand back a result
    "inside"
  ---
  hand back a result
    "missed"
hand back a result
  "after"
""",
            b"",
            stop_reason,
            1,
        )
        fails += expect_held_failure(
            folder, "zip-held",
            'zip and unzip\n  zip\n  "missing-pack"\n  "missing-pack.tgz"',
            b"zip and unzip could not pack the folder\n",
            needs="tar",
        )
        fails += prove_page_contained(folder)
        fails += choose_reject_runs(folder)
        fails += contained_argument_runs(folder)
        return fails
