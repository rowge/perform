static void reject_place(const char *prefix, const char *path, size_t length) {
    if (length == 0)
        path = NULL;
    leave_reason_text(prefix, path, length);
}

static int name_is_dot(const char *name) {
    return name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0'));
}

/* Entry operations address a final link even when followed by slashes. */
static void final_link_entry(char *path) {
    size_t length = strlen(path);
    struct stat info;
    while (length > 1 && path[length - 1] == '/')
        length--;
    if (path[length] == '\0')
        return;
    path[length] = '\0';
    if (lstat(path, &info) != 0 || !S_ISLNK(info.st_mode))
        path[length] = '/';
}

static int same_entry(const struct stat *a, const struct stat *b) {
    return a->st_dev == b->st_dev && a->st_ino == b->st_ino;
}

/* Keep the containing directory open across inspection and publication. */
static int path_parent(const char *path, char **name) {
    char *folder = strdup(path), *slash;
    struct stat entry, expected, opened;
    int fd;
    if (folder == NULL) return -1;
    size_t length = strlen(folder);
    int trailing_slash = 0;
    while (length > 1 && folder[length - 1] == '/') { trailing_slash = 1; folder[--length] = '\0'; }
    slash = strrchr(folder, '/');
    *name = strdup(slash == NULL ? folder : slash + 1);
    if (*name == NULL || !**name || name_is_dot(*name)) {
        free(*name); *name = NULL; free(folder); errno = EINVAL; return -1;
    }
    if (trailing_slash) {
        /* Keep a trailing slash so the entry must be a directory, as before. */
        size_t name_length = strlen(*name);
        char *with_slash = realloc(*name, name_length + 2);
        if (with_slash == NULL) {
            free(*name); *name = NULL; free(folder); errno = ENOMEM; return -1;
        }
        with_slash[name_length] = '/';
        with_slash[name_length + 1] = '\0';
        *name = with_slash;
    }
    if (slash == NULL) strcpy(folder, ".");
    else if (slash == folder) slash[1] = '\0';
    else *slash = '\0';
    if (lstat(folder, &entry) != 0 || stat(folder, &expected) != 0) {
        free(folder); free(*name); *name = NULL; return -1;
    }
    fd = open(folder, O_RDONLY | O_DIRECTORY | O_CLOEXEC
              | (S_ISLNK(entry.st_mode) ? 0 : O_NOFOLLOW));
    free(folder);
    if (fd >= 0 && (fstat(fd, &opened) != 0 || !same_entry(&opened, &expected))) {
        close(fd); fd = -1; errno = ESTALE;
    }
    if (fd < 0) { free(*name); *name = NULL; }
    return fd;
}

static int entry_unchanged(int parent, const char *name, const struct stat *expected,
                           int existed) {
    struct stat now;
    if (fstatat(parent, name, &now, AT_SYMLINK_NOFOLLOW) == 0)
        return existed && same_entry(&now, expected);
    return !existed && errno == ENOENT;
}

static void remove_empty_dir_if_same(int parent, const char *name, const struct stat *expected) {
    if (entry_unchanged(parent, name, expected, 1))
        unlinkat(parent, name, AT_REMOVEDIR);
}

static int remove_tree_at(int parent, const char *name, const struct stat *expected,
                          int copied, int *removed_any) {
    struct stat info;
    DIR *dir;
    int fd;
    if (fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) != 0
        || !same_entry(&info, expected)) {
        errno = ESTALE;
        return -1;
    }
    if (!S_ISDIR(info.st_mode)) {
        if (fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) != 0
            || !same_entry(&info, expected)) { errno = ESTALE; return -1; }
        int result = unlinkat(parent, name, 0);
        if (result == 0 && removed_any != NULL) *removed_any = 1;
        return result;
    }
    fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (fstat(fd, &info) != 0 || !same_entry(&info, expected)) {
        close(fd);
        errno = ESTALE;
        return -1;
    }
    if (copied && fchmod(fd, info.st_mode | S_IWUSR | S_IXUSR) != 0) {
        close(fd);
        return -1;
    }
    dir = fdopendir(fd);
    if (dir == NULL) {
        close(fd);
        return -1;
    }
    for (;;) {
        struct dirent *entry;
        struct stat child;
        int failed;
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL) {
            if (errno != 0) {
                int saved_errno = errno;
                closedir(dir);
                errno = saved_errno;
                return -1;
            }
            break;
        }
        if (name_is_dot(entry->d_name))
            continue;
        if (!entry_unchanged(parent, name, expected, 1)) {
            closedir(dir); errno = ESTALE; return -1;
        }
        if (fstatat(dirfd(dir), entry->d_name, &child, AT_SYMLINK_NOFOLLOW) != 0) {
            int saved_errno = errno;
            closedir(dir);
            errno = saved_errno;
            return -1;
        }
        failed = remove_tree_at(dirfd(dir), entry->d_name, &child, copied, removed_any);
        if (failed != 0) {
            int saved_errno = errno;
            closedir(dir);
            errno = saved_errno;
            return -1;
        }
    }
    closedir(dir);
    if (fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) != 0
        || !same_entry(&info, expected)) {
        errno = ESTALE;
        return -1;
    }
    if (fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) != 0
        || !same_entry(&info, expected)) { errno = ESTALE; return -1; }
    int result = unlinkat(parent, name, AT_REMOVEDIR);
    if (result == 0 && removed_any != NULL) *removed_any = 1;
    return result;
}

static int remove_tree(const char *path) {
    struct stat info;
    if (lstat(path, &info) != 0)
        return -1;
    return remove_tree_at(AT_FDCWD, path, &info, 0, NULL);
}

static int copy_link(int parent, const char *name, int dest, const char *to, const struct stat *info) {
    size_t cap = 64;
    char *buf = NULL;
    struct stat opened;
    int fd = openat(parent, name, O_PATH | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0)
        return -1;
    if (fstat(fd, &opened) != 0 || !S_ISLNK(opened.st_mode)
        || !same_entry(&opened, info)) {
        close(fd);
        errno = ESTALE;
        return -1;
    }
    for (;;) {
        char *next = realloc(buf, cap);
        ssize_t got;
        if (next == NULL) {
            free(buf);
            close(fd);
            return -1;
        }
        buf = next;
        got = readlinkat(fd, "", buf, cap);
        if (got < 0) {
            free(buf);
            close(fd);
            return -1;
        }
        if ((size_t)got < cap) {
            buf[got] = '\0';
            if (symlinkat(buf, dest, to) != 0) {
                free(buf);
                close(fd);
                return -1;
            }
            free(buf);
            close(fd);
            return 0;
        }
        if (cap > ((size_t)-1) / 2) {
            free(buf);
            close(fd);
            return -1;
        }
        cap *= 2;
    }
}

static int copy_regular(int parent, const char *name, int dest, const char *to, const struct stat *info) {
    int in = -1, out = -1, ok = -1, staged = 0;
    struct stat opened, created;
    char buffer[8192], temp[80];
    struct timespec times[2];
    sigset_t old_mask;
    in = openat(parent, name, O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC);
    if (in < 0) goto done;
    if (fstat(in, &opened) != 0 || !S_ISREG(opened.st_mode)
        || !same_entry(&opened, info)) { errno = ESTALE; goto done; }
    /* Keep creation and registration indivisible to termination signals. */
    block_term_sigs(&old_mask);
    for (int attempt = 0; attempt < 100; attempt++) {
        snprintf(temp, sizeof temp, ".perform-copy-%ld-%d", (long)getpid(), attempt);
        out = openat(dest, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (out >= 0 || errno != EEXIST) break;
    }
    if (out >= 0) {
        staged = 1;
        register_active_temp_file(ACTIVE_TEMP_COPY, dest, temp);
    }
    restore_term_sigs(&old_mask);
    if (out < 0) goto done;
    if (fstat(out, &created) != 0) goto done;
    for (;;) {
        ssize_t got = read(in, buffer, sizeof buffer);
        if (got < 0 && errno == EINTR) continue;
        if (got < 0) goto done;
        if (got == 0) break;
        if (write_all(out, buffer, (size_t)got) != 0) goto done;
    }
    if (fchmod(out, info->st_mode & 07777) != 0) goto done;
    times[0] = info->st_atim;
    times[1] = info->st_mtim;
    if (futimens(out, times) != 0) goto done;
    if (close(out) != 0) { out = -1; goto done; }
    out = -1;
    if (!entry_unchanged(dest, temp, &created, 1)) { errno = ESTALE; goto done; }
    if (renameat2(dest, temp, dest, to, RENAME_NOREPLACE) != 0) goto done;
    ok = 0;
done:
    if (in >= 0) close(in);
    if (out >= 0) close(out);
    if (staged) {
        block_term_sigs(&old_mask);
        clear_active_temp_file(ACTIVE_TEMP_COPY);
        if (ok != 0) unlinkat(dest, temp, 0);
        restore_term_sigs(&old_mask);
    }
    return ok;
}

static int copy_path_at(int parent, const char *name, int dest, const char *to);

static int is_same_or_descendant(const char *to, const struct stat *from_info) {
    char *path = strdup(to);
    char *slash;
    struct stat st;
    int cur;
    if (path == NULL)
        return 0;
    size_t length = strlen(path);
    while (length > 1 && path[length - 1] == '/')
        path[--length] = '\0';
    if (stat(path, &st) == 0 && st.st_dev == from_info->st_dev
        && st.st_ino == from_info->st_ino) {
        free(path);
        return 1;
    }
    slash = strrchr(path, '/');
    if (slash == NULL) {
        free(path);
        path = strdup(".");
    } else if (slash == path) {
        path[1] = '\0';
    } else {
        *slash = '\0';
    }
    if (path == NULL)
        return 0;
    cur = open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    free(path);
    if (cur < 0)
        return 0;
    for (;;) {
        struct stat prev;
        int parent;
        if (fstat(cur, &st) != 0)
            break;
        if (st.st_dev == from_info->st_dev && st.st_ino == from_info->st_ino) {
            close(cur);
            return 1;
        }
        prev = st;
        parent = openat(cur, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (parent < 0)
            break;
        if (fstat(parent, &st) != 0) {
            close(parent);
            break;
        }
        if (st.st_dev == prev.st_dev && st.st_ino == prev.st_ino) {
            close(parent);
            break;
        }
        close(cur);
        cur = parent;
    }
    close(cur);
    return 0;
}

static int directory_is_descendant(int dest, const struct stat *source) {
    int cur = dup(dest);
    if (cur < 0) return 0;
    for (;;) {
        struct stat here, above;
        int parent;
        if (fstat(cur, &here) != 0) break;
        if (same_entry(&here, source)) { close(cur); return 1; }
        parent = openat(cur, "..", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (parent < 0) break;
        if (fstat(parent, &above) != 0 || same_entry(&here, &above)) {
            close(parent); break;
        }
        close(cur); cur = parent;
    }
    close(cur);
    return 0;
}

static int copy_directory(int parent, const char *name, int dest, const char *to, const struct stat *info) {
    DIR *dir = NULL;
    struct stat opened, created;
    char temp[80];
    int fd, target = -1, made = 0, registered = 0, created_valid = 0, ok = -1;
    sigset_t old_mask;
    if ((dest == AT_FDCWD && is_same_or_descendant(to, info))
        || (dest != AT_FDCWD && directory_is_descendant(dest, info))) {
        errno = EINVAL;
        return -1;
    }
    fd = openat(parent, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0) return -1;
    if (fstat(fd, &opened) != 0 || !same_entry(&opened, info)) {
        close(fd); errno = ESTALE; return -1;
    }
    dir = fdopendir(fd);
    if (dir == NULL) { close(fd); return -1; }
    if (fstatat(dest, to, &created, AT_SYMLINK_NOFOLLOW) == 0) {
        errno = EEXIST; goto done;
    }
    if (errno != ENOENT) goto done;
    block_term_sigs(&old_mask);
    for (int attempt = 0; attempt < 100; attempt++) {
        snprintf(temp, sizeof temp, ".perform-dir-%ld-%d", (long)getpid(), attempt);
        if (mkdirat(dest, temp, 0700) == 0) { made = 1; break; }
        if (errno != EEXIST) break;
    }
    if (made && !active_temp_dirs[ACTIVE_DIR_COPY].active) {
        register_active_temp_dir(ACTIVE_DIR_COPY, dest, temp);
        registered = 1;
    }
    restore_term_sigs(&old_mask);
    if (!made) goto done;
    if (fstatat(dest, temp, &created, AT_SYMLINK_NOFOLLOW) != 0) goto done;
    created_valid = 1;
    target = openat(dest, temp, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (target < 0 || fstat(target, &opened) != 0
        || !same_entry(&opened, &created)) { errno = ESTALE; goto done; }
    for (;;) {
        struct dirent *entry;
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL) { if (errno != 0) goto done; break; }
        if (name_is_dot(entry->d_name)) continue;
        if (copy_path_at(dirfd(dir), entry->d_name, target, entry->d_name) != 0) goto done;
    }
    if (fchmod(target, info->st_mode & 07777) != 0) goto done;
    if (close(target) != 0) { target = -1; goto done; }
    target = -1;
    if (renameat2(dest, temp, dest, to, RENAME_NOREPLACE) != 0) goto done;
    ok = 0;
done:
    if (target >= 0) close(target);
    if (dir != NULL) closedir(dir);
    if (made) {
        block_term_sigs(&old_mask);
        if (registered) clear_active_temp_dir(ACTIVE_DIR_COPY);
        if (ok != 0) {
            if (created_valid) remove_tree_at(dest, temp, &created, 1, NULL);
            else unlinkat(dest, temp, AT_REMOVEDIR);
        }
        restore_term_sigs(&old_mask);
    }
    return ok;
}

static int copy_path_at(int parent, const char *name, int dest, const char *to) {
    struct stat info;
    if (fstatat(parent, name, &info, AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    if (S_ISLNK(info.st_mode))
        return copy_link(parent, name, dest, to, &info);
    if (S_ISREG(info.st_mode))
        return copy_regular(parent, name, dest, to, &info);
    if (S_ISDIR(info.st_mode))
        return copy_directory(parent, name, dest, to, &info);
    return -1;
}

static int move_path(int source, const char *from, int dest, const char *to) {
    struct stat original, current, copied;
    int removed_any = 0;
    if (fstatat(source, from, &original, AT_SYMLINK_NOFOLLOW) != 0) return -1;
    if (!entry_unchanged(source, from, &original, 1)) return -1;
    if (renameat2(source, from, dest, to, RENAME_NOREPLACE) == 0)
        return 0;
    if (errno == EEXIST)
        return 1;
    /* An unsupported renameat2 is a move failure. Do not fall back to rename. */
    if (errno == ENOSYS || errno == EINVAL || errno == EOPNOTSUPP)
        return -1;
    if (errno != EXDEV)
        return -1;
    if (copy_path_at(source, from, dest, to) != 0)
        return -1;
    if (fstatat(dest, to, &copied, AT_SYMLINK_NOFOLLOW) != 0)
        return -1;
    if (fstatat(source, from, &current, AT_SYMLINK_NOFOLLOW) != 0 || !same_entry(&original, &current)
        || remove_tree_at(source, from, &original, 0, &removed_any) != 0) {
        int saved_errno = errno;
        if (!removed_any && fstatat(dest, to, &current, AT_SYMLINK_NOFOLLOW) == 0
            && same_entry(&current, &copied))
            remove_tree_at(dest, to, &copied, 1, NULL);
        errno = saved_errno;
        return -1;
    }
    return 0;
}

/* Stage in the destination directory, so publication is one rename. */
static int copy_replace_regular(int source, const char *from, int dest, const char *to,
                                const struct stat *expected, const struct stat *old, int existed) {
    char temp[80];
    char buffer[8192];
    int in = -1, out = -1, ok = -1, created = 0, registered = 0;
    struct stat opened, staged;
    sigset_t old_mask;
    in = openat(source, from, O_RDONLY | O_NONBLOCK | O_CLOEXEC | O_NOFOLLOW);
    if (in < 0) goto done;
    if (fstat(in, &opened) != 0 || !S_ISREG(opened.st_mode)
        || !same_entry(&opened, expected)) { errno = ESTALE; goto done; }
    block_term_sigs(&old_mask);
    for (int attempt = 0; attempt < 100; attempt++) {
        snprintf(temp, sizeof temp, ".perform-copy-%ld-%d", (long)getpid(), attempt);
        out = openat(dest, temp, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
        if (out >= 0 || errno != EEXIST) break;
    }
    if (out >= 0) {
        register_active_temp_file(ACTIVE_TEMP_COPY, dest, temp);
        registered = 1;
    }
    restore_term_sigs(&old_mask);
    if (out < 0) goto done;
    if (fstat(out, &staged) != 0) goto done;
    created = 1;
    for (;;) {
        ssize_t got = read(in, buffer, sizeof buffer);
        if (got < 0 && errno == EINTR) continue;
        if (got < 0) goto done;
        if (got == 0) break;
        if (write_all(out, buffer, (size_t)got) != 0) goto done;
    }
    if (fchmod(out, opened.st_mode & 07777) != 0 || fsync(out) != 0) goto done;
    if (close(out) != 0) { out = -1; goto done; }
    out = -1;
    /* A directory cannot be replaced by a regular file on POSIX. */
    if (!entry_unchanged(dest, temp, &staged, 1)
        || !entry_unchanged(dest, to, old, existed)) { errno = ESTALE; goto done; }
    block_term_sigs(&old_mask);
    if (renameat(dest, temp, dest, to) != 0) {
        restore_term_sigs(&old_mask);
        goto done;
    }
    clear_active_temp_file(ACTIVE_TEMP_COPY);
    registered = 0;
    restore_term_sigs(&old_mask);
    ok = 0;
done:
    if (in >= 0) close(in);
    if (out >= 0) close(out);
    if (registered) {
        block_term_sigs(&old_mask);
        clear_active_temp_file(ACTIVE_TEMP_COPY);
        if (ok != 0 && created && entry_unchanged(dest, temp, &staged, 1)) unlinkat(dest, temp, 0);
        restore_term_sigs(&old_mask);
    }
    return ok;
}

/* Move leaves the old path. Copy leaves the original. Delete removes it. */
void move_copy_or_delete(const struct result_line *lines, size_t count) {
    static const char move_reason[] = "move, copy, or delete could not move ";
    static const char copy_reason[] = "move, copy, or delete could not copy ";
    static const char delete_reason[] = "move, copy, or delete could not delete ";
    static const char replace_reason[] = "move, copy, or delete could not replace ";
    char *from;
    char *to;
    char *from_name = NULL, *to_name = NULL;
    int source = -1, dest = -1;
    struct stat info;
    int copying;
    int replace = lines != NULL && count == 4 && same_word(lines[3].text, lines[3].length, "replace");
    if (lines == NULL || count < 2 || count > 4 || (count == 4 && !replace))
        return;
    if (same_word(lines[0].text, lines[0].length, "delete")) {
        if (count != 2)
            return;
        from = copy_span(lines[1].text, lines[1].length);
        if (from != NULL)
            final_link_entry(from);
        if (from != NULL) source = path_parent(from, &from_name);
        if (source < 0 || fstatat(source, from_name, &info, AT_SYMLINK_NOFOLLOW) != 0
            || remove_tree_at(source, from_name, &info, 0, NULL) != 0) {
            if (source >= 0) close(source);
            free(from_name);
            free(from);
            reject_place(delete_reason, lines[1].text, lines[1].length);
        }
        close(source); free(from_name);
        free(from);
        return;
    }
    copying = same_word(lines[0].text, lines[0].length, "copy");
    if (!copying && !same_word(lines[0].text, lines[0].length, "move"))
        return;
    if (count != 3 && !replace)
        return;
    from = copy_span(lines[1].text, lines[1].length);
    to = copy_span(lines[2].text, lines[2].length);
    if (from != NULL)
        final_link_entry(from);
    if (to != NULL && replace)
        final_link_entry(to);
    if (from != NULL) source = path_parent(from, &from_name);
    if (to != NULL) dest = path_parent(to, &to_name);
    if (source < 0 || dest < 0 || fstatat(source, from_name, &info, AT_SYMLINK_NOFOLLOW) != 0) {
        if (source >= 0) close(source);
        if (dest >= 0) close(dest);
        free(from_name); free(to_name);
        free(from);
        free(to);
        reject_place(
            copying ? copy_reason : move_reason,
            lines[1].text, lines[1].length
        );
    }
    if (replace) {
        struct stat source_info = info, dest_info;
        if (!S_ISREG(source_info.st_mode)) {
            close(source); close(dest); free(from_name); free(to_name);
            free(from); free(to);
            reject_place(copying ? copy_reason : move_reason, lines[1].text, lines[1].length);
            return;
        }
        /* Also inspect the spelling for the legacy entry diagnostic. The pinned
           lookup below is authoritative if that spelling changed meanwhile. */
        lstat(to, &dest_info);
        int existed = fstatat(dest, to_name, &dest_info, AT_SYMLINK_NOFOLLOW) == 0;
        if (existed && !S_ISREG(dest_info.st_mode)
            && !S_ISLNK(dest_info.st_mode)) {
            close(source); close(dest); free(from_name); free(to_name);
            free(from); free(to);
            reject_place(replace_reason, lines[2].text, lines[2].length);
        }
        int rc = copying ? copy_replace_regular(source, from_name, dest, to_name,
                                                 &source_info, &dest_info, existed)
                         : (entry_unchanged(source, from_name, &source_info, 1)
                            && entry_unchanged(dest, to_name, &dest_info, existed)
                            ? renameat(source, from_name, dest, to_name) : -1);
        close(source); close(dest); free(from_name); free(to_name);
        free(from); free(to);
        if (rc != 0)
            reject_place(copying ? copy_reason : move_reason, lines[1].text, lines[1].length);
        return;
    }
    if (fstatat(dest, to_name, &info, AT_SYMLINK_NOFOLLOW) == 0) {
        close(source); close(dest); free(from_name); free(to_name);
        free(from);
        free(to);
        reject_place(replace_reason, lines[2].text, lines[2].length);
    }
    if (copying) {
        if (copy_path_at(source, from_name, dest, to_name) != 0) {
            close(source); close(dest); free(from_name); free(to_name);
            free(from);
            free(to);
            reject_place(copy_reason, lines[1].text, lines[1].length);
        }
    } else {
        int moved = move_path(source, from_name, dest, to_name);
        if (moved == 1) {
            close(source); close(dest); free(from_name); free(to_name);
            free(from);
            free(to);
            reject_place(replace_reason, lines[2].text, lines[2].length);
        }
        if (moved != 0) {
            close(source); close(dest); free(from_name); free(to_name);
            free(from);
            free(to);
            reject_place(move_reason, lines[1].text, lines[1].length);
        }
    }
    close(source); close(dest); free(from_name); free(to_name);
    free(from);
    free(to);
}

/* The path change exits on its own reason. The seconds are written only
   when that call comes back. A clock that cannot be read writes no sentence. */
void how_long_move_copy_or_delete(const struct result_line *lines, size_t count) {
    struct timespec start;
    struct timespec end;
    long long seconds;
    char digits[32];
    int wrote;
    int started = clock_gettime(CLOCK_MONOTONIC, &start) == 0;
    move_copy_or_delete(lines, count);
    if (!started || clock_gettime(CLOCK_MONOTONIC, &end) != 0)
        return;
    seconds = (long long)end.tv_sec - (long long)start.tv_sec;
    if (end.tv_nsec < start.tv_nsec)
        seconds -= 1;
    wrote = snprintf(digits, sizeof digits, "%lld", seconds);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        return;
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0)
        exit(1);
}

static int reject_age_read(const char *path, size_t length, int finish) {
    /* Piece 304. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "find files by age could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        if (length > 0)
            write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "find files by age could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    if (length > 0)
        write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static void reject_age_write(void) {
    static const char reason[] = "find files by age could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

/* 1 when the age holds against the other side. 0 when it does not.
   A span is seconds. A whole number stays a whole number.
   Anything else stays the letters on the page. */
static int age_side_holds(
    long long age,
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    long long other = 0;
    int other_is_number = 0;
    char digits[32];
    int wrote;
    const char *left_text;
    size_t left_length;
    const char *right_text;
    size_t right_length;
    long long left_number;
    long long right_number;
    int order = 0;
    int holds = 0;
    __int128 span;
    wrote = snprintf(digits, sizeof digits, "%lld", age);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_math_fixed("math could not fit the result\n");
    if (checked_span(literal, literal_length, 0, &span)) {
        if (math_fit(span, &other))
            other_is_number = 1;
    } else if (whole_number_text(literal, literal_length, &other)) {
        other_is_number = 1;
    }
    if (side == 0) {
        left_number = age;
        right_number = other;
        left_text = digits;
        left_length = (size_t)wrote;
        right_text = literal;
        right_length = literal_length;
    } else {
        left_number = other;
        right_number = age;
        left_text = literal;
        left_length = literal_length;
        right_text = digits;
        right_length = (size_t)wrote;
    }
    if (other_is_number) {
        if (left_number < right_number)
            order = -1;
        else if (left_number > right_number)
            order = 1;
    } else {
        order = order_bytes(left_text, left_length, right_text, right_length);
    }
    if (same_word(word, word_length, "equal"))
        holds = order == 0;
    else if (same_word(word, word_length, "not equal"))
        holds = order != 0;
    else if (same_word(word, word_length, "less than"))
        holds = order < 0;
    else if (same_word(word, word_length, "greater than"))
        holds = order > 0;
    else if (same_word(word, word_length, "less than or equal"))
        holds = order <= 0;
    else if (same_word(word, word_length, "greater than or equal"))
        holds = order >= 0;
    return holds;
}

/* Piece 423. 2 means the age holds. 1 means a file was found and the
   age does not hold. 0 means no file had a time. A span is seconds.
   A side that is not a span stays the letters on the page. */
int newest_file_holds(
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    time_t now;
    long long age;
    if (!newest_ready)
        return 0;
    now = time(NULL);
    if (now == (time_t)-1)
        reject_clock();
    if (!math_fit((__int128)now - (__int128)newest_seconds, &age))
        reject_math_fixed("math could not fit the result\n");
    return age_side_holds(
        age, literal, literal_length, word, word_length, side
    ) ? 2 : 1;
}
/* All three recursive searches visit the same entries in the same order. */
struct file_search {
    struct found_file *found;
    size_t found_count;
    enum { BY_AGE, BY_SIZE, BY_PERMISSION } kind;
    int greater;
    __int128 cutoff;
    mode_t mask;
};

static int file_matches(const struct file_search *search, const struct stat *info) {
    if (search->kind == BY_PERMISSION)
        return (info->st_mode & search->mask) != 0;
    __int128 value = search->kind == BY_SIZE ? info->st_size : info->st_mtim.tv_sec;
    return search->greater ? value > search->cutoff : value < search->cutoff;
}

static int file_search_add(struct file_search *search, char *path) {
    struct found_file *next = realloc(
        search->found, (search->found_count + 1) * sizeof *next
    );
    if (next == NULL) {
        free(path);
        return -1;
    }
    search->found = next;
    search->found[search->found_count].path = path;
    search->found[search->found_count].length = strlen(path);
    search->found_count++;
    return 0;
}

/* 0 means this folder was entered. 1 means it could not be opened.
   -1 means the walk ran out of memory. -2 means the start folder
   could not finish its read. A folder inside the start returns 1
   and the caller skips it. */
static char *age_last_err;

static void age_set_err(const char *prefix, const char *path) {
    size_t plen = strlen(prefix);
    size_t xlen = path != NULL ? strlen(path) : 0;
    char *msg = malloc(plen + xlen + 1);
    free(age_last_err);
    age_last_err = NULL;
    if (msg == NULL)
        return;
    memcpy(msg, prefix, plen);
    if (xlen > 0)
        memcpy(msg + plen, path, xlen);
    msg[plen + xlen] = '\0';
    age_last_err = msg;
}

static int age_name_order(const void *a, const void *b) {
    const char *sa = *(const char *const *)a;
    const char *sb = *(const char *const *)b;
    const unsigned char *ua = (const unsigned char *)sa;
    const unsigned char *ub = (const unsigned char *)sb;
    while (*ua && *ua == *ub) {
        ua++;
        ub++;
    }
    return (int)*ua - (int)*ub;
}

static int age_name_has_break(const char *name) {
    for (const char *p = name; *p != '\0'; p++) {
        if (*p == '\n' || *p == '\r')
            return 1;
    }
    return 0;
}

static int file_search_walk_fd(
    struct file_search *search,
    const char *display,
    size_t display_length,
    const char *disk,
    int bare,
    int is_start,
    int strict,
    int pinned_fd
) {
    DIR *dir = strict ? fdopendir(pinned_fd) : opendir(disk);
    int scan_fd = -1;
    char **names = NULL;
    size_t nnames = 0;
    size_t cap = 0;
    size_t i;
    if (dir == NULL) {
        if (strict && pinned_fd >= 0)
            close(pinned_fd);
        if (strict || is_start)
            age_set_err("find files by age could not read ", disk);
        return strict ? -3 : 1;
    }
    for (;;) {
        struct dirent *entry;
        char *ncopy;
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL) {
            int saved = errno;
            if (saved == 0 && strict)
                scan_fd = dup(dirfd(dir));
            closedir(dir);
            if (saved != 0) {
                for (i = 0; i < nnames; i++)
                    free(names[i]);
                free(names);
                if (strict || is_start) {
                    age_set_err("find files by age could not read ", disk);
                    return -3;
                }
                return 0;
            }
            break;
        }
        if (name_is_dot(entry->d_name))
            continue;
        if (nnames == cap) {
            size_t ncap = cap == 0 ? 16 : cap * 2;
            char **grown = realloc(names, ncap * sizeof *grown);
            if (grown == NULL) {
                closedir(dir);
                for (i = 0; i < nnames; i++)
                    free(names[i]);
                free(names);
                return -1;
            }
            names = grown;
            cap = ncap;
        }
        ncopy = copy_span(entry->d_name, strlen(entry->d_name));
        if (ncopy == NULL) {
            closedir(dir);
            for (i = 0; i < nnames; i++)
                free(names[i]);
            free(names);
            return -1;
        }
        names[nnames++] = ncopy;
    }
    if (strict && scan_fd < 0) {
        for (i = 0; i < nnames; i++)
            free(names[i]);
        free(names);
        age_set_err("find files by age could not read ", disk);
        return -3;
    }
    if (nnames > 1)
        qsort(names, nnames, sizeof *names, age_name_order);

    for (i = 0; i < nnames; i++) {
        const char *name = names[i];
        char *child_disk;
        char *child_display;
        struct stat listed;
        if (strict && age_name_has_break(name)) {
            if (scan_fd >= 0) close(scan_fd);
            for (; i < nnames; i++)
                free(names[i]);
            free(names);
            age_set_err("find files by age could not represent a path", "");
            return -3;
        }
        child_disk = join_folder(disk, strlen(disk), name);
        if (child_disk == NULL) {
            if (scan_fd >= 0) close(scan_fd);
            for (; i < nnames; i++)
                free(names[i]);
            free(names);
            return -1;
        }
        if (bare)
            child_display = copy_span(name, strlen(name));
        else
            child_display = join_folder(display, display_length, name);
        if (child_display == NULL) {
            if (scan_fd >= 0) close(scan_fd);
            free(child_disk);
            for (; i < nnames; i++)
                free(names[i]);
            free(names);
            return -1;
        }
        if ((strict ? fstatat(scan_fd, name, &listed, AT_SYMLINK_NOFOLLOW)
                    : lstat(child_disk, &listed)) != 0) {
            if (strict) {
                close(scan_fd);
                age_set_err("find files by age could not inspect ", child_disk);
                free(child_disk);
                free(child_display);
                for (; i < nnames; i++)
                    free(names[i]);
                free(names);
                return -3;
            }
            free(child_disk);
            free(child_display);
            free(names[i]);
            continue;
        }
        if (S_ISLNK(listed.st_mode)) {
            if (!strict) {
                struct stat target;
                if (stat(child_disk, &target) == 0 && S_ISREG(target.st_mode)
                    && file_matches(search, &target)) {
                    free(child_disk);
                    if (file_search_add(search, child_display) != 0) {
                        for (; i < nnames; i++)
                            free(names[i]);
                        free(names);
                        return -1;
                    }
                    free(names[i]);
                    continue;
                }
            }
            free(child_disk);
            free(child_display);
            free(names[i]);
            continue;
        }
        if (S_ISDIR(listed.st_mode)) {
            int child_fd = -1;
            int entered;
            if (strict) {
                struct stat opened;
                child_fd = openat(scan_fd, name,
                    O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
                if (child_fd < 0 || fstat(child_fd, &opened) != 0
                    || !same_entry(&opened, &listed)) {
                    if (child_fd >= 0) close(child_fd);
                    age_set_err("find files by age could not read ", child_disk);
                    free(child_disk);
                    free(child_display);
                    for (; i < nnames; i++) free(names[i]);
                    free(names);
                    close(scan_fd);
                    return -3;
                }
            }
            entered = file_search_walk_fd(
                search, child_display, strlen(child_display), child_disk, 0, 0,
                strict, child_fd
            );
            free(child_disk);
            free(child_display);
            free(names[i]);
            if (entered < 0) {
                if (scan_fd >= 0) close(scan_fd);
                for (i = i + 1; i < nnames; i++)
                    free(names[i]);
                free(names);
                return entered;
            }
            continue;
        }
        if (S_ISREG(listed.st_mode) && file_matches(search, &listed)) {
            free(child_disk);
            if (file_search_add(search, child_display) != 0) {
                if (scan_fd >= 0) close(scan_fd);
                for (; i < nnames; i++)
                    free(names[i]);
                free(names);
                return -1;
            }
            free(names[i]);
            continue;
        }
        free(child_disk);
        free(child_display);
        free(names[i]);
    }
    if (scan_fd >= 0) close(scan_fd);
    free(names);
    return 0;
}

static int file_search_walk(
    struct file_search *search, const char *display, size_t display_length,
    const char *disk, int bare, int is_start, int strict
) {
    return file_search_walk_fd(
        search, display, display_length, disk, bare, is_start, strict, -1
    );
}

/* Files older or newer than a span. Folders are not results. */
int find_files_by_age_ex(
    const struct result_line *lines, size_t count, int finish, int strict
) {
    const char *folder = ".";
    size_t folder_length = 1;
    const char *word;
    const char *span;
    size_t word_length;
    size_t span_length;
    int bare = 0;
    int newer;
    __int128 span_value;
    time_t now;
    char *folder_copy;
    struct file_search search;
    int entered;
    int root_fd = -1;
    free(age_last_err);
    age_last_err = NULL;
    if (lines == NULL || (count != 2 && count != 3))
        return 0;
    if (count == 3) {
        folder = lines[0].text;
        folder_length = lines[0].length;
        word = lines[1].text;
        word_length = lines[1].length;
        span = lines[2].text;
        span_length = lines[2].length;
    } else {
        bare = 1;
        word = lines[0].text;
        word_length = lines[0].length;
        span = lines[1].text;
        span_length = lines[1].length;
    }
    if (same_word(word, word_length, "older than"))
        newer = 0;
    else if (same_word(word, word_length, "newer than"))
        newer = 1;
    else
        return 0;
    if (!checked_span_fits(span, span_length, 0, &span_value))
        return -1;
    now = time(NULL);
    if (now == (time_t)-1) {
        age_set_err("find files by age could not read ", folder);
        return reject_age_read(folder, folder_length, finish);
    }
    folder_copy = copy_span(folder, folder_length);
    if (folder_copy == NULL)
        return reject_age_read(folder, folder_length, finish);
    if (strict) {
        struct stat root_st;
        struct stat opened;
        char *probe = copy_span(folder_copy, folder_length);
        size_t plen = folder_length;
        if (probe == NULL) {
            free(folder_copy);
            age_set_err("find files by age could not read ", folder);
            return reject_age_read(folder, folder_length, finish);
        }
        while (plen > 1 && probe[plen - 1] == '/')
            probe[--plen] = '\0';
        if (lstat(probe, &root_st) == 0 && S_ISDIR(root_st.st_mode)) {
            root_fd = open(probe, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (root_fd >= 0 && (fstat(root_fd, &opened) != 0
                || !same_entry(&root_st, &opened))) {
                close(root_fd);
                root_fd = -1;
            }
        }
        if (root_fd < 0) {
            free(probe);
            age_set_err("find files by age could not read ", folder_copy);
            free(folder_copy);
            if (finish == 0)
                return 1;
            write_all(2, age_last_err, strlen(age_last_err));
            write_all(2, "\n", 1);
            if (finish == 2) {
                if (!results_ready) results_ready = 1;
                return 1;
            }
            exit(1);
        }
        free(probe);
    }
    search.found = NULL;
    search.found_count = 0;
    search.kind = BY_AGE;
    search.greater = newer;
    search.cutoff = (__int128)now - span_value;
    entered = file_search_walk_fd(
        &search, folder_copy, folder_length, folder_copy, bare, 1, strict, root_fd
    );
    if (entered != 0) {
        free_found(search.found, search.found_count);
        if (entered == -3 && age_last_err != NULL) {
            free(folder_copy);
            if (finish == 0)
                return 1;
            write_all(2, age_last_err, strlen(age_last_err));
            write_all(2, "\n", 1);
            if (finish == 2) {
                if (!results_ready) results_ready = 1;
                return 1;
            }
            exit(1);
        }
        free(folder_copy);
        return reject_age_read(folder, folder_length, finish);
    }
    free(folder_copy);
    if (finish == 2) {
        free_found(search.found, search.found_count);
        return 0;
    }
    for (size_t index = 0; index < search.found_count; index++) {
        if (write_all(1, search.found[index].path, search.found[index].length) != 0
            || write_all(1, "\n", 1) != 0) {
            free_found(search.found, search.found_count);
            reject_age_write();
        }
    }
    free_found(search.found, search.found_count);
    return 0;
}

int find_files_by_age(const struct result_line *lines, size_t count, int finish) {
    return find_files_by_age_ex(lines, count, finish, 0);
}

static int reject_size_read(const char *path, size_t length, int finish) {
    /* Piece 307. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "find files by size could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        if (length > 0)
            write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "find files by size could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    if (length > 0)
        write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static void reject_size_write(void) {
    static const char reason[] = "find files by size could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

/* Files larger or smaller than a size. Folders are not results. */
int find_files_by_size(const struct result_line *lines, size_t count, int finish) {
    const char *folder = ".";
    size_t folder_length = 1;
    const char *word;
    const char *span;
    size_t word_length;
    size_t span_length;
    int bare = 0;
    int larger;
    __int128 limit;
    char *folder_copy;
    struct file_search search;
    int entered;
    if (lines == NULL || (count != 2 && count != 3))
        return 0;
    if (count == 3) {
        folder = lines[0].text;
        folder_length = lines[0].length;
        word = lines[1].text;
        word_length = lines[1].length;
        span = lines[2].text;
        span_length = lines[2].length;
    } else {
        bare = 1;
        word = lines[0].text;
        word_length = lines[0].length;
        span = lines[1].text;
        span_length = lines[1].length;
    }
    if (same_word(word, word_length, "larger than"))
        larger = 1;
    else if (same_word(word, word_length, "smaller than"))
        larger = 0;
    else
        return 0;
    if (!checked_span_fits(span, span_length, 1, &limit))
        return -1;
    folder_copy = copy_span(folder, folder_length);
    if (folder_copy == NULL)
        return reject_size_read(folder, folder_length, finish);
    search.found = NULL;
    search.found_count = 0;
    search.kind = BY_SIZE;
    search.greater = larger;
    search.cutoff = limit;
    entered = file_search_walk(
        &search, folder_copy, folder_length, folder_copy, bare, 1, 0
    );
    if (entered != 0) {
        free_found(search.found, search.found_count);
        free(folder_copy);
        return reject_size_read(folder, folder_length, finish);
    }
    free(folder_copy);
    /* Piece 307. Finish 2 keeps the later command's line. The names
       stay off the screen and are not kept. */
    if (finish == 2) {
        free_found(search.found, search.found_count);
        return 0;
    }
    for (size_t index = 0; index < search.found_count; index++) {
        if (write_all(1, search.found[index].path, search.found[index].length) != 0
            || write_all(1, "\n", 1) != 0) {
            free_found(search.found, search.found_count);
            reject_size_write();
        }
    }
    free_found(search.found, search.found_count);
    return 0;
}

static int reject_permission_read(const char *path, size_t length, int finish) {
    /* Piece 310. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "find files by permission could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        if (length > 0)
            write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "find files by permission could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    if (length > 0)
        write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static void reject_permission_write(void) {
    static const char reason[] = "find files by permission could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

static int permission_mask(const char *text, size_t length, mode_t *mask) {
    if (same_word(text, length, "others can read")) {
        *mask = S_IROTH;
        return 1;
    }
    if (same_word(text, length, "others can write")) {
        *mask = S_IWOTH;
        return 1;
    }
    if (same_word(text, length, "others can run")) {
        *mask = S_IXOTH;
        return 1;
    }
    if (same_word(text, length, "owner can read")) {
        *mask = S_IRUSR;
        return 1;
    }
    if (same_word(text, length, "owner can write")) {
        *mask = S_IWUSR;
        return 1;
    }
    if (same_word(text, length, "owner can run")) {
        *mask = S_IXUSR;
        return 1;
    }
    return 0;
}

/* Files whose named permission is set. Other bits may be set too. */
int find_files_by_permission(const struct result_line *lines, size_t count, int finish) {
    const char *folder = ".";
    size_t folder_length = 1;
    const char *mode;
    size_t mode_length;
    int bare = 0;
    mode_t mask = 0;
    char *folder_copy;
    struct file_search search;
    int entered;
    if (lines == NULL || (count != 1 && count != 2))
        return 0;
    if (count == 2) {
        folder = lines[0].text;
        folder_length = lines[0].length;
        mode = lines[1].text;
        mode_length = lines[1].length;
    } else {
        bare = 1;
        mode = lines[0].text;
        mode_length = lines[0].length;
    }
    if (!permission_mask(mode, mode_length, &mask))
        return 0;
    folder_copy = copy_span(folder, folder_length);
    if (folder_copy == NULL)
        return reject_permission_read(folder, folder_length, finish);
    search.found = NULL;
    search.found_count = 0;
    search.kind = BY_PERMISSION;
    search.mask = mask;
    entered = file_search_walk(
        &search, folder_copy, folder_length, folder_copy, bare, 1, 0
    );
    if (entered != 0) {
        free_found(search.found, search.found_count);
        free(folder_copy);
        return reject_permission_read(folder, folder_length, finish);
    }
    free(folder_copy);
    /* Piece 310. Finish 2 keeps the later command's line. The names
       stay off the screen and are not kept. */
    if (finish == 2) {
        free_found(search.found, search.found_count);
        return 0;
    }
    for (size_t index = 0; index < search.found_count; index++) {
        if (write_all(1, search.found[index].path, search.found[index].length) != 0
            || write_all(1, "\n", 1) != 0) {
            free_found(search.found, search.found_count);
            reject_permission_write();
        }
    }
    free_found(search.found, search.found_count);
    return 0;
}

