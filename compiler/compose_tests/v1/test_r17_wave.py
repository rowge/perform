#!/usr/bin/env python3
"""R17 live regressions for unzip, download, HTTP, table growth and retry."""
import http.server
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for directory in (str(ROOT / 'reader'), str(ROOT / 'compiler')):
    if directory not in sys.path:
        sys.path.insert(0, directory)
import compile as compiler  # noqa: E402
from compose_tests.v1 import test_d, test_r16_wave  # noqa: E402


# The hook sees only actual publish destinations; staging renames cannot trigger it.
RENAME_HOOK = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <sys/types.h>
#include <sys/wait.h>
static int published;
static char first[4096];
static int is_member(const char *p) {
    const char *b = strrchr(p, '/'); b = b ? b + 1 : p;
    return !strcmp(b, "f1.txt") || !strcmp(b, "f2.txt");
}
static int intercept(int dstfd, const char *src, const char *dst) {
    const char *b = strrchr(src, '/'); b = b ? b + 1 : src;
    char full[4096];
    if (dst[0] == '/') snprintf(full, sizeof full, "%s", dst);
    else {
        char proc[64], parent[4096];
        snprintf(proc, sizeof proc, "/proc/self/fd/%d", dstfd);
        ssize_t n = readlink(proc, parent, sizeof parent - 1);
        if (n < 0) snprintf(full, sizeof full, "%s", dst);
        else { parent[n] = 0; snprintf(full, sizeof full, "%s/%s", parent, dst); }
    }
    if (strstr(b, ".perform-unzip-backup-") && first[0] && !strcmp(full, first)
        && getenv("R17_ROLLBACK_FAIL")) { errno = EIO; return -1; }
    if (strstr(b, ".perform-unzip-") && !strstr(b, "backup") && is_member(full)) {
        if (!published) { published = 1; snprintf(first, sizeof first, "%s", full); }
        else if (strcmp(full, first)) {
            const char *mode = getenv("R17_CONCURRENT");
            if (mode) {
                if (!strcmp(mode, "replace")) {
                    unlink(first);
                    int fd = open(first, O_WRONLY|O_CREAT|O_EXCL, 0644);
                    if (fd >= 0) { (void)write(fd, "CONCURRENT_REPLACE", 18); close(fd); }
                } else {
                    int fd = open(first, O_WRONLY|O_APPEND);
                    if (fd >= 0) { (void)write(fd, "_APPENDED", 9); close(fd); }
                }
            }
            const char *mark = getenv("R17_MARK");
            if (mark) { int fd = open(mark, O_WRONLY|O_CREAT|O_TRUNC, 0600);
                if (fd >= 0) { (void)write(fd, first, strlen(first)); close(fd); } }
            const char *attempts = getenv("R17_ATTEMPTS");
            if (attempts) { int fd = open(attempts, O_WRONLY|O_CREAT|O_APPEND, 0600);
                if (fd >= 0) { (void)write(fd, "1\n", 2); close(fd); } }
            errno = EACCES; return -1;
        }
    }
    return 0;
}
int rename(const char *a, const char *b) {
    static int (*real)(const char *, const char *);
    if (!real) real = dlsym(RTLD_NEXT, "rename");
    if (intercept(-1,a,b)) return -1;
    return real(a,b);
}
int renameat(int ad, const char *a, int bd, const char *b) {
    static int (*real)(int,const char *,int,const char *);
    if (!real) real = dlsym(RTLD_NEXT, "renameat");
    if (intercept(bd,a,b)) return -1;
    return real(ad,a,bd,b);
}
int renameat2(int ad, const char *a, int bd, const char *b, unsigned int flags) {
    static int (*real)(int,const char *,int,const char *,unsigned int);
    if (!real) real = dlsym(RTLD_NEXT, "renameat2");
    if (intercept(bd,a,b)) return -1;
    return real(ad,a,bd,b,flags);
}
pid_t waitpid(pid_t pid, int *status, int options) {
    static pid_t (*real)(pid_t, int *, int);
    if (!real) real = dlsym(RTLD_NEXT, "waitpid");
    pid_t got = real(pid, status, options);
    const char *mark = getenv("R17_EXIT_MARK");
    if (got > 0 && status && WIFEXITED(*status) && mark) {
        int code = WEXITSTATUS(*status);
        int fd = open(mark, O_WRONLY|O_CREAT|O_TRUNC, 0600);
        if (fd >= 0) { char buf[32]; int n = snprintf(buf, sizeof buf, "%d", code);
            (void)write(fd, buf, (size_t)n); close(fd); }
    }
    return got;
}
'''


class TestR17Wave(test_d.StageDTestBase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='per47-r17-')
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / 'job.perform'
        self.plan = self.base / 'plan'
        self.env = dict(os.environ, PATH=str(self.base) + os.pathsep + os.environ['PATH'])

    def prepare(self, src):
        self.source.write_text(src, encoding='utf-8')
        rc, steps, _ = compiler.compile_bundle(self.source)
        self.assertEqual(rc, 0, src)
        self.plan.write_bytes(steps[0][1][0])
        return [self.plan_runner, self.plan]

    def run_src(self, src, env=None, timeout=20):
        return subprocess.run(self.prepare(src), cwd=self.base, env=env or self.env,
                              capture_output=True, timeout=timeout)

    def so(self, name, code):
        src = self.base / (name + '.c')
        out = self.base / (name + '.so')
        src.write_text(code)
        cc = subprocess.run(['gcc', '-shared', '-fPIC', '-O2', '-Wall', '-Wextra',
                             str(src), '-ldl', '-o', str(out)], capture_output=True)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        return out

    def unzip_src(self, dest, tgz, parallel=False):
        step = f'zip and unzip\n  unzip\n  "{dest}"\n  "{tgz}"\n'
        if parallel:
            return ('do several at once\n  1\n  repeat\n    "one"\n' +
                    ''.join('    ' + line for line in step.splitlines(True)))
        return step

    def pair(self, subdir='dest', extra=()):
        dest = self.base / subdir
        dest.mkdir()
        (dest / 'f1.txt').write_bytes(b'ORIG_F1')
        (dest / 'f2.txt').write_bytes(b'ORIG_F2')
        tgz = self.base / (subdir + '.tgz')
        test_r16_wave.make_tgz(tgz, [('f1.txt', b'NEW_F1', 0o644, None),
                                      ('f2.txt', b'NEW_F2', 0o644, None), *extra])
        return dest, tgz

    def injected_pair(self, mode=None, rollback=False, extra=(), parallel=False):
        dest, tgz = self.pair('dest', extra)
        mark = self.base / 'publish-mark'
        env = dict(self.env, LD_PRELOAD=str(self.so('rename_hook', RENAME_HOOK)), R17_MARK=str(mark))
        if mode: env['R17_CONCURRENT'] = mode
        if rollback: env['R17_ROLLBACK_FAIL'] = '1'
        if parallel: env['R17_EXIT_MARK'] = str(self.base / 'worker-exit')
        r = self.run_src(self.unzip_src(dest, tgz, parallel), env=env)
        self.assertTrue(mark.exists(), f'publish hook never fired: {r.stderr!r}')
        first = Path(mark.read_text())
        self.assertIn(first.name, ('f1.txt', 'f2.txt'))
        if not parallel:
            self.assertNotEqual(r.returncode, 0, r.stderr)
        return dest, r, first

    def test_01_r17_1_rollback_rename_failure_preserves_backup(self):
        dest, _, first = self.injected_pair(rollback=True)
        backups = list(dest.glob('.perform-unzip-backup-*'))
        self.assertTrue(backups)
        self.assertIn((b'ORIG_F1' if first.name == 'f1.txt' else b'ORIG_F2'),
                      [p.read_bytes() for p in backups])

    def test_02_r17_2_symlink_rejects_readonly_0444_0000(self):
        drop = None
        if os.geteuid() == 0:
            import pwd
            nobody = pwd.getpwnam('nobody')
            self.base.chmod(0o755)
            def drop():
                os.setgroups([])
                os.setgid(nobody.pw_gid)
                os.setuid(nobody.pw_uid)
            probe = subprocess.run([sys.executable, '-c', 'import os; print(os.geteuid())'],
                                   cwd=self.base, preexec_fn=drop, capture_output=True)
            if probe.returncode != 0 or probe.stdout.strip() != str(nobody.pw_uid).encode():
                self.skipTest('root bypasses DAC and dropping to nobody failed for the test subprocess')
            # StageDTestBase builds the runner under a private 0700 temp parent.
            import shutil
            runner_dir = self.base / 'runner'; runner_dir.mkdir(mode=0o755)
            runner_dir.chmod(0o755)
            self.plan_runner = runner_dir / 'plan_runner'
            shutil.copy2(type(self).plan_runner, self.plan_runner)
            access = subprocess.run([sys.executable, '-c',
                                     'import os,sys; assert os.access(sys.argv[1], os.X_OK)',
                                     str(self.plan_runner)], preexec_fn=drop, capture_output=True)
            if access.returncode != 0:
                self.skipTest('root bypasses DAC and the nobody subprocess cannot execute plan_runner')
        dest = self.base / 'dest'; dest.mkdir()
        if drop: dest.chmod(0o777)
        for name, mode in (('ro.txt', 0o444), ('zero.txt', 0o000)):
            with self.subTest(name=name):
                path = dest / name; path.write_bytes(name.encode()); path.chmod(mode)
                try:
                    tgz = self.base / (name + '.tgz')
                    test_r16_wave.make_tgz(tgz, [(name, None, 0o777, '/etc/hostname')])
                    if drop:
                        cmd = self.prepare(self.unzip_src(dest, tgz))
                        self.plan.chmod(0o644)
                        r = subprocess.run(cmd, cwd=self.base, env=self.env, preexec_fn=drop,
                                           capture_output=True, timeout=20)
                    else:
                        r = self.run_src(self.unzip_src(dest, tgz))
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(b'zip and unzip could not unpack', r.stderr)
                    self.assertNotIn(b'Permission denied', r.stderr)
                    self.assertFalse(path.is_symlink())
                    self.assertTrue(path.is_file())
                finally:
                    if path.is_symlink():
                        path.unlink()
                    elif path.exists():
                        path.chmod(0o644)
                self.assertEqual(path.read_bytes(), name.encode())

    def test_03_r17_3_rollback_skips_concurrent_replace_and_append(self):
        for mode, expected in (('replace', b'CONCURRENT_REPLACE'), ('append', b'_APPENDED')):
            with self.subTest(mode=mode):
                # Each subcase gets a fresh destination and compiled program.
                if (self.base / 'dest').exists():
                    import shutil
                    shutil.rmtree(self.base / 'dest')
                _, _, first = self.injected_pair(mode=mode)
                data = first.read_bytes()
                self.assertEqual(data, expected) if mode == 'replace' else self.assertTrue(data.endswith(expected))

    def test_04_r17_4_two_entries_same_resolved_target(self):
        dest = self.base / 'dest'; dest.mkdir()
        (dest / 'b.txt').write_bytes(b'OLD')
        (dest / 'a.txt').symlink_to('b.txt')
        tgz = self.base / 'same.tgz'
        test_r16_wave.make_tgz(tgz, [('a.txt', b'FROM_A', 0o644, None),
                                      ('b.txt', b'FROM_B', 0o644, None)])
        r = self.run_src(self.unzip_src(dest, tgz))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn((dest / 'b.txt').read_bytes(), (b'FROM_A', b'FROM_B'))
        self.assertEqual(os.readlink(dest / 'a.txt'), 'b.txt')

    def test_05_r17_5_zip_backup_symlink_when_link_fails(self):
        hook = r'''#define _GNU_SOURCE
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include <dlfcn.h>
#include <stdio.h>
int link(const char*a,const char*b){(void)a;(void)b;errno=getenv("R17_EXDEV")?EXDEV:EPERM;return -1;}
int linkat(int a,const char*b,int c,const char*d,int e){(void)a;(void)b;(void)c;(void)d;(void)e;errno=getenv("R17_EXDEV")?EXDEV:EPERM;return -1;}
int rename(const char*a,const char*b){static int(*real)(const char*,const char*);if(!real)real=dlsym(RTLD_NEXT,"rename");if(getenv("R17_FAIL_FILE")&&strstr(a,".perform-unzip-")&&!strstr(a,"backup")&&strstr(b,"second.txt")){errno=EACCES;return -1;}int rc=real(a,b);if(!rc&&strstr(a,".perform-unzip-")&&strstr(b,"/lnk")&&getenv("R17_SYM_MARK")){FILE*fp=fopen(getenv("R17_SYM_MARK"),"w");if(fp){fputs("published",fp);fclose(fp);}}return rc;}
int renameat(int ad,const char*a,int bd,const char*b){static int(*real)(int,const char*,int,const char*);if(!real)real=dlsym(RTLD_NEXT,"renameat");if(getenv("R17_FAIL_FILE")&&strstr(a,".perform-unzip-")&&!strstr(a,"backup")&&!strcmp(b,"second.txt")){FILE*fp=fopen(getenv("R17_FAIL_FILE"),"w");if(fp){fputs("fired",fp);fclose(fp);}errno=EACCES;return -1;}int rc=real(ad,a,bd,b);if(!rc&&strstr(a,".perform-unzip-")&&!strcmp(b,"lnk")&&getenv("R17_SYM_MARK")){FILE*fp=fopen(getenv("R17_SYM_MARK"),"w");if(fp){fputs("published",fp);fclose(fp);}}return rc;}
int renameat2(int ad,const char*a,int bd,const char*b,unsigned int f){static int(*real)(int,const char*,int,const char*,unsigned int);if(!real)real=dlsym(RTLD_NEXT,"renameat2");if(getenv("R17_FAIL_FILE")&&strstr(a,".perform-unzip-")&&!strstr(a,"backup")&&!strcmp(b,"second.txt")){FILE*fp=fopen(getenv("R17_FAIL_FILE"),"w");if(fp){fputs("fired",fp);fclose(fp);}errno=EACCES;return -1;}return real(ad,a,bd,b,f);}
'''
        so = self.so('link_hook', hook)
        for cross in (False, True):
            for failing in (False, True):
                with self.subTest(cross=cross, failing=failing):
                    dest = self.base / f'dest_{cross}_{failing}'; dest.mkdir()
                    link = dest / 'lnk'; link.symlink_to('/tmp/r17_old_target')
                    tgz = self.base / f'link_{cross}_{failing}.tgz'
                    entries = [('lnk', None, 0o777, '/tmp/r17_new_target')]
                    if failing: entries.append(('second.txt', b'NEW', 0o644, None))
                    test_r16_wave.make_tgz(tgz, entries)
                    env = dict(self.env, LD_PRELOAD=str(so))
                    if cross: env['R17_EXDEV'] = '1'
                    mark = self.base / f'fail_{cross}_{failing}'
                    sym_mark = self.base / f'sym_{cross}_{failing}'
                    env['R17_SYM_MARK'] = str(sym_mark)
                    if failing: env['R17_FAIL_FILE'] = str(mark)
                    r = self.run_src(self.unzip_src(dest, tgz), env=env)
                    self.assertEqual(r.returncode == 0, not failing, r.stderr)
                    if failing: self.assertEqual(mark.read_text(), 'fired')
                    self.assertEqual(sym_mark.read_text(), 'published')
                    self.assertEqual(os.readlink(link), '/tmp/r17_old_target' if failing else '/tmp/r17_new_target')

    def test_06_r17_6_clean_rollback_resets_member_committed(self):
        # Wrap unzip in retry a step so catch_depth > 0 flows through
        # compose_runtime.c's member_committed exit-code path (0 clean vs 4 AT_ONCE_COMMITTED_OK;
        # uncaught step_rejected() pre-existing calls exit(1)).
        def retry_unzip(dest, tgz):
            return ('do several at once\n  1\n  repeat\n    "one"\n'
                    '    retry a step\n      2\n'
                    f'      zip and unzip\n        unzip\n        "{dest}"\n        "{tgz}"\n')
        import shutil
        # compose_runtime.c:5813 returns AT_ONCE_NO_REPLAY ('2') ahead of AT_ONCE_COMMITTED_OK ('4')
        # when incomplete rollback increments no_replay_active.
        for rollback, expected_exit in ((False, '0'), (True, '2')):
            dest, tgz = self.pair('dest')
            mark = self.base / 'publish-mark'
            attempts = self.base / 'attempts'
            if attempts.exists(): attempts.unlink()
            wexit = self.base / 'worker-exit'
            if wexit.exists():
                wexit.unlink()
            env = dict(self.env, LD_PRELOAD=str(self.so('rename_hook', RENAME_HOOK)),
                       R17_MARK=str(mark), R17_ATTEMPTS=str(attempts), R17_EXIT_MARK=str(wexit))
            if rollback:
                env['R17_ROLLBACK_FAIL'] = '1'
            r = self.run_src(retry_unzip(dest, tgz), env=env)
            self.assertTrue(mark.exists(), f'publish hook never fired: {r.stderr!r}')
            self.assertIn(b'zip and unzip could not unpack', r.stderr)
            self.assertEqual(len(attempts.read_text().splitlines()), 1 if rollback else 2)
            self.assertEqual(wexit.read_text(), expected_exit,
                             f'rollback={rollback} worker exit mismatch: {wexit.read_text()!r}')
            if not rollback:
                for n in (1, 2):
                    self.assertEqual((dest / f'f{n}.txt').read_bytes(), f'ORIG_F{n}'.encode())
                self.assertEqual(list(dest.glob('.perform-unzip-backup-*')), [])
            else:
                backups = list(dest.glob('.perform-unzip-backup-*'))
                self.assertEqual(len(backups), 1)
                first = Path(mark.read_text())
                self.assertEqual(backups[0].read_bytes(),
                                 b'ORIG_F1' if first.name == 'f1.txt' else b'ORIG_F2')
            shutil.rmtree(dest)

    def test_07_r17_7_download_parent_moved_no_temp_leak(self):
        started, release = threading.Event(), threading.Event()
        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'
            def do_GET(self):
                self.send_response(200); self.send_header('Content-Length', '8'); self.end_headers()
                self.wfile.write(b'PART'); self.wfile.flush(); started.set()
                if release.wait(10):
                    try: self.wfile.write(b'DONE'); self.wfile.flush()
                    except OSError: pass
            def log_message(self, *args): pass
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        dest = self.base / 'D'; dest.mkdir()
        # The test container has no curl executable; this adapter makes a real
        # HTTP request and honors Perform's --output argument and HTTP status.
        curl = self.base / 'curl'
        curl.write_text('''#!/usr/bin/env python3
import sys, urllib.request
args = sys.argv[1:]
with urllib.request.urlopen(args[-1], timeout=10) as response:
    with open(args[args.index('--output') + 1], 'wb') as out:
        while chunk := response.read(4):
            out.write(chunk)
    sys.stdout.write(str(response.status))
''')
        curl.chmod(0o755)
        src = f'download to a file\n  "http://127.0.0.1:{server.server_port}/x"\n  "{dest / "out.txt"}"\n  4\n'
        cmd = self.prepare(src)
        proc = subprocess.Popen(cmd, cwd=self.base, env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.assertTrue(started.wait(8), 'HTTP response did not start')
            old = self.base / 'D.old'; dest.rename(old); dest.mkdir(); (dest / 'keep.txt').write_bytes(b'INNOCENT')
            release.set(); _, err = proc.communicate(timeout=15)
            self.assertNotEqual(proc.returncode, 0, err)
            self.assertEqual([p.name for p in old.iterdir() if p.name.startswith('.perform-')], [])
            self.assertEqual((dest / 'keep.txt').read_bytes(), b'INNOCENT')
        finally:
            release.set()
            if proc.poll() is None: proc.kill(); proc.communicate()

    def test_08_r17_8_http_header_name_strict_tchar(self):
        port, proc = test_r16_wave._start_http_server(self, lambda p: (
            f'listen for HTTP\n  {p}\n  GET\n  "/r"\n  hand back a result\n    "OK"\n'
            '  POST\n  "/e"\n  hand back a result\n    last\n'))
        def request(raw):
            with socket.create_connection(('127.0.0.1', port), timeout=3) as s:
                s.settimeout(3); s.sendall(raw); chunks = []
                while True:
                    part = s.recv(4096)
                    if not part: return b''.join(chunks)
                    chunks.append(part)
        try:
            for name in (b'X\x80A', b'X(A)', b'X"A', b'X/A', b'X=A', b'X@A'):
                resp = request(b'GET /r HTTP/1.1\r\nHost: x\r\n' + name + b': ok\r\n\r\n')
                self.assertTrue(not resp or (resp.startswith(b'HTTP/') and
                                not resp.split(b'\r\n', 1)[0].split()[1].startswith(b'2')), (name, resp))
            good = request(b"GET /r HTTP/1.1\r\nHost: x\r\nX-Custom_1.test!#$%&'*+^`|~: ok\r\n\r\n")
            self.assertIn(b'200 OK', good)
            self.assertIn(b'200 OK', request(b'GET /r HTTP/1.1\r\nHost: x\r\nX-H: a\tb\r\n\r\n'))
            body = b'A\x00B'
            resp = request(b'POST /e HTTP/1.1\r\nHost: x\r\nContent-Length: 3\r\nContent-Length: 3\r\n\r\n' + body)
            self.assertIn(b'200 OK', resp); self.assertTrue(resp.endswith(body) or resp.endswith(body + b'\n'))
        finally:
            proc.terminate(); proc.wait(timeout=5)

    def test_09_r17_t1_table_json_grows_past_256mib(self):
        src = (ROOT / 'compiler/runtime/table_json.inc').read_text()
        start = src.index('static int append_table_input(')
        end = src.index('\n/* Piece 471.', start)
        function = src[start:end]
        harness = self.base / 'growth.c'; binary = self.base / 'growth'
        harness.write_text('#include <stdint.h>\n#include <stdlib.h>\n#include <string.h>\n#include <stdio.h>\n'
                           + function + '''\nint main(void) {
 char *data=NULL, *chunk=malloc(1048576); size_t len=0, cap=0;
 if(!chunk) return 2; memset(chunk, 'Z', 1048576);
 for(size_t i=0;i<263;i++) if(append_table_input(&data,&len,&cap,chunk,1048576)) return 3;
 int ok=len==263ULL*1048576 && data[0]=='Z' && data[256ULL*1048576]=='Z' && data[len-1]=='Z';
 free(data); free(chunk); return ok ? 0 : 4;
}\n''')
        cc = subprocess.run(['gcc', '-O2', '-Wall', '-Wextra', str(harness), '-o', str(binary)], capture_output=True)
        self.assertEqual(cc.returncode, 0, cc.stderr)
        r = subprocess.run([str(binary)], capture_output=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_10_r17_t2_retry_capture_both_memfd_and_mkostemp_fail_oom(self):
        so = self.so('retry_fail', '''#define _GNU_SOURCE
#include <errno.h>
#include <stddef.h>
int memfd_create(const char *n, unsigned int f){(void)n;(void)f;errno=ENOSYS;return -1;}
int mkostemp(char *p, int f){(void)p;(void)f;errno=ENOMEM;return -1;}
int mkostemp64(char *p, int f){(void)p;(void)f;errno=ENOMEM;return -1;}
''')
        env = dict(self.env, LD_PRELOAD=str(so))
        r = self.run_src('retry a step\n  2\n  read a file\n    "missing.txt"\n', env=env)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(r.stderr, b'the program ran out of memory\n')

    def test_11_r17_t3_mid_publish_failure_rollback_restores_bytes(self):
        dest, r, _ = self.injected_pair(extra=(('newsub', None, 0o755, None),
                                                 ('newsub/new.txt', b'NEW', 0o644, None)))
        self.assertIn(b'zip and unzip could not unpack', r.stderr)
        for n in (1, 2): self.assertEqual((dest / f'f{n}.txt').read_bytes(), f'ORIG_F{n}'.encode())
        self.assertFalse((dest / 'newsub').exists())
        self.assertEqual(list(dest.rglob('.perform-unzip-*')), [])


if __name__ == '__main__':
    unittest.main()
