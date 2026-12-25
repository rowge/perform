import io
import os
import shutil
import subprocess
import tempfile
import time
from contextlib import redirect_stdout
from pathlib import Path

import compile as compiler  # noqa: E402

from .common import ROOT, compile_one, expect, note_skip, write_listing


def _run_with_path(folder, name, listing, path_value, timeout=15):
    path = write_listing(folder, name, listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL compile", name)
        if built is not None:
            print(built.stderr.decode()[-400:])
        return None
    env = os.environ.copy()
    env["PATH"] = path_value
    try:
        return subprocess.run(
            [str(folder / name)],
            cwd=folder,
            capture_output=True,
            timeout=timeout,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL run timeout", name)
        return None


def prove_download_missing_curl(folder):
    """D376. A missing curl is its own download reason."""
    empty = folder / "no-curl-bin"
    empty.mkdir(exist_ok=True)
    ran = _run_with_path(
        folder,
        "download-missing-curl",
        """download to a file
  "http://127.0.0.1:9/x"
  "missing-curl.bin"
  "1"
""",
        str(empty),
    )
    if ran is None:
        return 1
    left = (folder / "missing-curl.bin").exists()
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"download to a file could not find curl\n"
        and not left
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-missing-curl",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        left,
    )
    return 0 if ok else 1


def prove_http_missing_curl(folder):
    """D376. A missing curl is its own HTTP reason."""
    empty = folder / "no-curl-bin"
    empty.mkdir(exist_ok=True)
    ran = _run_with_path(
        folder,
        "http-missing-curl",
        """HTTP request
  GET
  "http://127.0.0.1:9/"
  "1"
""",
        str(empty),
    )
    if ran is None:
        return 1
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"HTTP request could not find curl\n"
    )
    print(
        ("ok " if ok else "FAIL "),
        "http-missing-curl",
        ran.returncode,
        ran.stdout,
        ran.stderr,
    )
    return 0 if ok else 1


def prove_mail_missing_curl(folder):
    """D376. A missing curl is its own mail reason."""
    empty = folder / "no-curl-bin"
    empty.mkdir(exist_ok=True)
    (folder / "mail-missing-secret.txt").write_bytes(b"mail-secret-zz\n")
    ran = _run_with_path(
        folder,
        "mail-missing-curl",
        """read a file
  "mail-missing-secret.txt"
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
        str(empty),
    )
    if ran is None:
        return 1
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"send mail could not find curl\n"
    )
    print(
        ("ok " if ok else "FAIL "),
        "mail-missing-curl",
        ran.returncode,
        ran.stdout,
        ran.stderr,
    )
    return 0 if ok else 1


def prove_download_missing_curl_caught(folder):
    """D376. A missing curl as a choose test takes the missed path.

    After commit 6 this writes the missing-curl line. In this commit
    the missed path still runs and the process does not treat the test
    as an uncaught failure.
    """
    empty = folder / "no-curl-bin"
    empty.mkdir(exist_ok=True)
    ran = _run_with_path(
        folder,
        "download-missing-curl-caught",
        """choose
  download to a file
    "http://127.0.0.1:9/x"
    "caught-curl.bin"
    "1"
  ---
  hand back a result
    "held"
  ---
  hand back a result
    "missed"
""",
        str(empty),
    )
    if ran is None:
        return 1
    left = (folder / "caught-curl.bin").exists()
    ok = (
        ran.returncode == 0
        and ran.stdout == b"missed\n"
        and ran.stderr == b"download to a file could not find curl\n"
        and not left
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-missing-curl-caught",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        left,
    )
    return 0 if ok else 1


def prove_download_curl_nonzero(folder):
    """D376. A found curl that exits nonzero still says could not reach."""
    bindir = folder / "curl-bin-nonzero"
    _curl_stand_in(bindir, "exit 1\n")
    env_path = str(bindir) + os.pathsep + os.environ.get("PATH", "")
    ran = _run_with_path(
        folder,
        "download-curl-nonzero",
        """download to a file
  "http://127.0.0.1:9/x"
  "nonzero.bin"
  "1"
""",
        env_path,
    )
    if ran is None:
        return 1
    left = (folder / "nonzero.bin").exists()
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"download to a file could not reach http://127.0.0.1:9/x\n"
        and not left
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-curl-nonzero",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        left,
    )
    return 0 if ok else 1


def prove_d376(folder):
    """D376. Missing curl, a caught missing curl, and a nonzero curl."""
    fails = 0
    fails += prove_download_missing_curl(folder)
    fails += prove_http_missing_curl(folder)
    fails += prove_mail_missing_curl(folder)
    fails += prove_download_missing_curl_caught(folder)
    fails += prove_download_curl_nonzero(folder)
    return fails


def _download_listing(dest):
    return f"""download to a file
  "http://127.0.0.1:9/x"
  "{dest}"
  "1"
"""


def _temps_in(folder):
    return sorted(
        path.name for path in folder.iterdir()
        if path.name.startswith(".perform-dl")
    )


def prove_download_keeps_existing_partial(folder):
    """D377. A failed download leaves an existing file as it was."""
    bindir = folder / "curl-bin-partial"
    ready = folder / "partial-ready"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf prefix > \"$out\"\n"
        f"printf ready > \"{ready}\"\n"
        "sleep 2\n"
        "exit 1\n",
    )
    dest = folder / "kept.bin"
    dest.write_bytes(b"original-bytes\n")
    dest.chmod(0o640)
    path = write_listing(folder, "download-keeps-existing", _download_listing("kept.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-keeps-existing compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    proc = subprocess.Popen(
        [str(folder / "download-keeps-existing")],
        cwd=folder,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    saw_original = False
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if ready.is_file():
            saw_original = dest.read_bytes() == b"original-bytes\n"
            break
        if proc.poll() is not None:
            break
        time.sleep(0.05)
    try:
        stdout, stderr = proc.communicate(timeout=8)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        print("FAIL download-keeps-existing timed out")
        return 1
    mode = dest.stat().st_mode & 0o777
    leftover = _temps_in(folder)
    ok = (
        saw_original
        and proc.returncode == 1
        and stdout == b""
        and stderr == b"download to a file could not reach http://127.0.0.1:9/x\n"
        and dest.read_bytes() == b"original-bytes\n"
        and mode == 0o640
        and leftover == []
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-keeps-existing",
        proc.returncode,
        stdout,
        stderr,
        dest.read_bytes(),
        oct(mode),
        leftover,
        saw_original,
    )
    return 0 if ok else 1


def prove_download_new_mode(folder):
    """D377. A new download file gets 0666 with the umask removed."""
    bindir = folder / "curl-bin-new-mode"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf new > \"$out\"\n"
        "exit 0\n",
    )
    path = write_listing(folder, "download-new-mode", _download_listing("fresh.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-new-mode compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")

    def set_umask():
        os.umask(0o027)

    try:
        ran = subprocess.run(
            [str(folder / "download-new-mode")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
            preexec_fn=set_umask,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-new-mode timed out")
        return 1
    dest = folder / "fresh.bin"
    mode = dest.stat().st_mode & 0o777 if dest.is_file() else None
    body = dest.read_bytes() if dest.is_file() else b""
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and body == b"new"
        and mode == (0o666 & ~0o027)
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-new-mode",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        body,
        None if mode is None else oct(mode),
    )
    return 0 if ok else 1


def prove_download_keeps_mode(folder):
    """D377. Refreshing a regular file keeps its ordinary mode."""
    bindir = folder / "curl-bin-keep-mode"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf refreshed > \"$out\"\n"
        "exit 0\n",
    )
    dest = folder / "mode.bin"
    dest.write_bytes(b"old\n")
    dest.chmod(0o640)
    path = write_listing(folder, "download-keeps-mode", _download_listing("mode.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-keeps-mode compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "download-keeps-mode")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-keeps-mode timed out")
        return 1
    mode = dest.stat().st_mode & 0o777
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and dest.read_bytes() == b"refreshed"
        and mode == 0o640
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-keeps-mode",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.read_bytes(),
        oct(mode),
    )
    return 0 if ok else 1


def prove_download_drops_setuid(folder):
    """D377. A refreshed regular file does not keep setuid."""
    bindir = folder / "curl-bin-setuid"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf plain > \"$out\"\n"
        "exit 0\n",
    )
    dest = folder / "setuid.bin"
    dest.write_bytes(b"old\n")
    dest.chmod(0o4755)
    path = write_listing(folder, "download-drops-setuid", _download_listing("setuid.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-drops-setuid compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "download-drops-setuid")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-drops-setuid timed out")
        return 1
    mode = dest.stat().st_mode & 0o7777
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and dest.read_bytes() == b"plain"
        and mode == 0o755
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-drops-setuid",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.read_bytes(),
        oct(mode),
    )
    return 0 if ok else 1


def prove_download_symlink(folder):
    """D377. A symlink destination writes through and the symlink stays."""
    bindir = folder / "curl-bin-symlink"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf linked > \"$out\"\n"
        "exit 0\n",
    )
    target = folder / "target.bin"
    target.write_bytes(b"old\n")
    dest = folder / "link.bin"
    dest.symlink_to("target.bin")
    path = write_listing(folder, "download-symlink", _download_listing("link.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-symlink compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "download-symlink")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-symlink timed out")
        return 1
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and dest.is_symlink()
        and target.read_bytes() == b"linked"
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-symlink",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.is_symlink(),
        target.read_bytes() if target.is_file() else b"",
    )
    return 0 if ok else 1


def prove_download_symlink_fifo(folder):
    """D377. A symlink to a FIFO fails and both stay."""
    bindir = folder / "curl-bin-symlink-fifo"
    _curl_stand_in(bindir, "exit 0\n")
    fifo = folder / "pipe.fifo"
    os.mkfifo(fifo)
    dest = folder / "fifo-link.bin"
    dest.symlink_to("pipe.fifo")
    path = write_listing(folder, "download-symlink-fifo", _download_listing("fifo-link.bin"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-symlink-fifo compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "download-symlink-fifo")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-symlink-fifo timed out")
        return 1
    leftover = _temps_in(folder)
    ok = (
        ran.returncode == 1
        and dest.is_symlink()
        and fifo.is_fifo()
        and leftover == []
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-symlink-fifo",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.is_symlink(),
        fifo.is_fifo(),
        leftover,
    )
    return 0 if ok else 1


def prove_download_rename_fails(folder):
    """D377. A directory destination stays a directory when rename fails."""
    bindir = folder / "curl-bin-rename"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf dir > \"$out\"\n"
        "exit 0\n",
    )
    dest = folder / "as-dir"
    dest.mkdir()
    path = write_listing(folder, "download-rename-fails", _download_listing("as-dir"))
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-rename-fails compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    try:
        ran = subprocess.run(
            [str(folder / "download-rename-fails")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-rename-fails timed out")
        return 1
    leftover = _temps_in(folder)
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"download to a file could not reach http://127.0.0.1:9/x\n"
        and dest.is_dir()
        and leftover == []
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-rename-fails",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.is_dir(),
        leftover,
    )
    return 0 if ok else 1


def prove_d377(folder):
    """D377. Download writes a temp, then renames."""
    fails = 0
    fails += prove_download_keeps_existing_partial(folder)
    fails += prove_download_new_mode(folder)
    fails += prove_download_keeps_mode(folder)
    fails += prove_download_drops_setuid(folder)
    fails += prove_download_symlink(folder)
    fails += prove_download_symlink_fifo(folder)
    fails += prove_download_rename_fails(folder)
    fails += prove_download_temp_name_too_long(folder)
    return fails


def _dir_prefix(base, prefix_len):
    """A real nested directory whose path plus trailing slash is prefix_len."""
    current = Path(base).resolve()
    current.mkdir(parents=True, exist_ok=True)
    target = prefix_len - 1
    if len(str(current)) > target:
        raise RuntimeError("base path is already too long")
    while len(str(current)) < target:
        remain = target - len(str(current))
        take = min(200, remain - 1)
        leftover = remain - 1 - take
        if leftover == 1 and take > 1:
            take -= 1
        if take < 1:
            raise RuntimeError("cannot pad directory prefix")
        current = current / ("d" * take)
        current.mkdir()
    if len(str(current)) + 1 != prefix_len:
        raise RuntimeError("directory prefix length mismatch")
    return current


def _gcc_asan_missing():
    if shutil.which("gcc") is None:
        return "gcc"
    with tempfile.TemporaryDirectory(prefix="perform-asan-probe-") as raw:
        src = Path(raw) / "probe.c"
        exe = Path(raw) / "probe"
        src.write_text("int main(void) { return 0; }\n")
        built = subprocess.run(
            ["gcc", "-fsanitize=address", str(src), "-o", str(exe)],
            capture_output=True,
        )
        if built.returncode != 0:
            return "asan"
        ran = subprocess.run(
            [str(exe)],
            capture_output=True,
            env={**os.environ, "ASAN_OPTIONS": "detect_leaks=0"},
        )
        if ran.returncode != 0:
            return "asan"
    return None


def _compile_asan(folder, listing, binary):
    triple = compiler.linux_triple()
    if triple is None:
        return False
    held = io.StringIO()
    with redirect_stdout(held):
        status, steps = compiler.tree_lines(str(listing))
    if status != 0 or steps is None:
        return False
    ir_path = folder / "download-temp-asan.ll"
    ir_obj = folder / "download-temp-asan-ir.o"
    c_obj = folder / "download-temp-asan-c.o"
    ir_path.write_text(
        compiler.program_ir(triple, listing.read_bytes(), steps)
    )
    clang = subprocess.run(
        ["clang", "-c", str(ir_path), "-o", str(ir_obj)],
        capture_output=True,
    )
    gcc_c = subprocess.run(
        [
            "gcc", "-fsanitize=address", "-c",
            str(ROOT / "compiler" / "companion.c"),
            "-o", str(c_obj),
        ],
        capture_output=True,
    )
    gcc_l = subprocess.run(
        [
            "gcc", "-fsanitize=address",
            str(ir_obj), str(c_obj), "-o", str(binary),
        ],
        capture_output=True,
    )
    return clang.returncode == 0 and gcc_c.returncode == 0 and gcc_l.returncode == 0


def prove_download_temp_name_too_long(folder):
    """D377. A directory prefix of PATH_MAX-17 must not overflow the temp name."""
    path_max = os.pathconf("/", "PC_PATH_MAX")
    bindir = folder / "curl-bin-temp-name"
    marker = folder / "curl-temp-name-marker"
    _curl_stand_in(
        bindir,
        f"printf started > \"{marker}\"\n"
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf downloaded > \"$out\"\n"
        "exit 0\n",
    )
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    fails = 0

    long_dir = _dir_prefix(folder / "dl-too-long", path_max - 17)
    dest = long_dir / "got.bin"
    dest.write_bytes(b"original-bytes\n")
    listing = _download_listing(str(dest))
    path = write_listing(folder, "download-temp-name-too-long", listing)
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-temp-name-too-long compile")
        return 1
    try:
        ran = subprocess.run(
            [str(folder / "download-temp-name-too-long")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-temp-name-too-long timed out")
        return 1
    leftover = sorted(
        item.name for item in long_dir.iterdir()
        if item.name.startswith(".perform-dl")
    )
    want_err = (
        b"download to a file could not reach http://127.0.0.1:9/x\n"
        if shutil.which("curl", path=env["PATH"])
        else b"download to a file could not find curl\n"
    )
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == want_err
        and not marker.exists()
        and dest.read_bytes() == b"original-bytes\n"
        and leftover == []
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-temp-name-too-long",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        dest.read_bytes(),
        leftover,
        marker.exists(),
    )
    if not ok:
        fails += 1

    ok_dir = _dir_prefix(folder / "dl-fits", path_max - 18)
    ok_dest = ok_dir / "got.bin"
    ok_listing = _download_listing(str(ok_dest))
    ok_path = write_listing(folder, "download-temp-name-fits", ok_listing)
    ok_built = compile_one(folder, ok_path)
    if ok_built is None or ok_built.returncode != 0:
        print("FAIL download-temp-name-fits compile")
        return fails + 1
    if marker.exists():
        marker.unlink()
    try:
        ok_ran = subprocess.run(
            [str(folder / "download-temp-name-fits")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-temp-name-fits timed out")
        return fails + 1
    ok_body = ok_dest.read_bytes() if ok_dest.is_file() else None
    ok_fit = (
        ok_ran.returncode == 0
        and ok_ran.stdout == b""
        and ok_ran.stderr == b""
        and marker.is_file()
        and ok_body == b"downloaded"
    )
    print(
        ("ok " if ok_fit else "FAIL "),
        "download-temp-name-fits",
        ok_ran.returncode,
        ok_ran.stdout,
        ok_ran.stderr,
        ok_body,
        marker.exists(),
    )
    if not ok_fit:
        fails += 1

    missing = _gcc_asan_missing()
    if missing is not None:
        note_skip("download-temp-name-too-long-asan", missing)
        return fails
    asan_bin = folder / "download-temp-name-too-long-asan"
    if not _compile_asan(folder, path, asan_bin):
        print("FAIL download-temp-name-too-long-asan compile")
        return fails + 1
    if marker.exists():
        marker.unlink()
    dest.write_bytes(b"original-bytes\n")
    asan_env = env.copy()
    asan_env["ASAN_OPTIONS"] = "detect_leaks=0"
    try:
        asan_ran = subprocess.run(
            [str(asan_bin)],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=asan_env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-temp-name-too-long-asan timed out")
        return fails + 1
    asan_text = (asan_ran.stderr or b"") + (asan_ran.stdout or b"")
    leftover = sorted(
        item.name for item in long_dir.iterdir()
        if item.name.startswith(".perform-dl")
    )
    asan_ok = (
        b"AddressSanitizer" not in asan_text
        and b"stack-buffer-overflow" not in asan_text
        and asan_ran.returncode == 1
        and asan_ran.stdout == b""
        and not marker.exists()
        and dest.read_bytes() == b"original-bytes\n"
        and leftover == []
    )
    print(
        ("ok " if asan_ok else "FAIL "),
        "download-temp-name-too-long-asan",
        asan_ran.returncode,
        asan_ran.stdout,
        asan_ran.stderr,
        leftover,
        marker.exists(),
    )
    if not asan_ok:
        fails += 1
    return fails


def _curl_stand_in(bindir, body):
    bindir.mkdir()
    script = bindir / "curl"
    script.write_text("#!/bin/sh\n" + body)
    script.chmod(0o755)


def prove_download_keeps_going(folder):
    """An active download outlasts the stall window.

    D57. The quoted seconds are how long to wait while no bytes arrive.
    The stand-in ignores curl's own timers and keeps writing. A wall-clock
    limit of those same seconds would stop it. The file keeps the bytes.
    """
    bindir = folder / "curl-bin-active"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "i=0\n"
        "while [ \"$i\" -lt 7 ]; do\n"
        "  printf x >> \"$out\"\n"
        "  sleep 0.4\n"
        "  i=$((i + 1))\n"
        "done\n"
        "exit 0\n",
    )
    path = write_listing(
        folder,
        "download-keeps",
        """download to a file
  "http://127.0.0.1:9/keep"
  "kept.bin"
  "1"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-keeps compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "download-keeps")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-keeps timed out")
        return 1
    elapsed = time.monotonic() - started
    body = (folder / "kept.bin").read_bytes() if (folder / "kept.bin").is_file() else b""
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and body == b"xxxxxxx"
        and elapsed > 1.5
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-keeps",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        body,
        f"elapsed {elapsed:.3f}",
    )
    return 0 if ok else 1


def prove_download_stalls(folder):
    """A download that stops receiving bytes times out.

    The stand-in writes a few bytes, then waits. Those bytes start the
    stall window again, and the quiet stretch that follows runs it out.
    The partial file does not stay.
    """
    bindir = folder / "curl-bin-stall"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "printf xxx > \"$out\"\n"
        "sleep 30\n"
        "exit 0\n",
    )
    path = write_listing(
        folder,
        "download-stalls",
        """download to a file
  "http://127.0.0.1:9/stall"
  "stalled.bin"
  "1"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-stalls compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "download-stalls")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-stalls timed out")
        return 1
    elapsed = time.monotonic() - started
    left = (folder / "stalled.bin").exists()
    ok = (
        ran.returncode == 1
        and ran.stdout == b""
        and ran.stderr == b"download to a file could not reach http://127.0.0.1:9/stall\n"
        and not left
        and elapsed < 3.5
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-stalls",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        "left" if left else "removed",
        f"elapsed {elapsed:.3f}",
    )
    return 0 if ok else 1


def prove_download_slow_first(folder):
    """The first bytes restart the stall wait.

    The file is not there yet, so its starting size is 0. The stand-in
    waits 1.5 seconds, then writes a byte every 0.8 seconds. The stall
    window is 2 seconds. The first byte is inside that window. Counting
    it as the starting size would leave the original deadline in place
    and stop the download before the next byte. The file keeps the bytes.
    """
    bindir = folder / "curl-bin-slow"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "sleep 1.5\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "exit 0\n",
    )
    path = write_listing(
        folder,
        "download-slow-first",
        """download to a file
  "http://127.0.0.1:9/slow"
  "slow.bin"
  "2"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-slow-first compile")
        return 1
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "download-slow-first")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-slow-first timed out")
        return 1
    elapsed = time.monotonic() - started
    body = (folder / "slow.bin").read_bytes() if (folder / "slow.bin").is_file() else b""
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and body == b"xxxx"
        and elapsed > 3.5
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-slow-first",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        body,
        f"elapsed {elapsed:.3f}",
    )
    return 0 if ok else 1


def prove_download_replaces(folder):
    """Replacing a larger file still counts the first new bytes.

    slow.bin is already there, and it is longer than the first chunk.
    The download writes a sibling temp, and the destination stays
    intact until rename. The stand-in looks up --output, which is that
    temp: it waits 1.5 seconds, empties the temp, then writes a byte
    every 0.8 seconds. The stall window is 2 seconds. Those first
    bytes start the wait again. The final file holds the new bytes.
    """
    bindir = folder / "curl-bin-replace"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "sleep 1.5\n"
        ": > \"$out\"\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "exit 0\n",
    )
    path = write_listing(
        folder,
        "download-replaces",
        """download to a file
  "http://127.0.0.1:9/replace"
  "slow.bin"
  "2"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-replaces compile")
        return 1
    (folder / "slow.bin").write_bytes(b"0123456789")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "download-replaces")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-replaces timed out")
        return 1
    elapsed = time.monotonic() - started
    body = (folder / "slow.bin").read_bytes() if (folder / "slow.bin").is_file() else b""
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and body == b"xxxx"
        and elapsed > 3.5
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-replaces",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        body,
        f"elapsed {elapsed:.3f}",
    )
    return 0 if ok else 1


def prove_download_same_size(folder):
    """A same-size first chunk still restarts the stall wait.

    same.bin is already one byte, the same length as the first chunk.
    The stand-in waits 1.5 seconds, empties the file, then writes one
    byte, then a byte every 0.8 seconds. The stall window is 2 seconds.
    The empty moment and that first byte can both land between two
    looks, so the size is one byte again. The write still changes the
    file's modified time, and that counts as new bytes. The file keeps
    the new bytes.
    """
    bindir = folder / "curl-bin-same"
    _curl_stand_in(
        bindir,
        "out=\n"
        "prev=\n"
        "for arg in \"$@\"; do\n"
        "  if [ \"$prev\" = \"--output\" ]; then\n"
        "    out=$arg\n"
        "  fi\n"
        "  prev=$arg\n"
        "done\n"
        "sleep 1.5\n"
        ": > \"$out\"\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "sleep 0.8\n"
        "printf x >> \"$out\"\n"
        "exit 0\n",
    )
    path = write_listing(
        folder,
        "download-same-size",
        """download to a file
  "http://127.0.0.1:9/same"
  "same.bin"
  "2"
""",
    )
    built = compile_one(folder, path)
    if built is None or built.returncode != 0:
        print("FAIL download-same-size compile")
        return 1
    (folder / "same.bin").write_bytes(b"0")
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    started = time.monotonic()
    try:
        ran = subprocess.run(
            [str(folder / "download-same-size")],
            cwd=folder,
            capture_output=True,
            timeout=8,
            env=env,
        )
    except subprocess.TimeoutExpired:
        print("FAIL download-same-size timed out")
        return 1
    elapsed = time.monotonic() - started
    body = (folder / "same.bin").read_bytes() if (folder / "same.bin").is_file() else b""
    ok = (
        ran.returncode == 0
        and ran.stdout == b""
        and ran.stderr == b""
        and body == b"xxxx"
        and elapsed > 3.5
    )
    print(
        ("ok " if ok else "FAIL "),
        "download-same-size",
        ran.returncode,
        ran.stdout,
        ran.stderr,
        body,
        f"elapsed {elapsed:.3f}",
    )
    return 0 if ok else 1


def errors(folder):
        fails = 0
        fails += prove_d376(folder)
        fails += prove_d377(folder)
        return fails


def progress(folder):
        fails = 0
        fails += prove_download_keeps_going(folder)
        fails += prove_download_stalls(folder)
        fails += prove_download_slow_first(folder)
        fails += prove_download_replaces(folder)
        fails += prove_download_same_size(folder)
        return fails


def missing(folder):
        fails = 0
        # The watch a path example. The path is missing, so the step
        # exits at once. The hand back under it does not run.
        fails += expect(
            folder, "watch-missing",
            """watch a path
  "1"
  "missing-watch"
  hand back a result
    "hi"
""",
            b"",
            b"watch a path could not watch missing-watch\n",
            1,
            timeout=5,
        )
        # The download example. Nothing is listening, and no file is left.
        # A retry writes the reason once, on the last try. A step after
        # that retry still runs. A bare download that nothing follows exits 1.
        fails += expect(
            folder, "download",
            """download to a file
  "http://127.0.0.1:9/x"
  "got.bin"
  "1"
""",
            b"",
            b"download to a file could not reach http://127.0.0.1:9/x\n",
            1,
        )
        if (folder / "got.bin").exists():
            print("FAIL download file")
            fails += 1
        else:
            print("ok  download file")
        fails += expect(
            folder, "download-retry",
            """retry a step
  "2"
  download to a file
    "http://127.0.0.1:9/x"
    "got.bin"
    "1"
""",
            b"",
            b"download to a file could not reach http://127.0.0.1:9/x\n",
            1,
        )
        if (folder / "got.bin").exists():
            print("FAIL download-retry file")
            fails += 1
        else:
            print("ok  download-retry file")
        fails += expect(
            folder, "download-retry-then",
            """retry a step
  "2"
  download to a file
    "http://127.0.0.1:9/x"
    "got.bin"
    "1"
hand back a result
  "after"
""",
            b"after\n",
            b"download to a file could not reach http://127.0.0.1:9/x\n",
            1,
        )
        if (folder / "got.bin").exists():
            print("FAIL download-retry-then file")
            fails += 1
        else:
            print("ok  download-retry-then file")
        return fails


def after(folder):
        fails = 0
        fails += expect(
            folder, "download-then",
            """download to a file
  "http://127.0.0.1:9/x"
  "got.bin"
  "1"
hand back a result
  "after"
""",
            b"after\n",
            b"download to a file could not reach http://127.0.0.1:9/x\n",
            1,
        )
        if (folder / "got.bin").exists():
            print("FAIL download-then file")
            fails += 1
        else:
            print("ok  download-then file")
        return fails
