/* Async-signal-safe child and staging temp tracking for on_term_signal. */
static volatile sig_atomic_t active_fetch_pgid;
static volatile sig_atomic_t active_cmd_pid;
static volatile sig_atomic_t active_started_pid;
static volatile sig_atomic_t in_member_child;
static void kill_cmd_tree_sig_safe(pid_t cpid);
static void kill_reaper_children_sig_safe(void);
static size_t snapshot_direct_children_sig_safe(pid_t *out, size_t max_out);
static void kill_new_reaper_children_sig_safe(const pid_t *exclude, size_t exclude_count);
static void reap_adopted_children_sig_safe(pid_t keep_pid);
static volatile sig_atomic_t active_sql_temp_on;
static char active_sql_temp_path[64];

enum {
    ACTIVE_TEMP_ZIP = 0,
    ACTIVE_TEMP_DL = 1,
    ACTIVE_TEMP_IMG = 2,
    ACTIVE_TEMP_DB = 3,
    ACTIVE_TEMP_HTTP_RESP = 4,
    ACTIVE_TEMP_HTTP_REQ = 5,
    ACTIVE_TEMP_CAP = 6,
    ACTIVE_TEMP_STAGE = 7,
    ACTIVE_TEMP_COPY = 8,
    ACTIVE_TEMP_FILE_COUNT = 9
};
struct active_temp_file_slot {
    volatile sig_atomic_t fd;
    volatile sig_atomic_t active;
    char leaf[256];
};
static struct active_temp_file_slot active_temp_files[ACTIVE_TEMP_FILE_COUNT] = {
    { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" },
    { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" },
    { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" }
};

enum {
    ACTIVE_DIR_IMG = 0,
    ACTIVE_DIR_UNZIP = 1,
    ACTIVE_DIR_MAIL = 2,
    ACTIVE_DIR_COPY = 3,
    ACTIVE_DIR_PACK = 4,
    ACTIVE_TEMP_DIR_COUNT = 5
};
struct active_temp_dir_slot {
    volatile sig_atomic_t fd;
    volatile sig_atomic_t active;
    char name[PATH_MAX];
};
static struct active_temp_dir_slot active_temp_dirs[ACTIVE_TEMP_DIR_COUNT] = {
    { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" }, { -1, 0, "" }
};

static void register_active_temp_file(int slot, int dirfd, const char *path_or_leaf) {
    const char *leaf;
    size_t len;
    if (slot < 0 || slot >= ACTIVE_TEMP_FILE_COUNT
        || (dirfd < 0 && dirfd != AT_FDCWD) || path_or_leaf == NULL)
        return;
    if (dirfd == AT_FDCWD) {
        leaf = path_or_leaf;
    } else {
        leaf = strrchr(path_or_leaf, '/');
        leaf = leaf ? leaf + 1 : path_or_leaf;
    }
    len = strlen(leaf);
    if (len == 0 || len >= sizeof active_temp_files[slot].leaf)
        return;
    active_temp_files[slot].active = 0;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    active_temp_files[slot].fd = (sig_atomic_t)dirfd;
    memcpy(active_temp_files[slot].leaf, leaf, len + 1);
    __atomic_signal_fence(__ATOMIC_RELEASE);
    active_temp_files[slot].active = 1;
}

static void clear_active_temp_file(int slot) {
    if (slot >= 0 && slot < ACTIVE_TEMP_FILE_COUNT) {
        __atomic_signal_fence(__ATOMIC_RELEASE);
        active_temp_files[slot].active = 0;
        __atomic_signal_fence(__ATOMIC_RELEASE);
        active_temp_files[slot].fd = -1;
    }
}

static void register_active_temp_dir(int slot, int dirfd, const char *name) {
    size_t len;
    if (slot < 0 || slot >= ACTIVE_TEMP_DIR_COUNT || name == NULL)
        return;
    len = strlen(name);
    if (len == 0 || len >= sizeof active_temp_dirs[slot].name)
        return;
    active_temp_dirs[slot].active = 0;
    __atomic_signal_fence(__ATOMIC_RELEASE);
    active_temp_dirs[slot].fd = (sig_atomic_t)dirfd;
    memcpy(active_temp_dirs[slot].name, name, len + 1);
    __atomic_signal_fence(__ATOMIC_RELEASE);
    active_temp_dirs[slot].active = 1;
}

static void clear_active_temp_dir(int slot) {
    if (slot >= 0 && slot < ACTIVE_TEMP_DIR_COUNT) {
        __atomic_signal_fence(__ATOMIC_RELEASE);
        active_temp_dirs[slot].active = 0;
        __atomic_signal_fence(__ATOMIC_RELEASE);
    }
}

static void block_term_sigs(sigset_t *old_mask) {
    sigset_t tmask;
    sigemptyset(&tmask);
    sigaddset(&tmask, SIGTERM);
    sigaddset(&tmask, SIGINT);
    sigaddset(&tmask, SIGHUP);
    sigaddset(&tmask, SIGQUIT);
    (void)sigprocmask(SIG_BLOCK, &tmask, old_mask);
}

static void restore_term_sigs(const sigset_t *old_mask) {
    (void)sigprocmask(SIG_SETMASK, old_mask, NULL);
}

/* R26-2/R27-1/R27-2/R28-5: Return 1 when this process has a controlling
   terminal (even if currently backgrounded in a shell, so 'prog &' -> 'fg'
   stops and resumes Perform and its command together like bash/python/C). */
static int cmd_has_controlling_tty(void) {
    int fds[3] = { 0, 2, 1 };
    for (int i = 0; i < 3; i++) {
        if (isatty(fds[i]) && tcgetpgrp(fds[i]) >= 0)
            return 1;
    }
    int fd = open("/dev/tty", O_RDWR | O_CLOEXEC | O_NOCTTY);
    if (fd >= 0) {
        int has_tty = (tcgetpgrp(fd) >= 0);
        close(fd);
        if (has_tty)
            return 1;
    }
    return 0;
}

/* One line of a result: the bytes, then how many. The compiler passes this. */
struct result_line {
    const char *text;
    size_t length;
};

static int no_replay_active;
static mode_t j1_startup_umask;
static int j1_umask_init;

static mode_t j1_get_umask(void) {
    if (!j1_umask_init) {
        mode_t u = umask(0);
        umask(u);
        j1_startup_umask = u;
        j1_umask_init = 1;
    }
    return j1_startup_umask;
}

static int write_all(int fd, const char *text, size_t length) {
    size_t done = 0;
    while (done < length) {
        ssize_t wrote = write(fd, text + done, length - done);
        if (wrote < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (wrote == 0) {
            errno = EIO;
            return -1;
        }
        done += (size_t)wrote;
    }
    return 0;
}

static int read_all_fd(int fd, char **out, size_t *out_len) {
    char *buf = NULL;
    size_t len = 0;
    size_t cap = 0;
    for (;;) {
        char chunk[16384];
        ssize_t got = read(fd, chunk, sizeof chunk);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            free(buf);
            *out = NULL;
            *out_len = 0;
            return -1;
        }
        if (got == 0)
            break;
        if ((size_t)got > (size_t)-1 - len - 1) {
            free(buf);
            errno = ENOMEM;
            *out = NULL;
            *out_len = 0;
            return -1;
        }
        if (len + (size_t)got + 1 > cap) {
            size_t next_cap = cap == 0 ? 16384 : cap * 2;
            char *grown;
            while (next_cap < len + (size_t)got + 1) {
                if (next_cap > (size_t)-1 / 2) {
                    next_cap = len + (size_t)got + 1;
                    break;
                }
                next_cap *= 2;
            }
            grown = realloc(buf, next_cap);
            if (grown == NULL) {
                free(buf);
                errno = ENOMEM;
                *out = NULL;
                *out_len = 0;
                return -1;
            }
            buf = grown;
            cap = next_cap;
        }
        memcpy(buf + len, chunk, (size_t)got);
        len += (size_t)got;
    }
    if (buf == NULL) {
        buf = malloc(1);
        if (buf == NULL) {
            errno = ENOMEM;
            *out = NULL;
            *out_len = 0;
            return -1;
        }
    }
    buf[len] = '\0';
    *out = buf;
    *out_len = len;
    return 0;
}

enum {
    J1_CREATE = 1,
    J1_FOR_WRITE = 2
};

struct j1_target {
    char *resolved;
    char *parent_dir;
    int exists;
    dev_t dev;
    ino_t ino;
    mode_t mode;
    dev_t parent_dev;
    ino_t parent_ino;
};

static void j1_target_free(struct j1_target *t) {
    if (t == NULL)
        return;
    free(t->resolved);
    free(t->parent_dir);
    t->resolved = NULL;
    t->parent_dir = NULL;
}

static char *j1_join_dir_leaf(const char *dir, const char *leaf) {
    size_t dlen = strlen(dir);
    size_t llen = strlen(leaf);
    int need_slash = !(dlen == 1 && dir[0] == '/');
    char *out = malloc(dlen + (size_t)need_slash + llen + 1);
    if (out == NULL)
        return NULL;
    memcpy(out, dir, dlen);
    if (need_slash)
        out[dlen] = '/';
    memcpy(out + dlen + (size_t)need_slash, leaf, llen);
    out[dlen + (size_t)need_slash + llen] = '\0';
    return out;
}

static int j1_split_parent_leaf(const char *path, char **parent_out, char **leaf_out) {
    size_t len;
    const char *slash;
    char *parent;
    char *leaf;
    if (path == NULL || path[0] == '\0') {
        errno = ENOENT;
        return -1;
    }
    len = strlen(path);
    if (len > 1 && path[len - 1] == '/') {
        errno = ENOTDIR;
        return -1;
    }
    if (len == 1 && path[0] == '/') {
        errno = EISDIR;
        return -1;
    }
    slash = strrchr(path, '/');
    if (slash == NULL) {
        parent = strdup(".");
        leaf = strdup(path);
    } else if (slash == path) {
        parent = strdup("/");
        leaf = strdup(slash + 1);
    } else {
        size_t plen = (size_t)(slash - path);
        parent = malloc(plen + 1);
        if (parent != NULL) {
            memcpy(parent, path, plen);
            parent[plen] = '\0';
        }
        leaf = strdup(slash + 1);
    }
    if (parent == NULL || leaf == NULL) {
        free(parent);
        free(leaf);
        errno = ENOMEM;
        return -1;
    }
    if (strcmp(leaf, ".") == 0 || strcmp(leaf, "..") == 0) {
        free(parent);
        free(leaf);
        errno = EISDIR;
        return -1;
    }
    *parent_out = parent;
    *leaf_out = leaf;
    return 0;
}

static int j1_record_parent(struct j1_target *t) {
    struct stat st;
    if (stat(t->parent_dir, &st) != 0) {
        int saved = errno;
        j1_target_free(t);
        errno = saved;
        return -1;
    }
    t->parent_dev = st.st_dev;
    t->parent_ino = st.st_ino;
    return 0;
}

static int j1_resolve(
    const char *path, int flags, int *missing_out, struct j1_target *out
) {
    char *cur = NULL;
    int hops = 0;
    if (missing_out != NULL)
        *missing_out = 0;
    memset(out, 0, sizeof *out);
    if (path == NULL || path[0] == '\0') {
        errno = ENOENT;
        return -1;
    }
    cur = strdup(path);
    if (cur == NULL) {
        errno = ENOMEM;
        return -1;
    }
    for (;;) {
        char *parent = NULL;
        char *leaf = NULL;
        char real_parent[PATH_MAX];
        char *cand = NULL;
        struct stat st;
        if (j1_split_parent_leaf(cur, &parent, &leaf) != 0) {
            int saved = errno;
            free(cur);
            errno = saved;
            return -1;
        }
        if (realpath(parent, real_parent) == NULL) {
            int saved = errno;
            if (saved == ENOENT && missing_out != NULL)
                *missing_out = 1;
            free(parent);
            free(leaf);
            free(cur);
            errno = saved;
            return -1;
        }
        cand = j1_join_dir_leaf(real_parent, leaf);
        free(parent);
        free(leaf);
        free(cur);
        cur = NULL;
        if (cand == NULL) {
            errno = ENOMEM;
            return -1;
        }
        if (lstat(cand, &st) != 0) {
            int saved = errno;
            if (saved == ENOENT) {
                if (missing_out != NULL)
                    *missing_out = 1;
                if (!(flags & J1_CREATE)) {
                    free(cand);
                    errno = ENOENT;
                    return -1;
                }
                out->resolved = cand;
                out->parent_dir = strdup(real_parent);
                if (out->parent_dir == NULL) {
                    free(cand);
                    out->resolved = NULL;
                    errno = ENOMEM;
                    return -1;
                }
                out->exists = 0;
                out->mode = (mode_t)(0666 & ~j1_get_umask());
                return j1_record_parent(out);
            }
            free(cand);
            errno = saved;
            return -1;
        }
        if (S_ISLNK(st.st_mode)) {
            char target[PATH_MAX];
            ssize_t tlen;
            hops++;
            if (hops > 40) {
                free(cand);
                errno = ELOOP;
                return -1;
            }
            tlen = readlink(cand, target, sizeof target - 1);
            if (tlen < 0) {
                int saved = errno;
                free(cand);
                errno = saved;
                return -1;
            }
            target[tlen] = '\0';
            if (tlen == 0) {
                free(cand);
                errno = ENOENT;
                return -1;
            }
            if (target[0] == '/')
                cur = strdup(target);
            else
                cur = j1_join_dir_leaf(real_parent, target);
            free(cand);
            if (cur == NULL) {
                errno = ENOMEM;
                return -1;
            }
            continue;
        }
        if (!S_ISREG(st.st_mode)) {
            int err = S_ISDIR(st.st_mode) ? EISDIR : EINVAL;
            free(cand);
            errno = err;
            return -1;
        }
        if ((flags & J1_FOR_WRITE)
            && ((st.st_mode & 0222) == 0
                || (geteuid() != 0 && access(cand, W_OK) != 0))) {
            free(cand);
            errno = EACCES;
            return -1;
        }
        out->resolved = cand;
        out->parent_dir = strdup(real_parent);
        if (out->parent_dir == NULL) {
            free(cand);
            out->resolved = NULL;
            errno = ENOMEM;
            return -1;
        }
        out->exists = 1;
        out->dev = st.st_dev;
        out->ino = st.st_ino;
        out->mode = st.st_mode & 0777;
        return j1_record_parent(out);
    }
}

static int j1_revalidate(const char *req_path, const struct j1_target *orig, int flags) {
    struct j1_target now;
    int missing = 0;
    if (j1_resolve(req_path, flags, &missing, &now) != 0)
        return -1;
    if (strcmp(now.resolved, orig->resolved) != 0 || now.exists != orig->exists) {
        j1_target_free(&now);
        errno = ESTALE;
        return -1;
    }
    if (orig->exists && (now.dev != orig->dev || now.ino != orig->ino)) {
        j1_target_free(&now);
        errno = ESTALE;
        return -1;
    }
    j1_target_free(&now);
    return 0;
}

static int j1_lock_parent_dir(const struct j1_target *t, int *dirfd_out) {
    int fd;
    *dirfd_out = -1;
    for (;;) {
        fd = open(t->parent_dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (fd < 0 && errno == EINTR)
            continue;
        break;
    }
    if (fd < 0)
        return -1;
    for (;;) {
        if (flock(fd, LOCK_EX) == 0)
            break;
        if (errno == EINTR)
            continue;
        {
            int saved = errno;
            close(fd);
            errno = saved;
            return -1;
        }
    }
    *dirfd_out = fd;
    return 0;
}

static void j1_unlock_parent_dir(int dirfd) {
    if (dirfd >= 0) {
        (void)flock(dirfd, LOCK_UN);
        close(dirfd);
    }
}

static int j1_verify_locked_parent(
    int dirfd, const char *req_path, int flags, int *missing_out,
    struct j1_target *orig_expected, struct j1_target *out
) {
    struct stat dst;
    struct stat pst;
    if (fstat(dirfd, &dst) != 0)
        return -1;
    if (j1_resolve(req_path, flags, missing_out, out) != 0)
        return -1;
    if (strcmp(out->resolved, orig_expected->resolved) != 0
        || stat(out->parent_dir, &pst) != 0
        || pst.st_dev != dst.st_dev || pst.st_ino != dst.st_ino) {
        j1_target_free(out);
        errno = ESTALE;
        return -1;
    }
    return 0;
}

#include <sys/random.h>

static int j1_make_temp_at(
    const struct j1_target *t, const char *prefix, char **temp_out,
    int *fd_out, int *dirfd_out
) {
    const char *p = prefix != NULL ? prefix : ".perform-tmp-";
    static const char alphabet[] = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    size_t dlen = strlen(t->parent_dir), plen = strlen(p);
    int slash = !(dlen == 1 && t->parent_dir[0] == '/');
    int dirfd = -1, fd = -1, saved;
    char *name = NULL, *leaf;
    struct stat st;
    *temp_out = NULL; *fd_out = -1; *dirfd_out = -1;
    name = malloc(dlen + (size_t)slash + plen + 7);
    if (name == NULL) return -1;
    memcpy(name, t->parent_dir, dlen);
    if (slash) name[dlen] = '/';
    leaf = name + dlen + (size_t)slash;
    memcpy(leaf, p, plen);
    for (;;) {
        dirfd = open(t->parent_dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        if (dirfd < 0 && errno == EINTR) continue;
        break;
    }
    if (dirfd < 0 || fstat(dirfd, &st) != 0) goto failed;
    if ((t->parent_dev != 0 || t->parent_ino != 0)
        && (st.st_dev != t->parent_dev || st.st_ino != t->parent_ino)) {
        errno = ESTALE; goto failed;
    }
    for (int attempt = 0; attempt < 128; attempt++) {
        unsigned char random_bytes[6];
        ssize_t got;
        do { got = getrandom(random_bytes, sizeof random_bytes, 0); } while (got < 0 && errno == EINTR);
        if (got != (ssize_t)sizeof random_bytes) {
            int rnd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
            if (rnd < 0) goto failed;
            size_t used = 0;
            while (used < sizeof random_bytes) {
                ssize_t n = read(rnd, random_bytes + used, sizeof random_bytes - used);
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) { close(rnd); errno = EIO; goto failed; }
                used += (size_t)n;
            }
            close(rnd);
        }
        for (int j = 0; j < 6; j++) leaf[plen + j] = alphabet[random_bytes[j] % (sizeof alphabet - 1)];
        leaf[plen + 6] = '\0';
        do { fd = openat(dirfd, leaf, O_RDWR | O_CREAT | O_EXCL | O_CLOEXEC, 0600); }
        while (fd < 0 && errno == EINTR);
        if (fd >= 0) { *temp_out = name; *fd_out = fd; *dirfd_out = dirfd; return 0; }
        if (errno != EEXIST) goto failed;
    }
    errno = EEXIST;
failed:
    saved = errno;
    if (dirfd >= 0) close(dirfd);
    free(name);
    errno = saved;
    return -1;
}

static int j1_make_temp(
    const struct j1_target *t, const char *prefix, char **temp_out, int *fd_out
) {
    int dirfd = -1;
    int rc = j1_make_temp_at(t, prefix, temp_out, fd_out, &dirfd);
    if (dirfd >= 0) close(dirfd);
    return rc;
}

static void j1_unlink_temp_at(int dirfd, const char *temp) {
    const char *leaf = strrchr(temp, '/');
    if (dirfd >= 0 && leaf != NULL) (void)unlinkat(dirfd, leaf + 1, 0);
    else (void)unlink(temp);
}

static void j1_unlink_temp_at_id(int dirfd, const char *temp, const struct stat *identity) {
    struct stat current;
    const char *slash = strrchr(temp, '/');
    const char *leaf = slash ? slash + 1 : temp;
    if (identity == NULL) return;
    if (dirfd >= 0) {
        if (fstatat(dirfd, leaf, &current, AT_SYMLINK_NOFOLLOW) == 0
            && current.st_dev == identity->st_dev && current.st_ino == identity->st_ino)
            (void)unlinkat(dirfd, leaf, 0);
    } else if (lstat(temp, &current) == 0
               && current.st_dev == identity->st_dev && current.st_ino == identity->st_ino)
        (void)unlink(temp);
}

static int j1_publish_temp_at_id(const char *, const struct j1_target *, int, const char *, int, const struct stat *);
static int j1_publish_temp_at(
    const char *req_path, const struct j1_target *t,
    int temp_origin_dirfd, const char *temp, int flags
) {
    struct stat identity;
    const char *leaf = strrchr(temp, '/');
    int found = temp_origin_dirfd >= 0
        ? fstatat(temp_origin_dirfd, leaf ? leaf + 1 : temp, &identity, AT_SYMLINK_NOFOLLOW)
        : lstat(temp, &identity);
    return j1_publish_temp_at_id(req_path, t, temp_origin_dirfd, temp, flags,
                                 found == 0 ? &identity : NULL);
}

static int j1_publish_temp_at_id(
    const char *req_path, const struct j1_target *t,
    int temp_origin_dirfd, const char *temp, int flags, const struct stat *identity
) {
    int dirfd = -1, temp_dirfd = -1, saved, moved = 0;
    struct stat pst, ost, entry_st, cleanup_st;
    char *temp_parent = NULL, *temp_leaf = NULL;
    const char *dst_leaf = strrchr(t->resolved, '/');
    if (dst_leaf == NULL || dst_leaf[1] == '\0') { errno = EINVAL; goto failed; }
    dst_leaf++;
    if (j1_split_parent_leaf(temp, &temp_parent, &temp_leaf) != 0) goto failed;
    temp_dirfd = temp_origin_dirfd;
    if (temp_dirfd < 0) {
        temp_dirfd = open(temp_parent, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        if (temp_dirfd < 0) goto failed;
    }
    if (identity == NULL || fstatat(temp_dirfd, temp_leaf, &entry_st, AT_SYMLINK_NOFOLLOW) != 0
        || !S_ISREG(entry_st.st_mode) || entry_st.st_dev != identity->st_dev
        || entry_st.st_ino != identity->st_ino) { errno = ESTALE; goto failed; }
    if (fstat(temp_dirfd, &ost) != 0) goto failed;
    if ((t->parent_dev != 0 || t->parent_ino != 0)
        && (ost.st_dev != t->parent_dev || ost.st_ino != t->parent_ino)) {
        errno = ESTALE; goto failed;
    }
    dirfd = open(t->parent_dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (dirfd < 0 || fstat(dirfd, &pst) != 0) goto failed;
    if (pst.st_dev != ost.st_dev || pst.st_ino != ost.st_ino) {
        moved = 1; errno = ESTALE; goto failed;
    }
    if (j1_revalidate(req_path, t, flags) != 0) goto failed;
    if (fstatat(dirfd, dst_leaf, &entry_st, AT_SYMLINK_NOFOLLOW) == 0) {
        if (!t->exists || !S_ISREG(entry_st.st_mode)
            || entry_st.st_dev != t->dev || entry_st.st_ino != t->ino) {
            errno = ESTALE; goto failed;
        }
    } else if (errno != ENOENT || t->exists) goto failed;
    if (t->exists) {
        /* Exchange keeps the displaced entry available for identity checking.
           A plain rename would destroy a target swapped in after fstatat. */
        do { saved = renameat2(temp_dirfd, temp_leaf, dirfd, dst_leaf, RENAME_EXCHANGE); }
        while (saved < 0 && errno == EINTR);
        if (saved != 0) goto failed;
        if (fstatat(temp_dirfd, temp_leaf, &entry_st, AT_SYMLINK_NOFOLLOW) != 0
            || entry_st.st_dev != t->dev || entry_st.st_ino != t->ino) {
            int stale = ESTALE;
            /* Put the unexpected entry back; the failure path removes our stage. */
            do { saved = renameat2(temp_dirfd, temp_leaf, dirfd, dst_leaf, RENAME_EXCHANGE); }
            while (saved < 0 && errno == EINTR);
            if (saved != 0) stale = errno;
            errno = stale;
            goto failed;
        }
        j1_unlink_temp_at_id(temp_dirfd, temp, &entry_st);
    } else {
        do { saved = renameat2(temp_dirfd, temp_leaf, dirfd, dst_leaf, RENAME_NOREPLACE); }
        while (saved < 0 && errno == EINTR);
    }
    if (saved != 0) goto failed;
    if (temp_origin_dirfd < 0) close(temp_dirfd);
    close(dirfd); free(temp_parent); free(temp_leaf);
    member_committed = 1;
    return 0;
failed:
    saved = errno;
    if (temp_origin_dirfd >= 0 && temp_leaf != NULL && identity != NULL
        && fstatat(temp_origin_dirfd, temp_leaf, &cleanup_st, AT_SYMLINK_NOFOLLOW) == 0
        && cleanup_st.st_dev == identity->st_dev && cleanup_st.st_ino == identity->st_ino)
        (void)unlinkat(temp_origin_dirfd, temp_leaf, 0);
    else if (temp_origin_dirfd < 0 && temp_dirfd >= 0 && temp_leaf != NULL && !moved
        && identity != NULL && fstatat(temp_dirfd, temp_leaf, &cleanup_st, AT_SYMLINK_NOFOLLOW) == 0
        && cleanup_st.st_dev == identity->st_dev && cleanup_st.st_ino == identity->st_ino)
        (void)unlinkat(temp_dirfd, temp_leaf, 0);
    else if (temp_leaf == NULL && temp != NULL) {
        const char *slash = strrchr(temp, '/');
        const char *leaf = slash ? slash + 1 : temp;
        if (leaf[0] != '\0' && strcmp(leaf, ".") != 0 && strcmp(leaf, "..") != 0) {
            int cleanup_fd = temp_origin_dirfd >= 0 ? temp_origin_dirfd : temp_dirfd;
            if (cleanup_fd >= 0 && (temp_origin_dirfd >= 0 || !moved)
                && fstatat(cleanup_fd, leaf, &cleanup_st, AT_SYMLINK_NOFOLLOW) == 0
                && identity != NULL && S_ISREG(cleanup_st.st_mode)
                && cleanup_st.st_dev == identity->st_dev
                && cleanup_st.st_ino == identity->st_ino) {
                if (temp_origin_dirfd >= 0)
                    (void)unlinkat(temp_origin_dirfd, leaf, 0);
                else
                    (void)unlinkat(temp_dirfd, leaf, 0);
            }
        }
    }
    if (temp_origin_dirfd < 0 && temp_dirfd >= 0) close(temp_dirfd);
    if (dirfd >= 0) close(dirfd);
    free(temp_parent); free(temp_leaf);
    errno = saved;
    return -1;
}

static int j1_publish_temp(
    const char *req_path, const struct j1_target *t, const char *temp, int flags
) {
    return j1_publish_temp_at(req_path, t, -1, temp, flags);
}

static int j1_stage_publish_mode(
    const char *req_path, const struct j1_target *t,
    const char *data, size_t len, int flags, mode_t requested_mode
) {
    char *temp = NULL;
    int fd = -1, origin = -1;
    int saved, rc;
    struct stat identity;
    sigset_t old_tmask;
    block_term_sigs(&old_tmask);
    rc = j1_make_temp_at(t, ".perform-XXXXXX", &temp, &fd, &origin);
    if (rc == 0)
        register_active_temp_file(ACTIVE_TEMP_STAGE, origin, temp);
    restore_term_sigs(&old_tmask);
    if (rc != 0)
        return -1;
    if (fstat(fd, &identity) != 0) {
        saved = errno;
        close(fd);
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at(origin, temp);
        clear_active_temp_file(ACTIVE_TEMP_STAGE);
        restore_term_sigs(&old_tmask);
        close(origin); free(temp);
        errno = saved;
        return -1;
    }
    if (len > 0 && write_all(fd, data, len) != 0) {
        saved = errno;
        close(fd);
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at_id(origin, temp, &identity);
        clear_active_temp_file(ACTIVE_TEMP_STAGE);
        restore_term_sigs(&old_tmask);
        close(origin);
        free(temp);
        errno = saved;
        return -1;
    }
    if (fchmod(fd, requested_mode == (mode_t)-1 ? t->mode : requested_mode) != 0) {
        saved = errno;
        close(fd);
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at_id(origin, temp, &identity);
        clear_active_temp_file(ACTIVE_TEMP_STAGE);
        restore_term_sigs(&old_tmask);
        close(origin);
        free(temp);
        errno = saved;
        return -1;
    }
    if (fsync(fd) != 0) {
        saved = errno;
        close(fd);
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at_id(origin, temp, &identity);
        clear_active_temp_file(ACTIVE_TEMP_STAGE);
        restore_term_sigs(&old_tmask);
        close(origin);
        free(temp);
        errno = saved;
        return -1;
    }
    if (close(fd) != 0) {
        saved = errno;
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at_id(origin, temp, &identity);
        clear_active_temp_file(ACTIVE_TEMP_STAGE);
        restore_term_sigs(&old_tmask);
        close(origin);
        free(temp);
        errno = saved;
        return -1;
    }
    block_term_sigs(&old_tmask);
    rc = j1_publish_temp_at_id(req_path, t, origin, temp, flags, &identity);
    saved = errno;
    clear_active_temp_file(ACTIVE_TEMP_STAGE);
    restore_term_sigs(&old_tmask);
    if (rc != 0) {
        free(temp);
        close(origin);
        errno = saved;
        return -1;
    }
    close(origin);
    free(temp);
    return 0;
}

static int j1_stage_publish(
    const char *req_path, const struct j1_target *t,
    const char *data, size_t len, int flags
) {
    return j1_stage_publish_mode(req_path, t, data, len, flags, (mode_t)-1);
}


static int j1_read_file_exact(const char *path, char **out, size_t *out_len) {
    int fd;
    int rc;
    int open_flags;
    struct stat before, opened;
    if (lstat(path, &before) != 0 || !S_ISREG(before.st_mode))
        return -1;
    for (;;) {
        fd = open(path, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
        if (fd < 0 && errno == EINTR)
            continue;
        break;
    }
    if (fd < 0)
        return -1;
    open_flags = fcntl(fd, F_GETFL);
    if (fstat(fd, &opened) != 0 || !S_ISREG(opened.st_mode)
        || opened.st_dev != before.st_dev || opened.st_ino != before.st_ino
        || open_flags < 0 || fcntl(fd, F_SETFL, open_flags & ~O_NONBLOCK) != 0) {
        close(fd);
        return -1;
    }
    rc = read_all_fd(fd, out, out_len);
    {
        int saved = errno;
        close(fd);
        errno = saved;
    }
    return rc;
}

static int j1_check_no_symlink_components(
    const char *path, int *found_symlink
) {
    size_t len;
    size_t pos;
    char *buf;
    *found_symlink = 0;
    if (path == NULL || path[0] == '\0') {
        errno = EINVAL;
        return -1;
    }
    len = strlen(path);
    while (len > 1 && path[len - 1] == '/')
        len--;
    buf = malloc(len + 1);
    if (buf == NULL) {
        errno = ENOMEM;
        return -1;
    }
    memcpy(buf, path, len);
    buf[len] = '\0';
    pos = (buf[0] == '/') ? 1 : 0;
    while (pos <= len) {
        size_t start = pos;
        char saved_ch;
        struct stat st;
        while (pos < len && buf[pos] == '/')
            pos++;
        start = pos;
        while (pos < len && buf[pos] != '/')
            pos++;
        if (pos == start)
            break;
        saved_ch = buf[pos];
        buf[pos] = '\0';
        if (lstat(buf, &st) != 0) {
            int saved = errno;
            free(buf);
            errno = saved;
            return -1;
        }
        if (S_ISLNK(st.st_mode)) {
            free(buf);
            *found_symlink = 1;
            return 0;
        }
        buf[pos] = saved_ch;
    }
    free(buf);
    return 0;
}

/* §J3 lexical path normalization. Does not touch the filesystem. */
static int j1_normalize_path(
    const char *in, size_t in_len, int reject_dotdot,
    char **out, size_t *out_len, int *had_dotdot, int *is_abs
) {
    size_t i = 0;
    int abs_flag = 0;
    char **parts = NULL;
    size_t nparts = 0;
    size_t cap = 0;
    char *res = NULL;
    size_t rlen = 0;
    size_t k;
    if (had_dotdot != NULL)
        *had_dotdot = 0;
    if (is_abs != NULL)
        *is_abs = 0;
    *out = NULL;
    *out_len = 0;
    if (in == NULL)
        return -1;
    if (in_len > 0 && in[in_len - 1] == '\n')
        in_len--;
    if (in_len == 0)
        return -1;
    for (i = 0; i < in_len; i++) {
        if (in[i] == '\0' || in[i] == '\n' || in[i] == '\r')
            return -1;
    }
    abs_flag = (in[0] == '/');
    if (is_abs != NULL)
        *is_abs = abs_flag;
    i = 0;
    while (i < in_len) {
        size_t start;
        size_t plen;
        while (i < in_len && in[i] == '/')
            i++;
        start = i;
        while (i < in_len && in[i] != '/')
            i++;
        plen = i - start;
        if (plen == 0)
            break;
        if (plen == 1 && in[start] == '.')
            continue;
        if (plen == 2 && in[start] == '.' && in[start + 1] == '.') {
            if (had_dotdot != NULL)
                *had_dotdot = 1;
            if (reject_dotdot) {
                for (k = 0; k < nparts; k++)
                    free(parts[k]);
                free(parts);
                return -1;
            }
        }
        if (nparts == cap) {
            size_t ncap = cap == 0 ? 8 : cap * 2;
            char **grown = realloc(parts, ncap * sizeof *grown);
            if (grown == NULL) {
                for (k = 0; k < nparts; k++)
                    free(parts[k]);
                free(parts);
                errno = ENOMEM;
                return -1;
            }
            parts = grown;
            cap = ncap;
        }
        parts[nparts] = malloc(plen + 1);
        if (parts[nparts] == NULL) {
            for (k = 0; k < nparts; k++)
                free(parts[k]);
            free(parts);
            errno = ENOMEM;
            return -1;
        }
        memcpy(parts[nparts], in + start, plen);
        parts[nparts][plen] = '\0';
        nparts++;
    }
    if (nparts == 0) {
        free(parts);
        res = strdup(abs_flag ? "/" : ".");
        if (res == NULL) {
            errno = ENOMEM;
            return -1;
        }
        *out = res;
        *out_len = 1;
        return 0;
    }
    rlen = abs_flag ? 1 : 0;
    for (k = 0; k < nparts; k++)
        rlen += strlen(parts[k]) + (k + 1 < nparts ? 1 : 0);
    res = malloc(rlen + 1);
    if (res == NULL) {
        for (k = 0; k < nparts; k++)
            free(parts[k]);
        free(parts);
        errno = ENOMEM;
        return -1;
    }
    {
        size_t pos = 0;
        if (abs_flag)
            res[pos++] = '/';
        for (k = 0; k < nparts; k++) {
            size_t plen = strlen(parts[k]);
            if (k > 0)
                res[pos++] = '/';
            memcpy(res + pos, parts[k], plen);
            pos += plen;
            free(parts[k]);
        }
        res[pos] = '\0';
        *out = res;
        *out_len = pos;
    }
    free(parts);
    return 0;
}

static char *kept_name;
static size_t kept_name_length;
static char *kept_formatted;
static size_t kept_formatted_length;
static char *kept_matches;
static size_t kept_matches_length;
static int kept_search_mark;
/* Names just written by find or list. Not the command text.
   Hand back, read a file, replace text, and search text read them
   when the walk number is set. */
static char *kept_lines;
static size_t kept_lines_length;

static int same_word(const char *word, size_t length, const char *text);
static int command_finished(void);
static int write_kept_command_lines(int fd);
static int write_kept_command_text(void);

static int search_failure_lines(const char *text, size_t length) {
    return kept_search_mark
        && same_word(text, length, "the failing lines")
        && kept_name != NULL
        && same_word(kept_name, kept_name_length, "the failure");
}

static int write_kept_failure_lines(void) {
    const char *buffer = kept_matches == NULL ? "" : kept_matches;
    size_t total = kept_matches == NULL ? 0 : kept_matches_length;
    size_t start = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        if (write_all(2, buffer + start, end - start) != 0
            || write_all(2, "\n", 1) != 0)
            return -1;
        if (end >= total)
            break;
        start = end + 1;
    }
    return 0;
}

static int current_member(const char *text, size_t length) {
    return same_word(text, length, "the file")
        || same_word(text, length, "the row")
        || same_word(text, length, "the path");
}

/* Bytes a quiet step would have written when it stood alone. */
static char *kept_block;
static size_t kept_block_length;
/* The one-line name holds those bytes and leaves the block for the next step. */
static char *kept_passed_name;
static size_t kept_passed_name_length;
static char *kept_passed;
static size_t kept_passed_length;
/* The quiet hash keeps the digest. The PDF block stays the text. */
static char *kept_hash;
static size_t kept_hash_length;
/* The quiet find keeps the row. A quiet save or change keeps the id line. A miss keeps no lines. */
static char *kept_row;
static size_t kept_row_length;
/* Counts kept_row publications so adopt() sees a repeated identical fallback. */
static unsigned long kept_row_gen;
/* Piece 446. The quiet resize keeps the new file's path, then a line break. */
static char *kept_picture;
static size_t kept_picture_length;
/* The quiet page keeps the page text. */
static char *kept_page;
static size_t kept_page_length;
/* The quiet match keeps the match. It also keeps the first part, the second part, and the third part. A miss keeps no lines. */
static char *kept_match;
static size_t kept_match_length;
static char *kept_first;
static size_t kept_first_length;
static char *kept_second;
static size_t kept_second_length;
static char *kept_third;
static size_t kept_third_length;
/* The quiet config read keeps the value. */
static char *kept_value;
static size_t kept_value_length;

/* Lines kept by do several at once, in the order the members finish. */
static char *kept_results;
static size_t kept_results_length;
static int results_ready;
/* The composer sets these while a program runs. One helper then
   owns the reason: a quiet earlier try, a listen reply, and a
   captured test. Outside the composer both stay null. */
static void (*composer_fail)(const char *bytes, size_t len);
static void (*composer_fail_leave)(const char *bytes, size_t len);
/* Set after the reason buffer is freed. A jump from inside the
   record would skip that free. */
static void (*composer_unwind)(void);

/* Finish 0 returns without a reason. The composer writes that one.
   Finish 2 and finish 4 used to write here. They hand the same bytes
   to the composer instead. Finish 2 still marks the results ready. */
static int hand_reason(const char *bytes, size_t len, int finish) {
    if (!finish)
        return 1;
    if (bytes == NULL) {
        bytes = "";
        len = 0;
    }
    if (finish == 2 && !results_ready)
        results_ready = 1;
    if (composer_fail != NULL) {
        composer_fail(bytes, len);
        return 1;
    }
    if (len > 0)
        write_all(2, bytes, len);
    if (finish == 2 || finish == 4)
        return 1;
    exit(1);
    return 1;
}

static int hand_reason_text(
    const char *prefix, const char *text, size_t text_len, int finish
) {
    size_t plen;
    size_t total;
    int add_nl;
    char *buf;
    int code;
    if (!finish)
        return 1;
    if (prefix == NULL)
        prefix = "";
    if (text == NULL)
        text_len = 0;
    plen = strlen(prefix);
    add_nl = 1;
    if (text_len > 0 && text[text_len - 1] == '\n')
        add_nl = 0;
    else if (text_len == 0 && plen > 0 && prefix[plen - 1] == '\n')
        add_nl = 0;
    total = plen + text_len + (size_t)add_nl;
    buf = malloc(total + 1);
    if (buf == NULL)
        perform_fatal_oom_exit("the program ran out of memory\n", 30);
    memcpy(buf, prefix, plen);
    if (text_len > 0)
        memcpy(buf + plen, text, text_len);
    if (add_nl)
        buf[plen + text_len] = '\n';
    buf[total] = '\0';
    code = hand_reason(buf, total, finish);
    free(buf);
    return code;
}

/* A helper that used to write and exit. The composer unwinds to the
   step instead, so a block, a retry, or a listen can hold the failure. */
static void leave_reason(const char *bytes, size_t len) {
    if (bytes == NULL) {
        bytes = "";
        len = 0;
    }
    if (composer_fail_leave != NULL) {
        composer_fail_leave(bytes, len);
        if (composer_unwind != NULL)
            composer_unwind();
        return;
    }
    if (len > 0)
        write_all(2, bytes, len);
    exit(1);
}

static void leave_reason_text(const char *prefix, const char *text, size_t text_len) {
    size_t plen;
    size_t total;
    int add_nl;
    char *buf;
    if (prefix == NULL)
        prefix = "";
    if (text == NULL)
        text_len = 0;
    plen = strlen(prefix);
    add_nl = 1;
    if (text_len > 0 && text[text_len - 1] == '\n')
        add_nl = 0;
    else if (text_len == 0 && plen > 0 && prefix[plen - 1] == '\n')
        add_nl = 0;
    total = plen + text_len + (size_t)add_nl;
    buf = malloc(total + 1);
    if (buf == NULL)
        perform_fatal_oom_exit("the program ran out of memory\n", 30);
    memcpy(buf, prefix, plen);
    if (text_len > 0)
        memcpy(buf + plen, text, text_len);
    if (add_nl)
        buf[plen + text_len] = '\n';
    buf[total] = '\0';
    if (composer_fail_leave != NULL) {
        composer_fail_leave(buf, total);
        free(buf);
        if (composer_unwind != NULL)
            composer_unwind();
        return;
    }
    leave_reason(buf, total);
    free(buf);
}

void hand_back_a_result(
    const struct result_line *lines, size_t count, int walk
) {
    if (walk == 1) {
        const char *buffer = kept_lines == NULL ? "" : kept_lines;
        size_t kept_length = kept_lines_length;
        size_t start = 0;
        if (kept_length == 0)
            exit(0);
        while (start < kept_length) {
            size_t end = start;
            size_t index = 0;
            while (end < kept_length && buffer[end] != '\n')
                end++;
            while (index < count) {
                const char *text = lines[index].text;
                size_t line_length = lines[index].length;
                if (current_member(text, line_length)) {
                    text = buffer + start;
                    line_length = end - start;
                }
                if (write_all(1, text, line_length) != 0
                    || write_all(1, "\n", 1) != 0) {
                    static const char reason[] =
                        "hand back a result could not write the lines\n";
                    write_all(2, reason, sizeof reason - 1);
                    exit(1);
                }
                index++;
            }
            if (end >= kept_length)
                break;
            start = end + 1;
        }
        exit(0);
    }
    size_t index = 0;
    while (index < count) {
        const char *text = lines[index].text;
        size_t length = lines[index].length;
        if (walk == 2 && kept_block != NULL
            && same_word(text, length, "the text")) {
            if (kept_block != NULL && kept_block_length > 0
                && write_all(1, kept_block, kept_block_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_hash != NULL
            && same_word(text, length, "the hash")) {
            if (kept_hash_length > 0
                && write_all(1, kept_hash, kept_hash_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_row != NULL
            && same_word(text, length, "the row")) {
            if (kept_row_length > 0
                && write_all(1, kept_row, kept_row_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_picture != NULL
            && same_word(text, length, "the picture")) {
            if (kept_picture_length > 0
                && write_all(1, kept_picture, kept_picture_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_page != NULL
            && same_word(text, length, "the page text")) {
            if (kept_page_length > 0
                && write_all(1, kept_page, kept_page_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_match != NULL
            && same_word(text, length, "the match")) {
            if (kept_match_length > 0
                && write_all(1, kept_match, kept_match_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_first != NULL
            && same_word(text, length, "the first part")) {
            if (kept_first_length > 0
                && write_all(1, kept_first, kept_first_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_second != NULL
            && same_word(text, length, "the second part")) {
            if (kept_second_length > 0
                && write_all(1, kept_second, kept_second_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        /* Piece 441. The third part is the third pair. A pair that
           did not take part writes nothing. A fourth pair stays the letters. */
        if (walk == 2 && kept_third != NULL
            && same_word(text, length, "the third part")) {
            if (kept_third_length > 0
                && write_all(1, kept_third, kept_third_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_value != NULL
            && same_word(text, length, "the value")) {
            if (kept_value_length > 0
                && write_all(1, kept_value, kept_value_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 2 && kept_passed_name != NULL
            && same_word(text, length, kept_passed_name)) {
            if (kept_passed != NULL && kept_passed_length > 0
                && write_all(1, kept_passed, kept_passed_length) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        /* Piece 265. The line the results is the kept member lines.
           An empty set adds no line. If that step has not run, the
           letters stay. */
        /* Piece 417. On the feature and rename tree, the failing
           lines are the command's standard output. An empty output
           adds no line. The letters are not written. */
        if (walk == 4
            && command_finished()
            && same_word(text, length, "the failing lines")) {
            if (write_kept_command_lines(1) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        /* Piece 418. A hand-back line that is exactly the command text
           is the command's standard output. No command leaves the letters. */
        if (command_finished()
            && same_word(text, length, "the command text")) {
            if (write_kept_command_lines(1) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (walk == 3 && same_word(text, length, "the results")) {
            if (results_ready) {
                if (kept_results_length > 0
                    && write_all(1, kept_results, kept_results_length) != 0) {
                    static const char reason[] =
                        "hand back a result could not write the lines\n";
                    write_all(2, reason, sizeof reason - 1);
                    exit(1);
                }
                index++;
                continue;
            }
        }
        if (kept_name != NULL && length == kept_name_length
            && (length == 0
                || memcmp(text, kept_name, length) == 0)) {
            if (kept_formatted == NULL || kept_formatted_length == 0) {
                index++;
                continue;
            }
            text = kept_formatted;
            length = kept_formatted_length;
        }
        if (write_all(1, text, length) != 0
            || write_all(1, "\n", 1) != 0) {
            static const char reason[] =
                "hand back a result could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
        index++;
    }
    exit(0);
}

void fail_with_a_short_message(
    const struct result_line *lines, size_t count, int stay
) {
    size_t index = 0;
    while (index < count) {
        const char *text = lines[index].text;
        size_t length = lines[index].length;
        if (search_failure_lines(text, length)) {
            if (write_kept_failure_lines() != 0) {
                static const char reason[] =
                    "fail with a short message could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        /* Piece 248. A line that is exactly the command text, after a
           command has finished, is the words that command printed. */
        if (command_finished()
            && same_word(text, length, "the command text")) {
            if (write_kept_command_text() != 0) {
                static const char reason[] =
                    "fail with a short message could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            index++;
            continue;
        }
        if (kept_name != NULL && length == kept_name_length
            && (length == 0
                || memcmp(text, kept_name, length) == 0)) {
            if (kept_formatted == NULL || kept_formatted_length == 0) {
                index++;
                continue;
            }
            text = kept_formatted;
            length = kept_formatted_length;
        }
        if (write_all(2, text, length) != 0
            || write_all(2, "\n", 1) != 0) {
            static const char reason[] =
                "fail with a short message could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
        index++;
    }
    /* Piece 269. Stay 1 writes the message and lets the other member run.
       An empty set is ready, so a later hand back adds no line. */
    if (stay) {
        if (!results_ready)
            results_ready = 1;
        return;
    }
    exit(1);
}

/* Command text, search matches, and the search name, kept for a later step. */
static char *kept_output;
static size_t kept_output_length;
static char kept_status[32];
/* D383. Replacing or clearing command status orphans a live status failure. */
static void note_status_replaced(void);
/* Piece 422. A switch value is not a finished command. */
static char kept_switch[32];
static int switch_kept;
static char *kept_switch_word;
static size_t kept_switch_word_length;
/* Every spelling of every switch. A later line says the value of that spelling.
   kept_switch above still holds the first pair, for a compare that reads it. */
struct arg_kept {
    char *name;
    size_t name_len;
    char *value;
    size_t value_len;
};
static struct arg_kept *arg_kept_list;
static size_t arg_kept_count;
static char kept_count[32];
static size_t kept_count_length;
static char *kept_name;
static size_t kept_name_length;
static char *kept_file;
static size_t kept_file_length;
static char *kept_path;
static size_t kept_path_length;

static int command_finished(void) {
    return kept_status[0] != '\0';
}

/* Same line split as the failing lines. An empty output adds no line.
   A line break at the end does not add an extra empty line. */
static int write_kept_command_lines(int fd) {
    const char *buffer = kept_output == NULL ? "" : kept_output;
    size_t total = kept_output == NULL ? 0 : kept_output_length;
    size_t start = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        if (write_all(fd, buffer + start, end - start) != 0
            || write_all(fd, "\n", 1) != 0)
            return -1;
        if (end >= total)
            break;
        start = end + 1;
    }
    return 0;
}

static int write_kept_command_text(void) {
    return write_kept_command_lines(2);
}

/* Piece 418. The bytes an append adds for the command text.
   An empty output adds nothing. */
static size_t kept_command_span(void) {
    const char *buffer = kept_output == NULL ? "" : kept_output;
    size_t total = kept_output == NULL ? 0 : kept_output_length;
    size_t start = 0;
    size_t added = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        added += (end - start) + 1;
        if (end >= total)
            break;
        start = end + 1;
    }
    return added;
}

static size_t copy_kept_command_lines(char *dest) {
    const char *buffer = kept_output == NULL ? "" : kept_output;
    size_t total = kept_output == NULL ? 0 : kept_output_length;
    size_t start = 0;
    size_t at = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        memcpy(dest + at, buffer + start, end - start);
        at += end - start;
        dest[at++] = '\n';
        if (end >= total)
            break;
        start = end + 1;
    }
    return at;
}

static int command_text_line(const char *text, size_t length) {
    return command_finished()
        && same_word(text, length, "the command text");
}

/* Piece 421. The whole command output. No count is written. */
static int last_command_lines(const char *text, size_t length) {
    return command_finished()
        && same_word(text, length, "the last lines of the command");
}

/* Piece 420. The lines the search just kept. No match adds nothing.
   The line split is the one search already stored. */
static int err_and_e_line(const char *text, size_t length) {
    return kept_search_mark
        && same_word(text, length, "the Err and E lines");
}

static size_t kept_search_span(void) {
    const char *buffer = kept_matches == NULL ? "" : kept_matches;
    size_t total = kept_matches == NULL ? 0 : kept_matches_length;
    size_t start = 0;
    size_t added = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        added += (end - start) + 1;
        if (end >= total)
            break;
        start = end + 1;
    }
    return added;
}

static size_t copy_kept_search_lines(char *dest) {
    const char *buffer = kept_matches == NULL ? "" : kept_matches;
    size_t total = kept_matches == NULL ? 0 : kept_matches_length;
    size_t start = 0;
    size_t at = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        memcpy(dest + at, buffer + start, end - start);
        at += end - start;
        dest[at++] = '\n';
        if (end >= total)
            break;
        start = end + 1;
    }
    return at;
}

static void free_argv(char **argv, size_t count) {
    size_t index = 0;
    if (argv == NULL)
        return;
    while (index < count) {
        free(argv[index]);
        index++;
    }
    free(argv);
}

static int keep_bytes(const char *text, size_t length) {
    char *next = realloc(kept_output, kept_output_length + length + 1);
    if (next == NULL)
        return -1;
    kept_output = next;
    memcpy(kept_output + kept_output_length, text, length);
    kept_output_length += length;
    kept_output[kept_output_length] = '\0';
    return 0;
}

/* Same line split as the command text. Each kept line is stored with
   the line break hand back already writes. A trailing line break does
   not add an empty line. */
static int append_kept_result_lines(void) {
    const char *buffer = kept_output == NULL ? "" : kept_output;
    size_t total = kept_output == NULL ? 0 : kept_output_length;
    size_t start = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        size_t piece;
        char *next;
        while (end < total && buffer[end] != '\n')
            end++;
        piece = end - start;
        next = realloc(kept_results, kept_results_length + piece + 1);
        if (next == NULL)
            return -1;
        kept_results = next;
        if (piece > 0)
            memcpy(kept_results + kept_results_length, buffer + start, piece);
        kept_results_length += piece;
        kept_results[kept_results_length] = '\n';
        kept_results_length += 1;
        if (end >= total)
            break;
        start = end + 1;
    }
    return 0;
}

/* D342. 1 when the failure line already names the problem.
   The command's own name is not added after it. */
static const char *command_stop_reason = "run a command could not start ";
static int command_reason_full;
static char *env_fail_reason;

static int env_name_end(const char *text, size_t len, size_t *name_len) {
    size_t at;
    for (at = 0; at < len; at++) {
        if (text[at] == '=') {
            *name_len = at;
            return 1;
        }
    }
    *name_len = len;
    return 0;
}

static void set_env_missing(const char *name, size_t name_len) {
    static const char prefix[] = "environment variable ";
    static const char suffix[] = " is not set";
    size_t pre = sizeof prefix - 1;
    size_t suf = sizeof suffix - 1;
    char *msg = malloc(pre + name_len + suf + 1);
    if (msg == NULL) {
        command_stop_reason = "environment variable is not set";
        command_reason_full = 1;
        return;
    }
    memcpy(msg, prefix, pre);
    if (name_len > 0)
        memcpy(msg + pre, name, name_len);
    memcpy(msg + pre + name_len, suffix, suf + 1);
    free(env_fail_reason);
    env_fail_reason = msg;
    command_stop_reason = env_fail_reason;
    command_reason_full = 1;
}

/* A bare name must already be set. NAME=value is applied later, for
   the child only. An empty name does not start the command. */
static int environment_blocked(const struct result_line *names, size_t count) {
    size_t index;
    if (names == NULL || count == 0)
        return 0;
    for (index = 0; index < count; index++) {
        const char *text = names[index].text == NULL ? "" : names[index].text;
        size_t len = names[index].length;
        size_t name_len = 0;
        int assign;
        char *name;
        if (memchr(text, '\0', len) != NULL) {
            command_stop_reason = "environment variable is not set";
            command_reason_full = 1;
            return 1;
        }
        assign = env_name_end(text, len, &name_len);
        if (name_len == 0) {
            command_stop_reason = "environment variable name is empty";
            command_reason_full = 1;
            return 1;
        }
        if (assign)
            continue;
        name = malloc(name_len + 1);
        if (name == NULL) {
            command_stop_reason = "environment variable is not set";
            command_reason_full = 1;
            return 1;
        }
        memcpy(name, text, name_len);
        name[name_len] = '\0';
        if (getenv(name) == NULL) {
            set_env_missing(name, name_len);
            free(name);
            return 1;
        }
        free(name);
    }
    return 0;
}

static int apply_environment(const struct result_line *names, size_t name_count) {
    size_t have = 0;
    size_t used = 0;
    size_t index = 0;
    char **copy;
    while (environ != NULL && environ[have] != NULL)
        have++;
    copy = calloc(have + name_count + 1, sizeof(char *));
    if (copy == NULL)
        return -1;
    while (index < have) {
        size_t length = strlen(environ[index]);
        copy[index] = malloc(length + 1);
        if (copy[index] == NULL)
            return -1;
        memcpy(copy[index], environ[index], length + 1);
        index++;
    }
    used = have;
    index = 0;
    while (index < name_count) {
        const char *text = names[index].text == NULL ? "" : names[index].text;
        size_t len = names[index].length;
        size_t name_len = 0;
        int assign = env_name_end(text, len, &name_len);
        char *entry;
        size_t slot = 0;
        /* A bare name is already in the copy when it is set. */
        if (!assign) {
            index++;
            continue;
        }
        entry = malloc(len + 1);
        if (entry == NULL)
            return -1;
        if (len > 0)
            memcpy(entry, text, len);
        entry[len] = '\0';
        while (slot < used) {
            if (strncmp(copy[slot], text, name_len) == 0
                && copy[slot][name_len] == '=') {
                free(copy[slot]);
                copy[slot] = entry;
                entry = NULL;
                break;
            }
            slot++;
        }
        if (entry != NULL) {
            copy[used] = entry;
            used++;
        }
        index++;
    }
    copy[used] = NULL;
    environ = copy;
    return 0;
}

int command_failure_includes_command(void) {
    return !command_reason_full;
}

/* A command that does not start leaves no earlier status or output.
   run_a_command clears before any early return. A start clears only
   on a path that does not start, so a start that does start leaves
   the earlier status in place. */
static void clear_kept_command(void) {
    free(kept_output);
    kept_output = NULL;
    kept_output_length = 0;
    kept_status[0] = '\0';
    note_status_replaced();
}

static int run_command_each(
    const struct result_line *lines, size_t count, int finish,
    const struct result_line *env_names, size_t env_count
);

static int run_command_eight(
    const struct result_line *lines, size_t count, int finish,
    const struct result_line *env_names, size_t env_count
);

int run_a_command(
    const struct result_line *lines, size_t count, int show, int finish,
    const struct result_line *env_names, size_t env_count
) {
    const char *command = "";
    size_t command_length = 0;
    const char *reason = "run a command could not start ";
    char **argv = NULL;
    int out_read = -1;
    int out_write = -1;
    int err_read = -1;
    int err_write = -1;
    pid_t pid = -1;
    int out_pipe[2];
    int err_pipe[2];
    int status = 0;
    pid_t waited = -1;
    int isolate_group = 0;
    int use_reaper = 0;
    pid_t pre_children[512];
    size_t pre_child_count = 0;
    int stat_pipe[2] = { -1, -1 };
    int stat_read = -1;
    int stat_write = -1;
    sigset_t term_mask, old_term_mask;
    sigemptyset(&term_mask);
    sigaddset(&term_mask, SIGTERM);
    sigaddset(&term_mask, SIGINT);
    sigaddset(&term_mask, SIGHUP);
    sigaddset(&term_mask, SIGQUIT);
    /* D342. A missing name fails before the command starts. The
       message does not include the command. The clear is first, so
       this return leaves no earlier status or output. */
    command_reason_full = 0;
    clear_kept_command();
    if (env_count > 0 && environment_blocked(env_names, env_count)) {
        if (finish)
            return hand_reason_text(command_stop_reason, NULL, 0, finish);
        return 1;
    }
    /* Piece 483. Show 5 walks each kept name. Show 1 writes output.
       Piece 484. Show 6 runs up to eight at once. */
    if (show == 5)
        return run_command_each(lines, count, finish, env_names, env_count);
    if (show == 6)
        return run_command_eight(lines, count, finish, env_names, env_count);
    if (count > 0) {
        command = lines[0].text;
        command_length = lines[0].length;
    }

    argv = calloc(count + 1, sizeof(char *));
    if (argv == NULL)
        goto failed;
    for (size_t index = 0; index < count; index++) {
        if (memchr(lines[index].text, '\0', lines[index].length) != NULL) {
            reason = "run a command could not start ";
            goto failed;
        }
        argv[index] = malloc(lines[index].length + 1);
        if (argv[index] == NULL)
            goto failed;
        memcpy(argv[index], lines[index].text, lines[index].length);
        argv[index][lines[index].length] = '\0';
    }

    if (pipe(out_pipe) != 0)
        goto failed;
    out_read = out_pipe[0];
    out_write = out_pipe[1];
    if (pipe(err_pipe) != 0)
        goto failed;
    err_read = err_pipe[0];
    err_write = err_pipe[1];
    if (fcntl(err_read, F_SETFD, FD_CLOEXEC) != 0
        || fcntl(err_write, F_SETFD, FD_CLOEXEC) != 0)
        goto failed;

    /* R26-1/R26-2/R27-1/R27-2/R28-1/R28-2/R28-3/R28-5: When we have a
       controlling terminal, keep non-member commands in our process group so
       Ctrl-Z, Ctrl-C, Ctrl-\, /dev/tty reads, and 'prog &' -> 'fg' all follow
       POSIX semantics. Run the command under a tiny per-command subreaper shim
       R instead of setting PR_SET_CHILD_SUBREAPER on Perform itself:
       - Background grandchildren that outlive a normally exiting command are
         reparented to init when R exits (R28-1: zero zombies under Perform;
         R28-2: later SIGTERM/Ctrl-C never kills an earlier command's leftover).
       - If the command dies by any signal (even one Perform did not receive,
         e.g. kill -SEGV), R kills all descendants before exiting (R28-3 and
         R26-1 Case B).
       Inside a parallel member worker (in_member_child), keep isolate_group = 0
       and use_reaper = 0 so os.getppid() in the command stays the worker (required
       by member signal reporting) and the parent's kill(-worker_pid, ...) still
       covers the command; instead make the worker itself a child subreaper and
       kill newly adopted descendants if the command dies by signal (R29-2).
       Without a controlling terminal outside workers, isolate into a dedicated
       process group. */
    isolate_group = !in_member_child && !cmd_has_controlling_tty();
    use_reaper = !in_member_child && !isolate_group;
    if (use_reaper) {
        if (pipe2(stat_pipe, O_CLOEXEC) != 0)
            goto failed;
        stat_read = stat_pipe[0];
        stat_write = stat_pipe[1];
    }
    if (in_member_child) {
        (void)prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0);
        reap_adopted_children_sig_safe(0);
        pre_child_count = snapshot_direct_children_sig_safe(
            pre_children, sizeof pre_children / sizeof pre_children[0]
        );
    }
    (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
    pid = fork();
    if (pid < 0) {
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        goto failed;
    }
    if (pid == 0) {
        if (use_reaper) {
            pid_t cmd_pid;
            int cstatus = 0;
            pid_t cw;
            close(out_read);
            close(err_read);
            close(stat_read);
            (void)prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0);
            signal(SIGCHLD, SIG_DFL);
            cmd_pid = fork();
            if (cmd_pid < 0) {
                int err = errno != 0 ? errno : EAGAIN;
                if (write(err_write, &err, sizeof err) < 0) {
                }
                close(out_write);
                close(err_write);
                close(stat_write);
                _exit(127);
            }
            if (cmd_pid == 0) {
                close(stat_write);
                (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
                if (dup2(out_write, 1) < 0)
                    _exit(127);
                if (out_write != 1) close(out_write);
                if (env_count > 0 && (
                    env_names == NULL || apply_environment(env_names, env_count) != 0
                )) {
                    int err = errno != 0 ? errno : EINVAL;
                    if (write(err_write, &err, sizeof err) < 0)
                        _exit(127);
                    _exit(127);
                }
                signal(SIGPIPE, SIG_DFL);
                execvp(argv[0], argv);
                {
                    int err = errno;
                    if (write(err_write, &err, sizeof err) < 0)
                        _exit(127);
                }
                _exit(127);
            }
            close(out_write);
            close(err_write);
            signal(SIGPIPE, SIG_IGN);
            signal(SIGTERM, SIG_IGN);
            signal(SIGINT, SIG_IGN);
            signal(SIGHUP, SIG_IGN);
            signal(SIGQUIT, SIG_IGN);
            (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
            /* R29-4: reap every exited adopted grandchild immediately instead of
               letting zombies pile up under shim R until cmd_pid finishes. */
            cw = -1;
            for (;;) {
                int ws = 0;
                pid_t wp = waitpid(-1, &ws, 0);
                if (wp < 0) {
                    if (errno == EINTR)
                        continue;
                    break;
                }
                if (wp == cmd_pid) {
                    cstatus = ws;
                    cw = cmd_pid;
                    break;
                }
            }
            if (cw == cmd_pid && !WIFEXITED(cstatus))
                kill_reaper_children_sig_safe();
            if (cw == cmd_pid) {
                ssize_t wr;
                do {
                    wr = write(stat_write, &cstatus, sizeof cstatus);
                } while (wr < 0 && errno == EINTR);
            }
            close(stat_write);
            _exit(0);
        }
        if (isolate_group)
            (void)setpgid(0, 0);
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        if (dup2(out_pipe[1], 1) < 0)
            _exit(127);
        if (out_pipe[0] != 1) close(out_pipe[0]);
        if (out_pipe[1] != 1) close(out_pipe[1]);
        if (err_pipe[0] != 1) close(err_pipe[0]);
        if (env_count > 0 && (
            env_names == NULL || apply_environment(env_names, env_count) != 0
        )) {
            int err = errno != 0 ? errno : EINVAL;
            if (write(err_write, &err, sizeof err) < 0)
                _exit(127);
            _exit(127);
        }
        signal(SIGPIPE, SIG_DFL);
        execvp(argv[0], argv);
        int err = errno;
        if (write(err_write, &err, sizeof err) < 0)
            _exit(127);
        _exit(127);
    }
    if (isolate_group) {
        (void)setpgid(pid, pid);
        active_fetch_pgid = (sig_atomic_t)pid;
    } else {
        active_cmd_pid = (sig_atomic_t)pid;
    }
    (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);

    close(out_write);
    out_write = -1;
    close(err_write);
    err_write = -1;
    if (stat_write >= 0) {
        close(stat_write);
        stat_write = -1;
    }

    int out_open = 1;
    int err_open = 1;
    int failed_start = 0;
    while (out_open || err_open) {
        struct pollfd fds[2];
        nfds_t nfds = 0;
        int out_at = -1;
        int err_at = -1;
        if (pid > 0) {
            (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
            do {
                waited = waitpid(pid, &status, WNOHANG);
            } while (waited < 0 && errno == EINTR);
            if (waited < 0) {
                (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
                goto failed;
            }
            if (waited == pid) {
                if (use_reaper && stat_read >= 0) {
                    int child_status = 0;
                    ssize_t got_st;
                    do {
                        got_st = read(stat_read, &child_status, sizeof child_status);
                    } while (got_st < 0 && errno == EINTR);
                    if (got_st == (ssize_t)sizeof child_status)
                        status = child_status;
                    close(stat_read);
                    stat_read = -1;
                }
                if (isolate_group && !WIFEXITED(status)) {
                    (void)kill(-pid, SIGKILL);
                    for (;;) {
                        pid_t w2 = waitpid(-pid, NULL, 0);
                        if (w2 > 0 || (w2 < 0 && errno == EINTR))
                            continue;
                        break;
                    }
                } else if (in_member_child && !WIFEXITED(status)) {
                    kill_new_reaper_children_sig_safe(pre_children, pre_child_count);
                }
                if (active_fetch_pgid == (sig_atomic_t)pid)
                    active_fetch_pgid = 0;
                if (active_cmd_pid == (sig_atomic_t)pid)
                    active_cmd_pid = 0;
                (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
                pid = -1;
            } else {
                (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
            }
        }
        if (in_member_child)
            reap_adopted_children_sig_safe(pid);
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
        int ready = poll(fds, nfds, pid > 0 ? 20 : 0);
        if (ready < 0) {
            if (errno == EINTR)
                continue;
            goto failed;
        }
        if (ready == 0 && pid < 0)
            break;
        if (out_at >= 0 && (fds[out_at].revents & (POLLIN | POLLHUP | POLLERR)) != 0) {
            char buf[4096];
            ssize_t got = read(out_read, buf, sizeof buf);
            if (got < 0) {
                if (errno == EINTR)
                    continue;
                goto failed;
            } else if (got == 0) {
                out_open = 0;
                close(out_read);
                out_read = -1;
            } else if (
                (show && show != 4 && write_all(1, buf, (size_t)got) != 0)
                || keep_bytes(buf, (size_t)got) != 0
            ) {
                goto failed;
            }
        }
        if (err_at >= 0 && (fds[err_at].revents & (POLLIN | POLLHUP | POLLERR)) != 0) {
            int err = 0;
            ssize_t got = read(err_read, &err, sizeof err);
            if (got < 0) {
                if (errno == EINTR)
                    continue;
                goto failed;
            } else if (got == 0) {
                err_open = 0;
                close(err_read);
                err_read = -1;
            } else if (got == (ssize_t)sizeof err) {
                failed_start = 1;
            }
        }
    }

    if (pid > 0) {
        do {
            waited = waitpid(pid, &status, 0);
        } while (waited < 0 && errno == EINTR);
        if (waited < 0)
            goto failed;
        if (use_reaper && stat_read >= 0) {
            int child_status = 0;
            ssize_t got_st;
            do {
                got_st = read(stat_read, &child_status, sizeof child_status);
            } while (got_st < 0 && errno == EINTR);
            if (got_st == (ssize_t)sizeof child_status)
                status = child_status;
            close(stat_read);
            stat_read = -1;
        }
        if (isolate_group && !WIFEXITED(status)) {
            (void)kill(-pid, SIGKILL);
            for (;;) {
                pid_t w2 = waitpid(-pid, NULL, 0);
                if (w2 > 0 || (w2 < 0 && errno == EINTR))
                    continue;
                break;
            }
        } else if (in_member_child && !WIFEXITED(status)) {
            kill_new_reaper_children_sig_safe(pre_children, pre_child_count);
        }
        (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
        if (active_fetch_pgid == (sig_atomic_t)pid)
            active_fetch_pgid = 0;
        if (active_cmd_pid == (sig_atomic_t)pid)
            active_cmd_pid = 0;
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        pid = -1;
    }
    if (in_member_child)
        reap_adopted_children_sig_safe(0);
    if (out_read >= 0)
        close(out_read);
    if (err_read >= 0)
        close(err_read);
    if (stat_read >= 0)
        close(stat_read);
    out_read = err_read = stat_read = -1;
    if (failed_start)
        goto failed;
    if (!WIFEXITED(status)) {
        reason = "run a command was stopped by a signal ";
        goto failed;
    }

    snprintf(kept_status, sizeof kept_status, "%d", WEXITSTATUS(status));
    note_status_replaced();
    /* Piece 265. Show 4 keeps this member's lines for the results.
       Show 0 and show 1 do not. The first member starts a fresh set. */
    if (show == 4) {
        if (!results_ready) {
            free(kept_results);
            kept_results = NULL;
            kept_results_length = 0;
        }
        results_ready = 1;
        if (append_kept_result_lines() != 0) {
            reason = "run a command could not start ";
            goto failed;
        }
    }
    free_argv(argv, count);
    return 0;

failed:
    if (out_read >= 0)
        close(out_read);
    if (out_write >= 0)
        close(out_write);
    if (err_read >= 0)
        close(err_read);
    if (err_write >= 0)
        close(err_write);
    if (stat_read >= 0)
        close(stat_read);
    if (stat_write >= 0)
        close(stat_write);
    if (pid > 0) {
        if (use_reaper) {
            (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
            if (active_cmd_pid == (sig_atomic_t)pid)
                active_cmd_pid = 0;
            kill_cmd_tree_sig_safe(pid);
            (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
            pid = -1;
        } else {
            int leftover = 0;
            int i;
            pid_t waited_fail = 0;
            (void)kill(pid, SIGTERM);
            for (i = 0; i < 20; i++) {
                waited_fail = waitpid(pid, &leftover, WNOHANG);
                if (waited_fail == pid || (waited_fail < 0 && errno != EINTR))
                    break;
                {
                    struct timespec ts = { 0, 10000000L };
                    nanosleep(&ts, NULL);
                }
            }
            if (waited_fail == 0 || (waited_fail < 0 && errno == EINTR)) {
                if (isolate_group) {
                    (void)kill(-pid, SIGKILL);
                    do {
                        waited_fail = waitpid(pid, &leftover, 0);
                    } while (waited_fail < 0 && errno == EINTR);
                } else {
                    (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
                    if (active_cmd_pid == (sig_atomic_t)pid)
                        active_cmd_pid = 0;
                    kill_cmd_tree_sig_safe(pid);
                    if (in_member_child)
                        kill_new_reaper_children_sig_safe(pre_children, pre_child_count);
                    (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
                }
            }
            if (isolate_group) {
                (void)kill(-pid, SIGKILL);
                for (;;) {
                    pid_t w2 = waitpid(-pid, NULL, 0);
                    if (w2 > 0 || (w2 < 0 && errno == EINTR))
                        continue;
                    break;
                }
            }
            (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
            if (active_fetch_pgid == (sig_atomic_t)pid)
                active_fetch_pgid = 0;
            if (active_cmd_pid == (sig_atomic_t)pid)
                active_cmd_pid = 0;
            (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        }
    }
    free_argv(argv, count);
    command_stop_reason = reason;
    command_reason_full = 0;
    if (finish)
        return hand_reason_text(reason, command,
                                strnlen(command, command_length),
                                finish);
    return 1;
}

const char *command_failure_reason(void) {
    return command_stop_reason;
}

int command_status_zero(void) {
    return kept_status[0] == '0' && kept_status[1] == '\0';
}

void report_command_gave_up(const struct result_line *lines, size_t count) {
    const char *command = "";
    size_t length = 0;
    if (count > 0 && lines != NULL) {
        command = lines[0].text;
        length = lines[0].length;
    }
    write_all(2, command_stop_reason, strlen(command_stop_reason));
    if (!command_reason_full)
        write_all(2, command, length);
    write_all(2, "\n", 1);
}

/* D311. The command finished with a status other than 0. */
void report_command_status(const struct result_line *lines, size_t count) {
    const char *command = "";
    size_t length = 0;
    char prefix[80];
    int wrote;
    if (count > 0 && lines != NULL) {
        command = lines[0].text;
        length = lines[0].length;
    }
    wrote = snprintf(
        prefix, sizeof prefix,
        "run a command finished with status %s ",
        kept_status
    );
    if (wrote < 0)
        wrote = 0;
    if ((size_t)wrote >= sizeof prefix)
        wrote = (int)sizeof prefix - 1;
    write_all(2, prefix, (size_t)wrote);
    write_all(2, command, length);
    write_all(2, "\n", 1);
}

/* Piece 483. One command for each name the find kept. */
static int run_command_each(
    const struct result_line *lines, size_t count, int finish,
    const struct result_line *env_names, size_t env_count
) {
    const char *buffer = kept_lines == NULL ? "" : kept_lines;
    size_t kept_length = kept_lines_length;
    size_t start = 0;
    struct result_line *copy = NULL;
    if (count < 1 || kept_length == 0)
        return 0;
    copy = malloc(count * sizeof *copy);
    if (copy == NULL) {
        if (finish) {
            static const char reason[] = "run a command could not start ";
            write_all(2, reason, sizeof reason - 1);
            write_all(2, lines[0].text, lines[0].length);
            write_all(2, "\n", 1);
            exit(1);
        }
        return 1;
    }
    while (start < kept_length) {
        size_t end = start;
        size_t index = 0;
        int code;
        while (end < kept_length && buffer[end] != '\n')
            end++;
        while (index < count) {
            if (current_member(lines[index].text, lines[index].length)) {
                copy[index].text = buffer + start;
                copy[index].length = end - start;
            } else {
                copy[index] = lines[index];
            }
            index++;
        }
        code = run_a_command(copy, count, 1, finish, env_names, env_count);
        if (code != 0) {
            free(copy);
            return code;
        }
        if (end >= kept_length)
            break;
        start = end + 1;
    }
    free(copy);
    return 0;
}

/* Piece 484. Up to eight commands at once for each name the find kept.
   One member's failure does not stop the others and does not reject. */
struct eight_slot {
    pid_t pid;
    int out_read;
    int err_read;
    char *out;
    size_t out_len;
    size_t out_cap;
    int out_open;
    int err_open;
    int reaped;
    int failed_start;
    int drop;
    int used;
};

static void eight_clear(struct eight_slot *slot) {
    if (slot->out_read >= 0)
        close(slot->out_read);
    if (slot->err_read >= 0)
        close(slot->err_read);
    free(slot->out);
    slot->out = NULL;
    slot->out_read = -1;
    slot->err_read = -1;
    slot->out_len = 0;
    slot->out_cap = 0;
    slot->pid = -1;
    slot->out_open = 0;
    slot->err_open = 0;
    slot->reaped = 0;
    slot->failed_start = 0;
    slot->drop = 0;
    slot->used = 0;
}

static int eight_append(struct eight_slot *slot, const char *buf, size_t got) {
    size_t cap;
    char *next;
    if (slot->drop)
        return 0;
    if (got > SIZE_MAX - slot->out_len)
        return -1;
    if (slot->out_len + got > slot->out_cap) {
        cap = slot->out_cap == 0 ? 64 : slot->out_cap;
        while (cap < slot->out_len + got) {
            if (cap > SIZE_MAX / 2)
                return -1;
            cap *= 2;
        }
        next = realloc(slot->out, cap);
        if (next == NULL)
            return -1;
        slot->out = next;
        slot->out_cap = cap;
    }
    memcpy(slot->out + slot->out_len, buf, got);
    slot->out_len += got;
    return 0;
}

static int eight_launch(
    struct eight_slot *slots, const char *member, size_t member_length,
    const struct result_line *lines, size_t count
) {
    int slot_index = -1;
    char **argv = NULL;
    int out_pipe[2];
    int err_pipe[2];
    pid_t pid;
    size_t index;
    for (index = 0; index < 8; index++) {
        if (!slots[index].used) {
            slot_index = (int)index;
            break;
        }
    }
    if (slot_index < 0)
        return -1;
    argv = calloc(count + 1, sizeof(char *));
    if (argv == NULL)
        return 0;
    for (index = 0; index < count; index++) {
        size_t length = lines[index].length;
        const char *text = lines[index].text;
        if (current_member(text, length)) {
            length = member_length;
            text = member;
        }
        if (memchr(text, '\0', length) != NULL) {
            free_argv(argv, count);
            return 0;
        }
        argv[index] = malloc(length + 1);
        if (argv[index] == NULL) {
            free_argv(argv, count);
            return 0;
        }
        if (length > 0)
            memcpy(argv[index], text, length);
        argv[index][length] = '\0';
    }
    out_pipe[0] = out_pipe[1] = -1;
    err_pipe[0] = err_pipe[1] = -1;
    if (pipe(out_pipe) != 0) {
        free_argv(argv, count);
        return 0;
    }
    if (pipe(err_pipe) != 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        free_argv(argv, count);
        return 0;
    }
    if (fcntl(err_pipe[0], F_SETFD, FD_CLOEXEC) != 0
        || fcntl(err_pipe[1], F_SETFD, FD_CLOEXEC) != 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        free_argv(argv, count);
        return 0;
    }
    pid = fork();
    if (pid < 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        close(err_pipe[1]);
        free_argv(argv, count);
        return 0;
    }
    if (pid == 0) {
        int err;
        if (dup2(out_pipe[1], 1) < 0)
            _exit(127);
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(err_pipe[0]);
        signal(SIGPIPE, SIG_DFL);
        execvp(argv[0], argv);
        err = errno;
        if (write(err_pipe[1], &err, sizeof err) < 0)
            _exit(127);
        _exit(127);
    }
    close(out_pipe[1]);
    close(err_pipe[1]);
    free_argv(argv, count);
    slots[slot_index].used = 1;
    slots[slot_index].pid = pid;
    slots[slot_index].out_read = out_pipe[0];
    slots[slot_index].err_read = err_pipe[0];
    slots[slot_index].out = NULL;
    slots[slot_index].out_len = 0;
    slots[slot_index].out_cap = 0;
    slots[slot_index].out_open = 1;
    slots[slot_index].err_open = 1;
    slots[slot_index].reaped = 0;
    slots[slot_index].failed_start = 0;
    slots[slot_index].drop = 0;
    return 1;
}

static void eight_read_slot(struct eight_slot *slot, int kind) {
    if (kind == 0) {
        char buf[4096];
        ssize_t got = read(slot->out_read, buf, sizeof buf);
        if (got < 0) {
            if (errno == EINTR)
                return;
            close(slot->out_read);
            slot->out_read = -1;
            slot->out_open = 0;
            slot->drop = 1;
            return;
        }
        if (got == 0) {
            close(slot->out_read);
            slot->out_read = -1;
            slot->out_open = 0;
            return;
        }
        if (eight_append(slot, buf, (size_t)got) != 0)
            slot->drop = 1;
        return;
    }
    {
        int err = 0;
        ssize_t got = read(slot->err_read, &err, sizeof err);
        if (got < 0) {
            if (errno == EINTR)
                return;
            close(slot->err_read);
            slot->err_read = -1;
            slot->err_open = 0;
            return;
        }
        if (got == 0) {
            close(slot->err_read);
            slot->err_read = -1;
            slot->err_open = 0;
            return;
        }
        slot->failed_start = 1;
        close(slot->err_read);
        slot->err_read = -1;
        slot->err_open = 0;
    }
}

static void eight_pump(struct eight_slot *slots, int *running) {
    struct pollfd fds[16];
    int map_slot[16];
    int map_kind[16];
    int nfds = 0;
    int index;
    int polled = 0;
    int block;
    int live = 0;
    for (index = 0; index < 8; index++) {
        if (!slots[index].used)
            continue;
        if (slots[index].out_open) {
            fds[nfds].fd = slots[index].out_read;
            fds[nfds].events = POLLIN;
            map_slot[nfds] = index;
            map_kind[nfds] = 0;
            nfds++;
        }
        if (slots[index].err_open) {
            fds[nfds].fd = slots[index].err_read;
            fds[nfds].events = POLLIN;
            map_slot[nfds] = index;
            map_kind[nfds] = 1;
            nfds++;
        }
    }
    if (nfds > 0) {
        for (index = 0; index < 8; index++)
            if (slots[index].used && !slots[index].reaped)
                live = 1;
        polled = poll(fds, (nfds_t)nfds, live ? 20 : 0);
        if (polled < 0 && errno != EINTR) {
            int any_live = 0;
            int tries;
            for (index = 0; index < 8; index++) {
                if (slots[index].used && !slots[index].reaped && slots[index].pid > 0) {
                    (void)kill(slots[index].pid, SIGTERM);
                    any_live = 1;
                }
            }
            for (tries = 0; any_live && tries < 20; tries++) {
                any_live = 0;
                for (index = 0; index < 8; index++) {
                    int status = 0;
                    pid_t w;
                    if (!slots[index].used || slots[index].reaped || slots[index].pid <= 0)
                        continue;
                    w = waitpid(slots[index].pid, &status, WNOHANG);
                    if (w == slots[index].pid || (w < 0 && errno != EINTR))
                        slots[index].reaped = 1;
                    else
                        any_live = 1;
                }
                if (any_live) {
                    struct timespec ts = { 0, 10000000L };
                    nanosleep(&ts, NULL);
                }
            }
            for (index = 0; index < 8; index++) {
                int status = 0;
                if (!slots[index].used)
                    continue;
                if (!slots[index].reaped && slots[index].pid > 0) {
                    (void)kill(slots[index].pid, SIGKILL);
                    while (waitpid(slots[index].pid, &status, 0) < 0
                        && errno == EINTR) {
                    }
                }
                eight_clear(&slots[index]);
            }
            *running = 0;
            return;
        }
        if (polled > 0) {
            for (index = 0; index < nfds; index++) {
                if ((fds[index].revents & (POLLIN | POLLHUP | POLLERR)) == 0)
                    continue;
                eight_read_slot(&slots[map_slot[index]], map_kind[index]);
            }
        }
    }
    block = nfds == 0;
    for (index = 0; index < 8; index++) {
        int status = 0;
        pid_t waited;
        if (!slots[index].used || slots[index].reaped)
            continue;
        waited = waitpid(
            slots[index].pid, &status, block ? 0 : WNOHANG
        );
        if (waited == slots[index].pid)
            slots[index].reaped = 1;
        else if (waited < 0 && errno != EINTR)
            slots[index].reaped = 1;
        if (slots[index].reaped)
            block = 0;
    }
    if (polled == 0 && !live) {
        for (index = 0; index < 8; index++) {
            if (!slots[index].used || !slots[index].reaped)
                continue;
            if (slots[index].out_open) {
                close(slots[index].out_read);
                slots[index].out_read = -1;
                slots[index].out_open = 0;
            }
            if (slots[index].err_open) {
                close(slots[index].err_read);
                slots[index].err_read = -1;
                slots[index].err_open = 0;
            }
        }
    }
    for (index = 0; index < 8; index++) {
        if (!slots[index].used || !slots[index].reaped)
            continue;
        if (slots[index].out_open || slots[index].err_open)
            continue;
        if (!slots[index].failed_start && !slots[index].drop
            && slots[index].out_len > 0) {
            write_all(1, slots[index].out, slots[index].out_len);
        }
        eight_clear(&slots[index]);
        *running -= 1;
    }
}

static int run_command_eight(
    const struct result_line *lines, size_t count, int finish,
    const struct result_line *env_names, size_t env_count
) {
    const char *buffer = kept_lines == NULL ? "" : kept_lines;
    size_t kept_length = kept_lines_length;
    size_t cursor = 0;
    int running = 0;
    struct eight_slot slots[8];
    int index;
    (void)finish;
    (void)env_names;
    (void)env_count;
    if (count < 1 || kept_length == 0)
        return 0;
    for (index = 0; index < (int)count; index++) {
        if (current_member(lines[index].text, lines[index].length)) {
            if (memchr(buffer, '\0', kept_length) == NULL)
                continue;
        } else if (memchr(lines[index].text, '\0', lines[index].length) == NULL) {
            continue;
        }
        command_stop_reason = "run a command could not start ";
        command_reason_full = 0;
        return finish ? hand_reason_text(command_stop_reason, lines[0].text,
            strnlen(lines[0].text, lines[0].length), finish) : 1;
    }
    for (index = 0; index < 8; index++) {
        slots[index].pid = -1;
        slots[index].out_read = -1;
        slots[index].err_read = -1;
        slots[index].out = NULL;
        slots[index].out_len = 0;
        slots[index].out_cap = 0;
        slots[index].out_open = 0;
        slots[index].err_open = 0;
        slots[index].reaped = 0;
        slots[index].failed_start = 0;
        slots[index].drop = 0;
        slots[index].used = 0;
    }
    while (cursor < kept_length || running > 0) {
        while (cursor < kept_length && running < 8) {
            size_t end = cursor;
            int launched;
            while (end < kept_length && buffer[end] != '\n')
                end++;
            launched = eight_launch(
                slots, buffer + cursor, end - cursor, lines, count
            );
            if (launched < 0)
                break;
            if (end >= kept_length)
                cursor = kept_length;
            else
                cursor = end + 1;
            if (launched > 0)
                running++;
        }
        if (running == 0)
            break;
        eight_pump(slots, &running);
    }
    return 0;
}


/* §L1: reliable introspection output + '--' argument boundary scanning.
   Returns 0..2 when introspection was written (0=ok, 1=write error -> exit 1),
   or -1 when no introspection switch was seen before first '--' (first '--' stripped). */
int perform_write_intro(const char *data, long long len) {
    void (*prev)(int);
    int rc;
    if (len < 0)
        return 1;
    if (len == 0)
        return 0;
    prev = signal(SIGPIPE, SIG_IGN);
    rc = write_all(1, data, (size_t)len) == 0 ? 0 : 1;
    signal(SIGPIPE, prev);
    return rc;
}

int perform_strip_delim(int argc, char **argv) {
    int i;
    for (i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--") == 0) {
            int j;
            for (j = i; j + 1 < argc; j++)
                argv[j] = argv[j + 1];
            return argc - 1;
        }
    }
    return argc;
}
