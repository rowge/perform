import resource
import signal
import subprocess

from .common import compile_one, expect, run_one, write_listing


def expect_fsize(folder, name, listing, stdout, stderr, code, limit=6, kind="fsize"):
    """Run with a file-size or address-space limit."""
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None:
        print("FAIL compile timeout", name)
        return 1
    if built.returncode != 0:
        print("FAIL compile", name)
        err = built.stderr.decode()[-400:]
        if err:
            print(err)
        return 1

    def prep():
        if kind == "as":
            resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
        else:
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
            resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))

    try:
        ran = subprocess.run(
            [str(folder / name)],
            cwd=folder,
            capture_output=True,
            timeout=15,
            preexec_fn=prep,
        )
    except subprocess.TimeoutExpired:
        print("FAIL run timeout", name)
        return 1
    ok = ran.returncode == code and ran.stdout == stdout and ran.stderr == stderr
    print(("ok " if ok else "FAIL "), name, ran.returncode, ran.stdout, ran.stderr)
    if not ok:
        print("  expected", code, stdout, stderr)
        return 1
    return 0


def expect_elapsed(folder, name, listing, stderr, code):
    """Until Q3, how-long keeps a whole number of seconds from 0 to 29."""
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        return 1
    ran = run_one(folder / name)
    if ran is None:
        print("FAIL run timeout", name)
        return 1
    digits = ran.stdout[:-1] if ran.stdout.endswith(b"\n") else b""
    ok = (
        ran.returncode == code
        and ran.stderr == stderr
        and digits.isdigit()
        and 0 <= int(digits) < 30
    )
    print(("ok " if ok else "FAIL "), name, ran.returncode, ran.stdout, ran.stderr)
    if not ok:
        print("  expected elapsed", code, stderr)
        return 1
    return 0


def retry_at_once_fail_listing(members, message):
    group = "\n".join(f'      "{member}"' for member in members)
    return f"""retry a step
  do several at once
    "{len(members)}"
    repeat
{group}
      fail with a short message
        "{message}"
"""


def expect_retry_at_once_large_note(folder):
    """A quiet retry around at-once must drain member notes past pipe capacity."""
    fails = 0
    message = "X" * 70000
    one = (message + "\n").encode()
    fails += expect(
        folder,
        "retry-at-once-large-note",
        retry_at_once_fail_listing(("a",), message),
        b"",
        one,
        0,
        timeout=5,
    )
    fails += expect(
        folder,
        "retry-at-once-large-note-two",
        retry_at_once_fail_listing(("a", "b"), message),
        b"",
        one + one,
        0,
        timeout=5,
    )
    return fails
