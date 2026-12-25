import os
import signal
import subprocess
import time
from pathlib import Path

from .common import (
    ROOT,
    compile_one,
    compile_rejected,
    expect,
    run_one,
    tie_example,
    write_listing,
)


def prove_watch_unread(folder):
    """A lynx that starts and exits nonzero is an unreadable address.

    The fake lynx is first on PATH, writes the arguments it was given,
    and exits 1. The watch must report the address and exit. It must
    not sleep and try again. The address is the second line, not the wait.
    """
    bindir = folder / "lynx-bin"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\nprintf '%s\\n' \"$@\" > lynx-args.txt\necho boom >&2\nexit 1\n"
    )
    script.chmod(0o755)
    listing = """watch a page
  every 1 second
  "http://127.0.0.1:9/"
  hand back a result
    last
"""
    stdout, stderr, code = tie_example(
        "68.0",
        listing,
        b"",
        b"watch a page could not read http://127.0.0.1:9/\n",
        1,
    )
    path = write_listing(folder, "watch-unread", listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL watch-unread compile")
        if built is not None:
            err = built.stderr.decode()[-400:]
            out = built.stdout.decode()[-400:]
            if out:
                print(out)
            if err:
                print(err)
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "watch-unread")],
            cwd=folder,
            capture_output=True,
            timeout=3,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL watch-unread timed out")
        return 1
    args = folder / "lynx-args.txt"
    got_args = args.read_bytes() if args.is_file() else b""
    parts = got_args.split(b"\n")
    ok_args = (
        len(parts) == 7
        and parts[0] == b"-dump"
        and parts[1] == b"-cfg=/dev/null"
        and parts[2] == b"-connect_timeout=30"
        and parts[3] == b"-read_timeout=30"
        and parts[4] == b"--"
        and parts[5] == b"http://127.0.0.1:9/"
        and parts[6] == b""
    )
    ok = (
        ran.returncode == code
        and ran.stdout == stdout
        and ran.stderr == stderr
        and ok_args
    )
    print(
        ("ok " if ok else "FAIL "),
        "watch-unread",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        got_args,
    )
    return 0 if ok else 1


def prove_page_wait_fraction(folder):
    """The wait between looks is the quoted number, including a fraction.

    The first look prints a page and exits. The second look fails.
    The gap between those looks is the quoted "0.5", and the step
    under the watch does not run.
    """
    bindir = folder / "lynx-bin-wait"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\n"
        "awk '{print $1}' /proc/uptime >> look-times.txt\n"
        "n=$(wc -l < look-times.txt | tr -d ' ')\n"
        "if [ \"$n\" = 1 ]; then\n"
        "  printf 'first\\n'\n"
        "  exit 0\n"
        "fi\n"
        "exit 1\n"
    )
    script.chmod(0o755)
    path = write_listing(
        folder,
        "page-wait-fraction",
        """watch a page
  "0.5"
  "http://127.0.0.1:9/"
  hand back a result
    "seen"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL page-wait-fraction compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "page-wait-fraction")],
            cwd=folder,
            capture_output=True,
            timeout=4,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL page-wait-fraction timed out")
        return 1
    times = folder / "look-times.txt"
    stamps = []
    if times.is_file():
        for line in times.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if line:
                try:
                    stamps.append(float(line))
                except ValueError:
                    stamps = []
                    break
    gap = stamps[1] - stamps[0] if len(stamps) == 2 else -1.0
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"watch a page could not read http://127.0.0.1:9/\n"
        and 0.35 <= gap < 0.9
    )
    print(
        ("ok " if ok else "FAIL "),
        "page-wait-fraction",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        f"gap {gap:.3f}",
    )
    return 0 if ok else 1


def prove_page_read_limit(folder):
    """A page read stops when its quoted seconds run out.

    The lynx stand-in ignores the lynx timers and sleeps. The program
    must still stop, with the same unreadable-page line, before that
    sleep finishes. The connect and read options stay on the command.
    """
    bindir = folder / "lynx-bin-slow"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$@\" > slow-lynx-args.txt\n"
        "echo $$ > slow-lynx.pid\n"
        "sleep 8\n"
        "printf 'late\\n'\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    path = write_listing(
        folder,
        "page-read-limit",
        """read the text of a web page
  "http://127.0.0.1:9/"
  "1"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL page-read-limit compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "page-read-limit")],
            cwd=folder,
            capture_output=True,
            timeout=4,
            env=env,
        )
    except subprocess.TimeoutExpired:
        pidfile = folder / "slow-lynx.pid"
        if pidfile.is_file():
            try:
                pid = int(pidfile.read_text().strip())
                os.kill(-pid, signal.SIGKILL)
            except (OSError, ValueError):
                pass
        print("FAIL page-read-limit timed out")
        return 1
    elapsed = time.monotonic() - started
    args = folder / "slow-lynx-args.txt"
    got_args = args.read_bytes() if args.is_file() else b""
    parts = got_args.split(b"\n")
    ok_args = (
        len(parts) >= 6
        and parts[0] == b"-dump"
        and parts[1] == b"-cfg=/dev/null"
        and parts[2] == b"-connect_timeout=1"
        and parts[3] == b"-read_timeout=1"
        and parts[4] == b"--"
        and parts[5] == b"http://127.0.0.1:9/"
    )
    alive = False
    pidfile = folder / "slow-lynx.pid"
    if pidfile.is_file():
        try:
            pid = int(pidfile.read_text().strip())
            os.kill(pid, 0)
            alive = True
            os.kill(-pid, signal.SIGKILL)
        except ProcessLookupError:
            alive = False
        except (OSError, ValueError):
            alive = True
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"read the text of a web page could not read http://127.0.0.1:9/\n"
        and ok_args
        and elapsed < 3.5
        and not alive
    )
    print(
        ("ok " if ok else "FAIL "),
        "page-read-limit",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        got_args,
        f"elapsed {elapsed:.3f}",
        "alive" if alive else "stopped",
    )
    return 0 if ok else 1


def lynx_temps():
    found = []
    tmp = Path("/tmp")
    if not tmp.is_dir():
        return found
    for path in tmp.iterdir():
        if path.name.startswith("perform-lynx-"):
            found.append(str(path))
    return sorted(found)


def ignore_hup():
    signal.signal(signal.SIGHUP, signal.SIG_IGN)


def prove_lynx_hup(folder):
    """A page read leaves SIGHUP ignored, as under nohup.

    The page read sits in a block, so a missing lynx or a dead
    address still lets the later hangup run. The program must
    survive that hangup and leave no /tmp/perform-lynx-* file.
    """
    before = set(lynx_temps())
    path = write_listing(
        folder,
        "lynx-hup",
        """do several in order and stop at the first failure
  read the text of a web page
    "http://127.0.0.1:9/"
    "1"
run a command
  "/bin/sh"
  "-c"
  "kill -HUP $PPID"
hand back a result
  "survived"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL lynx-hup compile")
        return 1
    try:
        ran = subprocess.run(
            [str(folder / "lynx-hup")],
            cwd=folder,
            capture_output=True,
            timeout=5,
            preexec_fn=ignore_hup,
        )
    except subprocess.TimeoutExpired:
        print("FAIL lynx-hup timed out")
        return 1
    leftover = [name for name in lynx_temps() if name not in before]
    ok = (
        ran.returncode == 1
        and ran.stdout == b"survived\n"
        and ran.stderr == b"read the text of a web page could not read http://127.0.0.1:9/\n"
        and not leftover
    )
    print(
        ("ok " if ok else "FAIL "),
        "lynx-hup",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        leftover,
    )
    return 0 if ok else 1


def stop_watch_proc(proc):
    if proc.poll() is None:
        proc.kill()
    try:
        return proc.communicate(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.communicate()


def prove_watch_moves(folder):
    """A path watch moves a ready bare name from the watched folder.

    The three-line move joins the watched folder and the bare name.
    The four-line folder move writes the cleaned name with the original ending.
    """
    fails = 0
    cases = (
        (
            "watch-move",
            """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      "arrived.txt"
""",
            "inbox",
            "fresh.txt",
            "arrived.txt",
            "inbox/fresh.txt",
        ),
        (
            "watch-filed",
            """watch a path
  "1"
  "media"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
""",
            "media",
            "film.mkv",
            "library/film.mkv",
            "media/film.mkv",
        ),
    )
    for name, listing, watched, created, dest, source in cases:
        work = folder / name
        work.mkdir()
        (work / watched).mkdir()
        if name == "watch-filed":
            (work / "library").mkdir()
        path = write_listing(work, name, listing)
        built = compile_one(work, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            fails += 1
            continue
        proc = subprocess.Popen(
            [str(work / name)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(1.2)
        (work / watched / created).write_text("video\n")
        deadline = time.time() + 8
        moved = False
        while time.time() < deadline:
            if (work / dest).is_file() and not (work / source).exists():
                moved = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        ok = moved and alive and err == b"" and (work / dest).is_file()
        print(("ok " if ok else "FAIL "), name, moved, alive, err, out)
        if not ok:
            fails += 1
    return fails


def prove_page_new_text(folder):
    """A page watch hands back the changed page, not the words the new text.

    A write before that hand back still leaves the page readable.
    Two later changes each print the page from that look.
    """
    fails = 0
    bindir = folder / "lynx-bin-newtext"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\n"
        "cat page-now.txt\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    cases = (
        (
            "page-new-text",
            """watch a page
  every 1 second
  "http://127.0.0.1:18068/page.txt"
  hand back a result
    last
""",
            False,
        ),
        (
            "page-new-text-write",
            """watch a page
  every 1 second
  "http://127.0.0.1:18068/page.txt"
  write a file
    "changed.txt"
    "changed"
  hand back a result
    last
""",
            True,
        ),
    )
    for name, listing, wrote in cases:
        work = folder / name
        work.mkdir()
        (work / "page-now.txt").write_text("v1\n")
        path = write_listing(work, name, listing)
        built = compile_one(work, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            fails += 1
            continue
        proc = subprocess.Popen(
            [str(work / name)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        time.sleep(1.3)
        (work / "page-now.txt").write_text("v2\n")
        time.sleep(1.5)
        (work / "page-now.txt").write_text("v3\n")
        time.sleep(1.5)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        lines = out.decode(errors="replace").splitlines()
        changed_file = work / "changed.txt"
        ok = (
            alive
            and err == b""
            and "the new text" not in lines
            and "v2" in lines
            and "v3" in lines
            and lines.index("v2") < lines.index("v3")
        )
        if wrote:
            ok = (
                ok
                and "changed" in lines
                and lines.index("changed") < lines.index("v2")
                and changed_file.is_file()
                and changed_file.read_text() == "changed\n"
            )
        print(("ok " if ok else "FAIL "), name, alive, err, out)
        if not ok:
            fails += 1
    return fails


def prove_watch_inbox(folder):
    """An ordinary watch move-then-command keeps the original ending.

    The command receives the destination path for the moved file. A .txt
    file moves. A leftover .mp4.part keeps its bytes. A missing library
    folder fails; this test creates the folder first.
    """
    fails = 0
    name = "watch-inbox"
    listing = """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
    run a command
      "ffmpeg"
      "-i"
      last
"""
    work = folder / name
    work.mkdir()
    (work / "inbox").mkdir()
    (work / "library").mkdir()
    (work / "library" / "film.mp4.part").write_text("PART\n")
    bindir = work / "ffmpeg-bin"
    bindir.mkdir()
    script = bindir / "ffmpeg"
    script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$@\" >> ffmpeg-args.txt\n"
        "moved=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"-i\" ]; then moved=$arg; fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf '%s\\n' \"$moved\" >> ffmpeg-moved.txt\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile")
        return 1
    proc = subprocess.Popen(
        [str(work / name)],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    time.sleep(1.2)
    (work / "inbox" / "film.mkv").write_text("film\n")
    (work / "inbox" / "notes.txt").write_text("notes\n")
    deadline = time.time() + 10
    done = False
    while time.time() < deadline:
        if (
            (work / "library" / "film.mkv").is_file()
            and (work / "library" / "notes.txt").is_file()
            and not (work / "inbox" / "film.mkv").exists()
            and not (work / "inbox" / "notes.txt").exists()
        ):
            done = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    alive = proc.poll() is None
    out, err = stop_watch_proc(proc)
    args = (
        (work / "ffmpeg-args.txt").read_text()
        if (work / "ffmpeg-args.txt").is_file()
        else ""
    )
    moved = (
        (work / "ffmpeg-moved.txt").read_text()
        if (work / "ffmpeg-moved.txt").is_file()
        else ""
    )
    dest = (
        (work / "library" / "film.mkv").read_text()
        if (work / "library" / "film.mkv").is_file()
        else None
    )
    notes = (
        (work / "library" / "notes.txt").read_text()
        if (work / "library" / "notes.txt").is_file()
        else None
    )
    part = (
        (work / "library" / "film.mp4.part").read_text()
        if (work / "library" / "film.mp4.part").is_file()
        else None
    )
    ok = (
        done
        and alive
        and err == b""
        and out == b""
        and dest == "film\n"
        and notes == "notes\n"
        and part == "PART\n"
        and "library/film.mkv" in moved
        and "library/notes.txt" in moved
        and "the moved file" not in args
        and not (work / "library" / "film.mp4").exists()
    )
    print(("ok " if ok else "FAIL "), name, done, alive, err, out, args, dest)
    if not ok:
        fails += 1

    miss = "watch-inbox-missing-library"
    miss_work = folder / miss
    miss_work.mkdir()
    (miss_work / "inbox").mkdir()
    miss_path = write_listing(miss_work, miss, listing)
    miss_built = compile_one(miss_work, miss_path)
    if miss_built is None or miss_built.returncode != 0:
        print("FAIL", miss, "compile")
        fails += 1
        return fails
    proc = subprocess.Popen(
        [str(miss_work / miss)],
        cwd=miss_work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    time.sleep(1.2)
    (miss_work / "inbox" / "film.mkv").write_text("film\n")
    deadline = time.time() + 10
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    out, err = stop_watch_proc(proc)
    miss_ok = (
        proc.returncode == 1
        and err == b"move, copy, or delete could not move inbox/film.mkv\n"
        and out == b""
        and (miss_work / "inbox" / "film.mkv").is_file()
        and not (miss_work / "library").exists()
    )
    print(("ok " if miss_ok else "FAIL "), miss, proc.returncode, err, out)
    if not miss_ok:
        fails += 1
    return fails


def prove_watch_use_case_args(folder):
    """The rewritten watch use case writes distinct transcoded outputs.

    An ffmpeg stand-in records argv, writes marker bytes to the last
    argument, and exits 1 if that output path already exists.
    """
    fails = 0
    name = "watch-use-case-args"
    listing = (ROOT / "examples" / "use-cases" / "watch-a-path.perform").read_text()
    work = folder / name
    work.mkdir()
    (work / "the inbox").mkdir()
    (work / "the library").mkdir()
    (work / "the library" / "keep.mkv.transcoded.mp4").write_text("KEEP")
    bindir = work / "ffmpeg-bin"
    bindir.mkdir()
    script = bindir / "ffmpeg"
    script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$@\" >> ffmpeg-args.txt\n"
        "out=\n"
        "for arg in \"$@\"; do\n"
        "  out=$arg\n"
        "done\n"
        "if [ -e \"$out\" ]; then exit 1; fi\n"
        "printf 'MARK\\n' > \"$out\"\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile")
        if built is not None:
            print(built.stdout, built.stderr)
        return 1
    proc = subprocess.Popen(
        [str(work / name)],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    time.sleep(1.2)
    (work / "the inbox" / "one!.MKV").write_text("ONE")
    (work / "the inbox" / "two.mp4").write_text("TWO")
    (work / "the inbox" / "keep.mkv").write_text("KEEPIN")
    deadline = time.time() + 12
    done = False
    while time.time() < deadline:
        if (
            (work / "the library" / "one.mkv").is_file()
            and (work / "the library" / "two.mp4").is_file()
            and (work / "the library" / "one.mkv.transcoded.mp4").is_file()
            and (work / "the library" / "two.mp4.transcoded.mp4").is_file()
        ):
            done = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    alive = proc.poll() is None
    out, err = stop_watch_proc(proc)
    args = (
        (work / "ffmpeg-args.txt").read_text()
        if (work / "ffmpeg-args.txt").is_file()
        else ""
    )
    one = (
        (work / "the library" / "one.mkv").read_text()
        if (work / "the library" / "one.mkv").is_file()
        else None
    )
    two = (
        (work / "the library" / "two.mp4").read_text()
        if (work / "the library" / "two.mp4").is_file()
        else None
    )
    one_out = (
        (work / "the library" / "one.mkv.transcoded.mp4").read_text()
        if (work / "the library" / "one.mkv.transcoded.mp4").is_file()
        else None
    )
    two_out = (
        (work / "the library" / "two.mp4.transcoded.mp4").read_text()
        if (work / "the library" / "two.mp4.transcoded.mp4").is_file()
        else None
    )
    keep_out = (
        (work / "the library" / "keep.mkv.transcoded.mp4").read_text()
        if (work / "the library" / "keep.mkv.transcoded.mp4").is_file()
        else None
    )
    ok = (
        done
        and alive
        and err == b""
        and out == b""
        and one == "ONE"
        and two == "TWO"
        and one_out == "MARK\n"
        and two_out == "MARK\n"
        and keep_out == "KEEP"
        and "the library/one.mkv" in args
        and "the library/two.mp4" in args
        and "the moved file" not in args
        and "the library/two.mp4.transcoded.mp4" in args
        and (work / "the library" / "one.mkv.transcoded.mp4").is_file()
        and (work / "the library" / "two.mp4.transcoded.mp4").is_file()
        and (work / "the library" / "one.mkv.transcoded.mp4")
        != (work / "the library" / "two.mp4.transcoded.mp4")
        and two == "TWO"
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        done,
        alive,
        err,
        out,
        args,
        one,
        two,
        one_out,
        two_out,
        keep_out,
    )
    if not ok:
        fails += 1
    return fails


def prove_watch_literal_name(folder):
    """A written bare name under a path watch stays in the working folder."""
    fails = 0
    name = "watch-literal-delete"
    listing = """watch a path
  "1"
  "inbox"
  move, copy, or delete
    delete
    "lock.txt"
"""
    work = folder / name
    work.mkdir()
    (work / "inbox").mkdir()
    (work / "lock.txt").write_text("cwd\n")
    (work / "inbox" / "lock.txt").write_text("watched\n")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile")
        return 1
    proc = subprocess.Popen(
        [str(work / name)],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    time.sleep(1.2)
    (work / "inbox" / "fresh.txt").write_text("hi\n")
    deadline = time.time() + 8
    deleted = False
    while time.time() < deadline:
        if not (work / "lock.txt").exists():
            deleted = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    alive = proc.poll() is None
    out, err = stop_watch_proc(proc)
    watched_kept = (
        (work / "inbox" / "lock.txt").is_file()
        and (work / "inbox" / "lock.txt").read_text() == "watched\n"
    )
    ok = deleted and alive and watched_kept and err == b"" and out == b""
    print(("ok " if ok else "FAIL "), name, deleted, alive, watched_kept, err, out)
    if not ok:
        fails += 1
    return fails


def prove_folder_move_outside_watch(folder):
    """A four-line folder move outside a path watch is a compile error.

    D209 keeps the whole-program form. Inside a path watch the four-line
    folder move still compiles.
    """
    fails = 0
    name = "folder-move-outside"
    listing = """repeat
  "report.txt"
  move, copy, or delete
    move
    last
    the folder
    "archive"
"""
    work = folder / name
    work.mkdir()
    (work / "archive").mkdir()
    (work / "report.txt").write_text("report\n")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    rejected = (
        built is not None
        and built.returncode != 0
        and b"needs two: the path now, then the path it should have."
        in (built.stdout + built.stderr)
        and not (work / name).exists()
    )
    print(
        ("ok " if rejected else "FAIL "),
        name,
        None if built is None else built.returncode,
        None if built is None else built.stdout,
        None if built is None else built.stderr,
    )
    if not rejected:
        fails += 1

    plain_name = "own-move-plain"
    plain_work = folder / plain_name
    plain_work.mkdir()
    plain_listing = ROOT / "compiler" / "checks" / "own-move-plain.perform"
    plain_built = compile_one(plain_work, plain_listing)
    if plain_built is None or plain_built.returncode != 0:
        print("FAIL", plain_name, "compile")
        fails += 1
    else:
        ran = run_one(plain_work / plain_name)
        plain_ok = (
            ran is not None
            and ran.returncode == 0
            and ran.stdout == b""
            and ran.stderr == b""
        )
        print(
            ("ok " if plain_ok else "FAIL "),
            plain_name,
            None if ran is None else ran.returncode,
            None if ran is None else ran.stdout,
            None if ran is None else ran.stderr,
        )
        if not plain_ok:
            fails += 1

    watch_name = "folder-move-inside-watch"
    watch_listing = """watch a path
  "1"
  "media"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
"""
    watch_work = folder / watch_name
    watch_work.mkdir()
    watch_path = write_listing(watch_work, watch_name, watch_listing)
    watch_built = compile_one(watch_work, watch_path)
    watch_ok = watch_built is not None and watch_built.returncode == 0
    print(
        ("ok " if watch_ok else "FAIL "),
        watch_name,
        None if watch_built is None else watch_built.returncode,
    )
    if not watch_ok:
        fails += 1
    return fails


def prove_watch_inbox_env(folder):
    """A watch command after an ordinary folder move sees its environment step.

    A set NAME=value reaches the stub. A bare unset NAME fails with
    environment variable NAME is not set.
    """
    fails = 0
    name = "watch-inbox-env"
    listing = """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
    run a command
      "ffmpeg"
      "-i"
      last
      environment
        PRESET="slow"
"""
    work = folder / name
    work.mkdir()
    (work / "inbox").mkdir()
    (work / "library").mkdir()
    bindir = work / "ffmpeg-bin"
    bindir.mkdir()
    script = bindir / "ffmpeg"
    script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$PRESET\" > env-seen.txt\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(work / name)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        time.sleep(1.2)
        (work / "inbox" / "film.mkv").write_text("film\n")
        deadline = time.time() + 10
        done = False
        while time.time() < deadline:
            if (work / "library" / "film.mkv").is_file() and (
                work / "env-seen.txt"
            ).is_file():
                done = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        seen = (
            (work / "env-seen.txt").read_text()
            if (work / "env-seen.txt").is_file()
            else None
        )
        ok = done and alive and err == b"" and out == b"" and seen == "slow\n"
        print(("ok " if ok else "FAIL "), name, done, alive, err, out, seen)
        if not ok:
            fails += 1

    miss = "watch-inbox-env-missing"
    miss_listing = """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
    run a command
      "ffmpeg"
      "-i"
      last
      environment
        MISSING_WATCH_ENV
"""
    miss_work = folder / miss
    miss_work.mkdir()
    (miss_work / "inbox").mkdir()
    (miss_work / "library").mkdir()
    miss_bin = miss_work / "ffmpeg-bin"
    miss_bin.mkdir()
    miss_script = miss_bin / "ffmpeg"
    miss_script.write_text("#!/bin/sh\nexit 0\n")
    miss_script.chmod(0o755)
    miss_env = os.environ.copy()
    miss_env["PATH"] = str(miss_bin) + os.pathsep + miss_env.get("PATH", "")
    miss_env.pop("MISSING_WATCH_ENV", None)
    miss_path = write_listing(miss_work, miss, miss_listing)
    miss_built = compile_one(miss_work, miss_path)
    if miss_built is None or miss_built.returncode != 0:
        print("FAIL", miss, "compile")
        fails += 1
        return fails
    proc = subprocess.Popen(
        [str(miss_work / miss)],
        cwd=miss_work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=miss_env,
    )
    time.sleep(1.2)
    (miss_work / "inbox" / "film.mkv").write_text("film\n")
    deadline = time.time() + 10
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    out, err = stop_watch_proc(proc)
    miss_ok = (
        proc.returncode == 1
        and err == b"environment variable MISSING_WATCH_ENV is not set\n"
        and out == b""
    )
    print(("ok " if miss_ok else "FAIL "), miss, proc.returncode, err, out)
    if not miss_ok:
        fails += 1
    return fails


def prove_watch_inner_path(folder):
    """An inner repeat inside a path watch uses that list's member path.

    The watched folder is not joined in front of a found path. The
    ordinary repeat over the paths that changed still joins, which
    prove_watch_moves already checks.
    """
    fails = 0
    name = "watch-inner-path"
    listing = """watch a path
  "1"
  "inbox"
  find files by name
    "old"
    "*.txt"
  repeat
    last
    move, copy, or delete
      move
      last
      "done/a.txt"
"""
    work = folder / name
    work.mkdir()
    (work / "inbox").mkdir()
    (work / "old").mkdir()
    (work / "done").mkdir()
    (work / "old" / "a.txt").write_text("found\n")
    path = write_listing(work, name, listing)
    built = compile_one(work, path)
    if built is None or built.returncode != 0:
        print("FAIL", name, "compile")
        return 1
    proc = subprocess.Popen(
        [str(work / name)],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    time.sleep(1.2)
    (work / "inbox" / "fresh.txt").write_text("ready\n")
    deadline = time.time() + 10
    moved = False
    while time.time() < deadline:
        if (work / "done" / "a.txt").is_file() and not (
            work / "old" / "a.txt"
        ).exists():
            moved = True
            break
        if proc.poll() is not None:
            break
        time.sleep(0.2)
    alive = proc.poll() is None
    out, err = stop_watch_proc(proc)
    stayed_ready = (work / "inbox" / "fresh.txt").is_file()
    dest = (
        (work / "done" / "a.txt").read_text()
        if (work / "done" / "a.txt").is_file()
        else None
    )
    ok = (
        moved
        and alive
        and stayed_ready
        and dest == "found\n"
        and err == b""
        and out == b""
        and not (work / "inbox" / "old" / "a.txt").exists()
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        moved,
        alive,
        stayed_ready,
        dest,
        err,
        out,
    )
    if not ok:
        fails += 1
    return fails


def prove_consensus_watch_move(folder):
    """G-1, G-4, G-5, A-1, and A-2 watch and move regressions."""
    fails = 0

    rejects = (
        (
            "g1-inner-folder-move",
            """watch a path
  "1"
  "inbox"
  find files by name
    "old"
    "*.txt"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
""",
        ),
        (
            "g1-nested-folder-move",
            """watch a path
  "1"
  "inbox"
  repeat
    last
    find files by name
      "old"
      "*.txt"
    repeat
      last
      move, copy, or delete
        move
        last
        the folder
        "library"
""",
        ),
        (
            "g4-direct-folder-move",
            """watch a path
  "1"
  "inbox"
  move, copy, or delete
    move
    last
    the folder
    "library"
""",
        ),
        (
            "g5-quoted-group",
            """watch a path
  "1"
  "inbox"
  repeat
    "the paths that changed"
    move, copy, or delete
      move
      last
      the folder
      "library"
""",
        ),
        (
            "g5-two-line-group",
            """watch a path
  "1"
  "inbox"
  repeat
    last
    "extra"
    move, copy, or delete
      move
      last
      the folder
      "library"
""",
        ),
        (
            "g5-stored-shadow",
            """name a value
  last
  "other.txt"
watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
""",
        ),
        (
            "g5-quoted-path",
            """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      "the path"
      the folder
      "library"
""",
        ),
    )
    for name, listing in rejects:
        work = folder / name
        work.mkdir()
        if name == "g4-direct-folder-move":
            (work / "the path").write_text("local\n")
        rejected, built = compile_rejected(work, listing, name)
        print(
            ("ok " if rejected else "FAIL "),
            name,
            None if built is None else built.returncode,
        )
        if not rejected:
            fails += 1

    g4b = "g4-direct-folder-move-nofile"
    g4b_work = folder / g4b
    g4b_work.mkdir()
    rejected, built = compile_rejected(
        g4b_work,
        """watch a path
  "1"
  "inbox"
  move, copy, or delete
    move
    last
    the folder
    "library"
""",
        g4b,
    )
    print(("ok " if rejected else "FAIL "), g4b, None if built is None else built.returncode)
    if not rejected:
        fails += 1

    quoted_name = "g5-quoted-move-folder"
    quoted_listing = """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      "move"
      last
      "the folder"
      "library"
    run a command
      "ffmpeg"
      "-i"
      last
"""
    quoted_work = folder / quoted_name
    quoted_work.mkdir()
    (quoted_work / "inbox").mkdir()
    (quoted_work / "library").mkdir()
    bindir = quoted_work / "ffmpeg-bin"
    bindir.mkdir()
    script = bindir / "ffmpeg"
    script.write_text(
        "#!/bin/sh\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    path = write_listing(quoted_work, quoted_name, quoted_listing)
    built = compile_one(quoted_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", quoted_name, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(quoted_work / quoted_name)],
            cwd=quoted_work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        time.sleep(1.2)
        (quoted_work / "inbox" / "film.mkv").write_text("film\n")
        deadline = time.time() + 10
        done = False
        while time.time() < deadline:
            if (quoted_work / "library" / "film.mkv").is_file():
                done = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        ok = done and alive and err == b"" and out == b""
        print(("ok " if ok else "FAIL "), quoted_name, done, alive, err, out)
        if not ok:
            fails += 1

    letters_name = "g5-quoted-group-letters"
    letters_listing = """watch a path
  "1"
  "inbox"
  repeat
    "the paths that changed"
    hand back a result
      last
"""
    letters_work = folder / letters_name
    letters_work.mkdir()
    (letters_work / "inbox").mkdir()
    path = write_listing(letters_work, letters_name, letters_listing)
    built = compile_one(letters_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", letters_name, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(letters_work / letters_name)],
            cwd=letters_work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(1.2)
        (letters_work / "inbox" / "film.mkv").write_text("film\n")
        deadline = time.time() + 8
        out = b""
        err = b""
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        stayed = (letters_work / "inbox" / "film.mkv").is_file()
        ok = (
            alive
            and stayed
            and err == b""
            and b"the paths that changed\n" in out
        )
        print(("ok " if ok else "FAIL "), letters_name, alive, stayed, err, out)
        if not ok:
            fails += 1

    shadow_run = "g5-stored-shadow-runtime"
    shadow_listing = """name a value
  last
  "other.txt"
watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      "arrived.txt"
"""
    shadow_work = folder / shadow_run
    shadow_work.mkdir()
    (shadow_work / "inbox").mkdir()
    (shadow_work / "other.txt").write_text("stored\n")
    path = write_listing(shadow_work, shadow_run, shadow_listing)
    built = compile_one(shadow_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", shadow_run, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(shadow_work / shadow_run)],
            cwd=shadow_work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(1.2)
        (shadow_work / "inbox" / "film.mkv").write_text("film\n")
        time.sleep(4.0)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        stayed = (shadow_work / "inbox" / "film.mkv").is_file()
        incoming = list((shadow_work / "inbox").glob("*.incoming")) + list(
            shadow_work.glob("*.incoming")
        )
        ok = alive and stayed and not incoming
        print(("ok " if ok else "FAIL "), shadow_run, alive, stayed, incoming, err, out)
        if not ok:
            fails += 1

    for cap in ("1", "2"):
        name = f"a1-at-once-{cap}"
        listing = f"""watch a path
  "1"
  "inbox"
  do several at once
    "{cap}"
    repeat
      last
      move, copy, or delete
        move
        last
        "arrived.txt"
"""
        work = folder / name
        work.mkdir()
        (work / "inbox").mkdir()
        (work / "fresh.txt").write_text("decoy\n")
        path = write_listing(work, name, listing)
        built = compile_one(work, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            fails += 1
            continue
        proc = subprocess.Popen(
            [str(work / name)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(1.2)
        (work / "inbox" / "fresh.txt").write_text("ready\n")
        deadline = time.time() + 10
        moved = False
        while time.time() < deadline:
            if (work / "arrived.txt").is_file() and not (
                work / "inbox" / "fresh.txt"
            ).exists():
                moved = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        decoy = (
            (work / "fresh.txt").read_text()
            if (work / "fresh.txt").is_file()
            else None
        )
        dest = (
            (work / "arrived.txt").read_text()
            if (work / "arrived.txt").is_file()
            else None
        )
        ok = (
            moved
            and alive
            and decoy == "decoy\n"
            and dest == "ready\n"
            and err == b""
            and out == b""
        )
        print(("ok " if ok else "FAIL "), name, moved, alive, decoy, dest, err, out)
        if not ok:
            fails += 1

    nested = "a1-at-once-inner-find"
    nested_listing = """watch a path
  "1"
  "inbox"
  do several at once
    "1"
    repeat
      last
      find files by name
        "old"
        "*.txt"
      repeat
        last
        move, copy, or delete
          move
          last
          "done/a.txt"
"""
    nested_work = folder / nested
    nested_work.mkdir()
    (nested_work / "inbox").mkdir()
    (nested_work / "old").mkdir()
    (nested_work / "done").mkdir()
    (nested_work / "old" / "a.txt").write_text("found\n")
    path = write_listing(nested_work, nested, nested_listing)
    built = compile_one(nested_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", nested, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(nested_work / nested)],
            cwd=nested_work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        time.sleep(1.2)
        (nested_work / "inbox" / "fresh.txt").write_text("ready\n")
        deadline = time.time() + 10
        moved = False
        while time.time() < deadline:
            if (nested_work / "done" / "a.txt").is_file() and not (
                nested_work / "old" / "a.txt"
            ).exists():
                moved = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        dest = (
            (nested_work / "done" / "a.txt").read_text()
            if (nested_work / "done" / "a.txt").is_file()
            else None
        )
        ok = moved and alive and dest == "found\n" and err == b"" and out == b""
        print(("ok " if ok else "FAIL "), nested, moved, alive, dest, err, out)
        if not ok:
            fails += 1

    seen_name = "a2-inbox-letters"
    seen_listing = """watch a path
  "1"
  "inbox"
  repeat
    last
    move, copy, or delete
      move
      last
      the folder
      "library"
    run a command
      "ffmpeg"
      "-i"
      last
      "the finished file"
      last
      last
"""
    seen_work = folder / seen_name
    seen_work.mkdir()
    (seen_work / "inbox").mkdir()
    (seen_work / "library").mkdir()
    seen_bin = seen_work / "ffmpeg-bin"
    seen_bin.mkdir()
    seen_script = seen_bin / "ffmpeg"
    seen_script.write_text(
        "#!/bin/sh\n"
        "printf '%s\\n' \"$@\" > seen\n"
        "exit 0\n"
    )
    seen_script.chmod(0o755)
    seen_env = os.environ.copy()
    seen_env["PATH"] = str(seen_bin) + os.pathsep + seen_env.get("PATH", "")
    path = write_listing(seen_work, seen_name, seen_listing)
    built = compile_one(seen_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", seen_name, "compile")
        fails += 1
    else:
        proc = subprocess.Popen(
            [str(seen_work / seen_name)],
            cwd=seen_work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=seen_env,
        )
        time.sleep(1.2)
        (seen_work / "inbox" / "film.mkv").write_text("film\n")
        deadline = time.time() + 10
        done = False
        while time.time() < deadline:
            if (seen_work / "library" / "film.mkv").is_file() and (
                seen_work / "seen"
            ).is_file():
                done = True
                break
            if proc.poll() is not None:
                break
            time.sleep(0.2)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        seen = (
            (seen_work / "seen").read_text()
            if (seen_work / "seen").is_file()
            else ""
        )
        ok = (
            done
            and alive
            and err == b""
            and out == b""
            and "the path\n" in seen
            and "the paths that changed\n" in seen
            and "library/film.mkv" in seen
            and "the moved file\n" not in seen
            and "the finished file\n" in seen
        )
        print(("ok " if ok else "FAIL "), seen_name, done, alive, err, out, seen)
        if not ok:
            fails += 1

    outside = "a2-outside-expands"
    outside_listing = """name a value
  word
  "hello"
run a command
  "/bin/echo"
  word
hand back a result
  last
"""
    outside_work = folder / outside
    outside_work.mkdir()
    path = write_listing(outside_work, outside, outside_listing)
    built = compile_one(outside_work, path)
    if built is None or built.returncode != 0:
        print("FAIL", outside, "compile")
        fails += 1
    else:
        ran = run_one(outside_work / outside)
        ok = (
            ran is not None
            and ran.returncode == 0
            and ran.stdout == b"hello\n"
            and ran.stderr == b""
        )
        print(
            ("ok " if ok else "FAIL "),
            outside,
            None if ran is None else ran.returncode,
            None if ran is None else ran.stdout,
            None if ran is None else ran.stderr,
        )
        if not ok:
            fails += 1
    return fails


def prove_watch_write_quiet(folder):
    """A watch write other than changed stays off the screen.

    A write of changed still shows, and D-155 still prints the page.
    """
    fails = 0
    bindir = folder / "lynx-bin-quiet"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\n"
        "cat page-now.txt\n"
        "exit 0\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    cases = (
        (
            "watch-write-secret",
            """watch a path
  "1"
  "inbox"
  write a file
    "note.txt"
    "secret"
""",
            "path",
            False,
        ),
        (
            "watch-write-changed",
            """watch a path
  "1"
  "inbox"
  write a file
    "note.txt"
    "changed"
""",
            "path",
            True,
        ),
        (
            "page-write-secret",
            """watch a page
  every 1 second
  "http://127.0.0.1:18068/page.txt"
  write a file
    "note.txt"
    "secret"
  hand back a result
    last
""",
            "page",
            False,
        ),
    )
    for name, listing, kind, shows_changed in cases:
        work = folder / name
        work.mkdir()
        if kind == "path":
            (work / "inbox").mkdir()
        else:
            (work / "page-now.txt").write_text("v1\n")
        path = write_listing(work, name, listing)
        built = compile_one(work, path)
        if built is None or built.returncode != 0:
            print("FAIL", name, "compile")
            fails += 1
            continue
        proc = subprocess.Popen(
            [str(work / name)],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env if kind == "page" else None,
        )
        time.sleep(1.3)
        if kind == "path":
            (work / "inbox" / "fresh.txt").write_text("hi\n")
            time.sleep(4.5)
        else:
            (work / "page-now.txt").write_text("v2\n")
            time.sleep(1.6)
        alive = proc.poll() is None
        out, err = stop_watch_proc(proc)
        note = work / "note.txt"
        note_text = note.read_text() if note.is_file() else None
        lines = out.decode(errors="replace").splitlines()
        if shows_changed:
            ok = (
                alive
                and err == b""
                and note_text == "changed\n"
                and "changed" in lines
                and "secret" not in lines
            )
        elif kind == "path":
            ok = (
                alive
                and err == b""
                and note_text == "secret\n"
                and out == b""
            )
        else:
            ok = (
                alive
                and err == b""
                and note_text == "secret\n"
                and "secret" not in lines
                and "v2" in lines
                and "the new text" not in lines
            )
        print(("ok " if ok else "FAIL "), name, alive, err, out, note_text)
        if not ok:
            fails += 1
    return fails


def paths(folder):
        fails = 0
        fails += prove_watch_unread(folder)
        fails += prove_watch_moves(folder)
        fails += prove_watch_inbox(folder)
        fails += prove_watch_use_case_args(folder)
        fails += prove_watch_literal_name(folder)
        fails += prove_folder_move_outside_watch(folder)
        fails += prove_watch_inbox_env(folder)
        fails += prove_watch_inner_path(folder)
        fails += prove_consensus_watch_move(folder)
        return fails


def pages(folder):
        fails = 0
        fails += prove_page_new_text(folder)
        fails += prove_watch_write_quiet(folder)
        fails += prove_page_wait_fraction(folder)
        fails += prove_page_read_limit(folder)
        fails += prove_lynx_hup(folder)
        return fails


def page_example(folder):
        fails = 0
        # The web page example. Nothing is listening at that address.
        fails += expect(
            folder, "page-example",
            """read the text of a web page
  "http://127.0.0.1:9/"
  "1"
""",
            b"",
            b"read the text of a web page could not read http://127.0.0.1:9/\n",
            1,
        )
        return fails
