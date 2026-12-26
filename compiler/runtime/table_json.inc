static int reject_table_read(const char *path, size_t length, int finish) {
    /* Piece 301. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "read a table could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "read a table could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static void reject_table_write(void) {
    static const char reason[] = "read a table could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

/* Return a borrowed span unless a quoted field needs decoding.
   In that case the caller frees *decoded after consuming the span. */
static int table_next_cell(
    const char *text, size_t length, size_t *cursor,
    const char **cell, size_t *cell_length, char **decoded
) {
    size_t at = *cursor;
    *decoded = NULL;
    if (text == NULL || at > length)
        return 0;
    size_t start;
    size_t end;
    int escaped = 0;
    if (at < length && text[at] == '"') {
        at += 1;
        start = at;
        while (at < length) {
            if (text[at] == '"' && at + 1 < length && text[at + 1] == '"') {
                escaped = 1;
                at += 2;
                continue;
            }
            if (text[at] == '"' && (at + 1 == length || text[at + 1] == ','))
                break;
            at += 1;
        }
        end = at;
        if (at < length && text[at] == '"')
            at += 1;
    } else {
        start = at;
        while (at < length && text[at] != ',')
            at += 1;
        end = at;
    }
    *cell = text + start;
    *cell_length = end - start;
    if (escaped) {
        size_t used = 0;
        char *buf = malloc(end - start);
        if (buf == NULL)
            reject_table_write();
        for (size_t i = start; i < end; i++) {
            buf[used++] = text[i];
            if (text[i] == '"' && i + 1 < end && text[i + 1] == '"')
                i++;
        }
        *cell = *decoded = buf;
        *cell_length = used;
    }
    *cursor = at < length && text[at] == ',' ? at + 1 : length + 1;
    return 1;
}

static int table_cell(
    const char *text, size_t length, size_t wanted,
    const char **cell, size_t *cell_length, char **decoded
) {
    size_t cursor = 0;
    for (size_t index = 0; index <= wanted; index++) {
        if (!table_next_cell(text, length, &cursor, cell, cell_length, decoded))
            return 0;
        if (index == wanted)
            return 1;
        free(*decoded);
    }
    return 0;
}

static char *kept_table_header;
static size_t kept_table_header_len;
static size_t kept_table_header_id;
static size_t next_table_header_id;
static size_t fresh_table_header_id(void) {
    if (next_table_header_id == SIZE_MAX)
        abort();
    return ++next_table_header_id;
}
static char *staged_table_header;
static size_t staged_table_header_len;
static size_t staged_table_header_id;
static size_t named_header_cache_id;
static char *named_name_cache;
static size_t named_name_cache_len;
static size_t named_index_cache;

static void drop_staged_table_header(void) {
    free(staged_table_header);
    staged_table_header = NULL;
    staged_table_header_len = 0;
    staged_table_header_id = 0;
}

static void commit_staged_table_header(void) {
    if (staged_table_header == NULL)
        return;
    free(kept_table_header);
    kept_table_header = staged_table_header;
    kept_table_header_len = staged_table_header_len;
    kept_table_header_id = staged_table_header_id;
    staged_table_header = NULL;
    staged_table_header_len = 0;
    staged_table_header_id = 0;
}

/* The column form: the cell of this row under this column name.
   A missing column, a short row, and an empty cell come back empty. */
int read_table_named_cell(
    const char *row, size_t row_len, const char *name, size_t name_len,
    const char **cell, size_t *cell_len, char **decoded
) {
    size_t index = 0;
    size_t cursor = 0;
    *decoded = NULL;
    *cell = "";
    *cell_len = 0;
    if (kept_table_header == NULL || row == NULL)
        return 0;
    if (named_name_cache != NULL && named_header_cache_id == kept_table_header_id
        && named_name_cache_len == name_len
        && (name_len == 0 || memcmp(named_name_cache, name, name_len) == 0)) {
        if (named_index_cache != SIZE_MAX
            && !table_cell(row, row_len, named_index_cache, cell, cell_len, decoded)) {
            *cell = "";
            *cell_len = 0;
        }
        return 0;
    }
    free(named_name_cache);
    named_name_cache = malloc(name_len + 1);
    if (named_name_cache == NULL)
        reject_table_write();
    memcpy(named_name_cache, name, name_len);
    named_header_cache_id = kept_table_header_id;
    named_name_cache_len = name_len;
    named_index_cache = SIZE_MAX;
    for (;;) {
        const char *head = NULL;
        size_t head_len = 0;
        char *key;
        if (!table_next_cell(
                kept_table_header, kept_table_header_len, &cursor, &head, &head_len, &key
            ))
            return 0;
        if (head_len == name_len
            && (name_len == 0 || memcmp(head, name, name_len) == 0)) {
            free(key);
            named_index_cache = index;
            if (!table_cell(row, row_len, index, cell, cell_len, decoded)) {
                *cell = "";
                *cell_len = 0;
            }
            return 0;
        }
        free(key);
        index += 1;
    }
}

static size_t table_row_length(const char *data, size_t start, size_t end, size_t length) {
    if (end < length && end > start && data[end - 1] == '\r')
        end--;
    return end - start;
}

static int append_table_input(
    char **data, size_t *length, size_t *capacity,
    const char *buffer, size_t got
) {
    size_t needed, next_capacity;
    char *next;
    if (got > SIZE_MAX - *length)
        return -1;
    needed = *length + got;
    if (needed > *capacity) {
        next_capacity = *capacity ? *capacity : 4096;
        while (next_capacity < needed) {
            if (next_capacity > SIZE_MAX / 2)
                next_capacity = needed;
            else
                next_capacity *= 2;
        }
        next = realloc(*data, next_capacity);
        if (next == NULL)
            return -1;
        *data = next;
        *capacity = next_capacity;
    }
    memcpy(*data + *length, buffer, got);
    *length = needed;
    return 0;
}

/* Piece 471. Finish 3. The lines are the path, the word column, and the name.
   Each data row writes that cell, then a line break. The names stay off the screen. */
static int read_table_column(
    const struct result_line *lines, size_t count, int finish
) {
    const char *path;
    size_t path_length;
    const char *name;
    size_t name_length;
    char *path_copy;
    char *data = NULL;
    size_t length = 0;
    size_t capacity = 0;
    size_t start;
    int fd;
    int saw_names = 0;
    int column_found = 0;
    size_t column_index = 0;
    char buffer[4096];
    if (lines == NULL || count != 3 || lines[1].text == NULL
        || !same_word(lines[1].text, lines[1].length, "column"))
        return 0;
    path = lines[0].text;
    path_length = lines[0].length;
    name = lines[2].text == NULL ? "" : lines[2].text;
    name_length = lines[2].text == NULL ? 0 : lines[2].length;
    if (path == NULL)
        return reject_table_read("", 0, finish);
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return reject_table_read(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    fd = open_regular_read(path_copy);
    free(path_copy);
    if (fd < 0)
        return reject_table_read(path, path_length, finish);
    for (;;) {
        ssize_t got = read(fd, buffer, sizeof buffer);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            free(data);
            return reject_table_read(path, path_length, finish);
        }
        if (got == 0)
            break;
        if (append_table_input(&data, &length, &capacity, buffer, (size_t)got) != 0) {
            close(fd);
            free(data);
            return reject_table_read(path, path_length, finish);
        }
    }
    close(fd);
    start = 0;
    while (start < length) {
        size_t end = start;
        while (end < length && data[end] != '\n')
            end++;
        size_t row_length = table_row_length(data, start, end, length);
        if (row_length > 0) {
            if (!saw_names) {
                size_t index = 0;
                size_t cursor = 0;
                saw_names = 1;
                for (;;) {
                    const char *cell = NULL;
                    size_t cell_length = 0;
                    char *key;
                    if (!table_next_cell(
                            data + start, row_length, &cursor, &cell, &cell_length, &key
                        ))
                        break;
                    if (cell_length == name_length
                        && (name_length == 0 || memcmp(cell, name, name_length) == 0)) {
                        free(key);
                        column_index = index;
                        column_found = 1;
                        break;
                    }
                    free(key);
                    index += 1;
                }
            } else {
                const char *cell = NULL;
                size_t cell_length = 0;
                char *decoded = NULL;
                int got = column_found && table_cell(
                    data + start, row_length, column_index, &cell, &cell_length, &decoded
                );
                if (!got)
                    cell_length = 0;
                if ((got && cell_length > 0
                        && write_all(1, cell, cell_length) != 0)
                    || write_all(1, "\n", 1) != 0) {
                    free(data);
                    reject_table_write();
                }
                free(decoded);
            }
        }
        if (end == length)
            break;
        start = end + 1;
    }
    free(data);
    if (!saw_names)
        return reject_table_read(path, path_length, finish);
    return 0;
}

/* The first row names the columns. Later rows are written as they sit in the file.
   A line with no bytes is not a row. Piece 471. Finish 3 writes one column.
   When more lines follow the path, those lines are one hand back for each data row.
   A line that is exactly the row is that row. This read writes nothing then. */
/* Composed finish 0 returns 4 so capture can unwind. Other finishes
   still write the reason and exit. Named-cell and column readers keep
   the exiting helper. */
static int table_write_fail(int finish) {
    if (!finish)
        return 4;
    reject_table_write();
    return 4;
}

int read_a_table(const struct result_line *lines, size_t count, int finish) {
    const char *path;
    size_t path_length;
    char *path_copy;
    char *data = NULL;
    size_t length = 0;
    size_t capacity = 0;
    size_t start;
    int fd;
    int saw_names = 0;
    char buffer[4096];
    struct result_line *rows = NULL;
    size_t row_count = 0;
    size_t row_slots = 0;
    char *pending_header = NULL;
    size_t pending_header_len = 0;
    size_t pending_header_id = 0;

    if (finish == 3)
        return read_table_column(lines, count, finish);
    if (lines == NULL || count == 0)
        return 0;
    path = lines[0].text;
    path_length = lines[0].length;
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return reject_table_read(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    fd = open_regular_read(path_copy);
    free(path_copy);
    if (fd < 0)
        return reject_table_read(path, path_length, finish);
    for (;;) {
        ssize_t got = read(fd, buffer, sizeof buffer);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            free(data);
            return reject_table_read(path, path_length, finish);
        }
        if (got == 0)
            break;
        if (append_table_input(&data, &length, &capacity, buffer, (size_t)got) != 0) {
            close(fd);
            free(data);
            return reject_table_read(path, path_length, finish);
        }
    }
    close(fd);
    start = 0;
    while (start < length) {
        size_t end = start;
        size_t row_length;
        while (end < length && data[end] != '\n')
            end++;
        row_length = table_row_length(data, start, end, length);
        if (row_length != 0) {
            if (!saw_names) {
                pending_header = malloc(row_length + 1);
                saw_names = 1;
                if (pending_header == NULL) {
                    free(rows);
                    free(data);
                    return reject_table_read(path, path_length, finish);
                }
                memcpy(pending_header, data + start, row_length);
                pending_header[row_length] = '\0';
                pending_header_len = row_length;
                pending_header_id = fresh_table_header_id();
            } else if (count == 1 && finish != 2) {
                if (write_all(1, data + start, row_length) != 0
                    || write_all(1, "\n", 1) != 0) {
                    free(pending_header);
                    free(data);
                    return table_write_fail(finish);
                }
            } else {
                size_t next_slots;
                struct result_line *next_rows;
                if (row_slots == row_count) {
                    if (row_slots > (size_t)-1 / 2) {
                        free(pending_header);
                        free(rows);
                        free(data);
                        return table_write_fail(finish);
                    }
                    next_slots = row_slots == 0 ? 8 : row_slots * 2;
                    if (next_slots > (size_t)-1 / sizeof *rows) {
                        free(pending_header);
                        free(rows);
                        free(data);
                        return table_write_fail(finish);
                    }
                    next_rows = realloc(rows, next_slots * sizeof *rows);
                    if (next_rows == NULL) {
                        free(pending_header);
                        free(rows);
                        free(data);
                        return table_write_fail(finish);
                    }
                    rows = next_rows;
                    row_slots = next_slots;
                }
                rows[row_count].text = data + start;
                rows[row_count].length = row_length;
                row_count += 1;
            }
        }
        if (end == length)
            break;
        start = end + 1;
    }
    if (!saw_names) {
        free(pending_header);
        free(rows);
        free(data);
        return reject_table_read(path, path_length, finish);
    }
    /* Piece 301. Finish 2 keeps the later command's line. The rows
       stay off the screen and are not kept. */
    if (finish == 2) {
        free(kept_table_header);
        kept_table_header = pending_header;
        kept_table_header_len = pending_header_len;
        kept_table_header_id = pending_header_id;
        free(rows);
        free(data);
        return 0;
    }
    if (count == 1) {
        /* Composed whole-table reads keep the previous header until
           capture succeeds. Standalone companion reads still commit. */
        if (finish == 0) {
            drop_staged_table_header();
            staged_table_header = pending_header;
            staged_table_header_len = pending_header_len;
            staged_table_header_id = pending_header_id;
        } else {
            free(kept_table_header);
            kept_table_header = pending_header;
            kept_table_header_len = pending_header_len;
            kept_table_header_id = pending_header_id;
        }
        free(rows);
        free(data);
        return 0;
    }
    if (row_count == 0) {
        free(kept_table_header);
        kept_table_header = pending_header;
        kept_table_header_len = pending_header_len;
        kept_table_header_id = pending_header_id;
        free(rows);
        free(data);
        hand_back_a_result(NULL, 0, 0);
        return 0;
    }
    {
        size_t template_count = count - 1;
        struct result_line *prepared;
        size_t prepared_count;
        size_t slot = 0;
        size_t index;
        size_t line;
        if (template_count > (size_t)-1 / row_count) {
            free(pending_header);
            free(rows);
            free(data);
            return table_write_fail(finish);
        }
        prepared_count = row_count * template_count;
        prepared = calloc(prepared_count, sizeof *prepared);
        if (prepared == NULL) {
            free(pending_header);
            free(rows);
            free(data);
            return table_write_fail(finish);
        }
        for (index = 0; index < row_count; index++) {
            for (line = 0; line < template_count; line++) {
                const char *text = lines[line + 1].text;
                size_t line_length = lines[line + 1].length;
                if (text != NULL && same_word(text, line_length, "the row")) {
                    prepared[slot].text = rows[index].text;
                    prepared[slot].length = rows[index].length;
                } else {
                    prepared[slot].text = text;
                    prepared[slot].length = line_length;
                }
                slot += 1;
            }
        }
        free(kept_table_header);
        kept_table_header = pending_header;
        kept_table_header_len = pending_header_len;
        kept_table_header_id = pending_header_id;
        hand_back_a_result(prepared, prepared_count, 0);
        return 0;
    }
}


static int reject_write_table_read(const char *path, size_t length, int finish) {
    /* Piece 325. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    static const char prefix[] = "write a table could not read ";
    if (!finish)
        return 1;
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

static int reject_write_table_write(const char *path, size_t length, int finish) {
    /* Piece 325. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    static const char prefix[] = "write a table could not write ";
    if (!finish)
        return 2;
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

static int add_table_bytes(
    char **out, size_t *used, size_t *capacity, const char *text, size_t add
) {
    if (add > (size_t)-1 - *used - 1)
        return -1;
    if (*used + add + 1 > *capacity) {
        size_t next = *capacity == 0 ? 64 : *capacity;
        while (*used + add + 1 > next) {
            if (next > (size_t)-1 / 2)
                return -1;
            next *= 2;
        }
        char *grown = realloc(*out, next);
        if (grown == NULL)
            return -1;
        *out = grown;
        *capacity = next;
    }
    if (add > 0)
        memcpy(*out + *used, text, add);
    *used += add;
    (*out)[*used] = '\0';
    return 0;
}

/* An empty cell is "". A cell with a comma, a quote, or a line break is
   wrapped in quotes. An inner quote is written twice. One trailing line
   break is not part of the cell. */
static int add_table_cell(
    char **out, size_t *used, size_t *capacity,
    const char *text, size_t length, int comma_before, int is_last, int minimal,
    int single_column
) {
    int quote;
    if (text == NULL)
        length = 0;
    if (length > 0 && text[length - 1] == '\n')
        length--;
    /* D371: reject embedded LF. */
    for (size_t index = 0; index < length; index++) {
        if (text[index] == '\n')
            return -1;
    }
    quote = (length == 0 && (!minimal || single_column))
        || (is_last && length && text[length - 1] == '\r');
    for (size_t index = 0; index < length && !quote; index++) {
        if (text[index] == ',' || text[index] == '"' || (minimal && text[index] == '\r'))
            quote = 1;
    }
    if (comma_before && add_table_bytes(out, used, capacity, ",", 1) != 0)
        return -1;
    if (quote && add_table_bytes(out, used, capacity, "\"", 1) != 0)
        return -1;
    for (size_t index = 0; index < length; index++) {
        if (add_table_bytes(out, used, capacity, text + index, 1) != 0)
            return -1;
        if (text[index] == '"'
            && add_table_bytes(out, used, capacity, "\"", 1) != 0)
            return -1;
    }
    if (quote && add_table_bytes(out, used, capacity, "\"", 1) != 0)
        return -1;
    return 0;
}

static int build_table_row(
    const struct result_line *cells, size_t count, int minimal, char **out, size_t *length
) {
    char *data = NULL;
    size_t used = 0;
    size_t capacity = 0;
    for (size_t index = 0; index < count; index++) {
        if (add_table_cell(
                &data, &used, &capacity,
                cells[index].text, cells[index].length, index > 0,
                index + 1 == count, minimal, count == 1
            ) != 0) {
            free(data);
            return -1;
        }
    }
    if (add_table_bytes(&data, &used, &capacity, "\n", 1) != 0) {
        free(data);
        return -1;
    }
    *out = data;
    *length = used;
    return 0;
}

/* A comma inside a quoted cell stays in that cell. The first real row is the names. */
static size_t table_columns(const char *text, size_t length) {
    size_t cells = 1;
    int quoted = 0;
    for (size_t index = 0; index < length; index++) {
        if (text[index] == '"')
            quoted = !quoted;
        else if (text[index] == ',' && !quoted)
            cells++;
    }
    return cells;
}

static int table_header(
    const char *data, size_t length, const char **row, size_t *row_length
) {
    size_t start = 0;
    if (data == NULL)
        return 0;
    while (start < length) {
        size_t end = start;
        while (end < length && data[end] != '\n')
            end++;
        if (end > start && !(end == start + 1 && data[start] == '\r' && end < length)) {
            *row = data + start;
            *row_length = end - start;
            return 1;
        }
        if (end == length)
            break;
        start = end + 1;
    }
    return 0;
}

/* Read the bytes of an already opened table, from the start. */
static int read_opened(int fd, char **data, size_t *length) {
    char *got = NULL;
    size_t used = 0;
    char buffer[4096];
    if (lseek(fd, 0, SEEK_SET) < 0)
        return -1;
    for (;;) {
        ssize_t count = read(fd, buffer, sizeof buffer);
        if (count < 0) {
            if (errno == EINTR)
                continue;
            free(got);
            return -1;
        }
        if (count == 0)
            break;
        char *next = realloc(got, used + (size_t)count + 1);
        if (next == NULL) {
            free(got);
            return -1;
        }
        got = next;
        memcpy(got + used, buffer, (size_t)count);
        used += (size_t)count;
    }
    if (got != NULL)
        got[used] = '\0';
    *data = got;
    *length = used;
    return 0;
}

/* The bytes just written, so a write that is not shown still keeps them. */
static int keep_table_bytes(const char *path) {
    char *data = NULL;
    size_t length = 0;
    if (read_existing(path, &data, &length) != 0)
        return -1;
    if (length > 0 && write_all(1, data, length) != 0) {
        free(data);
        return -1;
    }
    free(data);
    return 0;
}

/* columns replaces the file with the names. Any other first line appends one row.
   Piece 325. Finish 2 lets one member fail. Finish 1 still exits.
   D374. The form comes from the checked listing, not from a resolved filename. */
int write_a_table(
    const struct result_line *lines, const unsigned char *markers,
    size_t count, int finish, int form,
    char **result, size_t *result_len, mode_t requested_mode
) {
    const char *path;
    size_t path_length;
    const struct result_line *cells;
    size_t cell_count;
    char *path_copy;
    char *row = NULL;
    size_t row_length = 0;
    int minimal = (form & 4) != 0;
    int columns = (form & 3) == 1;
    int whole = (form & 3) == 2;
    size_t offset = minimal ? 1 : 0;
    if (lines == NULL || count < 2)
        return 0;
    lines += offset;
    markers += offset;
    count -= offset;
    if (whole) {
        size_t first = 3;
        size_t end = first;
        while (end < count && !markers[end])
            end++;
        if (end == count || end == first)
            return 2;
        path = lines[1].text;
        path_length = lines[1].length;
        if (memchr(path, '\0', path_length))
            return reject_write_table_write(path, path_length, finish);
        if (build_table_row(lines + first, end - first, minimal, &row, &row_length) != 0)
            return reject_write_table_write(path, path_length, finish);
        size_t width = end - first;
        size_t capacity = row_length + 1;
        for (size_t start = end + 1; start < count;) {
            end = start;
            while (end < count && !markers[end])
                end++;
            if (end - start != width) {
                free(row);
                return reject_write_table_write(path, path_length, finish);
            }
            char *part = NULL;
            size_t part_len = 0;
            if (build_table_row(lines + start, end - start, minimal, &part, &part_len) != 0
                || add_table_bytes(&row, &row_length, &capacity, part, part_len) != 0) {
                free(part); free(row);
                return reject_write_table_write(path, path_length, finish);
            }
            free(part);
            start = end + 1;
        }
        struct j1_target t = {0};
        int missing = 0;
        path_copy = strndup(path, path_length);
        if (!path_copy || j1_resolve(path_copy, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0
            || j1_stage_publish_mode(path_copy, &t, row, row_length, J1_CREATE | J1_FOR_WRITE, requested_mode) != 0) {
            j1_target_free(&t); free(path_copy); free(row);
            return reject_write_table_write(path, path_length, finish);
        }
        j1_target_free(&t); free(path_copy);
        *result = row; *result_len = row_length;
        return 0;
    }
    if (columns) {
        if (count < 3)
            return 0;
        path = lines[1].text;
        path_length = lines[1].length;
        cells = lines + 2;
        cell_count = count - 2;
    } else {
        path = lines[0].text;
        path_length = lines[0].length;
        cells = lines + 1;
        cell_count = count - 1;
    }
    if (memchr(path, '\0', path_length) != NULL)
        return reject_write_table_write(path, path_length, finish);
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL) {
        if (columns)
            return reject_write_table_write(path, path_length, finish);
        return reject_write_table_read(path, path_length, finish);
    }
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    if (build_table_row(cells, cell_count, minimal, &row, &row_length) != 0) {
        free(path_copy);
        return reject_write_table_write(path, path_length, finish);
    }
    if (columns) {
        struct j1_target t;
        int missing = 0;
        if (j1_resolve(path_copy, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0
            || j1_stage_publish_mode(path_copy, &t, row, row_length, J1_CREATE | J1_FOR_WRITE, requested_mode) != 0) {
            j1_target_free(&t);
            free(row);
            free(path_copy);
            return reject_write_table_write(path, path_length, finish);
        }
        j1_target_free(&t);
        *result = row;
        *result_len = row_length;
        free(path_copy);
        return 0;
    }
    {
        struct j1_target t0, t;
        int missing = 0;
        int dirfd = -1;
        char *old = NULL;
        size_t old_length = 0;
        const char *header = NULL;
        size_t header_length = 0;
        const char *boundary = "";
        size_t boundary_len = 0;
        size_t next_len;
        char *next = NULL;

        if (j1_resolve(path_copy, J1_FOR_WRITE, &missing, &t0) != 0) {
            int saved = errno;
            free(row);
            free(path_copy);
            if (missing || saved == ENOENT)
                return reject_write_table_read(path, path_length, finish);
            return reject_write_table_write(path, path_length, finish);
        }
        /* R4 P2 notes 1-3: O_RDONLY|O_DIRECTORY|O_CLOEXEC, fail closed, no unlocked fallback. */
        if (j1_lock_parent_dir(&t0, &dirfd) != 0) {
            j1_target_free(&t0);
            free(row);
            free(path_copy);
            return reject_write_table_write(path, path_length, finish);
        }
        if (j1_verify_locked_parent(dirfd, path_copy, J1_FOR_WRITE, &missing, &t0, &t) != 0) {
            int saved = errno;
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t0);
            free(row);
            free(path_copy);
            if (missing || saved == ENOENT)
                return reject_write_table_read(path, path_length, finish);
            return reject_write_table_write(path, path_length, finish);
        }
        j1_target_free(&t0);
        if (j1_read_file_exact(t.resolved, &old, &old_length) != 0) {
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(row);
            free(path_copy);
            return reject_write_table_read(path, path_length, finish);
        }
        if (!table_header(old, old_length, &header, &header_length)
            || table_columns(header, header_length) != cell_count) {
            int no_header = !table_header(old, old_length, &header, &header_length);
            free(old);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(row);
            free(path_copy);
            if (no_header)
                return reject_write_table_read(path, path_length, finish);
            return reject_write_table_write(path, path_length, finish);
        }
        /* D371: complete unterminated record with CRLF after bare final CR, else LF. */
        if (old_length > 0 && old[old_length - 1] != '\n') {
            if (old[old_length - 1] == '\r') {
                boundary = "\r\n";
                boundary_len = 2;
            } else {
                boundary = "\n";
                boundary_len = 1;
            }
        }
        if (boundary_len > (size_t)-1 - old_length
            || row_length > (size_t)-1 - old_length - boundary_len) {
            free(old);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(row);
            free(path_copy);
            return reject_write_table_write(path, path_length, finish);
        }
        next_len = old_length + boundary_len + row_length;
        next = malloc(next_len + 1);
        if (next == NULL) {
            free(old);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(row);
            free(path_copy);
            return reject_write_table_write(path, path_length, finish);
        }
        if (old_length > 0)
            memcpy(next, old, old_length);
        if (boundary_len > 0)
            memcpy(next + old_length, boundary, boundary_len);
        if (row_length > 0)
            memcpy(next + old_length + boundary_len, row, row_length);
        next[next_len] = '\0';
        free(old);
        free(row);

        if (j1_stage_publish_mode(path_copy, &t, next, next_len, J1_FOR_WRITE, requested_mode) != 0) {
            free(next);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(path_copy);
            return reject_write_table_write(path, path_length, finish);
        }
        j1_unlock_parent_dir(dirfd);
        j1_target_free(&t);
        *result = next;
        *result_len = next_len;
        free(path_copy);
    }
    return 0;
}

static int reject_json_read(const char *path, size_t length, int finish) {
    /* Piece 313. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "read JSON could not read ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "read JSON could not read ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static void reject_json_write(void) {
    static const char reason[] = "read JSON could not write the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

static int json_ws(unsigned char c) {
    return c == ' ' || c == '\t' || c == '\n' || c == '\r';
}

static size_t json_skip_ws(const char *data, size_t end, size_t i) {
    while (i < end && json_ws((unsigned char)data[i]))
        i++;
    return i;
}

static int json_hex(unsigned char c) {
    return (c >= '0' && c <= '9')
        || (c >= 'a' && c <= 'f')
        || (c >= 'A' && c <= 'F');
}

static unsigned json_hex_digit(unsigned char c) {
    if (c >= '0' && c <= '9') return (unsigned)(c - '0');
    if (c >= 'a' && c <= 'f') return (unsigned)(c - 'a' + 10);
    return (unsigned)(c - 'A' + 10);
}

/* How many bytes this UTF-8 character uses. Zero means it is not UTF-8. */
static size_t json_utf8(const char *data, size_t end, size_t i) {
    unsigned char c = (unsigned char)data[i];
    size_t need = 1;
    if (c < 0x80)
        return 1;
    if (c >= 0xC2 && c <= 0xDF)
        need = 2;
    else if (c >= 0xE0 && c <= 0xEF)
        need = 3;
    else if (c >= 0xF0 && c <= 0xF4)
        need = 4;
    else
        return 0;
    if (i + need > end)
        return 0;
    for (size_t k = 1; k < need; k++) {
        unsigned char next = (unsigned char)data[i + k];
        if (next < 0x80 || next > 0xBF)
            return 0;
    }
    if (c == 0xE0 && (unsigned char)data[i + 1] < 0xA0)
        return 0;
    if (c == 0xED && (unsigned char)data[i + 1] > 0x9F)
        return 0;
    if (c == 0xF0 && (unsigned char)data[i + 1] < 0x90)
        return 0;
    if (c == 0xF4 && (unsigned char)data[i + 1] > 0x8F)
        return 0;
    return need;
}

static size_t json_string(const char *data, size_t end, size_t i) {
    if (i >= end || data[i] != '"')
        return (size_t)-1;
    i++;
    while (i < end) {
        unsigned char c = (unsigned char)data[i];
        if (c == '"')
            return i + 1;
        if (c == '\\') {
            unsigned char escaped;
            if (i + 1 >= end)
                return (size_t)-1;
            escaped = (unsigned char)data[i + 1];
            if (escaped == '"' || escaped == '\\' || escaped == '/'
                || escaped == 'b' || escaped == 'f' || escaped == 'n'
                || escaped == 'r' || escaped == 't') {
                i += 2;
                continue;
            }
            if (escaped == 'u') {
                unsigned code = 0;
                if (i + 6 > end)
                    return (size_t)-1;
                for (int hex = 0; hex < 4; hex++) {
                    if (!json_hex((unsigned char)data[i + 2 + hex]))
                        return (size_t)-1;
                    code = (code << 4) | json_hex_digit((unsigned char)data[i + 2 + hex]);
                }
                if (code >= 0xD800 && code <= 0xDBFF) {
                    unsigned low = 0;
                    if (i + 12 > end || data[i + 6] != '\\' || data[i + 7] != 'u')
                        return (size_t)-1;
                    for (int hex = 0; hex < 4; hex++) {
                        unsigned char digit = (unsigned char)data[i + 8 + hex];
                        if (!json_hex(digit))
                            return (size_t)-1;
                        low = (low << 4) | json_hex_digit(digit);
                    }
                    if (low < 0xDC00 || low > 0xDFFF)
                        return (size_t)-1;
                    i += 6;
                } else if (code >= 0xDC00 && code <= 0xDFFF) {
                    return (size_t)-1;
                }
                i += 6;
                continue;
            }
            return (size_t)-1;
        }
        if (c < 0x20)
            return (size_t)-1;
        if (c >= 0x80) {
            size_t span = json_utf8(data, end, i);
            if (span == 0)
                return (size_t)-1;
            i += span;
            continue;
        }
        i++;
    }
    return (size_t)-1;
}

static size_t json_number(const char *data, size_t end, size_t i) {
    if (i < end && data[i] == '-')
        i++;
    if (i >= end || data[i] < '0' || data[i] > '9')
        return (size_t)-1;
    if (data[i] == '0') {
        i++;
    } else {
        while (i < end && data[i] >= '0' && data[i] <= '9')
            i++;
    }
    if (i < end && data[i] == '.') {
        size_t mark = i + 1;
        i++;
        if (i >= end || data[i] < '0' || data[i] > '9')
            return (size_t)-1;
        while (i < end && data[i] >= '0' && data[i] <= '9')
            i++;
        if (i == mark)
            return (size_t)-1;
    }
    if (i < end && (data[i] == 'e' || data[i] == 'E')) {
        i++;
        if (i < end && (data[i] == '+' || data[i] == '-'))
            i++;
        if (i >= end || data[i] < '0' || data[i] > '9')
            return (size_t)-1;
        while (i < end && data[i] >= '0' && data[i] <= '9')
            i++;
    }
    return i;
}

static size_t json_word(
    const char *data, size_t end, size_t i, const char *word, size_t length
) {
    if (i + length > end || memcmp(data + i, word, length) != 0)
        return (size_t)-1;
    return i + length;
}

static size_t json_value(const char *data, size_t end, size_t i, int depth) {
    /* Stack states: array first/after/comma, object first/key/colon/value/after. */
    unsigned char *stack = NULL;
    size_t used = 0, cap = 0;
    int want_value = 1;
    (void)depth;
    for (;;) {
        unsigned char c;
        i = json_skip_ws(data, end, i);
        if (i >= end) break;
        c = (unsigned char)data[i];
        if (want_value) {
            if (c == '[' || c == '{') {
                if (used == cap) {
                    size_t nc = cap ? cap * 2 : 32;
                    unsigned char *next;
                    if (nc < cap) break;
                    next = realloc(stack, nc);
                    if (next == NULL) break;
                    stack = next;
                    cap = nc;
                }
                stack[used++] = c == '[' ? 0 : 3;
                i++;
                want_value = 0;
                continue;
            }
            if (c == '"') i = json_string(data, end, i);
            else if (c == '-' || (c >= '0' && c <= '9')) i = json_number(data, end, i);
            else if (c == 't') i = json_word(data, end, i, "true", 4);
            else if (c == 'f') i = json_word(data, end, i, "false", 5);
            else if (c == 'n') i = json_word(data, end, i, "null", 4);
            else break;
            if (i == (size_t)-1) break;
            want_value = 0;
            if (used == 0) { free(stack); return i; }
            continue;
        }
        if (used == 0) { free(stack); return i; }
        switch (stack[used - 1]) {
        case 0:
            if (c == ']') { used--; i++; if (!used) { free(stack); return i; } break; }
            stack[used - 1] = 1;
            want_value = 1;
            break;
        case 1:
            if (c == ']') { used--; i++; if (!used) { free(stack); return i; } break; }
            if (c != ',') goto invalid;
            stack[used - 1] = 2;
            i++;
            break;
        case 2:
            stack[used - 1] = 1;
            want_value = 1;
            break;
        case 3:
            if (c == '}') { used--; i++; if (!used) { free(stack); return i; } break; }
            stack[used - 1] = 4;
            /* fall through */
        case 4:
            if (c != '"') goto invalid;
            i = json_string(data, end, i);
            if (i == (size_t)-1) goto invalid;
            stack[used - 1] = 5;
            break;
        case 5:
            if (c != ':') goto invalid;
            i++;
            stack[used - 1] = 6;
            break;
        case 6:
            stack[used - 1] = 7;
            want_value = 1;
            break;
        case 7:
            if (c == '}') { used--; i++; if (!used) { free(stack); return i; } break; }
            if (c != ',') goto invalid;
            stack[used - 1] = 4;
            i++;
            break;
        }
    }
invalid:
    free(stack);
    return (size_t)-1;
}

/* Whitespace may sit around the one value. Anything else is not that value. */
static int json_one(const char *data, size_t start, size_t end) {
    size_t i;
    size_t after;
    if (data == NULL && start == end)
        return -1;
    i = json_skip_ws(data, end, start);
    if (i >= end)
        return -1;
    after = json_value(data, end, i, 0);
    if (after == (size_t)-1)
        return -1;
    return json_skip_ws(data, end, after) == end ? 0 : -1;
}

static size_t json_bad_line;
static int json_parse_failed;

/* A final line break does not add a line. An empty line is not a value. */
static int json_each_line(const char *data, size_t length) {
    size_t start = 0;
    size_t line = 1;
    if (length == 0)
        return 0;
    while (start < length) {
        size_t end = start;
        while (end < length && data[end] != '\n')
            end++;
        if (json_one(data, start, end) != 0) {
            json_bad_line = line;
            return -1;
        }
        if (end == length)
            break;
        start = end + 1;
        line++;
    }
    return 0;
}

/* Piece 443. Each value is one line. An empty file stays empty.
   A missing final line break is added. */
static int store_json_lines(const char *data, size_t length) {
    char *with;
    int stored;
    if (length == 0 || data[length - 1] == '\n')
        return store_block(length == 0 ? "" : data, length);
    with = malloc(length + 1);
    if (with == NULL)
        return -1;
    memcpy(with, data, length);
    with[length] = '\n';
    stored = store_block(with, length + 1);
    free(with);
    return stored;
}

static int store_json_value(const char *data, size_t length) {
    size_t start = json_skip_ws(data, length, 0);
    while (length > start && json_ws((unsigned char)data[length - 1]))
        length--;
    return store_json_lines(data + start, length - start);
}

static int write_json_lines(const char *data, size_t length) {
    if (length == 0)
        return 0;
    if (write_all(1, data, length) != 0)
        return -1;
    if (data[length - 1] != '\n' && write_all(1, "\n", 1) != 0)
        return -1;
    return 0;
}

/* One line is one value in the file. The word lines is one value per line.
   The file's bytes are written. The file stays. No line reads the bytes
   the step before kept. show 0 keeps those bytes and writes nothing.
   Piece 443. The word lines writes each value, then a line break. */
int read_json(const struct result_line *lines, size_t count, int show, int finish) {
    int per_line;
    const char *path;
    size_t path_length;
    char *path_copy;
    char *data = NULL;
    size_t length = 0;
    json_parse_failed = 0;
    json_bad_line = 0;
    if (count == 0) {
        const char *kept;
        size_t kept_length;
        /* Piece 473. Show 4 is the command output. Show 1 stays the file. */
        if (show == 4) {
            kept = kept_output == NULL ? "" : kept_output;
            kept_length = kept_output == NULL ? 0 : kept_output_length;
        } else {
            kept = kept_block == NULL ? "" : kept_block;
            kept_length = kept_block == NULL ? 0 : kept_block_length;
        }
        if (json_one(kept, 0, kept_length) != 0)
            return reject_json_read(
                kept_path == NULL ? "" : kept_path,
                kept_path == NULL ? 0 : kept_path_length,
                finish
            );
        /* Piece 313. Finish 2 keeps the later command's line.
           The JSON stays off the screen and is not kept. */
        if (finish == 2)
            return 0;
        if (show == 0)
            return store_json_value(kept, kept_length);
        if (kept_length > 0 && write_all(1, kept, kept_length) != 0)
            reject_json_write();
        return 0;
    }
    if (lines == NULL)
        return 0;
    if (count == 1) {
        per_line = 0;
        path = lines[0].text;
        path_length = lines[0].length;
    } else if (
        count == 2 && same_word(lines[0].text, lines[0].length, "lines")
    ) {
        per_line = 1;
        path = lines[1].text;
        path_length = lines[1].length;
    } else {
        return 0;
    }
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return reject_json_read(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    if (read_existing(path_copy, &data, &length) != 0) {
        free(path_copy);
        return reject_json_read(path, path_length, finish);
    }
    free(path_copy);
    if (per_line) {
        if (json_each_line(data, length) != 0) {
            json_parse_failed = 1;
            free(data);
            return reject_json_read(path, path_length, finish);
        }
    } else if (json_one(data, 0, length) != 0) {
        json_parse_failed = 1;
        free(data);
        return reject_json_read(path, path_length, finish);
    }
    /* Piece 313. Finish 2 keeps the later command's line.
       The JSON stays off the screen and is not kept. */
    if (finish == 2) {
        free(data);
        return 0;
    }
    if (show == 0) {
        int stored = per_line
            ? store_json_lines(data, length)
            : store_json_value(data, length);
        if (stored != 0) {
            free(data);
            return reject_json_read(path, path_length, finish);
        }
        free(data);
        return 0;
    }
    if (per_line) {
        if (write_json_lines(data, length) != 0) {
            free(data);
            reject_json_write();
        }
        free(data);
        return 0;
    }
    if (length > 0 && write_all(1, data, length) != 0) {
        free(data);
        reject_json_write();
    }
    free(data);
    return 0;
}

/* Form 2: read JSON with lines and no path reads line-delimited JSON
   records from the incoming bytes (never opening a file named lines). */
int read_json_input_lines(int show, int finish) {
    const char *kept;
    size_t kept_length;
    if (show == 4) {
        kept = kept_output == NULL ? "" : kept_output;
        kept_length = kept_output == NULL ? 0 : kept_output_length;
    } else {
        kept = kept_block == NULL ? "" : kept_block;
        kept_length = kept_block == NULL ? 0 : kept_block_length;
    }
    if (json_each_line(kept, kept_length) != 0)
        return reject_json_read(
            kept_path == NULL ? "" : kept_path,
            kept_path == NULL ? 0 : kept_path_length,
            finish
        );
    if (finish == 2)
        return 0;
    if (show == 0) {
        if (store_json_lines(kept, kept_length) != 0)
            return reject_json_read(
                kept_path == NULL ? "" : kept_path,
                kept_path == NULL ? 0 : kept_path_length,
                finish
            );
        return 0;
    }
    if (write_json_lines(kept, kept_length) != 0)
        reject_json_write();
    return 0;
}

