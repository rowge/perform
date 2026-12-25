"""A pipe read end may reuse a closed standard-output descriptor."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

COMPILER_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(COMPILER_DIR))
import compile as compiler  # noqa: E402

HARNESS = r"""
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
struct result_line { const char *text; size_t length; };
extern void compose_program(const struct result_line *, size_t, int, char **);
int main(int argc, char **argv) {
    FILE *fp = fopen(argv[1], "rb");
    long size;
    char *buf;
    struct result_line line;
    if (!fp) return 2;
    fseek(fp, 0, SEEK_END); size = ftell(fp); fseek(fp, 0, SEEK_SET);
    buf = malloc(size > 0 ? (size_t)size : 1);
    if (!buf || fread(buf, 1, size, fp) != (size_t)size) return 2;
    fclose(fp);
    line.text = buf; line.length = (size_t)size;
    compose_program(&line, 1, argc - 1, argv + 1);
    return 0;
}
"""


def make_runner(root, source):
    listing = root / "job.perform"
    listing.write_text(source)
    status, steps, _ = compiler.compile_bundle(listing)
    if status != 0:
        raise AssertionError("listing did not compile")
    plan = root / "plan"
    plan.write_bytes(steps[0][1][0])
    harness = root / "runner.c"
    harness.write_text(HARNESS)
    runner = root / "runner"
    built = subprocess.run(["gcc", "-O2", "-fstack-protector-strong",
                            "-D_FORTIFY_SOURCE=2", "-fPIE", "-pie",
                            "-Wl,-z,relro,-z,now", str(harness),
                            str(COMPILER_DIR / "companion.c"), "-o", str(runner)],
                           cwd=root, capture_output=True, text=True)
    if built.returncode != 0:
        raise AssertionError(built.stderr)
    return runner, plan


class ClosedStdout(unittest.TestCase):
    def check_listing(self, source):
        with tempfile.TemporaryDirectory(prefix="perform-fd1-") as directory:
            root = Path(directory)
            runner, plan = make_runner(root, source + 'write a file\n  "captured.txt"\n  last\n')
            def close_stdout():
                os.close(1)
            run = subprocess.run([str(runner), str(plan)], cwd=root, stderr=subprocess.PIPE,
                                 preexec_fn=close_stdout, timeout=10)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual((root / "captured.txt").read_bytes(), b"hello\n")

    def test_run_a_command(self):
        self.check_listing('run a command\n  "/bin/echo"\n  "hello"\n')

    def test_do_several_at_once(self):
        self.check_listing('do several at once\n  1\n  repeat\n    "one"\n'
                           '    run a command\n      "/bin/echo"\n      "hello"\n')


if __name__ == "__main__":
    unittest.main()
