"""A stalled SMTP greeting must not hold a Perform process forever."""
import os
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]


class SendMailTimeoutTest(unittest.TestCase):
    def test_stalled_smtp_greeting_times_out_and_reaps_curl(self):
        with tempfile.TemporaryDirectory(prefix="perform-mail-timeout-") as tmp:
            work = Path(tmp)
            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            listener.settimeout(5)
            connected = threading.Event()
            release = threading.Event()

            def stall():
                try:
                    conn, _ = listener.accept()
                    with conn:
                        connected.set()
                        release.wait(5)
                except OSError:
                    pass

            server = threading.Thread(target=stall)
            try:
                port = listener.getsockname()[1]
                listing = work / "mail.perform"
                listing.write_text(
                    'name a value\n  pw\n  "secret"\n'
                    f'send mail\n  "smtp://127.0.0.1:{port}"\n'
                    '  "from@example.com"\n  "to@example.com"\n'
                    '  "subject"\n  pw\n  ---\n  "body"\n'
                )
                # Keep the production 30-second cap while testing its wall-clock
                # behavior with a one-second build-time value.
                script = (
                    "import compile as c, sys; "
                    "c.COMPANION_COMPILE_FLAGS += ('-DPERFORM_MAIL_TIMEOUT_SECONDS=1',); "
                    "sys.exit(c.main(['compile.py', sys.argv[1]]))"
                )
                build = subprocess.run(
                    [sys.executable, "-c", script, str(listing)],
                    cwd=work, capture_output=True, text=True,
                    env={**os.environ, "PYTHONPATH": str(ROOT / "compiler"),
                         "PYTHONDONTWRITEBYTECODE": "1"}, timeout=90,
                )
                self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
                stub_dir = work / "tools"
                stub_dir.mkdir()
                pid_file = work / "curl.pid"
                args_file = work / "curl.args"
                stub = stub_dir / "curl"
                stub.write_text(
                    "#!/bin/sh\n"
                    f"echo $$ > {shlex.quote(str(pid_file))}\n"
                    f"printf '%s\\n' \"$@\" > {shlex.quote(str(args_file))}\n"
                    'exec /usr/bin/curl "$@"\n'
                )
                stub.chmod(0o755)
                server.start()
                proc = subprocess.Popen(
                    [str(work / "mail")], cwd=work,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    env={**os.environ, "PATH": str(stub_dir) + os.pathsep + os.environ.get("PATH", "")},
                )
                try:
                    stdout, stderr = proc.communicate(timeout=5)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate()
                        if pid_file.exists():
                            try:
                                os.kill(int(pid_file.read_text()), 9)
                            except ProcessLookupError:
                                pass
                self.assertTrue(connected.is_set(), f"SMTP connection never reached the stall: {stderr}")
                args = args_file.read_text().splitlines()
                self.assertEqual(args[args.index("--connect-timeout") + 1], "10")
                self.assertEqual(args[args.index("--max-time") + 1], "30")
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(pid_file.read_text()), 0)
                self.assertNotEqual(proc.returncode, 0)
                self.assertEqual(stdout, "")
                self.assertIn("send mail could not encrypt the connection", stderr)
            finally:
                release.set()
                listener.close()
                if server.ident is not None:
                    server.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
