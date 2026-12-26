"""A delayed write error on either staged mail file must prevent delivery."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[3]


class MailCloseTest(unittest.TestCase):
    def test_staged_closes(self):
        if not shutil.which("gcc"):
            self.skipTest("gcc required for the close fault shim")
        with tempfile.TemporaryDirectory(prefix="v11-mail-close-") as tmp:
            work = Path(tmp)
            temp_dir = work / "temp"
            temp_dir.mkdir()
            tools = work / "tools"
            tools.mkdir()
            sends = work / "sends"
            curl = tools / "curl"
            curl.write_text('#!/bin/sh\nprintf "send\\n" >> "$MAIL_SEND_LOG"\n')
            curl.chmod(0o755)
            source = work / "mail.perform"
            source.write_text(
                'name a value\n  pw\n  "secret"\n'
                'send mail\n  "smtp://localhost"\n  "from@example.com"\n'
                '  "to@example.com"\n  "subject"\n  pw\n  ---\n  "body"\n'
            )
            built = subprocess.run(
                [sys.executable, str(ROOT / "perform"), "build", str(source)],
                cwd=work, capture_output=True, timeout=90,
            )
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

            hook = work / "close.c"
            hook.write_text(r'''#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
int close(int fd) {
    static int (*real_close)(int);
    char link[64], path[4096];
    ssize_t size;
    const char *target = getenv("MAIL_FAIL_CLOSE");
    if (!real_close) real_close = dlsym(RTLD_NEXT, "close");
    snprintf(link, sizeof link, "/proc/self/fd/%d", fd);
    size = readlink(link, path, sizeof path - 1);
    if (size > 0) {
        path[size] = 0;
        if (target && strstr(path, "/perform-mail-") &&
            strlen(path) > strlen(target) &&
            path[strlen(path) - strlen(target) - 1] == '/' &&
            strcmp(path + strlen(path) - strlen(target), target) == 0) {
            int marker;
            real_close(fd);
            marker = open(getenv("MAIL_FAULT_MARKER"), O_WRONLY | O_CREAT, 0600);
            if (marker >= 0) real_close(marker);
            errno = EIO;
            return -1;
        }
    }
    return real_close(fd);
}
''')
            preload = work / "close.so"
            compiled = subprocess.run(
                ["gcc", "-shared", "-fPIC", "-o", str(preload), str(hook), "-ldl"],
                capture_output=True, timeout=20,
            )
            self.assertEqual(compiled.returncode, 0, compiled.stderr)
            binary = source.with_suffix("")
            env = dict(os.environ, PATH=str(tools) + os.pathsep + os.environ.get("PATH", ""),
                       TMPDIR=str(temp_dir), MAIL_SEND_LOG=str(sends))
            before = set(Path("/tmp").glob("perform-mail-*"))
            for target, expected_sends in ((None, 1), ("message", 0), ("config", 0)):
                with self.subTest(target=target):
                    sends.unlink(missing_ok=True)
                    marker = work / "fault-marker"
                    marker.unlink(missing_ok=True)
                    run_env = dict(env)
                    if target:
                        run_env.update(LD_PRELOAD=str(preload), MAIL_FAIL_CLOSE=target,
                                       MAIL_FAULT_MARKER=str(marker))
                    else:
                        run_env.pop("LD_PRELOAD", None)
                    run = subprocess.run([str(binary)], cwd=work, env=run_env,
                                         capture_output=True, timeout=15)
                    self.assertEqual(run.returncode, 0 if target is None else 1,
                                     run.stdout + run.stderr)
                    self.assertEqual(sends.read_text().splitlines() if sends.exists() else [],
                                     ["send"] * expected_sends)
                    if target:
                        self.assertTrue(marker.exists(), "close fault did not fire")
                        self.assertEqual(run.stderr,
                                         b"send mail could not encrypt the connection\n")
                    self.assertEqual(set(Path("/tmp").glob("perform-mail-*")) - before, set())
                    self.assertEqual(list(temp_dir.glob("perform-mail-*")), [])


if __name__ == "__main__":
    unittest.main()
