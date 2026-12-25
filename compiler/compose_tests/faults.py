import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .common import compile_one, expect, missing_tool, note_skip, run_one, write_listing


WRITE_SHIM = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static ssize_t (*real_write)(int, const void *, size_t);

static int match_fd(int fd) {
    const char *want = getenv("PERFORM_WRITE_FD");
    if (want == NULL || want[0] == '\0')
        return 1;
    if (strcmp(want, "note") == 0)
        return fd > 2;
    return fd == atoi(want);
}

ssize_t write(int fd, const void *buf, size_t n) {
    const char *mode;
    const char *min_text;
    const char *once_text;
    const char *count_path;
    long min_len = 1;
    int once = 0;
    int seen = 0;
    if (real_write == NULL)
        real_write = dlsym(RTLD_NEXT, "write");
    mode = getenv("PERFORM_WRITE_FAULT");
    if (mode == NULL || !match_fd(fd))
        return real_write(fd, buf, n);
    min_text = getenv("PERFORM_WRITE_MIN");
    if (min_text != NULL)
        min_len = strtol(min_text, NULL, 10);
    if ((long)n < min_len)
        return real_write(fd, buf, n);
    once_text = getenv("PERFORM_WRITE_ONCE");
    once = once_text != NULL && once_text[0] == '1';
    count_path = getenv("PERFORM_WRITE_COUNT");
    if (once && count_path != NULL) {
        FILE *fp = fopen(count_path, "r");
        if (fp != NULL) {
            if (fscanf(fp, "%d", &seen) != 1)
                seen = 0;
            fclose(fp);
        }
        if (seen > 0)
            return real_write(fd, buf, n);
        fp = fopen(count_path, "w");
        if (fp != NULL) {
            fputs("1\n", fp);
            fclose(fp);
        }
    }
    if (strcmp(mode, "eintr") == 0) {
        if (once && count_path != NULL && seen > 0)
            return real_write(fd, buf, n);
        errno = EINTR;
        return -1;
    }
    errno = EIO;
    return -1;
}
"""


def build_write_shim(folder):
    src = folder / "write_shim.c"
    so = folder / "write_shim.so"
    src.write_text(WRITE_SHIM)
    built = subprocess.run(
        ["gcc", "-shared", "-fPIC", "-o", str(so), str(src), "-ldl"],
        capture_output=True,
        text=True,
    )
    if built.returncode != 0:
        print("FAIL write shim", built.stderr[-400:])
        return None
    return so


def parse_strace_calls(text, syscall):
    rows = []
    counts = {}
    parent = None
    pattern = re.compile(rf"^(\d+)\s+{syscall}\((.*)$")
    for line in text.splitlines():
        start = re.match(r"^(\d+)\s+", line)
        if start and parent is None:
            parent = int(start.group(1))
        if "<unfinished" in line:
            match = pattern.match(line)
            if match is None:
                continue
        else:
            match = pattern.match(line)
            if match is None:
                continue
        pid = int(match.group(1))
        counts[pid] = counts.get(pid, 0) + 1
        rows.append((pid, counts[pid], match.group(2), line, parent))
    return rows


def strace_syscall_name(line):
    parts = line.split()
    if not parts:
        return None, None
    pid = None
    rest = parts
    if parts[0].isdigit():
        pid = int(parts[0])
        rest = parts[1:]
    if not rest:
        return pid, None
    if rest[0] == "<..." and len(rest) >= 2:
        return pid, rest[1]
    token = rest[0]
    if "(" in token:
        return pid, token.split("(", 1)[0]
    return pid, token


def strace_injected_line(line, syscall):
    if "INJECTED" not in line:
        return False
    _pid, name = strace_syscall_name(line)
    return name == syscall


def parent_pipe_reads(text):
    parent = None
    pipes = []
    for line in text.splitlines():
        start = re.match(r"^(\d+)\s+", line)
        if start and parent is None:
            parent = int(start.group(1))
        if parent is None or not line.startswith(str(parent) + " "):
            continue
        match = re.search(r"pipe2\(\[(\d+), (\d+)\]", line)
        if match and "= 0" in line and "<unfinished" not in line:
            pipes.append(int(match.group(1)))
    return parent, pipes


def run_traced(binary, folder, trace, timeout, inject=None, extra_env=None, follow=True):
    cmd = ["strace"]
    if follow:
        cmd.append("-f")
    cmd.extend(["-s", "120", "-o", str(trace)])
    if inject:
        cmd.extend(["-e", f"inject={inject}"])
    cmd.append(str(binary))
    env = os.environ.copy()
    if extra_env:
        env.update(extra_env)
    try:
        return subprocess.run(
            cmd,
            cwd=folder,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return None


def write_case_files(folder, files):
    if not files:
        return
    for key, value in files.items():
        path = folder / key
        if isinstance(value, bytes):
            path.write_bytes(value)
        else:
            path.write_text(value)


def compile_traced(folder, name, listing, files=None, follow=True, timeout=4):
    write_case_files(folder, files)
    listing_path = write_listing(folder, name, listing)
    built = compile_one(folder, listing_path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        return None
    trace = folder / f"{name}.discover"
    ran = run_traced(folder / name, folder, trace, timeout, follow=follow)
    if ran is None:
        print("FAIL discover timeout", name)
        return None
    text = trace.read_text(encoding="utf-8", errors="replace") if trace.is_file() else ""
    return {"binary": folder / name, "trace": text, "ran": ran}


def discover_inject(folder, name, listing, syscall, predicate, files=None, follow=True):
    traced = compile_traced(folder, name, listing, files, follow=follow)
    if traced is None:
        return None
    text = traced["trace"]
    for pid, when, args, line, parent in parse_strace_calls(text, syscall):
        if predicate(pid, when, args, line, parent):
            return {
                "binary": traced["binary"],
                "pid": pid,
                "parent": parent,
                "pid_is_parent": pid == parent,
                "when": when,
                "args": args,
                "line": line,
            }
    print("FAIL discover", name, syscall)
    return None


def injected_run(folder, name, listing, syscall, predicate, error, files=None, timeout=4):
    found = discover_inject(folder, name, listing, syscall, predicate, files, follow=True)
    if found is None:
        return None
    inject = f"{syscall}:error={error}:when={found['when']}"
    trace = folder / f"{name}.inject"
    # strace inject when= is per process. Parent faults stay unfollowed so
    # a child cannot receive the same count.
    follow = not found["pid_is_parent"]
    ran = run_traced(found["binary"], folder, trace, timeout, inject=inject, follow=follow)
    text = trace.read_text(encoding="utf-8", errors="replace") if trace.is_file() else ""
    hit = None
    for line in text.splitlines():
        if not strace_injected_line(line, syscall):
            continue
        hit_pid, _name = strace_syscall_name(line)
        if hit_pid is not None and found["pid_is_parent"] and follow and hit_pid != found["parent"]:
            continue
        if hit_pid is not None and not found["pid_is_parent"] and hit_pid == found["parent"]:
            continue
        hit = line
        break
    if hit is None:
        print("FAIL inject miss", name, inject)
        return None
    found["ran"] = ran
    found["hit"] = hit
    found["trace"] = text
    return found


def expect_injected(folder, name, listing, syscall, predicate, error, stdout, stderr, code, files=None, timeout=4):
    tool = missing_tool(("strace",))
    if tool is not None:
        note_skip(name, tool)
        return 0
    got = injected_run(folder, name, listing, syscall, predicate, error, files, timeout)
    if got is None or got["ran"] is None:
        print("FAIL run timeout", name)
        return 1
    ran = got["ran"]
    ok = ran.returncode == code and ran.stdout == stdout and ran.stderr == stderr
    print(("ok " if ok else "FAIL "), name, ran.returncode, ran.stdout[:80], ran.stderr[:80])
    if not ok:
        print("  expected", code, stdout[:80], stderr[:80])
        print("  hit", got["hit"])
        return 1
    return 0


AT_ONCE_READ = """do several at once
  "1"
  repeat
    "a"
    read a file
      "notes.txt"
"""

AT_ONCE_READ_RETRY = """retry a step
  do several at once
    "1"
    repeat
      "a"
      read a file
        "notes.txt"
"""

AT_ONCE_FAIL = """do several at once
  "1"
  repeat
    "a"
    run a command
      "/bin/true"
"""

AT_ONCE_SLEEP = """do several at once
  "1"
  repeat
    "a"
    start a command and leave it running
      "/bin/sleep"
      "2"
"""


def prove_at_once_io_errors(folder):
    fails = 0
    tool = missing_tool(("strace",))
    if tool is not None:
        note_skip("at-once-io-errors", tool)
        return 0
    payload = b"Z" * 200000
    note = "N" * 200000
    (folder / "notes.txt").write_bytes(payload)
    fails += expect_injected(
        folder, "once-stdout-eio", AT_ONCE_READ, "read",
        lambda pid, when, args, line, parent: pid == parent and "ZZZZ" in line,
        "EIO", b"", b"do several at once could not wait for a member\n", 1,
        files={"notes.txt": payload},
    )
    fails += expect_injected(
        folder, "once-stdout-eio-retry", AT_ONCE_READ_RETRY, "read",
        lambda pid, when, args, line, parent: pid == parent and "ZZZZ" in line,
        "EIO", payload, b"", 0,
        files={"notes.txt": payload},
    )
    fails += expect_injected(
        folder, "once-setfl-eintr", AT_ONCE_READ, "fcntl",
        lambda pid, when, args, line, parent: pid == parent and "F_SETFL" in line and "O_NONBLOCK" in line,
        "EINTR", payload, b"", 0,
        files={"notes.txt": payload},
    )
    fails += expect_injected(
        folder, "once-setfl-eio", AT_ONCE_READ, "fcntl",
        lambda pid, when, args, line, parent: pid == parent and "F_SETFL" in line and "O_NONBLOCK" in line,
        "EIO", b"", b"do several at once could not wait for a member\n", 1,
        files={"notes.txt": payload},
    )
    note_trace = compile_traced(folder, "once-note-eio-discover", AT_ONCE_FAIL, follow=True)
    note_fd = None
    if note_trace is not None:
        _parent, pipes = parent_pipe_reads(note_trace["trace"])
        if len(pipes) >= 2:
            note_fd = pipes[1]
    if note_fd is None:
        print("FAIL discover once-note-eio")
        fails += 1
    else:
        fails += expect_injected(
            folder, "once-note-eio", AT_ONCE_FAIL, "read",
            lambda pid, when, args, line, parent, fd=note_fd: pid == parent and args.startswith(f"{fd},"),
            "EIO", b"", b"do several at once could not wait for a member\n", 1,
        )
    large_note = f"""retry a step
  do several at once
    "1"
    repeat
      "a"
      fail with a short message
        "{note}"
"""
    retry_trace = compile_traced(folder, "once-note-eio-retry-discover", large_note, follow=True)
    retry_note_fd = None
    if retry_trace is not None:
        _parent, pipes = parent_pipe_reads(retry_trace["trace"])
        if len(pipes) >= 2:
            retry_note_fd = pipes[1]
    if retry_note_fd is None:
        print("FAIL discover once-note-eio-retry")
        fails += 1
    else:
        fails += expect_injected(
            folder, "once-note-eio-retry", large_note, "read",
            lambda pid, when, args, line, parent, fd=retry_note_fd: pid == parent and args.startswith(f"{fd},"),
            "EIO", b"", (note + "\n").encode(), 0,
        )
    sleep_found = discover_inject(
        folder, "once-sleep-cloexec", AT_ONCE_SLEEP, "fcntl",
        lambda pid, when, args, line, parent: pid == parent and "F_SETFD" in line,
    )
    path = write_listing(folder, "once-sleep-cloexec-run", AT_ONCE_SLEEP)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile once-sleep-cloexec")
        fails += 1
    else:
        started = time.time()
        ran = run_one(folder / "once-sleep-cloexec-run", timeout=4)
        elapsed = time.time() - started
        ok = ran is not None and ran.returncode == 0 and elapsed < 1
        print(("ok " if ok else "FAIL "), "once-sleep-cloexec", elapsed)
        fails += 0 if ok else 1
        if sleep_found is not None:
            injected = run_traced(
                sleep_found["binary"], folder, folder / "once-sleep-cloexec.inject", 4,
                inject=f"fcntl:error=EINTR:when={sleep_found['when']}",
                follow=False,
            )
            if injected is None or injected.returncode != 0:
                print("FAIL once-sleep-cloexec eintr")
                fails += 1
    fails += expect_injected(
        folder, "once-dup2-eintr", AT_ONCE_READ, "dup2",
        lambda pid, when, args, line, parent: pid != parent and ", 1" in args,
        "EINTR", payload, b"", 0,
        files={"notes.txt": payload},
    )
    fails += expect_injected(
        folder, "once-dup2-eio", AT_ONCE_READ, "dup2",
        lambda pid, when, args, line, parent: pid != parent and ", 1" in args,
        "EIO", b"", b"do several at once could not wait for a member\n", 1,
        files={"notes.txt": payload},
    )
    return fails


TABLE_CAPTURE = """read a table
  "rows.csv"
do several in order and stop at the first failure
  read a table
    "more.csv"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
hand back a result
  last
"""

TABLE_CAPTURE_COL = """read a table
  "rows.csv"
do several in order and stop at the first failure
  read a table
    "more.csv"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
hand back a result
  last
read a table
  column
  "name"
  "ada,1"
hand back a result
  last
"""


def prove_capture_faults(folder):
    fails = 0
    tool = missing_tool(("strace",))
    if tool is not None:
        note_skip("capture-faults", tool)
        return 0
    files = {"rows.csv": "name,n\nada,1\n", "more.csv": "city,pop\nboston,99\n"}
    fails += expect_injected(
        folder, "table-capture-eio", TABLE_CAPTURE, "read",
        lambda pid, when, args, line, parent: pid == parent and "boston,99" in line and "city,pop" not in line,
        "EIO", b"handled\nada,1\n", b"the program could not read the captured lines\n", 0,
        files=files,
    )
    fails += expect_injected(
        folder, "table-capture-eio-col", TABLE_CAPTURE_COL, "read",
        lambda pid, when, args, line, parent: pid == parent and "boston,99" in line and "city,pop" not in line,
        "EIO", b"handled\nada,1\nada\n", b"the program could not read the captured lines\n", 0,
        files=files,
    )
    restore_listing = """read a table
  "rows.csv"
hand back a result
  last
"""
    restore_trace = compile_traced(
        folder, "table-dup2-restore-eintr", restore_listing,
        files={"rows.csv": "city,pop\nboston,99\n"}, follow=True,
    )
    parent_dup2 = []
    if restore_trace is not None:
        parent_dup2 = [
            row for row in parse_strace_calls(restore_trace["trace"], "dup2")
            if row[0] == row[4] and ", 1" in row[2]
        ]
    if len(parent_dup2) < 2:
        print("FAIL discover table-dup2-restore-eintr")
        fails += 1
    else:
        ran = run_traced(
            folder / "table-dup2-restore-eintr", folder,
            folder / "table-dup2-restore-eintr.inject", 4,
            inject=f"dup2:error=EINTR:when={parent_dup2[1][1]}",
            follow=False,
        )
        inject_text = (folder / "table-dup2-restore-eintr.inject").read_text(encoding="utf-8", errors="replace")
        hit = any(strace_injected_line(line, "dup2") for line in inject_text.splitlines())
        ok = (
            ran is not None and hit and ran.returncode == 0
            and ran.stdout == b"boston,99\n" and ran.stderr == b""
        )
        print(("ok " if ok else "FAIL "), "table-dup2-restore-eintr", None if ran is None else ran.returncode)
        fails += 0 if ok else 1
    # Permanent restore EIO must unlink the capture file named by openat/mkstemp.
    eio_listing = """read a table
  "rows.csv"
"""
    eio_trace = compile_traced(
        folder, "table-dup2-restore-eio", eio_listing,
        files={"rows.csv": "city,pop\nboston,99\n"}, follow=True,
    )
    parent_dup2 = []
    cap_name = None
    if eio_trace is not None:
        parent_dup2 = [
            row for row in parse_strace_calls(eio_trace["trace"], "dup2")
            if row[0] == row[4] and ", 1" in row[2]
        ]
        for line in eio_trace["trace"].splitlines():
            match = re.search(r"/tmp/perform-cap-[A-Za-z0-9]+", line)
            if match:
                cap_name = match.group(0)
                break
    if len(parent_dup2) < 2 or cap_name is None:
        print("FAIL discover table-dup2-restore-eio", parent_dup2, cap_name)
        fails += 1
    else:
        when = parent_dup2[1][1]
        ran = run_traced(
            folder / "table-dup2-restore-eio", folder,
            folder / "table-dup2-restore-eio.inject", 4,
            inject=f"dup2:error=EIO:when={when}",
            follow=False,
        )
        inject_text = (folder / "table-dup2-restore-eio.inject").read_text(encoding="utf-8", errors="replace")
        hit = next((line for line in inject_text.splitlines() if strace_injected_line(line, "dup2")), None)
        gone = not Path(cap_name).exists()
        ok = (
            ran is not None
            and hit is not None
            and ran.returncode == 1
            and b"the program could not read the captured lines\n" in ran.stderr
            and gone
        )
        print(("ok " if ok else "FAIL "), "table-dup2-restore-eio", None if ran is None else ran.returncode, gone)
        fails += 0 if ok else 1
    begin_listing = """read a table
  "rows.csv"
read a table
  "more.csv"
hand back a result
  last
"""
    begin_trace = compile_traced(
        folder, "table-dup2-begin-eintr", begin_listing, files=files, follow=True,
    )
    parent_dup2 = []
    if begin_trace is not None:
        parent_dup2 = [
            row for row in parse_strace_calls(begin_trace["trace"], "dup2")
            if row[0] == row[4] and ", 1" in row[2]
        ]
    if len(parent_dup2) < 3:
        print("FAIL discover table-dup2-begin-eintr")
        fails += 1
    else:
        ran = run_traced(
            folder / "table-dup2-begin-eintr", folder,
            folder / "table-dup2-begin-eintr.inject", 4,
            inject=f"dup2:error=EINTR:when={parent_dup2[2][1]}",
            follow=False,
        )
        inject_text = (folder / "table-dup2-begin-eintr.inject").read_text(encoding="utf-8", errors="replace")
        hit = any(strace_injected_line(line, "dup2") for line in inject_text.splitlines())
        ok = (
            ran is not None and hit and ran.returncode == 0
            and ran.stdout == b"boston,99\n" and ran.stderr == b""
        )
        print(("ok " if ok else "FAIL "), "table-dup2-begin-eintr", None if ran is None else ran.returncode)
        fails += 0 if ok else 1
    missing = """read a table
  "rows.csv"
do several in order and stop at the first failure
  read a table
    "missing.csv"
choose
  block failed
  ---
  hand back a result
    "handled"
  ---
  nothing
hand back a result
  last
"""
    abort_files = {"rows.csv": "name,n\nada,1\n"}
    abort_trace = compile_traced(
        folder, "table-abort-restore-eintr", missing, files=abort_files, follow=True,
    )
    parent_dup2 = []
    if abort_trace is not None:
        parent_dup2 = [
            row for row in parse_strace_calls(abort_trace["trace"], "dup2")
            if row[0] == row[4] and ", 1" in row[2]
        ]
    if len(parent_dup2) < 4:
        print("FAIL discover table-abort-restore-eintr")
        fails += 1
    else:
        ran = run_traced(
            folder / "table-abort-restore-eintr", folder,
            folder / "table-abort-restore-eintr.inject", 4,
            inject=f"dup2:error=EINTR:when={parent_dup2[3][1]}",
            follow=False,
        )
        inject_text = (folder / "table-abort-restore-eintr.inject").read_text(encoding="utf-8", errors="replace")
        hit = any(strace_injected_line(line, "dup2") for line in inject_text.splitlines())
        ok = (
            ran is not None and hit and ran.returncode == 0
            and ran.stdout == b"handled\nada,1\n"
            and ran.stderr == b"read a table could not read missing.csv\n"
        )
        print(("ok " if ok else "FAIL "), "table-abort-restore-eintr", None if ran is None else ran.returncode)
        fails += 0 if ok else 1
    return fails


def run_shim(folder, name, listing, so, env_extra, stdout, stderr, code, timeout=4, files=None):
    if files:
        for key, value in files.items():
            path = folder / key
            if isinstance(value, bytes):
                path.write_bytes(value)
            else:
                path.write_text(value)
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        return 1
    env = os.environ.copy()
    env["LD_PRELOAD"] = str(so)
    env.update(env_extra)
    count = folder / f"{name}.count"
    if count.exists():
        count.unlink()
    env["PERFORM_WRITE_COUNT"] = str(count)
    try:
        ran = subprocess.run(
            [str(folder / name)],
            cwd=folder,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL run timeout", name)
        return 1
    ok = ran.returncode == code and ran.stdout == stdout and ran.stderr == stderr
    print(("ok " if ok else "FAIL "), name, ran.returncode, len(ran.stdout), ran.stderr[:80])
    if not ok:
        print("  expected", code, len(stdout), stderr[:80])
        return 1
    return 0


def prove_at_once_write_faults(folder):
    fails = 0
    if shutil.which("gcc") is None:
        note_skip("at-once-write-faults", "gcc")
        return 0
    so = build_write_shim(folder)
    if so is None:
        return 1
    payload = b"W" * 200000
    note = "Q" * 200000
    (folder / "notes.txt").write_bytes(payload)
    fails += run_shim(
        folder, "once-write-eintr", AT_ONCE_READ, so,
        {"PERFORM_WRITE_FAULT": "eintr", "PERFORM_WRITE_FD": "1", "PERFORM_WRITE_MIN": "100000", "PERFORM_WRITE_ONCE": "1"},
        payload, b"", 0, files={"notes.txt": payload},
    )
    large_note_retry = f"""retry a step
  do several at once
    "1"
    repeat
      "a"
      fail with a short message
        "{note}"
"""
    fails += run_shim(
        folder, "once-note-write-eintr", large_note_retry, so,
        {"PERFORM_WRITE_FAULT": "eintr", "PERFORM_WRITE_FD": "note", "PERFORM_WRITE_MIN": "100000", "PERFORM_WRITE_ONCE": "1"},
        b"", (note + "\n").encode(), 0,
    )
    fails += run_shim(
        folder, "once-write-eio", AT_ONCE_READ, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "1", "PERFORM_WRITE_MIN": "100000"},
        b"", b"do several at once could not wait for a member\n", 1,
        files={"notes.txt": payload},
    )
    fails += run_shim(
        folder, "once-write-eio-retry", AT_ONCE_READ_RETRY, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "1", "PERFORM_WRITE_MIN": "100000", "PERFORM_WRITE_ONCE": "1"},
        payload, b"", 0, files={"notes.txt": payload},
    )
    fails += run_shim(
        folder, "once-note-write-eio-retry", large_note_retry, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "note", "PERFORM_WRITE_MIN": "100000", "PERFORM_WRITE_ONCE": "1"},
        b"", (note + "\n").encode(), 0,
    )
    quiet_note = """choose
  do several at once
    "1"
    repeat
      "a"
      retry a step
        run a command
          "/bin/false"
  ---
  nothing
  ---
  nothing
"""
    fails += run_shim(
        folder, "once-note-write-eio-quiet", quiet_note, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "note", "PERFORM_WRITE_MIN": "1"},
        b"", b"do several at once could not wait for a member\n", 0,
    )
    fail_member = """do several at once
  "1"
  repeat
    "a"
    read a file
      "nonexistent"
"""
    fails += run_shim(
        folder, "once-fd2-read-eio", fail_member, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "2", "PERFORM_WRITE_MIN": "1", "PERFORM_WRITE_ONCE": "1"},
        b"", b"do several at once could not wait for a member\n", 1,
    )
    retry_member = """do several at once
  "1"
  repeat
    "a"
    retry a step
      "1"
      run a command
        "/bin/false"
"""
    fails += run_shim(
        folder, "once-fd2-retry-eio", retry_member, so,
        {"PERFORM_WRITE_FAULT": "eio", "PERFORM_WRITE_FD": "2", "PERFORM_WRITE_MIN": "1", "PERFORM_WRITE_ONCE": "1"},
        b"", b"do several at once could not wait for a member\n", 1,
    )
    contain = """do several at once
  "2"
  repeat
    "blob.txt"
    "missing-member.txt"
    read a file
      last
"""
    (folder / "blob.txt").write_bytes(payload)
    fails += expect(
        folder, "once-contain-member", contain, payload,
        b"read a file could not read missing-member.txt\n", 0,
        timeout=5,
    )
    return fails
