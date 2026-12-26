/* The one command this program started. Not the command text.
   Not a command status. Stop reads it. A later start replaces it. */
static pid_t started_pid;
static int command_was_started;
/* Commands that stop asked to end, until waitpid reaps them.
   The stop step does not wait. The name is already clear.
   A later stop keeps the earlier pid so a child that ignored
   SIGTERM is still reaped. */
#define PID_LIST_INLINE 16

struct tracked_pid_list {
    pid_t inline_buf[PID_LIST_INLINE];
    pid_t *items;
    size_t cap;
};

static struct tracked_pid_list stopped_list = { {0}, stopped_list.inline_buf, PID_LIST_INLINE };
static struct tracked_pid_list worker_list = { {0}, worker_list.inline_buf, PID_LIST_INLINE };
static int running_command_ready;
static volatile sig_atomic_t worker_depth;
static volatile sig_atomic_t active_shutdown_grace_ms = 600;
static void (*perform_member_fatal_exit_cb)(void);

static void perform_fatal_oom_exit(const char *msg, size_t len) {
    if (msg != NULL && len > 0) {
        size_t off = 0;
        while (off < len) {
            ssize_t wrote = write(2, msg + off, len - off);
            if (wrote < 0 && errno == EINTR)
                continue;
            if (wrote <= 0)
                break;
            off += (size_t)wrote;
        }
    }
    if (perform_member_fatal_exit_cb != NULL)
        perform_member_fatal_exit_cb();
    exit(1);
}

static void pid_list_block_sigs(sigset_t *old_mask) {
    sigset_t block;
    sigemptyset(&block);
    sigaddset(&block, SIGCHLD);
    sigaddset(&block, SIGTERM);
    sigaddset(&block, SIGINT);
    sigaddset(&block, SIGHUP);
    sigaddset(&block, SIGQUIT);
    sigprocmask(SIG_BLOCK, &block, old_mask);
}

static void pid_list_restore_sigs(const sigset_t *old_mask) {
    sigprocmask(SIG_SETMASK, old_mask, NULL);
}

static int pid_list_add_locked(struct tracked_pid_list *list, pid_t pid) {
    size_t index;
    size_t new_cap;
    pid_t *next;
    pid_t *old_items;
    if (pid <= 0)
        return 0;
    for (index = 0; index < list->cap; index++) {
        if (list->items[index] == pid)
            return 0;
    }
    for (index = 0; index < list->cap; index++) {
        if (list->items[index] <= 0) {
            list->items[index] = pid;
            return 0;
        }
    }
    new_cap = list->cap * 2;
    if (new_cap <= list->cap)
        return -1;
    next = calloc(new_cap, sizeof *next);
    if (next == NULL)
        return -1;
    memcpy(next, list->items, list->cap * sizeof *next);
    next[list->cap] = pid;
    old_items = list->items;
    list->items = next;
    list->cap = new_cap;
    if (old_items != list->inline_buf)
        free(old_items);
    return 0;
}

static void pid_list_remove_locked(struct tracked_pid_list *list, pid_t pid) {
    size_t index;
    if (pid <= 0)
        return;
    for (index = 0; index < list->cap; index++) {
        if (list->items[index] == pid) {
            list->items[index] = 0;
            return;
        }
    }
}

static int track_worker_pid_locked(pid_t pid) {
    if (pid_list_add_locked(&worker_list, pid) != 0) {
        pid_t waited;
        (void)kill(-pid, SIGKILL);
        do {
            waited = waitpid(pid, NULL, 0);
        } while (waited < 0 && errno == EINTR);
        return -1;
    }
    return 0;
}

static int worker_shutdown_grace_ms(void) {
    /* do_once sets active_shutdown_grace_ms = 600 + max_remaining_once_depth * 150
       so every outer level strictly outlasts its direct worker by 150ms linearly
       at any nesting depth (siblings are killed in parallel). */
    int g = (int)active_shutdown_grace_ms;
    return g > 0 ? g : 600;
}

static int has_any_tracked_worker_locked(void) {
    sigset_t old_mask;
    size_t index;
    int found = 0;
    pid_list_block_sigs(&old_mask);
    for (index = 0; index < worker_list.cap; index++) {
        if (worker_list.items[index] > 0) {
            found = 1;
            break;
        }
    }
    pid_list_restore_sigs(&old_mask);
    return found;
}

static void reset_worker_pids_in_child(void) {
    memset(worker_list.inline_buf, 0, sizeof worker_list.inline_buf);
    worker_list.items = worker_list.inline_buf;
    worker_list.cap = PID_LIST_INLINE;
    memset(stopped_list.inline_buf, 0, sizeof stopped_list.inline_buf);
    stopped_list.items = stopped_list.inline_buf;
    stopped_list.cap = PID_LIST_INLINE;
    /* Preserve started_pid and command_was_started for spec §41
       (stop a running command inside a worker stops the started command). */
    active_fetch_pgid = 0;
    active_cmd_pid = 0;
    active_started_pid = 0;
    active_sql_temp_on = 0;
    for (size_t ti = 0; ti < ACTIVE_TEMP_FILE_COUNT; ti++) {
        active_temp_files[ti].active = 0;
        active_temp_files[ti].fd = -1;
    }
    for (size_t ti = 0; ti < ACTIVE_TEMP_DIR_COUNT; ti++)
        active_temp_dirs[ti].active = 0;
    in_member_child = 1;
    if (worker_depth < 16)
        worker_depth++;
    active_shutdown_grace_ms = 600;
    member_committed = 0;
}

static void signal_worker_target(pid_t pid, int sig) {
    /* Never fall back to kill(pid, sig) after ESRCH: workers own a dedicated
       session/PGID, and a bare-PID fallback could signal an unrelated reused PID. */
    if (pid > 0)
        (void)kill(-pid, sig);
}

static void terminate_worker_list_unlocked(int grace_ms) {
    size_t index;
    int any;
    int steps;
    int max_steps = grace_ms > 0 ? (grace_ms + 9) / 10 : 0;
    pid_t waited;
    /* Step 1: SIGTERM every tracked worker process group together. */
    any = 0;
    for (index = 0; index < worker_list.cap; index++) {
        pid_t pid = worker_list.items[index];
        if (pid <= 0)
            continue;
        signal_worker_target(pid, SIGTERM);
        any = 1;
    }
    /* Step 2: bounded grace poll using WNOWAIT so zombie leaders pin their PGID
       until Step 3 delivers SIGKILL to any surviving TERM-ignoring descendants. */
    for (steps = 0; any && steps < max_steps; steps++) {
        struct timeval tv;
        any = 0;
        for (index = 0; index < worker_list.cap; index++) {
            pid_t pid = worker_list.items[index];
            siginfo_t si;
            int wrc;
            if (pid <= 0)
                continue;
            memset(&si, 0, sizeof si);
            do {
                wrc = waitid(P_PID, (id_t)pid, &si, WEXITED | WNOHANG | WNOWAIT);
            } while (wrc < 0 && errno == EINTR);
            if (wrc < 0 && errno == ECHILD) {
                worker_list.items[index] = 0;
                continue;
            }
            if (wrc == 0 && si.si_pid == 0)
                any = 1;
        }
        if (!any)
            break;
        tv.tv_sec = 0;
        tv.tv_usec = 10000;
        (void)select(0, NULL, NULL, NULL, &tv);
    }
    /* Step 3: unconditionally SIGKILL every still-tracked group while the zombie
       leader pins its PGID, then reap the direct child and clear the slot. */
    for (index = 0; index < worker_list.cap; index++) {
        pid_t pid = worker_list.items[index];
        if (pid <= 0)
            continue;
        signal_worker_target(pid, SIGKILL);
        do {
            waited = waitpid(pid, NULL, 0);
        } while (waited < 0 && errno == EINTR);
        worker_list.items[index] = 0;
    }
}

static void kill_and_reap_worker_batch(
    const pid_t *pids, int *alive, uint32_t count,
    int *statuses, pid_t *waited_out, int grace_ms
) {
    sigset_t old_mask;
    uint32_t i;
    int any = 0;
    int steps;
    int max_steps = grace_ms > 0 ? (grace_ms + 9) / 10 : 0;
    pid_list_block_sigs(&old_mask);
    /* Step 1: SIGTERM all still-alive workers together. */
    for (i = 0; i < count; i++) {
        waited_out[i] = 0;
        statuses[i] = 0;
        if (!alive[i])
            continue;
        signal_worker_target(pids[i], SIGTERM);
        any = 1;
    }
    /* Step 2: one shared bounded grace poll with WNOWAIT (zombies pin PGIDs). */
    for (steps = 0; any && steps < max_steps; steps++) {
        struct timeval tv;
        any = 0;
        for (i = 0; i < count; i++) {
            siginfo_t si;
            int wrc;
            if (!alive[i])
                continue;
            memset(&si, 0, sizeof si);
            do {
                wrc = waitid(P_PID, (id_t)pids[i], &si, WEXITED | WNOHANG | WNOWAIT);
            } while (wrc < 0 && errno == EINTR);
            if (wrc < 0 && errno == ECHILD) {
                pid_list_remove_locked(&worker_list, pids[i]);
                alive[i] = 0;
                continue;
            }
            if (wrc == 0 && si.si_pid == 0)
                any = 1;
        }
        if (!any)
            break;
        tv.tv_sec = 0;
        tv.tv_usec = 10000;
        (void)select(0, NULL, NULL, NULL, &tv);
    }
    /* Step 3: SIGKILL every group still alive/pinned, then reap leaders and clear. */
    for (i = 0; i < count; i++) {
        pid_t waited;
        if (!alive[i])
            continue;
        signal_worker_target(pids[i], SIGKILL);
        do {
            waited = waitpid(pids[i], &statuses[i], 0);
        } while (waited < 0 && errno == EINTR);
        pid_list_remove_locked(&worker_list, pids[i]);
        waited_out[i] = waited;
        alive[i] = 0;
    }
    pid_list_restore_sigs(&old_mask);
}

static void reap_stopped_command_unlocked(void) {
    size_t index;
    int status;
    pid_t reaped;
    for (index = 0; index < stopped_list.cap; index++) {
        if (stopped_list.items[index] <= 0)
            continue;
        do {
            reaped = waitpid(stopped_list.items[index], &status, WNOHANG);
        } while (reaped < 0 && errno == EINTR);
        if (reaped == stopped_list.items[index] || (reaped < 0 && errno == ECHILD))
            stopped_list.items[index] = 0;
    }
}

static void reap_stopped_command(void) {
    sigset_t old_mask;
    pid_list_block_sigs(&old_mask);
    reap_stopped_command_unlocked();
    pid_list_restore_sigs(&old_mask);
}

static void remember_stopped_command(pid_t pid) {
    sigset_t old_mask;
    if (pid <= 0)
        return;
    pid_list_block_sigs(&old_mask);
    reap_stopped_command_unlocked();
    if (pid_list_add_locked(&stopped_list, pid) != 0) {
        /* Extreme OOM fallback: never silently drop a stopped child. */
        pid_t waited;
        kill(pid, SIGKILL);
        do {
            waited = waitpid(pid, NULL, 0);
        } while (waited < 0 && errno == EINTR);
    }
    pid_list_restore_sigs(&old_mask);
}

static void on_stopped_child(int sig) {
    int saved = errno;
    (void)sig;
    reap_stopped_command_unlocked();
    errno = saved;
}

static void pid_list_kill_and_reap(struct tracked_pid_list *list) {
    size_t index;
    for (index = 0; index < list->cap; index++) {
        pid_t pid = list->items[index];
        pid_t waited;
        if (pid <= 0)
            continue;
        kill(pid, SIGKILL);
        do {
            waited = waitpid(pid, NULL, 0);
        } while (waited < 0 && errno == EINTR);
        list->items[index] = 0;
    }
}

static void reap_stopped_at_exit(void) {
    size_t index;
    int spins;
    int any;
    struct timespec pause;
    sigset_t old_mask;
    reap_stopped_command();
    pause.tv_sec = 0;
    pause.tv_nsec = 10000000L;
    for (spins = 0; spins < 20; spins++) {
        any = 0;
        pid_list_block_sigs(&old_mask);
        for (index = 0; index < stopped_list.cap; index++) {
            if (stopped_list.items[index] > 0) {
                any = 1;
                break;
            }
        }
        pid_list_restore_sigs(&old_mask);
        if (!any)
            break;
        nanosleep(&pause, NULL);
        reap_stopped_command();
    }
    pid_list_block_sigs(&old_mask);
    pid_list_kill_and_reap(&stopped_list);
    terminate_worker_list_unlocked(worker_shutdown_grace_ms());
    pid_list_restore_sigs(&old_mask);
}

static void drain_fetch_group(pid_t pid) {
    struct timespec pause;
    int spins;
    pid_t waited;
    if (pid <= 0)
        return;
    for (;;) {
        waited = waitpid(-pid, NULL, WNOHANG);
        if (waited > 0 || (waited < 0 && errno == EINTR))
            continue;
        break;
    }
    if (waited == 0) {
        pause.tv_sec = 0;
        pause.tv_nsec = 10000000L;
        for (spins = 0; spins < 5; spins++) {
            nanosleep(&pause, NULL);
            for (;;) {
                waited = waitpid(-pid, NULL, WNOHANG);
                if (waited > 0 || (waited < 0 && errno == EINTR))
                    continue;
                break;
            }
            if (waited < 0 && errno == ECHILD)
                return;
        }
        kill(-pid, SIGKILL);
        for (;;) {
            waited = waitpid(-pid, NULL, 0);
            if (waited < 0 && errno == EINTR)
                continue;
            if (waited < 0)
                break;
        }
    }
}

static void kill_cmd_tree_sig_safe(pid_t cpid);

static void cleanup_children_for_fatal_exit(void) {
    sigset_t old_mask;
    pid_t pgid;
    pid_t cpid;
    pid_t waited;
    pid_list_block_sigs(&old_mask);
    pgid = (pid_t)active_fetch_pgid;
    if (pgid > 0) {
        kill(-pgid, SIGKILL);
        for (;;) {
            waited = waitpid(-pgid, NULL, 0);
            if (waited < 0 && errno == EINTR)
                continue;
            if (waited < 0)
                break;
        }
        active_fetch_pgid = 0;
    }
    cpid = (pid_t)active_cmd_pid;
    if (cpid > 0) {
        active_cmd_pid = 0;
        kill_cmd_tree_sig_safe(cpid);
    }
    pid_list_kill_and_reap(&stopped_list);
    terminate_worker_list_unlocked(worker_shutdown_grace_ms());
    pid_list_restore_sigs(&old_mask);
}

struct perform_linux_dirent64 {
    uint64_t d_ino;
    int64_t d_off;
    unsigned short d_reclen;
    unsigned char d_type;
    char d_name[];
};

static void rm_tree_at_sig_safe(int dirfd) {
    char buf[4096];
    struct stat root, child;
    int fd;
    if (fstat(dirfd, &root) != 0)
        return;
    fd = openat(dirfd, ".", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return;
    while (fchmod(fd, 0700) < 0 && errno == EINTR) {}
    for (;;) {
        long nread, pos;
        int descended = 0;
        do {
            nread = syscall(SYS_getdents64, fd, buf, sizeof buf);
        } while (nread < 0 && errno == EINTR);
        if (nread > 0) {
            for (pos = 0; pos < nread; ) {
                struct perform_linux_dirent64 *d =
                    (struct perform_linux_dirent64 *)(buf + pos);
                int is_dir = d->d_type == DT_DIR;
                pos += d->d_reclen;
                if (d->d_name[0] == '.' && (d->d_name[1] == '\0'
                    || (d->d_name[1] == '.' && d->d_name[2] == '\0')))
                    continue;
                if (d->d_type == DT_UNKNOWN) {
                    struct stat st;
                    int result;
                    do {
                        result = fstatat(fd, d->d_name, &st, AT_SYMLINK_NOFOLLOW);
                    } while (result < 0 && errno == EINTR);
                    is_dir = result == 0 && S_ISDIR(st.st_mode);
                }
                if (is_dir) {
                    int subfd;
                    do {
                        subfd = openat(fd, d->d_name,
                                       O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
                    } while (subfd < 0 && errno == EINTR);
                    if (subfd >= 0) {
                        /* Resume after this entry when we return from the child. */
                        if (lseek(fd, d->d_off, SEEK_SET) >= 0) {
                            close(fd);
                            fd = subfd;
                            descended = 1;
                            break;
                        }
                        close(subfd);
                    }
                    while (unlinkat(fd, d->d_name, AT_REMOVEDIR) < 0
                           && errno == EINTR) {}
                } else {
                    while (unlinkat(fd, d->d_name, 0) < 0 && errno == EINTR) {}
                }
            }
            if (descended) {
                while (fchmod(fd, 0700) < 0 && errno == EINTR) {}
                continue;
            }
            continue;
        }
        if (fstat(fd, &child) != 0
            || (child.st_dev == root.st_dev && child.st_ino == root.st_ino))
            break;
        {
            int parent;
            int found = 0;
            do {
                parent = openat(fd, "..", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            } while (parent < 0 && errno == EINTR);
            if (parent < 0)
                break;
            for (;;) {
                do {
                    nread = syscall(SYS_getdents64, parent, buf, sizeof buf);
                } while (nread < 0 && errno == EINTR);
                if (nread <= 0)
                    break;
                for (pos = 0; pos < nread; ) {
                    struct perform_linux_dirent64 *d =
                        (struct perform_linux_dirent64 *)(buf + pos);
                    struct stat st;
                    int result;
                    pos += d->d_reclen;
                    if (d->d_name[0] == '.' && (d->d_name[1] == '\0'
                        || (d->d_name[1] == '.' && d->d_name[2] == '\0')))
                        continue;
                    do {
                        result = fstatat(parent, d->d_name, &st, AT_SYMLINK_NOFOLLOW);
                    } while (result < 0 && errno == EINTR);
                    if (result == 0 && st.st_dev == child.st_dev
                        && st.st_ino == child.st_ino) {
                        while (unlinkat(parent, d->d_name, AT_REMOVEDIR) < 0
                               && errno == EINTR) {}
                        /* The parent scan continues after this child even on failure. */
                        found = lseek(parent, d->d_off, SEEK_SET) >= 0;
                        break;
                    }
                }
                if (found)
                    break;
            }
            close(fd);
            fd = parent;
            if (!found)
                break;
        }
    }
    close(fd);
}

static int parse_proc_stat_ppid_pgrp(
    int proc_fd, pid_t pid, pid_t *ppid_out, pid_t *pgrp_out
) {
    char path[32];
    char rev[16];
    char buf[512];
    size_t n = 0;
    size_t p = 0;
    unsigned long v = (unsigned long)pid;
    int fd;
    ssize_t got;
    ssize_t rpar = -1;
    size_t idx;
    long ppid = 0;
    long pgrp = 0;
    if (pid <= 0)
        return -1;
    while (v > 0 && n < sizeof rev) {
        rev[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    if (n == 0 || n + 6 >= sizeof path)
        return -1;
    while (n > 0)
        path[p++] = rev[--n];
    path[p++] = '/';
    path[p++] = 's';
    path[p++] = 't';
    path[p++] = 'a';
    path[p++] = 't';
    path[p] = '\0';
    fd = openat(proc_fd, path, O_RDONLY | O_CLOEXEC);
    if (fd < 0)
        return -1;
    do {
        got = read(fd, buf, sizeof buf - 1);
    } while (got < 0 && errno == EINTR);
    close(fd);
    if (got <= 0)
        return -1;
    buf[got] = '\0';
    for (idx = (size_t)got; idx > 0; idx--) {
        if (buf[idx - 1] == ')') {
            rpar = (ssize_t)(idx - 1);
            break;
        }
    }
    if (rpar < 0 || (size_t)rpar + 2 >= (size_t)got || buf[rpar + 1] != ' ')
        return -1;
    idx = (size_t)rpar + 2;
    while (idx < (size_t)got && buf[idx] != ' ')
        idx++;
    while (idx < (size_t)got && buf[idx] == ' ')
        idx++;
    if (idx >= (size_t)got || buf[idx] < '0' || buf[idx] > '9')
        return -1;
    while (idx < (size_t)got && buf[idx] >= '0' && buf[idx] <= '9') {
        ppid = ppid * 10 + (buf[idx] - '0');
        idx++;
    }
    while (idx < (size_t)got && buf[idx] == ' ')
        idx++;
    if (idx >= (size_t)got || buf[idx] < '0' || buf[idx] > '9')
        return -1;
    while (idx < (size_t)got && buf[idx] >= '0' && buf[idx] <= '9') {
        pgrp = pgrp * 10 + (buf[idx] - '0');
        idx++;
    }
    *ppid_out = (pid_t)ppid;
    *pgrp_out = (pid_t)pgrp;
    return 0;
}

static void kill_cmd_tree_sig_safe_impl(pid_t cpid, int skip_self) {
    pid_t my_pid = getpid();
    pid_t seen[512];
    size_t seen_count = 0;
    int cpid_is_ours = 0;
    int proc_fd;
    pid_t cppid = 0, cpgrp = 0;
    char buf[4096];
    int pass;
    size_t i;

    proc_fd = open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (proc_fd < 0) {
        if (!skip_self) {
            kill(cpid, SIGKILL);
            for (;;) {
                pid_t w = waitpid(cpid, NULL, 0);
                if (w < 0 && errno == EINTR)
                    continue;
                break;
            }
        }
        return;
    }

    if (skip_self) {
        seen[seen_count++] = cpid;
    } else if (parse_proc_stat_ppid_pgrp(proc_fd, cpid, &cppid, &cpgrp) == 0
               && cppid == my_pid) {
        (void)cpgrp;
        cpid_is_ours = 1;
        seen[seen_count++] = cpid;
        (void)kill(cpid, SIGSTOP);
    }

    for (pass = 0; pass < 16; pass++) {
        int added = 0;
        if (lseek(proc_fd, 0, SEEK_SET) != 0)
            break;
        for (;;) {
            long nread = syscall(SYS_getdents64, proc_fd, buf, sizeof buf);
            long pos;
            if (nread < 0 && errno == EINTR)
                continue;
            if (nread <= 0)
                break;
            for (pos = 0; pos < nread; ) {
                struct perform_linux_dirent64 *d =
                    (struct perform_linux_dirent64 *)(buf + pos);
                const char *nm = d->d_name;
                pid_t p = 0;
                pid_t ppid = 0;
                pid_t pgrp = 0;
                int digits = 1;
                int already = 0;
                int match = 0;
                size_t k;
                pos += d->d_reclen;
                if (nm[0] < '1' || nm[0] > '9')
                    continue;
                for (k = 0; nm[k] != '\0'; k++) {
                    if (nm[k] < '0' || nm[k] > '9') {
                        digits = 0;
                        break;
                    }
                    p = p * 10 + (nm[k] - '0');
                }
                if (!digits || p <= 0 || p == my_pid || p == cpid)
                    continue;
                for (k = 0; k < seen_count; k++) {
                    if (seen[k] == p) {
                        already = 1;
                        break;
                    }
                }
                if (already)
                    continue;
                if (parse_proc_stat_ppid_pgrp(proc_fd, p, &ppid, &pgrp) != 0)
                    continue;
                (void)pgrp;
                for (k = 0; k < seen_count; k++) {
                    if (seen[k] == ppid) {
                        match = 1;
                        break;
                    }
                }
                if (!match)
                    continue;
                if (seen_count < sizeof seen / sizeof seen[0]) {
                    (void)kill(p, SIGSTOP);
                    seen[seen_count++] = p;
                    added = 1;
                } else {
                    (void)kill(p, SIGKILL);
                }
            }
        }
        if (!added)
            break;
    }
    close(proc_fd);

    for (i = seen_count; i > (skip_self ? (size_t)1 : (size_t)0); i--)
        (void)kill(seen[i - 1], SIGKILL);
    if (skip_self) {
        for (;;) {
            pid_t w = waitpid(-1, NULL, 0);
            if (w > 0 || (w < 0 && errno == EINTR))
                continue;
            break;
        }
    } else if (cpid_is_ours) {
        for (;;) {
            pid_t w = waitpid(cpid, NULL, 0);
            if (w < 0 && errno == EINTR)
                continue;
            break;
        }
    }
}

static void kill_cmd_tree_sig_safe(pid_t cpid) {
    kill_cmd_tree_sig_safe_impl(cpid, 0);
}

static void kill_reaper_children_sig_safe(void) {
    kill_cmd_tree_sig_safe_impl(getpid(), 1);
}

static size_t snapshot_direct_children_sig_safe(pid_t *out, size_t max_out) {
    int proc_fd;
    char buf[4096];
    pid_t my_pid = getpid();
    size_t count = 0;
    if (out == NULL || max_out == 0)
        return 0;
    proc_fd = open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (proc_fd < 0)
        return 0;
    for (;;) {
        long nread = syscall(SYS_getdents64, proc_fd, buf, sizeof buf);
        long pos;
        if (nread < 0 && errno == EINTR)
            continue;
        if (nread <= 0)
            break;
        for (pos = 0; pos < nread; ) {
            struct perform_linux_dirent64 *d =
                (struct perform_linux_dirent64 *)(buf + pos);
            const char *nm = d->d_name;
            pid_t p = 0, ppid = 0, pgrp = 0;
            int digits = 1;
            size_t k;
            pos += d->d_reclen;
            if (nm[0] < '1' || nm[0] > '9')
                continue;
            for (k = 0; nm[k] != '\0'; k++) {
                if (nm[k] < '0' || nm[k] > '9') {
                    digits = 0;
                    break;
                }
                p = p * 10 + (nm[k] - '0');
            }
            if (!digits || p <= 0 || p == my_pid)
                continue;
            if (parse_proc_stat_ppid_pgrp(proc_fd, p, &ppid, &pgrp) != 0)
                continue;
            (void)pgrp;
            if (ppid == my_pid && count < max_out)
                out[count++] = p;
        }
    }
    close(proc_fd);
    return count;
}

static int pid_is_excluded(pid_t p, const pid_t *exclude, size_t exclude_count) {
    size_t k;
    if (active_started_pid > 0 && p == (pid_t)active_started_pid)
        return 1;
    for (k = 0; k < exclude_count; k++) {
        if (exclude[k] == p)
            return 1;
    }
    for (k = 0; k < worker_list.cap; k++) {
        if (worker_list.items[k] == p)
            return 1;
    }
    for (k = 0; k < stopped_list.cap; k++) {
        if (stopped_list.items[k] == p)
            return 1;
    }
    return 0;
}

/* R30-1: Reap exited adopted subreaper children in a parallel worker without
   stealing the active command, started command, nested workers, or stopped
   commands. Fast-path with waitid(WNOWAIT); only scan /proc if the peeked
   zombie belongs to a tracked slot. */
static void reap_adopted_children_sig_safe(pid_t keep_pid) {
    sigset_t old_mask;
    siginfo_t si;
    int wrc;
    pid_list_block_sigs(&old_mask);
    for (;;) {
        memset(&si, 0, sizeof si);
        do {
            wrc = waitid(P_ALL, 0, &si, WEXITED | WNOHANG | WNOWAIT);
        } while (wrc < 0 && errno == EINTR);
        if (wrc < 0 || si.si_pid <= 0) {
            pid_list_restore_sigs(&old_mask);
            return;
        }
        if (si.si_pid != keep_pid
            && si.si_pid != (pid_t)active_cmd_pid
            && !pid_is_excluded(si.si_pid, NULL, 0)) {
            pid_t w;
            do {
                w = waitpid(si.si_pid, NULL, WNOHANG);
            } while (w < 0 && errno == EINTR);
            if (w == si.si_pid)
                continue;
            pid_list_restore_sigs(&old_mask);
            return;
        }
        break;
    }

    {
        int proc_fd = open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        pid_t my_pid = getpid();
        char buf[4096];
        if (proc_fd < 0) {
            pid_list_restore_sigs(&old_mask);
            return;
        }
        for (;;) {
            long nread = syscall(SYS_getdents64, proc_fd, buf, sizeof buf);
            long pos;
            if (nread < 0 && errno == EINTR)
                continue;
            if (nread <= 0)
                break;
            for (pos = 0; pos < nread; ) {
                struct perform_linux_dirent64 *d =
                    (struct perform_linux_dirent64 *)(buf + pos);
                const char *nm = d->d_name;
                pid_t p = 0, ppid = 0, pgrp = 0;
                int digits = 1;
                size_t k;
                pos += d->d_reclen;
                if (nm[0] < '1' || nm[0] > '9')
                    continue;
                for (k = 0; nm[k] != '\0'; k++) {
                    if (nm[k] < '0' || nm[k] > '9') {
                        digits = 0;
                        break;
                    }
                    p = p * 10 + (nm[k] - '0');
                }
                if (!digits || p <= 0 || p == my_pid || p == keep_pid
                    || p == (pid_t)active_cmd_pid
                    || pid_is_excluded(p, NULL, 0))
                    continue;
                if (parse_proc_stat_ppid_pgrp(proc_fd, p, &ppid, &pgrp) != 0)
                    continue;
                (void)pgrp;
                if (ppid == my_pid) {
                    pid_t w;
                    do {
                        w = waitpid(p, NULL, WNOHANG);
                    } while (w < 0 && errno == EINTR);
                }
            }
        }
        close(proc_fd);
    }
    pid_list_restore_sigs(&old_mask);
}

static void kill_new_reaper_children_sig_safe(const pid_t *exclude, size_t exclude_count) {
    int proc_fd;
    pid_t my_pid = getpid();
    pid_t direct[512];
    size_t direct_count = 0;
    pid_t seen[512];
    size_t seen_count = 0;
    char buf[4096];
    int pass;
    size_t i;

    proc_fd = open("/proc", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (proc_fd < 0)
        return;

    seen[seen_count++] = my_pid;
    for (pass = 0; pass < 16; pass++) {
        int added = 0;
        if (lseek(proc_fd, 0, SEEK_SET) != 0)
            break;
        for (;;) {
            long nread = syscall(SYS_getdents64, proc_fd, buf, sizeof buf);
            long pos;
            if (nread < 0 && errno == EINTR)
                continue;
            if (nread <= 0)
                break;
            for (pos = 0; pos < nread; ) {
                struct perform_linux_dirent64 *d =
                    (struct perform_linux_dirent64 *)(buf + pos);
                const char *nm = d->d_name;
                pid_t p = 0, ppid = 0, pgrp = 0;
                int digits = 1, already = 0, match = 0;
                size_t k;
                pos += d->d_reclen;
                if (nm[0] < '1' || nm[0] > '9')
                    continue;
                for (k = 0; nm[k] != '\0'; k++) {
                    if (nm[k] < '0' || nm[k] > '9') {
                        digits = 0;
                        break;
                    }
                    p = p * 10 + (nm[k] - '0');
                }
                if (!digits || p <= 0 || p == my_pid)
                    continue;
                for (k = 0; k < seen_count; k++) {
                    if (seen[k] == p) {
                        already = 1;
                        break;
                    }
                }
                if (already)
                    continue;
                if (parse_proc_stat_ppid_pgrp(proc_fd, p, &ppid, &pgrp) != 0)
                    continue;
                (void)pgrp;
                if (ppid == my_pid && pid_is_excluded(p, exclude, exclude_count))
                    continue;
                for (k = 0; k < seen_count; k++) {
                    if (seen[k] == ppid) {
                        match = 1;
                        break;
                    }
                }
                if (!match)
                    continue;
                if (seen_count < sizeof seen / sizeof seen[0]) {
                    (void)kill(p, SIGSTOP);
                    seen[seen_count++] = p;
                    if (ppid == my_pid && direct_count < sizeof direct / sizeof direct[0])
                        direct[direct_count++] = p;
                    added = 1;
                } else {
                    (void)kill(p, SIGKILL);
                }
            }
        }
        if (!added)
            break;
    }
    close(proc_fd);

    for (i = seen_count; i > 1; i--)
        (void)kill(seen[i - 1], SIGKILL);
    for (i = 0; i < direct_count; i++) {
        for (;;) {
            pid_t w = waitpid(direct[i], NULL, 0);
            if (w < 0 && errno == EINTR)
                continue;
            break;
        }
    }
}

static void on_term_signal(int sig) {
    int saved = errno;
    pid_t pgid = (pid_t)active_fetch_pgid;
    pid_t cpid = (pid_t)active_cmd_pid;
    pid_t spid;
    pid_t waited;
    if (pgid > 0) {
        kill(-pgid, SIGKILL);
        for (;;) {
            waited = waitpid(-pgid, NULL, 0);
            if (waited < 0 && errno == EINTR)
                continue;
            if (waited < 0)
                break;
        }
        active_fetch_pgid = 0;
    }
    if (cpid > 0) {
        active_cmd_pid = 0;
        kill_cmd_tree_sig_safe(cpid);
    }
    /* R25-2/6/7: slots are cleared per worker in reset_worker_pids_in_child(),
       so each process cleans only the children and staging files it owns. */
    spid = (pid_t)active_started_pid;
    if (spid > 0) {
        active_started_pid = 0;
        kill(-spid, SIGKILL);
        for (;;) {
            waited = waitpid(spid, NULL, 0);
            if (waited < 0 && errno == EINTR)
                continue;
            break;
        }
    }
    if (active_sql_temp_on) {
        active_sql_temp_on = 0;
        __atomic_signal_fence(__ATOMIC_ACQUIRE);
        unlink(active_sql_temp_path);
    }
    for (size_t ti = 0; ti < ACTIVE_TEMP_FILE_COUNT; ti++) {
        if (active_temp_files[ti].active) {
            int tfd;
            __atomic_signal_fence(__ATOMIC_ACQUIRE);
            tfd = (int)active_temp_files[ti].fd;
            active_temp_files[ti].active = 0;
            active_temp_files[ti].fd = -1;
            __atomic_signal_fence(__ATOMIC_ACQUIRE);
            (void)unlinkat(tfd, active_temp_files[ti].leaf, 0);
            if (ti == ACTIVE_TEMP_DB) {
                /* R27-4: remove SQLite journal/WAL/SHM siblings for staging DB. */
                char side[sizeof active_temp_files[ti].leaf + 16];
                size_t llen = 0;
                while (llen < sizeof active_temp_files[ti].leaf
                       && active_temp_files[ti].leaf[llen] != '\0')
                    llen++;
                if (llen > 0 && llen + 9 < sizeof side) {
                    memcpy(side, active_temp_files[ti].leaf, llen);
                    memcpy(side + llen, "-journal", 9);
                    (void)unlinkat(tfd, side, 0);
                    memcpy(side + llen, "-wal", 5);
                    (void)unlinkat(tfd, side, 0);
                    memcpy(side + llen, "-shm", 5);
                    (void)unlinkat(tfd, side, 0);
                }
            }
        }
    }
    for (size_t ti = 0; ti < ACTIVE_TEMP_DIR_COUNT; ti++) {
        if (active_temp_dirs[ti].active) {
            int dfd;
            __atomic_signal_fence(__ATOMIC_ACQUIRE);
            dfd = (int)active_temp_dirs[ti].fd;
            active_temp_dirs[ti].active = 0;
            __atomic_signal_fence(__ATOMIC_ACQUIRE);
            int subfd = openat(dfd, active_temp_dirs[ti].name,
                               O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (subfd >= 0) {
                rm_tree_at_sig_safe(subfd);
                close(subfd);
            }
            (void)unlinkat(dfd, active_temp_dirs[ti].name, AT_REMOVEDIR);
        }
    }
    pid_list_kill_and_reap(&stopped_list);
    terminate_worker_list_unlocked(worker_shutdown_grace_ms());
    signal(sig, SIG_DFL);
    errno = saved;
    raise(sig);
}

static void ensure_worker_term_handler(void) {
    struct sigaction term;
    memset(&term, 0, sizeof term);
    term.sa_handler = on_term_signal;
    sigemptyset(&term.sa_mask);
    sigaddset(&term.sa_mask, SIGCHLD);
    sigaddset(&term.sa_mask, SIGTERM);
    sigaddset(&term.sa_mask, SIGINT);
    sigaddset(&term.sa_mask, SIGHUP);
    sigaddset(&term.sa_mask, SIGQUIT);
    sigaddset(&term.sa_mask, SIGTTOU);
    /* Parents always terminate workers with SIGTERM; install unconditionally
       even if the parent started with SIGTERM set to SIG_IGN. */
    (void)sigaction(SIGTERM, &term, NULL);
}

static void prepare_running_command(void) {
    struct sigaction child;
    struct sigaction term;
    struct sigaction old;
    int signals[4];
    int index;
    if (running_command_ready)
        return;
    running_command_ready = 1;
    memset(&child, 0, sizeof child);
    child.sa_handler = on_stopped_child;
    sigemptyset(&child.sa_mask);
    sigaddset(&child.sa_mask, SIGCHLD);
    sigaddset(&child.sa_mask, SIGTERM);
    sigaddset(&child.sa_mask, SIGINT);
    sigaddset(&child.sa_mask, SIGHUP);
    sigaddset(&child.sa_mask, SIGQUIT);
    child.sa_flags = SA_RESTART | SA_NOCLDSTOP;
    sigaction(SIGCHLD, &child, NULL);
    atexit(reap_stopped_at_exit);
    memset(&term, 0, sizeof term);
    term.sa_handler = on_term_signal;
    sigemptyset(&term.sa_mask);
    sigaddset(&term.sa_mask, SIGCHLD);
    sigaddset(&term.sa_mask, SIGTERM);
    sigaddset(&term.sa_mask, SIGINT);
    sigaddset(&term.sa_mask, SIGHUP);
    sigaddset(&term.sa_mask, SIGQUIT);
    sigaddset(&term.sa_mask, SIGTTOU);
    signals[0] = SIGTERM;
    signals[1] = SIGINT;
    signals[2] = SIGHUP;
    signals[3] = SIGQUIT;
    for (index = 0; index < 4; index++) {
        if (sigaction(signals[index], NULL, &old) != 0)
            continue;
        if (old.sa_handler == SIG_IGN)
            continue;
        sigaction(signals[index], &term, NULL);
    }
}

__attribute__((constructor))
static void prepare_running_command_early(void) {
    prepare_running_command();
}

static int reject_start_command(const char *command, size_t length, int finish) {
    /* Piece 349. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. The composer holds
       any other finish. The command did not start, so the earlier
       status is gone. */
    static const char prefix[] =
        "start a command and leave it running could not start ";
    if (command != NULL && memchr(command, '\0', length) != NULL) {
        command = NULL;
        length = 0;
    }
    clear_kept_command();
    return hand_reason_text(prefix, command, length, finish);
}

static int reject_already_running(int finish) {
    /* Piece 349. The same stay rule. The first command keeps running.
       This start did not start, so the earlier status is gone. */
    static const char reason[] =
        "start a command and leave it running already has one running\n";
    clear_kept_command();
    return hand_reason(reason, sizeof reason - 1, finish);
}

static void clear_running_command(void) {
    command_was_started = 0;
    started_pid = 0;
    active_started_pid = 0;
}

/* One command at a time. A command that has ended leaves the name clear.
   A command that is still running does not. */
static int running_command_is_clear(void) {
    int status;
    pid_t reaped;
    if (!command_was_started)
        return 1;
    do {
        reaped = waitpid(started_pid, &status, WNOHANG);
    } while (reaped < 0 && errno == EINTR);
    if (reaped == 0)
        return 0;
    if (reaped == started_pid || (reaped < 0 && errno == ECHILD)) {
        clear_running_command();
        return 1;
    }
    return 0;
}

/* The command is started and this step returns. It does not wait.
   It does not keep the command text or a command status.
   The command's own output is not written. There is no log file. */
int start_a_command(
    const struct result_line *lines, size_t count,
    const struct result_line *env_names, size_t env_count,
    int finish
) {
    char **argv;
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    sigset_t defset;
    pid_t pid = 0;
    int err;
    const char *command;
    size_t command_length;
    prepare_running_command();
    reap_stopped_command();
    if (!running_command_is_clear())
        return reject_already_running(finish);
    if (lines == NULL || count == 0) {
        clear_kept_command();
        return 0;
    }
    command = lines[0].text;
    command_length = lines[0].length;
    argv = calloc(count + 1, sizeof(char *));
    if (argv == NULL)
        return reject_start_command(command, command_length, finish);
    for (size_t index = 0; index < count; index++) {
        if (memchr(lines[index].text, '\0', lines[index].length) != NULL) {
            free_argv(argv, count);
            return reject_start_command(command, command_length, finish);
        }
        argv[index] = malloc(lines[index].length + 1);
        if (argv[index] == NULL) {
            free_argv(argv, count);
            return reject_start_command(command, command_length, finish);
        }
        if (lines[index].length > 0)
            memcpy(argv[index], lines[index].text, lines[index].length);
        argv[index][lines[index].length] = '\0';
    }
    if (posix_spawn_file_actions_init(&actions) != 0) {
        free_argv(argv, count);
        return reject_start_command(command, command_length, finish);
    }
    if (posix_spawn_file_actions_addopen(
            &actions, 0, "/dev/null", O_RDWR, 0
        ) != 0
        || posix_spawn_file_actions_adddup2(&actions, 0, 1) != 0
        || posix_spawn_file_actions_adddup2(&actions, 0, 2) != 0) {
        posix_spawn_file_actions_destroy(&actions);
        free_argv(argv, count);
        return reject_start_command(command, command_length, finish);
    }
    if (posix_spawnattr_init(&attr) != 0) {
        posix_spawn_file_actions_destroy(&actions);
        free_argv(argv, count);
        return reject_start_command(command, command_length, finish);
    }
    sigemptyset(&defset);
    sigaddset(&defset, SIGPIPE);
    if (posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF) != 0
        || posix_spawnattr_setpgroup(&attr, 0) != 0
        || posix_spawnattr_setsigdefault(&attr, &defset) != 0) {
        posix_spawnattr_destroy(&attr);
        posix_spawn_file_actions_destroy(&actions);
        free_argv(argv, count);
        return reject_start_command(command, command_length, finish);
    }
    char **saved_environ = environ;
    int replaced = 0;
    command_reason_full = 0;
    if (env_count > 0 && environment_blocked(env_names, env_count)) {
        clear_kept_command();
        posix_spawnattr_destroy(&attr);
        posix_spawn_file_actions_destroy(&actions);
        free_argv(argv, count);
        if (finish)
            return hand_reason_text(command_stop_reason, NULL, 0, finish);
        return 1;
    }
    if (env_count > 0) {
        if (env_names == NULL || apply_environment(env_names, env_count) != 0) {
            posix_spawnattr_destroy(&attr);
            posix_spawn_file_actions_destroy(&actions);
            free_argv(argv, count);
            return reject_start_command(command, command_length, finish);
        }
        replaced = 1;
    }
    {
        sigset_t term_mask, old_term_mask;
        sigemptyset(&term_mask);
        sigaddset(&term_mask, SIGTERM);
        sigaddset(&term_mask, SIGINT);
        sigaddset(&term_mask, SIGHUP);
        sigaddset(&term_mask, SIGQUIT);
        (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
        err = posix_spawnattr_setflags(
            &attr, POSIX_SPAWN_SETPGROUP | POSIX_SPAWN_SETSIGDEF | POSIX_SPAWN_SETSIGMASK
        );
        if (err == 0)
            err = posix_spawnattr_setsigmask(&attr, &old_term_mask);
        if (err == 0)
            err = posix_spawnp(&pid, argv[0], &actions, &attr, argv, environ);
        if (err == 0) {
            started_pid = pid;
            active_started_pid = (sig_atomic_t)pid;
            command_was_started = 1;
        }
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
    }
    if (replaced) {
        char **built = environ;
        size_t built_index = 0;
        environ = saved_environ;
        while (built[built_index] != NULL) {
            free(built[built_index]);
            built_index++;
        }
        free(built);
    }
    posix_spawnattr_destroy(&attr);
    posix_spawn_file_actions_destroy(&actions);
    free_argv(argv, count);
    if (err != 0)
        return reject_start_command(command, command_length, finish);
    return 0;
}

static int reject_stop_command(const char *name, size_t length, int finish) {
    /* Piece 352. Finish 0 returns without a reason. The composer
       holds every other finish. */
    static const char prefix[] = "stop a running command could not stop ";
    return hand_reason_text(prefix, name, length, finish);
}

/* Ask the command this program started to stop, then return.
   Do not wait. A command that is already gone still finishes.
   There is no signal line and no command status. */
int stop_a_running_command(
    const struct result_line *lines, size_t count, int finish
) {
    static const char name[] = "the running command";
    const char *label = name;
    size_t label_len = sizeof name - 1;
    prepare_running_command();
    if (count == 0) {
        if (!command_was_started)
            return 0;
    } else if (lines == NULL || count != 1) {
        return 0;
    } else {
        label = lines[0].text;
        label_len = lines[0].length;
        if (!same_word(label, label_len, name) || !command_was_started)
            return reject_stop_command(label, label_len, finish);
    }
    if (kill(started_pid, SIGTERM) != 0 && errno != ESRCH)
        return reject_stop_command(label, label_len, finish);
    /* Ask, then return. Reap now if the child is already gone.
       If it is still dying, SIGCHLD reaps it. Do not wait here.
       Keep any earlier stopped pid that has not died yet. */
    remember_stopped_command(started_pid);
    clear_running_command();
    reap_stopped_command();
    return 0;
}

static int reject_config(const char *prefix, const char *text, size_t length, int finish) {
    /* Piece 340. Finish 0 returns without a reason. The composer
       holds every other finish. */
    return hand_reason_text(prefix, text, length, finish);
}

static int reject_config_write(int finish) {
    /* Piece 340. The stored value could not be kept. The composer holds it. */
    static const char reason[] = "read a config file could not write the value\n";
    return hand_reason(reason, sizeof reason - 1, finish);
}

static int config_hex(char mark) {
    if (mark >= '0' && mark <= '9') return mark - '0';
    if (mark >= 'a' && mark <= 'f') return mark - 'a' + 10;
    if (mark >= 'A' && mark <= 'F') return mark - 'A' + 10;
    return -1;
}

static int config_plain(
    const char *value, size_t length, char **out, size_t *out_length
) {
    while (length > 0 && (value[0] == ' ' || value[0] == '\t')) {
        value++;
        length--;
    }
    if (length == 0)
        return 0;
    if (value[0] == '"' || value[0] == '\'') {
        char quote = value[0];
        size_t read_at = 1, written = 0;
        char *decoded;
        /* A YAML two-byte escape can produce up to three UTF-8 bytes. */
        if (length > (SIZE_MAX - 1) / 3)
            return 2;
        decoded = malloc(length * 3 + 1);
        if (decoded == NULL)
            return 2;
        while (read_at < length) {
            unsigned int point;
            if (value[read_at] == quote
                && !(quote == '\'' && read_at + 1 < length && value[read_at + 1] == '\''))
                break;
            char mark = value[read_at++];
            if (quote == '\'' && mark == '\'' && read_at < length && value[read_at] == '\'') {
                read_at++;
            } else if (quote == '"' && mark == '\\') {
                int digits = 0;
                if (read_at == length)
                    goto invalid_config_quote;
                mark = value[read_at++];
                switch (mark) {
                case '0': goto invalid_config_quote; /* Values cannot contain NUL. */
                case 'a': point = 7; break;
                case 'b': point = 8; break;
                case 't': point = 9; break;
                case 'n': point = 10; break;
                case 'v': point = 11; break;
                case 'f': point = 12; break;
                case 'r': point = 13; break;
                case 'e': point = 27; break;
                case ' ': point = ' '; break;
                case '"': point = '"'; break;
                case '\\': point = '\\'; break;
                case '/': point = '/'; break;
                case 'N': point = 0x85; break;
                case '_': point = 0xa0; break;
                case 'L': point = 0x2028; break;
                case 'P': point = 0x2029; break;
                case 'x': digits = 2; break;
                case 'u': digits = 4; break;
                case 'U': digits = 8; break;
                default: goto invalid_config_quote;
                }
                if (digits) {
                    point = 0;
                    if ((size_t)digits > length - read_at)
                        goto invalid_config_quote;
                    for (int digit = 0; digit < digits; digit++) {
                        int hex = config_hex(value[read_at++]);
                        if (hex < 0)
                            goto invalid_config_quote;
                        point = (point << 4) | (unsigned int)hex;
                    }
                    if (point == 0 || point > 0x10ffff
                        || (point >= 0xd800 && point <= 0xdfff))
                        goto invalid_config_quote;
                }
                if (point < 0x80) {
                    decoded[written++] = (char)point;
                } else if (point < 0x800) {
                    decoded[written++] = (char)(0xc0 | (point >> 6));
                    decoded[written++] = (char)(0x80 | (point & 0x3f));
                } else if (point < 0x10000) {
                    decoded[written++] = (char)(0xe0 | (point >> 12));
                    decoded[written++] = (char)(0x80 | ((point >> 6) & 0x3f));
                    decoded[written++] = (char)(0x80 | (point & 0x3f));
                } else {
                    decoded[written++] = (char)(0xf0 | (point >> 18));
                    decoded[written++] = (char)(0x80 | ((point >> 12) & 0x3f));
                    decoded[written++] = (char)(0x80 | ((point >> 6) & 0x3f));
                    decoded[written++] = (char)(0x80 | (point & 0x3f));
                }
                continue;
            }
            decoded[written++] = mark;
        }
        if (read_at == length)
            goto invalid_config_quote;
        read_at++;
        while (read_at < length && (value[read_at] == ' ' || value[read_at] == '\t'))
            read_at++;
        if (read_at < length && value[read_at] != '#')
            goto invalid_config_quote;
        if (written == 0) {
            free(decoded);
            return 0;
        }
        *out = decoded;
        *out_length = written;
        return 1;
invalid_config_quote:
        free(decoded);
        return 2;
    }
    if (value[0] == '#')
        return 0;
    if (value[0] == '{' || value[0] == '[' || value[0] == '|' || value[0] == '>')
        return 2;
    size_t end = length;
    for (size_t index = 0; index < length; index++) {
        if ((value[index] == ' ' || value[index] == '\t')
            && index + 1 < length && value[index + 1] == '#') {
            end = index;
            break;
        }
    }
    while (end > 0 && (value[end - 1] == ' ' || value[end - 1] == '\t'))
        end--;
    if (end == 0)
        return 0;
    *out = malloc(end + 1);
    if (*out == NULL)
        return 2;
    memcpy(*out, value, end);
    *out_length = end;
    return 1;
}

/* Read one plain setting. Alone, the value is written. Beside a hand back, it keeps the value. */
int read_a_config_file(const struct result_line *lines, size_t count, int show, int finish) {
    static const char read_prefix[] = "read a config file could not read ";
    static const char map_prefix[] = "read a config file could not read a mapping in ";
    static const char find_prefix[] = "read a config file could not find ";
    static const char empty_prefix[] = "read a config file has an empty value for ";
    static const char use_prefix[] = "read a config file could not use the value of ";
    const char *path;
    size_t path_length;
    const char *wanted;
    size_t wanted_length;
    char *path_copy;
    char *data = NULL;
    size_t length = 0;
    size_t at = 0;
    int fd;
    int saw_key = 0;
    int bad = 0;
    int found = 0;
    int found_kind = 0;
    int found_nested = 0;
    int current_match = 0;
    int current_key = 0;
    char *found_value = NULL;
    size_t found_length = 0;
    char buffer[4096];

    if (lines == NULL || count != 2)
        return 0;
    path = lines[0].text;
    path_length = lines[0].length;
    wanted = lines[1].text;
    wanted_length = lines[1].length;
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return reject_config(read_prefix, path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    fd = open_regular_read(path_copy);
    free(path_copy);
    if (fd < 0)
        return reject_config(read_prefix, path, path_length, finish);
    for (;;) {
        ssize_t got = read(fd, buffer, sizeof buffer);
        char *next;
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            free(data);
            return reject_config(read_prefix, path, path_length, finish);
        }
        if (got == 0)
            break;
        next = realloc(data, length + (size_t)got + 1);
        if (next == NULL) {
            close(fd);
            free(data);
            return reject_config(read_prefix, path, path_length, finish);
        }
        data = next;
        memcpy(data + length, buffer, (size_t)got);
        length += (size_t)got;
        data[length] = '\0';
    }
    close(fd);

    while (at < length && !bad) {
        size_t line_start = at;
        size_t line_end;
        size_t indent = 0;
        int leading_tab = 0;
        size_t content_at;
        size_t content_length;
        while (at < length && data[at] != '\n')
            at++;
        line_end = at;
        if (at < length && data[at] == '\n')
            at++;
        if (line_end > line_start && data[line_end - 1] == '\r')
            line_end--;
        while (line_start + indent < line_end) {
            char mark = data[line_start + indent];
            if (mark == ' ') {
                indent++;
                continue;
            }
            if (mark == '\t')
                leading_tab = 1;
            break;
        }
        if (leading_tab) {
            bad = 1;
            break;
        }
        content_at = line_start + indent;
        content_length = line_end - content_at;
        if (content_length == 0)
            continue;
        if (data[content_at] == '#')
            continue;
        if (indent > 0) {
            if (!current_key)
                bad = 1;
            else if (current_match)
                found_nested = 1;
            continue;
        }
        current_key = 0;
        current_match = 0;
        if (data[content_at] == '-') {
            bad = 1;
            break;
        }
        {
            size_t colon = 0;
            size_t name_length;
            int have_colon = 0;
            while (colon < content_length) {
                if (data[content_at + colon] == ':') {
                    have_colon = 1;
                    break;
                }
                colon++;
            }
            if (!have_colon) {
                bad = 1;
                break;
            }
            name_length = colon;
            while (name_length > 0 && data[content_at + name_length - 1] == ' ')
                name_length--;
            if (name_length == 0) {
                bad = 1;
                break;
            }
            saw_key = 1;
            current_key = 1;
            if (!found
                && name_length == wanted_length
                && memcmp(data + content_at, wanted, wanted_length) == 0) {
                char *plain = NULL;
                size_t plain_length = 0;
                size_t value_at = content_at + colon + 1;
                size_t value_length = content_length - colon - 1;
                found = 1;
                current_match = 1;
                found_kind = config_plain(data + value_at, value_length, &plain, &plain_length);
                found_value = plain;
                found_length = plain_length;
            }
        }
    }
    free(data);
    if (bad || !saw_key) {
        free((void *)found_value);
        return reject_config(map_prefix, path, path_length, finish);
    }
    if (!found) {
        free((void *)found_value);
        return reject_config(find_prefix, wanted, wanted_length, finish);
    }
    if (found_nested || found_kind == 2) {
        free((void *)found_value);
        return reject_config(use_prefix, wanted, wanted_length, finish);
    }
    if (found_kind == 0) {
        free((void *)found_value);
        return reject_config(empty_prefix, wanted, wanted_length, finish);
    }
    /* Piece 340. Finish 2 keeps the later command's line.
       The setting stays off the screen and is not kept. */
    if (finish == 2) {
        free((void *)found_value);
        return 0;
    }
    if (show == 0) {
        char *next = malloc(found_length + 2);
        if (next == NULL) {
            free((void *)found_value);
            return reject_config_write(finish);
        }
        if (found_length > 0)
            memcpy(next, found_value, found_length);
        next[found_length] = '\n';
        next[found_length + 1] = '\0';
        free(kept_value);
        kept_value = next;
        kept_value_length = found_length + 1;
        free((void *)found_value);
        return 0;
    }
    if (write_all(1, found_value, found_length) != 0 || write_all(1, "\n", 1) != 0) {
        free((void *)found_value);
        return reject_config_write(finish);
    }
    free((void *)found_value);
    return 0;
}

static char *copy_c_string(const char *text, size_t length) {
    char *copy = malloc(length + 1);
    if (copy == NULL)
        return NULL;
    if (length > 0 && text == NULL) {
        free(copy);
        return NULL;
    }
    if (length > 0)
        memcpy(copy, text, length);
    copy[length] = '\0';
    return copy;
}

static char *copy_role_string(const struct result_line *line) {
    return copy_c_string(line->text, role_length(line->text, line->length));
}

static int reject_pattern(const char *pattern, size_t length, int finish) {
    /* Piece 343. Finish 0 returns without a reason. The composer
       holds every other finish. */
    static const char prefix[] = "match a pattern could not use the pattern ";
    if (pattern == NULL)
        length = 0;
    return hand_reason_text(prefix, pattern, length, finish);
}

/* took_part keeps the bytes, then a line break. An empty part is one line break.
   A part that did not take part keeps no lines. */
static void keep_one_part(
    char **slot, size_t *kept_length, const char *bytes, size_t length, int took_part
) {
    char *next;
    size_t total;
    static const char reason[] = "match a pattern could not write the match\n";
    if (!took_part) {
        next = malloc(1);
        if (next == NULL)
            perform_fatal_oom_exit(reason, sizeof reason - 1);
        next[0] = '\0';
        free(*slot);
        *slot = next;
        *kept_length = 0;
        return;
    }
    total = length + 1;
    next = malloc(total + 1);
    if (next == NULL)
        perform_fatal_oom_exit(reason, sizeof reason - 1);
    if (length > 0 && bytes != NULL)
        memcpy(next, bytes, length);
    next[length] = '\n';
    next[total] = '\0';
    free(*slot);
    *slot = next;
    *kept_length = total;
}

static int part_took(
    size_t text_length, const regmatch_t *group, size_t *start, size_t *length
) {
    if (group->rm_so < 0 || group->rm_eo < group->rm_so)
        return 0;
    if ((size_t)group->rm_so > text_length || (size_t)group->rm_eo > text_length)
        return 0;
    *start = (size_t)group->rm_so;
    *length = (size_t)group->rm_eo - *start;
    return 1;
}

/* Keep glibc's POSIX captures, but bound compilation and execution. The
   fixed-size pipe result is atomic; a stalled child is killed and reaped. */
static int bounded_pattern_exec(const char *pattern, const char *text,
                                size_t length, regmatch_t found[4]) {
    struct { int status; regmatch_t groups[4]; } result;
    struct pollfd ready;
    struct timespec now;
    long long deadline;
    int fd[2], waited, remaining;
    pid_t child;
    ssize_t got;

    if (length > INT_MAX || pipe(fd) != 0)
        return -1;
    child = fork();
    if (child < 0) {
        close(fd[0]); close(fd[1]);
        return -1;
    }
    if (child == 0) {
        regex_t compiled;
        close(fd[0]);
        memset(&result, 0, sizeof result);
        result.groups[0].rm_so = 0;
        result.groups[0].rm_eo = (regoff_t)length;
        result.status = regcomp(&compiled, pattern, REG_EXTENDED);
        if (result.status == 0) {
            result.status = regexec(&compiled, text, 4, result.groups, REG_STARTEND);
            regfree(&compiled);
        } else {
            result.status = -1;
        }
        got = write(fd[1], &result, sizeof result);
        _exit(got == (ssize_t)sizeof result ? 0 : 1);
    }
    close(fd[1]);
    clock_gettime(CLOCK_MONOTONIC, &now);
    deadline = (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000 + 1000;
    ready.fd = fd[0];
    ready.events = POLLIN;
    waited = 0;
    do {
        clock_gettime(CLOCK_MONOTONIC, &now);
        remaining = (int)(deadline - ((long long)now.tv_sec * 1000 + now.tv_nsec / 1000000));
        if (remaining <= 0)
            break;
        waited = poll(&ready, 1, remaining);
    } while (waited < 0 && errno == EINTR);
    got = waited > 0 && (ready.revents & POLLIN)
        ? read(fd[0], &result, sizeof result) : -1;
    close(fd[0]);
    if (got != (ssize_t)sizeof result)
        kill(child, SIGKILL);
    while (waitpid(child, &waited, 0) < 0 && errno == EINTR) {}
    if (got != (ssize_t)sizeof result)
        return -1;
    memcpy(found, result.groups, sizeof result.groups);
    return result.status;
}

int match_a_pattern(
    const struct result_line *lines, size_t count, int show, int finish
) {
    char *pattern;
    char *text;
    regmatch_t found[4];
    int whole;
    int status;
    size_t start;
    size_t length;
    size_t part_start;
    size_t part_length;
    size_t text_length;
    int took;

    if (lines == NULL || count != 3)
        return 0;
    if (lines[0].length == 6 && lines[0].text != NULL
        && memcmp(lines[0].text, "search", 6) == 0)
        whole = 0;
    else if (lines[0].length == 5 && lines[0].text != NULL
        && memcmp(lines[0].text, "whole", 5) == 0)
        whole = 1;
    else
        return 0;
    /* Whole matches use the single-line role's optional final LF. */
    text_length = whole ? role_length(lines[2].text, lines[2].length) : lines[2].length;
    pattern = copy_c_string(lines[1].text, lines[1].length);
    text = copy_c_string(lines[2].text, text_length);
    if (pattern == NULL || text == NULL) {
        free(pattern);
        free(text);
        return reject_pattern(lines[1].text, lines[1].length, finish);
    }
    found[0].rm_so = found[1].rm_so = found[2].rm_so = found[3].rm_so = -1;
    found[0].rm_eo = found[1].rm_eo = found[2].rm_eo = found[3].rm_eo = -1;
    status = bounded_pattern_exec(pattern, text, text_length, found);
    free(pattern);
    if (status < 0) {
        free(text);
        return reject_pattern(lines[1].text, lines[1].length, finish);
    }
    if (status != 0 || found[0].rm_so < 0 || found[0].rm_eo < found[0].rm_so) {
        free(text);
        goto missed;
    }
    start = (size_t)found[0].rm_so;
    length = (size_t)found[0].rm_eo - start;
    if (whole && (found[0].rm_so != 0 || length != text_length)) {
        free(text);
        goto missed;
    }
    if (start > text_length || length > text_length - start) {
        free(text);
        goto missed;
    }
    /* Piece 343. Finish 2 keeps nothing and writes nothing. */
    if (finish == 2) {
        free(text);
        return 0;
    }
    if (show == 0) {
        keep_one_part(&kept_match, &kept_match_length, text + start, length, 1);
        took = part_took(text_length, &found[1], &part_start, &part_length);
        keep_one_part(
            &kept_first, &kept_first_length,
            took ? text + part_start : NULL, took ? part_length : 0, took
        );
        took = part_took(text_length, &found[2], &part_start, &part_length);
        keep_one_part(
            &kept_second, &kept_second_length,
            took ? text + part_start : NULL, took ? part_length : 0, took
        );
        /* Piece 441. Group 3 is the third opening parenthesis. */
        took = part_took(text_length, &found[3], &part_start, &part_length);
        keep_one_part(
            &kept_third, &kept_third_length,
            took ? text + part_start : NULL, took ? part_length : 0, took
        );
        free(text);
        return 0;
    }
    if (write_all(1, text + start, length) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "match a pattern could not write the match\n";
        free(text);
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free(text);
    return 0;
missed:
    /* A miss is not a rejection. Finish 2 does not keep the match. */
    if (finish == 2)
        return 0;
    if (show == 0) {
        keep_one_part(&kept_match, &kept_match_length, NULL, 0, 0);
        keep_one_part(&kept_first, &kept_first_length, NULL, 0, 0);
        keep_one_part(&kept_second, &kept_second_length, NULL, 0, 0);
        keep_one_part(&kept_third, &kept_third_length, NULL, 0, 0);
    }
    return 0;
}

/* Pieces 162 through 174. These functions are not among the sixteen.
   Each one runs only when the compiler emits a call. No new library is linked. */

struct captured {
    char *data;
    size_t length;
    size_t cap;
    int failed;
};

struct byte_buf {
    char *data;
    size_t length;
    size_t cap;
    int failed;
};

static void captured_init(struct captured *item) {
    item->data = NULL;
    item->length = 0;
    item->cap = 0;
    item->failed = 0;
}

static void buf_init(struct byte_buf *buf) {
    buf->data = NULL;
    buf->length = 0;
    buf->cap = 0;
    buf->failed = 0;
}

static void buf_free(struct byte_buf *buf) {
    free(buf->data);
    buf_init(buf);
}

static int buf_add(struct byte_buf *buf, const char *text, size_t length) {
    size_t need;
    size_t cap;
    char *next;
    if (buf->failed)
        return -1;
    if (length > SIZE_MAX - buf->length - 1) {
        buf->failed = 1;
        return -1;
    }
    need = buf->length + length + 1;
    if (need > buf->cap) {
        cap = buf->cap == 0 ? 64 : buf->cap;
        while (cap < need) {
            if (cap > SIZE_MAX / 2) {
                buf->failed = 1;
                return -1;
            }
            cap *= 2;
        }
        next = realloc(buf->data, cap);
        if (next == NULL) {
            buf->failed = 1;
            return -1;
        }
        buf->data = next;
        buf->cap = cap;
    }
    if (length > 0 && text != NULL)
        memcpy(buf->data + buf->length, text, length);
    buf->length += length;
    buf->data[buf->length] = '\0';
    return 0;
}

static int buf_str(struct byte_buf *buf, const char *text) {
    return buf_add(buf, text, strlen(text));
}

static int buf_char(struct byte_buf *buf, char byte) {
    return buf_add(buf, &byte, 1);
}

static int capture_add(struct captured *item, const char *text, size_t length) {
    struct byte_buf view;
    if (item->failed)
        return -1;
    view.data = item->data;
    view.length = item->length;
    view.cap = item->cap;
    view.failed = 0;
    if (buf_add(&view, text, length) != 0) {
        item->data = view.data;
        item->length = view.length;
        item->cap = view.cap;
        item->failed = 1;
        return -1;
    }
    item->data = view.data;
    item->length = view.length;
    item->cap = view.cap;
    return 0;
}

static void reject_fixed(const char *text) {
    leave_reason(text, text == NULL ? 0 : strlen(text));
}

static void reject_line(const char *prefix, const struct result_line *line) {
    const char *text = NULL;
    size_t length = 0;
    if (line != NULL && line->text != NULL && line->length > 0) {
        text = line->text;
        length = line->length;
    }
    leave_reason_text(prefix, text, length);
}

static int command_can_start(const struct result_line *line) {
    char *path;
    struct stat info;
    int ready = 0;
    if (line == NULL || line->text == NULL || line->length == 0)
        return 0;
    if (memchr(line->text, '\0', line->length) != NULL)
        return 0;
    path = malloc(line->length + 1);
    if (path == NULL)
        return 0;
    memcpy(path, line->text, line->length);
    path[line->length] = '\0';
    if (stat(path, &info) == 0 && S_ISREG(info.st_mode)
        && access(path, X_OK) == 0)
        ready = 1;
    free(path);
    return ready;
}

struct raise_capture {
    char *data;
    size_t length;
    size_t cap;
};

static int raise_add(struct raise_capture *buf, const char *text, size_t length) {
    char *next;
    size_t cap;
    if (length > SIZE_MAX - buf->length - 1)
        return -1;
    if (buf->length + length + 1 > buf->cap) {
        cap = buf->cap == 0 ? 256 : buf->cap;
        while (cap < buf->length + length + 1) {
            if (cap > SIZE_MAX / 2)
                return -1;
            cap *= 2;
        }
        next = realloc(buf->data, cap);
        if (next == NULL)
            return -1;
        buf->data = next;
        buf->cap = cap;
    }
    if (length > 0)
        memcpy(buf->data + buf->length, text, length);
    buf->length += length;
    buf->data[buf->length] = '\0';
    return 0;
}

static int raise_line_ready(const struct result_line *line) {
    if (line == NULL || line->text == NULL)
        return 0;
    if (memchr(line->text, '\0', line->length) != NULL)
        return 0;
    return 1;
}

/* The reason is written here. The composer holds it. A missing command
   returns before pkexec is started. D348. */
static int raise_say_line(const char *prefix, const struct result_line *line) {
    const char *text = NULL;
    size_t length = 0;
    if (line != NULL && line->text != NULL && line->length > 0
        && memchr(line->text, '\0', line->length) == NULL) {
        text = line->text;
        length = line->length;
    }
    return hand_reason_text(prefix, text, length, 4);
}

static int raise_say_fixed(const char *text) {
    return hand_reason(text, text == NULL ? 0 : strlen(text), 4);
}

int raise_privileges(const struct result_line *lines, size_t count) {
    /* Piece 398 and piece 399 name the command when it cannot be
       started. Piece 400 asks pkexec when it can. The check uses a
       stand-in named pkexec. A 126 is a cancel. A 127 is nobody there. */
    char **argv = NULL;
    struct raise_capture out = {0};
    struct raise_capture err = {0};
    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    int out_read = -1;
    int err_read = -1;
    pid_t pid = -1;
    int status = 0;
    pid_t waited = -1;
    sigset_t term_mask, old_term_mask;
    size_t index;
    int code;
    kept_status[0] = '\0';
    note_status_replaced();
    free(kept_output);
    kept_output = NULL;
    kept_output_length = 0;
    if (count < 1 || !command_can_start(&lines[0])) {
        return raise_say_line(
            "raise privileges could not start ",
            count > 0 ? &lines[0] : NULL
        );
    }
    for (index = 0; index < count; index++) {
        if (!raise_line_ready(&lines[index]))
            return raise_say_line(
                "raise privileges could not start ", &lines[0]
            );
    }
    argv = calloc(count + 2, sizeof(char *));
    if (argv == NULL)
        return raise_say_fixed("raise privileges could not write the lines\n");
    argv[0] = malloc(7);
    if (argv[0] == NULL)
        goto failed;
    memcpy(argv[0], "pkexec", 7);
    for (index = 0; index < count; index++) {
        argv[index + 1] = malloc(lines[index].length + 1);
        if (argv[index + 1] == NULL)
            goto failed;
        memcpy(argv[index + 1], lines[index].text, lines[index].length);
        argv[index + 1][lines[index].length] = '\0';
    }
    if (pipe(out_pipe) != 0)
        goto failed;
    if (pipe(err_pipe) != 0)
        goto failed;
    prepare_running_command();
    sigemptyset(&term_mask);
    sigaddset(&term_mask, SIGTERM);
    sigaddset(&term_mask, SIGINT);
    sigaddset(&term_mask, SIGHUP);
    sigaddset(&term_mask, SIGQUIT);
    (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
    pid = fork();
    if (pid < 0) {
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        goto failed;
    }
    if (pid == 0) {
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        if (dup2(out_pipe[1], 1) < 0 || dup2(err_pipe[1], 2) < 0)
            _exit(127);
        if (out_pipe[0] != 1 && out_pipe[0] != 2) close(out_pipe[0]);
        if (out_pipe[1] != 1 && out_pipe[1] != 2) close(out_pipe[1]);
        if (err_pipe[0] != 1 && err_pipe[0] != 2) close(err_pipe[0]);
        if (err_pipe[1] != 1 && err_pipe[1] != 2) close(err_pipe[1]);
        signal(SIGPIPE, SIG_DFL);
        execvp(argv[0], argv);
        _exit(127);
    }
    active_cmd_pid = (sig_atomic_t)pid;
    (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
    close(out_pipe[1]);
    out_pipe[1] = -1;
    close(err_pipe[1]);
    err_pipe[1] = -1;
    out_read = out_pipe[0];
    err_read = err_pipe[0];
    out_pipe[0] = -1;
    err_pipe[0] = -1;
    {
        int out_open = 1;
        int err_open = 1;
        while (out_open || err_open) {
            struct pollfd fds[2];
            nfds_t nfds = 0;
            int out_at = -1;
            int err_at = -1;
            if (out_open) {
                fds[nfds].fd = out_read;
                fds[nfds].events = POLLIN;
                out_at = (int)nfds;
                nfds++;
            }
            if (err_open) {
                fds[nfds].fd = err_read;
                fds[nfds].events = POLLIN;
                err_at = (int)nfds;
                nfds++;
            }
            if (poll(fds, nfds, -1) < 0) {
                if (errno == EINTR)
                    continue;
                goto failed;
            }
            if (out_at >= 0 && (fds[out_at].revents & (POLLIN | POLLHUP | POLLERR)) != 0) {
                char buf[4096];
                ssize_t got = read(out_read, buf, sizeof buf);
                if (got < 0) {
                    if (errno == EINTR)
                        continue;
                    goto failed;
                }
                if (got == 0) {
                    out_open = 0;
                    close(out_read);
                    out_read = -1;
                } else if (raise_add(&out, buf, (size_t)got) != 0) {
                    goto failed;
                }
            }
            if (err_at >= 0 && (fds[err_at].revents & (POLLIN | POLLHUP | POLLERR)) != 0) {
                char buf[4096];
                ssize_t got = read(err_read, buf, sizeof buf);
                if (got < 0) {
                    if (errno == EINTR)
                        continue;
                    goto failed;
                }
                if (got == 0) {
                    err_open = 0;
                    close(err_read);
                    err_read = -1;
                } else if (raise_add(&err, buf, (size_t)got) != 0) {
                    goto failed;
                }
            }
        }
    }
    do {
        waited = waitpid(pid, &status, 0);
    } while (waited < 0 && errno == EINTR);
    if (waited < 0)
        goto failed;
    (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
    if (active_cmd_pid == (sig_atomic_t)pid)
        active_cmd_pid = 0;
    pid = -1;
    (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
    free_argv(argv, count + 1);
    argv = NULL;
    if (!WIFEXITED(status)) {
        free(out.data);
        free(err.data);
        return raise_say_line(
            "raise privileges had nobody to answer ", &lines[0]
        );
    }
    code = WEXITSTATUS(status);
    snprintf(kept_status, sizeof kept_status, "%d", code);
    note_status_replaced();
    if (code == 126 || code == 127) {
        free(out.data);
        free(err.data);
        return raise_say_line(
            code == 126
                ? "raise privileges was cancelled "
                : "raise privileges had nobody to answer ",
            &lines[0]
        );
    }
    if (out.length > 0 && keep_bytes(out.data, out.length) != 0) {
        free(out.data);
        free(err.data);
        return raise_say_fixed("raise privileges could not write the lines\n");
    }
    {
        void (*prev_pipe)(int) = signal(SIGPIPE, SIG_IGN);
        int write_failed = (write_all(1, out.data, out.length) != 0
            || write_all(2, err.data, err.length) != 0);
        signal(SIGPIPE, prev_pipe);
        if (write_failed) {
            free(out.data);
            free(err.data);
            return raise_say_fixed("raise privileges could not write the lines\n");
        }
    }
    free(out.data);
    free(err.data);
    return 0;

failed:
    if (out_pipe[0] >= 0)
        close(out_pipe[0]);
    if (out_pipe[1] >= 0)
        close(out_pipe[1]);
    if (err_pipe[0] >= 0)
        close(err_pipe[0]);
    if (err_pipe[1] >= 0)
        close(err_pipe[1]);
    if (out_read >= 0 && out_read != out_pipe[0])
        close(out_read);
    if (err_read >= 0 && err_read != err_pipe[0])
        close(err_read);
    if (pid > 0) {
        int leftover = 0;
        pid_t waited_fail;
        (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
        if (active_cmd_pid == (sig_atomic_t)pid)
            active_cmd_pid = 0;
        kill_cmd_tree_sig_safe(pid);
        do {
            waited_fail = waitpid(pid, &leftover, 0);
        } while (waited_fail < 0 && errno == EINTR);
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
    }
    free_argv(argv, count + 1);
    free(out.data);
    free(err.data);
    return raise_say_fixed("raise privileges could not write the lines\n");
}

static int has_nul(const struct result_line *line) {
    if (line == NULL)
        return 1;
    if (line->text == NULL)
        return line->length != 0;
    return memchr(line->text, '\0', line->length) != NULL;
}

static int contains_text(const char *data, size_t length, const char *needle) {
    size_t needle_length = strlen(needle);
    size_t index;
    if (needle_length == 0 || data == NULL || length < needle_length)
        return 0;
    for (index = 0; index + needle_length <= length; index++) {
        if (memcmp(data + index, needle, needle_length) == 0)
            return 1;
    }
    return 0;
}

static int all_digits(const char *text, size_t length) {
    size_t index;
    if (text == NULL || length == 0)
        return 0;
    for (index = 0; index < length; index++) {
        if (text[index] < '0' || text[index] > '9')
            return 0;
    }
    return 1;
}

static int role_all_digits(const struct result_line *line) {
    size_t length = role_length(line->text, line->length);
    return all_digits(line->text, length);
}

static int parse_count(const struct result_line *line, size_t *count) {
    size_t value = 0;
    size_t index;
    if (line == NULL || !role_all_digits(line) || role_length(line->text, line->length) > 9)
        return -1;
    for (index = 0; index < role_length(line->text, line->length); index++)
        value = value * 10 + (size_t)(line->text[index] - '0');
    *count = value;
    return 0;
}

/* Milliseconds until deadline, capped so poll's int cannot overflow.
   0 means the deadline has passed. -1 means the clock could not be read. */
static int fetch_remaining_ms(const struct timespec *deadline) {
    struct timespec now;
    long long seconds;
    long long millis;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0)
        return -1;
    seconds = (long long)deadline->tv_sec - (long long)now.tv_sec;
    if (seconds > 100000000LL)
        return 60000;
    millis = seconds * 1000LL;
    millis += ((long long)deadline->tv_nsec - (long long)now.tv_nsec) / 1000000LL;
    if (millis <= 0)
        return 0;
    if (millis > 60000LL)
        return 60000;
    return (int)millis;
}

/* One hundred years still fits. A longer digit string is capped.
   A 32-bit time_t stops at the last second it can name. */
static int fetch_deadline(struct timespec *deadline, long long seconds) {
    unsigned long long sum;
    if (clock_gettime(CLOCK_MONOTONIC, deadline) != 0)
        return -1;
    if (seconds > 3153600000LL)
        seconds = 3153600000LL;
    sum = (unsigned long long)deadline->tv_sec + (unsigned long long)seconds;
    if (sizeof(time_t) < 8) {
        if (sum > 2147483646ULL)
            sum = 2147483646ULL;
    } else if (sum > 9223372036854775807ULL) {
        sum = 9223372036854775807ULL;
    }
    deadline->tv_sec = (time_t)sum;
    return 0;
}

/* Stop the program and every process in its group, then reap it once. */
static void stop_fetch_group(pid_t pid) {
    struct timespec grace;
    int status = 0;
    pid_t waited;
    if (pid <= 0)
        return;
    kill(-pid, SIGTERM);
    grace.tv_sec = 0;
    grace.tv_nsec = 200000000L;
    nanosleep(&grace, NULL);
    kill(-pid, SIGKILL);
    do {
        waited = waitpid(pid, &status, 0);
    } while (waited < 0 && errno == EINTR);
    drain_fetch_group(pid);
    if (active_fetch_pgid == (sig_atomic_t)pid)
        active_fetch_pgid = 0;
}

/* Whole seconds, already a digit string on the fetch steps.
   A number that does not parse fails the fetch and does not start it. */
static int parse_fetch_seconds(const char *text, long long *out) {
    char *stopped = NULL;
    long long value;
    if (text == NULL || text[0] == '\0')
        return -1;
    size_t length = strlen(text);
    if (length && text[length - 1] == '\n') {
        char *copy = strndup(text, length - 1);
        int result;
        if (copy == NULL) return -1;
        result = parse_fetch_seconds(copy, out);
        free(copy);
        return result;
    }
    for (const char *p = text; *p; p++)
        if (*p < '0' || *p > '9') return -1;
    errno = 0;
    value = strtoll(text, &stopped, 10);
    if (
        stopped == text || stopped == NULL || *stopped != '\0'
        || errno == ERANGE || value <= 0
    )
        return -1;
    *out = value;
    return 0;
}

/* 1 when the file has new bytes since the recorded size and mtime.
   The caller records both before curl starts. The stall path is the
   download temp, which starts empty, so a missing destination is size
   0 and the first bytes curl writes are growth and start the wait
   again. Size 0 is that empty file, before any new byte, and does not
   start the wait even if emptying changed the mtime. Any other change
   in size or mtime is new bytes. A first chunk the same size as the
   old file changes only the mtime. */
static int stall_grew(int dirfd, const char *path, off_t *seen, struct timespec *mtime) {
    struct stat info;
    int grew;
    if (path == NULL || seen == NULL || mtime == NULL)
        return 0;
    if ((dirfd >= 0 ? fstatat(dirfd, path, &info, AT_SYMLINK_NOFOLLOW)
                    : stat(path, &info)) != 0 || !S_ISREG(info.st_mode))
        return 0;
    if (info.st_size == 0) {
        *seen = 0;
        *mtime = info.st_mtim;
        return 0;
    }
    grew = info.st_size != *seen
        || info.st_mtim.tv_sec != mtime->tv_sec
        || info.st_mtim.tv_nsec != mtime->tv_nsec;
    *seen = info.st_size;
    *mtime = info.st_mtim;
    return grew;
}

/* The function closes input_fd when it is not negative. A negative fd reads
   from /dev/null. limit_seconds is a wall-clock total when stall_path is
   null. Zero waits until the program finishes. When stall_path is set,
   limit_seconds is how long to wait while that file gains no bytes, and
   new bytes start the wait again. There is no deadline for the whole run.
   A positive limit puts the program in its own process group and stops
   that group when the wait runs out. A stop is exit code 1, even if the
   program later exits 0. Returns 0 when the program started. Returns -2
   when the program was not found. Returns -1 for any other start
   failure. posix_spawnp returns the error number and does not set
   errno, so this decision does not read errno. */
static char **build_abs_path_env(void) {
    size_t count = 0, used = 5, index = 0;
    const char *path = getenv("PATH");
    while (environ[count]) count++;
    if (!path) path = "/bin:/usr/bin";
    char **env = calloc(count + 2, sizeof *env);
    size_t cap = 32 + strlen(path);
    char *value = malloc(cap);
    if (!env || !value) { free(env); free(value); return NULL; }
    memcpy(value, "PATH=", 5);
    for (const char *s = path; s != NULL;) {
        const char *end = strchr(s, ':');
        size_t len = end ? (size_t)(end - s) : strlen(s);
        if (len && *s == '/') {
            if (used > 5) value[used++] = ':';
            memcpy(value + used, s, len); used += len;
        }
        s = end ? end + 1 : NULL;
    }
    if (used == 5) { memcpy(value + 5, "/bin:/usr/bin", 13); used += 13; }
    value[used] = 0;
    for (size_t i = 0; i < count; i++)
        if (strncmp(environ[i], "PATH=", 5) != 0) env[index++] = environ[i];
    env[index] = value;
    return env;
}

static void free_child_envp(char **env) {
    if (env) {
        size_t i = 0;
        while (env[i]) i++;
        free(env[i - 1]); free(env);
    }
}

static void reset_tool_signals(void) {
    struct sigaction sa = {0};
    const int signals[] = {SIGTERM, SIGINT, SIGHUP, SIGQUIT, SIGPIPE};
    sa.sa_handler = SIG_DFL;
    sigemptyset(&sa.sa_mask);
    for (size_t i = 0; i < sizeof signals / sizeof signals[0]; i++)
        (void)sigaction(signals[i], &sa, NULL);
}

static char *resolve_tool_path(const char *name, int *exe_fd);

static void exec_resolved_tool_fd(
    int exe_fd, const char *exe_path, char *const argv[], char *const envp[]
) {
    char magic[2];
    int fl = fcntl(exe_fd, F_GETFL);
    if (fl < 0)
        return;
    if ((fl & O_PATH)
        || (pread(exe_fd, magic, 2, 0) == 2 && magic[0] == '#' && magic[1] == '!')) {
        struct stat exe_st, cur_st;
        if (fstat(exe_fd, &exe_st) != 0 || stat(exe_path, &cur_st) != 0
            || cur_st.st_dev != exe_st.st_dev || cur_st.st_ino != exe_st.st_ino) {
            errno = ESTALE;
            return;
        }
        execve(exe_path, argv, envp);
        return;
    }
    fexecve(exe_fd, argv, envp);
}

static int run_fetch_at_fd(
    int dirfd, int exe_fd,
    char *const argv[], int input_fd, struct captured *out, struct captured *err,
    int *code, long long limit_seconds, const char *stall_path
) {
    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    int exec_pipe[2] = {-1, -1};
    int stdin_fd = input_fd;
    int spawned = 0;
    int spawn_err = 0;
    pid_t pid = 0;
    struct timespec deadline = {0, 0};
    int timed_out = 0;
    int io_failed = 0;
    int status = -1;
    off_t stall_seen = -1;
    struct timespec stall_mtime = {0, 0};
    char **child_envp = NULL;
    char *local_exe = NULL;
    int local_exe_fd = -1;
    int use_exe_fd = exe_fd;
    const char *use_exe_path = argv[0];

    if (out != NULL)
        captured_init(out);
    if (err != NULL)
        captured_init(err);
    if (code != NULL)
        *code = 1;
    if (limit_seconds > 0 && fetch_deadline(&deadline, limit_seconds) != 0)
        goto done;
    if (pipe(out_pipe) != 0 || pipe(err_pipe) != 0)
        goto done;
    if (stdin_fd < 0) {
        stdin_fd = open("/dev/null", O_RDONLY);
        if (stdin_fd < 0)
            goto done;
    }
    /* The size and mtime of the stall path before curl starts. For a
       download that path is the sibling temp, which starts empty, so
       the first bytes are growth. Recording them on the first look
       would leave the original deadline in place. */
    if (stall_path != NULL) {
        struct stat info;
        stall_seen = 0;
        if ((dirfd >= 0 ? fstatat(dirfd, stall_path, &info, AT_SYMLINK_NOFOLLOW)
                        : stat(stall_path, &info)) == 0 && S_ISREG(info.st_mode)) {
            stall_seen = info.st_size;
            stall_mtime = info.st_mtim;
        }
    }
    if (use_exe_fd < 0) {
        local_exe = resolve_tool_path(argv[0], &local_exe_fd);
        if (local_exe == NULL) {
            spawn_err = ENOENT;
            goto done;
        }
        use_exe_fd = local_exe_fd;
        use_exe_path = local_exe;
    }
    child_envp = build_abs_path_env();
    if (child_envp == NULL) goto done;
    if (pipe2(exec_pipe, O_CLOEXEC) != 0) goto done;
    {
        sigset_t term_mask, old_term_mask;
        sigemptyset(&term_mask);
        sigaddset(&term_mask, SIGTERM);
        sigaddset(&term_mask, SIGINT);
        sigaddset(&term_mask, SIGHUP);
        sigaddset(&term_mask, SIGQUIT);
        (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
        pid = fork();
        if (pid == 0) {
            int child_in, child_out, child_err, child_exe;
            reset_tool_signals();
            (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
            /* Preserve all sources above the standard slots before replacing any. */
            child_in = fcntl(stdin_fd, F_DUPFD_CLOEXEC, 3);
            child_out = fcntl(out_pipe[1], F_DUPFD_CLOEXEC, 3);
            child_err = fcntl(err_pipe[1], F_DUPFD_CLOEXEC, 3);
            child_exe = fcntl(use_exe_fd, F_DUPFD_CLOEXEC, 3);
            if (child_in < 0 || child_out < 0 || child_err < 0 || child_exe < 0)
                goto fetch_exec_failed;
            close(out_pipe[0]);
            close(err_pipe[0]);
            if (setpgid(0, 0) != 0 || (dirfd >= 0 && fchdir(dirfd) != 0)
                || dup2(child_in, 0) < 0
                || dup2(child_out, 1) < 0 || dup2(child_err, 2) < 0)
                goto fetch_exec_failed;
            close(child_in); close(child_out); close(child_err);
            if (out_pipe[1] > 2) close(out_pipe[1]);
            if (err_pipe[1] > 2) close(err_pipe[1]);
            if (stdin_fd > 2) close(stdin_fd);
            exec_resolved_tool_fd(child_exe, use_exe_path, argv, child_envp);
        fetch_exec_failed:
            { int saved = errno; ssize_t reported = write(exec_pipe[1], &saved, sizeof saved); (void)reported; } /* exec-report pipe is best-effort */
            _exit(127);
        }
        spawn_err = pid < 0 ? errno : 0;
        if (spawn_err == 0) {
            (void)setpgid(pid, pid);
            active_fetch_pgid = (sig_atomic_t)pid;
        }
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
    }
    close(exec_pipe[1]); exec_pipe[1] = -1;
    if (spawn_err == 0) {
        int exec_error = 0;
        ssize_t n;
        do { n = read(exec_pipe[0], &exec_error, sizeof exec_error); }
        while (n < 0 && errno == EINTR);
        if (n != 0) {
            int child_status;
            while (waitpid(pid, &child_status, 0) < 0 && errno == EINTR) {}
            if (active_fetch_pgid == (sig_atomic_t)pid)
                active_fetch_pgid = 0;
            spawn_err = exec_error ? exec_error : EIO;
        }
    }
    close(exec_pipe[0]); exec_pipe[0] = -1;
    free_child_envp(child_envp);
    child_envp = NULL;
    if (spawn_err != 0)
        goto done;
    spawned = 1;
    close(out_pipe[1]);
    out_pipe[1] = -1;
    close(err_pipe[1]);
    err_pipe[1] = -1;
    close(stdin_fd);
    stdin_fd = -1;
    while (out_pipe[0] >= 0 || err_pipe[0] >= 0) {
        struct pollfd ready[2];
        int slots = 0;
        int out_at = -1;
        int err_at = -1;
        int waited;
        int wait_ms = -1;
        if (limit_seconds > 0) {
            /* D57. A download's wait is idle time. Bytes in the file
               start that wait again. The other fetches leave stall_path
               null, so their limit stays a wall-clock total. */
            if (stall_path != NULL && stall_grew(dirfd, stall_path, &stall_seen, &stall_mtime)) {
                if (fetch_deadline(&deadline, limit_seconds) != 0) {
                    timed_out = 1;
                    break;
                }
            }
            wait_ms = fetch_remaining_ms(&deadline);
            if (wait_ms <= 0) {
                timed_out = 1;
                break;
            }
            if (stall_path != NULL && wait_ms > 200)
                wait_ms = 200;
        }
        if (out_pipe[0] >= 0) {
            out_at = slots;
            ready[slots].fd = out_pipe[0];
            ready[slots].events = POLLIN;
            ready[slots].revents = 0;
            slots++;
        }
        if (err_pipe[0] >= 0) {
            err_at = slots;
            ready[slots].fd = err_pipe[0];
            ready[slots].events = POLLIN;
            ready[slots].revents = 0;
            slots++;
        }
        waited = poll(ready, (nfds_t)slots, wait_ms);
        if (waited < 0) {
            if (errno == EINTR)
                continue;
            io_failed = 1;
            break;
        }
        if (waited == 0)
            continue;
        if (out_at >= 0 && ready[out_at].revents != 0) {
            char buffer[4096];
            ssize_t got = read(out_pipe[0], buffer, sizeof buffer);
            if (got < 0) {
                if (errno != EINTR) {
                    io_failed = 1;
                    break;
                }
            } else if (got == 0) {
                close(out_pipe[0]);
                out_pipe[0] = -1;
            } else if (out != NULL) {
                capture_add(out, buffer, (size_t)got);
            }
        }
        if (err_at >= 0 && ready[err_at].revents != 0) {
            char buffer[4096];
            ssize_t got = read(err_pipe[0], buffer, sizeof buffer);
            if (got < 0) {
                if (errno != EINTR) {
                    io_failed = 1;
                    break;
                }
            } else if (got == 0) {
                close(err_pipe[0]);
                err_pipe[0] = -1;
            } else if (err != NULL) {
                capture_add(err, buffer, (size_t)got);
            }
        }
    }
    if (io_failed) {
        /* §K3: close both read ends before waitpid so a still-writing helper
           cannot hang; discard partial captures and mark failure even if exit 0. */
        if (out_pipe[0] >= 0) {
            close(out_pipe[0]);
            out_pipe[0] = -1;
        }
        if (err_pipe[0] >= 0) {
            close(err_pipe[0]);
            err_pipe[0] = -1;
        }
        stop_fetch_group(pid);
        if (out != NULL) {
            free(out->data);
            captured_init(out);
            out->failed = 1;
        }
        if (err != NULL) {
            free(err->data);
            captured_init(err);
            err->failed = 1;
        }
        if (code != NULL)
            *code = 1;
    } else if (timed_out) {
        stop_fetch_group(pid);
        if (code != NULL)
            *code = 1;
    } else {
        int child = 0;
        pid_t waited;
        if (limit_seconds > 0) {
            for (;;) {
                int wait_ms;
                waited = waitpid(pid, &child, WNOHANG);
                if (waited == pid)
                    break;
                if (waited < 0) {
                    if (errno == EINTR)
                        continue;
                    break;
                }
                if (stall_path != NULL && stall_grew(dirfd, stall_path, &stall_seen, &stall_mtime)) {
                    if (fetch_deadline(&deadline, limit_seconds) != 0) {
                        timed_out = 1;
                        break;
                    }
                }
                wait_ms = fetch_remaining_ms(&deadline);
                if (wait_ms <= 0) {
                    timed_out = 1;
                    break;
                }
                if (wait_ms > 20)
                    wait_ms = 20;
                if (poll(NULL, 0, wait_ms) < 0 && errno != EINTR) {
                    timed_out = 1;
                    break;
                }
            }
        } else {
            do {
                waited = waitpid(pid, &child, 0);
            } while (waited < 0 && errno == EINTR);
        }
        if (timed_out)
            stop_fetch_group(pid);
        if (code != NULL) {
            if (!timed_out && waited == pid && WIFEXITED(child))
                *code = WEXITSTATUS(child);
            else
                *code = 1;
        }
        if (limit_seconds > 0 && !timed_out)
            drain_fetch_group(pid);
    }
    if (active_fetch_pgid == (sig_atomic_t)pid)
        active_fetch_pgid = 0;
    status = 0;
done:
    free_child_envp(child_envp);
    if (local_exe_fd >= 0)
        close(local_exe_fd);
    free(local_exe);
    if (out_pipe[0] >= 0)
        close(out_pipe[0]);
    if (out_pipe[1] >= 0)
        close(out_pipe[1]);
    if (err_pipe[0] >= 0)
        close(err_pipe[0]);
    if (err_pipe[1] >= 0)
        close(err_pipe[1]);
    if (exec_pipe[0] >= 0) close(exec_pipe[0]);
    if (exec_pipe[1] >= 0) close(exec_pipe[1]);
    if (stdin_fd >= 0)
        close(stdin_fd);
    if (!spawned)
        return spawn_err == ENOENT ? -2 : -1;
    return status;
}

static int run_fetch_at(
    int dirfd, char *const argv[], int input_fd, struct captured *out,
    struct captured *err, int *code, long long limit_seconds, const char *stall_path
) {
    return run_fetch_at_fd(dirfd, -1, argv, input_fd, out, err, code, limit_seconds, stall_path);
}

static int run_fetch(
    char *const argv[], int input_fd, struct captured *out, struct captured *err,
    int *code, long long limit_seconds, const char *stall_path
) {
    return run_fetch_at(-1, argv, input_fd, out, err, code, limit_seconds, stall_path);
}

/* No wall-clock limit. pdf, zip, image, and mail stay on this path. */
static int run_captured(
    char *const argv[], int input_fd, struct captured *out, struct captured *err,
    int *code
) {
    return run_fetch(argv, input_fd, out, err, code, 0, NULL);
}

/* Quoted whole seconds for a web fetch: a page read, an HTTP request,
   and one look of watch a page. The limit is a wall-clock total. A
   download does not use this. Its wait is idle time. A bad number fails
   the fetch and does not start the program. */
static int run_timed(
    char *const argv[], int input_fd, struct captured *out, struct captured *err,
    int *code, const char *seconds_text
) {
    long long limit = 0;
    if (parse_fetch_seconds(seconds_text, &limit) != 0) {
        if (out != NULL)
            captured_init(out);
        if (err != NULL)
            captured_init(err);
        if (code != NULL)
            *code = 1;
        return 0;
    }
    return run_fetch(argv, input_fd, out, err, code, limit, NULL);
}

static int write_with_newline(const char *prefix, const char *data, size_t length) {
    if (length == 0)
        return 0;
    if (write_all(1, data, length) != 0)
        return -1;
    if (data[length - 1] != '\n')
        return write_all(1, "\n", 1);
    (void)prefix;
    return 0;
}

