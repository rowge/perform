"""LSan regression for collected page inputs on failed looks."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "compiler"))
import compile as compiler  # noqa: E402

RUNNER = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
struct result_line { const char *text; size_t length; };
extern void compose_program(const struct result_line *, size_t, int, char **);
int main(int argc, char **argv) {
    FILE *f = fopen(argv[1], "rb");
    long n;
    char *bytes;
    struct result_line line;
    if (!f) return 2;
    fseek(f, 0, SEEK_END); n = ftell(f); rewind(f);
    bytes = malloc((size_t)n);
    if (!bytes || fread(bytes, 1, (size_t)n, f) != (size_t)n) return 2;
    fclose(f);
    line.text = bytes; line.length = (size_t)n;
    compose_program(&line, 1, argc - 1, argv + 1);
    free(bytes);
    return 0;
}
"""


class TestDoPageLeak(unittest.TestCase):
    def test_ten_failed_looks_are_leak_free(self):
        with tempfile.TemporaryDirectory(prefix="perform-page-lsan-") as td:
            base = Path(td)
            source = base / "page.perform"
            source.write_text(
                'watch a page\n  1\n  "file:///nonexistent-perform-page-lsan"\n'
                '  hand back a result\n    "changed"\n'
            )
            rc, steps, _ = compiler.compile_bundle(source)
            self.assertEqual(rc, 0)
            plan = base / "plan"
            plan.write_bytes(steps[0][1][0])
            harness = base / "runner.c"
            harness.write_text(RUNNER)
            binary = base / "runner"
            flags = list(compiler.COMPANION_COMPILE_FLAGS)
            flags += ["-fsanitize=address,leak", "-fno-omit-frame-pointer"]
            cmd = (["gcc", *flags, str(harness), str(ROOT / "compiler/companion.c"),
                    *compiler.COMPANION_LINK_FLAGS, "-fsanitize=address,leak", "-o", str(binary)])
            built = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            self.assertEqual(built.returncode, 0, built.stderr)
            env = dict(os.environ, ASAN_OPTIONS="detect_leaks=1:halt_on_error=1",
                       LSAN_OPTIONS="exitcode=23:use_stacks=0:use_registers=0")
            for look in range(10):
                with self.subTest(look=look):
                    run = subprocess.run([str(binary), str(plan)], cwd=base, env=env,
                                         capture_output=True, timeout=10)
                    self.assertIn(b"watch a page could not read file:///nonexistent-perform-page-lsan\n",
                                  run.stderr)
                    # Stack scanning can keep an otherwise lost local pointer alive.
                    # Disable it and inspect this allocation site. The plan parser
                    # has separate exit-time allocations outside this lane.
                    self.assertNotIn(b"collect_texts", run.stderr,
                                     b"\n".join(x for x in run.stderr.splitlines() if b"collect_texts" in x))
            env["LSAN_OPTIONS"] = "exitcode=23"
            for look in range(10):
                with self.subTest(default_lsan_look=look):
                    run = subprocess.run([str(binary), str(plan)], cwd=base, env=env,
                                         capture_output=True, timeout=10)
                    self.assertEqual(run.returncode, 1, run.stderr.decode(errors="replace"))
                    self.assertEqual(run.stderr,
                                     b"watch a page could not read file:///nonexistent-perform-page-lsan\n")


if __name__ == "__main__":
    unittest.main()
