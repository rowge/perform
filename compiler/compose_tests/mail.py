import os
import subprocess
from pathlib import Path

from .common import compile_one, expect, write_listing


def mail_exec_lines(trace_text):
    return [line for line in trace_text.splitlines() if "execve(" in line]


def prove_mail_trace(binary, secret):
    """D335. The password stays off curl's command line, and the config dir is removed."""
    trace = binary.parent / (binary.name + ".strace")
    before = {path.name for path in Path("/tmp").glob("perform-mail-*")}
    try:
        traced = subprocess.run(
            [
                "strace", "-f", "-s", "400",
                "-e", "trace=execve,unlink,unlinkat,rmdir",
                "-o", str(trace),
                str(binary),
            ],
            cwd=binary.parent,
            capture_output=True,
            timeout=20,
        )
    except FileNotFoundError:
        print("FAIL", binary.name, "strace is missing")
        return 1
    except subprocess.TimeoutExpired:
        print("FAIL", binary.name, "strace timeout")
        return 1
    after = {path.name for path in Path("/tmp").glob("perform-mail-*")}
    text = trace.read_text(encoding="utf-8", errors="replace") if trace.is_file() else ""
    execs = "\n".join(mail_exec_lines(text))
    failed = 0
    if traced.returncode == 0:
        print("FAIL", binary.name, "trace run exited 0")
        failed += 1
    if "--ssl-reqd" not in execs or '"-K"' not in execs:
        print("FAIL", binary.name, "curl args missing ssl or config")
        failed += 1
    if secret in execs or "--insecure" in execs or '"-k"' in execs:
        print("FAIL", binary.name, "password or insecure flag on the command line")
        failed += 1
    if "perform-mail-" not in text:
        print("FAIL", binary.name, "mail directory was not created")
        failed += 1
    if after - before:
        print("FAIL", binary.name, "mail directory left behind", sorted(after - before))
        failed += 1
    if failed == 0:
        print("ok ", binary.name, "trace")
    return failed


def prove_mail_no_curl(binary):
    """D335. A bad password is rejected before curl starts."""
    trace = binary.parent / (binary.name + ".strace")
    try:
        subprocess.run(
            [
                "strace", "-f", "-s", "200",
                "-e", "trace=execve",
                "-o", str(trace),
                str(binary),
            ],
            cwd=binary.parent,
            capture_output=True,
            timeout=20,
        )
    except FileNotFoundError:
        print("FAIL", binary.name, "strace is missing")
        return 1
    except subprocess.TimeoutExpired:
        print("FAIL", binary.name, "strace timeout")
        return 1
    text = trace.read_text(encoding="utf-8", errors="replace") if trace.is_file() else ""
    if any("curl" in line for line in mail_exec_lines(text)):
        print("FAIL", binary.name, "curl was started")
        return 1
    print("ok ", binary.name, "no curl")
    return 0


def _mail_break_listing(sender, recipient, subject):
    return f"""read a file
  "mail-header-secret.txt"
name a value
  mailpass
read a file
  "mail-header-sender.txt"
name a value
  "break sender"
read a file
  "mail-header-recipient.txt"
name a value
  "break recipient"
read a file
  "mail-header-subject.txt"
name a value
  "break subject"
send mail
  "127.0.0.1:1"
  "{sender}"
  "{recipient}"
  "{subject}"
  mailpass
  ---
  "The body"
"""


def prove_mail_header_break(folder):
    """A line break in a sender, recipient, or subject is rejected.

    The value comes from a stored name, so the listing itself stays one
    line per field. The message is not built and curl is not started.
    """
    reason = b"send mail could not send the message\n"
    (folder / "mail-header-secret.txt").write_bytes(b"mail-secret-zz\n")
    cases = (
        (
            "mail-break-sender",
            b"a@example.com\rBcc: eve@evil",
            b"b@example.com",
            b"Hello",
            "break sender",
            "b@example.com",
            "Hello",
        ),
        (
            "mail-break-recipient",
            b"a@example.com",
            b"b@example.com\nBcc: eve@evil",
            b"Hello",
            "a@example.com",
            "break recipient",
            "Hello",
        ),
        (
            "mail-break-subject",
            b"a@example.com",
            b"b@example.com",
            b"Hello\r\nBcc: eve@evil",
            "a@example.com",
            "b@example.com",
            "break subject",
        ),
    )
    fails = 0
    for name, sender, recipient, subject, sender_line, recipient_line, subject_line in cases:
        (folder / "mail-header-sender.txt").write_bytes(sender)
        (folder / "mail-header-recipient.txt").write_bytes(recipient)
        (folder / "mail-header-subject.txt").write_bytes(subject)
        fails += expect(
            folder,
            name,
            _mail_break_listing(sender_line, recipient_line, subject_line),
            b"",
            reason,
            1,
        )
        binary = folder / name
        if binary.is_file():
            fails += prove_mail_no_curl(binary)
    return fails


def _dash_tools(bindir):
    bindir.mkdir(exist_ok=True)
    body = "#!/bin/sh\nprintf '%s\\n' \"$@\" > \"$DASH_ARGS\"\nexit 1\n"
    for name in ("curl", "lynx"):
        script = bindir / name
        script.write_text(body)
        script.chmod(0o755)


def _dash_keeps_address(payload, address):
    lines = payload.split(b"\n")
    if lines and lines[-1] == b"":
        lines = lines[:-1]
    target = address.encode()
    hits = [index for index, line in enumerate(lines) if line == target]
    return len(hits) == 1 and hits[0] > 0 and lines[hits[0] - 1] == b"--"


def prove_dash_address(folder):
    """An address that starts with - is an address, not a curl or lynx option.

    Each call site passes -- and then the address. The stand-in records
    the arguments and exits. The program's own failure is the unreachable
    address. The recorded arguments are the check.
    """
    address = "-http://127.0.0.1:9/x"
    bindir = folder / "dash-bin"
    _dash_tools(bindir)
    cases = (
        (
            "http-dash",
            """HTTP request
  GET
  "-http://127.0.0.1:9/x"
  "1"
""",
        ),
        (
            "http-dash-header",
            """HTTP request
  GET
  "-http://127.0.0.1:9/x"
  "1"
  "Accept"
  "text/plain"
""",
        ),
        (
            "download-dash",
            """download to a file
  "-http://127.0.0.1:9/x"
  "dash-got.bin"
  "1"
""",
        ),
        (
            "page-dash",
            """read the text of a web page
  "-http://127.0.0.1:9/x"
  "1"
""",
        ),
        (
            "watch-dash",
            """watch a page
  every 1 second
  "-http://127.0.0.1:9/x"
  hand back a result
    last
""",
        ),
    )
    fails = 0
    env_base = os.environ.copy()
    env_base["PATH"] = str(bindir) + os.pathsep + env_base.get("PATH", "")
    for name, listing in cases:
        path = write_listing(folder, name, listing)
        built = compile_one(folder, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            if built is not None:
                text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
                if text:
                    print(text)
            fails += 1
            continue
        args_path = folder / (name + "-args.txt")
        env = env_base.copy()
        env["DASH_ARGS"] = str(args_path)
        try:
            subprocess.run(
                [str(folder / name)],
                cwd=folder,
                capture_output=True,
                timeout=6,
                env=env,
            )
        except subprocess.TimeoutExpired:
            print("FAIL", name, "timed out")
            fails += 1
            continue
        payload = args_path.read_bytes() if args_path.is_file() else b""
        ok = _dash_keeps_address(payload, address)
        print(("ok " if ok else "FAIL "), name, payload)
        if not ok:
            fails += 1
    return fails


def transport(folder):
        fails = 0
        # D335. A zero byte in the password is rejected before curl runs.
        (folder / "zero-secret.txt").write_bytes(b"zz\0zz")
        (folder / "mail-secret-zz.txt").write_bytes(b"mail-secret-zz\n")
        fails += expect(
            folder, "mail-zero",
            """read a file
  "zero-secret.txt"
name a value
  "the password"
send mail
  "127.0.0.1:1"
  "sender@example.com"
  "recipient@example.com"
  "Hello"
  "the password"
  ---
  "The body"
""",
            b"",
            b"send mail could not read a password\n",
            1,
        )
        fails += expect(
            folder, "mail-encrypt",
            """read a file
  "mail-secret-zz.txt"
name a value
  mailpass
send mail
  "127.0.0.1:1"
  "sender@example.com"
  "recipient@example.com"
  "Hello"
  mailpass
  ---
  "The body"
""",
            b"",
            b"send mail could not encrypt the connection\n",
            1,
        )
        if (folder / "mail-zero").is_file():
            fails += prove_mail_no_curl(folder / "mail-zero")
        if (folder / "mail-encrypt").is_file():
            fails += prove_mail_trace(folder / "mail-encrypt", "mail-secret-zz")
        return fails


def headers(folder):
        fails = 0
        fails += prove_mail_header_break(folder)
        fails += prove_dash_address(folder)
        return fails
