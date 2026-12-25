import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

from .common import ROOT, compile_one, write_listing


def prove_watchpage_setup(folder):
    """NC-2. The local site starts before the watcher, including a delayed start."""
    import cp3_check

    fails = 0
    bindir = folder / "lynx-bin-watchpage"
    bindir.mkdir()
    script = bindir / "lynx"
    script.write_text(
        "#!/bin/sh\n"
        "url=\n"
        "for arg in \"$@\"; do\n"
        "  case \"$arg\" in\n"
        "    http://*|https://*) url=\"$arg\" ;;\n"
        "  esac\n"
        "done\n"
        "exec python3 -c \"import sys,urllib.request; "
        "sys.stdout.write(urllib.request.urlopen(sys.argv[1]).read().decode())\" \"$url\"\n"
    )
    script.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(bindir) + os.pathsep + env.get("PATH", "")
    cases = (
        (
            "D-154",
            """watch a page
  every 1 second
  "http://127.0.0.1:18068/page.txt"
  hand back a result
    last
""",
            False,
        ),
        (
            "D-155",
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
    for repeat in range(2):
        for delay in (0, 1):
            for name, listing, wrote in cases:
                work = folder / f"watchpage-{name}-{repeat}-{delay}"
                work.mkdir()
                (work / "site").mkdir()
                (work / "site" / "page.txt").write_text("v1\n")
                path = write_listing(work, name, listing)
                compiled = compile_one(work, path)
                if compiled is None or compiled.returncode != 0:
                    print("FAIL compile", name)
                    fails += 1
                    continue
                spec = {"special": "watchpage"}
                if delay:
                    spec["site_delay"] = delay
                try:
                    out, err, code, extra, alive = cp3_check.run_special(
                        work, env, name, spec
                    )
                except RuntimeError as err:
                    print("FAIL", name, "setup", err)
                    fails += 1
                    continue
                text = out.decode("latin-1")
                lines = text.splitlines()
                ok = alive and "v2" in lines and err == b""
                if wrote:
                    changed = work / "changed.txt"
                    ok = (
                        ok
                        and "changed" in lines
                        and lines.index("changed") < lines.index("v2")
                        and changed.is_file()
                        and changed.read_text() == "changed\n"
                    )
                label = f"{name} repeat {repeat} delay {delay}"
                if ok:
                    print("ok", label)
                else:
                    print("FAIL", label, repr(text), repr(err), alive, code)
                    fails += 1
    return fails


def expected_page(rel):
    golden = ROOT / "compiler" / "golden"
    page = rel.replace("/", "__")
    intended = golden / "intended" / page
    data = golden / "data" / page
    folder = intended if intended.is_dir() else data
    if not folder.is_dir():
        return None
    return {
        "stdout": (folder / "stdout").read_bytes(),
        "stderr": (folder / "stderr").read_bytes(),
        "exit": int((folder / "exit").read_text().strip()),
    }


def run_fixture_listing(work, rel):
    listing = work / rel
    stem = Path(rel).name[: -len(".perform")]
    built = subprocess.run(
        [sys.executable, str(ROOT / "compiler" / "compile.py"), str(listing)],
        cwd=work,
        capture_output=True,
        timeout=120,
    )
    binary = work / stem
    if built.returncode != 0 or not binary.is_file():
        return None, built.stdout + built.stderr, 1
    ran = subprocess.run(
        [str(binary)],
        cwd=work,
        capture_output=True,
        timeout=20,
    )
    return ran.stdout, ran.stderr, ran.returncode


def prove_fixture_paths():
    """NC-3. Path-dependent listings run from two checkout paths."""
    import golden_check

    fails = 0
    pages = sorted(
        path.relative_to(ROOT).as_posix()
        for path in (ROOT / "compiler" / "checks").glob("*.perform")
        if "/perform/compiler" in path.read_text(encoding="utf-8")
        or "/home/rowge/grok/perform/compiler" in path.read_text(encoding="utf-8")
    )
    saved = (
        "compiler/checks/retry-order-write-choose-missing.perform",
        "compiler/checks/retry-order-write-choose-two-ok.perform",
        "compiler/checks/retry-order-write-command-choose.perform",
    )
    results = []
    raw_saved = {}
    for label in ("a", "b"):
        raw = tempfile.mkdtemp(prefix="perform-fixture-" + label + "-")
        work = Path(raw)
        try:
            golden_check.copy_tree(ROOT, work)
            golden_check.resolve_fixture_paths(work)
            got = {}
            token = str(work).encode()
            for rel in pages:
                stdout, stderr, code = run_fixture_listing(work, rel)
                if rel in saved:
                    raw_saved[(label, rel)] = (stdout, stderr, code)
                got[rel] = (
                    (stdout or b"").replace(token, b"<checkout>"),
                    (stderr or b"").replace(token, b"<checkout>"),
                    code,
                )
                if b"Permission denied" in (stderr or b"") or b"/perform/compiler" in (
                    stderr or b""
                ):
                    print("FAIL fixture path", label, rel, stderr)
                    fails += 1
                for pidfile in (work / "compiler" / "checks").glob("*/*.pid"):
                    try:
                        pid = int(pidfile.read_text().strip())
                    except (OSError, ValueError):
                        continue
                    try:
                        os.kill(pid, signal.SIGTERM)
                    except OSError:
                        pass
            results.append(got)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    if len(results) != 2:
        print("FAIL fixture paths checkouts")
        return fails + 1
    for rel in results[0]:
        if results[0][rel] != results[1].get(rel):
            print("FAIL fixture path differs", rel)
            fails += 1
        if rel in saved:
            want = expected_page(rel)
            stdout, stderr, code = raw_saved[("a", rel)]
            if want is None or stdout != want["stdout"] or stderr != want["stderr"] or code != want["exit"]:
                print("FAIL fixture expectation", rel)
                print(" got", repr(stdout), repr(stderr), code)
                fails += 1
            stdout, stderr, code = raw_saved[("b", rel)]
            if want is None or stdout != want["stdout"] or stderr != want["stderr"] or code != want["exit"]:
                print("FAIL fixture expectation", rel)
                print(" got", repr(stdout), repr(stderr), code)
                fails += 1
    if fails == 0:
        print("ok fixture-paths", len(results[0]), "listings from two checkouts")
    return fails


def prove_selectors():
    """NC-4. Unknown, empty, and mixed selectors exit 2. One real selector runs."""
    fails = 0
    cases = (
        (
            [sys.executable, str(ROOT / "compiler" / "compose_check.py"), "--gaet"],
            2,
            True,
        ),
        (
            [sys.executable, str(ROOT / "compiler" / "cp3_check.py"), "--only", "A-999"],
            2,
            True,
        ),
        (
            [sys.executable, str(ROOT / "compiler" / "cp3_check.py"), "--only", ""],
            2,
            True,
        ),
        (
            [
                sys.executable,
                str(ROOT / "compiler" / "cp3_check.py"),
                "--only",
                "A-001,A-999",
            ],
            2,
            True,
        ),
        (
            [sys.executable, str(ROOT / "compiler" / "cp3_check.py"), "--only", "A-001"],
            0,
            False,
        ),
    )
    for argv, want, reject in cases:
        ran = subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=120)
        text = (ran.stdout + ran.stderr).decode("latin-1")
        ok = ran.returncode == want
        if reject:
            ok = ok and "usage:" in text and "FAILS" not in text and "PASS " not in text
        else:
            ok = ok and "PASS " in text
        label = " ".join(argv[1:])
        if ok:
            print("ok selector", label)
        else:
            print("FAIL selector", label, ran.returncode, text[-300:])
            fails += 1
    return fails


def setup(folder):
        fails = 0
        fails += prove_watchpage_setup(folder)
        fails += prove_fixture_paths()
        fails += prove_selectors()
        return fails
