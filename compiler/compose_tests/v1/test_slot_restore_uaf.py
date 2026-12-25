#!/usr/bin/env python3
"""Slot snapshots must keep the cached byte view alive for secret consumers."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "compiler"))
sys.path.insert(0, str(ROOT / "reader"))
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
    fseek(fp, 0, SEEK_END);
    size = ftell(fp);
    rewind(fp);
    buf = malloc((size_t)size);
    if (!buf || fread(buf, 1, (size_t)size, fp) != (size_t)size) return 2;
    fclose(fp);
    line.text = buf;
    line.length = (size_t)size;
    compose_program(&line, 1, argc - 1, argv + 1);
    free(buf);
    return 0;
}
"""

PREFIX = ('name a value\n  left\n  "alpha"\n'
          'name a value\n  right\n  "alpha"\n'
          'change a time\n  current time\n  add\n  "1 second"\n')
CASES = {
    "compare": PREFIX + 'compare a secret\n  left\n  right\n',
    "mail": PREFIX + ('send mail\n  "smtp://127.0.0.1:1"\n'
                       '  "a@example.com"\n  "b@example.com"\n'
                       '  "subject"\n  left\n  ---\n  "body"\n'),
}


class SlotRestoreUafTests(unittest.TestCase):
    def test_secret_consumers_after_time_restore(self):
        with tempfile.TemporaryDirectory(prefix="perform-slot-uaf-") as td:
            base = Path(td)
            source = base / "probe.c"
            source.write_text(HARNESS)
            binary = base / "probe"
            build = subprocess.run(
                ["gcc", "-O2", "-g", "-fsanitize=address,undefined",
                 "-fstack-protector-strong", "-D_FORTIFY_SOURCE=2", "-fPIE",
                 str(source), str(ROOT / "compiler" / "companion.c"),
                 "-pie", "-Wl,-z,relro,-z,now", "-o", str(binary)],
                capture_output=True, text=True,
            )
            self.assertEqual(build.returncode, 0, build.stderr)
            for name, listing in CASES.items():
                with self.subTest(name=name):
                    path = base / f"{name}.perform"
                    path.write_text(listing)
                    rc, steps, _ = compiler.compile_bundle(path)
                    self.assertEqual(rc, 0, listing)
                    plan = base / f"{name}.plan"
                    plan.write_bytes(steps[0][1][0])
                    env = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
                    run = subprocess.run([str(binary), str(plan)], cwd=base,
                                         env=env, capture_output=True, timeout=15)
                    self.assertNotIn(b"AddressSanitizer", run.stderr, run.stderr)
                    if name == "compare":
                        self.assertEqual((run.returncode, run.stdout), (0, b"yes\n"), run.stderr)
                    else:
                        self.assertEqual(run.returncode, 1, run.stderr)
                        self.assertIn(b"send mail", run.stderr)


if __name__ == "__main__":
    unittest.main()
