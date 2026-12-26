static int whole_number_text(const char *text, size_t length, long long *out) {
    size_t index = 0;
    int negative = 0;
    unsigned long long magnitude = 0;
    if (length == 0)
        return 0;
    if (text[0] == '-') {
        negative = 1;
        index = 1;
    }
    if (index == length)
        return 0;
    while (index < length) {
        unsigned digit;
        if (text[index] < '0' || text[index] > '9')
            return 0;
        digit = (unsigned)(text[index] - '0');
        if (magnitude > (18446744073709551615ULL - digit) / 10)
            return 0;
        magnitude = magnitude * 10 + digit;
        index++;
    }
    if (negative) {
        if (magnitude > 9223372036854775808ULL)
            return 0;
        if (magnitude == 9223372036854775808ULL)
            *out = (-9223372036854775807LL) - 1;
        else
            *out = -(long long)magnitude;
    } else {
        if (magnitude > 9223372036854775807ULL)
            return 0;
        *out = (long long)magnitude;
    }
    return 1;
}

static int order_bytes(
    const char *left, size_t left_length, const char *right, size_t right_length
) {
    size_t shared = left_length < right_length ? left_length : right_length;
    int diff = 0;
    if (shared > 0)
        diff = memcmp(left, right, shared);
    if (diff != 0)
        return diff;
    if (left_length < right_length)
        return -1;
    if (left_length > right_length)
        return 1;
    return 0;
}

static int same_word(const char *word, size_t length, const char *text) {
    size_t text_length = strlen(text);
    if (length != text_length)
        return 0;
    return memcmp(word, text, length) == 0;
}

static int same_bytes(const char *text, size_t length, const char *word) {
    size_t word_length;
    if (text == NULL || word == NULL)
        return 0;
    word_length = strlen(word);
    if (length != word_length)
        return 0;
    return memcmp(text, word, length) == 0;
}

static int same_arg(
    const char *arg, const char *text, size_t start, size_t length
) {
    if (arg == NULL || length == 0)
        return 0;
    return strlen(arg) == length && memcmp(arg, text + start, length) == 0;
}

static int line_has_arg(const struct result_line *line, const char *arg) {
    size_t cursor = 0;
    if (line == NULL || line->text == NULL || arg == NULL)
        return 0;
    while (cursor < line->length) {
        size_t word = cursor;
        size_t word_length;
        while (word < line->length && line->text[word] == ' ')
            word++;
        cursor = word;
        while (cursor < line->length && line->text[cursor] != ' ')
            cursor++;
        word_length = cursor - word;
        if (word_length == 0)
            break;
        if (same_arg(arg, line->text, word, word_length))
            return 1;
    }
    return 0;
}

static int listed_switch(
    const struct result_line *lines, int pair_count, const char *arg
) {
    int cursor;
    if (arg == NULL)
        return 0;
    for (cursor = 0; cursor < pair_count; cursor++) {
        if (line_has_arg(&lines[cursor * 2], arg))
            return 1;
    }
    return 0;
}

static void drop_switch_word(void) {
    free(kept_switch_word);
    kept_switch_word = NULL;
    kept_switch_word_length = 0;
}

static void clear_arg_kept(void) {
    size_t index;
    for (index = 0; index < arg_kept_count; index++) {
        free(arg_kept_list[index].name);
        free(arg_kept_list[index].value);
    }
    free(arg_kept_list);
    arg_kept_list = NULL;
    arg_kept_count = 0;
}

static void remember_arg(
    const char *name, size_t name_len, const char *value, size_t value_len
) {
    size_t index;
    char *copy;
    struct arg_kept *grown;
    if (name == NULL || name_len == 0)
        return;
    for (index = 0; index < arg_kept_count; index++) {
        if (arg_kept_list[index].name_len == name_len
            && memcmp(arg_kept_list[index].name, name, name_len) == 0) {
            copy = malloc(value_len + 1);
            if (copy == NULL)
                exit(1);
            if (value_len > 0 && value != NULL)
                memcpy(copy, value, value_len);
            copy[value_len] = '\0';
            free(arg_kept_list[index].value);
            arg_kept_list[index].value = copy;
            arg_kept_list[index].value_len = value_len;
            return;
        }
    }
    grown = realloc(arg_kept_list, (arg_kept_count + 1) * sizeof *grown);
    if (grown == NULL)
        exit(1);
    arg_kept_list = grown;
    arg_kept_list[arg_kept_count].name = malloc(name_len + 1);
    arg_kept_list[arg_kept_count].value = malloc(value_len + 1);
    if (arg_kept_list[arg_kept_count].name == NULL
        || arg_kept_list[arg_kept_count].value == NULL)
        exit(1);
    memcpy(arg_kept_list[arg_kept_count].name, name, name_len);
    arg_kept_list[arg_kept_count].name[name_len] = '\0';
    arg_kept_list[arg_kept_count].name_len = name_len;
    if (value_len > 0 && value != NULL)
        memcpy(arg_kept_list[arg_kept_count].value, value, value_len);
    arg_kept_list[arg_kept_count].value[value_len] = '\0';
    arg_kept_list[arg_kept_count].value_len = value_len;
    arg_kept_count++;
}

static void remember_spellings(
    const struct result_line *line, const char *value, size_t value_len
) {
    size_t word = 0;
    if (line == NULL || line->text == NULL)
        return;
    while (word < line->length) {
        size_t cursor = word;
        while (cursor < line->length && line->text[cursor] == ' ')
            cursor++;
        word = cursor;
        while (cursor < line->length && line->text[cursor] != ' ')
            cursor++;
        if (cursor == word)
            break;
        remember_arg(line->text + word, cursor - word, value, value_len);
        word = cursor;
    }
}

static int argument_value(
    const char *spelling, size_t spelling_len, const char **text, size_t *length
) {
    size_t index;
    for (index = 0; index < arg_kept_count; index++) {
        if (arg_kept_list[index].name_len == spelling_len
            && (spelling_len == 0
                || memcmp(arg_kept_list[index].name, spelling, spelling_len) == 0)) {
            *text = arg_kept_list[index].value == NULL ? "" : arg_kept_list[index].value;
            *length = arg_kept_list[index].value_len;
            return 1;
        }
    }
    return 0;
}

static void keep_switch_value(const char *word) {
    /* Piece 416. The next word is the value, including past 31 letters.
       Piece 422. That word stays out of the finished-command note. */
    size_t length = strlen(word);
    drop_switch_word();
    if (length < sizeof kept_switch) {
        memcpy(kept_switch, word, length + 1);
        return;
    }
    kept_switch_word = malloc(length + 1);
    if (kept_switch_word == NULL) {
        kept_switch[0] = '\0';
        return;
    }
    memcpy(kept_switch_word, word, length + 1);
    kept_switch_word_length = length;
    kept_switch[0] = '\0';
}

static void status_bytes(const char **text, size_t *length) {
    if (switch_kept) {
        if (kept_switch_word != NULL) {
            *text = kept_switch_word;
            *length = kept_switch_word_length;
            return;
        }
        *text = kept_switch;
        *length = strlen(kept_switch);
        return;
    }
    *text = kept_status;
    *length = strlen(kept_status);
}

/* The reason is written here. The composer holds it, so a block or a
   retry can contain it. D348. */
static int reject_argument(const char *prefix, const char *word) {
    const char *text = "";
    size_t length = 0;
    if (word != NULL && word[0] != '\0') {
        text = word;
        length = strlen(word);
    }
    return hand_reason_text(prefix, text, length, 4);
}

static int read_two_switches(
    const struct result_line *lines, size_t count, int argc, char **argv,
    int pair_index
) {
    /* Piece 409. Two short switches. The sought pair is pair_index.
       Piece 411. Three pairs use the same walk.
       Piece 412. One pair uses this walk. A word that is not a switch
       from this list is rejected. The choose does not run.
       Piece 413. A switch typed a second time is rejected.
       A value word is the next word, unless that word is another switch.
       A yes-or-no switch followed by another switch has no extra word.
       Piece 414. A value switch with no word, and a value switch
       whose next word is another listed switch, are rejected.
       Piece 415. A yes-or-no switch followed by a word that is
       not yes, not no, and not another listed switch is rejected.
       D340. On, the kept bytes are yes. Off, and left out, they are empty.
       Piece 416. A value word longer than 31 letters is kept. */
    int sought_value;
    int index;
    int pair_count;
    int line_index;
    const struct result_line *kind_line;
    unsigned char *seen = NULL;
    drop_switch_word();
    kept_switch[0] = '\0';
    switch_kept = 0;
    if (lines == NULL || count < 2 || count % 2 != 0)
        return 0;
    pair_count = (int)(count / 2);
    if (pair_index < 0 || pair_index >= pair_count)
        return 0;
    seen = calloc((size_t)pair_count, 1);
    if (seen == NULL)
        return 0;
    for (line_index = 0; line_index < pair_count * 2; line_index++) {
        if (lines[line_index].text == NULL) {
            free(seen);
            return 0;
        }
    }
    kind_line = &lines[pair_index * 2 + 1];
    sought_value = same_bytes(kind_line->text, kind_line->length, "value");
    if (sought_value) {
        kept_switch[0] = '\0';
        switch_kept = 1;
    } else if (same_bytes(kind_line->text, kind_line->length, "yes or no")) {
        kept_switch[0] = '\0';
        switch_kept = 1;
    } else {
        free(seen);
        return 0;
    }
    clear_arg_kept();
    for (line_index = 0; line_index < pair_count; line_index++) {
        const struct result_line *kind = &lines[line_index * 2 + 1];
        if (same_bytes(kind->text, kind->length, "value"))
            remember_spellings(&lines[line_index * 2], "", 0);
        else if (same_bytes(kind->text, kind->length, "yes or no"))
            remember_spellings(&lines[line_index * 2], "", 0);
    }
    if (argc < 2 || argv == NULL) {
        free(seen);
        return 0;
    }
    index = 1;
    while (index < argc) {
        int pair = -1;
        int cursor;
        const char *arg = argv[index];
        if (arg == NULL) {
            index++;
            continue;
        }
        for (cursor = 0; cursor < pair_count; cursor++) {
            if (line_has_arg(&lines[cursor * 2], arg)) {
                pair = cursor;
                break;
            }
        }
        if (pair < 0)
            { free(seen); return reject_argument("program arguments does not list ", arg); }
        kind_line = &lines[pair * 2 + 1];
        if (same_bytes(kind_line->text, kind_line->length, "value")) {
            if (seen[pair])
                { free(seen); return reject_argument("program arguments repeats ", arg); }
            if (
                index + 1 < argc && argv[index + 1] != NULL
                && !listed_switch(lines, pair_count, argv[index + 1])
            ) {
                seen[pair] = 1;
                if (pair == pair_index)
                    keep_switch_value(argv[index + 1]);
                remember_spellings(
                    &lines[pair * 2], argv[index + 1], strlen(argv[index + 1])
                );
                index += 2;
            } else {
                { free(seen); return reject_argument(
                    "program arguments is missing a word after ", arg
                ); }
            }
        } else if (
            same_bytes(kind_line->text, kind_line->length, "yes or no")
        ) {
            if (seen[pair])
                { free(seen); return reject_argument("program arguments repeats ", arg); }
            seen[pair] = 1;
            if (
                index + 1 < argc && argv[index + 1] != NULL
                && (
                    strcmp(argv[index + 1], "yes") == 0
                    || strcmp(argv[index + 1], "no") == 0
                )
            ) {
                if (strcmp(argv[index + 1], "yes") == 0) {
                    if (pair == pair_index)
                        memcpy(kept_switch, "yes", 4);
                    remember_spellings(&lines[pair * 2], "yes", 3);
                } else {
                    if (pair == pair_index)
                        kept_switch[0] = '\0';
                    remember_spellings(&lines[pair * 2], "", 0);
                }
                index += 2;
            } else if (
                index + 1 < argc && argv[index + 1] != NULL
                && listed_switch(lines, pair_count, argv[index + 1])
            ) {
                if (pair == pair_index)
                    memcpy(kept_switch, "yes", 4);
                remember_spellings(&lines[pair * 2], "yes", 3);
                index += 1;
            } else if (index + 1 >= argc || argv[index + 1] == NULL) {
                if (pair == pair_index)
                    memcpy(kept_switch, "yes", 4);
                remember_spellings(&lines[pair * 2], "yes", 3);
                index += 1;
            } else {
                { free(seen); return reject_argument(
                    "program arguments does not take ", argv[index + 1]
                ); }
            }
        } else {
            index += 1;
        }
    }
    free(seen);
    return 0;
}

/* Piece 488. Each word after the program name is one path.
   A folder is not opened. This is not program_arguments. */
int keep_argument_paths(int argc, char **argv) {
    size_t total = 0;
    int index;
    char *copy;
    size_t used = 0;
    free(kept_lines);
    kept_lines = NULL;
    kept_lines_length = 0;
    if (argv == NULL || argc < 2)
        return 0;
    for (index = 1; index < argc; index++) {
        size_t length;
        if (argv[index] == NULL)
            return 0;
        length = strlen(argv[index]);
        if (length + 1 < length || total + length + 1 < total)
            exit(1);
        total += length + 1;
    }
    if (total == 0)
        return 0;
    copy = malloc(total + 1);
    if (copy == NULL)
        exit(1);
    for (index = 1; index < argc; index++) {
        size_t length = strlen(argv[index]);
        if (length > 0)
            memcpy(copy + used, argv[index], length);
        used += length;
        copy[used] = '\n';
        used += 1;
    }
    copy[used] = '\0';
    kept_lines = copy;
    kept_lines_length = used;
    return 0;
}

int program_arguments(
    const struct result_line *lines, size_t count, int argc, char **argv,
    int pair_index
) {
    /* Piece 409. Two pairs use the sought pair.
       Piece 411. Three pairs use that same walk.
       Piece 412. One pair uses that same walk. */
    /* D79. Further pairs stay legal. One, two, and three were the first
       shapes. Any even count is the same walk. */
    if (count == 0) {
        (void)pair_index;
        return keep_argument_paths(argc, argv);
    }
    if (count >= 2 && (count % 2) == 0)
        return read_two_switches(lines, count, argc, argv, pair_index);
    (void)pair_index;
    return 0;
}

int command_status_holds(
    const char *literal,
    size_t literal_length,
    const char *word,
    size_t word_length,
    int side
) {
    const char *kept_text;
    size_t kept_length;
    const char *left;
    size_t left_length;
    const char *right = literal;
    size_t right_length = literal_length;
    long long left_number = 0;
    long long right_number = 0;
    int order = 0;
    status_bytes(&kept_text, &kept_length);
    left = kept_text;
    left_length = kept_length;
    if (side == 1) {
        left = literal;
        left_length = literal_length;
        right = kept_text;
        right_length = kept_length;
    } else if (side == 2) {
        right = kept_text;
        right_length = kept_length;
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

static int line_contains(
    const char *line, size_t line_length, const char *needle, size_t needle_length
) {
    if (needle_length == 0)
        return 1;
    if (needle_length > line_length)
        return 0;
    size_t small_prefix[256];
    size_t *prefix = small_prefix;
    if (needle_length > sizeof small_prefix / sizeof *small_prefix) {
        if (needle_length > (size_t)-1 / sizeof *prefix)
            abort();
        prefix = malloc(needle_length * sizeof *prefix);
        if (prefix == NULL)
            abort();
    }
    prefix[0] = 0;
    for (size_t index = 1, matched = 0; index < needle_length; index++) {
        while (matched && needle[index] != needle[matched])
            matched = prefix[matched - 1];
        if (needle[index] == needle[matched])
            matched++;
        prefix[index] = matched;
    }
    size_t matched = 0;
    int found = 0;
    for (size_t index = 0; index < line_length; index++) {
        while (matched && line[index] != needle[matched])
            matched = prefix[matched - 1];
        if (line[index] == needle[matched])
            matched++;
        if (matched == needle_length) {
            found = 1;
            break;
        }
    }
    if (prefix != small_prefix)
        free(prefix);
    return found;
}

/* Piece 432. The last word is split on spaces. No word is empty. */
static void last_output_word(
    const char *line, size_t length, const char **word, size_t *word_length
) {
    size_t index = 0;
    size_t start = 0;
    int in_word = 0;
    *word = line;
    *word_length = 0;
    while (index < length) {
        if (line[index] == ' ')
            in_word = 0;
        else if (!in_word) {
            start = index;
            in_word = 1;
        }
        index++;
    }
    if (in_word) {
        *word = line + start;
        *word_length = length - start;
    }
}

static int exit_word_holds(
    const char *kept_text, size_t kept_length,
    const char *literal, size_t literal_length,
    const char *word, size_t word_length, int side
) {
    const char *left = kept_text;
    size_t left_length = kept_length;
    const char *right = literal;
    size_t right_length = literal_length;
    long long left_number = 0;
    long long right_number = 0;
    int order = 0;
    if (side == 1) {
        left = literal;
        left_length = literal_length;
        right = kept_text;
        right_length = kept_length;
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

/* 2 is a match whose compare holds. 1 is a match. 0 is a miss.
   An empty word means the search test has no compare after it. */
int search_exit_holds(
    const struct result_line *needles, size_t count,
    const char *literal, size_t literal_length,
    const char *word, size_t word_length, int side
) {
    const char *output = kept_output == NULL ? "" : kept_output;
    size_t output_length = kept_output_length;
    size_t start = 0;
    const char *match = NULL;
    size_t match_length = 0;
    int found = 0;
    if (needles == NULL)
        count = 0;
    while (start < output_length && !found) {
        size_t end = start;
        size_t index;
        size_t length;
        while (end < output_length && output[end] != '\n')
            end++;
        length = end - start;
        for (index = 0; index < count; index++) {
            if (line_contains(
                    output + start, length,
                    needles[index].text, needles[index].length
                )) {
                match = output + start;
                match_length = length;
                found = 1;
                break;
            }
        }
        if (end >= output_length)
            break;
        start = end + 1;
    }
    if (!found)
        return 0;
    if (word == NULL || word_length == 0)
        return 1;
    last_output_word(match, match_length, &match, &match_length);
    if (exit_word_holds(
            match, match_length, literal, literal_length, word, word_length, side
        ))
        return 2;
    return 1;
}

static int keep_match(const char *text, size_t length) {
    char *next = realloc(kept_matches, kept_matches_length + length + 2);
    if (next == NULL)
        return -1;
    kept_matches = next;
    memcpy(kept_matches + kept_matches_length, text, length);
    kept_matches_length += length;
    kept_matches[kept_matches_length] = '\n';
    kept_matches_length++;
    kept_matches[kept_matches_length] = '\0';
    return 0;
}

static void search_kept_text(
    const struct result_line *needles, size_t count,
    const char *output, size_t output_length
) {
    size_t start = 0;
    free(kept_matches);
    kept_matches = NULL;
    kept_matches_length = 0;
    kept_search_mark = 1;
    if (output == NULL)
        output = "";
    while (start < output_length) {
        size_t end = start;
        while (end < output_length && output[end] != '\n')
            end++;
        size_t length = end - start;
        int match = 0;
        for (size_t index = 0; index < count; index++) {
            if (line_contains(
                    output + start, length, needles[index].text, needles[index].length
                ))
                match = 1;
        }
        if (match) {
            static const char reason[] = "search text could not write the lines\n";
            if (keep_match(output + start, length) != 0
                || write_all(1, output + start, length) != 0
                || write_all(1, "\n", 1) != 0) {
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
        }
        start = end + (end < output_length ? 1 : 0);
    }
}

int read_a_file(
    const struct result_line *lines, size_t count, int show, int walk,
    int finish
);

static void search_member_needles(
    const struct result_line *needles, size_t count,
    const char *member, size_t member_length,
    const char *text, size_t text_length
) {
    struct result_line *copy = NULL;
    const struct result_line *use = needles;
    size_t index = 0;
    if (count > 0) {
        copy = malloc(count * sizeof *copy);
        if (copy == NULL) {
            static const char reason[] = "search text could not write the lines\n";
            write_all(2, reason, sizeof reason - 1);
            exit(1);
        }
        while (index < count) {
            if (current_member(needles[index].text, needles[index].length)) {
                copy[index].text = member;
                copy[index].length = member_length;
            } else {
                copy[index] = needles[index];
            }
            index++;
        }
        use = copy;
    }
    search_kept_text(use, count, text, text_length);
    free(copy);
}

static void search_choose_walk(
    const struct result_line *needles, size_t count,
    const char *member_path, size_t member_path_length,
    const struct result_line *replace_lines, size_t replace_count,
    size_t old_count
);

void search_text(
    const struct result_line *needles, size_t count,
    int walk, const char *member_path, size_t member_path_length,
    const struct result_line *replace_lines, size_t replace_count,
    size_t old_count
) {
    const char *buffer = kept_lines == NULL ? "" : kept_lines;
    size_t kept_length = kept_lines_length;
    size_t start = 0;
    if (!walk) {
        const char *output = kept_output == NULL ? "" : kept_output;
        search_kept_text(needles, count, output, kept_output_length);
        return;
    }
    if (walk == 2) {
        search_choose_walk(
            needles, count, member_path, member_path_length,
            replace_lines, replace_count, old_count
        );
        return;
    }
    if (kept_length == 0)
        return;
    while (start < kept_length) {
        size_t end = start;
        const char *path = member_path == NULL ? "" : member_path;
        size_t path_length = member_path == NULL ? 0 : member_path_length;
        struct result_line one;
        while (end < kept_length && buffer[end] != '\n')
            end++;
        if (current_member(path, path_length)) {
            path = buffer + start;
            path_length = end - start;
        }
        one.text = path;
        one.length = path_length;
        read_a_file(&one, 1, 0, 0, 1);
        search_member_needles(
            needles, count, buffer + start, end - start,
            kept_file == NULL ? "" : kept_file, kept_file_length
        );
        if (end >= kept_length)
            break;
        start = end + 1;
    }
}

/* The second line under a search name. Each kept line replaces this phrase. */
static const char search_label_phrase[] = "the matching line";

static int append_kept(char **buffer, size_t *length, const char *text, size_t count) {
    char *next = realloc(*buffer, *length + count + 1);
    if (next == NULL)
        return -1;
    if (count > 0)
        memcpy(next + *length, text, count);
    *length += count;
    next[*length] = '\0';
    *buffer = next;
    return 0;
}

/* One held line per match. The phrase is replaced and is not searched again. */
static int apply_search_label(const char *label, size_t label_length) {
    const char *buffer = kept_matches == NULL ? "" : kept_matches;
    size_t total = kept_matches == NULL ? 0 : kept_matches_length;
    const size_t phrase_length = sizeof search_label_phrase - 1;
    char *next = NULL;
    size_t next_length = 0;
    size_t start = 0;
    if (total == 0)
        return 0;
    while (start < total) {
        size_t end = start;
        size_t cursor = 0;
        while (end < total && buffer[end] != '\n')
            end++;
        while (cursor < label_length) {
            size_t remain = label_length - cursor;
            if (remain >= phrase_length
                && memcmp(label + cursor, search_label_phrase, phrase_length) == 0) {
                if (append_kept(
                        &next, &next_length, buffer + start, end - start
                    ) != 0) {
                    free(next);
                    return -1;
                }
                cursor += phrase_length;
            } else {
                if (append_kept(&next, &next_length, label + cursor, 1) != 0) {
                    free(next);
                    return -1;
                }
                cursor++;
            }
        }
        if (append_kept(&next, &next_length, "\n", 1) != 0) {
            free(next);
            return -1;
        }
        if (end >= total)
            break;
        start = end + 1;
    }
    free(kept_matches);
    kept_matches = next;
    kept_matches_length = next_length;
    return 0;
}

void name_a_value(const struct result_line *lines, size_t count) {
    if (count < 1)
        return;
    free(kept_name);
    kept_name = malloc(lines[0].length + 1);
    if (kept_name == NULL) {
        static const char reason[] = "name a value could not keep the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    memcpy(kept_name, lines[0].text, lines[0].length);
    kept_name_length = lines[0].length;
    kept_name[kept_name_length] = '\0';
    if (count >= 2 && apply_search_label(lines[1].text, lines[1].length) != 0) {
        static const char reason[] = "name a value could not keep the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
}

static int fail_read(const char *path, size_t length, int finish) {
    /* Finish 0 returns. The composer writes that one reason.
       Finish 2 marks the results ready and returns when a catcher
       holds it. Any other finish used to exit, and its caller does
       not check the code, so the jump goes back to the step. */
    if (!finish)
        return 1;
    if (finish == 2)
        return hand_reason_text(
            "read a file could not read ", path, length, finish
        );
    leave_reason_text("read a file could not read ", path, length);
    return 1;
}

static int store_block(const char *data, size_t length) {
    char *next = malloc(length + 1);
    if (next == NULL)
        return -1;
    if (length > 0 && data != NULL)
        memcpy(next, data, length);
    next[length] = '\0';
    free(kept_block);
    kept_block = next;
    kept_block_length = length;
    return 0;
}

static int last_read_errno;

static int read_path(
    const char *path, size_t path_length, int show, int finish
) {
    last_read_errno = 0;
    if (path_length == 0 || path == NULL) {
        last_read_errno = EINVAL;
        return fail_read(path == NULL ? "" : path, 0, finish);
    }
    {
        size_t pi;
        for (pi = 0; pi < path_length; pi++) {
            if (path[pi] == '\0' || path[pi] == '\n' || path[pi] == '\r') {
                last_read_errno = EINVAL;
                return fail_read(path, path_length, finish);
            }
        }
    }
    char *path_copy = malloc(path_length + 1);
    int fd;
    char *data = NULL;
    size_t length = 0;
    char buffer[4096];
    struct stat info;
    if (path_copy == NULL)
        return fail_read(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';

    fd = open(path_copy, O_RDONLY | O_NONBLOCK);
    if (fd < 0) {
        last_read_errno = errno;
        if (finish != 1)
            free(path_copy);
        return fail_read(path, path_length, finish);
    }

    if (fstat(fd, &info) != 0) {
        last_read_errno = errno;
        close(fd);
        if (finish != 1)
            free(path_copy);
        return fail_read(path, path_length, finish);
    }
    if (S_ISDIR(info.st_mode) || S_ISFIFO(info.st_mode)
        || S_ISSOCK(info.st_mode) || S_ISBLK(info.st_mode)
        || S_ISCHR(info.st_mode)) {
        struct stat null_st;
        if (S_ISCHR(info.st_mode) && stat("/dev/null", &null_st) == 0
            && S_ISCHR(null_st.st_mode) && info.st_rdev == null_st.st_rdev)
            goto readable_file;
        last_read_errno = S_ISDIR(info.st_mode) ? EISDIR : EINVAL;
        close(fd);
        if (finish != 1)
            free(path_copy);
        return fail_read(path, path_length, finish);
    }

readable_file:
    for (;;) {
        ssize_t got = read(fd, buffer, sizeof buffer);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            last_read_errno = errno;
            close(fd);
            free(data);
            if (finish != 1)
                free(path_copy);
            return fail_read(path, path_length, finish);
        }
        if (got == 0)
            break;
        char *next = realloc(data, length + (size_t)got + 1);
        if (next == NULL) {
            close(fd);
            free(data);
            if (finish != 1)
                free(path_copy);
            return fail_read(path, path_length, finish);
        }
        data = next;
        memcpy(data + length, buffer, (size_t)got);
        length += (size_t)got;
    }
    close(fd);
    if (data != NULL)
        data[length] = '\0';

    free(kept_path);
    kept_path = path_copy;
    kept_path_length = path_length;
    free(kept_file);
    kept_file = data;
    kept_file_length = length;
    /* 3 keeps the bytes and writes nothing. 2 stays the time-zone pass. */
    if (show == 3) {
        if (store_block(length == 0 ? "" : kept_file, length) != 0)
            return fail_read(path, path_length, finish);
        return 0;
    }
    if (!show)
        return 0;
    if (write_all(1, length == 0 ? "" : kept_file, length) != 0) {
        if (!finish)
            return 1;
        static const char reason[] = "read a file could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    return 0;
}

/* Piece 430. One stored newline is one kept line. Zero lines skip the open.
   More than one line rejects. keep_match stores that newline. */
static int failure_read_skipped;

static int failure_kept_path(const char **path, size_t *path_length) {
    size_t index;
    size_t newlines = 0;
    if (!same_word(*path, *path_length, "the file named in the failure"))
        return 0;
    if (kept_name == NULL)
        return 0;
    if (!same_word(kept_name, kept_name_length, "the failure"))
        return 0;
    if (kept_matches == NULL || kept_matches_length == 0)
        return 2;
    for (index = 0; index < kept_matches_length; index++) {
        if (kept_matches[index] == '\n')
            newlines++;
    }
    if (newlines == 0)
        return 2;
    if (newlines != 1 || kept_matches[kept_matches_length - 1] != '\n') {
        static const char reason[] =
            "read a file found more than one file in the failure\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    *path = kept_matches;
    *path_length = kept_matches_length - 1;
    return 1;
}

int read_a_file(
    const struct result_line *lines, size_t count, int show, int walk,
    int finish
) {
    if (walk) {
        const char *buffer = kept_lines == NULL ? "" : kept_lines;
        size_t kept_length = kept_lines_length;
        size_t start = 0;
        if (count < 1 || kept_length == 0)
            return 0;
        while (start < kept_length) {
            size_t end = start;
            const char *path = lines[0].text;
            size_t path_length = lines[0].length;
            while (end < kept_length && buffer[end] != '\n')
                end++;
            if (current_member(path, path_length)) {
                path = buffer + start;
                path_length = end - start;
            }
            if (read_path(path, path_length, show, finish) != 0)
                return 1;
            if (end >= kept_length)
                break;
            start = end + 1;
        }
        return 0;
    }
    const char *path = "";
    size_t path_length = 0;
    if (count > 0) {
        path = lines[0].text;
        path_length = lines[0].length;
        int kind = failure_kept_path(&path, &path_length);
        if (kind == 2) {
            failure_read_skipped = 1;
            return 0;
        }
        failure_read_skipped = 0;
    }
    return read_path(path, path_length, show, finish);
}

/* Piece 425. The lines stored under previous. No lines is empty. */
static char *kept_previous;
static size_t kept_previous_length;

static void clear_previous(void) {
    free(kept_previous);
    kept_previous = NULL;
    kept_previous_length = 0;
}

static void store_previous_lines(const char *buffer, size_t total) {
    size_t start = 0;
    size_t need = 0;
    size_t at = 0;
    char *next;
    if (buffer == NULL || total == 0) {
        clear_previous();
        return;
    }
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        need += (end - start) + 1;
        if (end >= total)
            break;
        start = end + 1;
    }
    next = malloc(need + 1);
    if (next == NULL) {
        static const char reason[] = "name a value could not keep the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    start = 0;
    while (start < total) {
        size_t end = start;
        while (end < total && buffer[end] != '\n')
            end++;
        if (end > start)
            memcpy(next + at, buffer + start, end - start);
        at += end - start;
        next[at++] = '\n';
        if (end >= total)
            break;
        start = end + 1;
    }
    next[at] = '\0';
    free(kept_previous);
    kept_previous = next;
    kept_previous_length = at;
}

/* Piece 425. The read writes nothing. An empty file leaves no lines. */
void read_previous(const struct result_line *lines, size_t count) {
    if (count < 1 || lines == NULL)
        return;
    if (read_a_file(lines, 1, 0, 0, 1) != 0)
        exit(1);
    if (kept_file == NULL || kept_file_length == 0)
        clear_previous();
    else
        store_previous_lines(kept_file, kept_file_length);
}

/* Piece 425. Each stored line is one line. No lines writes nothing. */
void hand_previous(const struct result_line *lines, size_t count) {
    (void)lines;
    (void)count;
    if (kept_previous_length > 0
        && write_all(1, kept_previous, kept_previous_length) != 0) {
        static const char reason[] =
            "hand back a result could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    exit(0);
}

/* Piece 428. host: and label: at the start of a stored line, and N packages. */
struct named_row {
    char *name;
    size_t name_length;
    char *lines;
    size_t lines_length;
};

static struct named_row *named_rows;
static size_t named_row_count;

static void reject_named(void) {
    static const char reason[] = "name a value could not keep the lines\n";
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

static int append_named_line(
    const char *name, size_t name_length, const char *text, size_t length
) {
    size_t index = 0;
    struct named_row *row = NULL;
    char *next;
    while (index < named_row_count) {
        if (named_rows[index].name_length == name_length
            && (name_length == 0
                || memcmp(named_rows[index].name, name, name_length) == 0)) {
            row = &named_rows[index];
            break;
        }
        index++;
    }
    if (row == NULL) {
        struct named_row *grown = realloc(
            named_rows, (named_row_count + 1) * sizeof *named_rows
        );
        char *copy;
        if (grown == NULL)
            return -1;
        named_rows = grown;
        row = &named_rows[named_row_count];
        copy = malloc(name_length + 1);
        if (copy == NULL)
            return -1;
        if (name_length > 0)
            memcpy(copy, name, name_length);
        copy[name_length] = '\0';
        row->name = copy;
        row->name_length = name_length;
        row->lines = NULL;
        row->lines_length = 0;
        named_row_count++;
    }
    next = realloc(row->lines, row->lines_length + length + 2);
    if (next == NULL)
        return -1;
    row->lines = next;
    if (length > 0)
        memcpy(row->lines + row->lines_length, text, length);
    row->lines_length += length;
    row->lines[row->lines_length++] = '\n';
    row->lines[row->lines_length] = '\0';
    return 0;
}

static char *replace_n_packages(const char *text, size_t length, size_t *out_length) {
    static const char needle[] = "N packages";
    size_t needle_length = sizeof needle - 1;
    static const char tail[] = " packages";
    size_t tail_length = sizeof tail - 1;
    size_t found = 0;
    size_t at = 0;
    size_t total;
    size_t write_at = 0;
    char *next;
    if (kept_count_length == 0 || length < needle_length)
        return NULL;
    while (at + needle_length <= length) {
        if (memcmp(text + at, needle, needle_length) == 0) {
            found++;
            at += needle_length;
        } else {
            at++;
        }
    }
    if (found == 0)
        return NULL;
    total = length - found * needle_length + found * (kept_count_length + tail_length);
    next = malloc(total + 1);
    if (next == NULL)
        reject_named();
    at = 0;
    while (at < length) {
        if (at + needle_length <= length
            && memcmp(text + at, needle, needle_length) == 0) {
            memcpy(next + write_at, kept_count, kept_count_length);
            write_at += kept_count_length;
            memcpy(next + write_at, tail, tail_length);
            write_at += tail_length;
            at += needle_length;
        } else {
            next[write_at++] = text[at++];
        }
    }
    next[write_at] = '\0';
    *out_length = write_at;
    return next;
}

void store_prefixed_line(const struct result_line *lines, size_t count) {
    const char *value;
    size_t value_length;
    const char *body;
    size_t body_length;
    char *owned = NULL;
    char *replaced;
    size_t replaced_length = 0;
    size_t prefix = 0;
    if (count < 3 || lines == NULL)
        return;
    value = lines[1].text;
    value_length = lines[1].length;
    body = value;
    body_length = value_length;
    if (value_length >= 5 && memcmp(value, "host:", 5) == 0)
        prefix = 5;
    else if (value_length >= 6 && memcmp(value, "label:", 6) == 0)
        prefix = 6;
    if (prefix > 0) {
        size_t member_length = lines[2].length;
        size_t rest = value_length - prefix;
        owned = malloc(member_length + 1 + rest + 1);
        if (owned == NULL)
            reject_named();
        if (member_length > 0)
            memcpy(owned, lines[2].text, member_length);
        owned[member_length] = ':';
        if (rest > 0)
            memcpy(owned + member_length + 1, value + prefix, rest);
        owned[member_length + 1 + rest] = '\0';
        body = owned;
        body_length = member_length + 1 + rest;
    }
    replaced = replace_n_packages(body, body_length, &replaced_length);
    if (replaced != NULL) {
        free(owned);
        owned = replaced;
        body = replaced;
        body_length = replaced_length;
    }
    if (append_named_line(lines[0].text, lines[0].length, body, body_length) != 0)
        reject_named();
    free(owned);
}

void hand_named_lines(const struct result_line *lines, size_t count) {
    size_t index = 0;
    if (count >= 1 && lines != NULL) {
        while (index < named_row_count) {
            if (named_rows[index].name_length == lines[0].length
                && (lines[0].length == 0
                    || memcmp(
                        named_rows[index].name, lines[0].text, lines[0].length
                    ) == 0)) {
                if (named_rows[index].lines_length > 0
                    && write_all(
                        1, named_rows[index].lines, named_rows[index].lines_length
                    ) != 0) {
                    static const char reason[] =
                        "hand back a result could not write the lines\n";
                    write_all(2, reason, sizeof reason - 1);
                    exit(1);
                }
                break;
            }
            index++;
        }
    }
    exit(0);
}

/* Piece 453. Write one stored name and let the next hand back run. */
void hand_named_stay(const struct result_line *lines, size_t count) {
    size_t index = 0;
    if (count < 1 || lines == NULL)
        return;
    while (index < named_row_count) {
        if (named_rows[index].name_length == lines[0].length
            && (lines[0].length == 0
                || memcmp(
                    named_rows[index].name, lines[0].text, lines[0].length
                ) == 0)) {
            if (named_rows[index].lines_length > 0
                && write_all(
                    1, named_rows[index].lines, named_rows[index].lines_length
                ) != 0) {
                static const char reason[] =
                    "hand back a result could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            return;
        }
        index++;
    }
}

static int join_lines(
    const struct result_line *lines, size_t count, char **out, size_t *out_length
) {
    size_t total = 0;
    for (size_t index = 0; index < count; index++) {
        total += lines[index].length;
        if (index + 1 < count)
            total += 1;
    }
    char *joined = malloc(total + 1);
    if (joined == NULL)
        return -1;
    size_t at = 0;
    for (size_t index = 0; index < count; index++) {
        memcpy(joined + at, lines[index].text, lines[index].length);
        at += lines[index].length;
        if (index + 1 < count)
            joined[at++] = '\n';
    }
    joined[at] = '\0';
    *out = joined;
    *out_length = total;
    return 0;
}

static int append_out(
    char **out, size_t *length, size_t *capacity, const char *text, size_t add
) {
    if (add == 0)
        return 0;
    if (*length + add + 1 > *capacity) {
        size_t next_capacity = *capacity == 0 ? 64 : *capacity;
        while (*length + add + 1 > next_capacity) {
            if (next_capacity > (size_t)-1 / 2)
                return -1;
            next_capacity *= 2;
        }
        char *next = realloc(*out, next_capacity);
        if (next == NULL)
            return -1;
        *out = next;
        *capacity = next_capacity;
    }
    memcpy(*out + *length, text, add);
    *length += add;
    (*out)[*length] = '\0';
    return 0;
}

static size_t find_block(
    const char *file, size_t file_length, size_t start,
    const char *block, size_t block_length
) {
    if (block_length == 0 || start > file_length || block_length > file_length - start)
        return (size_t)-1;
    for (size_t index = start; index + block_length <= file_length; index++) {
        if (memcmp(file + index, block, block_length) == 0)
            return index;
    }
    return (size_t)-1;
}

static size_t find_block_linear(
    const char *file, size_t file_length, size_t start,
    const char *block, size_t block_length, const size_t *prefix
) {
    if (block_length == 0 || start > file_length || block_length > file_length - start)
        return (size_t)-1;
    size_t matched = 0;
    for (size_t index = start; index < file_length; index++) {
        while (matched && file[index] != block[matched])
            matched = prefix[matched - 1];
        if (file[index] == block[matched])
            matched++;
        if (matched == block_length)
            return index + 1 - block_length;
    }
    return (size_t)-1;
}

static void reject_replace(void) {
    static const char prefix[] = "replace text could not write the file ";
    const char *path = kept_path == NULL ? "" : kept_path;
    size_t length = kept_path == NULL ? 0 : kept_path_length;
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static int fail_replace(int finish) {
    /* Piece 322. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    if (finish == 2) {
        static const char prefix[] = "replace text could not write the file ";
        const char *path = kept_path == NULL ? "" : kept_path;
        size_t length = kept_path == NULL ? 0 : kept_path_length;
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    reject_replace();
    return 1;
}

static int save_replaced_flags_mode(
    const char *path, const char *data, size_t length, int flags, mode_t mode
) {
    struct j1_target t;
    int missing = 0;
    int rc;
    if (j1_resolve(path, flags, &missing, &t) != 0)
        return -1;
    rc = j1_stage_publish_mode(path, &t, data, length, flags, mode);
    j1_target_free(&t);
    return rc;
}

static int save_replaced_mode(const char *path, const char *data, size_t length, mode_t mode) {
    return save_replaced_flags_mode(path, data, length, J1_CREATE | J1_FOR_WRITE, mode);
}

static int save_replaced_flags(
    const char *path, const char *data, size_t length, int flags
) {
    return save_replaced_flags_mode(path, data, length, flags, (mode_t)-1);
}

static int save_replaced(const char *path, const char *data, size_t length) {
    return save_replaced_flags(path, data, length, J1_CREATE | J1_FOR_WRITE);
}

static int replace_bytes(
    const struct result_line *lines, size_t count, size_t old_count,
    const char *file, size_t file_length, char **out, size_t *length
) {
    char *block = NULL, *replacement = NULL;
    size_t *prefix = NULL;
    size_t block_length = 0, replacement_length = 0;
    size_t pos = 0, capacity = 0;
    int failed = join_lines(lines, old_count, &block, &block_length) != 0
        || !block_length
        || join_lines(lines + old_count, count - old_count, &replacement, &replacement_length) != 0;
    if (!failed) {
        if (block_length > (size_t)-1 / sizeof *prefix)
            failed = 1;
        else {
            prefix = malloc(block_length * sizeof *prefix);
            if (prefix == NULL)
                failed = 1;
        }
    }
    if (!failed) {
        prefix[0] = 0;
        for (size_t index = 1, matched = 0; index < block_length; index++) {
            while (matched && block[index] != block[matched])
                matched = prefix[matched - 1];
            if (block[index] == block[matched])
                matched++;
            prefix[index] = matched;
        }
    }
    while (!failed && pos < file_length) {
        size_t found = find_block_linear(file, file_length, pos, block, block_length, prefix);
        if (found == (size_t)-1) {
            failed = append_out(out, length, &capacity, file + pos, file_length - pos);
            break;
        }
        failed = append_out(out, length, &capacity, file + pos, found - pos)
            || append_out(out, length, &capacity, replacement, replacement_length);
        pos = found + block_length;
        if (count == old_count && pos < file_length && file[pos] == '\n')
            pos++;
    }
    free(block);
    free(replacement);
    free(prefix);
    return failed;
}

static int replace_kept_file(
    const struct result_line *lines, size_t count, size_t old_count,
    int show, int finish
) {
    if (failure_read_skipped) {
        failure_read_skipped = 0;
        return 0;
    }
    if (kept_path == NULL)
        return fail_replace(finish);
    if (old_count > count)
        old_count = count;

    const char *file = kept_file == NULL ? "" : kept_file;
    size_t file_length = kept_file_length;
    char *out = NULL;
    size_t out_length = 0;
    if (replace_bytes(lines, count, old_count, file, file_length, &out, &out_length)) {
        free(out);
        return fail_replace(finish);
    }
    if (out == NULL) {
        out = malloc(1);
        if (out == NULL)
            return fail_replace(finish);
        out[0] = '\0';
    }

    {
        struct j1_target t;
        int missing = 0;
        if (j1_resolve(kept_path, J1_FOR_WRITE, &missing, &t) != 0) {
            free(out);
            return fail_replace(finish);
        }
        int same = out_length == file_length
            && (out_length == 0 || memcmp(out, file, out_length) == 0);
        if (!same && j1_stage_publish(kept_path, &t, out, out_length, J1_FOR_WRITE) != 0) {
            j1_target_free(&t);
            free(out);
            return fail_replace(finish);
        }
        j1_target_free(&t);
    }

    free(kept_file);
    kept_file = out;
    kept_file_length = out_length;
    /* Piece 322. Finish 2 returns before the new bytes reach the screen.
       Show 0 also returns before those bytes. The file was replaced. */
    if (finish == 2)
        return 0;
    if (!show)
        return 0;
    if (write_all(1, out_length == 0 ? "" : kept_file, out_length) != 0) {
        static const char reason[] = "replace text could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    return 0;
}

static int replace_member_lines(
    const struct result_line *lines, size_t count, size_t old_count,
    const char *member, size_t member_length, int show, int finish
) {
    struct result_line *copy = NULL;
    const struct result_line *use = lines;
    size_t index = 0;
    if (count > 0) {
        copy = malloc(count * sizeof *copy);
        if (copy == NULL)
            reject_replace();
        while (index < count) {
            if (current_member(lines[index].text, lines[index].length)) {
                copy[index].text = member;
                copy[index].length = member_length;
            } else {
                copy[index] = lines[index];
            }
            index++;
        }
        use = copy;
    }
    int code = replace_kept_file(use, count, old_count, show, finish);
    free(copy);
    return code;
}

int replace_text(
    const struct result_line *lines, size_t count, size_t old_count,
    int walk, const char *member_path, size_t member_path_length,
    int show, int finish
) {
    const char *buffer = kept_lines == NULL ? "" : kept_lines;
    size_t kept_length = kept_lines_length;
    size_t start = 0;
    if (!walk)
        return replace_kept_file(lines, count, old_count, show, finish);
    if (kept_length == 0)
        return 0;
    while (start < kept_length) {
        size_t end = start;
        const char *path = member_path == NULL ? "" : member_path;
        size_t path_length = member_path == NULL ? 0 : member_path_length;
        struct result_line one;
        while (end < kept_length && buffer[end] != '\n')
            end++;
        if (current_member(path, path_length)) {
            path = buffer + start;
            path_length = end - start;
        }
        one.text = path;
        one.length = path_length;
        read_a_file(&one, 1, 0, 0, 1);
        if (replace_member_lines(
                lines, count, old_count, buffer + start, end - start,
                show, finish
            ) != 0)
            return 1;
        if (end >= kept_length)
            break;
        start = end + 1;
    }
    return 0;
}

static int text_holds(
    const struct result_line *needles, size_t count,
    const char *output, size_t output_length
) {
    size_t start = 0;
    if (output == NULL)
        output = "";
    while (start < output_length) {
        size_t end = start;
        size_t length;
        size_t index;
        while (end < output_length && output[end] != '\n')
            end++;
        length = end - start;
        for (index = 0; index < count; index++) {
            if (line_contains(
                    output + start, length,
                    needles[index].text, needles[index].length
                ))
                return 1;
        }
        if (end >= output_length)
            break;
        start = end + 1;
    }
    return 0;
}

static void search_choose_walk(
    const struct result_line *needles, size_t count,
    const char *member_path, size_t member_path_length,
    const struct result_line *replace_lines, size_t replace_count,
    size_t old_count
) {
    const char *buffer = kept_lines == NULL ? "" : kept_lines;
    size_t kept_length = kept_lines_length;
    size_t start = 0;
    if (kept_length == 0)
        return;
    while (start < kept_length) {
        size_t end = start;
        const char *path = member_path == NULL ? "" : member_path;
        size_t path_length = member_path == NULL ? 0 : member_path_length;
        struct result_line one;
        struct result_line *needle_copy = NULL;
        const struct result_line *use_needles = needles;
        size_t index = 0;
        int holds;
        while (end < kept_length && buffer[end] != '\n')
            end++;
        if (current_member(path, path_length)) {
            path = buffer + start;
            path_length = end - start;
        }
        one.text = path;
        one.length = path_length;
        read_a_file(&one, 1, 0, 0, 1);
        if (count > 0) {
            needle_copy = malloc(count * sizeof *needle_copy);
            if (needle_copy == NULL) {
                static const char reason[] =
                    "search text could not write the lines\n";
                write_all(2, reason, sizeof reason - 1);
                exit(1);
            }
            while (index < count) {
                if (current_member(
                        needles[index].text, needles[index].length
                    )) {
                    needle_copy[index].text = buffer + start;
                    needle_copy[index].length = end - start;
                } else {
                    needle_copy[index] = needles[index];
                }
                index++;
            }
            use_needles = needle_copy;
        }
        holds = text_holds(
            use_needles, count,
            kept_file == NULL ? "" : kept_file, kept_file_length
        );
        free(needle_copy);
        if (holds) {
            struct result_line *replaced = NULL;
            const struct result_line *use_lines = replace_lines;
            index = 0;
            if (replace_count > 0) {
                replaced = malloc(replace_count * sizeof *replaced);
                if (replaced == NULL)
                    reject_replace();
                while (index < replace_count) {
                    if (current_member(
                            replace_lines[index].text,
                            replace_lines[index].length
                        )) {
                        replaced[index].text = buffer + start;
                        replaced[index].length = end - start;
                    } else {
                        replaced[index] = replace_lines[index];
                    }
                    index++;
                }
                use_lines = replaced;
            }
            replace_text(use_lines, replace_count, old_count, 0, NULL, 0, 1, 1);
            free(replaced);
        }
        if (end >= kept_length)
            break;
        start = end + 1;
    }
}

static void reject_write(const char *path, size_t length) {
    static const char prefix[] = "write a file could not write the file ";
    write_all(2, prefix, sizeof prefix - 1);
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static int fail_write(const char *path, size_t length, int finish) {
    /* Piece 274. Finish 2 writes the reason and lets the other member
       run. An empty set is ready. Lines already kept stay. */
    if (finish == 2) {
        static const char prefix[] = "write a file could not write the file ";
        write_all(2, prefix, sizeof prefix - 1);
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    if (finish)
        reject_write(path, length);
    return 1;
}

static int line_or_held(
    const char *text, size_t length,
    const char **out_text, size_t *out_length
) {
    if (kept_name != NULL && length == kept_name_length
        && (length == 0
            || memcmp(text, kept_name, length) == 0)) {
        if (kept_formatted == NULL || kept_formatted_length == 0)
            return 0;
        *out_text = kept_formatted;
        *out_length = kept_formatted_length;
        return 1;
    }
    *out_text = text;
    *out_length = length;
    return 1;
}

/* Piece 267. The text line the results is the kept lines. Those lines
   already end with a line break, so stored is set and the caller does
   not add another. An empty set adds nothing. Append does not call this. */
static int write_results_line(
    const char *text, size_t length,
    const char **out_text, size_t *out_length, int *stored
) {
    if (same_word(text, length, "the results") && results_ready) {
        *out_text = kept_results != NULL ? kept_results : "";
        *out_length = kept_results_length;
        *stored = 1;
        return 1;
    }
    *stored = 0;
    return line_or_held(text, length, out_text, out_length);
}

int write_a_file(
    const struct result_line *lines, size_t count, int finish, int show
) {
    const char *path = "";
    size_t path_length = 0;
    if (count > 0) {
        path = lines[0].text;
        path_length = lines[0].length;
    }

    char *path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return fail_write(path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';

    struct stat info;
    if (stat(path_copy, &info) == 0 && S_ISDIR(info.st_mode)) {
        free(path_copy);
        return fail_write(path, path_length, finish);
    }

    size_t total = 0;
    for (size_t index = 1; index < count; index++) {
        const char *text;
        size_t length;
        int stored = 0;
        size_t extra;
        if (!write_results_line(
                lines[index].text, lines[index].length,
                &text, &length, &stored
            ))
            continue;
        extra = stored ? 0 : 1;
        if (length > (size_t)-1 - extra
            || total > (size_t)-1 - length - extra) {
            free(path_copy);
            return fail_write(path, path_length, finish);
        }
        total += length + extra;
    }

    char *data = malloc(total + 1);
    if (data == NULL) {
        free(path_copy);
        return fail_write(path, path_length, finish);
    }
    size_t at = 0;
    for (size_t index = 1; index < count; index++) {
        const char *text;
        size_t length;
        int stored = 0;
        if (!write_results_line(
                lines[index].text, lines[index].length,
                &text, &length, &stored
            ))
            continue;
        if (length > 0)
            memcpy(data + at, text, length);
        at += length;
        if (!stored)
            data[at++] = '\n';
    }
    data[at] = '\0';

    if (save_replaced(path_copy, data, total) != 0) {
        free(data);
        free(path_copy);
        return fail_write(path, path_length, finish);
    }
    free(path_copy);

    /* Piece 241. A call beside other steps writes the file and leaves the screen empty. */
    if (!show) {
        free(data);
        return 0;
    }

    if (write_all(1, total == 0 ? "" : data, total) != 0) {
        free(data);
        if (!finish)
            return 1;
        static const char reason[] = "write a file could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free(data);
    return 0;
}

static void reject_append(const char *prefix, const char *path, size_t length) {
    write_all(2, prefix, strlen(prefix));
    write_all(2, path, length);
    write_all(2, "\n", 1);
    exit(1);
}

static int fail_append(
    const char *prefix, const char *path, size_t length, int finish
) {
    /* Piece 286. Finish 2 writes the reason and lets the other member
       run. An empty set is ready. Lines already kept stay. */
    if (finish == 2) {
        write_all(2, prefix, strlen(prefix));
        write_all(2, path, length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    if (finish)
        reject_append(prefix, path, length);
    return 1;
}

static int open_regular_read(const char *path) {
    struct stat info;
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    if (fstat(fd, &info) != 0 || !S_ISREG(info.st_mode)) {
        close(fd);
        return -1;
    }
    return fd;
}

static int read_existing(
    const char *path, char **data, size_t *length
) {
    int fd = open_regular_read(path);
    if (fd < 0)
        return -1;
    char *got = NULL;
    size_t used = 0;
    char buffer[4096];
    for (;;) {
        ssize_t count = read(fd, buffer, sizeof buffer);
        if (count < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            free(got);
            return -1;
        }
        if (count == 0)
            break;
        char *next = realloc(got, used + (size_t)count + 1);
        if (next == NULL) {
            close(fd);
            free(got);
            return -1;
        }
        got = next;
        memcpy(got + used, buffer, (size_t)count);
        used += (size_t)count;
    }
    close(fd);
    if (got != NULL)
        got[used] = '\0';
    *data = got;
    *length = used;
    return 0;
}

int append(const struct result_line *lines, size_t count, int finish) {
    static const char write_reason[] = "append could not write the file ";
    static const char read_reason[] = "append could not read the file ";
    const char *path = "";
    size_t path_length = 0;
    if (count > 0) {
        path = lines[0].text;
        path_length = lines[0].length;
    }

    char *path_copy = malloc(path_length + 1);
    if (path_copy == NULL)
        return fail_append(write_reason, path, path_length, finish);
    memcpy(path_copy, path, path_length);
    path_copy[path_length] = '\0';

    struct stat info;
    int known = stat(path_copy, &info);
    int saved_errno = errno;
    if (known == 0 && S_ISDIR(info.st_mode)) {
        free(path_copy);
        return fail_append(write_reason, path, path_length, finish);
    }

    char *old = NULL;
    size_t old_length = 0;
    if (known == 0) {
        if (read_existing(path_copy, &old, &old_length) != 0) {
            free(path_copy);
            return fail_append(read_reason, path, path_length, finish);
        }
    } else if (saved_errno != ENOENT) {
        free(path_copy);
        return fail_append(read_reason, path, path_length, finish);
    }

    size_t added = 0;
    for (size_t index = 1; index < count; index++) {
        const char *text;
        size_t length;
        /* Piece 418. The command text is the command output.
           Piece 421. The last lines of the command are that same output. */
        if (command_text_line(lines[index].text, lines[index].length)
            || last_command_lines(lines[index].text, lines[index].length)) {
            size_t span = kept_command_span();
            if (added > (size_t)-1 - span) {
                free(old);
                free(path_copy);
                return fail_append(write_reason, path, path_length, finish);
            }
            added += span;
            continue;
        }
        /* Piece 420. The Err and E lines are the lines the search kept. */
        if (err_and_e_line(lines[index].text, lines[index].length)) {
            size_t span = kept_search_span();
            if (added > (size_t)-1 - span) {
                free(old);
                free(path_copy);
                return fail_append(write_reason, path, path_length, finish);
            }
            added += span;
            continue;
        }
        if (!line_or_held(
                lines[index].text, lines[index].length, &text, &length
            ))
            continue;
        if (added > (size_t)-1 - length - 1) {
            free(old);
            free(path_copy);
            return fail_append(write_reason, path, path_length, finish);
        }
        added += length + 1;
    }
    if (old_length > (size_t)-1 - added) {
        free(old);
        free(path_copy);
        return fail_append(write_reason, path, path_length, finish);
    }
    size_t total = old_length + added;
    char *data = malloc(total + 1);
    if (data == NULL) {
        free(old);
        free(path_copy);
        return fail_append(write_reason, path, path_length, finish);
    }
    if (old_length > 0)
        memcpy(data, old, old_length);
    free(old);
    size_t at = old_length;
    for (size_t index = 1; index < count; index++) {
        const char *text;
        size_t length;
        if (command_text_line(lines[index].text, lines[index].length)
            || last_command_lines(lines[index].text, lines[index].length)) {
            at += copy_kept_command_lines(data + at);
            continue;
        }
        if (err_and_e_line(lines[index].text, lines[index].length)) {
            at += copy_kept_search_lines(data + at);
            continue;
        }
        if (!line_or_held(
                lines[index].text, lines[index].length, &text, &length
            ))
            continue;
        memcpy(data + at, text, length);
        at += length;
        data[at++] = '\n';
    }
    data[at] = '\0';

    if (save_replaced(path_copy, data, total) != 0) {
        free(data);
        free(path_copy);
        return fail_append(write_reason, path, path_length, finish);
    }
    free(path_copy);

    /* Piece 286. Finish 2 sits beside the later command.
       The file is written. The whole file stays off the screen. */
    if (finish == 2) {
        free(data);
        return 0;
    }

    if (write_all(1, total == 0 ? "" : data, total) != 0) {
        free(data);
        if (!finish)
            return 1;
        static const char reason[] = "append could not write the lines\n";
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    free(data);
    return 0;
}

static int status_is_zero(void) {
    return kept_status[0] == '0' && kept_status[1] == '\0';
}

static int name_matches(
    const char *name, size_t name_length, const char *pattern, size_t pattern_length
) {
    size_t ni = 0;
    size_t pi = 0;
    size_t star_p = (size_t)-1;
    size_t star_n = 0;
    while (ni < name_length) {
        if (pi < pattern_length && pattern[pi] == '*') {
            star_p = pi++;
            star_n = ni;
        } else if (pi < pattern_length && pattern[pi] == name[ni]) {
            pi++;
            ni++;
        } else if (star_p != (size_t)-1) {
            pi = star_p + 1;
            ni = ++star_n;
        } else {
            return 0;
        }
    }
    while (pi < pattern_length && pattern[pi] == '*')
        pi++;
    return pi == pattern_length;
}

