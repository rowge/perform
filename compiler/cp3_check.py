#!/usr/bin/env python3
"""CP-3 independent spec test suite.

Claude wrote 805 spec-only tests. This runner keeps every original ID
from A-001 through D-202. The listings live in compiler/cp3/tests.json.
Setups live in compiler/cp3/setups.json. Nothing outside this repo is read.

Usage:
  python3 compiler/cp3_check.py
  python3 compiler/cp3_check.py --only ID,ID
  python3 compiler/cp3_check.py --shard K/N
  python3 compiler/cp3_check.py --list-ids [--shard K/N]

--shard K/N (1 <= K <= N) runs only shard K of N. The split is deterministic:
tests that use the same fixed local port (found in the listing, for example
127.0.0.1:18080 or listen for HTTP "18471", or in a server/hold setup) form
one group, every other test is its own group, and groups go round-robin, in
suite order, to shards 1..N. Tests that bind or contact the same fixed port
therefore never run in two shards at once. --shard may follow --only.
--list-ids prints the selected IDs, one per line, without running anything.

Each test compiles and runs in its own temporary folder. A missing
outside tool prints SKIPPED (tool missing) and is not a pass or a fail.
The last line is PASS <N> FAILS <N>, plus SKIPPED (tool missing) <M>
when any tool is missing. The command exits 0 only when FAILS is 0.

Claude test mistakes, corrected here so every ID still runs:
- D-033, D-034: expected stdout was mangled with >>>. 8x4 and 4x4 are correct.
- D-019: expected stdout dropped the form feed. Section 54 keeps it.
- D-067: expected line 11. The compiler rejects at line 12, which is right.
- D-162: rejected as expected, with the compiler's span wording.
- D-040: setup omitted the folder small. The folder is created.

Ben's rulings D357-D372, expectations adjusted:
- A-168 D357: a 0444 file cannot be replaced.
- A-149 D358: copy onto an existing path names replace.
- C-086, C-088, C-096 D359: save creates a missing table; find on a missing table is a miss.
- D-009 D360: unzip creates a missing folder.
- D-114 D361: a comma delimiter is allowed; a short line gives a blank line.
- D-191 D380: a rejected choose test writes its reason.
- C-154 D363: a name never stored fails compare a secret.
- D-104 D364: a mixed list sorts as characters.
- B-036, C-026, C-115, D-035 D365: a stored wait of 0 fails at run time;
  a literal dotted path, a literal limit 0, and a literal same-file resize
  stay compile errors.
- B-134 D366: a quoted third line of new user id is a compile error.
- B-157 D367: a retry count that is not a number is a compile error.
- C-079 §P3: stop with an operand is rejected even with a valid start.
- A-036 D369: repeat walks a stored name.
- B-138 D370: a step after fail in an in-order block stays a compile error.
- C-005, C-007, C-008 D371: empty cell is ""; inner quotes are doubled;
  a trailing line break is stripped from a stored name or result phrase.
- D-028 D372: a blank page keeps the form feed.
- C-153, C-170: the checker message says Quote literal text.
"""

import calendar
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "cp3"
COMPILE = [sys.executable, str(ROOT / "compiler" / "compile.py")]
_READER = ROOT / "reader"
if str(_READER) not in sys.path:
    sys.path.insert(0, str(_READER))
from check import ClassificationError, classify_checked_tree, classify_source_text  # noqa: E402
from read import ReadError  # noqa: E402
from registry import OP_TOOLS  # noqa: E402

# Send-mail tests that fail before curl starts. They run without curl.
NO_CURL = {"C-166", "C-167", "C-168", "C-172", "C-173"}

# Tool requirements derived from reader/registry.py (Stage C C4: no bare-digit scanning).
TOKEN_TOOLS = {str(oid): tools[0] for oid, tools in OP_TOOLS.items() if tools}

# Original Claude expectations and setups, replaced so the suite matches
# the 6 test mistakes and D357-D372. Listings stay Claude's.
ADJUST = {
    "D-033": {"stdout": "8x4"},
    "D-034": {"stdout": "4x4"},
    "D-019": {"stdout": "Hello\n\n\x0c\n"},
    "D-028": {"stdout": "\x0c\n"},
    "D-067": {"compile_error_contains": 'line 5: "the value of -z" is not a valid step, marker, value, or name. Quote literal text, or check the exact spelling.'},
    "D-162": {
        "compile_error_contains": 'line 2: "every 0 minutes" needs a positive interval of at least 1 second.',
    },
    "C-153": {"compile_error_contains": 'A required stored name has not been defined. Save the value with "as" first.'},
    "C-170": {"compile_error_contains": 'A required stored name has not been defined. Save the value with "as" first.'},
    "B-138": {
        "compile": "error",
        "compile_error_contains": 'no direct step is allowed after "fail with a short message" in an in-order block.',
        "stdout": "",
        "stderr": "",
        "exit": None,
    },
    "C-026": {
        "compile": "error",
        "compile_error_contains": "config keys cannot contain dots.",
        "stdout": "",
        "stderr": "",
        "exit": None,
    },
    "C-115": {
        "compile": "error",
        "compile_error_contains": '"0" must be a positive whole number.',
        "stdout": "",
        "stderr": "",
        "exit": None,
    },
    "D-035": {
        "compile": "error",
        "compile_error_contains": '"resize an image" source and target paths cannot be identical.',
        "stdout": "",
        "stderr": "",
        "exit": None,
    },
    "B-134": {"compile_error_contains": "A required stored name must be a plain visible name. Save the value first."},
    "B-157": {"compile_error_contains": '"two" must be a nonnegative whole number.'},
    "C-086": {"stdout": "1\n", "stderr": "", "exit": "0"},
    "C-088": {"stdout": "skipped\nafter\n", "stderr": "", "exit": "0"},
    "C-096": {"stdout": "", "stderr": "", "exit": "0"},
    "D-009": {"stdout": "", "stderr": "", "exit": "0"},
    "D-114": {"stdout": "y\n\n"},
    "D-104": {"stdout": "10\n9\na\nb\n"},
    "A-149": {
        "stderr": "move, copy, or delete could not replace copied.txt\n",
    },
}

SETUP_ADJUST = {
    "D-040": [["dir", "small"]],
}


def classify_test(test, tree=None):
    """Classify a CP-3 test via the shared recursive checked-tree classifier.

    Fails closed (raises ClassificationError) on missing metadata, unknown
    form/ID, parse error, or check error.
    """
    if not isinstance(test, dict):
        raise ClassificationError("test record must be a dict")
    if tree is not None:
        return classify_checked_tree(tree)
    listing = test.get("listing")
    if not isinstance(listing, str) or not listing.strip():
        raise ClassificationError(f"test {test.get('id', '?')!r} missing listing text")
    try:
        return classify_source_text(listing, source_name=str(test.get("id", "<cp3>")))
    except ReadError as err:
        raise ClassificationError(str(err)) from err


def needed_tools(test, setup, tree=None):
    """Return required outside tools from recursive checked-tree classification.

    Malformed negative tests (compile == 'error') are checked only for their
    error and return []. Runnable tests fail closed on any classification error.
    """
    if not isinstance(test, dict):
        raise ClassificationError("test record must be a dict")
    if test.get("compile") == "error":
        return []
    info = classify_test(test, tree=tree)
    tools = []
    for tool in info["tools"]:
        if tool == "curl" and test.get("id") in NO_CURL:
            continue
        if tool not in tools:
            tools.append(tool)
    if setup is not None:
        for action in setup.get("actions", []):
            if action[0] == "sh" and "sqlite3" in action[1] and "sqlite3" not in tools:
                tools.append("sqlite3")
            if action[0] == "sh" and re.search(r"\btar\b", action[1]) and "tar" not in tools:
                tools.append("tar")
    return tools


def missing_tool(tools):
    for tool in tools:
        if shutil.which(tool) is None:
            return tool
    return None


def apply_setup(actions, folder, env, procs):
    for action in actions:
        kind = action[0]
        path = folder / action[1] if len(action) > 1 and kind not in (
            "env", "unset", "sh", "server", "hold"
        ) else None
        if kind == "file":
            path.parent.mkdir(parents=True, exist_ok=True)
            data = action[2]
            path.write_bytes(data.encode("latin-1") if isinstance(data, str) else bytes(data))
        elif kind == "bytes":
            path.write_bytes(bytes(action[2]))
        elif kind == "repeat":
            path.write_bytes(action[2].encode() * action[3])
        elif kind == "dir":
            path.mkdir(parents=True, exist_ok=True)
        elif kind == "chmod":
            os.chmod(folder / action[1], int(action[2], 8))
        elif kind == "symlink":
            os.symlink(action[2], folder / action[1])
        elif kind == "age":
            stamp = time.time() - action[2] * 86400
            os.utime(folder / action[1], (stamp, stamp))
        elif kind == "env":
            env[action[1]] = action[2]
        elif kind == "unset":
            env.pop(action[1], None)
        elif kind == "sh":
            subprocess.run(["bash", "-c", action[1]], cwd=folder, check=True, env=env)
        elif kind == "server":
            proc = subprocess.Popen(
                [
                    sys.executable, "-m", "http.server", str(action[1]),
                    "--bind", "127.0.0.1", "--directory", action[2],
                ],
                cwd=folder,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            procs.append(proc)
            wait_port(action[1])
        elif kind == "hold":
            proc = subprocess.Popen(
                [
                    sys.executable, "-c",
                    "import socket,time,sys\n"
                    "s=socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)\n"
                    "s.bind(('0.0.0.0', int(sys.argv[1]))); s.listen(); time.sleep(120)\n",
                    str(action[1]),
                ],
                start_new_session=True,
            )
            procs.append(proc)
            time.sleep(0.3)
        else:
            raise RuntimeError("bad setup action " + kind)


def wait_port(port, host="127.0.0.1", tries=60):
    for _ in range(tries):
        sock = socket.socket()
        try:
            sock.settimeout(0.2)
            sock.connect((host, int(port)))
            sock.close()
            return True
        except OSError:
            sock.close()
            time.sleep(0.1)
    return False


def stop_proc(proc):
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait(timeout=3)


def http_exchange(method, url, body=None):
    from urllib.parse import urlparse
    import http.client

    parsed = urlparse(url)
    conn = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=8)
    payload = body.encode() if isinstance(body, str) else body
    conn.request(method, parsed.path or "/", body=payload)
    response = conn.getresponse()
    data = response.read()
    status = response.status
    conn.close()
    return status, data


def run_special(folder, env, binary, spec):
    kind = spec["special"]
    extra = []
    alive = False
    server = None
    proc = None
    try:
        if kind == "watchpage":
            delay = spec.get("site_delay", 0)
            if delay:
                server = subprocess.Popen(
                    [
                        sys.executable, "-c",
                        "import runpy,sys,time; time.sleep(float(sys.argv[1])); "
                        "sys.argv=['http.server','18068','--bind','127.0.0.1',"
                        "'--directory','site']; "
                        "runpy.run_module('http.server', run_name='__main__')",
                        str(delay),
                    ],
                    cwd=folder,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            else:
                server = subprocess.Popen(
                    [
                        sys.executable, "-m", "http.server", "18068",
                        "--bind", "127.0.0.1", "--directory", "site",
                    ],
                    cwd=folder,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
            if not wait_port(18068):
                raise RuntimeError("setup: watchpage site did not start")
        proc = subprocess.Popen(
            ["./" + binary],
            cwd=folder,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        if kind == "listen":
            if not wait_port(spec["port"]):
                raise RuntimeError("listen did not start")
            for curl in spec["curls"]:
                method, url = curl[0], curl[1]
                body = curl[2] if len(curl) > 2 else None
                extra.append(http_exchange(method, url, body))
            alive = proc.poll() is None
            stop_proc(proc)
        elif kind == "watch":
            time.sleep(1)
            for path, data in spec.get("create", []):
                target = folder / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(data)
            time.sleep(spec.get("wait", 8))
            alive = proc.poll() is None
            stop_proc(proc)
        elif kind == "kill":
            time.sleep(spec["after"])
            alive = proc.poll() is None
            stop_proc(proc)
        elif kind == "watchpage":
            time.sleep(3)
            (folder / "site" / "page.txt").write_text("v2\n")
            time.sleep(5)
            alive = proc.poll() is None
            stop_proc(proc)
        else:
            raise RuntimeError("bad special " + kind)
        out, err = proc.communicate(timeout=5)
        return out, err, proc.returncode, extra, alive
    finally:
        if proc is not None and proc.poll() is None:
            stop_proc(proc)
        if server is not None:
            stop_proc(server)


def one_line(text):
    return text.endswith("\n") and text.count("\n") == 1


def digits_line(text):
    return bool(re.fullmatch(r"[0-9]+\n", text))


def near_now(text, window):
    if not digits_line(text):
        return False
    return abs(int(text.strip()) - int(time.time())) <= window


def near_year_boundary(window=60):
    now = time.time()
    local_year = time.localtime(now).tm_year
    utc_year = time.gmtime(now).tm_year
    marks = (
        time.mktime((local_year, 1, 1, 0, 0, 0, 0, 0, -1)),
        time.mktime((local_year + 1, 1, 1, 0, 0, 0, 0, 0, -1)),
        calendar.timegm((utc_year, 1, 1, 0, 0, 0)),
        calendar.timegm((utc_year + 1, 1, 1, 0, 0, 0)),
    )
    return min(abs(now - mark) for mark in marks) <= window


def check_case(tid, out, err, code, folder, extra, alive, started, binary, env, args):
    """Return None on pass, or a reason. Each CHECK is the written assertion."""
    if tid == "A-015":
        if err in ("", "read a file could not read missing.txt\n"):
            return None
        return "stderr"
    if tid == "A-019":
        if err in ("", "run a command finished with status 1 /bin/false\n"):
            return None
        return "stderr"
    if tid == "A-097":
        return None if out == "abc" else "stdout"
    if tid == "A-123":
        want = (
            "append could not read the file nodir/log.txt\n",
            "append could not write the file nodir/log.txt\n",
        )
        return None if err in want else "stderr"
    if tid == "A-141":
        if one_line(out) and out[:-1].endswith("auth-one-marker.txt"):
            return None
        return "stdout"
    if tid == "A-149":
        want = "move, copy, or delete could not replace copied.txt\n"
        return None if err == want else "stderr"
    if tid == "A-151":
        prefix = "move, copy, or delete could not move "
        if one_line(err) and err.startswith(prefix) and err[len(prefix):] != "\n":
            return None
        return "stderr"
    if tid == "A-186":
        return None if out == "b" else "stdout"
    if tid == "A-187":
        return None if out == "y" else "stdout"
    if tid == "A-191":
        if err == "read JSON could not read missing.json\n":
            return None
        return "stderr"
    if tid == "B-001":
        return None if out == "ada" else "stdout"
    if tid == "B-003":
        return None if out == "mov,mp4" else "stdout"
    if tid == "B-004":
        return None if out == "36" else "stdout"
    if tid == "B-007":
        if err in ("", "get one field could not find age\n"):
            return None
        return "stderr"
    if tid == "B-014":
        return None if out == 'a"b' else "stdout"
    if tid in ("B-016", "B-017", "B-021", "B-025"):
        return None if near_now(out, 5) else "stdout"
    if tid == "B-023":
        year = time.strftime("%Y", time.gmtime())
        local = time.strftime("%Y")
        if not re.fullmatch(r"[0-9]{4}\n", out):
            return "stdout"
        if out == local + "\n":
            return None
        if out == year + "\n" and near_year_boundary():
            return None
        return "stdout"
    if tid == "B-024":
        lines = out.splitlines(keepends=True)
        if len(lines) == 2 and lines[0] == "done\n" and near_now(lines[1], 5):
            return None
        return "stdout"
    if tid == "B-036":
        prefix = "wait could not pause for "
        if err in (prefix + "d\n", prefix + "0\n"):
            return None
        return "stderr"
    if tid == "B-038":
        if digits_line(out) and 1 <= int(out) <= 3:
            return None
        return "stdout"
    if tid == "B-049":
        if digits_line(out) and 2 <= int(out) <= 4:
            return None
        return "stdout"
    if tid == "B-055":
        want = "HTTP request could not reach http://127.0.0.1:9/\n"
        if err in ("", want):
            return None
        return "stderr"
    if tid == "B-062":
        return None if out.startswith("404\n") else "stdout"
    if tid == "B-064":
        return None if out.startswith("501\n") else "stdout"
    if tid == "B-080":
        want = (
            "run a command was stopped by a signal /bin/sh\n",
            "run a command was stopped by a signal\n",
        )
        return None if err in want else "stderr"
    if tid == "B-105":
        if out in ("sub\n", str(folder / "sub") + "\n"):
            return None
        return "stdout"
    if tid == "B-163":
        if out in ("A\nC\n", "C\nA\n"):
            return None
        return "stdout"
    if tid == "B-164":
        return None if out == "1\n" else "stdout"
    if tid == "B-165":
        if digits_line(out) and 2 <= int(out) <= 4:
            return None
        return "stdout"
    if tid == "B-169":
        return None if out == "next\nnext\n" else "stdout"
    if tid == "B-186":
        lines = out.splitlines()
        if "new.txt" in lines and not any("inbox/" in line for line in lines):
            return None
        return "stdout"
    if tid == "B-187":
        lines = out.splitlines()
        if (
            "b.txt" in lines
            and not any("old.txt" in line for line in lines)
            and "after" not in out
        ):
            return None
        return "stdout"
    if tid == "B-201":
        prefix = "match a pattern could not use the pattern "
        if one_line(err) and err.startswith(prefix) and err[len(prefix):] in ("(\n", "pat\n"):
            return None
        return "stderr"
    if tid == "B-202":
        if one_line(err) and err.startswith("match a pattern could not use the pattern "):
            return None
        return "stderr"
    if tid == "C-032":
        if err in ("", "read a config file could not find size\n"):
            return None
        return "stderr"
    if tid == "C-039":
        year = time.strftime("%Y", time.gmtime())
        return None if out == year + "\n" else "stdout"
    if tid == "C-047":
        if not alive or len(extra) != 3:
            return "listen"
        first, second, third = extra
        if first == (200, b"ok\n") and second[0] == 404 and third == (200, b"ok\n"):
            return None
        return "listen replies"
    if tid == "C-048":
        if not alive or len(extra) != 2:
            return "listen"
        if extra[0] == (500, b"broken\n") and extra[1] == (500, b"broken\n"):
            return None
        return "listen replies"
    if tid == "C-049":
        if extra == [(500, b"")]:
            return None
        return "listen replies"
    if tid == "C-053":
        if extra and extra[0][0] == 200 and b"ping" in extra[0][1]:
            return None
        return "listen replies"
    if tid == "C-112":
        seen = set()
        if not re.fullmatch(r"[0-9]\n", out):
            return "stdout"
        seen.add(out)
        for _ in range(49):
            ran = subprocess.run(
                ["./" + binary] + args,
                cwd=folder,
                env=env,
                capture_output=True,
                timeout=10,
                stdin=subprocess.DEVNULL,
            )
            text = ran.stdout.decode("latin-1")
            if ran.returncode != 0 or not re.fullmatch(r"[0-9]\n", text):
                return "repeat draw"
            seen.add(text)
        if len(seen) < 2:
            return "draws did not vary"
        return None
    if tid == "C-154":
        if (
            one_line(err)
            and err.startswith("compare a secret could not use the stored name")
            and "right" in err
            and "x" not in err
        ):
            return None
        return "stderr"
    if tid == "C-155":
        if err and "first" not in err and "second" not in err:
            return None
        return "stderr"
    if tid == "C-159":
        return None if re.fullmatch(r"[abc]{12}\n", out) else "stdout"
    if tid == "C-174":
        want = (
            "send mail could not encrypt the connection\n",
            "send mail could not send the message\n",
        )
        if err not in want or "pw-xyz" in err:
            return "stderr"
        own = {folder / "C-174.perform", folder / "C-174"}
        for root, _, files in os.walk(folder):
            for name in files:
                path = Path(root) / name
                if path in own:
                    continue
                try:
                    if b"pw-xyz" in path.read_bytes():
                        return "password leaked"
                except OSError:
                    return "password file unreadable"
        return None
    if tid == "C-176":
        if "Hello world" in out and "<p>" not in out and "<html>" not in out:
            return None
        return "stdout"
    if tid == "C-178":
        lines = out.splitlines()
        if lines and lines[0] == "page:" and "Hello world" in out:
            return None
        return "stdout"
    if tid == "D-021":
        return None if out == "Second\n\n\x0c\n" else "stdout"
    if tid == "D-022":
        return None if out == "First\n\n\x0cSecond\n\n\x0c\n" else "stdout"
    if tid == "D-024":
        want = (
            "read the text of a PDF could not read fake.pdf\n",
            "read the text of a PDF could not read the pages of fake.pdf\n",
        )
        return None if err in want else "stderr"
    if tid == "D-079":
        # Current find lists the new file, and also the listing and binary,
        # which the setup says are new too. No other name may appear.
        allowed = {
            "new.txt", "./new.txt",
            "D-079", "./D-079",
            "D-079.perform", "./D-079.perform",
        }
        lines = out.splitlines()
        if not out.endswith("\n") and out:
            return "stdout"
        if not any(line in ("new.txt", "./new.txt") for line in lines):
            return "stdout"
        if any(line not in allowed for line in lines):
            return "stdout"
        return None
    if tid == "D-080":
        if "walk/new.txt" in out.splitlines() and "inner.txt" not in out:
            return None
        return "stdout"
    if tid == "D-092":
        lines = out.splitlines()
        if any(line in ("open.txt", "./open.txt") for line in lines) and not any(
            "secret.txt" in line for line in lines
        ):
            return None
        return "stdout"
    if tid == "D-104":
        return None if out == "10\n9\na\nb\n" else "stdout"
    if tid == "D-116":
        if out in ("", "\n") and err == "" and code == 0:
            return None
        return "stdout"
    if tid == "D-142":
        if one_line(err) and err.startswith("change a time could not use "):
            return None
        return "stderr"
    if tid == "D-154":
        if alive and "v2" in out.splitlines():
            return None
        return "stdout"
    if tid == "D-155":
        lines = out.splitlines()
        changed = folder / "changed.txt"
        if (
            "changed" in lines
            and "v2" in lines
            and lines.index("changed") < lines.index("v2")
            and changed.is_file()
            and changed.read_text() == "changed\n"
        ):
            return None
        return "stdout"
    if tid == "D-166":
        lines = out.splitlines()
        if 2 <= len(lines) <= 4 and all(line == "tick" for line in lines) and out.endswith("\n"):
            return None
        return "stdout"
    if tid == "D-167":
        path = folder / "ticks.txt"
        if out != "" or not path.is_file():
            return "ticks"
        lines = path.read_text().splitlines()
        if 1 <= len(lines) <= 3 and all(line == "tick" for line in lines):
            return None
        return "ticks"
    if tid == "D-168":
        lines = out.splitlines()
        if len(lines) < 2 or not out.endswith("\n"):
            return "stdout"
        now = int(time.time())
        nums = []
        for line in lines:
            if not re.fullmatch(r"[0-9]+", line):
                return "stdout"
            value = int(line)
            if abs(value - now) > 10:
                return "stdout"
            nums.append(value)
        if nums != sorted(nums):
            return "stdout"
        return None
    return "no CHECK for " + tid


CHECK_IDS = {
    "A-015", "A-019", "A-097", "A-123", "A-141", "A-149", "A-151", "A-186",
    "A-187", "A-191", "B-001", "B-003", "B-004", "B-007", "B-014", "B-016",
    "B-017", "B-021", "B-023", "B-024", "B-025", "B-036", "B-038", "B-049",
    "B-055", "B-062", "B-064", "B-080", "B-105", "B-163", "B-164", "B-165",
    "B-169", "B-186", "B-187", "B-201", "B-202", "C-032", "C-039", "C-047",
    "C-048", "C-049", "C-053", "C-112", "C-155", "C-159", "C-174",
    "C-176", "C-178", "D-021", "D-022", "D-024", "D-079", "D-080", "D-092",
    "D-104", "D-116", "D-142", "D-154", "D-155", "D-166", "D-167", "D-168",
}


def text_or_empty(value):
    return "" if value is None else value


def run_one(test, setup):
    tid = test["id"]
    try:
        tools = needed_tools(test, setup)
    except ClassificationError as err:
        print("FAIL (unclassified)", tid, err)
        return "fail"
    missing = missing_tool(tools)
    if missing is not None:
        print("SKIPPED (tool missing)", tid, missing)
        return "skip"

    folder = Path(tempfile.mkdtemp(prefix="cp3-" + tid + "-"))
    procs = []
    try:
        env = dict(os.environ)
        for name in ("MARK", "SECOND", "PERFORM_TEST_UNSET_X"):
            env.pop(name, None)
        actions = list(setup.get("actions", []))
        actions.extend(SETUP_ADJUST.get(tid, []))
        apply_setup(actions, folder, env, procs)
        listing = tid + ".perform"
        (folder / listing).write_text(test["listing"])
        built = subprocess.run(
            COMPILE + [listing],
            cwd=folder,
            env=env,
            capture_output=True,
            timeout=180,
        )
        compile_out = (built.stdout + built.stderr).decode("latin-1")
        if test.get("compile") == "error":
            want = test.get("compile_error_contains") or ""
            ok = built.returncode != 0 and "Traceback" not in compile_out
            if want == "line ":
                ok = ok and re.search(r"line \d+:", compile_out) is not None
            elif re.fullmatch(r"line \d+", want):
                ok = ok and re.search(
                    r"(?<!\d)" + re.escape(want) + ":", compile_out
                ) is not None
            else:
                ok = ok and want in compile_out
            if tid in ("B-134", "B-157"):
                ok = ok and re.search(r"line \d+:", compile_out) is not None
            if ok:
                print("ok ", tid)
                return "pass"
            print("FAIL", tid, "compile error")
            print(compile_out[-400:])
            return "fail"
        if built.returncode != 0:
            print("FAIL", tid, "compile")
            print(compile_out[-400:])
            return "fail"

        args = [] if test.get("args") in (None, "none") else test["args"].split()
        extra = []
        alive = False
        run_elapsed = None
        if "special" in setup:
            try:
                out_b, err_b, code, extra, alive = run_special(
                    folder, env, tid, setup
                )
            except RuntimeError as err:
                text = str(err)
                if text.startswith("setup:"):
                    print("FAIL", tid, "setup", text)
                    return "fail"
                raise
        else:
            limit = setup.get("timeout", 25)
            try:
                started = time.monotonic()
                ran = subprocess.run(
                    ["./" + tid] + args,
                    cwd=folder,
                    env=env,
                    capture_output=True,
                    timeout=limit,
                    stdin=subprocess.DEVNULL,
                    start_new_session=True,
                )
                run_elapsed = time.monotonic() - started
                out_b, err_b, code = ran.stdout, ran.stderr, ran.returncode
            except subprocess.TimeoutExpired:
                print("FAIL", tid, "timeout")
                return "fail"
        out = out_b.decode("latin-1")
        err = err_b.decode("latin-1")

        want_out = text_or_empty(test.get("stdout"))
        want_err = text_or_empty(test.get("stderr"))
        want_exit = test.get("exit")
        check_out = want_out.startswith("CHECK:")
        check_err = want_err.startswith("CHECK:")

        if not check_out and out != want_out:
            print("FAIL", tid, "stdout")
            print(" want", repr(want_out))
            print(" got ", repr(out))
            return "fail"
        if not check_err and err != want_err:
            print("FAIL", tid, "stderr")
            print(" want", repr(want_err))
            print(" got ", repr(err))
            return "fail"
        # Listen, watch, and clock tests are stopped by the harness.
        # Their CHECK text is the assertion. The exit after that stop
        # is not the program's own finish.
        harness_stopped = "special" in setup
        if (
            not harness_stopped
            and want_exit not in (None, "")
            and not str(want_exit).startswith("none")
        ):
            if str(code) != str(want_exit):
                print("FAIL", tid, "exit", code, "want", want_exit)
                return "fail"
        if tid in CHECK_IDS or check_out or check_err:
            reason = check_case(
                tid, out, err, code, folder, extra, alive, None, tid, env, args
            )
            if reason is not None:
                print("FAIL", tid, "CHECK", reason)
                print(" stdout", repr(out))
                print(" stderr", repr(err))
                print(" extra", extra, "alive", alive)
                return "fail"
        if tid == "D-009":
            got = folder / "absent" / "one.txt"
            if not got.is_file() or got.read_bytes() != b"one\n":
                print("FAIL", tid, "unzip file")
                return "fail"
        if tid == "A-168":
            got = folder / "ro.txt"
            if not got.is_file() or got.read_bytes() != b"keep this\n":
                print("FAIL", tid, "file changed")
                return "fail"
        if tid == "A-149":
            got = folder / "copied.txt"
            if not got.is_file() or got.read_bytes() != b"old\n":
                print("FAIL", tid, "file changed")
                return "fail"
        if tid == "A-117":
            got = folder / "out.txt"
            if not got.is_file() or got.read_bytes() != b"the text\n":
                print("FAIL", tid, "out.txt")
                return "fail"
        if tid == "B-107":
            got = folder / "sub" / "out.txt"
            if (
                not got.is_file()
                or got.read_bytes() != b"hi\n"
                or (folder / "out.txt").exists()
            ):
                print("FAIL", tid, "write folder")
                return "fail"
        if tid == "C-103":
            db = sqlite3.connect(folder / "rows.db")
            try:
                count = db.execute(
                    "SELECT count(*) FROM invites WHERE code='abc'"
                ).fetchone()[0]
            finally:
                db.close()
            if count != 0:
                print("FAIL", tid, "row still there")
                return "fail"
        if tid == "B-026":
            if run_elapsed is None or run_elapsed < 1:
                print("FAIL", tid, "wait", run_elapsed)
                return "fail"
        if tid in ("C-054", "C-055"):
            if (folder / "got.bin").exists():
                print("FAIL", tid, "got.bin left")
                return "fail"
        if tid == "C-058":
            got = folder / "got.txt"
            if not got.is_file() or got.read_bytes() != b"payload\n":
                print("FAIL", tid, "got.txt")
                return "fail"
        if tid == "D-002":
            if not (folder / "pack.tgz").is_file():
                print("FAIL", tid, "pack.tgz missing")
                return "fail"
        print("ok ", tid)
        return "pass"
    except Exception as err:
        print("FAIL", tid, "harness", repr(err))
        return "fail"
    finally:
        for proc in procs:
            stop_proc(proc)
        shutil.rmtree(folder, ignore_errors=True)


def load_suite():
    tests = json.loads((DATA / "tests.json").read_text())
    setups = json.loads((DATA / "setups.json").read_text())
    if len(tests) != 805 or len({test["id"] for test in tests}) != 805:
        raise SystemExit("CP-3 suite must keep all 805 original IDs")
    found_checks = {
        test["id"]
        for test in tests
        if text_or_empty(test.get("stdout")).startswith("CHECK:")
        or text_or_empty(test.get("stderr")).startswith("CHECK:")
    }
    if found_checks != CHECK_IDS or len(CHECK_IDS) != 63:
        raise SystemExit("CP-3 CHECK set does not match the 63 written assertions")
    for test in tests:
        change = ADJUST.get(test["id"])
        if change:
            test.update(change)
    return tests, setups


USAGE = ("usage: python3 compiler/cp3_check.py [--only ID,ID] [--shard K/N] [--list-ids]\n"
         "       (--shard K/N needs 1 <= K <= N)")

# Fixed local ports a test names: URLs such as 127.0.0.1:18080 or
# localhost:18068, and the port operand of "listen for HTTP".
PORT_PATTERNS = (
    re.compile(r"(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1\]):(\d{1,5})"),
    re.compile(r'listen for HTTP\s+"(\d{1,5})"'),
)


def fixed_ports(test, setup):
    ports = set()
    listing = test.get("listing") or ""
    for pattern in PORT_PATTERNS:
        ports.update(int(m) for m in pattern.findall(listing))
    for action in list(setup.get("actions", [])) + list(SETUP_ADJUST.get(test["id"], [])):
        if action and action[0] in ("server", "hold"):
            ports.add(int(action[1]))
    if setup.get("special") == "listen" and "port" in setup:
        ports.add(int(setup["port"]))
    # Ports 1-1023 (such as the discard port 9) are never bound by the suite.
    return {port for port in ports if 1024 <= port <= 65535}


def shard_indexes(tests, setups, k, n):
    """Indexes of the tests in shard k of n (see the module docstring)."""
    parent = list(range(len(tests)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_of_port = {}
    for i, test in enumerate(tests):
        for port in sorted(fixed_ports(test, setups.get(test["id"], {}))):
            if port in first_of_port:
                parent[find(i)] = find(first_of_port[port])
            else:
                first_of_port[port] = i
    group_no = {}
    chosen = set()
    for i in range(len(tests)):
        root = find(i)
        if root not in group_no:
            group_no[root] = len(group_no)
        if group_no[root] % n == k - 1:
            chosen.add(i)
    return chosen


def parse_shard(text):
    match = re.fullmatch(r"([0-9]+)/([0-9]+)", text)
    if not match:
        return None
    k, n = int(match.group(1)), int(match.group(2))
    if n < 1 or k < 1 or k > n:
        return None
    return k, n


def main(argv):
    tests, setups = load_suite()
    known = {test["id"] for test in tests}
    only = None
    shard = None
    list_ids = False
    args = list(argv[1:])
    while args:
        arg = args.pop(0)
        if arg == "--only" and only is None and args:
            raw = args.pop(0)
            ids = raw.split(",")
            if (
                raw == ""
                or any(item == "" for item in ids)
                or any(item not in known for item in ids)
            ):
                print(USAGE)
                return 2
            only = set(ids)
        elif arg == "--shard" and shard is None and args:
            shard = parse_shard(args.pop(0))
            if shard is None:
                print(USAGE)
                return 2
        elif arg == "--list-ids" and not list_ids:
            list_ids = True
        else:
            print(USAGE)
            return 2
    in_shard = None
    if shard is not None:
        in_shard = shard_indexes(tests, setups, shard[0], shard[1])
    passed = failed = skipped = 0
    for index, test in enumerate(tests):
        if only is not None and test["id"] not in only:
            continue
        if in_shard is not None and index not in in_shard:
            continue
        if list_ids:
            print(test["id"])
            continue
        status = run_one(test, setups.get(test["id"], {}))
        if status == "pass":
            passed += 1
        elif status == "skip":
            skipped += 1
        else:
            failed += 1
    if list_ids:
        return 0
    if skipped:
        print(f"PASS {passed} FAILS {failed} SKIPPED (tool missing) {skipped}")
    else:
        print(f"PASS {passed} FAILS {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
