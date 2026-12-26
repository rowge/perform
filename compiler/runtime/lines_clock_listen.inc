struct block_line {
    const char *text;
    size_t length;
    size_t index;
    long long number;
    int numeric;
    int reverse;
    size_t group;
};

static int compare_block_lines(const void *left, const void *right) {
    const struct block_line *a = left, *b = right;
    int order;
    if (a->numeric)
        order = a->number < b->number ? -1 : a->number > b->number ? 1 : 0;
    else
        order = order_bytes(a->text, a->length, b->text, b->length);
    if (order != 0)
        return a->reverse ? -order : order;
    return a->index < b->index ? -1 : a->index > b->index ? 1 : 0;
}

static uint64_t block_rot(uint64_t x, unsigned n) {
    return (x << n) | (x >> (64 - n));
}

#define BLOCK_ROUND do { \
    v0 += v1; v1 = block_rot(v1, 13); v1 ^= v0; v0 = block_rot(v0, 32); \
    v2 += v3; v3 = block_rot(v3, 16); v3 ^= v2; \
    v0 += v3; v3 = block_rot(v3, 21); v3 ^= v0; \
    v2 += v1; v1 = block_rot(v1, 17); v1 ^= v2; v2 = block_rot(v2, 32); \
} while (0)

static uint64_t block_hash(const char *text, size_t length, const uint64_t key[2]) {
    uint64_t v0 = UINT64_C(0x736f6d6570736575) ^ key[0];
    uint64_t v1 = UINT64_C(0x646f72616e646f6d) ^ key[1];
    uint64_t v2 = UINT64_C(0x6c7967656e657261) ^ key[0];
    uint64_t v3 = UINT64_C(0x7465646279746573) ^ key[1];
    size_t i = 0;
    while (length - i >= 8) {
        uint64_t m = 0;
        for (unsigned j = 0; j < 8; j++) m |= (uint64_t)(unsigned char)text[i+j] << (8*j);
        v3 ^= m; BLOCK_ROUND; BLOCK_ROUND; v0 ^= m;
        i += 8;
    }
    uint64_t last = (uint64_t)length << 56;
    for (unsigned j = 0; i < length; i++, j++)
        last |= (uint64_t)(unsigned char)text[i] << (8*j);
    v3 ^= last; BLOCK_ROUND; BLOCK_ROUND; v0 ^= last;
    v2 ^= 255; BLOCK_ROUND; BLOCK_ROUND; BLOCK_ROUND; BLOCK_ROUND;
    return v0 ^ v1 ^ v2 ^ v3;
}
#undef BLOCK_ROUND

static void block_hash_key(uint64_t key[2]) {
    size_t done = 0;
    while (done < 16) {
        ssize_t n = syscall(SYS_getrandom, (char *)key + done, 16 - done, 0);
        if (n > 0) { done += (size_t)n; continue; }
        if (n < 0 && errno == EINTR) continue;
        break;
    }
    if (done != 16) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        uint64_t seed = (uint64_t)getpid() ^ (uint64_t)now.tv_sec
            ^ ((uint64_t)now.tv_nsec << 32) ^ (uintptr_t)key
            ^ (uintptr_t)&block_hash_key;
        for (unsigned i = 0; i < 2; i++) {
            seed += UINT64_C(0x9e3779b97f4a7c15);
            uint64_t x = seed;
            x = (x ^ (x >> 30)) * UINT64_C(0xbf58476d1ce4e5b9);
            x = (x ^ (x >> 27)) * UINT64_C(0x94d049bb133111eb);
            key[i] = x ^ (x >> 31);
        }
    }
}

static size_t *block_slots(size_t count, size_t *capacity, const char *error) {
    size_t cap = 2;
    size_t *slots;
    if (count > (size_t)-1 / 2)
        reject_fixed(error);
    while (cap < count * 2) {
        if (cap > (size_t)-1 / 2)
            reject_fixed(error);
        cap *= 2;
    }
    if (cap > (size_t)-1 / sizeof *slots)
        reject_fixed(error);
    slots = calloc(cap, sizeof *slots);
    if (slots == NULL)
        reject_fixed(error);
    *capacity = cap;
    return slots;
}

static size_t *block_slot(size_t *slots, size_t capacity,
                          const struct block_line *rows, size_t index,
                          const uint64_t key[2]) {
    size_t at = (size_t)block_hash(rows[index].text, rows[index].length, key)
                & (capacity - 1);
    while (slots[at] != 0) {
        const struct block_line *prior = &rows[slots[at] - 1];
        if (rows[index].length == prior->length
            && (prior->length == 0 || memcmp(rows[index].text, prior->text,
                                             prior->length) == 0))
            break;
        at = (at + 1) & (capacity - 1);
    }
    return &slots[at];
}

/* A line break ends a line. A final line break does not add an empty line. */
static size_t block_line_count(const char *data, size_t length) {
    size_t index = 0;
    size_t count = 0;
    if (data == NULL || length == 0)
        return 0;
    while (index < length) {
        size_t end = index;
        while (end < length && data[end] != '\n')
            end++;
        count++;
        if (end >= length || end + 1 == length)
            break;
        index = end + 1;
    }
    return count;
}

static void fill_block_lines(
    const char *data, size_t length, struct block_line *rows, size_t count
) {
    size_t index = 0;
    size_t at = 0;
    while (index < length && at < count) {
        size_t end = index;
        while (end < length && data[end] != '\n')
            end++;
        rows[at].text = data + index;
        rows[at].length = end - index;
        rows[at].index = at;
        rows[at].number = 0;
        at++;
        if (end >= length || end + 1 == length)
            break;
        index = end + 1;
    }
}

void sort_lines(const struct result_line *lines, size_t count) {
    const char *data;
    size_t length;
    size_t line_count;
    size_t index;
    struct block_line *rows;
    int numeric = 1;
    int reverse;
    if (lines == NULL || count != 1)
        return;
    if (same_word(lines[0].text, lines[0].length, "z to a"))
        reverse = 1;
    else if (same_word(lines[0].text, lines[0].length, "a to z"))
        reverse = 0;
    else
        return;
    data = kept_block == NULL ? "" : kept_block;
    length = kept_block == NULL ? 0 : kept_block_length;
    line_count = block_line_count(data, length);
    if (line_count == 0)
        return;
    rows = calloc(line_count, sizeof *rows);
    if (rows == NULL)
        reject_fixed("sort lines could not write the lines\n");
    fill_block_lines(data, length, rows, line_count);
    for (index = 0; index < line_count; index++) {
        if (!whole_number_text(
                rows[index].text, rows[index].length, &rows[index].number
            ))
            numeric = 0;
    }
    for (index = 0; index < line_count; index++) {
        rows[index].numeric = numeric;
        rows[index].reverse = reverse;
    }
    qsort(rows, line_count, sizeof *rows, compare_block_lines);
    for (index = 0; index < line_count; index++) {
        if ((rows[index].length > 0
                && write_all(1, rows[index].text, rows[index].length) != 0)
            || write_all(1, "\n", 1) != 0) {
            free(rows);
            reject_fixed("sort lines could not write the lines\n");
        }
    }
    free(rows);
}

void drop_repeated_lines(const struct result_line *lines, size_t count) {
    const char *data;
    size_t length;
    size_t line_count;
    size_t index;
    struct block_line *rows;
    (void)lines;
    if (count != 0)
        return;
    data = kept_block == NULL ? "" : kept_block;
    length = kept_block == NULL ? 0 : kept_block_length;
    line_count = block_line_count(data, length);
    if (line_count == 0)
        return;
    rows = calloc(line_count, sizeof *rows);
    if (rows == NULL)
        reject_fixed("drop repeated lines could not write the lines\n");
    fill_block_lines(data, length, rows, line_count);
    size_t capacity;
    uint64_t key[2];
    block_hash_key(key);
    size_t *slots = block_slots(line_count, &capacity,
        "drop repeated lines could not write the lines\n");
    for (index = 0; index < line_count; index++) {
        size_t *slot = block_slot(slots, capacity, rows, index, key);
        if (*slot != 0)
            continue;
        *slot = index + 1;
        if ((rows[index].length > 0
                && write_all(1, rows[index].text, rows[index].length) != 0)
            || write_all(1, "\n", 1) != 0) {
            free(rows);
            reject_fixed("drop repeated lines could not write the lines\n");
        }
    }
    free(slots);
    free(rows);
}

static int find_delim(
    const char *text, size_t length, size_t from,
    const char *delim, size_t delim_len, const size_t *prefix, size_t *at
) {
    if (delim_len == 0 || from > length || delim_len > length - from)
        return 0;
    size_t matched = 0;
    for (size_t i = from; i < length; i++) {
        while (matched && text[i] != delim[matched]) matched = prefix[matched - 1];
        if (text[i] == delim[matched]) matched++;
        if (matched == delim_len) {
            *at = i + 1 - delim_len;
            return 1;
        }
    }
    return 0;
}

/* number is 1 for the first field. A missing field is empty. */
static void nth_field(
    const char *text, size_t length,
    const char *delim, size_t delim_len, int on_spaces, long long number,
    const char **out, size_t *out_len
) {
    long long seen = 0;
    *out = "";
    *out_len = 0;
    if (number < 1)
        return;
    if (on_spaces) {
        size_t index = 0;
        while (index < length) {
            size_t end;
            while (index < length && text[index] == ' ')
                index++;
            if (index >= length)
                return;
            end = index;
            while (end < length && text[end] != ' ')
                end++;
            seen++;
            if (seen == number) {
                *out = text + index;
                *out_len = end - index;
                return;
            }
            index = end;
        }
        return;
    }
    if (delim_len == 0) {
        if (number == 1) {
            *out = text;
            *out_len = length;
        }
        return;
    }
    {
        size_t start = 0;
        if (delim_len > (size_t)-1 / sizeof(size_t))
            reject_fixed("take a field could not write the lines\n");
        size_t *prefix = malloc(delim_len * sizeof *prefix);
        if (prefix == NULL) reject_fixed("take a field could not write the lines\n");
        prefix[0] = 0;
        for (size_t i = 1, matched = 0; i < delim_len; i++) {
            while (matched && delim[i] != delim[matched]) matched = prefix[matched - 1];
            if (delim[i] == delim[matched]) matched++;
            prefix[i] = matched;
        }
        for (;;) {
            size_t at = 0;
            int found = find_delim(text, length, start, delim, delim_len, prefix, &at);
            size_t end = found ? at : length;
            seen++;
            if (seen == number) {
                *out = text + start;
                *out_len = end - start;
                free(prefix);
                return;
            }
            if (!found) {
                free(prefix);
                return;
            }
            start = at + delim_len;
        }
    }
}

void take_a_field(const struct result_line *lines, size_t count, int show) {
    const char *data;
    size_t length;
    size_t line_count;
    size_t index;
    struct block_line *rows;
    long long field = 0;
    int on_spaces;
    if (lines == NULL || count != 2)
        return;
    if (!whole_number_text(lines[1].text, lines[1].length, &field) || field < 1)
        return;
    on_spaces = same_word(lines[0].text, lines[0].length, "spaces");
    data = kept_block == NULL ? "" : kept_block;
    length = kept_block == NULL ? 0 : kept_block_length;
    line_count = block_line_count(data, length);
    if (line_count == 0)
        return;
    rows = calloc(line_count, sizeof *rows);
    if (rows == NULL)
        reject_fixed("take a field could not write the lines\n");
    fill_block_lines(data, length, rows, line_count);
    /* Piece 466. Show 0 keeps the fields for the next count.
       The fields stay off the screen. */
    if (!show) {
        const char **texts = calloc(line_count, sizeof *texts);
        size_t *lengths = calloc(line_count, sizeof *lengths);
        size_t total = 0;
        size_t used = 0;
        char *copy;
        if (texts == NULL || lengths == NULL) {
            free(texts);
            free(lengths);
            free(rows);
            reject_fixed("take a field could not write the lines\n");
        }
        for (index = 0; index < line_count; index++) {
            nth_field(
                rows[index].text, rows[index].length,
                lines[0].text, lines[0].length, on_spaces, field,
                &texts[index], &lengths[index]
            );
            if (lengths[index] + 1 < lengths[index]
                || total + lengths[index] + 1 < total) {
                free(texts);
                free(lengths);
                free(rows);
                reject_fixed("take a field could not write the lines\n");
            }
            total += lengths[index] + 1;
        }
        copy = malloc(total + 1);
        if (copy == NULL) {
            free(texts);
            free(lengths);
            free(rows);
            reject_fixed("take a field could not write the lines\n");
        }
        for (index = 0; index < line_count; index++) {
            if (lengths[index] > 0) {
                memcpy(copy + used, texts[index], lengths[index]);
                used += lengths[index];
            }
            copy[used] = '\n';
            used++;
        }
        copy[used] = '\0';
        if (store_block(copy, total) != 0) {
            free(copy);
            free(texts);
            free(lengths);
            free(rows);
            reject_fixed("take a field could not write the lines\n");
        }
        free(copy);
        free(texts);
        free(lengths);
        free(rows);
        return;
    }
    for (index = 0; index < line_count; index++) {
        const char *field_text;
        size_t field_length;
        nth_field(
            rows[index].text, rows[index].length,
            lines[0].text, lines[0].length, on_spaces, field,
            &field_text, &field_length
        );
        if ((field_length > 0
                && write_all(1, field_text, field_length) != 0)
            || write_all(1, "\n", 1) != 0) {
            free(rows);
            reject_fixed("take a field could not write the lines\n");
        }
    }
    free(rows);
}

void keep_lines(const struct result_line *lines, size_t count) {
    const char *data;
    size_t length;
    size_t line_count;
    size_t index;
    size_t start;
    size_t end;
    struct block_line *rows;
    long long keep = 0;
    int from_end;
    if (lines == NULL || count != 2)
        return;
    if (same_word(lines[0].text, lines[0].length, "last"))
        from_end = 1;
    else if (same_word(lines[0].text, lines[0].length, "first"))
        from_end = 0;
    else
        return;
    if (!whole_number_text(lines[1].text, lines[1].length, &keep) || keep < 1)
        return;
    data = kept_block == NULL ? "" : kept_block;
    length = kept_block == NULL ? 0 : kept_block_length;
    line_count = block_line_count(data, length);
    if (line_count == 0)
        return;
    rows = calloc(line_count, sizeof *rows);
    if (rows == NULL)
        reject_fixed("keep lines could not write the lines\n");
    fill_block_lines(data, length, rows, line_count);
    start = 0;
    end = line_count;
    if ((unsigned long long)keep < line_count) {
        if (from_end)
            start = line_count - (size_t)keep;
        else
            end = (size_t)keep;
    }
    for (index = start; index < end; index++) {
        if ((rows[index].length > 0
                && write_all(1, rows[index].text, rows[index].length) != 0)
            || write_all(1, "\n", 1) != 0) {
            free(rows);
            reject_fixed("keep lines could not write the lines\n");
        }
    }
    free(rows);
}

void count_each_group(const struct result_line *lines, size_t count) {
    const char *data;
    size_t length;
    size_t line_count;
    size_t index;
    struct block_line *rows;
    if (count != 0) {
        struct group_seen {
            size_t row;
            size_t times;
            char digits[32];
            size_t digit_length;
        } *groups;
        size_t group_count;
        size_t prepared_count;
        struct result_line *prepared;
        size_t slot;
        size_t line;
        if (lines == NULL)
            return;
        data = kept_block == NULL ? "" : kept_block;
        length = kept_block == NULL ? 0 : kept_block_length;
        line_count = block_line_count(data, length);
        if (line_count == 0) {
            hand_back_a_result(NULL, 0, 0);
            return;
        }
        rows = calloc(line_count, sizeof *rows);
        if (rows == NULL)
            reject_fixed("count each group could not write the lines\n");
        fill_block_lines(data, length, rows, line_count);
        groups = calloc(line_count, sizeof *groups);
        if (groups == NULL) {
            free(rows);
            reject_fixed("count each group could not write the lines\n");
        }
        group_count = 0;
        size_t capacity;
        uint64_t key[2];
    block_hash_key(key);
    size_t *slots = block_slots(line_count, &capacity,
            "count each group could not write the lines\n");
        for (index = 0; index < line_count; index++) {
            size_t *slot = block_slot(slots, capacity, rows, index, key);
            if (*slot != 0) {
                /* Slots refer to input rows; group positions follow first-seen order. */
                groups[rows[*slot - 1].group].times += 1;
            } else {
                *slot = index + 1;
                rows[index].group = group_count;
                groups[group_count].row = index;
                groups[group_count].times = 1;
                group_count += 1;
            }
        }
        free(slots);
        if (group_count != 0 && count > (size_t)-1 / group_count) {
            free(groups);
            free(rows);
            reject_fixed("count each group could not write the lines\n");
        }
        prepared_count = group_count * count;
        prepared = calloc(prepared_count, sizeof *prepared);
        if (prepared == NULL) {
            free(groups);
            free(rows);
            reject_fixed("count each group could not write the lines\n");
        }
        slot = 0;
        for (index = 0; index < group_count; index++) {
            int wrote = snprintf(
                groups[index].digits, sizeof groups[index].digits,
                "%zu", groups[index].times
            );
            if (wrote < 1
                || (size_t)wrote >= sizeof groups[index].digits) {
                free(prepared);
                free(groups);
                free(rows);
                reject_fixed("count each group could not write the lines\n");
            }
            groups[index].digit_length = (size_t)wrote;
            for (line = 0; line < count; line++) {
                const char *text = lines[line].text;
                size_t line_length = lines[line].length;
                if (text != NULL
                    && same_word(text, line_length, "the group")) {
                    size_t row = groups[index].row;
                    prepared[slot].text = rows[row].text;
                    prepared[slot].length = rows[row].length;
                } else if (text != NULL
                    && same_word(text, line_length, "the count")) {
                    prepared[slot].text = groups[index].digits;
                    prepared[slot].length = groups[index].digit_length;
                } else {
                    prepared[slot].text = text;
                    prepared[slot].length = line_length;
                }
                slot += 1;
            }
        }
        hand_back_a_result(prepared, prepared_count, 0);
        return;
    }
    (void)lines;
    data = kept_block == NULL ? "" : kept_block;
    length = kept_block == NULL ? 0 : kept_block_length;
    line_count = block_line_count(data, length);
    if (line_count == 0)
        return;
    rows = calloc(line_count, sizeof *rows);
    if (rows == NULL)
        reject_fixed("count each group could not write the lines\n");
    fill_block_lines(data, length, rows, line_count);
    size_t capacity;
    uint64_t key[2];
    block_hash_key(key);
    size_t *slots = block_slots(line_count, &capacity,
        "count each group could not write the lines\n");
    for (index = 0; index < line_count; index++) {
        size_t *slot = block_slot(slots, capacity, rows, index, key);
        if (*slot != 0)
            continue;
        *slot = index + 1;
        if ((rows[index].length > 0
                && write_all(1, rows[index].text, rows[index].length) != 0)
            || write_all(1, "\n", 1) != 0) {
            free(rows);
            reject_fixed("count each group could not write the lines\n");
        }
    }
    free(slots);
    free(rows);
}

void hold_passed_lines(const struct result_line *lines, size_t count) {
    const char *data = kept_block == NULL ? "" : kept_block;
    size_t length = kept_block == NULL ? 0 : kept_block_length;
    char *name_copy;
    char *block_copy;
    if (lines == NULL || count != 1)
        return;
    name_copy = malloc(lines[0].length + 1);
    block_copy = malloc(length + 1);
    if (name_copy == NULL || block_copy == NULL) {
        free(name_copy);
        free(block_copy);
        reject_fixed("name a value could not keep the lines\n");
    }
    if (lines[0].length > 0 && lines[0].text != NULL)
        memcpy(name_copy, lines[0].text, lines[0].length);
    name_copy[lines[0].length] = '\0';
    if (length > 0)
        memcpy(block_copy, data, length);
    block_copy[length] = '\0';
    free(kept_passed_name);
    free(kept_passed);
    kept_passed_name = name_copy;
    kept_passed_name_length = lines[0].length;
    kept_passed = block_copy;
    kept_passed_length = length;
}

static int reject_field(const char *name, size_t length, int finish) {
    /* Piece 316. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "get one field could not find ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, name, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    static const char prefix[] = "get one field could not find ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, name, length);
    write_all(2, "\n", 1);
    exit(1);
}

static int reject_json_replace(const char *path, size_t length, int finish) {
    /* Piece 319. Finish 0 returns without a reason. The composer
       holds every other finish. */
    static const char prefix[] = "write JSON could not write ";
    return hand_reason_text(prefix, path, length, finish);
}

static int reject_json_input(int finish) {
    static const char reason[] = "write JSON could not use the input";
    return hand_reason_text(reason, NULL, 0, finish);
}

static int json_grow(char **out, size_t *length, size_t *capacity, size_t more) {
    size_t need;
    char *next;
    if (more > (size_t)-1 - *length - 1)
        return -1;
    need = *length + more + 1;
    if (need <= *capacity)
        return 0;
    if (*capacity > (size_t)-1 / 2)
        return -1;
    if (need < *capacity * 2)
        need = *capacity * 2;
    next = realloc(*out, need);
    if (next == NULL)
        return -1;
    *out = next;
    *capacity = need;
    return 0;
}

static int json_add_byte(
    char **out, size_t *length, size_t *capacity, unsigned char byte
) {
    if (json_grow(out, length, capacity, 1) != 0)
        return -1;
    (*out)[*length] = (char)byte;
    *length += 1;
    (*out)[*length] = '\0';
    return 0;
}

static int json_add_utf8(
    char **out, size_t *length, size_t *capacity, unsigned code
) {
    unsigned char buf[4];
    size_t count = 0;
    size_t index;
    if (code > 0x10FFFF)
        return -1;
    if (code < 0x80) {
        buf[0] = (unsigned char)code;
        count = 1;
    } else if (code < 0x800) {
        buf[0] = (unsigned char)(0xC0 | (code >> 6));
        buf[1] = (unsigned char)(0x80 | (code & 0x3F));
        count = 2;
    } else if (code < 0x10000) {
        buf[0] = (unsigned char)(0xE0 | (code >> 12));
        buf[1] = (unsigned char)(0x80 | ((code >> 6) & 0x3F));
        buf[2] = (unsigned char)(0x80 | (code & 0x3F));
        count = 3;
    } else {
        buf[0] = (unsigned char)(0xF0 | (code >> 18));
        buf[1] = (unsigned char)(0x80 | ((code >> 12) & 0x3F));
        buf[2] = (unsigned char)(0x80 | ((code >> 6) & 0x3F));
        buf[3] = (unsigned char)(0x80 | (code & 0x3F));
        count = 4;
    }
    for (index = 0; index < count; index++) {
        if (json_add_byte(out, length, capacity, buf[index]) != 0)
            return -1;
    }
    return 0;
}

static int json_hex_value(unsigned char c) {
    if (c >= '0' && c <= '9')
        return c - '0';
    if (c >= 'a' && c <= 'f')
        return c - 'a' + 10;
    if (c >= 'A' && c <= 'F')
        return c - 'A' + 10;
    return -1;
}

/* The quotes around a JSON string are not part of the field. */
static int json_decode_string(
    const char *data, size_t start, size_t end, char **out, size_t *out_length
) {
    size_t i;
    size_t last;
    size_t capacity = 8;
    char *text;
    if (end < start + 2 || data[start] != '"' || data[end - 1] != '"')
        return -1;
    i = start + 1;
    last = end - 1;
    text = malloc(capacity);
    if (text == NULL)
        return -1;
    text[0] = '\0';
    *out_length = 0;
    while (i < last) {
        unsigned char c = (unsigned char)data[i];
        if (c == '\\') {
            unsigned char escaped;
            if (i + 1 >= last) {
                free(text);
                return -1;
            }
            escaped = (unsigned char)data[i + 1];
            if (escaped == '"' || escaped == '\\' || escaped == '/') {
                if (json_add_byte(&text, out_length, &capacity, escaped) != 0) {
                    free(text);
                    return -1;
                }
                i += 2;
                continue;
            }
            if (escaped == 'b')
                escaped = '\b';
            else if (escaped == 'f')
                escaped = '\f';
            else if (escaped == 'n')
                escaped = '\n';
            else if (escaped == 'r')
                escaped = '\r';
            else if (escaped == 't')
                escaped = '\t';
            else if (escaped == 'u') {
                unsigned code = 0;
                int hex;
                if (i + 6 > last) {
                    free(text);
                    return -1;
                }
                for (hex = 0; hex < 4; hex++) {
                    int digit = json_hex_value((unsigned char)data[i + 2 + hex]);
                    if (digit < 0) {
                        free(text);
                        return -1;
                    }
                    code = (code << 4) | (unsigned)digit;
                }
                if (code >= 0xD800 && code <= 0xDBFF) {
                    unsigned low = 0;
                    if (i + 12 > last || data[i + 6] != '\\' || data[i + 7] != 'u') {
                        free(text);
                        return -1;
                    }
                    for (hex = 0; hex < 4; hex++) {
                        int digit = json_hex_value((unsigned char)data[i + 8 + hex]);
                        if (digit < 0) {
                            free(text);
                            return -1;
                        }
                        low = (low << 4) | (unsigned)digit;
                    }
                    if (low < 0xDC00 || low > 0xDFFF) {
                        free(text);
                        return -1;
                    }
                    code = 0x10000 + ((code - 0xD800) << 10) + low - 0xDC00;
                    i += 6;
                } else if (code >= 0xDC00 && code <= 0xDFFF) {
                    free(text);
                    return -1;
                }
                if (json_add_utf8(&text, out_length, &capacity, code) != 0) {
                    free(text);
                    return -1;
                }
                i += 6;
                continue;
            } else {
                free(text);
                return -1;
            }
            if (json_add_byte(&text, out_length, &capacity, escaped) != 0) {
                free(text);
                return -1;
            }
            i += 2;
            continue;
        }
        if (json_add_byte(&text, out_length, &capacity, c) != 0) {
            free(text);
            return -1;
        }
        i++;
    }
    *out = text;
    return 0;
}

static int json_key_matches(
    const char *data, size_t key_start, size_t key_end,
    const char *name, size_t name_length
) {
    char *text = NULL;
    size_t length = 0;
    int match;
    if (json_decode_string(data, key_start, key_end, &text, &length) != 0)
        return 0;
    match = length == name_length
        && (length == 0 || memcmp(text, name, length) == 0);
    free(text);
    return match;
}

/* The field's text is the value as it sits, except a string's quotes come off. */
static int json_object_field(
    const char *data, size_t length, const char *name, size_t name_length,
    size_t *value_start, size_t *value_end
) {
    size_t i = json_skip_ws(data, length, 0);
    size_t after;
    if (i >= length || data[i] != '{')
        return -1;
    after = json_value(data, length, i, 0);
    if (after == (size_t)-1 || json_skip_ws(data, length, after) != length)
        return -1;
    i++;
    i = json_skip_ws(data, length, i);
    if (i < length && data[i] == '}')
        return -1;
    for (;;) {
        size_t key_start;
        int match;
        if (i >= length || data[i] != '"')
            return -1;
        key_start = i;
        i = json_string(data, length, i);
        if (i == (size_t)-1)
            return -1;
        match = json_key_matches(data, key_start, i, name, name_length);
        i = json_skip_ws(data, length, i);
        if (i >= length || data[i] != ':')
            return -1;
        i = json_skip_ws(data, length, i + 1);
        *value_start = i;
        i = json_value(data, length, i, 1);
        if (i == (size_t)-1)
            return -1;
        if (match) {
            *value_end = i;
            return 0;
        }
        i = json_skip_ws(data, length, i);
        if (i < length && data[i] == ',') {
            i = json_skip_ws(data, length, i + 1);
            continue;
        }
        return -1;
    }
}

/* Piece 474. A string's quotes come off. No line break is added. */
static void write_field_text(
    const char *data, size_t value_start, size_t value_end
) {
    if (data[value_start] == '"') {
        char *text = NULL;
        size_t text_length = 0;
        if (json_decode_string(
                data, value_start, value_end, &text, &text_length
            ) != 0)
            reject_fixed("get one field could not write the lines\n");
        if (text_length > 0 && write_all(1, text, text_length) != 0) {
            free(text);
            reject_fixed("get one field could not write the lines\n");
        }
        free(text);
        return;
    }
    if (value_end > value_start
        && write_all(1, data + value_start, value_end - value_start) != 0)
        reject_fixed("get one field could not write the lines\n");
}

int get_one_field(
    const struct result_line *lines, size_t count, int show, int finish
) {
    const char *data = kept_block == NULL ? "" : kept_block;
    size_t length = kept_block == NULL ? 0 : kept_block_length;
    size_t value_start = 0;
    size_t value_end = 0;
    const char *name;
    size_t name_length;
    if (lines == NULL || count != 1)
        return 0;
    name = lines[0].text;
    name_length = lines[0].length;
    /* Piece 474. Show 3 reads that field from each kept JSON line. */
    if (show == 3) {
        size_t start = 0;
        if (length == 0)
            return 0;
        while (start < length) {
            size_t end = start;
            size_t line_start = 0;
            size_t line_end = 0;
            while (end < length && data[end] != '\n')
                end++;
            if (json_object_field(
                    data + start, end - start, name, name_length,
                    &line_start, &line_end
                ) != 0)
                return reject_field(name, name_length, finish);
            write_field_text(data + start, line_start, line_end);
            if (end == length)
                break;
            start = end + 1;
        }
        return 0;
    }
    if (json_object_field(
            data, length, name, name_length, &value_start, &value_end
        ) != 0)
        return reject_field(name, name_length, finish);
    /* Piece 316. Finish 2 keeps the later command's line.
       The field text stays off the screen and is not kept. */
    if (finish == 2)
        return 0;
    /* Piece 442. Show 0 keeps the field's raw value for the next field.
       A string keeps its quotes, so the next field can read an object. */
    if (show == 0) {
        size_t span = value_end - value_start;
        if (store_block(span == 0 ? "" : data + value_start, span) != 0)
            reject_fixed("get one field could not write the lines\n");
        return 0;
    }
    if (data[value_start] == '"') {
        char *text = NULL;
        size_t text_length = 0;
        if (json_decode_string(
                data, value_start, value_end, &text, &text_length
            ) != 0)
            reject_fixed("get one field could not write the lines\n");
        if (text_length > 0 && write_all(1, text, text_length) != 0) {
            free(text);
            reject_fixed("get one field could not write the lines\n");
        }
        free(text);
        return 0;
    }
    if (value_end > value_start
        && write_all(1, data + value_start, value_end - value_start) != 0)
        reject_fixed("get one field could not write the lines\n");
    return 0;
}

/* JSON Lines retains record boundaries and all whitespace inside strings. */
static int compact_json_records(
    const char *data, size_t length, char **out, size_t *out_length
) {
    char *text = malloc(length + 2);
    size_t used = 0;
    size_t i;
    int in_string = 0;
    int escape = 0;
    if (text == NULL)
        return -1;
    for (i = 0; i < length; i++) {
        unsigned char c = (unsigned char)data[i];
        if (in_string) {
            text[used++] = (char)c;
            if (escape)
                escape = 0;
            else if (c == '\\')
                escape = 1;
            else if (c == '"')
                in_string = 0;
        } else if (!json_ws(c) || c == '\n') {
            text[used++] = (char)c;
            if (c == '"')
                in_string = 1;
        }
    }
    if (used && text[used - 1] != '\n')
        text[used++] = '\n';
    text[used] = '\0';
    *out = text;
    *out_length = used;
    return 0;
}

int write_json(
    const struct result_line *lines, size_t count, int show, int finish, mode_t requested_mode
) {
    const char *kept = kept_block == NULL ? "" : kept_block;
    size_t kept_length = kept_block == NULL ? 0 : kept_block_length;
    const char *path;
    size_t path_length;
    char *path_copy;
    struct stat info;
    int per_line = 0;
    if (lines == NULL)
        return 0;
    if (count == 1) {
        path = lines[0].text;
        path_length = lines[0].length;
    } else if (
        count == 2 && same_word(lines[0].text, lines[0].length, "lines")
    ) {
        /* Piece 443. One value on each line, in a different file. */
        per_line = 1;
        path = lines[1].text;
        path_length = lines[1].length;
    } else {
        return 0;
    }
    path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return reject_json_replace(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';
    if (stat(path_copy, &info) == 0 && S_ISDIR(info.st_mode)) {
        free(path_copy);
        return reject_json_replace(path, path_length, finish);
    }
    if (per_line) {
        if (json_each_line(kept, kept_length) != 0) {
            free(path_copy);
            return reject_json_input(finish);
        }
    } else if (json_one(kept, 0, kept_length) != 0) {
        free(path_copy);
        return reject_json_input(finish);
    }
    {
        char *compact = NULL;
        size_t out_length = 0;
        const char *out;
        if (per_line) {
            if (compact_json_records(kept, kept_length, &compact, &out_length) != 0) {
                free(path_copy);
                return reject_json_input(finish);
            }
            out = compact;
        } else {
            if (store_json_value(kept, kept_length) != 0) {
                free(path_copy);
                return reject_json_input(finish);
            }
            out = kept_block;
            out_length = kept_block_length;
        }
        if (save_replaced_mode(path_copy, out, out_length, requested_mode) != 0) {
            free(compact);
            free(path_copy);
            return reject_json_replace(path, path_length, finish);
        }
        free(path_copy);
        if (compact != NULL) {
            free(kept_block);
            kept_block = compact;
            kept_block_length = out_length;
            compact = NULL;
        }
        /* Piece 319. Finish 2 keeps the later command's line.
           The JSON stays off the screen. The file was replaced. */
        if (finish == 2) {
            free(compact);
            return 0;
        }
        if (show == 0) {
            free(compact);
            return 0;
        }
        if (out_length > 0 && write_all(1, out, out_length) != 0) {
            free(compact);
            reject_fixed("write JSON could not write the lines\n");
        }
        free(compact);
    }
    return 0;
}

/* The seconds the local clock is ahead of UTC. A real zone stays
   within a day, so a year boundary moves the day by one. */
static int offset_for(const char *zone, time_t when, long *offset) {
    char *saved = NULL;
    int changed = 0;
    struct tm local_tm;
    struct tm utc_tm;
    int day;
    if (zone != NULL) {
        if (use_zone(zone, &saved, &changed) != 0)
            return -1;
    }
    if (localtime_r(&when, &local_tm) == NULL
        || gmtime_r(&when, &utc_tm) == NULL) {
        restore_zone(saved, changed);
        return -1;
    }
    if (local_tm.tm_year > utc_tm.tm_year)
        day = 1;
    else if (local_tm.tm_year < utc_tm.tm_year)
        day = -1;
    else
        day = local_tm.tm_yday - utc_tm.tm_yday;
    *offset = (long)day * 86400L
        + (long)(local_tm.tm_hour - utc_tm.tm_hour) * 3600L
        + (long)(local_tm.tm_min - utc_tm.tm_min) * 60L
        + (long)(local_tm.tm_sec - utc_tm.tm_sec);
    restore_zone(saved, changed);
    return 0;
}

/* Fixed intervals are aligned to epoch seconds, independently of the zone. */
static int next_from_midnight(
    time_t now, long nsec, int first, long offset, long period, time_t *tick
) {
    long long mod;
    long long add;
    if (period <= 0)
        return -1;
    (void)offset;
    mod = (long long)now % period;
    if (mod < 0)
        mod += period;
    if (first && nsec == 0 && mod == 0) {
        *tick = now;
        return 0;
    }
    add = (mod == 0) ? period : (period - mod);
    if (now > INT64_MAX - add)
        return -1;
    *tick = (time_t)((long long)now + add);
    return 0;
}

static void reject_clock_zone(const char *name, size_t length) {
    static const char prefix[] = "clock could not read the zone ";
    write_all(2, prefix, sizeof prefix - 1);
    if (name != NULL && length > 0)
        write_all(2, name, length);
    write_all(2, "\n", 1);
    exit(1);
}

extern time_t timegm(struct tm *tm);

/* Start with the offset before the scheduled day. This chooses the first
   occurrence during an overlap, even if now is in the second occurrence.
   In a spring gap use the pre-transition offset to shift by the gap. */
static int place_clock_tick(
    const char *zone, const struct tm *want, long offset_now, time_t *tick
) {
    struct tm placed;
    time_t as_utc;
    time_t guess;
    long offset_at = 0;
    long offset_placed = 0;
    long earlier;
    placed = *want;
    placed.tm_isdst = 0;
    as_utc = timegm(&placed);
    if (as_utc == (time_t)-1)
        return -1;
    if (offset_for(zone, as_utc - 86400, &offset_now) != 0)
        return -1;
    guess = as_utc - (time_t)offset_now;
    if (offset_for(zone, guess, &offset_at) != 0)
        return -1;
    if (offset_at == offset_now) {
        *tick = guess;
        return 0;
    }
    guess = as_utc - (time_t)offset_at;
    if (offset_for(zone, guess, &offset_placed) != 0)
        return -1;
    if (offset_placed == offset_at) {
        *tick = guess;
        return 0;
    }
    earlier = offset_now < offset_at ? offset_now : offset_at;
    *tick = as_utc - (time_t)earlier;
    return 0;
}

/* The next local time. weekday is 0 for Sunday through 6 for Saturday.
   A negative weekday is every day. zone NULL is the machine's zone.
   The call does not return from the clock; this only names the next tick. */
static int next_clock_time(
    time_t now, long nsec, int first, const char *zone,
    int hour, int minute, int second, int weekday, time_t *tick
) {
    long offset = 0;
    time_t local_now;
    struct tm civil;
    struct tm want;
    time_t unix_tick = 0;
    int delta;
    if (offset_for(zone, now, &offset) != 0)
        return -1;
    local_now = now + (time_t)offset;
    if (gmtime_r(&local_now, &civil) == NULL)
        return -1;
    want = civil;
    want.tm_hour = hour;
    want.tm_min = minute;
    want.tm_sec = second;
    want.tm_isdst = 0;
    if (weekday >= 0) {
        delta = (weekday - civil.tm_wday + 7) % 7;
        want.tm_mday += delta;
    }
    if (place_clock_tick(zone, &want, offset, &unix_tick) != 0)
        return -1;
    if (unix_tick < now || (unix_tick == now && !(first && nsec == 0))) {
        want.tm_mday += (weekday >= 0) ? 7 : 1;
        if (place_clock_tick(zone, &want, offset, &unix_tick) != 0)
            return -1;
    }
    if (unix_tick < now)
        return -1;
    *tick = unix_tick;
    return 0;
}

/* Piece 389. Kind 4 sleeps until a later tick. A short run does not
   fire. The call does not return. */
static int run_clock_later(
    const struct result_line *lines, size_t count
) {
    int first = 1;
    int mode = 0;
    long period = 0;
    int hour = 0;
    int minute = 0;
    int second = 0;
    int weekday = -1;
    const struct result_line *body;
    if (lines == NULL || count != 2)
        return 0;
    body = &lines[1];
    if (same_word(lines[0].text, lines[0].length, "every day at 07:00")) {
        mode = 2;
        hour = 7;
    } else if (same_word(
        lines[0].text, lines[0].length, "every day at 07:00:05"
    )) {
        mode = 2;
        hour = 7;
        second = 5;
    } else if (same_word(
        lines[0].text, lines[0].length, "every Monday at 07:00"
    )) {
        mode = 3;
        hour = 7;
        weekday = 1;
    } else if (same_word(lines[0].text, lines[0].length, "every 1 hour")) {
        mode = 1;
        period = 3600;
    } else if (same_word(
        lines[0].text, lines[0].length, "every 5 minutes"
    )) {
        mode = 1;
        period = 300;
    } else if (same_word(
        lines[0].text, lines[0].length, "every 7 minutes"
    )) {
        mode = 1;
        period = 420;
    } else {
        return 0;
    }
    for (;;) {
        struct timespec now;
        struct timespec next;
        long offset = 0;
        int rc;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0)
            return 0;
        if (offset_for(NULL, now.tv_sec, &offset) != 0)
            return 0;
        if (mode == 1) {
            rc = next_from_midnight(
                now.tv_sec, now.tv_nsec, first, offset, period, &next.tv_sec
            );
        } else {
            rc = next_clock_time(
                now.tv_sec, now.tv_nsec, first, NULL,
                hour, minute, second, weekday, &next.tv_sec
            );
        }
        if (rc != 0)
            return 0;
        next.tv_nsec = 0;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0)
            return 0;
        if (body->length > 0 && body->text != NULL) {
            if (write_all(1, body->text, body->length) != 0)
                return 0;
        }
        if (write_all(1, "\n", 1) != 0)
            return 0;
    }
}

/* Piece 388. every 2 seconds, counted from midnight. Kind 2 uses the
   machine's zone. Kind 3 reads UTC. The call does not return. */
static int run_clock_span(
    const struct result_line *lines, size_t count, int kind
) {
    int first = 1;
    char *zone = NULL;
    const struct result_line *body;
    long period = 2;
    if (lines == NULL)
        return 0;
    if (kind == 2) {
        if (count != 2)
            return 0;
        body = &lines[1];
    } else if (kind == 3) {
        if (count != 3)
            return 0;
        if (!zone_is_file(lines[1].text, lines[1].length))
            reject_clock_zone(lines[1].text, lines[1].length);
        zone = copy_span(lines[1].text, lines[1].length);
        if (zone == NULL)
            return 0;
        body = &lines[2];
    } else {
        return 0;
    }
    if (!same_word(lines[0].text, lines[0].length, "every 2 seconds")) {
        free(zone);
        return 0;
    }
    for (;;) {
        struct timespec now;
        struct timespec next;
        long offset = 0;
        int rc;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0) {
            free(zone);
            return 0;
        }
        if (offset_for(zone, now.tv_sec, &offset) != 0) {
            free(zone);
            return 0;
        }
        if (next_from_midnight(
            now.tv_sec, now.tv_nsec, first, offset, period, &next.tv_sec
        ) != 0) {
            free(zone);
            return 0;
        }
        next.tv_nsec = 0;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0) {
            free(zone);
            return 0;
        }
        if (body->length > 0 && body->text != NULL) {
            if (write_all(1, body->text, body->length) != 0) {
                free(zone);
                return 0;
            }
        }
        if (write_all(1, "\n", 1) != 0) {
            free(zone);
            return 0;
        }
    }
}

/* Piece 391. every 5 minutes in UTC. Kind 5. The call does not return. */
static int run_clock_five(
    const struct result_line *lines, size_t count
) {
    int first = 1;
    char *zone;
    const struct result_line *body;
    if (lines == NULL || count != 3)
        return 0;
    if (!same_word(lines[0].text, lines[0].length, "every 5 minutes"))
        return 0;
    if (!same_word(lines[1].text, lines[1].length, "UTC"))
        return 0;
    if (!zone_is_file(lines[1].text, lines[1].length))
        reject_clock_zone(lines[1].text, lines[1].length);
    zone = copy_span(lines[1].text, lines[1].length);
    if (zone == NULL)
        return 0;
    body = &lines[2];
    for (;;) {
        struct timespec now;
        struct timespec next;
        long offset = 0;
        int rc;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0) {
            free(zone);
            return 0;
        }
        if (offset_for(zone, now.tv_sec, &offset) != 0) {
            free(zone);
            return 0;
        }
        if (next_from_midnight(
            now.tv_sec, now.tv_nsec, first, offset, 300, &next.tv_sec
        ) != 0) {
            free(zone);
            return 0;
        }
        next.tv_nsec = 0;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0) {
            free(zone);
            return 0;
        }
        if (body->length > 0 && body->text != NULL) {
            if (write_all(1, body->text, body->length) != 0) {
                free(zone);
                return 0;
            }
        }
        if (write_all(1, "\n", 1) != 0) {
            free(zone);
            return 0;
        }
    }
}

/* Piece 486. The five clocks on the clock page. Kind 6. The call does
   not return. The every-1-second zone line is not read. */
static int run_clock_page(
    const struct result_line *lines, size_t count
) {
    int first = 1;
    char *zone;
    if (lines == NULL || count != 12)
        return 0;
    if (!same_word(lines[0].text, lines[0].length, "every 5 minutes"))
        return 0;
    if (!same_word(lines[1].text, lines[1].length, "UTC"))
        return 0;
    if (!same_word(lines[3].text, lines[3].length, "every Monday at 07:00"))
        return 0;
    if (!same_word(lines[5].text, lines[5].length, "every day at 07:00:05"))
        return 0;
    if (!same_word(lines[7].text, lines[7].length, "every 1 hour"))
        return 0;
    if (!same_word(lines[9].text, lines[9].length, "every 1 second"))
        return 0;
    if (!same_word(lines[10].text, lines[10].length, "UTC"))
        return 0;
    if (!zone_is_file(lines[1].text, lines[1].length))
        reject_clock_zone(lines[1].text, lines[1].length);
    zone = copy_span(lines[1].text, lines[1].length);
    if (zone == NULL)
        return 0;
    for (;;) {
        struct timespec now;
        struct timespec next;
        long utc_offset = 0;
        long local_offset = 0;
        time_t five_tick = 0;
        time_t monday_tick = 0;
        time_t daily_tick = 0;
        time_t hour_tick = 0;
        time_t second_tick = 0;
        time_t soonest;
        time_t ticks[5];
        int bodies[5];
        int slot;
        int rc;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0) {
            free(zone);
            return 0;
        }
        if (offset_for(zone, now.tv_sec, &utc_offset) != 0) {
            free(zone);
            return 0;
        }
        if (offset_for(NULL, now.tv_sec, &local_offset) != 0) {
            free(zone);
            return 0;
        }
        if (first && now.tv_nsec == 0)
            second_tick = now.tv_sec;
        else
            second_tick = now.tv_sec + 1;
        if (next_from_midnight(
            now.tv_sec, now.tv_nsec, first, utc_offset, 300, &five_tick
        ) != 0) {
            free(zone);
            return 0;
        }
        if (next_clock_time(
            now.tv_sec, now.tv_nsec, first, NULL,
            7, 0, 0, 1, &monday_tick
        ) != 0) {
            free(zone);
            return 0;
        }
        if (next_clock_time(
            now.tv_sec, now.tv_nsec, first, NULL,
            7, 0, 5, -1, &daily_tick
        ) != 0) {
            free(zone);
            return 0;
        }
        if (next_from_midnight(
            now.tv_sec, now.tv_nsec, first, local_offset, 3600, &hour_tick
        ) != 0) {
            free(zone);
            return 0;
        }
        soonest = second_tick;
        if (five_tick < soonest)
            soonest = five_tick;
        if (monday_tick < soonest)
            soonest = monday_tick;
        if (daily_tick < soonest)
            soonest = daily_tick;
        if (hour_tick < soonest)
            soonest = hour_tick;
        ticks[0] = five_tick;
        ticks[1] = monday_tick;
        ticks[2] = daily_tick;
        ticks[3] = hour_tick;
        ticks[4] = second_tick;
        bodies[0] = 2;
        bodies[1] = 4;
        bodies[2] = 6;
        bodies[3] = 8;
        bodies[4] = 11;
        next.tv_sec = soonest;
        next.tv_nsec = 0;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0) {
            free(zone);
            return 0;
        }
        for (slot = 0; slot < 5; slot++) {
            const struct result_line *body;
            if (ticks[slot] != soonest)
                continue;
            body = &lines[bodies[slot]];
            if (body->length > 0 && body->text != NULL) {
                if (write_all(1, body->text, body->length) != 0) {
                    free(zone);
                    return 0;
                }
            }
            if (write_all(1, "\n", 1) != 0) {
                free(zone);
                return 0;
            }
        }
    }
}

/* Piece 386. every 1 second writes one hand-back line and keeps going.
   The next tick is the following whole second. Kind 0 is this shape.
   Piece 387. Kind 1 pauses on the middle line, then writes the last
   line. A tick during that pause is skipped. Finish stays 1.
   The call does not return. */
int run_clock(
    const struct result_line *lines, size_t count, int finish, int kind
) {
    int first = 1;
    int pausing = 0;
    const struct result_line *body;
    (void)finish;
    if (kind == 6)
        return run_clock_page(lines, count);
    if (kind == 2 || kind == 3)
        return run_clock_span(lines, count, kind);
    if (kind == 4)
        return run_clock_later(lines, count);
    if (kind == 5)
        return run_clock_five(lines, count);
    if (lines == NULL)
        return 0;
    if (kind == 0) {
        if (count != 2)
            return 0;
        body = &lines[1];
    } else if (kind == 1) {
        if (count != 3)
            return 0;
        pausing = 1;
        body = &lines[2];
    } else {
        return 0;
    }
    if (!same_word(lines[0].text, lines[0].length, "every 1 second"))
        return 0;
    for (;;) {
        struct timespec now;
        struct timespec next;
        int rc;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0)
            return 0;
        next.tv_nsec = 0;
        if (first && now.tv_nsec == 0)
            next.tv_sec = now.tv_sec;
        else
            next.tv_sec = now.tv_sec + 1;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0)
            return 0;
        if (pausing && wait_seconds(&lines[1], 1, 0) != 0)
            return 0;
        if (body->length > 0 && body->text != NULL) {
            if (write_all(1, body->text, body->length) != 0)
                return 0;
        }
        if (write_all(1, "\n", 1) != 0)
            return 0;
    }
}

/* Piece 392. One GET route answers 200. The body is the hand-back
   line. The listen keeps going. A request that does not match closes.
   A port that cannot be opened returns. Finish stays 1.
   The call does not return while the port is open. */

static int span_eq(
    const char *left, size_t left_length,
    const char *right, size_t right_length
) {
    if (left_length != right_length)
        return 0;
    if (left_length == 0)
        return 1;
    if (left == NULL || right == NULL)
        return 0;
    return memcmp(left, right, left_length) == 0;
}

static int port_number(const char *text, size_t length, int *port) {
    size_t index;
    unsigned long value = 0;
    if (text == NULL) return -1;
    length = role_length(text, length);
    if (length == 0 || length > 5)
        return -1;
    for (index = 0; index < length; index++) {
        if (text[index] < '0' || text[index] > '9')
            return -1;
        value = value * 10u + (unsigned)(text[index] - '0');
    }
    if (value < 1ul || value > 65535ul)
        return -1;
    *port = (int)value;
    return 0;
}

static int open_listen(int port, int *server) {
    int fd;
    int on = 1;
    struct sockaddr_in addr;
    fd = socket(AF_INET, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return -1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &on, sizeof on);
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons((uint16_t)port);
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) != 0
        || listen(fd, 16) != 0) {
        close(fd);
        return -1;
    }
    *server = fd;
    return 0;
}

/* One client is answered at a time. Reading one request has 5 seconds
   in all, and sending the reply has its own 5 seconds. Neither clock
   starts again as bytes move. When the time runs out the client is
   dropped, so the next client can be answered. The listen binds
   127.0.0.1. The listen ignores SIGPIPE, so a client that
   closes during the reply does not kill the process. That write fails
   and the client is dropped.
   1 when fd is ready for events before the deadline. 0 when the
   deadline has passed. -1 when the wait fails. */
static int listen_ready(int fd, const struct timespec *deadline, short events) {
    for (;;) {
        struct pollfd ready;
        int wait_ms = fetch_remaining_ms(deadline);
        int waited;
        if (wait_ms < 0)
            return -1;
        if (wait_ms == 0)
            return 0;
        ready.fd = fd;
        ready.events = events;
        ready.revents = 0;
        waited = poll(&ready, 1, wait_ms);
        if (waited < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (waited == 0)
            return 0;
        return 1;
    }
}

/* Write every byte on one reply deadline. A blocking write of the
   whole reply waits until the client reads it, so the socket is made
   non-blocking and poll owns the wait. A short write keeps the same
   deadline. EPIPE means the client has closed. */
static int write_until(
    int fd, const char *text, size_t length, const struct timespec *deadline
) {
    int flags = fcntl(fd, F_GETFL, 0);
    size_t done = 0;
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) != 0)
        return -1;
    while (done < length) {
        ssize_t wrote;
        if (listen_ready(fd, deadline, POLLOUT) != 1)
            return -1;
        wrote = write(fd, text + done, length - done);
        if (wrote < 0) {
            if (errno == EINTR || errno == EAGAIN || errno == EWOULDBLOCK)
                continue;
            return -1;
        }
        if (wrote == 0)
            return -1;
        done += (size_t)wrote;
    }
    return 0;
}

static int send_http(
    int fd, int status, const char *reason, const char *body, size_t length
) {
    char head[128];
    int wrote;
    struct timespec deadline;
    if (reason == NULL)
        reason = "";
    wrote = snprintf(
        head, sizeof head,
        "HTTP/1.1 %d %s\r\nContent-Length: %zu\r\nConnection: close\r\n\r\n",
        status, reason, length
    );
    if (wrote < 0 || (size_t)wrote >= sizeof head)
        return -1;
    /* The 5 seconds cover this whole reply, headers and body. */
    if (fetch_deadline(&deadline, 5) != 0)
        return -1;
    if (write_until(fd, head, (size_t)wrote, &deadline) != 0)
        return -1;
    if (length == 0)
        return 0;
    if (body == NULL)
        return -1;
    return write_until(fd, body, length, &deadline);
}

static int header_end_at(const char *buf, size_t used, size_t *end) {
    size_t index;
    for (index = 0; index + 3 < used; index++) {
        if (buf[index] == '\r' && buf[index + 1] == '\n'
            && buf[index + 2] == '\r' && buf[index + 3] == '\n') {
            *end = index + 4;
            return 0;
        }
    }
    return -1;
}

static int header_name_is(
    const char *line, size_t length, const char *name
) {
    size_t name_length = strlen(name);
    size_t index;
    if (length < name_length)
        return 0;
    for (index = 0; index < name_length; index++) {
        char letter = line[index];
        if (letter >= 'A' && letter <= 'Z')
            letter = (char)(letter - 'A' + 'a');
        if (letter != name[index])
            return 0;
    }
    return 1;
}

static int is_http_tchar(unsigned char c) {
    if ((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')
        || (c >= '0' && c <= '9')) return 1;
    switch (c) {
        case '!': case '#': case '$': case '%': case '&': case '\'':
        case '*': case '+': case '-': case '.': case '^': case '_':
        case '`': case '|': case '~': return 1;
        default: return 0;
    }
}

static int request_body_headers(
    const char *buf, size_t header_end, size_t *length, int *chunked
) {
    size_t index = 0;
    int first = 1, has_length = 0;
    *length = 0;
    *chunked = 0;
    while (index < header_end) {
        size_t line = index, line_end, colon, value;
        size_t parsed = 0;
        while (index < header_end && buf[index] != '\n') index++;
        if (index == header_end || index == line || buf[index - 1] != '\r') return -1;
        line_end = index - 1;
        index++;
        if (first) {
            for (size_t k = line; k < line_end; k++) {
                unsigned char c = (unsigned char)buf[k];
                if (c < 0x20 || c == 0x7f) return -1;
            }
            first = 0;
            continue;
        }
        if (line_end == line) continue;
        colon = line;
        while (colon < line_end && buf[colon] != ':') colon++;
        if (colon == line || colon == line_end) return -1;
        for (size_t k = line; k < line_end; k++) {
            unsigned char c = (unsigned char)buf[k];
            if ((k < colon && !is_http_tchar(c))
                || (c == 0x7f || (c < 0x20 && (k <= colon || c != '\t'))))
                return -1;
        }
        value = colon + 1;
        while (value < line_end && (buf[value] == ' ' || buf[value] == '\t')) value++;
        while (line_end > value && (buf[line_end - 1] == ' ' || buf[line_end - 1] == '\t')) line_end--;
        if (colon - line == 14 && header_name_is(buf + line, colon - line, "content-length")) {
            if (value == line_end) return -1;
            for (size_t k = value; k < line_end; k++) {
                unsigned digit;
                if (buf[k] < '0' || buf[k] > '9') return -1;
                digit = (unsigned)(buf[k] - '0');
                if (parsed > (SIZE_MAX - digit) / 10) return -1;
                parsed = parsed * 10 + digit;
            }
            if (has_length && parsed != *length) return -1;
            *length = parsed;
            has_length = 1;
        } else if (colon - line == 17 && header_name_is(buf + line, colon - line, "transfer-encoding")) {
            static const char word[] = "chunked";
            if (*chunked || line_end - value != sizeof word - 1) return -1;
            for (size_t k = 0; k < sizeof word - 1; k++) {
                char c = buf[value + k];
                if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
                if (c != word[k]) return -1;
            }
            *chunked = 1;
        }
    }
    return *chunked && has_length ? -1 : 0;
}

static int request_read_more(
    int fd, char **buf, size_t *used, size_t *cap,
    const struct timespec *deadline, size_t wanted
) {
    /* Allow at most one header and one encoded body in the input buffer. */
    const size_t max_input = 65536u + 16777216u;
    if (wanted > max_input) return -1;
    while (*used < wanted) {
        ssize_t got;
        if (*used == *cap) {
            size_t next_cap = *cap > SIZE_MAX / 2 ? SIZE_MAX : *cap * 2;
            char *next;
            if (next_cap > max_input) next_cap = max_input;
            if (next_cap == *cap) return -1;
            next = realloc(*buf, next_cap);
            if (next == NULL) return -1;
            *buf = next;
            *cap = next_cap;
        }
        if (listen_ready(fd, deadline, POLLIN) != 1) return -1;
        got = read(fd, *buf + *used, *cap - *used);
        if (got < 0) {
            if (errno == EINTR || errno == EAGAIN) continue;
            return -1;
        }
        if (got == 0) return -1;
        *used += (size_t)got;
    }
    return 0;
}

static int request_line_end(
    int fd, char **buf, size_t *used, size_t *cap,
    const struct timespec *deadline, size_t from, size_t *line_end
) {
    for (;;) {
        for (size_t k = from; k < *used; k++) {
            if ((*buf)[k] == '\n') {
                if (k == from || (*buf)[k - 1] != '\r') return -1;
                *line_end = k - 1;
                return 0;
            }
        }
        if (*used == SIZE_MAX || request_read_more(fd, buf, used, cap, deadline, *used + 1) != 0)
            return -1;
    }
}

static int request_target(
    const char *buf, size_t header_end,
    const char **method, size_t *method_length,
    const char **path, size_t *path_length
) {
    size_t index = 0;
    size_t path_at;
    if (header_end == 0)
        return -1;
    while (index < header_end && (unsigned char)buf[index] > 0x20
        && (unsigned char)buf[index] != 0x7f)
        index++;
    if (index == 0 || index >= header_end || buf[index] != ' ')
        return -1;
    *method = buf;
    *method_length = index;
    index++;
    path_at = index;
    while (index < header_end && (unsigned char)buf[index] > 0x20
        && (unsigned char)buf[index] != 0x7f)
        index++;
    if (index == path_at || index >= header_end || buf[index] != ' ')
        return -1;
    *path = buf + path_at;
    *path_length = index - path_at;
    index++;
    if (header_end - index < 10 || memcmp(buf + index, "HTTP/1.", 7) != 0
        || (buf[index + 7] != '0' && buf[index + 7] != '1')
        || buf[index + 8] != '\r' || buf[index + 9] != '\n')
        return -1;
    return 0;
}

static int read_request(
    int fd, char **block, size_t *block_length, size_t *header_end,
    const char **req_body, size_t *req_body_length
) {
    const size_t max_header = 65536u, max_body = 16777216u;
    char *buf = NULL, *decoded = NULL;
    size_t used = 0, cap = 8192, end = 0, body = 0, decoded_cap = 0;
    int chunked = 0;
    struct timespec deadline;
    if (fetch_deadline(&deadline, 5) != 0) return -1;
    buf = malloc(cap);
    if (buf == NULL) return -1;
    while (header_end_at(buf, used, &end) != 0) {
        if (used >= max_header || request_read_more(fd, &buf, &used, &cap, &deadline, used + 1) != 0)
            goto failed_request;
    }
    if (end > max_header) goto failed_request;
    if (request_body_headers(buf, end, &body, &chunked) != 0)
        goto failed_request;
    if (chunked) {
        size_t pos = end;
        body = 0;
        for (;;) {
            size_t line_end, size = 0, k;
            if (request_line_end(fd, &buf, &used, &cap, &deadline, pos, &line_end) != 0)
                goto failed_request;
            k = pos;
            while (k < line_end && buf[k] != ';') {
                unsigned digit;
                unsigned char c = (unsigned char)buf[k++];
                if (c >= '0' && c <= '9') digit = c - '0';
                else if (c >= 'a' && c <= 'f') digit = c - 'a' + 10;
                else if (c >= 'A' && c <= 'F') digit = c - 'A' + 10;
                else goto failed_request;
                if (size > (SIZE_MAX - digit) / 16) goto failed_request;
                size = size * 16 + digit;
            }
            if (k == pos || (k < line_end && buf[k] == ';' && k + 1 == line_end))
                goto failed_request;
            pos = line_end + 2;
            if (pos > end + max_body) goto failed_request;
            if (size == 0) {
                for (;;) {
                    if (request_line_end(fd, &buf, &used, &cap, &deadline, pos, &line_end) != 0)
                        goto failed_request;
                    if (line_end > end + max_body - 2) goto failed_request;
                    if (line_end == pos) goto complete_request;
                    pos = line_end + 2;
                    if (pos > end + max_body) goto failed_request;
                }
            }
            if (pos > end + max_body - 2 || size > max_body - body
                || size > end + max_body - pos - 2)
                goto failed_request;
            if (size > SIZE_MAX - pos - 2 || size > SIZE_MAX - body)
                goto failed_request;
            if (request_read_more(fd, &buf, &used, &cap, &deadline, pos + size + 2) != 0)
                goto failed_request;
            if (buf[pos + size] != '\r' || buf[pos + size + 1] != '\n')
                goto failed_request;
            if (body + size > decoded_cap) {
                size_t next_cap = decoded_cap ? decoded_cap : 8192;
                char *next;
                while (next_cap < body + size) {
                    if (next_cap > SIZE_MAX / 2) { next_cap = body + size; break; }
                    next_cap *= 2;
                }
                next = realloc(decoded, next_cap);
                if (next == NULL) goto failed_request;
                decoded = next;
                decoded_cap = next_cap;
            }
            memcpy(decoded + body, buf + pos, size);
            body += size;
            pos += size + 2;
        }
    }
    if (body > max_body || body > SIZE_MAX - end) goto failed_request;
    if (request_read_more(fd, &buf, &used, &cap, &deadline, end + body) != 0)
        goto failed_request;
    goto return_request;

complete_request:
    if (body > SIZE_MAX - end) goto failed_request;
    if (end + body > cap) {
        char *next = realloc(buf, end + body);
        if (next == NULL) goto failed_request;
        buf = next;
    }
    if (body) memcpy(buf + end, decoded, body);
return_request:
    free(decoded);
    *block = buf;
    *block_length = end + body;
    *header_end = end;
    *req_body = body ? buf + end : NULL;
    *req_body_length = body;
    return 0;
failed_request:
    free(decoded);
    free(buf);
    return -1;
}

static void reject_listen_port(const char *port, size_t length) {
    static const char prefix[] = "listen for HTTP could not listen on ";
    write_all(2, prefix, sizeof prefix - 1);
    if (port != NULL && length > 0)
        write_all(2, port, length);
    write_all(2, "\n", 1);
    exit(1);
}

/* D335. Copy a stored password into the mail secret. Returns 1 when the
   password is empty, has a second line, or contains a zero byte. Does not
   exit, so a block can contain the failure. */
static int take_mail_secret(
    const char *name, size_t name_len, const char *data, size_t len
) {
    size_t cut = len;
    size_t index;
    char *name_copy;
    char *secret_copy;
    if (data == NULL)
        data = "";
    if (len > 0 && data[len - 1] == '\n')
        cut = len - 1;
    if (cut == 0)
        return 1;
    for (index = 0; index < cut; index++) {
        if (data[index] == '\0' || data[index] == '\n')
            return 1;
    }
    name_copy = copy_c_string(name == NULL ? "" : name, name_len);
    secret_copy = copy_c_string(data, cut);
    if (name_copy == NULL || secret_copy == NULL) {
        free(name_copy);
        free(secret_copy);
        return 1;
    }
    free(kept_secret_name);
    free(kept_secret);
    kept_secret_name = name_copy;
    kept_secret_name_length = name_len;
    kept_secret = secret_copy;
    kept_secret_length = cut;
    return 0;
}

