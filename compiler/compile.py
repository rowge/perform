#!/usr/bin/env python3
"""Compile one Perform listing into a binary.

Asks the spelling reader, then the meaning checker, then the composer.
Every accepted tree is one plan. Clang writes the binary. The binary
carries that listing and answers -h, -t, and -a.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

_READER_DIR = Path(__file__).resolve().parent.parent / "reader"
if str(_READER_DIR) not in sys.path:
    sys.path.insert(0, str(_READER_DIR))


ROOT = Path(__file__).resolve().parent.parent
READER = ROOT / "reader" / "read.py"
CHECKER = ROOT / "reader" / "check.py"
COMPANION = Path(__file__).resolve().parent / "companion.c"

HELP = (
    "-h prints these switches and does not do the work.\n"
    "-t prints the listing and does not do the work.\n"
    "Run -a for what Perform is and where to get the compiler.\n"
).encode()

ABOUT = (
    "Perform is a programming language. A program is a listing of steps "
    "in plain words. The compiler reads that listing and writes a binary "
    "that does the work.\n"
    "\n"
    "It is made for an agent to write, instead of Python or C#. One step "
    "is one job. A person can read the same listing. The listing for this "
    "binary can be seen with the -t switch.\n"
    "\n"
    "The compiler is at the public address of this repo.\n"
    "\n"
    "✝\n"
).encode()

# Each switch spelling stores one of the three flags.
SWITCHES = (
    ("sw_h", b"-h", "seen_h"),
    ("sw_help", b"--help", "seen_h"),
    ("sw_t", b"-t", "seen_t"),
    ("sw_tree", b"--tree", "seen_t"),
    ("sw_a", b"-a", "seen_a"),
    ("sw_about", b"--about", "seen_a"),
)


_ACTIVE_PROC = [None]
_ACTIVE_PGID = [None]
_CANCEL_SIGNAL = [None]


def clear_cancel():
    _CANCEL_SIGNAL[0] = None


def signal_active_proc(signum):
    if _CANCEL_SIGNAL[0] is None:
        _CANCEL_SIGNAL[0] = signum
    pgid = _ACTIVE_PGID[0]
    if pgid is not None:
        # Always signal the owned process group even if the leader already exited:
        # a descendant may still hold stdout/stderr pipes open keeping communicate() blocked.
        try:
            os.killpg(pgid, signum)
        except ProcessLookupError:
            pass
        except OSError:
            proc = _ACTIVE_PROC[0]
            if proc is not None and proc.poll() is None:
                try:
                    proc.send_signal(signum)
                except OSError:
                    pass


def _pgid_alive(pgid):
    if pgid is None or pgid <= 0:
        return False
    try:
        os.killpg(pgid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _drain_fd_nb(fd, chunks, max_reads=4, io_errors=None):
    import errno as _errno
    reads = 0
    while fd is not None and reads < max_reads:
        try:
            data = os.read(fd, 65536)
        except OSError as exc:
            if exc.errno in (_errno.EAGAIN, _errno.EWOULDBLOCK):
                return True
            if io_errors is not None:
                io_errors.append(exc)
            return False
        if not data:
            return False
        chunks.append(data)
        reads += 1
    return True


def _write_stderr(text):
    err = sys.stderr
    if err is None or not text:
        return
    try:
        err.write(text)
    except (OSError, ValueError):
        pass


def show(result):
    # §K/§L: compiler diagnostics go once to stderr only.
    if result.stdout:
        _write_stderr(result.stdout)
    if result.stderr:
        _write_stderr(result.stderr)


def run(argv, cancel_grace_s=0.3, raw_bytes=False):
    _empty = b"" if raw_bytes else ""
    import fcntl as _fcntl
    import signal as _sig
    import time as _time
    _sigs = (_sig.SIGTERM, _sig.SIGINT, _sig.SIGHUP, _sig.SIGQUIT)
    if _CANCEL_SIGNAL[0] is not None:
        return subprocess.CompletedProcess(argv, 128 + _CANCEL_SIGNAL[0], _empty, _empty)
    orig_mask = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
    child_disp = {}
    for _s in _sigs:
        child_disp[_s] = _sig.SIG_IGN if _sig.getsignal(_s) == _sig.SIG_IGN else _sig.SIG_DFL
    proc = None
    try:
        if _CANCEL_SIGNAL[0] is not None:
            return subprocess.CompletedProcess(argv, 128 + _CANCEL_SIGNAL[0], _empty, _empty)
        def _child_preexec():
            for _s, _d in child_disp.items():
                _sig.signal(_s, _d)
            _sig.pthread_sigmask(_sig.SIG_SETMASK, orig_mask)
        try:
            proc = subprocess.Popen(
                argv,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
                preexec_fn=_child_preexec,
            )
        except FileNotFoundError:
            return None
        except OSError as exc:
            _err(f"cannot run {argv[0]}: {exc}")
            return subprocess.CompletedProcess(argv, 1, _empty, _empty)
        _ACTIVE_PROC[0] = proc
        _ACTIVE_PGID[0] = proc.pid
    finally:
        _sig.pthread_sigmask(_sig.SIG_SETMASK, orig_mask)
    out_chunks = []
    err_chunks = []
    out_fd = proc.stdout.fileno()
    err_fd = proc.stderr.fileno()
    out_open = True
    err_open = True
    io_errors = []
    kill_deadline = None
    killed_pg = False
    post_kill_deadline = None
    try:
        for _fd in (out_fd, err_fd):
            try:
                _fcntl.fcntl(_fd, _fcntl.F_SETFL, _fcntl.fcntl(_fd, _fcntl.F_GETFL) | os.O_NONBLOCK)
            except OSError as exc:
                _err(f"cannot set nonblocking pipe for {argv[0]}: {exc}")
                try:
                    os.killpg(proc.pid, _sig.SIGKILL)
                except OSError:
                    pass
                killed_pg = True
                post_kill_deadline = _time.monotonic() + 1.0
                return subprocess.CompletedProcess(argv, 1, _empty, _empty)
        while True:
            if out_open:
                out_open = _drain_fd_nb(out_fd, out_chunks, io_errors=io_errors)
            if err_open:
                err_open = _drain_fd_nb(err_fd, err_chunks, io_errors=io_errors)
            if io_errors:
                _err(f"cannot read output from {argv[0]}: {io_errors[0]}")
                try:
                    os.killpg(proc.pid, _sig.SIGKILL)
                except OSError:
                    pass
                killed_pg = True
                post_kill_deadline = _time.monotonic() + 1.0
                return subprocess.CompletedProcess(argv, 1, _empty, _empty)
            polled = proc.poll()
            if _CANCEL_SIGNAL[0] is not None:
                if polled is not None and not out_open and not err_open and not _pgid_alive(proc.pid):
                    break
                if kill_deadline is None:
                    signal_active_proc(_CANCEL_SIGNAL[0])
                    kill_deadline = _time.monotonic() + cancel_grace_s
                elif not killed_pg and _time.monotonic() >= kill_deadline:
                    killed_pg = True
                    try:
                        os.killpg(proc.pid, _sig.SIGKILL)
                    except OSError:
                        pass
                    post_kill_deadline = _time.monotonic() + 1.0
                elif killed_pg and _time.monotonic() >= post_kill_deadline:
                    break
                _time.sleep(0.02)
                continue
            if polled is not None and not out_open and not err_open:
                break
            if polled is not None:
                if out_open:
                    out_open = _drain_fd_nb(out_fd, out_chunks, io_errors=io_errors)
                if err_open:
                    err_open = _drain_fd_nb(err_fd, err_chunks, io_errors=io_errors)
                if io_errors:
                    _err(f"cannot read output from {argv[0]}: {io_errors[0]}")
                    try:
                        os.killpg(proc.pid, _sig.SIGKILL)
                    except OSError:
                        pass
                    killed_pg = True
                    post_kill_deadline = _time.monotonic() + 1.0
                    return subprocess.CompletedProcess(argv, 1, _empty, _empty)
                if not out_open and not err_open:
                    break
            _time.sleep(0.02)
    except BaseException:
        if not killed_pg and (proc.poll() is None or _pgid_alive(proc.pid)):
            try:
                os.killpg(proc.pid, _sig.SIGKILL)
            except OSError:
                pass
            killed_pg = True
            if post_kill_deadline is None:
                post_kill_deadline = _time.monotonic() + 1.0
        if proc.poll() is None and post_kill_deadline is not None:
            rem = post_kill_deadline - _time.monotonic()
            if rem > 0:
                try:
                    proc.wait(timeout=rem)
                except Exception:
                    pass
        raise
    finally:
        for _stream in (proc.stdout, proc.stderr):
            try:
                _stream.close()
            except OSError:
                pass
        if not killed_pg and (proc.poll() is None or (_CANCEL_SIGNAL[0] is not None and _pgid_alive(proc.pid))):
            try:
                os.killpg(proc.pid, _sig.SIGKILL)
            except OSError:
                pass
            killed_pg = True
            if post_kill_deadline is None:
                post_kill_deadline = _time.monotonic() + 1.0
        if proc.poll() is None and post_kill_deadline is not None:
            rem = post_kill_deadline - _time.monotonic()
            if rem > 0:
                try:
                    proc.wait(timeout=rem)
                except Exception:
                    pass
        _clear_mask = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
        try:
            _ACTIVE_PROC[0] = None
            _ACTIVE_PGID[0] = None
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, _clear_mask)
    if raw_bytes:
        out = b"".join(out_chunks)
        err = b"".join(err_chunks)
    else:
        out = b"".join(out_chunks).decode("utf-8", errors="replace")
        err = b"".join(err_chunks).decode("utf-8", errors="replace")
    if _CANCEL_SIGNAL[0] is not None:
        return subprocess.CompletedProcess(argv, 128 + _CANCEL_SIGNAL[0], out, err)
    return subprocess.CompletedProcess(argv, proc.returncode if proc.returncode is not None else 1, out, err)


def linux_triple():
    found = run(["clang", "-dumpmachine"])
    if found is None:
        _err("clang was not found")
        return None
    if _CANCEL_SIGNAL[0] is not None:
        return None
    if found.returncode != 0:
        show(found)
        return None
    triple = found.stdout.strip()
    if "linux" not in triple:
        _err(f"clang targets {triple}. The first binaries are for Linux.")
        return None
    return triple


def ir_escape(data):
    parts = []
    for byte in data:
        if 32 <= byte <= 126 and byte not in (ord("\\"), ord('"')):
            parts.append(chr(byte))
        else:
            parts.append(f"\\{byte:02X}")
    return "".join(parts)


def ir_global(name, data):
    return (
        f"@{name} = private unnamed_addr constant "
        f"[{len(data)} x i8] c\"{ir_escape(data)}\"\n"
    )


def load_compose():
    spec = importlib.util.spec_from_file_location(
        "perform_compose", Path(__file__).resolve().parent / "compose.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_reader():
    import read as module
    return module


def load_checker():
    import check as module
    return module


def ascii_digits(text):
    return text != "" and all("0" <= ch <= "9" for ch in text)


def retry_count(text):
    if not ascii_digits(text):
        return None
    value = int(text)
    if value < 1 or value > 2**63 - 1:
        return None
    return value


def whole_number(text):
    if text.startswith("-"):
        digits = text[1:]
    else:
        digits = text
    if not ascii_digits(digits):
        return None
    value = int(text)
    if value < -2**63 or value > 2**63 - 1:
        return None
    return value


def _err(message):
    _write_stderr(f"{message}\n")


def compile_bundle(listing):
    reader = load_reader()
    checker = load_checker()
    try:
        bundle = reader.read_listing_bundle(Path(listing))
    except reader.ReadError as err:
        _err(err)
        return 1, None, None
    except RecursionError:
        _err("line 1: this listing is nested too deeply.")
        return 1, None, None
    except MemoryError:
        _err("out of memory while reading the listing.")
        return 1, None, None
    except OSError as err:
        _err(f"cannot read {listing}: {err}")
        return 1, None, None
    try:
        checked_nodes, slot_names = checker.check_plan(bundle)
    except reader.ReadError as err:
        _err(err)
        return 1, None, None
    except RecursionError:
        _err("line 1: this listing is nested too deeply.")
        return 1, None, None
    except MemoryError:
        _err("out of memory while checking the listing.")
        return 1, None, None
    import registry
    tokens = dict(registry.PHRASE_STEPS)
    try:
        composed, error = load_compose().compose_steps(
            checked_nodes, tokens, slot_names=slot_names
        )
    except RecursionError:
        _err("line 1: this listing is nested too deeply.")
        return 1, None, None
    except MemoryError:
        _err("out of memory while lowering the listing.")
        return 1, None, None
    if composed:
        return 0, composed, bundle["raw_bytes"]
    _err(error or "the compiler cannot lower this tree. No binary is written.")
    return 1, None, None


def tree_lines(listing):
    status, composed, _raw = compile_bundle(listing)
    return status, composed


def result_ir(lines, label):
    parts = []
    entries = []
    for index, data in enumerate(lines):
        name = f"{label}_line_{index}"
        if data:
            parts.append(ir_global(name, data))
            entries.append(
                f"  {{ ptr, i64 }} {{ ptr @{name}, i64 {len(data)} }}"
            )
        else:
            parts.append(ir_global(name, b"\0"))
            entries.append(f"  {{ ptr, i64 }} {{ ptr @{name}, i64 0 }}")
    body = ",\n".join(entries)
    parts.append(
        f"@{label}_lines = private unnamed_addr constant "
        f"[{len(lines)} x {{ ptr, i64 }}] [\n{body}\n]\n"
    )
    return "".join(parts)


def step_labels(count):
    return [f"step_{index}" for index in range(count)]


def main_ir(help_len, about_len, listing_len, steps):
    lines = []
    add = lines.append
    add("define i32 @main(i32 %argc, ptr %argv) {")
    add("entry:")
    add("  %seen_h = alloca i32")
    add("  %seen_t = alloca i32")
    add("  %seen_a = alloca i32")
    add("  %index = alloca i32")
    add("  store i32 0, ptr %seen_h")
    add("  store i32 0, ptr %seen_t")
    add("  store i32 0, ptr %seen_a")
    add("  store i32 1, ptr %index")
    add("  br label %loop")
    add("loop:")
    add("  %cursor = load i32, ptr %index")
    add("  %past = icmp sge i32 %cursor, %argc")
    add("  br i1 %past, label %decide, label %visit")
    add("visit:")
    add("  %cursor64 = sext i32 %cursor to i64")
    add("  %slot = getelementptr ptr, ptr %argv, i64 %cursor64")
    add("  %arg = load ptr, ptr %slot")
    add("  %cmp_delim = call i32 @strcmp(ptr %arg, ptr @sw_delim)")
    add("  %is_delim = icmp eq i32 %cmp_delim, 0")
    add(f"  br i1 %is_delim, label %decide, label %try_{SWITCHES[0][0]}")
    for index, (name, _text, seen) in enumerate(SWITCHES):
        if index + 1 < len(SWITCHES):
            later = f"%try_{SWITCHES[index + 1][0]}"
        else:
            later = "%next"
        add(f"try_{name}:")
        add(f"  %cmp_{name} = call i32 @strcmp(ptr %arg, ptr @{name})")
        add(f"  %is_{name} = icmp eq i32 %cmp_{name}, 0")
        add(f"  br i1 %is_{name}, label %mark_{name}, label {later}")
        add(f"mark_{name}:")
        add(f"  %prior_{name} = load i32, ptr %{seen}")
        add(f"  %requests_{name} = add i32 %prior_{name}, 1")
        add(f"  store i32 %requests_{name}, ptr %{seen}")
        add("  br label %next")
    add("next:")
    add("  %cursor2 = load i32, ptr %index")
    add("  %step = add i32 %cursor2, 1")
    add("  store i32 %step, ptr %index")
    add("  br label %loop")
    add("decide:")
    add("  %have_h = load i32, ptr %seen_h")
    add("  %have_t = load i32, ptr %seen_t")
    add("  %have_a = load i32, ptr %seen_a")
    add("  %sum_ht = add i32 %have_h, %have_t")
    add("  %kinds = add i32 %sum_ht, %have_a")
    add("  %many = icmp sgt i32 %kinds, 1")
    add("  br i1 %many, label %print_help, label %one_h")
    add("one_h:")
    add("  %want_h = icmp eq i32 %have_h, 1")
    add("  br i1 %want_h, label %print_help, label %one_t")
    add("one_t:")
    add("  %want_t = icmp eq i32 %have_t, 1")
    add("  br i1 %want_t, label %print_tree, label %one_a")
    add("one_a:")
    add("  %want_a = icmp eq i32 %have_a, 1")
    add("  br i1 %want_a, label %print_about, label %print_nothing")
    add("print_help:")
    add(
        f"  %rc_help = call i32 @perform_write_intro(ptr @help_text, i64 {help_len})"
    )
    add("  ret i32 %rc_help")
    add("print_tree:")
    add(
        f"  %rc_tree = call i32 @perform_write_intro(ptr @listing_text, i64 {listing_len})"
    )
    add("  ret i32 %rc_tree")
    add("print_about:")
    add(
        f"  %rc_about = call i32 @perform_write_intro(ptr @about_text, i64 {about_len})"
    )
    add("  ret i32 %rc_about")
    add("print_nothing:")
    if not steps:
        add("  ret i32 0")
    else:
        labels = step_labels(len(steps))
        name, result_lines, _extra = steps[0]
        if name != "compose_program":
            add("  ret i32 1")
        else:
            label = labels[0]
            pointer = (
                f"ptr @{label}_lines" if result_lines else "ptr null"
            )
            count = len(result_lines) if result_lines else 0
            add("  %eff_argc = call i32 @perform_strip_delim(i32 %argc, ptr %argv)")
            add(
                "  call void @compose_program("
                f"{pointer}, i64 {count}, i32 %eff_argc, ptr %argv)"
            )
            add("  ret i32 0")
    add("}")
    return "\n".join(lines) + "\n"


def program_ir(triple, listing, steps):
    parts = [f'target triple = "{triple}"\n\n']
    parts.append(ir_global("help_text", HELP))
    parts.append(ir_global("about_text", ABOUT))
    parts.append(ir_global("listing_text", listing))
    for name, text, _seen in SWITCHES:
        parts.append(ir_global(name, text + b"\0"))
    parts.append(ir_global("sw_delim", b"--\0"))

    labels = step_labels(len(steps) if steps else 0)
    if steps:
        name, result_lines, _extra = steps[0]
        if name != "compose_program":
            raise RuntimeError(name)
        if result_lines:
            parts.append(result_ir(result_lines, labels[0]))
        parts.append("declare void @compose_program(ptr, i64, i32, ptr)\n")
    parts.append("\ndeclare i32 @strcmp(ptr, ptr)\n")
    parts.append("declare i32 @perform_write_intro(ptr, i64)\n")
    parts.append("declare i32 @perform_strip_delim(i32, ptr)\n")
    parts.append("\n")
    parts.append(main_ir(len(HELP), len(ABOUT), len(listing), steps))
    return "".join(parts)


_ABSENT = object()
_STALE_UNSET = object()
_STALE_ERR = object()


class _DestLockError(OSError):
    pass


class _DestLock:
    # Advisory flock on the destination's parent directory fd (§J1 pattern):
    # zero lockfiles, immune to TMPDIR split and cross-user /tmp collisions,
    # cancellable via LOCK_NB + sigpending() under SIG_BLOCK, BaseException-safe.
    # Signals set to SIG_IGN are excluded so blocked ignored signals (e.g. nohup SIGHUP)
    # never falsely cancel.
    def __init__(self, binary, allow_cancel=True, timeout_s=None):
        import fcntl as _fcntl
        import signal as _sig
        self._fcntl = _fcntl
        self._sig = _sig
        self._sigs = tuple(
            s for s in (_sig.SIGTERM, _sig.SIGINT, _sig.SIGHUP, _sig.SIGQUIT)
            if _sig.getsignal(s) != _sig.SIG_IGN
        )
        self._dir = binary.parent
        self._allow_cancel = allow_cancel
        self._timeout_s = timeout_s
        self._fd = None
        self._old_mask = None
        self.cancelled_sig = None
        self.timed_out = False

    def _release(self):
        fd = self._fd
        self._fd = None
        if fd is not None:
            try:
                self._fcntl.flock(fd, self._fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(fd)
            except OSError:
                pass
        old = self._old_mask
        self._old_mask = None
        if old is not None:
            try:
                self._sig.pthread_sigmask(self._sig.SIG_SETMASK, old)
            except OSError:
                pass

    def __enter__(self):
        import errno as _errno
        import time as _time
        if self._sigs:
            self._old_mask = self._sig.pthread_sigmask(self._sig.SIG_BLOCK, self._sigs)
        dir_fd = None
        deadline = None if self._timeout_s is None else (_time.monotonic() + self._timeout_s)
        try:
            try:
                dir_fd = os.open(str(self._dir) or ".", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
            except OSError as exc:
                raise _DestLockError(exc.errno, exc.strerror, exc.filename) from exc
            while True:
                if self._allow_cancel:
                    if _CANCEL_SIGNAL[0] is not None:
                        self.cancelled_sig = _CANCEL_SIGNAL[0]
                        os.close(dir_fd)
                        dir_fd = None
                        self._release()
                        return self
                    if self._sigs:
                        pending = self._sig.sigpending()
                        for s in self._sigs:
                            if s in pending:
                                self.cancelled_sig = s
                                os.close(dir_fd)
                                dir_fd = None
                                self._release()
                                return self
                try:
                    self._fcntl.flock(dir_fd, self._fcntl.LOCK_EX | self._fcntl.LOCK_NB)
                    self._fd = dir_fd
                    dir_fd = None
                    return self
                except OSError as exc:
                    if exc.errno in (_errno.EAGAIN, _errno.EWOULDBLOCK):
                        if deadline is not None and _time.monotonic() >= deadline:
                            self.timed_out = True
                            os.close(dir_fd)
                            dir_fd = None
                            self._release()
                            return self
                        _time.sleep(0.01)
                        continue
                    raise _DestLockError(exc.errno, exc.strerror, exc.filename) from exc
        except BaseException:
            if dir_fd is not None:
                try:
                    os.close(dir_fd)
                except OSError:
                    pass
            self._release()
            raise

    def __exit__(self, *exc):
        self._release()
        return False


def _inspect_stale_binary(binary, emit_err=True):
    import errno as _errno
    import stat as _stat
    fd = None
    try:
        lst = os.lstat(binary)
        if not _stat.S_ISREG(lst.st_mode):
            return _ABSENT
        fd = os.open(binary, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not _stat.S_ISREG(st.st_mode):
            return _ABSENT
        if os.read(fd, 4) != b"\x7fELF":
            return _ABSENT
        return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns)
    except FileNotFoundError:
        return _ABSENT
    except OSError as err:
        if err.errno in (_errno.ELOOP, _errno.ENOTDIR):
            return _ABSENT
        if emit_err:
            _err(f"cannot inspect {binary}: {err}")
        return _STALE_ERR
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _unlink_stale_locked(binary, expected_id=None):
    # Caller must already hold _DestLock on binary.parent.
    import errno as _errno
    import stat as _stat
    if expected_id is _ABSENT:
        return True
    if expected_id is _STALE_ERR:
        return False
    fd = None
    try:
        lst = os.lstat(binary)
        if not _stat.S_ISREG(lst.st_mode):
            return True
        fd = os.open(binary, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        st = os.fstat(fd)
        if not _stat.S_ISREG(st.st_mode):
            return True
        if expected_id is not None:
            if (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns) != expected_id:
                return True
        if os.read(fd, 4) != b"\x7fELF":
            return True
        cur = os.lstat(binary)
        if not _stat.S_ISREG(cur.st_mode) or (cur.st_dev, cur.st_ino) != (st.st_dev, st.st_ino):
            return True
        # Move the entry aside first, then verify the moved inode. A replacement
        # installed between the check above and the move must be put back.
        hold = Path(tempfile.mkdtemp(prefix=".pf-stale-", dir=binary.parent))
        held = hold / "binary"
        try:
            os.replace(binary, held)
            moved = os.lstat(held)
            if (moved.st_dev, moved.st_ino) != (st.st_dev, st.st_ino):
                try:
                    os.link(held, binary, follow_symlinks=False)
                except FileExistsError:
                    _err(f"cannot restore replaced {binary}: destination changed again; saved at {held}")
                    return False
                held.unlink()
                return True
            held.unlink()
        finally:
            if not held.exists() and not held.is_symlink():
                hold.rmdir()
        return True
    except FileNotFoundError:
        return True
    except OSError as err:
        if err.errno in (_errno.ELOOP, _errno.ENOTDIR):
            return True
        _err(f"cannot remove stale {binary}: {err}")
        return False
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass


def _stale_binary_id(listing, pre_id=None):
    name = Path(listing).name[: -len(".perform")]
    if name == "" or "/" in name or name in (".", ".."):
        return _ABSENT
    binary = Path.cwd() / name
    # Capture a non-blocking pre-lock identity so cancellation during the initial
    # lock wait does not lose a pre-existing stale ELF identity (§L).
    if pre_id is not None:
        pre_id[0] = _inspect_stale_binary(binary, emit_err=False)
    with _DestLock(binary, allow_cancel=True) as lock:
        if lock.cancelled_sig is not None:
            raise SystemExit(128 + lock.cancelled_sig)
        return _inspect_stale_binary(binary, emit_err=True)


def drop_stale_binary(listing, expected_id=None, timeout_s=None):
    # A failed compile must not leave the previous binary to be run.
    # Only a regular file that is already an ELF binary is removed.
    # _ABSENT means no prior ELF existed at build start -> delete nothing.
    # Uses lstat + O_NOFOLLOW | O_NONBLOCK + fstat + parent-dir flock to prevent TOCTOU / symlink / FIFO / socket issues.
    if expected_id is _ABSENT:
        return True
    if expected_id is _STALE_ERR:
        return False
    name = Path(listing).name[: -len(".perform")]
    if name == "" or "/" in name or name in (".", ".."):
        return True
    binary = Path.cwd() / name
    wait_limit = timeout_s
    if wait_limit is None and _CANCEL_SIGNAL[0] is not None:
        wait_limit = 0.5
    try:
        lock = _DestLock(binary, allow_cancel=False, timeout_s=wait_limit)
        with lock:
            if lock.timed_out:
                _err(f"cannot lock {binary.parent}: output directory is locked")
                return False
            return _unlink_stale_locked(binary, expected_id)
    except _DestLockError as err:
        _err(f"cannot lock {binary.parent}: {err}")
        return False


import hashlib
import re
import shutil
import stat as _stat

# Flags that compile companion.c. The same flags compile the generated IR,
# so the cached object and the IR object are built alike.
COMPANION_COMPILE_FLAGS = (
    # Linux hardening: optimized, stack canaries, fortified glibc calls, PIE.
    "-O2",
    "-fstack-protector-strong",
    "-D_FORTIFY_SOURCE=2",
    "-fPIE",
    "-ffunction-sections",
    "-fdata-sections",
)
COMPANION_LINK_FLAGS = (
    "-pie",
    "-Wl,-z,relro,-z,now",
    "-Wl,-z,noexecstack",
    "-Wl,--gc-sections",
)

_INCLUDE_LINE = re.compile(rb"^[ \t]*#[ \t]*include\b(.*)$")
_INCLUDE_FORM = re.compile(rb'[ \t]*([<"])([^">]*)[>"]')


def _companion_sources():
    """Return sorted (relative path, bytes) for companion.c and every local
    #include "..." it pulls in, recursively. Return None when any include
    cannot be resolved or has a form this scan does not understand, so the
    caller compiles companion.c directly instead of caching."""
    root = COMPANION.parent.resolve()
    pending = [COMPANION]
    seen = {}
    try:
        while pending:
            path = pending.pop().resolve()
            if path in seen:
                continue
            data = path.read_bytes()
            seen[path] = data
            for line in data.splitlines():
                m = _INCLUDE_LINE.match(line)
                if m is None:
                    continue
                form = _INCLUDE_FORM.fullmatch(m.group(1))
                if form is None:
                    return None
                if form.group(1) == b"<":
                    continue
                name = form.group(2).decode("utf-8")
                if not name:
                    return None
                target = path.parent / name
                if not target.is_file():
                    return None
                pending.append(target)
    except (OSError, UnicodeDecodeError):
        return None
    items = []
    for path, data in seen.items():
        try:
            rel = path.relative_to(root).as_posix()
        except ValueError:
            rel = path.as_posix()
        items.append((rel, data))
    items.sort(key=lambda item: item[0])
    return items


# Environment variables that can alter clang's header search, driver config,
# or flags when compiling companion.c. Bypass the cache whenever any is set.
_CACHE_BYPASS_ENV_VARS = (
    "CPATH",
    "C_INCLUDE_PATH",
    "CPLUS_INCLUDE_PATH",
    "OBJC_INCLUDE_PATH",
    "OBJCPLUS_INCLUDE_PATH",
    "COMPILER_PATH",
    "CCC_OVERRIDE_OPTIONS",
    "SDKROOT",
    "CLANG_CONFIG_FILE_USER_DIR",
    "CLANG_CONFIG_FILE_SYSTEM_DIR",
    "CFLAGS",
    "CPPFLAGS",
)


def _parse_make_deps(raw):
    """Parse byte output of clang -M -MT x companion.c into a sorted list of
    unique dependency file paths (bytes). Returns None if malformed."""
    colon = raw.find(b":")
    if colon < 0:
        return None
    body = raw[colon + 1:].replace(b"\\\r\n", b" ").replace(b"\\\n", b" ")
    deps = []
    cur = bytearray()
    i = 0
    n = len(body)
    while i < n:
        ch = body[i]
        if ch in (0x20, 0x09, 0x0a, 0x0d):
            if cur:
                deps.append(bytes(cur))
                cur.clear()
            i += 1
        elif ch == 0x5c and i + 1 < n and body[i + 1] in (0x20, 0x09, 0x23, 0x5c, 0x3a):
            cur.append(body[i + 1])
            i += 2
        elif ch == 0x24 and i + 1 < n and body[i + 1] == 0x24:
            cur.append(0x24)
            i += 2
        else:
            cur.append(ch)
            i += 1
    if cur:
        deps.append(bytes(cur))
    if not deps:
        return None
    return sorted(set(deps))


def _companion_deps():
    """Return sorted (path_bytes, content_bytes) for companion.c and every
    header (local and system) resolved by clang -M. Returns None on any error."""
    dep_run = run(
        ["clang", *COMPANION_COMPILE_FLAGS, "-M", "-MT", "x", str(COMPANION)],
        raw_bytes=True,
    )
    if dep_run is None or dep_run.returncode != 0 or _CANCEL_SIGNAL[0] is not None:
        return None
    dep_paths = _parse_make_deps(dep_run.stdout)
    if not dep_paths:
        return None
    items = []
    for raw_path in dep_paths:
        try:
            real = os.path.realpath(raw_path)
            with open(real, "rb") as fh:
                items.append((real, fh.read()))
        except OSError:
            return None
    items.sort(key=lambda item: item[0])
    return items


def _companion_cache_dir():
    """Return a private cache directory, or None to compile without a cache.

    PERFORM_NO_CACHE=1 (or any compiler/include override env var) turns the
    cache off. PERFORM_CACHE_DIR, when set to an absolute path, names the
    directory. Otherwise the directory is $XDG_CACHE_HOME/perform/companion,
    or ~/.cache/perform/companion. A directory that is a symlink, owned by
    another user, or writable by group or others is not used."""
    if os.environ.get("PERFORM_NO_CACHE") == "1":
        return None
    if any(os.environ.get(name) for name in _CACHE_BYPASS_ENV_VARS):
        return None
    override = os.environ.get("PERFORM_CACHE_DIR")
    if override:
        if not os.path.isabs(override):
            return None
        cache = Path(override)
    else:
        xdg = os.environ.get("XDG_CACHE_HOME")
        if xdg and os.path.isabs(xdg):
            cache = Path(xdg) / "perform" / "companion"
        else:
            home = os.path.expanduser("~")
            if not os.path.isabs(home):
                return None
            cache = Path(home) / ".cache" / "perform" / "companion"
    try:
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        st = os.lstat(cache)
    except OSError:
        return None
    if not _stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid():
        return None
    if st.st_mode & 0o022:
        return None
    if not os.access(cache, os.W_OK | os.X_OK):
        return None
    return cache


def _companion_cache_key(triple):
    clang = shutil.which("clang")
    if clang is None:
        return None
    version = run(["clang", "--version"])
    if version is None or version.returncode != 0 or _CANCEL_SIGNAL[0] is not None:
        return None
    deps = _companion_deps()
    if deps is None:
        return None
    digest = hashlib.sha256()

    def add(label, data):
        lb = os.fsencode(label) if isinstance(label, str) else label
        digest.update(lb + b"\0" + str(len(data)).encode("ascii") + b"\0")
        digest.update(data)

    add("clang", os.fsencode(os.path.realpath(clang)))
    add("clang --version", os.fsencode(version.stdout + version.stderr))
    add("target", os.fsencode(triple))
    add("flags", b"\0".join(os.fsencode(flag) for flag in (*COMPANION_COMPILE_FLAGS, "-c")))
    for path_bytes, data in deps:
        add(b"dep " + path_bytes, data)
    return digest.hexdigest()


def _cached_object_ok(path):
    """True when path is a non-empty regular file owned by us, not a symlink,
    not writable by group or others, starting with the ELF magic."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        st = os.fstat(fd)
        if (
            not _stat.S_ISREG(st.st_mode)
            or st.st_uid != os.geteuid()
            or (st.st_mode & 0o022) != 0
            or st.st_size < 4
        ):
            return False
        return os.read(fd, 4) == b"\x7fELF"
    except OSError:
        return False
    finally:
        os.close(fd)


def _build_cached_object(cache, target):
    """Compile companion.c to a unique temp file in cache, clamp mode to
    0600, then rename it to target so parallel builds only ever see a
    complete private object. Return True when target is in place."""
    import signal as _sig
    tmp_name = None
    try:
        mask = _sig.pthread_sigmask(_sig.SIG_BLOCK, (_sig.SIGTERM, _sig.SIGINT, _sig.SIGHUP, _sig.SIGQUIT))
        try:
            fd, tmp_name = tempfile.mkstemp(prefix=".companion-", suffix=".o.tmp", dir=cache)
            os.close(fd)
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, mask)
        built = run(["clang", *COMPANION_COMPILE_FLAGS, "-c", str(COMPANION), "-o", tmp_name])
        if built is None or built.returncode != 0 or _CANCEL_SIGNAL[0] is not None:
            return False
        # clang may unlink/recreate tmp_name under the caller's umask (e.g. 000),
        # so force 0600 on the final file before publishing it.
        obj_fd = os.open(tmp_name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        try:
            st = os.fstat(obj_fd)
            if not _stat.S_ISREG(st.st_mode) or st.st_uid != os.geteuid() or st.st_size < 4:
                return False
            os.fchmod(obj_fd, 0o600)
        finally:
            os.close(obj_fd)
        if not _cached_object_ok(tmp_name):
            return False
        os.replace(tmp_name, target)
        tmp_name = None
        return True
    except OSError:
        return False
    finally:
        if tmp_name is not None:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _companion_object(triple):
    """Return a cached companion.o path, building it on a miss, or None when
    the caller should compile companion.c directly."""
    try:
        cache = _companion_cache_dir()
        if cache is None:
            return None
        key = _companion_cache_key(triple)
        if key is None:
            return None
        target = cache / f"{key}.o"
        if _cached_object_ok(target):
            return target
        try:
            os.unlink(target)
        except OSError:
            pass
        if _build_cached_object(cache, target) and _cached_object_ok(target):
            return target
        return None
    except Exception:
        return None


def _drop_cached_object(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def _clang_command(ir_path, companion_input, tmp_binary):
    return [
        "clang",
        *COMPANION_COMPILE_FLAGS,
        str(ir_path),
        str(companion_input),
        *COMPANION_LINK_FLAGS,
        "-o",
        str(tmp_binary),
    ]


def write_binary(listing, binary, steps, listing_bytes=None, ir_dir=None, drop_stale=False, stale_id=_STALE_UNSET, committed=None, use_dest_lock=True, stale_dropped=None):
    import signal as _sig
    _sigs = (_sig.SIGTERM, _sig.SIGINT, _sig.SIGHUP, _sig.SIGQUIT)
    def _drop_if_standalone():
        if drop_stale and stale_dropped is None:
            drop_stale_binary(listing, stale_id)
    if drop_stale and stale_id is _STALE_UNSET:
        stale_id = _stale_binary_id(listing)
    if drop_stale and stale_id is _STALE_ERR:
        return 1
    if steps is None:
        _err("the compiler cannot lower this tree. No binary is written.")
        _drop_if_standalone()
        return 1
    triple = linux_triple()
    if triple is None:
        _drop_if_standalone()
        return 128 + _CANCEL_SIGNAL[0] if _CANCEL_SIGNAL[0] is not None else 1
    if listing_bytes is None:
        try:
            listing_bytes = Path(listing).read_bytes()
        except OSError as err:
            _err(f"cannot read {listing}: {err}")
            _drop_if_standalone()
            return 1
    ir_path = None
    tmp_binary = None
    publish_fd = None
    tmp_identity = None
    try:
        ir = program_ir(triple, listing_bytes, steps)
        _m = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
        try:
            handle = tempfile.NamedTemporaryFile(mode="w", suffix=".ll", delete=False, dir=str(ir_dir) if ir_dir is not None else None)
            ir_path = Path(handle.name)
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, _m)
        try:
            handle.write(ir)
        finally:
            handle.close()
        if _CANCEL_SIGNAL[0] is not None:
            _drop_if_standalone()
            return 128 + _CANCEL_SIGNAL[0]
        _m = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
        try:
            tmp_fd, tmp_path = tempfile.mkstemp(prefix=".pf-", dir=str(binary.parent) or ".")
            created = os.fstat(tmp_fd)
            tmp_identity = (created.st_dev, created.st_ino)
            os.close(tmp_fd)
            tmp_binary = Path(tmp_path)
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, _m)
        # Reuse a cached companion.o when one matches this compiler, these
        # flags, and the companion sources. Any cache problem compiles
        # companion.c directly, exactly as before.
        companion_obj = _companion_object(triple)
        # The linker may recreate its output. Keep its directory private and
        # its creation mask restrictive for the entire external command.
        old_mask = os.umask(0o077)
        try:
            clang = run(_clang_command(ir_path, companion_obj if companion_obj is not None else COMPANION, tmp_binary))
        finally:
            os.umask(old_mask)
        if (
            companion_obj is not None
            and clang is not None
            and clang.returncode != 0
            and _CANCEL_SIGNAL[0] is None
        ):
            # A damaged cached object must never break a build: drop it and
            # compile companion.c directly once.
            _drop_cached_object(companion_obj)
            old_mask = os.umask(0o077)
            try:
                clang = run(_clang_command(ir_path, COMPANION, tmp_binary))
            finally:
                os.umask(old_mask)
        if _CANCEL_SIGNAL[0] is not None:
            _drop_if_standalone()
            return 128 + _CANCEL_SIGNAL[0]
        if clang is None:
            _err("clang was not found")
            _drop_if_standalone()
            return 1
        if clang.returncode != 0:
            show(clang)
            _drop_if_standalone()
            return 1
        import stat as _stat
        publish_fd = os.open(tmp_binary, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        produced = os.fstat(publish_fd)
        if not _stat.S_ISREG(produced.st_mode):
            raise OSError("linker output is not a regular file")
        if (produced.st_dev, produced.st_ino) != tmp_identity:
            raise OSError("linker output changed after creation")
        tmp_identity = (produced.st_dev, produced.st_ino)
        source_mode = os.stat(listing).st_mode
        current_umask = os.umask(0o077)
        try:
            allowed = 0o700 | (0o070 if source_mode & 0o040 else 0) | (0o007 if source_mode & 0o004 else 0)
            os.fchmod(publish_fd, (0o777 & ~current_umask) & allowed)
        finally:
            os.umask(current_umask)
        def _check_output_identity():
            current = os.lstat(tmp_binary)
            if not _stat.S_ISREG(current.st_mode) or (current.st_dev, current.st_ino) != (produced.st_dev, produced.st_ino):
                raise OSError("linker output changed before publication")
        _check_output_identity()
        if use_dest_lock:
            cancel_sig_after_lock = None
            lock = _DestLock(binary, allow_cancel=True)
            with lock:
                if lock.cancelled_sig is not None:
                    cancel_sig_after_lock = lock.cancelled_sig
                elif _CANCEL_SIGNAL[0] is not None:
                    # Lock is already held: unlink stale directly without re-locking (no self-deadlock).
                    if drop_stale and (stale_dropped is None or not stale_dropped[0]):
                        _unlink_stale_locked(binary, stale_id)
                        if stale_dropped is not None:
                            stale_dropped[0] = True
                    return 128 + _CANCEL_SIGNAL[0]
                else:
                    dir_fd = lock._fd
                    tmp_name = os.path.basename(tmp_binary)
                    dst_name = os.path.basename(binary)
                    try:
                        _check_output_identity()
                        os.replace(tmp_name, dst_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
                    finally:
                        try:
                            os.unlink(tmp_name, dir_fd=dir_fd)
                        except FileNotFoundError:
                            pass
                    if committed is not None:
                        committed[0] = True
            if cancel_sig_after_lock is not None:
                if drop_stale and stale_dropped is None:
                    drop_stale_binary(listing, stale_id, timeout_s=0.5)
                return 128 + cancel_sig_after_lock
        else:
            orig_mask = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
            try:
                if _CANCEL_SIGNAL[0] is not None:
                    return 128 + _CANCEL_SIGNAL[0]
                _check_output_identity()
                os.replace(tmp_binary, binary)
                if committed is not None:
                    committed[0] = True
            finally:
                _sig.pthread_sigmask(_sig.SIG_SETMASK, orig_mask)
    except _DestLockError as err:
        _err(f"cannot lock {binary.parent}: {err}")
        _drop_if_standalone()
        return 1
    except OSError as err:
        _err(f"cannot write {binary}: {err}")
        _drop_if_standalone()
        return 1
    except BaseException:
        _drop_if_standalone()
        raise
    finally:
        _cm = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
        try:
            if publish_fd is not None:
                os.close(publish_fd)
            if tmp_binary is not None:
                try:
                    current = os.lstat(tmp_binary)
                    if tmp_identity == (current.st_dev, current.st_ino):
                        tmp_binary.unlink()
                except FileNotFoundError:
                    pass
            if ir_path is not None:
                try:
                    ir_path.unlink()
                except OSError:
                    pass
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, _cm)
    return 0


def main(argv):
    import signal as _sig
    _sigs = [_sig.SIGTERM, _sig.SIGINT, _sig.SIGHUP, _sig.SIGQUIT]
    _old_h = {}
    _got = [None]
    _in_main = [True]
    _unwinding = [False]
    _committed = [False]
    _stale_id_box = [_ABSENT]
    _stale_dropped = [False]
    def _drop_stale_once(sig_cancel=False):
        if _stale_dropped[0] or _committed[0]:
            return
        if len(argv) == 2 and argv[1].endswith(".perform"):
            _stale_dropped[0] = True
            drop_stale_binary(argv[1], _stale_id_box[0], timeout_s=0.5 if sig_cancel else None)
    def _on_build_sig(signum, _frame):
        if _committed[0]:
            return
        if _got[0] is None:
            _got[0] = signum
        signal_active_proc(signum)
        if _ACTIVE_PROC[0] is None and _in_main[0] and not _unwinding[0]:
            _unwinding[0] = True
            raise SystemExit(128 + signum)
    clear_cancel()
    for _s in _sigs:
        _prev = _sig.getsignal(_s)
        _old_h[_s] = _prev
        if _prev != _sig.SIG_IGN:
            _sig.signal(_s, _on_build_sig)
    try:
        try:
            if len(argv) == 2 and argv[1].endswith(".perform"):
                _stale_id_box[0] = _stale_binary_id(argv[1], pre_id=_stale_id_box)
                if _stale_id_box[0] is _STALE_ERR:
                    return 1
            rc = _main_inner(argv, stale_id=_stale_id_box[0], committed=_committed, stale_dropped=_stale_dropped)
        except _DestLockError as _err_lock:
            _err(f"cannot lock output directory: {_err_lock}")
            return 1
        except SystemExit:
            if _committed[0]:
                return 0
            _unwinding[0] = True
            _drop_stale_once(sig_cancel=True)
            if _got[0] is not None:
                return 128 + _got[0]
            raise
        if _committed[0]:
            return 0
        if _got[0] is not None:
            _unwinding[0] = True
            _drop_stale_once(sig_cancel=True)
            return 128 + _got[0]
        if rc != 0:
            _drop_stale_once(sig_cancel=(_CANCEL_SIGNAL[0] is not None))
        return rc
    finally:
        _unwinding[0] = True
        _in_main[0] = False
        _rm = _sig.pthread_sigmask(_sig.SIG_BLOCK, _sigs)
        try:
            clear_cancel()
            for _s, _h in _old_h.items():
                _sig.signal(_s, _h)
        finally:
            _sig.pthread_sigmask(_sig.SIG_SETMASK, _rm)


def _main_inner(argv, stale_id=_STALE_UNSET, committed=None, stale_dropped=None):
    if len(argv) != 2:
        _err("usage: compile.py <listing.perform>")
        return 2
    listing = argv[1]
    if not listing.endswith(".perform"):
        _err("the listing path ends in .perform")
        return 1
    name = Path(listing).name[: -len(".perform")]
    if not name or name in (".", ".."):
        _err("the listing path ends in .perform")
        return 1
    status, steps, raw_bytes = compile_bundle(listing)
    if status != 0:
        if stale_dropped is None:
            drop_stale_binary(listing, stale_id)
        return status
    wrote = write_binary(listing, Path.cwd() / name, steps, listing_bytes=raw_bytes, drop_stale=True, stale_id=stale_id, committed=committed, stale_dropped=stale_dropped)
    if wrote != 0 and stale_dropped is None:
        drop_stale_binary(listing, stale_id)
    return wrote

if __name__ == "__main__":
    sys.exit(main(sys.argv))
