struct found_file {
    char *path;
    size_t length;
};

static int found_order(const void *left, const void *right) {
    const struct found_file *a = left;
    const struct found_file *b = right;
    size_t shared = a->length < b->length ? a->length : b->length;
    int compared = memcmp(a->path, b->path, shared);
    if (compared != 0)
        return compared;
    if (a->length < b->length)
        return -1;
    if (a->length > b->length)
        return 1;
    return 0;
}

static void write_error_line(const char *prefix, const char *text, size_t length) {
    /* One write, so two members cannot tear one error line. */
    size_t plen = strlen(prefix);
    char *buf;
    if (text == NULL)
        length = 0;
    buf = malloc(plen + length + 1);
    if (buf == NULL) {
        write_all(2, prefix, plen);
        if (length > 0)
            write_all(2, text, length);
        write_all(2, "\n", 1);
        return;
    }
    memcpy(buf, prefix, plen);
    if (length > 0)
        memcpy(buf + plen, text, length);
    buf[plen + length] = '\n';
    write_all(2, buf, plen + length + 1);
    free(buf);
}

static int reject_find(const char *path, size_t length, int finish) {
    /* Piece 295. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Finish 3 returns
       without a reason and without exiting. The composer holds any
       other finish, so a block or a retry can contain it. */
    if (!finish || finish == 3)
        return 1;
    if (finish != 2)
        finish = 4;
    return hand_reason_text(
        "find files by name could not read ", path, length, finish
    );
}

static size_t role_length(const char *text, size_t length) {
    return length && text[length - 1] == '\n' ? length - 1 : length;
}

static char *copy_span(const char *text, size_t length) {
    char *copy = malloc(length + 1);
    if (copy == NULL)
        return NULL;
    memcpy(copy, text, length);
    copy[length] = '\0';
    return copy;
}

static char *join_folder(const char *folder, size_t folder_length, const char *name) {
    size_t name_length = strlen(name);
    char *path = malloc(folder_length + 1 + name_length + 1);
    if (path == NULL)
        return NULL;
    memcpy(path, folder, folder_length);
    path[folder_length] = '/';
    memcpy(path + folder_length + 1, name, name_length);
    path[folder_length + 1 + name_length] = '\0';
    return path;
}

static void free_found(struct found_file *found, size_t count) {
    for (size_t index = 0; index < count; index++)
        free(found[index].path);
    free(found);
}

static int keep_found_lines(const struct found_file *found, size_t count) {
    size_t total = 0;
    size_t index = 0;
    size_t used = 0;
    char *copy;
    if (count == 0) {
        free(kept_lines);
        kept_lines = NULL;
        kept_lines_length = 0;
        return 0;
    }
    while (index < count) {
        size_t length = found[index].length;
        if (length + 1 < length || total + length + 1 < total)
            return -1;
        total += length + 1;
        index++;
    }
    copy = malloc(total + 1);
    if (copy == NULL)
        return -1;
    index = 0;
    while (index < count) {
        memcpy(copy + used, found[index].path, found[index].length);
        used += found[index].length;
        copy[used] = '\n';
        used++;
        index++;
    }
    copy[used] = '\0';
    free(kept_lines);
    kept_lines = copy;
    kept_lines_length = total;
    return 0;
}

/* Piece 465. The same names, kept for the next sort, and not printed. */
static int store_found_block(const struct found_file *found, size_t count) {
    size_t total = 0;
    size_t index = 0;
    size_t used = 0;
    char *copy;
    int stored;
    if (count == 0)
        return store_block("", 0);
    while (index < count) {
        size_t length = found[index].length;
        if (length + 1 < length || total + length + 1 < total)
            return -1;
        total += length + 1;
        index++;
    }
    copy = malloc(total + 1);
    if (copy == NULL)
        return -1;
    index = 0;
    while (index < count) {
        memcpy(copy + used, found[index].path, found[index].length);
        used += found[index].length;
        copy[used] = '\n';
        used++;
        index++;
    }
    copy[used] = '\0';
    stored = store_block(copy, total);
    free(copy);
    return stored;
}

/* Piece 423. The latest modification time, in whole seconds.
   A file whose time cannot be read does not count. */
static int newest_ready;
static long long newest_seconds;

static void drop_newest_time(void) {
    newest_ready = 0;
    newest_seconds = 0;
}

static void note_newest_time(time_t modified) {
    long long seconds = (long long)modified;
    if (!newest_ready || seconds > newest_seconds) {
        newest_seconds = seconds;
        newest_ready = 1;
    }
}

int find_files_by_name(
    const struct result_line *lines, size_t count, int finish
) {
    const char *folder = ".";
    size_t folder_length = 1;
    const char *pattern = "";
    size_t pattern_length = 0;
    int named_folder = 0;
    if (count >= 2) {
        named_folder = 1;
        folder = lines[0].text;
        folder_length = lines[0].length;
        pattern = lines[1].text;
        pattern_length = lines[1].length;
    } else if (count == 1) {
        pattern = lines[0].text;
        pattern_length = lines[0].length;
    } else {
        return 0;
    }

    /* Piece 423. Only the performing find remembers the newest time.
       Piece 454. Finish 3 is that same find, and a failure returns. */
    if (finish == 1 || finish == 3)
        drop_newest_time();

    char *folder_copy = copy_span(folder, folder_length);
    if (folder_copy == NULL)
        return reject_find(folder, folder_length, finish);

    DIR *dir = opendir(folder_copy);
    if (dir == NULL) {
        free(folder_copy);
        return reject_find(folder, folder_length, finish);
    }

    struct found_file *found = NULL;
    size_t found_count = 0;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(dir);
        if (entry == NULL) {
            if (errno != 0) {
                closedir(dir);
                free(folder_copy);
                free_found(found, found_count);
                return reject_find(folder, folder_length, finish);
            }
            break;
        }
        const char *name = entry->d_name;
        if (name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0')))
            continue;
        if (!name_matches(name, strlen(name), pattern, pattern_length))
            continue;

        char *path = named_folder
            ? join_folder(folder, folder_length, name)
            : copy_span(name, strlen(name));
        if (path == NULL) {
            closedir(dir);
            free(folder_copy);
            free_found(found, found_count);
            return reject_find(folder, folder_length, finish);
        }

        struct stat info;
        if (stat(path, &info) != 0 || !S_ISREG(info.st_mode)) {
            free(path);
            continue;
        }
        if (strchr(name, '\n') != NULL) {
            free(path);
            closedir(dir);
            free(folder_copy);
            free_found(found, found_count);
            return reject_find(folder, folder_length, finish);
        }
        /* Piece 423. Whole seconds. The fraction is dropped. */
        if (finish == 1 || finish == 3)
            note_newest_time(info.st_mtime);

        struct found_file *next = realloc(found, (found_count + 1) * sizeof *found);
        if (next == NULL) {
            free(path);
            closedir(dir);
            free(folder_copy);
            free_found(found, found_count);
            return reject_find(folder, folder_length, finish);
        }
        found = next;
        found[found_count].path = path;
        found[found_count].length = strlen(path);
        found_count++;
    }
    closedir(dir);
    free(folder_copy);

    if (found_count > 1)
        qsort(found, found_count, sizeof *found, found_order);

    /* Piece 295. Finish 2 keeps the later command's line. The names
       stay off the screen and are not kept. */
    if (finish == 2) {
        free_found(found, found_count);
        return 0;
    }

    /* Piece 465. Finish 4 keeps the names for the next sort.
       The names stay off the screen. A failure still exits. */
    if (finish == 4) {
        if (store_found_block(found, found_count) != 0) {
            free_found(found, found_count);
            static const char reason[] =
                "find files by name could not write the lines\n";
            return hand_reason(reason, sizeof reason - 1, finish);
        }
        free_found(found, found_count);
        return 0;
    }

    for (size_t index = 0; index < found_count; index++) {
        if (write_all(1, found[index].path, found[index].length) != 0
            || write_all(1, "\n", 1) != 0) {
            free_found(found, found_count);
            static const char reason[] = "find files by name could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
    }
    if (keep_found_lines(found, found_count) != 0) {
        free_found(found, found_count);
        static const char reason[] = "find files by name could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free_found(found, found_count);
    return 0;
}

static int reject_directory(const char *path, size_t length, int finish) {
    /* Piece 255. An earlier try inside a retry returns without exiting.
       Piece 280. Finish 2 writes the reason and lets the other member
       run. An empty set is ready. Lines already kept stay. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "working directory could not change to ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "working directory could not change to ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

int working_directory(
    const struct result_line *lines, size_t count, int show, int finish
) {
    const char *folder;
    size_t folder_length;
    char *folder_copy;
    char *named;
    size_t size;
    size_t length;

    if (count != 1)
        return 0;
    folder = lines[0].text;
    folder_length = lines[0].length;
    folder_copy = copy_span(folder, folder_length);
    if (folder_copy == NULL)
        return reject_directory(folder, folder_length, finish);
    /* Follow the 5-language mainstream rule: `.` keeps the current directory. */
    if (chdir(folder_copy) != 0) {
        free(folder_copy);
        return reject_directory(folder, folder_length, finish);
    }
    free(folder_copy);

    named = NULL;
    size = 64;
    for (;;) {
        char *next = realloc(named, size);
        if (next == NULL) {
            free(named);
            return reject_directory(folder, folder_length, finish);
        }
        named = next;
        if (getcwd(named, size) != NULL)
            break;
        if (errno != ERANGE) {
            free(named);
            return reject_directory(folder, folder_length, finish);
        }
        if (size > ((size_t)-1) / 2) {
            free(named);
            return reject_directory(folder, folder_length, finish);
        }
        size *= 2;
    }
    /* `/` keeps its slash. Every other folder is named without one. */
    length = strlen(named);
    if (length > 1 && named[length - 1] == '/')
        length--;
    /* Piece 240. A call beside other steps changes folder and writes nothing. */
    if (!show) {
        free(named);
        return 0;
    }
    if (write_all(1, named, length) != 0 || write_all(1, "\n", 1) != 0) {
        free(named);
        if (!finish)
            return 1;
        static const char reason[] =
            "working directory could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free(named);
    return 0;
}

static void reject_zone(const char *name, size_t length) {
    static const char prefix[] = "current time could not read the zone ";
    leave_reason_text(prefix, name, length);
}

static void reject_clock(void) {
    static const char reason[] = "current time could not read the clock\n";
    leave_reason(reason, sizeof reason - 1);
}

/* A zone name is one file under the zone list. `.` and `..` stay out. */
static int zone_name_ok(const char *name, size_t length) {
    size_t start = 0;
    if (length == 0 || name[0] == '/' || name[length - 1] == '/'
        || memchr(name, '\n', length) != NULL
        || memchr(name, '\r', length) != NULL
        || memchr(name, '\0', length) != NULL)
        return 0;
    while (start < length) {
        size_t end = start;
        size_t piece;
        while (end < length && name[end] != '/')
            end++;
        piece = end - start;
        if (piece == 0)
            return 0;
        if (piece == 1 && name[start] == '.')
            return 0;
        if (piece == 2 && name[start] == '.' && name[start + 1] == '.')
            return 0;
        if (end == length)
            break;
        start = end + 1;
    }
    return 1;
}

static int zone_is_file(const char *name, size_t length) {
    static const char root[] = "/usr/share/zoneinfo/";
    char *path;
    struct stat info;
    int ok;
    if (!zone_name_ok(name, length))
        return 0;
    path = malloc((sizeof root - 1) + length + 1);
    if (path == NULL)
        return 0;
    memcpy(path, root, sizeof root - 1);
    memcpy(path + (sizeof root - 1), name, length);
    path[(sizeof root - 1) + length] = '\0';
    ok = stat(path, &info) == 0 && S_ISREG(info.st_mode);
    free(path);
    return ok;
}

static void write_seconds(time_t now) {
    char digits[32];
    int wrote = snprintf(digits, sizeof digits, "%lld", (long long)now);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_clock();
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "current time could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

static time_t kept_seconds;
static int kept_seconds_ready;
static char *kept_zone;
static char *kept_formatted;
static size_t kept_formatted_length;

static void keep_zone(const char *name, size_t length) {
    free(kept_zone);
    kept_zone = NULL;
    if (name == NULL || length == 0)
        return;
    kept_zone = malloc(length + 1);
    if (kept_zone == NULL)
        reject_zone(name, length);
    memcpy(kept_zone, name, length);
    kept_zone[length] = '\0';
}

void current_time(const struct result_line *lines, size_t count, int show) {
    const char *name = "";
    size_t length = 0;
    time_t now;
    if (count > 1)
        return;
    if (count == 1) {
        if (lines != NULL) {
            name = lines[0].text;
            length = lines[0].length;
        }
        if (!zone_is_file(name, length))
            reject_zone(name, length);
    }
    now = time(NULL);
    if (now == (time_t)-1)
        reject_clock();
    if (!show) {
        if (count == 1)
            keep_zone(name, length);
        else
            keep_zone(NULL, 0);
        kept_seconds = now;
        kept_seconds_ready = 1;
        return;
    }
    write_seconds(now);
}

static void reject_format(void) {
    static const char reason[] = "format a time could not format the time\n";
    leave_reason(reason, sizeof reason - 1);
}

/* The zone is set only while the line is written, then put back. */
static int use_zone(const char *zone, char **saved, int *changed) {
    const char *old;
    *saved = NULL;
    *changed = 0;
    if (zone == NULL)
        return 0;
    old = getenv("TZ");
    if (old != NULL) {
        *saved = copy_span(old, strlen(old));
        if (*saved == NULL)
            return -1;
    }
    if (setenv("TZ", zone, 1) != 0) {
        free(*saved);
        *saved = NULL;
        return -1;
    }
    tzset();
    *changed = 1;
    return 0;
}

static void restore_zone(char *saved, int changed) {
    if (!changed) {
        free(saved);
        return;
    }
    if (saved != NULL)
        setenv("TZ", saved, 1);
    else
        unsetenv("TZ");
    tzset();
    free(saved);
}

static int format_into(const struct tm *when, const char *format,
                        char **out, size_t *out_length) {
    size_t size = 64;
    char *buf = NULL;
    while (size <= 1048576) {
        char *next = realloc(buf, size);
        size_t wrote;
        if (next == NULL) {
            free(buf);
            return -1;
        }
        buf = next;
        wrote = strftime(buf, size, format, when);
        if (wrote > 0) {
            *out = buf;
            *out_length = wrote;
            return 0;
        }
        if (size > 1048576 / 2)
            break;
        size *= 2;
    }
    free(buf);
    return -1;
}

void format_a_time(
    const struct result_line *lines, size_t count, int show, time_t seconds
) {
    char *format;
    char *saved = NULL;
    int changed = 0;
    struct tm when;
    char *text = NULL;
    size_t text_length = 0;
    char *copy;
    const char *fmt_ptr;
    size_t fmt_len;
    if (count != 1 || lines == NULL)
        reject_format();
    fmt_ptr = lines[0].text;
    fmt_len = lines[0].length;
    if (fmt_len > 0 && fmt_ptr[fmt_len - 1] == '\n')
        fmt_len--;
    if (fmt_len > 0
        && (memchr(fmt_ptr, '\n', fmt_len) != NULL
            || memchr(fmt_ptr, '\0', fmt_len) != NULL))
        reject_format();
    format = NULL;
    if (fmt_len != 0) {
        format = copy_span(fmt_ptr, fmt_len);
        if (format == NULL)
            reject_format();
    }
    if (use_zone(kept_zone, &saved, &changed) != 0) {
        free(format);
        reject_format();
    }
    /* D384. Validate the seconds under the selected zone before an
       empty form succeeds. An empty form still gives an empty line. */
    if (localtime_r(&seconds, &when) == NULL) {
        restore_zone(saved, changed);
        free(format);
        reject_format();
    }
    if (fmt_len == 0) {
        restore_zone(saved, changed);
        free(format);
        free(kept_formatted);
        kept_formatted = NULL;
        kept_formatted_length = 0;
        return;
    }
    if (format_into(&when, format, &text, &text_length) != 0) {
        restore_zone(saved, changed);
        free(format);
        reject_format();
    }
    restore_zone(saved, changed);
    free(format);
    /* Piece 451. Show 0 stores the line and does not write it. */
    if (show && (write_all(1, text, text_length) != 0
                 || write_all(1, "\n", 1) != 0)) {
        free(text);
        static const char reason[] = "format a time could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    copy = malloc(text_length + 1);
    if (copy == NULL) {
        free(text);
        static const char reason[] = "format a time could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    memcpy(copy, text, text_length);
    copy[text_length] = '\0';
    free(kept_formatted);
    kept_formatted = copy;
    kept_formatted_length = text_length;
    free(text);
}

static void reject_split_write(void) {
    static const char reason[] = "split and join lines could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

static void write_piece(const char *text, size_t length) {
    if (write_all(1, length == 0 ? "" : text, length) != 0
        || write_all(1, "\n", 1) != 0)
        reject_split_write();
}

void split_and_join_lines(
    const struct result_line *lines, size_t count, size_t block_count
) {
    if (lines == NULL || block_count == 0 || block_count > count)
        return;
    if (block_count == count) {
        if (count < 2)
            return;
        for (size_t index = 0; index < count; index++)
            write_piece(lines[index].text, lines[index].length);
        return;
    }
    if (block_count + 1 != count || lines[block_count].length == 0)
        return;
    char *block = NULL;
    size_t block_length = 0;
    if (join_lines(lines, block_count, &block, &block_length) != 0)
        reject_split_write();
    const char *delimiter = lines[block_count].text;
    size_t delimiter_length = lines[block_count].length;
    size_t *prefix = NULL;
    if (delimiter_length > (size_t)-1 / sizeof *prefix
        || (prefix = malloc(delimiter_length * sizeof *prefix)) == NULL) {
        free(block);
        reject_split_write();
    }
    prefix[0] = 0;
    for (size_t index = 1, matched = 0; index < delimiter_length; index++) {
        while (matched && delimiter[index] != delimiter[matched])
            matched = prefix[matched - 1];
        if (delimiter[index] == delimiter[matched])
            matched++;
        prefix[index] = matched;
    }
    size_t pos = 0;
    for (;;) {
        size_t found = find_block_linear(
            block, block_length, pos, delimiter, delimiter_length, prefix
        );
        if (found == (size_t)-1) {
            write_piece(block + pos, block_length - pos);
            break;
        }
        write_piece(block + pos, found - pos);
        pos = found + delimiter_length;
    }
    free(prefix);
    free(block);
}

int formatted_line_holds(
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    const char *held = "";
    size_t held_length = 0;
    const char *left;
    size_t left_length;
    const char *right;
    size_t right_length;
    long long left_number = 0;
    long long right_number = 0;
    int order = 0;
    /* Piece 266. Sides 3, 4, and 5 read the kept lines. A line break
       stays between lines. The last stored line break is not part of
       the compare. If that step has not run, the letters stay. Sides
       0, 1, and 2 stay the formatted line. */
    if (side == 3 || side == 4 || side == 5) {
        const char *results_text = "the results";
        size_t results_length = sizeof "the results" - 1;
        if (results_ready) {
            results_text = kept_results != NULL ? kept_results : "";
            results_length = kept_results_length;
            if (results_length > 0 && results_text[results_length - 1] == '\n')
                results_length--;
        }
        if (side == 4) {
            left = literal;
            left_length = literal_length;
            right = results_text;
            right_length = results_length;
        } else if (side == 5) {
            left = results_text;
            left_length = results_length;
            right = results_text;
            right_length = results_length;
        } else {
            left = results_text;
            left_length = results_length;
            right = literal;
            right_length = literal_length;
        }
    } else {
        if (kept_formatted != NULL && kept_formatted_length > 0) {
            held = kept_formatted;
            held_length = kept_formatted_length;
        }
        left = held;
        left_length = held_length;
        right = literal;
        right_length = literal_length;
        if (side == 1) {
            left = literal;
            left_length = literal_length;
            right = held;
            right_length = held_length;
        } else if (side == 2) {
            right = held;
            right_length = held_length;
        }
    }
    if (
        whole_number_text(left, left_length, &left_number)
        && whole_number_text(right, right_length, &right_number)
    ) {
        if (left_number < right_number)
            order = -1;
        else if (left_number > right_number)
            order = 1;
    } else {
        order = order_bytes(left, left_length, right, right_length);
    }
    if (same_word(word, word_length, "equal"))
        return order == 0;
    if (same_word(word, word_length, "not equal"))
        return order != 0;
    if (same_word(word, word_length, "less than"))
        return order < 0;
    if (same_word(word, word_length, "greater than"))
        return order > 0;
    if (same_word(word, word_length, "less than or equal"))
        return order <= 0;
    if (same_word(word, word_length, "greater than or equal"))
        return order >= 0;
    return 0;
}

static int math_fit(__int128 value, long long *out) {
    if (value > 9223372036854775807LL)
        return 0;
    if (value < ((__int128)-9223372036854775807LL) - 1)
        return 0;
    *out = (long long)value;
    return 1;
}

static void reject_math_fixed(const char *reason) {
    write_all(2, reason, strlen(reason));
    exit(1);
}

static void reject_math_text(const char *text, size_t length) {
    static const char prefix[] = "math could not use ";
    write_all(2, prefix, sizeof prefix - 1);
    if (length > 0)
        write_all(2, text, length);
    write_all(2, "\n", 1);
    exit(1);
}

/* The wide product is how a result that does not fit is seen. */
void math_with_clock(
    const struct result_line *lines, size_t count, int clock_on_left
) {
    long long literal;
    long long clock_value;
    long long left;
    long long right;
    long long result = 0;
    const char *word;
    size_t word_length;
    char digits[32];
    int wrote;
    int ready = 0;
    if (count != 2 || lines == NULL || !kept_seconds_ready)
        reject_math_fixed("math could not use the time\n");
    if (!whole_number_text(lines[0].text, lines[0].length, &literal))
        reject_math_text(lines[0].text, lines[0].length);
    if (!math_fit((__int128)kept_seconds, &clock_value))
        reject_math_fixed("math could not fit the result\n");
    if (clock_on_left) {
        left = clock_value;
        right = literal;
    } else {
        left = literal;
        right = clock_value;
    }
    word = lines[1].text;
    word_length = lines[1].length;
    if (same_word(word, word_length, "add"))
        ready = math_fit((__int128)left + (__int128)right, &result);
    else if (same_word(word, word_length, "subtract"))
        ready = math_fit((__int128)left - (__int128)right, &result);
    else if (same_word(word, word_length, "multiply"))
        ready = math_fit((__int128)left * (__int128)right, &result);
    else if (same_word(word, word_length, "divide")) {
        if (right == 0)
            reject_math_fixed("math could not divide by zero\n");
        if (left == (-9223372036854775807LL - 1) && right == -1)
            ready = 0;
        else
            ready = math_fit((__int128)(left / right), &result);
    } else if (same_word(word, word_length, "modulo")) {
        if (right == 0)
            reject_math_fixed("math could not divide by zero\n");
        if (left == (-9223372036854775807LL - 1) && right == -1) {
            result = 0;
            ready = 1;
        } else
            ready = math_fit((__int128)(left % right), &result);
    } else if (same_word(word, word_length, "least")) {
        result = left < right ? left : right;
        ready = 1;
    } else if (same_word(word, word_length, "greatest")) {
        result = left > right ? left : right;
        ready = 1;
    } else
        reject_math_fixed("math could not use the time\n");
    if (!ready)
        reject_math_fixed("math could not fit the result\n");
    wrote = snprintf(digits, sizeof digits, "%lld", result);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_math_fixed("math could not fit the result\n");
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0)
        reject_math_fixed("math could not write the lines\n");
}

/* Two answers. The inner clock math adds one. The next layer takes
   the last one off and may add its own. A third add is refused. */
static long long kept_math_pile[2];
static int kept_math_count;

/* The inner clock math keeps its digits for the outer math. */
static int math_apply(
    long long left, long long right,
    const char *word, size_t word_length, long long *result
) {
    if (same_word(word, word_length, "add"))
        return math_fit((__int128)left + (__int128)right, result);
    if (same_word(word, word_length, "subtract"))
        return math_fit((__int128)left - (__int128)right, result);
    if (same_word(word, word_length, "multiply"))
        return math_fit((__int128)left * (__int128)right, result);
    if (same_word(word, word_length, "divide")) {
        if (right == 0)
            reject_math_fixed("math could not divide by zero\n");
        if (left == (-9223372036854775807LL - 1) && right == -1)
            return 0;
        return math_fit((__int128)(left / right), result);
    }
    if (same_word(word, word_length, "modulo")) {
        if (right == 0)
            reject_math_fixed("math could not divide by zero\n");
        if (left == (-9223372036854775807LL - 1) && right == -1) {
            *result = 0;
            return 1;
        }
        return math_fit((__int128)(left % right), result);
    }
    if (same_word(word, word_length, "least")) {
        *result = left < right ? left : right;
        return 1;
    }
    if (same_word(word, word_length, "greatest")) {
        *result = left > right ? left : right;
        return 1;
    }
    reject_math_fixed("math could not use the time\n");
    return 0;
}

static void math_from_clock(
    const struct result_line *lines, size_t count, int clock_on_left,
    long long clock_value, long long *result
) {
    long long literal;
    long long left;
    long long right;
    if (count != 2 || lines == NULL)
        reject_math_fixed("math could not use the time\n");
    if (!whole_number_text(lines[0].text, lines[0].length, &literal))
        reject_math_text(lines[0].text, lines[0].length);
    if (clock_on_left) {
        left = clock_value;
        right = literal;
    } else {
        left = literal;
        right = clock_value;
    }
    if (!math_apply(left, right, lines[1].text, lines[1].length, result))
        reject_math_fixed("math could not fit the result\n");
}

void math_clock_keep(
    const struct result_line *lines, size_t count, int clock_on_left
) {
    long long clock_value;
    long long result = 0;
    if (!kept_seconds_ready)
        reject_math_fixed("math could not use the time\n");
    if (!math_fit((__int128)kept_seconds, &clock_value))
        reject_math_fixed("math could not fit the result\n");
    if (kept_math_count >= 2)
        reject_math_fixed("math could not use the time\n");
    math_from_clock(lines, count, clock_on_left, clock_value, &result);
    kept_math_pile[kept_math_count] = result;
    kept_math_count += 1;
}

void math_with_kept(
    const struct result_line *lines, size_t count, int clock_on_left,
    int keep_result
) {
    long long clock_value;
    long long result = 0;
    char digits[32];
    int wrote;
    if (kept_math_count < 1)
        reject_math_fixed("math could not use the time\n");
    if (keep_result != 0 && keep_result != 1)
        reject_math_fixed("math could not use the time\n");
    kept_math_count -= 1;
    clock_value = kept_math_pile[kept_math_count];
    math_from_clock(lines, count, clock_on_left, clock_value, &result);
    if (keep_result) {
        if (kept_math_count >= 2)
            reject_math_fixed("math could not use the time\n");
        kept_math_pile[kept_math_count] = result;
        kept_math_count += 1;
        return;
    }
    wrote = snprintf(digits, sizeof digits, "%lld", result);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_math_fixed("math could not fit the result\n");
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0)
        reject_math_fixed("math could not write the lines\n");
}

static int reject_list(const char *path, size_t length, int finish) {
    /* Piece 292. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "list a directory could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        if (length > 0)
            write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "list a directory could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    if (length > 0)
        write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

int list_a_directory(
    const struct result_line *lines, size_t count, int finish
) {
    char *folder_copy;
    struct stat info;
    DIR *dir;
    struct found_file *found = NULL;
    size_t found_count = 0;
    if (count != 1 || lines == NULL)
        return 0;
    folder_copy = copy_span(lines[0].text, lines[0].length);
    if (folder_copy == NULL)
        return reject_list(lines[0].text, lines[0].length, finish);
    if (stat(folder_copy, &info) != 0 || !S_ISDIR(info.st_mode)) {
        free(folder_copy);
        return reject_list(lines[0].text, lines[0].length, finish);
    }
    dir = opendir(folder_copy);
    free(folder_copy);
    if (dir == NULL)
        return reject_list(lines[0].text, lines[0].length, finish);
    for (;;) {
        const char *name;
        size_t name_length;
        char *copy;
        struct found_file *next;
        struct dirent *entry;
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL) {
            if (errno != 0) {
                closedir(dir);
                free_found(found, found_count);
                return reject_list(lines[0].text, lines[0].length, finish);
            }
            break;
        }
        name = entry->d_name;
        if (name[0] == '.' && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0')))
            continue;
        name_length = strlen(name);
        if (memchr(name, '\n', name_length) != NULL) {
            closedir(dir);
            free_found(found, found_count);
            return reject_list(lines[0].text, lines[0].length, finish);
        }
        copy = copy_span(name, name_length);
        if (copy == NULL) {
            closedir(dir);
            free_found(found, found_count);
            return reject_list(lines[0].text, lines[0].length, finish);
        }
        next = realloc(found, (found_count + 1) * sizeof *found);
        if (next == NULL) {
            free(copy);
            closedir(dir);
            free_found(found, found_count);
            return reject_list(lines[0].text, lines[0].length, finish);
        }
        found = next;
        found[found_count].path = copy;
        found[found_count].length = name_length;
        found_count++;
    }
    closedir(dir);
    if (found_count > 1)
        qsort(found, found_count, sizeof *found, found_order);
    /* Piece 292. Finish 2 keeps the later command's line. The names
       stay off the screen and are not kept. */
    if (finish == 2) {
        free_found(found, found_count);
        return 0;
    }
    for (size_t index = 0; index < found_count; index++) {
        if (write_all(1, found[index].path, found[index].length) != 0
            || write_all(1, "\n", 1) != 0) {
            free_found(found, found_count);
            static const char reason[] = "list a directory could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
    }
    if (keep_found_lines(found, found_count) != 0) {
        free_found(found, found_count);
        static const char reason[] = "list a directory could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free_found(found, found_count);
    return 0;
}

void count_lines(const struct result_line *words, size_t count) {
    const char *output = kept_output == NULL ? "" : kept_output;
    unsigned long long total = 0;
    size_t start = 0;
    char digits[32];
    int wrote;
    while (start < kept_output_length) {
        size_t end = start;
        size_t length;
        int match = 0;
        while (end < kept_output_length && output[end] != '\n')
            end++;
        length = end - start;
        for (size_t index = 0; index < count; index++) {
            if (line_contains(
                    output + start, length,
                    words[index].text, words[index].length))
                match = 1;
        }
        if (match)
            total++;
        start = end + (end < kept_output_length ? 1 : 0);
    }
    wrote = snprintf(digits, sizeof digits, "%llu", total);
    if (wrote < 1 || (size_t)wrote >= sizeof digits) {
        static const char reason[] = "count could not fit the result\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    memcpy(kept_count, digits, (size_t)wrote);
    kept_count[(size_t)wrote] = '\0';
    kept_count_length = (size_t)wrote;
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "count could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

int count_line_holds(
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    const char *left = kept_count;
    size_t left_length = kept_count_length;
    const char *right = literal;
    size_t right_length = literal_length;
    long long left_number = 0;
    long long right_number = 0;
    int order = 0;
    if (side == 1) {
        left = literal;
        left_length = literal_length;
        right = kept_count;
        right_length = kept_count_length;
    } else if (side == 2) {
        right = kept_count;
        right_length = left_length;
    }
    if (
        whole_number_text(left, left_length, &left_number)
        && whole_number_text(right, right_length, &right_number)
    ) {
        if (left_number < right_number)
            order = -1;
        else if (left_number > right_number)
            order = 1;
    } else {
        order = order_bytes(left, left_length, right, right_length);
    }
    if (same_word(word, word_length, "equal"))
        return order == 0;
    if (same_word(word, word_length, "not equal"))
        return order != 0;
    if (same_word(word, word_length, "less than"))
        return order < 0;
    if (same_word(word, word_length, "greater than"))
        return order > 0;
    if (same_word(word, word_length, "less than or equal"))
        return order <= 0;
    if (same_word(word, word_length, "greater than or equal"))
        return order >= 0;
    return 0;
}

/* Piece 419. matching lines is how many lines the search just kept.
   No match is 0. The letters are not compared. */
int matching_lines_holds(
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    char digits[32];
    size_t lines = 0;
    size_t index = 0;
    int written;
    const char *left;
    size_t left_length;
    const char *right = literal;
    size_t right_length = literal_length;
    long long left_number = 0;
    long long right_number = 0;
    int order = 0;
    if (kept_matches != NULL) {
        while (index < kept_matches_length) {
            if (kept_matches[index] == '\n')
                lines++;
            index++;
        }
    }
    written = snprintf(digits, sizeof digits, "%zu", lines);
    if (written < 0 || (size_t)written >= sizeof digits) {
        digits[0] = '0';
        digits[1] = '\0';
        written = 1;
    }
    left = digits;
    left_length = (size_t)written;
    if (side == 1) {
        left = literal;
        left_length = literal_length;
        right = digits;
        right_length = (size_t)written;
    }
    if (
        whole_number_text(left, left_length, &left_number)
        && whole_number_text(right, right_length, &right_number)
    ) {
        if (left_number < right_number)
            order = -1;
        else if (left_number > right_number)
            order = 1;
    } else {
        order = order_bytes(left, left_length, right, right_length);
    }
    if (same_word(word, word_length, "equal"))
        return order == 0;
    if (same_word(word, word_length, "not equal"))
        return order != 0;
    if (same_word(word, word_length, "less than"))
        return order < 0;
    if (same_word(word, word_length, "greater than"))
        return order > 0;
    if (same_word(word, word_length, "less than or equal"))
        return order <= 0;
    if (same_word(word, word_length, "greater than or equal"))
        return order >= 0;
    return 0;
}

static int reject_wait(const char *text, size_t length, int finish) {
    /* Piece 355. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    static const char prefix[] = "wait could not pause for ";
    if (!finish)
        return 1;
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, text, length);
    write_all(2, "\n", 1);
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

/* Pause for one positive number of seconds. The program writes nothing.
   A pause beside other steps keeps nothing. */
int wait_seconds(const struct result_line *lines, size_t count, int finish) {
    const char *text;
    size_t length;
    size_t start;
    size_t end;
    size_t i;
    uint64_t whole = 0;
    long nanos = 0;
    int fraction = 0;
    int nonzero_fraction = 0;
    struct timespec left;

    if (count != 1)
        return 0;
    text = lines[0].text;
    length = lines[0].length;
    if (length > 0 && text != NULL && text[length - 1] == '\n')
        length--;
    start = 0;
    end = length;
    i = start;
    if (i == end || text[i] < '0' || text[i] > '9')
        return reject_wait(text, length, finish);
    while (i < end && text[i] >= '0' && text[i] <= '9') {
        unsigned digit = (unsigned)(text[i++] - '0');
        if (whole > ((uint64_t)INT64_MAX - digit) / 10)
            return reject_wait(text, length, finish);
        whole = whole * 10 + digit;
    }
    if (i < end && text[i] == '.') {
        int places = 0;
        i++;
        if (i == end || text[i] < '0' || text[i] > '9')
            return reject_wait(text, length, finish);
        while (i < end && text[i] >= '0' && text[i] <= '9') {
            int digit = text[i++] - '0';
            if (digit)
                nonzero_fraction = 1;
            if (places < 9) {
                nanos = nanos * 10 + digit;
                places++;
            }
        }
        while (places++ < 9)
            nanos *= 10;
        fraction = 1;
    }
    if (i != end || (whole == 0 && !nonzero_fraction)
        || (whole == (uint64_t)INT64_MAX && nonzero_fraction))
        return reject_wait(text, length, finish);
    if (fraction && nonzero_fraction && nanos == 0)
        nanos = 1;
    left.tv_sec = (time_t)whole;
    left.tv_nsec = nanos;
    while (nanosleep(&left, &left) != 0) {
        if (errno != EINTR)
            return reject_wait(text, length, finish);
    }
    return 0;
}

static unsigned int rot_right(unsigned int value, unsigned int count) {
    return (value >> count) | (value << (32 - count));
}

static void hash_block(unsigned int state[8], const unsigned char block[64]) {
    static const unsigned int round_key[64] = {
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5,
        0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
        0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
        0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
        0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
        0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7,
        0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
        0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
        0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3,
        0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5,
        0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
        0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
        0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
    };
    unsigned int words[64];
    unsigned int index;
    unsigned int a;
    unsigned int b;
    unsigned int c;
    unsigned int d;
    unsigned int e;
    unsigned int f;
    unsigned int g;
    unsigned int h;
    for (index = 0; index < 16; index++) {
        words[index] =
            ((unsigned int)block[index * 4] << 24)
            | ((unsigned int)block[index * 4 + 1] << 16)
            | ((unsigned int)block[index * 4 + 2] << 8)
            | (unsigned int)block[index * 4 + 3];
    }
    for (index = 16; index < 64; index++) {
        unsigned int small = rot_right(words[index - 15], 7)
            ^ rot_right(words[index - 15], 18)
            ^ (words[index - 15] >> 3);
        unsigned int large = rot_right(words[index - 2], 17)
            ^ rot_right(words[index - 2], 19)
            ^ (words[index - 2] >> 10);
        words[index] = words[index - 16] + small + words[index - 7] + large;
    }
    a = state[0];
    b = state[1];
    c = state[2];
    d = state[3];
    e = state[4];
    f = state[5];
    g = state[6];
    h = state[7];
    for (index = 0; index < 64; index++) {
        unsigned int large = rot_right(e, 6) ^ rot_right(e, 11) ^ rot_right(e, 25);
        unsigned int choose = (e & f) ^ (~e & g);
        unsigned int first = h + large + choose + round_key[index] + words[index];
        unsigned int small = rot_right(a, 2) ^ rot_right(a, 13) ^ rot_right(a, 22);
        unsigned int majority = (a & b) ^ (a & c) ^ (b & c);
        unsigned int second = small + majority;
        h = g;
        g = f;
        f = e;
        e = d + first;
        d = c;
        c = b;
        b = a;
        a = first + second;
    }
    state[0] += a;
    state[1] += b;
    state[2] += c;
    state[3] += d;
    state[4] += e;
    state[5] += f;
    state[6] += g;
    state[7] += h;
}

static int reject_hash(const char *path, size_t length, int finish) {
    /* Piece 298. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "hash could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "hash could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

/* SHA-256 of every byte in the file, as 64 lowercase hex digits. */
int hash_file(const struct result_line *lines, size_t count, int show, int finish) {
    const char *text;
    size_t length;
    char *path;
    int fd;
    struct stat info;
    unsigned int state[8];
    unsigned char block[64];
    size_t filled = 0;
    unsigned long long total = 0;
    unsigned long long bits;
    unsigned char digest[32];
    char out[65];
    static const char digits[] = "0123456789abcdef";
    int index;

    if (count != 1)
        return 0;
    text = lines[0].text;
    length = lines[0].length;
    path = copy_span(text, length);
    if (path == NULL)
        return reject_hash(text, length, finish);
    fd = open(path, O_RDONLY | O_NONBLOCK);
    free(path);
    if (fd < 0)
        return reject_hash(text, length, finish);
    if (fstat(fd, &info) != 0 || !S_ISREG(info.st_mode)) {
        close(fd);
        return reject_hash(text, length, finish);
    }
    state[0] = 0x6a09e667;
    state[1] = 0xbb67ae85;
    state[2] = 0x3c6ef372;
    state[3] = 0xa54ff53a;
    state[4] = 0x510e527f;
    state[5] = 0x9b05688c;
    state[6] = 0x1f83d9ab;
    state[7] = 0x5be0cd19;
    for (;;) {
        ssize_t got = read(fd, block + filled, sizeof block - filled);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            return reject_hash(text, length, finish);
        }
        if (got == 0)
            break;
        if ((unsigned long long)got > ~total) {
            close(fd);
            return reject_hash(text, length, finish);
        }
        total += (unsigned long long)got;
        filled += (size_t)got;
        if (filled == sizeof block) {
            hash_block(state, block);
            filled = 0;
        }
    }
    close(fd);
    if (total > (~(unsigned long long)0) / 8)
        return reject_hash(text, length, finish);
    bits = total * 8;
    block[filled++] = 0x80;
    if (filled > 56) {
        while (filled < 64)
            block[filled++] = 0;
        hash_block(state, block);
        filled = 0;
    }
    while (filled < 56)
        block[filled++] = 0;
    for (index = 7; index >= 0; index--)
        block[filled++] = (unsigned char)(bits >> (index * 8));
    hash_block(state, block);
    for (index = 0; index < 8; index++) {
        digest[index * 4] = (unsigned char)(state[index] >> 24);
        digest[index * 4 + 1] = (unsigned char)(state[index] >> 16);
        digest[index * 4 + 2] = (unsigned char)(state[index] >> 8);
        digest[index * 4 + 3] = (unsigned char)state[index];
    }
    for (index = 0; index < 32; index++) {
        out[index * 2] = digits[digest[index] >> 4];
        out[index * 2 + 1] = digits[digest[index] & 0x0f];
    }
    out[64] = '\n';
    /* Piece 298. Finish 2 keeps the later command's line. The digest
       stays off the screen and is not kept. */
    if (finish == 2)
        return 0;
    if (show == 0) {
        char *next = malloc(66);
        if (next == NULL) {
            static const char reason[] = "hash could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
        memcpy(next, out, 65);
        next[65] = '\0';
        free(kept_hash);
        kept_hash = next;
        kept_hash_length = 65;
        return 0;
    }
    if (write_all(1, out, 65) != 0) {
        static const char reason[] = "hash could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    return 0;
}

static int fill_random(unsigned char *bytes, size_t count) {
    int fd = open("/dev/urandom", O_RDONLY);
    size_t filled = 0;
    if (fd < 0)
        return -1;
    while (filled < count) {
        ssize_t got = read(fd, bytes + filled, count - filled);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            return -1;
        }
        if (got == 0) {
            close(fd);
            return -1;
        }
        filled += (size_t)got;
    }
    close(fd);
    return 0;
}

static void reject_draw(const char *name) {
    static const char prefix[] = " could not draw a number\n";
    write_all(2, name, strlen(name));
    write_all(2, prefix, sizeof prefix - 1);
    exit(1);
}

static int parse_positive_i64(const char *text, long long *out) {
    const char *p = text;
    char *stopped = NULL;
    unsigned long long val;
    if (*p == '\0')
        return -1;
    for (; *p != '\0'; p++) {
        if (*p < '0' || *p > '9')
            return -1;
    }
    errno = 0;
    val = strtoull(text, &stopped, 10);
    if (stopped == NULL || *stopped != '\0' || errno == ERANGE
        || val < 1 || val > (unsigned long long)LLONG_MAX)
        return -1;
    *out = (long long)val;
    return 0;
}

/* One whole number from zero up to, and not including, the limit. */
void random_number(const struct result_line *lines, size_t count) {
    const char *text;
    size_t length;
    char *copy;
    long long limit;
    unsigned long long span;
    unsigned long long limit_u;
    unsigned long long draw;
    char digits[32];
    int wrote;

    if (count != 1)
        return;
    text = lines[0].text;
    length = lines[0].length;
    length = role_length(text, length);
    copy = length ? copy_span(text, length) : NULL;
    if (copy == NULL)
        reject_draw("random number");
    if (parse_positive_i64(copy, &limit) != 0) {
        free(copy);
        reject_draw("random number");
    }
    free(copy);
    limit_u = (unsigned long long)limit;
    span = (~(unsigned long long)0 / limit_u) * limit_u;
    for (;;) {
        unsigned char bytes[8];
        int index;
        if (fill_random(bytes, sizeof bytes) != 0)
            reject_draw("random number");
        draw = 0;
        for (index = 0; index < 8; index++)
            draw = (draw << 8) | bytes[index];
        if (draw < span)
            break;
    }
    wrote = snprintf(digits, sizeof digits, "%llu", draw % limit_u);
    if (wrote < 1 || (size_t)wrote >= sizeof digits) {
        static const char reason[] = "random number could not fit the result\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "random number could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

static int reject_token(const char *text, size_t length, int finish) {
    /* Piece 358. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    static const char prefix[] = "random token could not draw ";
    if (!finish)
        return 1;
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, text, length);
    write_all(2, "\n", 1);
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

static int reject_token_fixed(const char *reason, int finish) {
    if (!finish)
        return 1;
    write_all(2, reason, strlen(reason));
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

static int utf8_size(const unsigned char *bytes, size_t length) {
    unsigned char first;
    int size;
    int index;
    if (length == 0)
        return -1;
    first = bytes[0];
    if (first < 0x80)
        return 1;
    if (first >= 0xc2 && first <= 0xdf)
        size = 2;
    else if ((first & 0xf0) == 0xe0)
        size = 3;
    else if (first >= 0xf0 && first <= 0xf4)
        size = 4;
    else
        return -1;
    if ((size_t)size > length)
        return -1;
    for (index = 1; index < size; index++) {
        if ((bytes[index] & 0xc0) != 0x80)
            return -1;
    }
    if (size == 3 && ((first == 0xe0 && bytes[1] < 0xa0)
        || (first == 0xed && bytes[1] >= 0xa0)))
        return -1;
    if (size == 4 && ((first == 0xf0 && bytes[1] < 0x90)
        || (first == 0xf4 && bytes[1] >= 0x90)))
        return -1;
    return size;
}

/* The token is that many letters, each drawn from the alphabet.
   A draw beside other steps keeps nothing. */
int random_token(const struct result_line *lines, size_t count, int finish) {
    const char *count_text;
    size_t count_length;
    const unsigned char *alphabet;
    size_t alphabet_length;
    char *copy;
    long long how_many;
    size_t letters = 0;
    size_t offset = 0;
    size_t *positions = NULL;
    char *out;
    size_t used = 0;
    size_t draw_index;

    if (count != 2)
        return 0;
    count_text = lines[0].text;
    count_length = lines[0].length;
    alphabet = (const unsigned char *)lines[1].text;
    alphabet_length = role_length(lines[1].text, lines[1].length);
    if (memchr(alphabet, '\n', alphabet_length) != NULL
        || memchr(alphabet, '\0', alphabet_length) != NULL)
        return reject_token_fixed("random token could not read the alphabet\n", finish);
    copy = role_length(count_text, count_length)
        ? copy_span(count_text, role_length(count_text, count_length)) : NULL;
    if (copy == NULL)
        return reject_token(count_text, count_length, finish);
    if (parse_positive_i64(copy, &how_many) != 0) {
        free(copy);
        return reject_token(count_text, count_length, finish);
    }
    free(copy);
    if (how_many > 1048576)
        return reject_token(count_text, count_length, finish);
    offset = 0;
    while (offset < alphabet_length) {
        int size = utf8_size(alphabet + offset, alphabet_length - offset);
        if (size < 1)
            return reject_token_fixed(
                "random token could not read the alphabet\n", finish
            );
        letters++;
        offset += (size_t)size;
    }
    if (letters == 0)
        return reject_token(count_text, count_length, finish);
    if (letters != alphabet_length) {
        size_t index = 0;
        if (letters > (size_t)-1 / sizeof *positions)
            return reject_token(count_text, count_length, finish);
        positions = malloc(letters * sizeof *positions);
        if (positions == NULL)
            return reject_token(count_text, count_length, finish);
        for (offset = 0; offset < alphabet_length; index++) {
            positions[index] = offset;
            offset += (size_t)utf8_size(alphabet + offset, alphabet_length - offset);
        }
    }
    out = malloc((size_t)how_many * 4);
    if (out == NULL) {
        free(positions);
        return reject_token(count_text, count_length, finish);
    }
    for (draw_index = 0; draw_index < (size_t)how_many; draw_index++) {
        unsigned long long span =
            (~(unsigned long long)0 / letters) * letters;
        unsigned long long draw;
        size_t chosen;
        size_t cursor;
        int size;
        for (;;) {
            unsigned char bytes[8];
            int index;
            if (fill_random(bytes, sizeof bytes) != 0) {
                free(positions);
                free(out);
                return reject_token(count_text, count_length, finish);
            }
            draw = 0;
            for (index = 0; index < 8; index++)
                draw = (draw << 8) | bytes[index];
            if (draw < span)
                break;
        }
        chosen = (size_t)(draw % letters);
        cursor = positions == NULL ? chosen : positions[chosen];
        size = utf8_size(alphabet + cursor, alphabet_length - cursor);
        memcpy(out + used, alphabet + cursor, (size_t)size);
        used += (size_t)size;
    }
    free(positions);
    /* Piece 358. Finish 2 keeps the later command's line.
       The token stays off the screen and is not kept. */
    if (finish == 2) {
        free(out);
        return 0;
    }
    if (write_all(1, out, used) != 0 || write_all(1, "\n", 1) != 0) {
        free(out);
        return reject_token_fixed(
            "random token could not write the lines\n", finish
        );
    }
    free(out);
    return 0;
}

static void reject_written_time(const char *text, size_t length) {
    static const char prefix[] = "read a written time could not read ";
    if (length == 0)
        text = NULL;
    leave_reason_text(prefix, text, length);
}

static int take_digits(const char *text, int width, int *out) {
    int value = 0;
    int index;
    for (index = 0; index < width; index++) {
        if (text[index] < '0' || text[index] > '9')
            return -1;
        value = value * 10 + (text[index] - '0');
    }
    *out = value;
    return 0;
}

static int real_day(int year, int month, int day) {
    static const int length[] = {0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int leap;
    if (month < 1 || month > 12 || day < 1)
        return 0;
    leap = (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0);
    if (month == 2 && leap)
        return day <= 29;
    return day <= length[month];
}

/* Unix seconds ignore leap seconds. The count is days from 1970-01-01 UTC. */
static int utc_seconds(int year, int month, int day, int hour, int minute,
                        int second, long long *out) {
    long long y = (long long)year;
    unsigned int m = (unsigned int)month;
    unsigned int d = (unsigned int)day;
    long long era;
    unsigned int yoe;
    unsigned int doy;
    unsigned int doe;
    long long days;
    y -= m <= 2;
    era = (y >= 0 ? y : y - 399) / 400;
    yoe = (unsigned int)(y - era * 400);
    doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    days = era * 146097 + (long long)doe - 719468;
    *out = days * 86400 + (long long)hour * 3600 + (long long)minute * 60 + second;
    return 0;
}

/* One written time, as seconds since 1970-01-01 00:00:00 UTC.
   0 means the text is one time. -1 means it is not. Does not exit. */
static int parse_written_time(const char *text, size_t length, long long *out) {
    int year;
    int month;
    int day;
    int hour = 0;
    int minute = 0;
    int second = 0;
    if (text == NULL || out == NULL)
        return -1;
    if (length != 10 && length != 16 && length != 19)
        return -1;
    if (text[4] != '-' || text[7] != '-')
        return -1;
    if (take_digits(text, 4, &year) != 0
        || take_digits(text + 5, 2, &month) != 0
        || take_digits(text + 8, 2, &day) != 0)
        return -1;
    if (length != 10) {
        if (text[10] != ' ' || text[13] != ':')
            return -1;
        if (take_digits(text + 11, 2, &hour) != 0
            || take_digits(text + 14, 2, &minute) != 0)
            return -1;
        if (length == 19) {
            if (text[16] != ':' || take_digits(text + 17, 2, &second) != 0)
                return -1;
        }
    }
    if (!real_day(year, month, day) || hour > 23 || minute > 59 || second > 59)
        return -1;
    return utc_seconds(year, month, day, hour, minute, second, out);
}

/* A written date, as seconds since 1970-01-01 00:00:00 UTC. */
void read_written_time(const struct result_line *lines, size_t count, int show) {
    const char *text;
    size_t length;
    long long seconds;
    char digits[32];
    int wrote;

    if (count != 1 || lines == NULL)
        return;
    text = lines[0].text;
    length = lines[0].length;
    if (parse_written_time(text, length, &seconds) != 0)
        reject_written_time(text, length);
    /* A quiet read keeps the seconds and writes nothing. Show 3 also names UTC. */
    if (!show || show == 3) {
        if (show == 3)
            keep_zone("UTC", 3);
        kept_seconds = (time_t)seconds;
        kept_seconds_ready = 1;
        return;
    }
    wrote = snprintf(digits, sizeof digits, "%lld", seconds);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_written_time(text, length);
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "read a written time could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

static void reject_change_use(const char *text, size_t length) {
    static const char prefix[] = "change a time could not use ";
    if (length == 0)
        text = NULL;
    leave_reason_text(prefix, text, length);
}

static void reject_change_fit(void) {
    static const char reason[] = "change a time could not fit the result\n";
    leave_reason(reason, sizeof reason - 1);
}

static int span_factor(const char *unit, size_t length, long long *factor) {
    if (same_word(unit, length, "second") || same_word(unit, length, "seconds")) {
        *factor = 1;
        return 1;
    }
    if (same_word(unit, length, "minute") || same_word(unit, length, "minutes")) {
        *factor = 60;
        return 1;
    }
    if (same_word(unit, length, "hour") || same_word(unit, length, "hours")) {
        *factor = 3600;
        return 1;
    }
    if (same_word(unit, length, "day") || same_word(unit, length, "days")) {
        *factor = 86400;
        return 1;
    }
    if (same_word(unit, length, "week") || same_word(unit, length, "weeks")) {
        *factor = 604800;
        return 1;
    }
    return 0;
}

/* A time change requires a positive span. Age and size allow zero. */
static int checked_span(const char *text, size_t length, int size, __int128 *out) {
    size_t split = 0;
    long long amount, factor;
    while (split < length && text[split] >= '0' && text[split] <= '9')
        split++;
    if (!split || split >= length || text[split] != ' '
        || !whole_number_text(text, split, &amount))
        return 0;
    const char *unit = text + split + 1;
    size_t len = length - split - 1;
    if (!size) {
        if (!span_factor(unit, len, &factor))
            return 0;
    } else if (same_word(unit, len, "bytes"))
        factor = 1;
    else if (same_word(unit, len, "KB"))
        factor = 1024;
    else if (same_word(unit, len, "MB"))
        factor = 1024 * 1024;
    else if (same_word(unit, len, "GB"))
        factor = 1024 * 1024 * 1024;
    else
        return 0;
    *out = (__int128)amount * factor;
    return 1;
}

/* Age and size also need the span itself inside the signed 64-bit range. */
static int checked_span_fits(const char *text, size_t length, int size, __int128 *out) {
    return checked_span(text, length, size, out) && *out <= INT64_MAX;
}

/* A valid span stays valid when its seconds exceed the signed 64-bit range;
   the caller then reports that the result does not fit. */
static int span_seconds(const char *text, size_t length, __int128 *out) {
    return checked_span(text, length, 0, out) && *out > 0;
}

/* A count of seconds, moved earlier or later by a span. */
void change_a_time(const struct result_line *lines, size_t count, int show) {
    long long moment;
    __int128 span;
    long long result = 0;
    char digits[32];
    int wrote;
    /* Two lines are the word and the span. The time is the seconds an earlier step kept. */
    if (count == 2 && lines != NULL && kept_seconds_ready) {
        if (!same_word(lines[0].text, lines[0].length, "add")
            && !same_word(lines[0].text, lines[0].length, "subtract"))
            return;
        if (!math_fit((__int128)kept_seconds, &moment))
            reject_change_fit();
        if (!span_seconds(lines[1].text, lines[1].length, &span))
            reject_change_use(lines[1].text, lines[1].length);
        if (span > INT64_MAX)
            reject_change_fit();
        if (same_word(lines[0].text, lines[0].length, "add")) {
            if (!math_fit((__int128)moment + span, &result))
                reject_change_fit();
        } else if (!math_fit((__int128)moment - span, &result)) {
            reject_change_fit();
        }
        /* This pair keeps the seconds in UTC and writes nothing. */
        if (show == 2) {
            keep_zone("UTC", 3);
            kept_seconds = (time_t)result;
            kept_seconds_ready = 1;
            return;
        }
        /* A quiet change keeps the seconds and writes nothing. */
        if (!show) {
            kept_seconds = (time_t)result;
            kept_seconds_ready = 1;
            return;
        }
        wrote = snprintf(digits, sizeof digits, "%lld", result);
        if (wrote < 1 || (size_t)wrote >= sizeof digits)
            reject_change_fit();
        if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
            static const char reason[] = "change a time could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
        return;
    }
    if (count != 3 || lines == NULL)
        return;
    if (!same_word(lines[1].text, lines[1].length, "add")
        && !same_word(lines[1].text, lines[1].length, "subtract"))
        return;
    if (!whole_number_text(lines[0].text, lines[0].length, &moment))
        reject_change_use(lines[0].text, lines[0].length);
    if (!span_seconds(lines[2].text, lines[2].length, &span))
        reject_change_use(lines[2].text, lines[2].length);
    if (span > INT64_MAX)
        reject_change_fit();
    if (same_word(lines[1].text, lines[1].length, "add")) {
        if (!math_fit((__int128)moment + span, &result))
            reject_change_fit();
    } else if (!math_fit((__int128)moment - span, &result)) {
        reject_change_fit();
    }
    /* This pair keeps the seconds in UTC and writes nothing. */
    if (show == 2) {
        keep_zone("UTC", 3);
        kept_seconds = (time_t)result;
        kept_seconds_ready = 1;
        return;
    }
    /* A quiet change keeps the seconds and writes nothing. */
    if (!show) {
        kept_seconds = (time_t)result;
        kept_seconds_ready = 1;
        return;
    }
    wrote = snprintf(digits, sizeof digits, "%lld", result);
    if (wrote < 1 || (size_t)wrote >= sizeof digits)
        reject_change_fit();
    if (write_all(1, digits, (size_t)wrote) != 0 || write_all(1, "\n", 1) != 0) {
        static const char reason[] = "change a time could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

