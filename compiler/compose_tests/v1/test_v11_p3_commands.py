"""Command stdout survives closed standard descriptors under a controlling tty."""
import errno
import os
from pathlib import Path
import pty
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]


class CommandPtyDescriptors(unittest.TestCase):
    def test_command_stdout_with_closed_descriptors(self):
        if not Path('/bin/echo').is_file():
            self.skipTest('/bin/echo is required')
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            source = work / 'case.perform'
            source.write_text('run a command as out\n'
                              '  "/bin/echo"\n  "HELLO"\n'
                              'write a file\n  "scratch-result.txt"\n'
                              '  out\n  command status\n')
            build = subprocess.run([sys.executable, str(ROOT / 'perform'), 'build', str(source)],
                                   cwd=work, capture_output=True, timeout=60)
            self.assertEqual(build.returncode, 0, build.stderr)
            exe = source.with_suffix('')
            for closed in ((), (0,), (1,), (0, 1)):
                with self.subTest(closed=closed):
                    result = work / 'scratch-result.txt'
                    result.unlink(missing_ok=True)
                    try:
                        pid, master = pty.fork()
                    except OSError as exc:
                        if exc.errno in (errno.ENOSYS, errno.ENODEV):
                            self.skipTest(f'pty unavailable: {exc}')
                        raise
                    if pid == 0:
                        os.chdir(work)
                        for fd in closed:
                            os.close(fd)
                        os.execv(exe, [str(exe)])
                    try:
                        _, status = os.waitpid(pid, 0)
                        output = bytearray()
                        while True:
                            try:
                                chunk = os.read(master, 4096)
                            except OSError as exc:
                                if exc.errno == errno.EIO:
                                    break
                                raise
                            if not chunk:
                                break
                            output.extend(chunk)
                        self.assertEqual(os.waitstatus_to_exitcode(status), 0, output)
                        self.assertEqual(result.read_bytes(), b'HELLO\n0\n')
                    finally:
                        os.close(master)


if __name__ == '__main__':
    unittest.main()
