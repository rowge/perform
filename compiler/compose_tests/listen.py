import os
import socket
import subprocess
import tempfile
import time
from pathlib import Path

from .common import compile_one, write_listing


def prove_listen_paths(folder, name, listing, port, paths):
    """Start one listen and check each path's body, in order."""
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    fails = 0
    try:
        deadline = time.time() + 5
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                ready = True
                break
            except OSError:
                time.sleep(0.05)
        if not ready:
            print("FAIL listen start", name)
            return 1
        for route, want in paths:
            sock = socket.create_connection(("127.0.0.1", port), timeout=2)
            try:
                sock.sendall(
                    b"GET " + route.encode()
                    + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
                )
                data = b""
                while True:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            finally:
                sock.close()
            status, body = _http_parts(data)
            ok = status.startswith(b"HTTP/1.1 200") and body == want
            label = name + " " + route
            print(("ok " if ok else "FAIL "), label, status, body)
            if not ok:
                print("  expected", b"HTTP/1.1 200", want)
                fails += 1
    finally:
        proc.kill()
        proc.communicate(timeout=5)
    return fails


ALLOC_PRELOAD = r"""
#define _GNU_SOURCE
#include <dlfcn.h>
#include <fcntl.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>

static atomic_long *live;
static void *(*real_malloc)(size_t);
static void *(*real_calloc)(size_t, size_t);
static void *(*real_realloc)(void *, size_t);
static void (*real_free)(void *);

static void note(long delta) {
    if (live != NULL)
        atomic_fetch_add(live, delta);
}

__attribute__((constructor))
static void init_alloc_count(void) {
    const char *path = getenv("PERFORM_LIVE_ALLOCS");
    int fd;
    real_malloc = dlsym(RTLD_NEXT, "malloc");
    real_calloc = dlsym(RTLD_NEXT, "calloc");
    real_realloc = dlsym(RTLD_NEXT, "realloc");
    real_free = dlsym(RTLD_NEXT, "free");
    if (path == NULL)
        return;
    fd = open(path, O_RDWR | O_CREAT, 0600);
    if (fd < 0)
        return;
    if (ftruncate(fd, (off_t)sizeof(atomic_long)) != 0) {
        close(fd);
        return;
    }
    live = mmap(NULL, sizeof(atomic_long), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (live == MAP_FAILED)
        live = NULL;
}

void *malloc(size_t size) {
    void *got = real_malloc(size);
    if (got != NULL)
        note(1);
    return got;
}

void *calloc(size_t count, size_t size) {
    void *got = real_calloc(count, size);
    if (got != NULL)
        note(1);
    return got;
}

void *realloc(void *ptr, size_t size) {
    void *got = real_realloc(ptr, size);
    if (ptr == NULL && got != NULL)
        note(1);
    else if (ptr != NULL && size == 0 && got == NULL)
        note(-1);
    return got;
}

void free(void *ptr) {
    if (ptr != NULL)
        note(-1);
    real_free(ptr);
}
"""


def live_allocs(path):
    data = path.read_bytes()
    if len(data) < 8:
        return None
    return int.from_bytes(data[:8], "little", signed=True)


def http_get_path(port, path):
    sock = socket.create_connection(("127.0.0.1", port), timeout=2)
    try:
        sock.sendall(
            b"GET " + path.encode() + b" HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        )
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    head, _, body = data.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0]
    length = None
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1].strip())
    if length is not None:
        body = body[:length]
    return status, body


def prove_math_listen_allocs(folder):
    """NC-1. Repeated listen math replies keep a flat live allocation count."""
    fails = 0
    work = folder / "math-listen-allocs"
    work.mkdir()
    source = work / "alloc_count.c"
    preload = work / "alloc_count.so"
    counts = work / "live-allocs"
    source.write_text(ALLOC_PRELOAD)
    built = subprocess.run(
        ["gcc", "-shared", "-fPIC", "-o", str(preload), str(source), "-ldl"],
        capture_output=True,
        timeout=30,
    )
    if built.returncode != 0:
        print("FAIL math-listen-allocs preload")
        print(built.stderr.decode()[-400:])
        return 1
    listing = """listen for HTTP
  "18131"
  GET
  "/health"
  hand back a result
    "ok"
  GET
  "/add"
  math
    "2"
    "3"
    add
  GET
  "/nested"
  math
    math
      "1"
      "1"
      add
    "3"
    add
  GET
  "/bad"
  math
    "no"
    "3"
    add
"""
    path = write_listing(work, "math-listen-allocs", listing)
    compiled = compile_one(work, path)
    if compiled is None or compiled.returncode != 0:
        print("FAIL compile math-listen-allocs")
        if compiled is not None:
            text = compiled.stdout.decode()[-400:] + compiled.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    counts.write_bytes(b"\0" * 8)
    env = os.environ.copy()
    env["LD_PRELOAD"] = str(preload)
    env["PERFORM_LIVE_ALLOCS"] = str(counts)
    proc = subprocess.Popen(
        [str(work / "math-listen-allocs")],
        cwd=work,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    samples = []
    try:
        deadline = time.time() + 5
        ready = False
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                status, body = http_get_path(18131, "/health")
                if status.startswith(b"HTTP/1.1 200") and body == b"ok\n":
                    ready = True
                    break
            except OSError:
                time.sleep(0.05)
        if not ready:
            print("FAIL math-listen-allocs listen")
            return 1

        def batch(n):
            for _ in range(n):
                for route, want_status, want_body in (
                    ("/health", b"HTTP/1.1 200", b"ok\n"),
                    ("/add", b"HTTP/1.1 200", b"5\n"),
                    ("/nested", b"HTTP/1.1 200", b"5\n"),
                    ("/bad", b"HTTP/1.1 500", b"math could not use no\n"),
                ):
                    status, body = http_get_path(18131, route)
                    if not status.startswith(want_status) or body != want_body:
                        raise RuntimeError(
                            "reply " + route + " " + repr(status) + " " + repr(body)
                        )

        batch(8)
        samples.append(live_allocs(counts))
        batch(24)
        samples.append(live_allocs(counts))
        batch(24)
        samples.append(live_allocs(counts))
    except (OSError, RuntimeError) as err:
        print("FAIL math-listen-allocs", err)
        fails += 1
    finally:
        proc.kill()
        proc.communicate(timeout=5)
    if fails:
        return fails
    if None in samples or samples[1] != samples[0] or samples[2] != samples[0]:
        print("FAIL math-listen-allocs", samples)
        return 1
    print("ok math-listen-allocs", samples)
    return 0


def prove_listen_marker(folder, name, listing, port, status, marker, err):
    (folder / "marker.txt").write_text("")
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    got_status = b""
    loopback = False
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                got_status, _got_body = http_get(port)
                loopback = _listen_bind_loopback(proc.pid, port)
                break
            except OSError:
                time.sleep(0.05)
    finally:
        proc.kill()
        _out, got_err = proc.communicate(timeout=5)
    got_marker = (folder / "marker.txt").read_bytes()
    ok = (
        got_status.startswith(status)
        and got_marker == marker
        and got_err == err
        and loopback
    )
    print(("ok " if ok else "FAIL "), name, got_status, got_marker, got_err)
    if not ok:
        print("  expected", status, marker, err)
        return 1
    return 0


def http_get(port):
    sock = socket.create_connection(("127.0.0.1", port), timeout=2)
    try:
        sock.sendall(
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
        )
        data = b""
        while True:
            chunk = sock.recv(4096)
            if not chunk:
                break
            data += chunk
    finally:
        sock.close()
    head, _, body = data.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0]
    length = None
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1].strip())
    if length is not None:
        body = body[:length]
    return status, body


def _listen_bind_loopback(pid, port):
    """D378. The listen socket for this pid is 127.0.0.1, not 0.0.0.0."""
    inodes = set()
    fd_dir = Path(f"/proc/{pid}/fd")
    try:
        for entry in fd_dir.iterdir():
            try:
                target = os.readlink(entry)
            except OSError:
                continue
            if target.startswith("socket:[") and target.endswith("]"):
                inodes.add(target[8:-1])
    except OSError:
        return False
    want_port = f"{port:04X}"
    try:
        lines = Path("/proc/net/tcp").read_text(encoding="ascii").splitlines()
    except OSError:
        return False
    found = False
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 10:
            continue
        local, inode = parts[1], parts[9]
        if inode not in inodes or ":" not in local:
            continue
        addr, got_port = local.split(":", 1)
        if got_port.upper() != want_port:
            continue
        found = True
        if addr.upper() != "0100007F":
            return False
    return found


def prove_listen(folder, name, listing, port, status, body, err):
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    got_status = b""
    got_body = b""
    loopback = False
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                got_status, got_body = http_get(port)
                loopback = _listen_bind_loopback(proc.pid, port)
                break
            except OSError:
                time.sleep(0.05)
    finally:
        proc.kill()
        out, got_err = proc.communicate(timeout=5)
    ok = (
        got_status.startswith(status)
        and got_body == body
        and got_err == err
        and loopback
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        got_status,
        got_body,
        got_err,
        "loopback" if loopback else "not-loopback",
    )
    if not ok:
        print("  expected", status, body, err, "loopback")
        return 1
    return 0


def _http_parts(data):
    head, _, body = data.partition(b"\r\n\r\n")
    status = head.split(b"\r\n", 1)[0] if head else b""
    length = None
    for line in head.split(b"\r\n"):
        if line.lower().startswith(b"content-length:"):
            try:
                length = int(line.split(b":", 1)[1].strip())
            except ValueError:
                length = None
    if length is not None:
        body = body[:length]
    return status, body


def prove_listen_stall(folder):
    """A client that never finishes its request must not hold the listen.

    The first connection sends part of a request and stays open. The
    read limit on that connection is 5 seconds. A later complete request
    still gets the reply. The listen keeps going.
    """
    name = "listen-stall"
    port = 18090
    path = write_listing(
        folder,
        name,
        """listen for HTTP
  "18090"
  GET
  "/health"
  hand back a result
    "ok"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    slow = None
    later = None
    got_status = b""
    got_body = b""
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                slow = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                time.sleep(0.05)
        if slow is None:
            print("FAIL", name, "did not accept")
            return 1
        slow.settimeout(2)
        slow.sendall(b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n")
        time.sleep(0.5)
        later = socket.create_connection(("127.0.0.1", port), timeout=2)
        later.settimeout(12)
        later.sendall(
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n"
        )
        data = b""
        while True:
            chunk = later.recv(4096)
            if not chunk:
                break
            data += chunk
        got_status, got_body = _http_parts(data)
    except (OSError, socket.timeout) as exc:
        print("FAIL", name, type(exc).__name__, exc)
        return 1
    finally:
        for sock in (slow, later):
            if sock is not None:
                sock.close()
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)
    ok = got_status.startswith(b"HTTP/1.1 200") and got_body == b"ok\n"
    print(("ok " if ok else "FAIL "), name, got_status, got_body)
    if not ok:
        print("  expected", b"HTTP/1.1 200", b"ok\n")
        return 1
    return 0


def prove_listen_drip(folder):
    """A slow drip must not hold the listen past 5 seconds.

    The first connection sends one byte a second, for longer than the
    5 second limit. A byte does not start that limit again. A second
    client sends a whole request and still gets the reply.
    """
    name = "listen-drip"
    port = 18091
    path = write_listing(
        folder,
        name,
        """listen for HTTP
  "18091"
  GET
  "/health"
  hand back a result
    "ok"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    slow = None
    later = None
    got_status = b""
    got_body = b""
    elapsed = 0.0
    try:
        deadline = time.time() + 5
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                slow = socket.create_connection(("127.0.0.1", port), timeout=1)
                break
            except OSError:
                time.sleep(0.05)
        if slow is None:
            print("FAIL", name, "did not accept")
            return 1
        slow.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        slow.settimeout(2)
        for _ in range(7):
            try:
                slow.sendall(b"X")
            except OSError:
                break
            time.sleep(1)
        started = time.monotonic()
        later = socket.create_connection(("127.0.0.1", port), timeout=2)
        later.settimeout(2)
        later.sendall(
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n"
        )
        data = b""
        while True:
            chunk = later.recv(4096)
            if not chunk:
                break
            data += chunk
        elapsed = time.monotonic() - started
        got_status, got_body = _http_parts(data)
    except (OSError, socket.timeout) as exc:
        print("FAIL", name, type(exc).__name__, exc)
        return 1
    finally:
        for sock in (slow, later):
            if sock is not None:
                sock.close()
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)
    ok = (
        got_status.startswith(b"HTTP/1.1 200")
        and got_body == b"ok\n"
        and elapsed < 3
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        got_status,
        got_body,
        f"elapsed {elapsed:.3f}",
    )
    if not ok:
        print("  expected", b"HTTP/1.1 200", b"ok\n", "elapsed < 3")
        return 1
    return 0


def prove_listen_send_stall(folder):
    """A client that never reads the reply must not hold the listen.

    The reply is larger than the kernel send buffer, so a write cannot
    finish while nobody reads. The first client sends a whole request
    and does not read. The reply has 5 seconds. That client is dropped
    with a short reply or a reset. A later client still gets the reply,
    and the listen is still running.
    """
    name = "listen-send-stall"
    port = 18092
    try:
        tcp_wmem_max = int(
            Path("/proc/sys/net/ipv4/tcp_wmem").read_text().split()[2]
        )
    except (OSError, IndexError, ValueError):
        tcp_wmem_max = 4 * 1024 * 1024
    payload = b"x" * max(5 * 1024 * 1024, tcp_wmem_max + 2 * 1024 * 1024)
    path = write_listing(
        folder,
        name,
        "listen for HTTP\n"
        '  "18092"\n'
        "  GET\n"
        '  "/health"\n'
        "  hand back a result\n"
        '    "' + payload.decode("ascii") + '"\n',
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            text = built.stdout.decode()[-400:] + built.stderr.decode()[-400:]
            if text:
                print(text)
        return 1
    proc = subprocess.Popen(
        [str(folder / name)],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    slow = None
    later = None
    got_status = b""
    got_body = b""
    elapsed = 0.0
    alive = False
    slow_got = b""
    slow_reset = False
    dropped = False
    try:
        deadline = time.time() + 8
        while time.time() < deadline:
            if proc.poll() is not None:
                break
            try:
                slow = socket.socket()
                slow.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 2048)
                slow.settimeout(2)
                slow.connect(("127.0.0.1", port))
                break
            except OSError:
                if slow is not None:
                    slow.close()
                slow = None
                time.sleep(0.05)
        if slow is None:
            print("FAIL", name, "did not accept")
            return 1
        slow.sendall(
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n"
        )
        time.sleep(0.5)
        started = time.monotonic()
        later = socket.create_connection(("127.0.0.1", port), timeout=2)
        later.settimeout(12)
        later.sendall(
            b"GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n"
            b"Connection: close\r\n\r\n"
        )
        data = b""
        while True:
            chunk = later.recv(65536)
            if not chunk:
                break
            data += chunk
        elapsed = time.monotonic() - started
        got_status, got_body = _http_parts(data)
        alive = proc.poll() is None
        full_reply = len(data)
        try:
            slow.settimeout(2)
            while len(slow_got) < full_reply:
                chunk = slow.recv(65536)
                if not chunk:
                    break
                slow_got += chunk
        except (ConnectionResetError, BrokenPipeError):
            slow_reset = True
        except socket.timeout:
            pass
        dropped = slow_reset or len(slow_got) < full_reply
    except (OSError, socket.timeout) as exc:
        print("FAIL", name, type(exc).__name__, exc)
        return 1
    finally:
        for sock in (slow, later):
            if sock is not None:
                sock.close()
        if proc.poll() is None:
            proc.kill()
        proc.communicate(timeout=5)
    ok = (
        got_status.startswith(b"HTTP/1.1 200")
        and got_body == payload + b"\n"
        and elapsed < 10
        and alive
        and dropped
    )
    print(
        ("ok " if ok else "FAIL "),
        name,
        got_status,
        len(got_body),
        f"elapsed {elapsed:.3f}",
        "alive" if alive else "stopped",
        "reset" if slow_reset else f"slow {len(slow_got)}",
    )
    if not ok:
        print(
            "  expected",
            b"HTTP/1.1 200",
            len(payload) + 1,
            "elapsed < 10",
            "alive",
            "dropped",
        )
        return 1
    return 0


def listen_nested_proof():
    """One request, then the listen is stopped. Not part of the sweep.

    A fail that is the reply is the 500 body. A fail inside a nested
    block is a line on standard error and the reply stays 200. A missing
    read follows that same rule. A choose that handles the missing read
    takes the missed path, and that reason is a line on standard error.
    """
    fails = 0
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        fails += prove_listen(
            folder,
            "listen-nested-fail",
            """listen for HTTP
  "18083"
  GET
  "/health"
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      run a command
        "/bin/true"
      fail with a short message
        "boom"
    run a command
      "/bin/echo"
      "ok"
""",
            18083,
            b"HTTP/1.1 200",
            b"ok\n",
            b"boom\n",
        )
        fails += prove_listen(
            folder,
            "listen-reply-fail",
            """listen for HTTP
  "18084"
  GET
  "/health"
  do several in order and stop at the first failure
    run a command
      "/bin/true"
    fail with a short message
      "boom"
""",
            18084,
            b"HTTP/1.1 500",
            b"boom\n",
            b"",
        )
        nested_read = (
            b"read a file could not read missing-listen-nested.txt\n"
        )
        fails += prove_listen(
            folder,
            "listen-nested-read",
            """listen for HTTP
  "18087"
  GET
  "/health"
  do several in order and stop at the first failure
    do several in order and stop at the first failure
      read a file
        "missing-listen-nested.txt"
    hand back a result
      "ok"
""",
            18087,
            b"HTTP/1.1 200",
            b"ok\n",
            nested_read,
        )
        fails += prove_listen(
            folder,
            "listen-reply-read",
            """listen for HTTP
  "18088"
  GET
  "/health"
  read a file
    "missing-listen-reply.txt"
""",
            18088,
            b"HTTP/1.1 500",
            b"read a file could not read missing-listen-reply.txt\n",
            b"",
        )
        fails += prove_listen(
            folder,
            "listen-choose-read",
            """listen for HTTP
  "18089"
  GET
  "/health"
  choose
    read a file
      "missing-listen-choose.txt"
    ---
    hand back a result
      "no"
    ---
    hand back a result
      "ok"
""",
            18089,
            b"HTTP/1.1 200",
            b"ok\n",
            b"read a file could not read missing-listen-choose.txt\n",
        )
    return fails


def allocations(folder):
    fails = 0
    fails += prove_math_listen_allocs(folder)
    return fails


def stalls(folder):
    fails = 0
    fails += prove_listen_stall(folder)
    fails += prove_listen_drip(folder)
    fails += prove_listen_send_stall(folder)
    return fails
