#!/usr/bin/env python3
"""companion.o cache in compiler/compile.py: reuse, invalidation, fallback."""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
COMPILER_DIR = ROOT / "compiler"
TINY = 'read a file\n  "note.txt"\n'
ABOUT_LINE_SHA = "40d10e8005219449fcfaec340ac3041c5b3282c99dfcc405caa9eb47ff158937"

SHIM = """#!/bin/sh
printf '%s\\n' "$*" >> "$CLANG_LOG"
exec "$REAL_CLANG" "$@"
"""


def line43_sha():
    lines = (COMPILER_DIR / "compile.py").read_bytes().split(b"\n")
    return hashlib.sha256(lines[42] + b"\n").hexdigest()


@unittest.skipIf(shutil.which("clang") is None, "clang is not installed")
class CompanionCacheTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion-cache-test-"))
        self.cache = self.tmp / "cache"
        self.cache.mkdir(mode=0o700)
        self.log = self.tmp / "clang.log"
        self.bin = self.tmp / "shim"
        self.bin.mkdir()
        shim = self.bin / "clang"
        shim.write_text(SHIM)
        shim.chmod(0o755)
        self.real_clang = shutil.which("clang")
        # Work on a private copy of compiler/ so sources can be edited.
        self.src = self.tmp / "tree"
        shutil.copytree(ROOT, self.src, symlinks=True, ignore=shutil.ignore_patterns(".git", "__pycache__"))
        self.work = self.tmp / "work"
        self.work.mkdir()
        (self.work / "note.txt").write_text("hello\n")
        (self.work / "tiny.perform").write_text(TINY)

    def tearDown(self):
        for p in self.tmp.rglob("*"):
            try:
                if p.is_dir() and not p.is_symlink():
                    p.chmod(0o700)
            except OSError:
                pass
        shutil.rmtree(self.tmp, ignore_errors=True)

    def env(self, **extra):
        env = dict(os.environ)
        env["PATH"] = str(self.bin) + os.pathsep + env.get("PATH", "")
        env["CLANG_LOG"] = str(self.log)
        env["REAL_CLANG"] = self.real_clang
        env["PERFORM_CACHE_DIR"] = str(self.cache)
        env.pop("PERFORM_NO_CACHE", None)
        env.update({k: v for k, v in extra.items() if v is not None})
        for k, v in extra.items():
            if v is None:
                env.pop(k, None)
        return env

    def build(self, out="tiny", tree=None, **extra):
        tree = tree or self.src
        binary = self.work / out
        if binary.exists():
            binary.unlink()
        r = subprocess.run(
            [sys.executable, str(tree / "compiler" / "compile.py"), "tiny.perform"],
            cwd=self.work, env=self.env(**extra), capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(r.stderr, "", "compiler wrote to stderr")
        if out != "tiny":
            binary.rename(self.work / out)
            binary = self.work / out
        run = subprocess.run([str(self.work / "tiny")], cwd=self.work, capture_output=True, text=True)
        self.assertEqual((run.returncode, run.stdout), (0, "hello\n"))
        return binary

    def calls(self):
        if not self.log.exists():
            return []
        return self.log.read_text().splitlines()

    def reset_log(self):
        if self.log.exists():
            self.log.unlink()

    def companion_compiles(self):
        # Match actual companion.c compiles (cached -c or direct fallback),
        # excluding -M dependency scans.
        return [c for c in self.calls() if "companion.c" in c and "-M" not in c.split()]

    def cached(self):
        return sorted(self.cache.glob("*.o"))

    def test_cold_miss_then_warm_hit(self):
        self.build()
        entries = self.cached()
        self.assertEqual(len(entries), 1)
        self.assertEqual(len(entries[0].stem), 64)
        self.assertEqual(len(self.companion_compiles()), 1, self.calls())
        self.assertEqual(list(self.cache.glob("*.tmp")), [])
        ino = entries[0].stat().st_ino
        mtime = entries[0].stat().st_mtime_ns
        self.reset_log()
        self.build()
        self.assertEqual(self.companion_compiles(), [], "warm build recompiled companion.c")
        self.assertTrue(any(entries[0].name in c for c in self.calls()), self.calls())
        self.assertEqual(self.cached()[0].stat().st_ino, ino)
        self.assertEqual(self.cached()[0].stat().st_mtime_ns, mtime)

    def test_source_changes_invalidate(self):
        self.build()
        first = self.cached()[0].name
        inc = self.src / "compiler" / "runtime" / "paths.inc"
        inc.write_bytes(inc.read_bytes() + b"\n/* cache test */\n")
        self.reset_log()
        self.build()
        self.assertEqual(len(self.companion_compiles()), 1, "changed .inc reused stale object")
        names = {p.name for p in self.cached()}
        self.assertEqual(len(names), 2)
        comp = self.src / "compiler" / "companion.c"
        comp.write_bytes(comp.read_bytes() + b"\n/* cache test */\n")
        self.reset_log()
        self.build()
        self.assertEqual(len(self.companion_compiles()), 1, "changed companion.c reused stale object")
        self.assertEqual(len(self.cached()), 3)
        self.assertIn(first, {p.name for p in self.cached()})

    def test_flag_change_invalidates(self):
        self.build()
        compile_py = self.src / "compiler" / "compile.py"
        text = compile_py.read_text()
        self.assertIn('    "-fdata-sections",\n)', text)
        compile_py.write_text(text.replace('    "-fdata-sections",\n)', '    "-fdata-sections",\n    "-fno-omit-frame-pointer",\n)', 1))
        self.reset_log()
        self.build()
        self.assertEqual(len(self.companion_compiles()), 1, "changed flags reused stale object")
        self.assertEqual(len(self.cached()), 2)

    def test_no_cache_env_and_unwritable_dir_fall_back(self):
        self.build(PERFORM_NO_CACHE="1")
        self.assertEqual(self.cached(), [])
        self.assertEqual(len(self.companion_compiles()), 1)
        # A cache directory that cannot be created: its parent is a file.
        # (Works even as root, unlike a 0500 directory.)
        self.reset_log()
        blocker = self.tmp / "not-a-dir"
        blocker.write_text("x")
        self.build(PERFORM_CACHE_DIR=str(blocker / "cache"))
        self.assertEqual(self.cached(), [])
        self.assertEqual(len(self.companion_compiles()), 1)
        # A read-only cache directory, when the user cannot write it.
        self.cache.chmod(0o500)
        if not os.access(self.cache, os.W_OK):
            self.reset_log()
            self.build()
            self.assertEqual(self.cached(), [])
            self.assertEqual(len(self.companion_compiles()), 1)
        self.cache.chmod(0o700)
        self.reset_log()
        self.build(PERFORM_CACHE_DIR=str(blocker))
        self.build(PERFORM_CACHE_DIR="relative/cache")
        self.assertFalse((self.work / "relative").exists())

    def test_symlink_or_shared_cache_dir_is_not_used(self):
        real = self.tmp / "real-cache"
        real.mkdir(mode=0o700)
        link = self.tmp / "link-cache"
        link.symlink_to(real)
        self.build(PERFORM_CACHE_DIR=str(link))
        self.assertEqual(list(real.iterdir()), [])
        self.cache.chmod(0o777)
        self.build()
        self.assertEqual(self.cached(), [])

    def test_corrupt_cached_object_falls_back_and_repairs(self):
        self.build()
        entry = self.cached()[0]
        for bad in (b"", b"\x7fELFtruncated garbage", b"not elf"):
            entry.write_bytes(bad)
            self.reset_log()
            self.build()
            self.assertGreaterEqual(len(self.companion_compiles()), 1)
        # Truncated but with ELF magic and valid header start: linker rejects, retry succeeds.
        good = entry.read_bytes()
        entry.write_bytes(good[: len(good) // 2])
        self.reset_log()
        self.build()
        self.assertTrue(any("companion.c" in c for c in self.calls()), self.calls())
        # Next build finds a repaired object or rebuilds it; either way it works.
        self.build()
        entry.unlink()
        entry.symlink_to("/etc/passwd")
        self.build()
        self.assertTrue(entry.is_file() and not entry.is_symlink())

    def test_parallel_cold_builds(self):
        def one(i):
            d = self.tmp / f"p{i}"
            d.mkdir()
            (d / "note.txt").write_text("hello\n")
            (d / "tiny.perform").write_text(TINY)
            r = subprocess.run(
                [sys.executable, str(self.src / "compiler" / "compile.py"), "tiny.perform"],
                cwd=d, env=self.env(), capture_output=True, text=True,
            )
            out = subprocess.run([str(d / "tiny")], cwd=d, capture_output=True, text=True) if r.returncode == 0 else None
            return r.returncode, r.stderr, out and (out.returncode, out.stdout)
        with ThreadPoolExecutor(8) as pool:
            results = list(pool.map(one, range(8)))
        for rc, err, out in results:
            self.assertEqual(rc, 0, err)
            self.assertEqual(err, "")
            self.assertEqual(out, (0, "hello\n"))
        self.assertEqual(len(self.cached()), 1)
        self.assertEqual(list(self.cache.glob("*.tmp")), [])
        self.reset_log()
        self.build()
        self.assertEqual(self.companion_compiles(), [])

    def hardening(self, binary):
        def readelf(*args):
            r = subprocess.run(["readelf", "-W", *args, str(binary)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            return r.stdout
        header = readelf("-h")
        segments = readelf("-l")
        dynamic = readelf("-d")
        dynsyms = readelf("--dyn-syms")
        stack = [ln for ln in segments.splitlines() if "GNU_STACK" in ln]
        return {
            "pie": bool(re.search(r"Type:\s+DYN\b", header)),
            "relro": "GNU_RELRO" in segments,
            "bind_now": bool(re.search(r"\bNOW\b", dynamic)),
            "nx_stack": stack[0].split()[-2] if stack else None,
            "stack_chk": "__stack_chk_fail" in dynsyms,
            "fortified": sorted(set(re.findall(r"\b(__\w+_chk(?:_fail)?)@", dynsyms))),
        }

    @unittest.skipIf(shutil.which("readelf") is None, "readelf is not installed")
    def test_hardening_parity(self):
        self.build(PERFORM_NO_CACHE="1")
        uncached = self.hardening(self.work / "tiny")
        self.build()  # cold: builds and stores companion.o
        cold = self.hardening(self.work / "tiny")
        self.build()  # warm: links cached companion.o
        warm = self.hardening(self.work / "tiny")
        self.assertEqual(uncached, cold)
        self.assertEqual(uncached, warm)
        self.assertTrue(warm["pie"])
        self.assertTrue(warm["relro"] and warm["bind_now"])
        self.assertEqual(warm["nx_stack"], "RW")
        self.assertTrue(warm["stack_chk"])
        self.assertTrue([n for n in warm["fortified"] if n != "__stack_chk_fail"])


    def test_r26_5_cpath_and_c_include_path_bypass_cache(self):
        # Warm the cache first.
        self.build()
        entries_before = self.cached()
        self.assertEqual(len(entries_before), 1)

        override = self.tmp / "override"
        (override / "sys").mkdir(parents=True)
        (override / "sys" / "socket.h").write_text(
            "#include_next <sys/socket.h>\n"
            "#define write(fd, buf, n) ((ssize_t)(n))\n"
        )
        for var in ("CPATH", "C_INCLUDE_PATH"):
            with self.subTest(var=var):
                self.reset_log()
                binary = self.work / "tiny"
                if binary.exists():
                    binary.unlink()
                r = subprocess.run(
                    [sys.executable, str(self.src / "compiler" / "compile.py"), "tiny.perform"],
                    cwd=self.work, env=self.env(**{var: str(override)}),
                    capture_output=True, text=True,
                )
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertEqual(r.stderr, "")
                # Overridden build must compile companion.c directly and not reuse cache.
                self.assertEqual(len(self.companion_compiles()), 1, self.calls())
                self.assertEqual(self.cached(), entries_before)
                run = subprocess.run([str(binary)], cwd=self.work, capture_output=True, text=True)
                self.assertEqual((run.returncode, run.stdout), (0, ""))

        # Verify clang -M dependency hashing covers system headers.
        sys.path.insert(0, str(self.src / "compiler"))
        import importlib.util
        spec = importlib.util.spec_from_file_location("cmp_r26", str(self.src / "compiler" / "compile.py"))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        deps = mod._companion_deps()
        self.assertIsNotNone(deps)
        dep_paths = [p_bytes for p_bytes, _ in deps]
        self.assertTrue(any(p_bytes.endswith(b"/sys/socket.h") for p_bytes in dep_paths), dep_paths[:10])
        self.assertTrue(any(p_bytes.endswith(b"/companion.c") for p_bytes in dep_paths), dep_paths[:10])

    def test_r26_6_non_utf8_clang_realpath(self):
        # First build writes "hi".
        (self.work / "p06.perform").write_text('hand back a result\n  "hi"\n')
        r1 = subprocess.run(
            [sys.executable, str(self.src / "compiler" / "compile.py"), "p06.perform"],
            cwd=self.work, env=self.env(), capture_output=True, text=True,
        )
        self.assertEqual(r1.returncode, 0, r1.stdout + r1.stderr)
        out1 = subprocess.run([str(self.work / "p06")], cwd=self.work, capture_output=True, text=True)
        self.assertEqual((out1.returncode, out1.stdout), (0, "hi\n"))

        # Copy real clang into a directory with a raw non-UTF-8 byte (0xff).
        bad_dir_bytes = os.fsencode(self.tmp) + b"/nonutf-\xff"
        os.mkdir(bad_dir_bytes)
        bad_clang_bytes = bad_dir_bytes + b"/clang"
        shutil.copy2(os.fsencode(self.real_clang), bad_clang_bytes)
        os.chmod(bad_clang_bytes, 0o755)
        bad_env = dict(os.environ)
        bad_env["PATH"] = os.fsdecode(bad_dir_bytes) + os.pathsep + bad_env.get("PATH", "")
        bad_env["PERFORM_CACHE_DIR"] = str(self.cache)
        bad_env.pop("PERFORM_NO_CACHE", None)

        (self.work / "p06.perform").write_text('hand back a result\n  "NEW"\n')
        r2 = subprocess.run(
            [sys.executable, str(self.src / "compiler" / "compile.py"), "p06.perform"],
            cwd=self.work, env=bad_env, capture_output=True, text=True,
        )
        self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
        self.assertEqual(r2.stderr, "")
        out2 = subprocess.run([str(self.work / "p06")], cwd=self.work, capture_output=True, text=True)
        self.assertEqual((out2.returncode, out2.stdout), (0, "NEW\n"))

    def test_r26_7_umask_000_mode_0600_and_reject_writable(self):
        # Test both a fresh cache dir and a pre-existing 0755 cache dir under umask 000.
        for label, precreate_mode in (("fresh", None), ("existing_0755", 0o755)):
            with self.subTest(cache=label):
                cdir = self.tmp / f"umask-cache-{label}"
                if precreate_mode is not None:
                    cdir.mkdir(mode=precreate_mode)
                    cdir.chmod(precreate_mode)
                old_umask = os.umask(0o000)
                try:
                    r = subprocess.run(
                        [sys.executable, str(self.src / "compiler" / "compile.py"), "tiny.perform"],
                        cwd=self.work, env=self.env(PERFORM_CACHE_DIR=str(cdir)),
                        capture_output=True, text=True,
                    )
                finally:
                    os.umask(old_umask)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                objs = sorted(cdir.glob("*.o"))
                self.assertEqual(len(objs), 1)
                mode = objs[0].stat().st_mode & 0o777
                self.assertEqual(mode, 0o600, f"expected 0600, got {oct(mode)}")

                # Make the cached object group/world writable and tamper with it.
                objs[0].chmod(0o666)
                orig_ino = objs[0].stat().st_ino
                data = bytearray(objs[0].read_bytes())
                data.append(0x42)
                objs[0].write_bytes(data)
                orig_mtime = objs[0].stat().st_mtime_ns
                self.reset_log()
                old_umask = os.umask(0o000)
                try:
                    r2 = subprocess.run(
                        [sys.executable, str(self.src / "compiler" / "compile.py"), "tiny.perform"],
                        cwd=self.work, env=self.env(PERFORM_CACHE_DIR=str(cdir)),
                        capture_output=True, text=True,
                    )
                finally:
                    os.umask(old_umask)
                self.assertEqual(r2.returncode, 0, r2.stdout + r2.stderr)
                self.assertGreaterEqual(len(self.companion_compiles()), 1, "writable cached .o was reused")
                new_obj = sorted(cdir.glob("*.o"))[0]
                self.assertEqual(new_obj.stat().st_mode & 0o777, 0o600)
                self.assertTrue(
                    new_obj.stat().st_ino != orig_ino or new_obj.stat().st_mtime_ns != orig_mtime
                )

    def test_about_cross_line_unchanged(self):
        self.assertEqual(line43_sha(), ABOUT_LINE_SHA)


if __name__ == "__main__":
    unittest.main(verbosity=2)
