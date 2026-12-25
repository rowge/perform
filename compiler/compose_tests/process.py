import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from .common import compile_one, expect, write_listing


def child_alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    if not stat.is_file():
        return False
    text = stat.read_text()
    close = text.rfind(")")
    if close < 0:
        return False
    state = text[close + 2 :].split()[0]
    return state != "Z"


def stop_test_child(pidfile):
    if not pidfile.is_file():
        return
    try:
        os.kill(int(pidfile.read_text().strip()), signal.SIGKILL)
    except (OSError, ValueError):
        pass


def prove_at_once_keeps_start(folder):
    """A failed at-once member does not stop the parent's started command."""
    path = write_listing(
        folder,
        "at-once-keeps-start",
        """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo $$ > at-once-start.pid; exec sleep 30"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s at-once-start.pid ] && [ "$i" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
do several at once
  "1"
  repeat
    "a"
    fail with a short message
      "boom"
run a command
  "/bin/sh"
  "-c"
  "sleep 0.3; pid=$(cat at-once-start.pid); state=$(ps -o stat= -p "$pid" | tr -d ' ' | cut -c1); if kill -0 "$pid" 2>/dev/null && [ -n "$state" ] && [ "$state" != Z ]; then echo alive; else echo killed; fi > at-once-start.out"
stop a running command
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL at-once-keeps-start compile")
        if built is not None:
            err = built.stderr.decode()[-400:]
            if err:
                print(err)
        return 1
    try:
        ran = subprocess.run(
            [str(folder / "at-once-keeps-start")],
            cwd=folder,
            capture_output=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        stop_test_child(folder / "at-once-start.pid")
        print("FAIL at-once-keeps-start timed out")
        return 1
    stop_test_child(folder / "at-once-start.pid")
    answer = b""
    outfile = folder / "at-once-start.out"
    if outfile.is_file():
        answer = outfile.read_bytes()
    ok = (
        ran.returncode == 0
        and answer == b"alive\n"
        and ran.stderr == b"boom\n"
    )
    print(
        ("ok " if ok else "FAIL "),
        "at-once-keeps-start",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        answer,
    )
    return 0 if ok else 1


def prove_exit_leaves_start(folder):
    """A started command keeps running after the program exits."""
    path = write_listing(
        folder,
        "exit-leaves-start",
        """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo $$ > exit-start.pid; exec sleep 30"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s exit-start.pid ] && [ "$i" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
hand back a result
  "started"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL exit-leaves-start compile")
        return 1
    try:
        ran = subprocess.run(
            [str(folder / "exit-leaves-start")],
            cwd=folder,
            capture_output=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        stop_test_child(folder / "exit-start.pid")
        print("FAIL exit-leaves-start timed out")
        return 1
    pidfile = folder / "exit-start.pid"
    alive = False
    pid = None
    if pidfile.is_file():
        try:
            pid = int(pidfile.read_text().strip())
            alive = child_alive(pid)
        except (OSError, ValueError):
            alive = False
    stop_test_child(pidfile)
    ok = (
        ran.returncode == 0
        and ran.stdout == b"started\n"
        and ran.stderr == b""
        and alive
    )
    print(
        ("ok " if ok else "FAIL "),
        "exit-leaves-start",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        pid,
        "alive" if alive else "gone",
    )
    return 0 if ok else 1


def prove_stop_no_zombie(folder):
    """Token 40 then 41 leaves no zombie child.

    Stop asks the command to stop and does not wait. The child is
    reaped, so ps does not keep a Z state for that pid.
    """
    path = write_listing(
        folder,
        "stop-no-zombie",
        """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo $$ > stop-zombie.pid; exec sleep 30"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s stop-zombie.pid ] && [ "$i" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
stop a running command
run a command
  "/bin/sh"
  "-c"
  "pid=$(cat stop-zombie.pid); i=0; while [ "$i" -lt 40 ]; do st=$(ps -o stat= -p "$pid" 2>/dev/null); case $st in Z*) echo zombie; exit 1;; "") echo gone; exit 0;; esac; i=$((i+1)); sleep 0.05; done; echo running; exit 1"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL stop-no-zombie compile")
        if built is not None:
            err = built.stderr.decode()[-400:]
            if err:
                print(err)
        return 1
    try:
        ran = subprocess.run(
            [str(folder / "stop-no-zombie")],
            cwd=folder,
            capture_output=True,
            timeout=5,
        )
    except subprocess.TimeoutExpired:
        print("FAIL stop-no-zombie timed out")
        return 1
    leftover = []
    pidfile = folder / "stop-zombie.pid"
    if pidfile.is_file():
        try:
            child = int(pidfile.read_text().strip())
            stat = Path(f"/proc/{child}/stat")
            if stat.is_file():
                text = stat.read_text()
                close = text.rfind(")")
                state = text[close + 2 :].split()[0] if close >= 0 else "?"
                leftover.append((child, state))
        except (OSError, ValueError, IndexError):
            leftover.append(("unreadable", "?"))
    ok = (
        ran.returncode == 0
        and ran.stdout == b"gone\n"
        and ran.stderr == b""
        and not leftover
    )
    print(
        ("ok " if ok else "FAIL "),
        "stop-no-zombie",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        leftover,
    )
    return 0 if ok else 1


SUBREAPER_HELPER = r'''
import ctypes
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

PR_SET_CHILD_SUBREAPER = 36


def set_subreaper():
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        raise SystemExit(90)


def my_children():
    me = os.getpid()
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            text = (entry / "stat").read_text()
        except OSError:
            continue
        close = text.rfind(")")
        if close < 0:
            continue
        comm = text[text.find("(") + 1 : close]
        rest = text[close + 2 :].split()
        if len(rest) < 2:
            continue
        if int(rest[1]) == me:
            found.append((int(entry.name), rest[0], comm))
    return found


def descendants_named(root, names):
    found = []
    children = {}
    comms = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            text = (entry / "stat").read_text()
        except OSError:
            continue
        close = text.rfind(")")
        if close < 0:
            continue
        pid = int(entry.name)
        comm = text[text.find("(") + 1 : close]
        rest = text[close + 2 :].split()
        if len(rest) < 2:
            continue
        children.setdefault(int(rest[1]), []).append(pid)
        comms[pid] = comm
    stack = [root]
    seen = set()
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        if pid != root and comms.get(pid) in names:
            found.append(pid)
        stack.extend(children.get(pid, []))
    return found


set_subreaper()
mode = sys.argv[1]
binary = sys.argv[2]
cwd = sys.argv[3]
env = os.environ.copy()
if len(sys.argv) > 4:
    env["PATH"] = sys.argv[4] + os.pathsep + env.get("PATH", "")
if mode == "run":
    ran = subprocess.run([binary], cwd=cwd, capture_output=True, env=env)
    time.sleep(0.05)
    kids = my_children()
    sys.stdout.write("CODE %s\n" % ran.returncode)
    sys.stdout.write("KIDS %s\n" % kids)
    sys.stdout.flush()
    sys.stdout.buffer.write(b"STDOUT " + ran.stdout + b"\n")
    sys.stdout.buffer.write(b"STDERR " + ran.stderr + b"\n")
    raise SystemExit(0)
if mode == "term":
    proc = subprocess.Popen(
        [binary],
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    deadline = time.time() + 2
    ready = False
    helper_pid = Path(cwd) / "lynx-helper.pid"
    while time.time() < deadline:
        helper_text = ""
        if helper_pid.is_file():
            try:
                helper_text = helper_pid.read_text().strip()
            except OSError:
                helper_text = ""
        if helper_text:
            ready = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.02)
    if proc.poll() is None:
        os.kill(proc.pid, signal.SIGTERM)
    try:
        out, err = proc.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, err = proc.communicate()
    time.sleep(0.05)
    # Perform is no longer a subreaper. After it exits, this test
    # process adopts any leftover fetch-group child. A live leftover
    # still fails. A dead leftover is reaped here, the way PID 1 does.
    end = time.time() + 1
    while time.time() < end:
        kids = my_children()
        if not any(state != "Z" for _, state, _ in kids):
            break
        time.sleep(0.02)
    while True:
        try:
            reaped, _status = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if reaped <= 0:
            break
    kids = my_children()
    sys.stdout.write("READY %s\n" % int(ready))
    sys.stdout.write("CODE %s\n" % proc.returncode)
    sys.stdout.write("KIDS %s\n" % kids)
    sys.stdout.flush()
    sys.stdout.buffer.write(b"STDOUT " + out + b"\n")
    sys.stdout.buffer.write(b"STDERR " + err + b"\n")
    raise SystemExit(0)
raise SystemExit(91)
'''


def run_under_subreaper(folder, binary, mode, path_prefix=None, timeout=8):
    helper = folder / "subreaper-helper.py"
    helper.write_text(SUBREAPER_HELPER)
    argv = [sys.executable, str(helper), mode, str(binary), str(folder)]
    if path_prefix is not None:
        argv.append(str(path_prefix))
    try:
        return subprocess.run(
            argv,
            cwd=folder,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return None


def parse_subreaper(ran):
    if ran is None:
        return None
    text = ran.stdout.decode(errors="replace")
    code = None
    kids = None
    ready = None
    for line in text.splitlines():
        if line.startswith("CODE "):
            code = int(line.split(" ", 1)[1])
        elif line.startswith("KIDS "):
            kids = line.split(" ", 1)[1]
        elif line.startswith("READY "):
            ready = line.split(" ", 1)[1] == "1"
    return code, kids, ready, ran.stderr


def prove_stop_exit_no_zombie(folder):
    """Stop then exit at once leaves no sleep zombie.

    Stop asks the command to stop and does not wait. If the program
    then exits immediately, the stopped child must still be reaped.
    The check runs under a subreaper so an adopted zombie is visible.
    """
    path = write_listing(
        folder,
        "stop-exit-no-zombie",
        """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo $$ > stop-exit.pid; exec sleep 30"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s stop-exit.pid ] && [ "$i" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
stop a running command
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL stop-exit-no-zombie compile")
        return 1
    ran = run_under_subreaper(folder, folder / "stop-exit-no-zombie", "run")
    parsed = parse_subreaper(ran)
    leftover = []
    pidfile = folder / "stop-exit.pid"
    if pidfile.is_file():
        try:
            child = int(pidfile.read_text().strip())
            stat = Path(f"/proc/{child}/stat")
            if stat.is_file():
                text = stat.read_text()
                close = text.rfind(")")
                state = text[close + 2 :].split()[0] if close >= 0 else "?"
                leftover.append((child, state))
        except (OSError, ValueError, IndexError):
            leftover.append(("unreadable", "?"))
    ok = (
        parsed is not None
        and parsed[0] == 0
        and parsed[1] == "[]"
        and not leftover
    )
    print(
        ("ok " if ok else "FAIL "),
        "stop-exit-no-zombie",
        None if parsed is None else parsed[0],
        None if parsed is None else parsed[1],
        leftover,
        None if ran is None else ran.stderr,
    )
    if pidfile.is_file() and leftover:
        stop_test_child(pidfile)
    return 0 if ok else 1


def prove_fetch_sigterm_no_zombie(folder):
    """A page fetch leaves no lynx zombie after exit or SIGTERM.

    The stub lynx forks a grandchild that exits without being waited
    for, matching Debian lynx nsl-fork. Perform does not adopt that
    grandchild. The first run fetches, then while the Perform program
    is still alive runs a command that prints lynx-reaped only when
    /proc/<stub lynx pid> is gone. A second run is killed with SIGTERM
    while lynx is still running, under a test subreaper.
    """
    bindir = folder / "lynx-bin-zombie"
    bindir.mkdir()
    helper_script = bindir / "lynx"
    helper_script.write_text(
        "#!/bin/sh\n"
        "echo $$ > lynx-fetch.pid\n"
        "( exit 0 ) &\n"
        "echo page-ok\n"
        "exit 0\n"
    )
    helper_script.chmod(0o755)
    path = write_listing(
        folder,
        "fetch-helper-no-zombie",
        """read the text of a web page
  "http://127.0.0.1:9/"
  "2"
run a command
  "/bin/sh"
  "-c"
  "test ! -e /proc/$(cat lynx-fetch.pid) && echo lynx-reaped"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL fetch-helper-no-zombie compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        proc = subprocess.Popen(
            [str(folder / "fetch-helper-no-zombie")],
            cwd=folder,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        out, err = proc.communicate(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        print("FAIL fetch-helper-no-zombie timed out")
        return 1
    helper_ok = proc.returncode == 0 and b"lynx-reaped" in out
    print(
        ("ok " if helper_ok else "FAIL "),
        "fetch-helper-no-zombie",
        proc.returncode,
        err,
        out,
    )
    hang = bindir / "lynx"
    hang.write_text(
        "#!/bin/sh\n"
        "echo $$ > lynx-term.pid\n"
        "/bin/sleep 30 &\n"
        "echo $! > lynx-helper.pid\n"
        "exec /bin/sleep 30\n"
    )
    hang.chmod(0o755)
    path = write_listing(
        folder,
        "fetch-sigterm-no-zombie",
        """read the text of a web page
  "http://127.0.0.1:9/"
  "20"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL fetch-sigterm-no-zombie compile")
        return 1
    ran = run_under_subreaper(
        folder,
        folder / "fetch-sigterm-no-zombie",
        "term",
        path_prefix=bindir,
        timeout=8,
    )
    parsed = parse_subreaper(ran)
    leftover = []
    helper_file = folder / "lynx-helper.pid"
    if not helper_file.is_file() or not helper_file.read_text().strip():
        leftover.append(("missing", "?", "lynx-helper.pid"))
    for name in ("lynx-term.pid", "lynx-helper.pid"):
        pidfile = folder / name
        if not pidfile.is_file():
            continue
        try:
            child = int(pidfile.read_text().strip())
            stat = Path(f"/proc/{child}/stat")
            if stat.is_file():
                text = stat.read_text()
                close = text.rfind(")")
                state = text[close + 2 :].split()[0] if close >= 0 else "?"
                leftover.append((child, state, name))
                try:
                    os.kill(child, signal.SIGKILL)
                except OSError:
                    pass
        except (OSError, ValueError, IndexError):
            leftover.append(("unreadable", "?", name))
    term_ok = (
        parsed is not None
        and parsed[2] is True
        and parsed[0] == -15
        and parsed[1] == "[]"
        and not leftover
    )
    print(
        ("ok " if term_ok else "FAIL "),
        "fetch-sigterm-no-zombie",
        None if parsed is None else parsed[0],
        None if parsed is None else parsed[1],
        None if parsed is None else parsed[2],
        leftover,
        None if ran is None else ran.stderr,
    )
    fails = 0
    if not helper_ok:
        fails += 1
    if not term_ok:
        fails += 1
    return fails


def prove_stdout_pipe(folder):
    """A pipe reader sees a written line before the process exits.

    Clock, watch, and listen stay running. Their earlier lines must
    already be on the pipe.
    """
    path = write_listing(
        folder,
        "stdout-pipe",
        """hand back a result
  "ready"
wait
  "5"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL stdout-pipe compile")
        return 1
    proc = subprocess.Popen(
        [str(folder / "stdout-pipe")],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    seen = b""
    deadline = time.time() + 2
    try:
        while time.time() < deadline:
            if proc.stdout is None:
                break
            piece = os.read(proc.stdout.fileno(), 4096)
            if piece:
                seen += piece
            if b"ready\n" in seen:
                break
            if proc.poll() is not None:
                break
            time.sleep(0.02)
        alive = proc.poll() is None
        ok = alive and seen == b"ready\n"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=2)
    print(
        ("ok " if ok else "FAIL "),
        "stdout-pipe",
        seen,
        "alive" if alive else "exited",
    )
    return 0 if ok else 1


def start_stop(folder):
        fails = 0
        # A start inside an at-once member must not hold the member's note pipe.
        fails += expect(
            folder, "at-once-start",
            """do several at once
  "1"
  repeat
    "a"
    "b"
    start a command and leave it running
      "/bin/sleep"
      "25"
    hand back a result
      "done"
""",
            b"done\ndone\n",
            b"",
            0,
            timeout=3,
        )
        subprocess.run(["pkill", "-f", "/bin/sleep 25"], check=False)
        fails += expect(
            folder, "command-then-hand",
            """run a command
  "/bin/false"
hand back a result
  "later"
""",
            b"later\n",
            b"",
            1,
        )
        # D333. A second start inside an in-order block is contained.
        # The later root stops the first command and decides the exit.
        fails += expect(
            folder, "start-second-contained",
            """do several in order and stop at the first failure
  start a command and leave it running
    "/bin/sleep"
    "30"
  start a command and leave it running
    "/bin/true"
stop a running command
hand back a result
  "after"
""",
            b"after\n",
            b"start a command and leave it running already has one running\n",
            1,
        )
        # The stop example. The last command prints stopped once the process
        # is gone or is a zombie. A stop that did nothing would print running.
        fails += expect(
            folder, "stop-command-example",
            """start a command and leave it running
  "/bin/sh"
  "-c"
  "echo $$ > stop-pid.txt; exec sleep 30"
run a command
  "/bin/sh"
  "-c"
  "i=0; while [ ! -s stop-pid.txt ] && [ "$i" -lt 40 ]; do i=$((i+1)); sleep 0.05; done"
stop a running command
run a command
  "/bin/sh"
  "-c"
  "pid=$(cat stop-pid.txt); i=0; while [ "$i" -lt 40 ]; do st=$(ps -o stat= -p "$pid"); case $st in Z*|"") echo stopped; exit 0;; esac; i=$((i+1)); sleep 0.05; done; kill -9 "$pid"; echo running"
""",
            b"stopped\n",
            b"",
            0,
            timeout=15,
        )
        pid_path = folder / "stop-pid.txt"
        if pid_path.is_file():
            try:
                os.kill(int(pid_path.read_text().strip()), 9)
            except (OSError, ValueError):
                pass
        fails += expect(
            folder, "start-missing-contained",
            """do several in order and stop at the first failure
  start a command and leave it running
    "/bin/no-such-perform-command"
  run a command
    "/bin/sh"
    "-c"
    "echo ran >> mark-start-miss"
hand back a result
  "after"
""",
            b"after\n",
            b"start a command and leave it running could not start "
            b"/bin/no-such-perform-command\n",
            1,
        )
        if (folder / "mark-start-miss").exists():
            print("FAIL start-missing-contained mark was written")
            fails += 1
        else:
            print("ok  start-missing-contained mark")
        fails += expect(
            folder, "start-missing-alone",
            """start a command and leave it running
  "/bin/no-such-perform-command"
""",
            b"",
            b"start a command and leave it running could not start "
            b"/bin/no-such-perform-command\n",
            1,
        )
        return fails


def cleanup(folder):
        fails = 0
        fails += prove_stop_no_zombie(folder)
        fails += prove_stop_exit_no_zombie(folder)
        fails += prove_fetch_sigterm_no_zombie(folder)
        fails += prove_at_once_keeps_start(folder)
        fails += prove_exit_leaves_start(folder)
        fails += prove_stdout_pipe(folder)
        return fails
