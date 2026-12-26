static uint32_t rotr32(uint32_t value, uint32_t bits) {
    return (value >> bits) | (value << (32 - bits));
}

static const uint32_t sha_k[64] = {
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
};

static void sha256_block(uint32_t state[8], const unsigned char block[64]) {
    uint32_t word[64];
    int index;
    uint32_t a;
    uint32_t b;
    uint32_t c;
    uint32_t d;
    uint32_t e;
    uint32_t f;
    uint32_t g;
    uint32_t h;
    for (index = 0; index < 16; index++) {
        word[index] =
            ((uint32_t)block[index * 4] << 24) |
            ((uint32_t)block[index * 4 + 1] << 16) |
            ((uint32_t)block[index * 4 + 2] << 8) |
            (uint32_t)block[index * 4 + 3];
    }
    for (index = 16; index < 64; index++) {
        uint32_t small = rotr32(word[index - 15], 7) ^ rotr32(word[index - 15], 18) ^
            (word[index - 15] >> 3);
        uint32_t big = rotr32(word[index - 2], 17) ^ rotr32(word[index - 2], 19) ^
            (word[index - 2] >> 10);
        word[index] = word[index - 16] + small + word[index - 7] + big;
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
        uint32_t s1 = rotr32(e, 6) ^ rotr32(e, 11) ^ rotr32(e, 25);
        uint32_t choose = (e & f) ^ ((~e) & g);
        uint32_t temp1 = h + s1 + choose + sha_k[index] + word[index];
        uint32_t s0 = rotr32(a, 2) ^ rotr32(a, 13) ^ rotr32(a, 22);
        uint32_t majority = (a & b) ^ (a & c) ^ (b & c);
        uint32_t temp2 = s0 + majority;
        h = g;
        g = f;
        f = e;
        e = d + temp1;
        d = c;
        c = b;
        b = a;
        a = temp1 + temp2;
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

static void sha256_bytes(
    const unsigned char *message, size_t length, unsigned char out[32]
) {
    uint32_t state[8] = {
        0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
        0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
    };
    unsigned char block[64];
    size_t offset = 0;
    uint64_t bits = (uint64_t)length * 8;
    size_t rest;
    int byte;
    int word;
    while (length - offset >= 64) {
        sha256_block(state, message + offset);
        offset += 64;
    }
    rest = length - offset;
    memset(block, 0, 64);
    if (rest > 0)
        memcpy(block, message + offset, rest);
    block[rest] = 0x80;
    if (rest >= 56) {
        sha256_block(state, block);
        memset(block, 0, 64);
    }
    for (byte = 0; byte < 8; byte++)
        block[63 - byte] = (unsigned char)(bits >> (8 * byte));
    sha256_block(state, block);
    for (word = 0; word < 8; word++) {
        out[word * 4] = (unsigned char)(state[word] >> 24);
        out[word * 4 + 1] = (unsigned char)(state[word] >> 16);
        out[word * 4 + 2] = (unsigned char)(state[word] >> 8);
        out[word * 4 + 3] = (unsigned char)state[word];
    }
}

static int digests_match(const struct result_line *left, const struct result_line *right) {
    unsigned char left_digest[32];
    unsigned char right_digest[32];
    unsigned int diff = 0;
    int index;
    sha256_bytes((const unsigned char *)left->text, left->length, left_digest);
    sha256_bytes((const unsigned char *)right->text, right->length, right_digest);
    for (index = 0; index < 32; index++)
        diff |= (unsigned int)(left_digest[index] ^ right_digest[index]);
    return diff == 0;
}

static int take_secret_side(
    const struct result_line *lines, size_t count, size_t *index,
    const struct result_line **name, const struct result_line **values, size_t *value_count
) {
    size_t stored = 0;
    if (*index + 2 > count)
        return -1;
    *name = &lines[*index];
    if (parse_count(&lines[*index + 1], &stored) != 0)
        return -1;
    if (*index + 2 + stored > count)
        return -1;
    *values = stored == 0 ? NULL : &lines[*index + 2];
    *value_count = stored;
    *index += 2 + stored;
    return 0;
}

static int reject_secret(
    const char *prefix, const struct result_line *line, int finish
) {
    /* Piece 364. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    write_all(2, prefix, strlen(prefix));
    if (line != NULL && line->length > 0 && line->text != NULL)
        write_all(2, line->text, line->length);
    write_all(2, "\n", 1);
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

/* D340. A match keeps yes and a line break. A miss keeps nothing.
   D346. A failed write of that yes returns 2. The caller reports
   compare a secret could not write the result. */
int compare_a_secret(const struct result_line *lines, size_t count, int finish) {
    size_t index = 0;
    const struct result_line *left_name = NULL;
    const struct result_line *right_name = NULL;
    const struct result_line *left_values = NULL;
    const struct result_line *right_values = NULL;
    size_t left_count = 0;
    size_t right_count = 0;
    if (take_secret_side(lines, count, &index, &left_name, &left_values, &left_count) != 0)
        return 0;
    if (take_secret_side(lines, count, &index, &right_name, &right_values, &right_count) != 0)
        return 0;
    if (index != count)
        return 0;
    if (left_count > 1)
        return reject_secret(
            "compare a secret could not use the stored name ", left_name, finish
        );
    if (right_count > 1)
        return reject_secret(
            "compare a secret could not use the stored name ", right_name, finish
        );
    if (left_count != 1 || right_count != 1)
        return 0;
    if (left_values[0].length == 0 || right_values[0].length == 0)
        return 0;
    if (!digests_match(&left_values[0], &right_values[0]))
        return 0;
    if (write_all(1, "yes\n", 4) != 0)
        return 2;
    return 0;
}

static int utf8_next(
    const unsigned char *text, size_t length, size_t *index, unsigned int *code
) {
    unsigned char lead;
    size_t need;
    unsigned int value;
    size_t extra;
    if (*index >= length)
        return 0;
    lead = text[*index];
    if (lead < 0x80) {
        *code = lead;
        *index += 1;
        return 1;
    }
    if ((lead & 0xE0) == 0xC0) {
        need = 2;
        value = lead & 0x1F;
    } else if ((lead & 0xF0) == 0xE0) {
        need = 3;
        value = lead & 0x0F;
    } else if ((lead & 0xF8) == 0xF0) {
        need = 4;
        value = lead & 0x07;
    } else {
        return -1;
    }
    if (*index + need > length)
        return -1;
    for (extra = 1; extra < need; extra++) {
        unsigned char next = text[*index + extra];
        if ((next & 0xC0) != 0x80)
            return -1;
        value = (value << 6) | (unsigned int)(next & 0x3F);
    }
    if (need == 2 && value < 0x80)
        return -1;
    if (need == 3 && value < 0x800)
        return -1;
    if (need == 4 && value < 0x10000)
        return -1;
    if (value > 0x10FFFF || (value >= 0xD800 && value <= 0xDFFF))
        return -1;
    *code = value;
    *index += need;
    return 1;
}

static char latin1_base(unsigned int code) {
    switch (code) {
    case 0xC0: case 0xC1: case 0xC2: case 0xC3: case 0xC4: case 0xC5:
    case 0xE0: case 0xE1: case 0xE2: case 0xE3: case 0xE4: case 0xE5:
        return 'a';
    case 0xC7: case 0xE7:
        return 'c';
    case 0xC8: case 0xC9: case 0xCA: case 0xCB:
    case 0xE8: case 0xE9: case 0xEA: case 0xEB:
        return 'e';
    case 0xCC: case 0xCD: case 0xCE: case 0xCF:
    case 0xEC: case 0xED: case 0xEE: case 0xEF:
        return 'i';
    case 0xD1: case 0xF1:
        return 'n';
    case 0xD2: case 0xD3: case 0xD4: case 0xD5: case 0xD6: case 0xD8:
    case 0xF2: case 0xF3: case 0xF4: case 0xF5: case 0xF6: case 0xF8:
        return 'o';
    case 0xD9: case 0xDA: case 0xDB: case 0xDC:
    case 0xF9: case 0xFA: case 0xFB: case 0xFC:
        return 'u';
    case 0xDD: case 0xFD: case 0xFF:
        return 'y';
    default:
        return 0;
    }
}

static char extended_base(unsigned int code) {
    switch (code) {
    case 0x100: case 0x101: case 0x102: case 0x103: case 0x104: case 0x105:
        return 'a';
    case 0x106: case 0x107: case 0x108: case 0x109:
    case 0x10A: case 0x10B: case 0x10C: case 0x10D:
        return 'c';
    case 0x10E: case 0x10F:
        return 'd';
    case 0x112: case 0x113: case 0x114: case 0x115:
    case 0x116: case 0x117: case 0x118: case 0x119:
    case 0x11A: case 0x11B:
        return 'e';
    case 0x11C: case 0x11D: case 0x11E: case 0x11F:
    case 0x120: case 0x121: case 0x122: case 0x123:
        return 'g';
    case 0x124: case 0x125: case 0x126: case 0x127:
        return 'h';
    case 0x128: case 0x129: case 0x12A: case 0x12B:
    case 0x12C: case 0x12D: case 0x12E: case 0x12F:
    case 0x130: case 0x131:
        return 'i';
    case 0x134: case 0x135:
        return 'j';
    case 0x136: case 0x137:
        return 'k';
    case 0x139: case 0x13A: case 0x13B: case 0x13C:
    case 0x13D: case 0x13E: case 0x13F: case 0x140:
        return 'l';
    case 0x143: case 0x144: case 0x145: case 0x146:
    case 0x147: case 0x148:
        return 'n';
    case 0x14C: case 0x14D: case 0x14E: case 0x14F:
    case 0x150: case 0x151:
        return 'o';
    case 0x154: case 0x155: case 0x156: case 0x157:
    case 0x158: case 0x159:
        return 'r';
    case 0x15A: case 0x15B: case 0x15C: case 0x15D:
    case 0x15E: case 0x15F: case 0x160: case 0x161:
        return 's';
    case 0x162: case 0x163: case 0x164: case 0x165:
    case 0x166: case 0x167:
        return 't';
    case 0x168: case 0x169: case 0x16A: case 0x16B:
    case 0x16C: case 0x16D: case 0x16E: case 0x16F:
    case 0x170: case 0x171: case 0x172: case 0x173:
        return 'u';
    case 0x174: case 0x175:
        return 'w';
    case 0x176: case 0x177: case 0x178:
        return 'y';
    case 0x179: case 0x17A: case 0x17B: case 0x17C:
    case 0x17D: case 0x17E: case 0x17F:
        return 'z';
    default:
        return 0;
    }
}

static const char *ligature_fold(unsigned int code) {
    switch (code) {
    case 0x00C6: case 0x00E6:
        return "ae";
    case 0x0152: case 0x0153:
        return "oe";
    case 0x00DF:
        return "ss";
    case 0x00DE: case 0x00FE:
        return "th";
    case 0x00D0: case 0x00F0:
    case 0x0110: case 0x0111:
        return "d";
    case 0x0141: case 0x0142:
        return "l";
    case 0x014A: case 0x014B:
        return "ng";
    case 0x0132: case 0x0133:
        return "ij";
    default:
        return NULL;
    }
}

static int fold_code(struct byte_buf *buf, unsigned int code) {
    char base;
    const char *ligature;
    if (code == 0x27 || code == 0x2019)
        return 0;
    if (code >= 'A' && code <= 'Z')
        return buf_char(buf, (char)(code - 'A' + 'a'));
    if ((code >= 'a' && code <= 'z') || (code >= '0' && code <= '9')
        || code == '.' || code == '-')
        return buf_char(buf, (char)code);
    base = latin1_base(code);
    if (base == 0)
        base = extended_base(code);
    if (base != 0)
        return buf_char(buf, base);
    ligature = ligature_fold(code);
    if (ligature != NULL)
        return buf_str(buf, ligature);
    return -1;
}

static int fold_part(const struct result_line *line, struct byte_buf *buf) {
    const unsigned char *text;
    size_t index = 0;
    buf_init(buf);
    if (line == NULL || has_nul(line))
        return -1;
    text = (const unsigned char *)(line->text == NULL ? "" : line->text);
    while (index < line->length) {
        unsigned int code = 0;
        int stepped = utf8_next(text, line->length, &index, &code);
        if (stepped != 1)
            return -1;
        if (fold_code(buf, code) != 0)
            return -1;
    }
    return buf->failed ? -1 : 0;
}

static int name_is_taken(
    const struct result_line *taken, size_t count, const char *name, size_t length
) {
    size_t index;
    for (index = 0; index < count; index++) {
        if (taken[index].length == length
            && (length == 0 || memcmp(taken[index].text, name, length) == 0))
            return 1;
    }
    return 0;
}

static int reject_user(const char *text, int finish) {
    /* Piece 361. Finish 0 returns without a reason. Finish 2 writes
       the reason and lets the other member run. Any other finish exits. */
    if (!finish)
        return 1;
    write_all(2, text, strlen(text));
    if (finish == 2) {
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    exit(1);
}

/* A username beside other steps keeps nothing and stays off the screen. */
int new_user_id(const struct result_line *lines, size_t count, int finish) {
    struct byte_buf first;
    struct byte_buf last;
    struct byte_buf base;
    struct byte_buf candidate;
    unsigned int number;
    buf_init(&first);
    buf_init(&last);
    buf_init(&base);
    buf_init(&candidate);
    if (lines == NULL || count < 2) {
        buf_free(&first);
        buf_free(&last);
        buf_free(&base);
        buf_free(&candidate);
        return reject_user("new user id could not make a username\n", finish);
    }
    if (fold_part(&lines[0], &first) != 0 || fold_part(&lines[1], &last) != 0
        || first.length == 0 || last.length == 0) {
        buf_free(&first);
        buf_free(&last);
        buf_free(&base);
        buf_free(&candidate);
        return reject_user("new user id could not make a username\n", finish);
    }
    if (buf_add(&base, first.data, first.length) != 0 || buf_char(&base, '.') != 0
        || buf_add(&base, last.data, last.length) != 0) {
        buf_free(&first);
        buf_free(&last);
        buf_free(&base);
        buf_free(&candidate);
        return reject_user("new user id could not make a username\n", finish);
    }
    buf_free(&first);
    buf_free(&last);
    if (buf_add(&candidate, base.data, base.length) != 0) {
        buf_free(&base);
        buf_free(&candidate);
        return reject_user("new user id could not make a username\n", finish);
    }
    for (number = 0; number < 420; number++) {
        candidate.length = base.length;
        candidate.data[candidate.length] = '\0';
        if (number > 0) {
            char suffix[16];
            int wrote = snprintf(suffix, sizeof suffix, "%u", number + 1);
            if (wrote < 0 || buf_add(&candidate, suffix, (size_t)wrote) != 0) {
                buf_free(&base);
                buf_free(&candidate);
                return reject_user("new user id could not make a username\n", finish);
            }
        }
        if (!name_is_taken(lines + 2, count - 2, candidate.data, candidate.length)) {
            /* Piece 361. Finish 2 keeps the later command's line.
               The username stays off the screen and is not kept. */
            if (finish == 2) {
                buf_free(&base);
                buf_free(&candidate);
                return 0;
            }
            if (write_all(1, candidate.data, candidate.length) != 0
                || write_all(1, "\n", 1) != 0) {
                buf_free(&base);
                buf_free(&candidate);
                return reject_user(
                    "new user id could not write the username\n", finish
                );
            }
            buf_free(&base);
            buf_free(&candidate);
            return 0;
        }
    }
    buf_free(&base);
    buf_free(&candidate);
    return reject_user("new user id could not make a username\n", finish);
}

static int same_file_path(const char *left, const char *right) {
    struct stat left_info;
    struct stat right_info;
    if (strcmp(left, right) == 0)
        return 1;
    if (stat(left, &left_info) != 0 || stat(right, &right_info) != 0)
        return 0;
    return left_info.st_dev == right_info.st_dev
        && left_info.st_ino == right_info.st_ino;
}

static int reject_zip(const char *text, int finish) {
    /* Piece 337. Finish 0 returns without a reason. The composer
       holds every other finish. */
    return hand_reason(text, text == NULL ? 0 : strlen(text), finish);
}

/* Tar can create directories without read permission; restore enough access
   to remove an unpublished stage or the old tree after an exchange. */
static void zip_allow_cleanup(const char *path) {
    struct stat info;
    DIR *dir;
    int fd = open(path, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &info) != 0 || !S_ISDIR(info.st_mode)) {
        if (fd >= 0) close(fd);
        return;
    }
    (void)fchmod(fd, (info.st_mode & 0777) | 0700);
    dir = fdopendir(fd);
    if (dir == NULL) {
        close(fd);
        return;
    }
    for (;;) {
        struct dirent *entry = readdir(dir);
        char *child;
        if (entry == NULL)
            break;
        if (name_is_dot(entry->d_name))
            continue;
        child = join_folder(path, strlen(path), entry->d_name);
        if (child != NULL) {
            zip_allow_cleanup(child);
            free(child);
        }
    }
    closedir(dir);
}

struct zip_entry {
    char *path, *temp, *backup, *link;
    struct j1_target target;
    int kind, created, published, origin;
    dev_t pub_dev; ino_t pub_ino; off_t pub_size;
    time_t pub_mtim_sec; long pub_mtim_nsec;
    int pub_valid;
    struct stat temp_identity;
    int temp_identity_valid;
    struct stat backup_identity;
    int backup_identity_valid;
    struct stat dst_identity;
    int dst_identity_valid;
};

static int lstat_eintr(const char *path, struct stat *st) {
    int rc;
    do { rc = lstat(path, st); } while (rc < 0 && errno == EINTR);
    return rc;
}

struct zip_plan {
    struct zip_entry *entries;
    size_t length, capacity;
};

static struct zip_entry *zip_add_entry(struct zip_plan *plan) {
    struct zip_entry *next;
    if (plan->length == plan->capacity) {
        size_t capacity = plan->capacity ? plan->capacity * 2 : 16;
        next = realloc(plan->entries, capacity * sizeof *next);
        if (next == NULL)
            return NULL;
        plan->entries = next;
        plan->capacity = capacity;
    }
    next = &plan->entries[plan->length++];
    memset(next, 0, sizeof *next);
    next->origin = -1;
    return next;
}

/* A reserved name for a backup in the same directory as its destination. */
static int zip_backup(const char *path, char **backup, struct stat *identity) {
    struct j1_target t = {0};
    char *name = NULL;
    int fd = -1, old = -1, ok = -1, owns_name = 0, owned_origin = -1, backup_origin = -1;
    struct stat st, owned_st, current_st, backup_st;
    int have_backup_st = 0;
    int have_owned_st = 0;
    char bytes[16384];
    ssize_t n;
    t.parent_dir = strdup(path);
    if (t.parent_dir == NULL)
        return -1;
    {
        char *slash = strrchr(t.parent_dir, '/');
        if (slash == NULL) {
            free(t.parent_dir);
            return -1;
        }
        if (slash == t.parent_dir)
            slash[1] = '\0';
        else
            *slash = '\0';
    }
    if (j1_make_temp_at(&t, ".perform-unzip-backup-", &name, &fd, &owned_origin) != 0)
        goto done;
    owns_name = 1;
    if (fstat(fd, &owned_st) != 0) {
        int saved = errno; j1_unlink_temp_at(owned_origin, name);
        owns_name = 0; errno = saved; goto done;
    }
    have_owned_st = 1;
    close(fd);
    fd = -1;
    int check;
    do { check = lstat(name, &current_st); } while (check < 0 && errno == EINTR);
    if (check != 0
        || current_st.st_dev != owned_st.st_dev
        || current_st.st_ino != owned_st.st_ino
        || unlink(name) != 0)
        goto done;
    owns_name = 0;
    if (link(path, name) != 0) {
        if (lstat_eintr(path, &st) != 0) goto done;
        if (S_ISLNK(st.st_mode)) {
            size_t cap = 128;
            char *target = NULL;
            for (;;) {
                char *grown = realloc(target, cap + 1);
                if (grown == NULL) { free(target); goto done; }
                target = grown;
                do { n = readlink(path, target, cap); }
                while (n < 0 && errno == EINTR);
                if (n <= 0) { free(target); goto done; }
                if ((size_t)n < cap) break;
                if (cap > PATH_MAX) { free(target); errno = ENAMETOOLONG; goto done; }
                cap = cap * 2 > PATH_MAX + 1 ? PATH_MAX + 1 : cap * 2;
            }
            target[n] = '\0';
            int rc;
            do { rc = symlink(target, name); }
            while (rc < 0 && errno == EINTR);
            if (rc == 0) {
                *backup = name; name = NULL; owns_name = 0; ok = 0;
            }
            free(target);
            goto done;
        }
        if (!S_ISREG(st.st_mode)) { errno = EINVAL; goto done; }
        old = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        if (old < 0 || fstat(old, &st) != 0 || !S_ISREG(st.st_mode)
            || j1_make_temp_at(&t, ".perform-unzip-backup-", backup, &fd, &backup_origin) != 0)
            goto done;
        if (fstat(fd, &backup_st) != 0) {
            int saved = errno; j1_unlink_temp_at(backup_origin, *backup);
            free(*backup); *backup = NULL; errno = saved; goto done;
        }
        have_backup_st = 1;
        while ((n = read(old, bytes, sizeof bytes)) != 0) {
            if (n < 0 && errno == EINTR)
                continue;
            if (n < 0 || write_all(fd, bytes, (size_t)n) != 0)
                goto done;
        }
        if (fchmod(fd, st.st_mode & 07777) != 0 || fsync(fd) != 0)
            goto done;
    } else {
        *backup = name;
        name = NULL;
        owns_name = 0;
    }
    ok = 0;
done:
    if (ok == 0 && *backup != NULL && lstat_eintr(*backup, identity) != 0) {
        int saved = errno;
        (void)unlinkat(backup_origin >= 0 ? backup_origin : owned_origin,
                       strrchr(*backup, '/') + 1, 0);
        ok = -1;
        errno = saved;
    }
    if (old >= 0)
        close(old);
    if (fd >= 0)
        close(fd);
    if (ok != 0 && *backup != NULL) {
        if (have_backup_st && lstat_eintr(*backup, &current_st) == 0
            && current_st.st_dev == backup_st.st_dev
            && current_st.st_ino == backup_st.st_ino)
            (void)unlink(*backup);
        free(*backup);
        *backup = NULL;
    }
    if (owns_name && have_owned_st && name != NULL
        && lstat_eintr(name, &current_st) == 0
        && current_st.st_dev == owned_st.st_dev
        && current_st.st_ino == owned_st.st_ino)
        (void)unlink(name);
    free(name);
    if (owned_origin >= 0) close(owned_origin);
    if (backup_origin >= 0) close(backup_origin);
    free(t.parent_dir);
    return ok;
}

/* Resolve a link lexically from its containing directory. */
static int zip_link_stays_inside(const char *target, size_t depth) {
    const char *p = target;
    if (*p == '/') return 0;
    while (*p) {
        const char *end = strchr(p, '/');
        size_t n = end ? (size_t)(end - p) : strlen(p);
        if (n == 2 && p[0] == '.' && p[1] == '.') {
            if (depth == 0) return 0;
            depth--;
        } else if (n && !(n == 1 && p[0] == '.')) {
            depth++;
        }
        if (!end) break;
        p = end + 1;
    }
    return 1;
}

/* Check the extracted tree as well as the archive spelling: a link may
   traverse another link before a later '..' is interpreted. */
static int zip_source_link_inside(int source, const char *name, int root) {
    char *path = NULL;
    char *resolved;
    char root_path[64];
    char *root_name;
    int good;
    if (asprintf(&path, "/proc/self/fd/%d/%s", source, name) < 0)
        return 0;
    snprintf(root_path, sizeof root_path, "/proc/self/fd/%d", root);
    root_name = realpath(root_path, NULL);
    resolved = realpath(path, NULL);
    /* A dangling final component is fine if its containing directory stays
       inside the extracted tree. */
    if (resolved == NULL && errno == ENOENT) {
        char link[PATH_MAX];
        ssize_t n = readlinkat(source, name, link, sizeof link - 1);
        if (n > 0 && n < (ssize_t)sizeof link - 1) {
            char *slash;
            link[n] = '\0';
            slash = strrchr(link, '/');
            if (slash == NULL) resolved = realpath(root_path, NULL);
            else {
                char *base;
                char *parent;
                *slash = '\0';
                snprintf(root_path, sizeof root_path, "/proc/self/fd/%d", source);
                base = realpath(root_path, NULL);
                parent = base ? join_folder(base, strlen(base), link) : NULL;
                resolved = parent ? realpath(parent, NULL) : NULL;
                free(parent); free(base);
            }
        }
    }
    good = root_name != NULL && resolved != NULL
        && strncmp(resolved, root_name, strlen(root_name)) == 0
        && (resolved[strlen(root_name)] == '/' || resolved[strlen(root_name)] == '\0');
    free(path); free(root_name); free(resolved);
    return good;
}

/* The directory holding the entry path must still be the pinned destination
   directory. Check that directory itself, not the parent of a final symlink's
   target, so a pre-existing symlink is still written through, while a
   destination subdirectory swapped for a symlink is refused. */
static int zip_entry_parent_is_pinned(const char *path, const struct stat *pinned) {
    char *parent = NULL;
    char *leaf = NULL;
    struct stat st;
    int ok;
    if (j1_split_parent_leaf(path, &parent, &leaf) != 0)
        return 0;
    ok = stat(parent, &st) == 0
        && st.st_dev == pinned->st_dev
        && st.st_ino == pinned->st_ino;
    free(parent);
    free(leaf);
    return ok;
}

static int zip_stage_entries(int source, int dest, const char *parent,
                             struct zip_plan *plan, size_t depth, int root) {
    int dirdup = dup(source);
    DIR *dir = dirdup >= 0 ? fdopendir(dirdup) : NULL;
    struct dirent *item;
    int failed = dir == NULL;
    if (dir == NULL) {
        if (dirdup >= 0)
            close(dirdup);
        return -1;
    }
    while (!failed) {
        struct stat src, dst, opened;
        struct zip_entry *entry;
        size_t entry_index;
        int srcfd = -1, dstfd = -1, tempfd = -1, missing = 0;
        errno = 0;
        item = readdir(dir);
        if (item == NULL) {
            if (errno != 0) failed = 1;
            break;
        }
        if (name_is_dot(item->d_name))
            continue;
        entry = zip_add_entry(plan);
        if (entry == NULL) { failed = 1; break; }
        entry_index = plan->length - 1;
        entry->path = join_folder(parent, strlen(parent), item->d_name);
        if (entry->path == NULL
            || fstatat(source, item->d_name, &src, AT_SYMLINK_NOFOLLOW) != 0) {
            failed = 1;
            break;
        }
        if (S_ISDIR(src.st_mode)) {
            int existed = fstatat(dest, item->d_name, &dst, AT_SYMLINK_NOFOLLOW) == 0;
            entry->kind = 1;
            if (existed && !S_ISDIR(dst.st_mode)) { failed = 1; break; }
            if (!existed) {
                if (errno != ENOENT || mkdirat(dest, item->d_name, 0777) != 0) {
                    failed = 1;
                    break;
                }
                entry->created = 1;
                if (fstatat(dest, item->d_name, &entry->dst_identity,
                            AT_SYMLINK_NOFOLLOW) != 0) { failed = 1; break; }
                entry->dst_identity_valid = 1;
            }
            entry->origin = dup(dest);
            if (entry->origin < 0) { failed = 1; break; }
            srcfd = openat(source, item->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            dstfd = openat(dest, item->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (srcfd < 0 || dstfd < 0 || fstat(dstfd, &opened) != 0
                || !S_ISDIR(opened.st_mode)
                || (existed && (opened.st_dev != dst.st_dev || opened.st_ino != dst.st_ino))
                || (entry->created && (opened.st_dev != entry->dst_identity.st_dev
                    || opened.st_ino != entry->dst_identity.st_ino))
                || fstatat(dest, item->d_name, &dst, AT_SYMLINK_NOFOLLOW) != 0
                || dst.st_dev != opened.st_dev || dst.st_ino != opened.st_ino
                || zip_stage_entries(srcfd, dstfd, entry->path, plan, depth + 1, root) != 0)
                failed = 1;
            entry = &plan->entries[entry_index];
        } else if (S_ISREG(src.st_mode)) {
            char bytes[16384];
            ssize_t n;
            struct stat pinned;
            entry->kind = 2;
            srcfd = openat(source, item->d_name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
            if (srcfd < 0 || fstat(dest, &pinned) != 0
                || j1_resolve(entry->path, J1_CREATE | J1_FOR_WRITE,
                                       &missing, &entry->target) != 0
                || !zip_entry_parent_is_pinned(entry->path, &pinned)
                || j1_make_temp_at(&entry->target, ".perform-unzip-",
                                &entry->temp, &tempfd, &entry->origin) != 0) {
                failed = 1;
            }
            if (!failed) {
                entry->temp_identity_valid = fstat(tempfd, &entry->temp_identity) == 0;
                if (!entry->temp_identity_valid) j1_unlink_temp_at(entry->origin, entry->temp);
            }
            if (!entry->temp_identity_valid) {
                    if (!failed && entry->origin >= 0)
                        (void)unlinkat(entry->origin, strrchr(entry->temp, '/') + 1, 0);
                    failed = 1;
                }
            while (!failed) {
                n = read(srcfd, bytes, sizeof bytes);
                if (n < 0 && errno == EINTR)
                    continue;
                if (n < 0 || (n > 0 && write_all(tempfd, bytes, (size_t)n) != 0))
                    failed = 1;
                if (n <= 0)
                    break;
            }
            if (!failed && (fchmod(tempfd, entry->target.exists
                                   ? entry->target.mode : (mode_t)(0666 & ~j1_get_umask())) != 0
                            || fsync(tempfd) != 0))
                failed = 1;
        } else if (S_ISLNK(src.st_mode)) {
            char link[PATH_MAX];
            ssize_t len;
            int existed;
            entry->kind = 3;
            existed = fstatat(dest, item->d_name, &dst, AT_SYMLINK_NOFOLLOW) == 0;
            if ((existed && S_ISDIR(dst.st_mode)) || (!existed && errno != ENOENT)) {
                failed = 1;
                break;
            }
            len = readlinkat(source, item->d_name, link, sizeof link - 1);
            if (len <= 0 || len >= (ssize_t)sizeof link - 1)
                failed = 1;
            else {
                link[len] = '\0';
                entry->link = strdup(link);
                if (entry->link == NULL || !zip_link_stays_inside(entry->link, depth)
                    || !zip_source_link_inside(source, item->d_name, root))
                    failed = 1;
            }
            if (!failed) {
                struct j1_target t = {0};
                char *slash = strrchr(entry->path, '/');
                t.parent_dir = strndup(entry->path,
                    (size_t)(slash - entry->path) ?: 1);
                if (t.parent_dir == NULL
                    || j1_make_temp_at(&t, ".perform-unzip-", &entry->temp, &tempfd, &entry->origin) != 0)
                    failed = 1;
                free(t.parent_dir);
                if (!failed && fstat(tempfd, &entry->temp_identity) != 0) {
                    j1_unlink_temp_at(entry->origin, entry->temp);
                    failed = 1;
                }
                if (!failed) {
                    int closed = close(tempfd);
                    tempfd = -1;
                    if (closed != 0) failed = 1;
                }
                if (!failed && ((unlinkat(entry->origin, strrchr(entry->temp, '/') + 1, 0) != 0)
                                || symlinkat(entry->link, entry->origin, strrchr(entry->temp, '/') + 1) != 0))
                    failed = 1;
                if (!failed) entry->temp_identity_valid =
                    fstatat(entry->origin, strrchr(entry->temp, '/') + 1,
                            &entry->temp_identity, AT_SYMLINK_NOFOLLOW) == 0;
                if (!entry->temp_identity_valid) {
                    if (!failed && entry->origin >= 0)
                        (void)unlinkat(entry->origin, strrchr(entry->temp, '/') + 1, 0);
                    failed = 1;
                }
                tempfd = -1;
            }
        } else
            failed = 1;
        if (srcfd >= 0)
            close(srcfd);
        if (dstfd >= 0)
            close(dstfd);
        if (tempfd >= 0 && close(tempfd) != 0)
            failed = 1;
        if (entry->origin >= 0) {
            struct stat here, earlier;
            if (fstat(entry->origin, &here) != 0) failed = 1;
            for (size_t k = 0; !failed && k < entry_index; k++) {
                struct zip_entry *prev = &plan->entries[k];
                if (prev->origin >= 0 && fstat(prev->origin, &earlier) == 0
                    && earlier.st_dev == here.st_dev && earlier.st_ino == here.st_ino) {
                    close(entry->origin); entry->origin = prev->origin; break;
                }
            }
        }
    }
    closedir(dir);
    return failed ? -1 : 0;
}

static void zip_record_published(struct zip_entry *e, const struct stat *st) {
    e->pub_dev = st->st_dev; e->pub_ino = st->st_ino;
    e->pub_size = st->st_size; e->pub_mtim_sec = st->st_mtim.tv_sec;
    e->pub_mtim_nsec = st->st_mtim.tv_nsec; e->pub_valid = 1;
}

static int zip_same_published(const struct zip_entry *e, const struct stat *st) {
    return e->pub_valid && st->st_dev == e->pub_dev && st->st_ino == e->pub_ino
        && st->st_size == e->pub_size && st->st_mtim.tv_sec == e->pub_mtim_sec
        && st->st_mtim.tv_nsec == e->pub_mtim_nsec;
}

static int zip_publish_plan(struct zip_plan *plan) {
    size_t i;
    for (i = 0; i < plan->length; i++) {
        struct zip_entry *e = &plan->entries[i];
        struct stat st, dst_parent;
        int lockfd = -1, fd = -1;
        if (e->kind == 1)
            continue;
        if (e->kind == 2) {
            if (j1_lock_parent_dir(&e->target, &lockfd) != 0)
                return -1;
            for (size_t k = i; k-- > 0;) {
                struct zip_entry *prev = &plan->entries[k];
                if (prev->kind == 2 && prev->published
                    && strcmp(prev->target.resolved, e->target.resolved) == 0) {
                    struct j1_target fresh;
                    struct stat current;
                    int missing = 0;
                    if (j1_resolve(e->path, J1_CREATE | J1_FOR_WRITE, &missing, &fresh) != 0) {
                        j1_unlock_parent_dir(lockfd); return -1;
                    }
                    if (fstatat(lockfd, strrchr(fresh.resolved, '/') + 1, &current,
                                AT_SYMLINK_NOFOLLOW) != 0 || !zip_same_published(prev, &current)
                        || strcmp(fresh.resolved, e->target.resolved) != 0) {
                        j1_target_free(&fresh); j1_unlock_parent_dir(lockfd);
                        errno = ESTALE; return -1;
                    }
                    j1_target_free(&e->target); e->target = fresh;
                    break;
                }
            }
            if (!e->temp_identity_valid || fstatat(e->origin, strrchr(e->temp, '/') + 1, &st,
                        AT_SYMLINK_NOFOLLOW) != 0
                || st.st_dev != e->temp_identity.st_dev || st.st_ino != e->temp_identity.st_ino) {
                j1_unlock_parent_dir(lockfd); return -1;
            }
            zip_record_published(e, &st);
            if (e->target.exists && zip_backup(e->target.resolved, &e->backup, &e->backup_identity) != 0) {
                j1_unlock_parent_dir(lockfd);
                return -1;
            }
            if (e->backup != NULL) e->backup_identity_valid = 1;
            if (j1_publish_temp_at_id(e->path, &e->target, e->origin, e->temp,
                                J1_CREATE | J1_FOR_WRITE, &e->temp_identity) != 0) {
                /* j1_publish_temp already performed identity-safe cleanup. */
                free(e->temp);
                e->temp = NULL;
                j1_unlock_parent_dir(lockfd);
                return -1;
            }
            free(e->temp);
            e->temp = NULL;
            e->published = 1;
            j1_unlock_parent_dir(lockfd);
        } else {
            char *slash = strrchr(e->path, '/');
            char *parent;
            if (slash == NULL)
                return -1;
            parent = strndup(e->path, (size_t)(slash - e->path) ?: 1);
            if (parent == NULL)
                return -1;
            fd = open(parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            free(parent);
            if (fd < 0)
                return -1;
            while (flock(fd, LOCK_EX) != 0) {
                if (errno != EINTR) { close(fd); return -1; }
            }
            if (fstat(fd, &st) != 0 || fstat(e->origin, &dst_parent) != 0
                || st.st_dev != dst_parent.st_dev || st.st_ino != dst_parent.st_ino) {
                close(fd); errno = ESTALE; return -1;
            }
            if (fstatat(fd, slash + 1, &st, AT_SYMLINK_NOFOLLOW) == 0) {
                e->dst_identity = st;
                e->dst_identity_valid = 1;
                if (S_ISREG(st.st_mode)) {
                    struct j1_target writable;
                    int missing = 0;
                    if (j1_resolve(e->path, J1_CREATE | J1_FOR_WRITE,
                                   &missing, &writable) != 0) { close(fd); return -1; }
                    j1_target_free(&writable);
                }
                if (S_ISDIR(st.st_mode) || zip_backup(e->path, &e->backup, &e->backup_identity) != 0) {
                    close(fd);
                    return -1;
                }
                e->backup_identity_valid = 1;
            } else if (errno != ENOENT) {
                close(fd);
                return -1;
            }
            {
                char *check_parent = strndup(e->path, (size_t)(slash - e->path) ?: 1);
                struct stat current_parent, locked_parent;
                int good = check_parent != NULL && stat(check_parent, &current_parent) == 0
                    && fstat(fd, &locked_parent) == 0
                    && current_parent.st_dev == locked_parent.st_dev
                    && current_parent.st_ino == locked_parent.st_ino;
                free(check_parent);
                if (!good) { close(fd); errno = ESTALE; return -1; }
            }
            if (!e->temp_identity_valid
                || fstatat(e->origin, strrchr(e->temp, '/') + 1, &st,
                           AT_SYMLINK_NOFOLLOW) != 0 || !S_ISLNK(st.st_mode)
                || st.st_dev != e->temp_identity.st_dev
                || st.st_ino != e->temp_identity.st_ino) { close(fd); return -1; }
            zip_record_published(e, &st);
            if (e->dst_identity_valid) {
                if (fstatat(fd, slash + 1, &st, AT_SYMLINK_NOFOLLOW) != 0
                    || st.st_dev != e->dst_identity.st_dev
                    || st.st_ino != e->dst_identity.st_ino) {
                    close(fd); errno = ESTALE; return -1;
                }
            }
            int rename_rc;
            do {
                rename_rc = renameat2(e->origin, strrchr(e->temp, '/') + 1,
                                      fd, slash + 1,
                                      e->dst_identity_valid ? RENAME_EXCHANGE : RENAME_NOREPLACE);
            } while (rename_rc < 0 && errno == EINTR);
            if (rename_rc != 0) {
                close(fd);
                return -1;
            }
            if (e->dst_identity_valid) {
                if (fstatat(e->origin, strrchr(e->temp, '/') + 1, &st,
                            AT_SYMLINK_NOFOLLOW) != 0
                    || st.st_dev != e->dst_identity.st_dev
                    || st.st_ino != e->dst_identity.st_ino) {
                    int saved = ESTALE;
                    do { rename_rc = renameat2(e->origin, strrchr(e->temp, '/') + 1,
                                               fd, slash + 1, RENAME_EXCHANGE); }
                    while (rename_rc < 0 && errno == EINTR);
                    if (rename_rc != 0) saved = errno;
                    close(fd); errno = saved; return -1;
                }
                j1_unlink_temp_at_id(e->origin, e->temp, &st);
            }
            member_committed = 1;
            free(e->temp);
            e->temp = NULL;
            e->published = 1;
            close(fd);
        }
    }
    return 0;
}

static int zip_dispose_plan(struct zip_plan *plan, int rollback) {
    size_t i = plan->length;
    int incomplete = 0;
    while (i-- > 0) {
        struct zip_entry *e = &plan->entries[i];
        if (rollback && e->published) {
            int lockfd = -1, rc;
            struct stat cur;
            const char *path = e->kind == 2 ? e->target.resolved : e->path;
            const char *leaf = strrchr(path, '/');
            if (e->kind == 2) {
                if (j1_lock_parent_dir(&e->target, &lockfd) != 0) incomplete = 1;
            } else {
                char *parent = leaf ? strndup(path, (size_t)(leaf - path) ?: 1) : NULL;
                if (parent != NULL) lockfd = open(parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
                free(parent);
                if (lockfd >= 0) {
                    while (flock(lockfd, LOCK_EX) != 0) {
                        if (errno != EINTR) { close(lockfd); lockfd = -1; break; }
                    }
                }
                if (lockfd < 0) incomplete = 1;
            }
            if (lockfd >= 0) {
                if (leaf == NULL || fstatat(lockfd, leaf + 1, &cur,
                    AT_SYMLINK_NOFOLLOW) != 0 || !zip_same_published(e, &cur)) {
                    incomplete = 1;
                } else if (e->backup != NULL) {
                    const char *backup_leaf = strrchr(e->backup, '/');
                    struct stat backup_st;
                    if (!e->backup_identity_valid || backup_leaf == NULL
                        || fstatat(lockfd, backup_leaf + 1, &backup_st,
                                   AT_SYMLINK_NOFOLLOW) != 0
                        || backup_st.st_dev != e->backup_identity.st_dev
                        || backup_st.st_ino != e->backup_identity.st_ino)
                        incomplete = 1;
                    else {
                        do { rc = renameat(lockfd, backup_leaf + 1, lockfd, leaf + 1); }
                        while (rc < 0 && errno == EINTR);
                        if (rc != 0) incomplete = 1;
                        else { free(e->backup); e->backup = NULL; }
                    }
                } else {
                    do { rc = unlinkat(lockfd, leaf + 1, 0); }
                    while (rc < 0 && errno == EINTR);
                    if (rc != 0 && errno != ENOENT) incomplete = 1;
                }
                j1_unlock_parent_dir(lockfd);
            }
        }
        if (e->temp != NULL) {
            if (e->temp_identity_valid) j1_unlink_temp_at_id(e->origin, e->temp,
                &e->temp_identity);
        }
        if (e->backup != NULL && (!rollback || !e->published)) {
            struct stat cur;
            if (e->backup_identity_valid && lstat_eintr(e->backup, &cur) == 0
                && cur.st_dev == e->backup_identity.st_dev
                && cur.st_ino == e->backup_identity.st_ino) (void)unlink(e->backup);
        }
        if (rollback && e->kind == 1 && e->created) {
            struct stat cur;
            const char *leaf = strrchr(e->path, '/');
            if (!e->dst_identity_valid || e->origin < 0 || leaf == NULL
                || fstatat(e->origin, leaf + 1, &cur, AT_SYMLINK_NOFOLLOW) != 0
                || cur.st_dev != e->dst_identity.st_dev
                || cur.st_ino != e->dst_identity.st_ino
                || unlinkat(e->origin, leaf + 1, AT_REMOVEDIR) != 0)
                incomplete = 1;
        }
        free(e->path); free(e->temp); free(e->backup); free(e->link);
        j1_target_free(&e->target);
        if (e->origin >= 0) {
            int shared = 0;
            for (size_t k = 0; k < i; k++) if (plan->entries[k].origin == e->origin) shared = 1;
            if (!shared) close(e->origin);
        }
    }
    free(plan->entries);
    return incomplete;
}

static int zip_publish_entries(int source, int dest) {
    struct zip_plan plan = {0};
    char proc[64], parent[PATH_MAX];
    int failed;
    snprintf(proc, sizeof proc, "/proc/self/fd/%d", dest);
    if (realpath(proc, parent) == NULL)
        return -1;
    failed = zip_stage_entries(source, dest, parent, &plan, 0, source) != 0;
    if (!failed)
        failed = zip_publish_plan(&plan) != 0;
    int incomplete = zip_dispose_plan(&plan, failed);
    return failed ? (incomplete ? -2 : -1) : 0;
}

/* Publication copies every regular entry, including each extracted hardlink. */
static int zip_count_extracted(int source, unsigned long long *total) {
    int copy = openat(source, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    DIR *dir = copy >= 0 ? fdopendir(copy) : NULL;
    struct dirent *item;
    int failed = dir == NULL;
    if (dir == NULL) { if (copy >= 0) close(copy); return -1; }
    while (!failed) {
        struct stat st;
        int child;
        errno = 0;
        item = readdir(dir);
        if (item == NULL) { if (errno) failed = 1; break; }
        if (name_is_dot(item->d_name)) continue;
        if (fstatat(source, item->d_name, &st, AT_SYMLINK_NOFOLLOW) != 0) { failed = 1; break; }
        if (S_ISREG(st.st_mode)) {
            if (st.st_size < 0 || (unsigned long long)st.st_size > 256ULL * 1024 * 1024 - *total)
                failed = 1;
            else *total += (unsigned long long)st.st_size;
        } else if (S_ISDIR(st.st_mode)) {
            child = openat(source, item->d_name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (child < 0) failed = 1;
            else { failed = zip_count_extracted(child, total) != 0; close(child); }
        }
    }
    closedir(dir);
    return failed ? -1 : 0;
}

static char *resolve_tool_candidate(const char *candidate, int *exe_fd) {
    struct stat path_st, read_st;
    int path_fd = open(candidate, O_PATH | O_CLOEXEC);
    int read_fd;
    int fd;
    if (path_fd < 0) return NULL;
    if (fstat(path_fd, &path_st) != 0 || !S_ISREG(path_st.st_mode)
        || faccessat(AT_FDCWD, candidate, X_OK, AT_EACCESS) != 0) {
        close(path_fd); return NULL;
    }
    read_fd = open(candidate, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (read_fd >= 0) {
        if (fstat(read_fd, &read_st) != 0 || !S_ISREG(read_st.st_mode)
            || read_st.st_dev != path_st.st_dev || read_st.st_ino != path_st.st_ino) {
            close(read_fd); close(path_fd); return NULL;
        }
        close(path_fd);
        fd = read_fd;
    } else if (errno == EACCES) {
        fd = path_fd;
    } else {
        close(path_fd); return NULL;
    }
    if (fd < 3) {
        int safe_fd = fcntl(fd, F_DUPFD_CLOEXEC, 3);
        close(fd);
        if (safe_fd < 0) return NULL;
        fd = safe_fd;
    }
    char *copy = strdup(candidate);
    if (!copy) { close(fd); return NULL; }
    char *slash = strrchr(copy, '/');
    if (!slash || !slash[1] || strcmp(slash + 1, ".") == 0 || strcmp(slash + 1, "..") == 0) {
        free(copy); close(fd); return NULL;
    }
    char *base = strdup(slash + 1);
    if (slash == copy) slash[1] = 0; else *slash = 0;
    char *parent = realpath(copy, NULL);
    char *result = parent && base ? join_folder(parent, strlen(parent), base) : NULL;
    free(copy); free(base); free(parent);
    if (result) *exe_fd = fd; else close(fd);
    return result;
}

static char *resolve_tool_path(const char *name, int *exe_fd) {
    *exe_fd = -1;
    if (!name || !*name) return NULL;
    if (strchr(name, '/')) {
        if (name[0] == '/') return resolve_tool_candidate(name, exe_fd);
        char *cwd = getcwd(NULL, 0);
        char *path = cwd ? join_folder(cwd, strlen(cwd), name) : NULL;
        char *result = path ? resolve_tool_candidate(path, exe_fd) : NULL;
        free(cwd); free(path); return result;
    }
    const char *path = getenv("PATH");
    const char *segment = path ? path : "/bin:/usr/bin";
    char *result = NULL;
    int saw_abs = 0;
    while (segment && !result) {
        const char *end = strchr(segment, ':');
        size_t len = end ? (size_t)(end - segment) : strlen(segment);
        if (len && *segment == '/') {
            char *parent = strndup(segment, len);
            saw_abs = 1;
            if (parent) {
                char *candidate = join_folder(parent, len, name);
                if (candidate) result = resolve_tool_candidate(candidate, exe_fd);
                free(candidate); free(parent);
            }
        }
        segment = end ? end + 1 : NULL;
    }
    if (!result && !saw_abs) {
        const char *fallback = "/bin:/usr/bin";
        for (segment = fallback; segment && !result;) {
            const char *end = strchr(segment, ':');
            size_t len = end ? (size_t)(end - segment) : strlen(segment);
            char *parent = len ? strndup(segment, len) : NULL;
            if (parent) {
                char *candidate = join_folder(parent, len, name);
                if (candidate) result = resolve_tool_candidate(candidate, exe_fd);
                free(candidate); free(parent);
            }
            segment = end ? end + 1 : NULL;
        }
    }
    return result;
}

static int run_tool_at(int dirfd, char *argv[], struct captured *out,
                       int *code, long long stall, const char *leaf) {
    int result, exe_fd = -1;
    if (dirfd < 0) return -1;
    char *exe = resolve_tool_path(argv[0], &exe_fd);
    if (exe == NULL) return -2;
    char *original_exe = argv[0];
    argv[0] = exe;
    result = run_fetch_at_fd(dirfd, exe_fd, argv, -1, out, NULL, code, stall, leaf);
    argv[0] = original_exe;
    close(exe_fd);
    free(exe);
    return result;
}

int zip_and_unzip(const struct result_line *lines, size_t count, int finish) {
    char *word = NULL;
    char *folder = NULL;
    char *archive = NULL;
    int packing;
    if (lines == NULL || count != 3)
        return 0;
    if (has_nul(&lines[0]) || has_nul(&lines[1]) || has_nul(&lines[2]))
        return reject_zip("zip and unzip could not pack the folder\n", finish);
    word = copy_c_string(lines[0].text, lines[0].length);
    folder = copy_c_string(lines[1].text, lines[1].length);
    archive = copy_c_string(lines[2].text, lines[2].length);
    if (word == NULL || folder == NULL || archive == NULL) {
        free(word);
        free(folder);
        free(archive);
        return reject_zip("zip and unzip could not pack the folder\n", finish);
    }
    if (strcmp(word, "zip") == 0)
        packing = 1;
    else if (strcmp(word, "unzip") == 0)
        packing = 0;
    else {
        free(word);
        free(folder);
        free(archive);
        return 0;
    }
    free(word);
    if (packing) {
        struct j1_target t;
        int missing = 0;
        char *temp = NULL;
        char *absolute_folder = NULL;
        char *absolute_temp = NULL, *exclude = NULL, *exclude_dest = NULL;
        int temp_fd = -1, temp_origin = -1;
        int code = 1;
        char *argv[14];
        if (j1_resolve(archive, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0) {
            free(folder);
            free(archive);
            return reject_zip("zip and unzip could not pack the folder\n", finish);
        }
        {
            sigset_t old_tmask;
            int mk_rc;
            block_term_sigs(&old_tmask);
            mk_rc = j1_make_temp_at(&t, ".perform-zip-", &temp, &temp_fd, &temp_origin);
            if (mk_rc == 0)
                register_active_temp_file(ACTIVE_TEMP_ZIP, temp_origin, temp);
            restore_term_sigs(&old_tmask);
            if (mk_rc != 0) {
                if (temp_origin >= 0) close(temp_origin);
                j1_target_free(&t);
                free(folder);
                free(archive);
                return reject_zip("zip and unzip could not pack the folder\n", finish);
            }
        }
        struct stat temp_identity;
    int temp_identity_valid = fstat(temp_fd, &temp_identity) == 0;
    if (!temp_identity_valid) {
        int saved = errno;
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at(temp_origin, temp);
        clear_active_temp_file(ACTIVE_TEMP_ZIP);
        restore_term_sigs(&old_tmask);
        close(temp_fd); if (temp_origin >= 0) close(temp_origin); free(temp);
        j1_target_free(&t); free(folder); free(archive);
        errno = saved;
        return reject_zip("zip and unzip could not pack the folder\n", finish);
    }
        /* Tar writes only inside a private directory; the publish temp stays open. */
        const char *tmp_root = getenv("TMPDIR");
        char *private_dir = NULL;
        int private_fd = -1, packed_fd = -1, pack_failed = 0;
        char bytes[16384];
        ssize_t n;
        if (tmp_root == NULL || tmp_root[0] != '/') tmp_root = "/tmp";
        private_dir = malloc(strlen(tmp_root) + sizeof "/perform-pack-XXXXXX");
        if (private_dir == NULL) pack_failed = 1;
        else {
            sprintf(private_dir, "%s/perform-pack-XXXXXX", tmp_root);
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            if (mkdtemp(private_dir) == NULL) pack_failed = 1;
            else {
                register_active_temp_dir(ACTIVE_DIR_PACK, AT_FDCWD, private_dir);
                private_fd = open(private_dir, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            }
            restore_term_sigs(&old_tmask);
            if (private_fd < 0) pack_failed = 1;
        }
        absolute_folder = realpath(folder, NULL);
        absolute_temp = realpath(temp, NULL);
        if (absolute_folder != NULL && absolute_temp != NULL) {
            size_t len = strlen(absolute_folder);
            const char *relative = NULL;
            if (len == 1 && absolute_folder[0] == '/')
                relative = absolute_temp + 1;
            else if (strncmp(absolute_folder, absolute_temp, len) == 0
                     && absolute_temp[len] == '/')
                relative = absolute_temp + len + 1;
            if (relative != NULL && asprintf(&exclude, "--exclude=./%s", relative) < 0)
                pack_failed = 1;
        }
        if (absolute_folder != NULL && t.exists) {
            size_t len = strlen(absolute_folder);
            const char *relative = NULL;
            if (len == 1 && absolute_folder[0] == '/')
                relative = t.resolved + 1;
            else if (strncmp(absolute_folder, t.resolved, len) == 0
                     && t.resolved[len] == '/')
                relative = t.resolved + len + 1;
            if (relative != NULL && asprintf(&exclude_dest, "--exclude=./%s", relative) < 0)
                pack_failed = 1;
        }
        if (absolute_temp == NULL) pack_failed = 1;
        free(absolute_temp);
        argv[0] = "tar";
        argv[1] = "--force-local";
        argv[2] = "-czf";
        argv[3] = "archive";
        argv[4] = "-C";
        argv[5] = absolute_folder != NULL ? absolute_folder : folder;
        int arg = 6;
        if (exclude != NULL) {
            argv[arg++] = "--no-wildcards";
            argv[arg++] = "--anchored";
            argv[arg++] = exclude;
        }
        if (exclude_dest != NULL) {
            argv[arg++] = "--no-wildcards";
            argv[arg++] = "--anchored";
            argv[arg++] = exclude_dest;
        }
        argv[arg++] = ".";
        argv[arg] = NULL;
        if (!pack_failed && (absolute_folder == NULL
            || run_tool_at(private_fd, argv, NULL, &code, 60, NULL) != 0 || code != 0))
            pack_failed = 1;
        if (!pack_failed) {
            packed_fd = openat(private_fd, "archive", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
            if (packed_fd < 0) pack_failed = 1;
            while (!pack_failed && (n = read(packed_fd, bytes, sizeof bytes)) != 0) {
                if (n < 0 && errno == EINTR) continue;
                if (n < 0 || write_all(temp_fd, bytes, (size_t)n) != 0) pack_failed = 1;
            }
        }
        if (packed_fd >= 0) close(packed_fd);
        {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            if (private_fd >= 0) {
                (void)unlinkat(private_fd, "archive", 0);
                close(private_fd);
            }
            if (private_dir != NULL) (void)rmdir(private_dir);
            clear_active_temp_dir(ACTIVE_DIR_PACK);
            restore_term_sigs(&old_tmask);
        }
        free(private_dir);
        free(exclude);
        free(exclude_dest);
        if (close(temp_fd) != 0) pack_failed = 1;
        if (pack_failed) {
            {
                sigset_t old_tmask;
                free(absolute_folder);
                block_term_sigs(&old_tmask);
                j1_unlink_temp_at_id(temp_origin, temp, temp_identity_valid ? &temp_identity : NULL);
                clear_active_temp_file(ACTIVE_TEMP_ZIP);
                restore_term_sigs(&old_tmask);
            }
            free(temp);
            if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
            free(folder);
            free(archive);
            return reject_zip("zip and unzip could not pack the folder\n", finish);
        }
        free(absolute_folder);
        {
            int fd = temp_origin >= 0
                ? openat(temp_origin, strrchr(temp, '/') + 1,
                         O_RDONLY | O_NOFOLLOW | O_CLOEXEC)
                : open(temp, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
            if (fd < 0 || fchmod(fd, t.mode) != 0 || fsync(fd) != 0 || close(fd) != 0) {
                if (fd >= 0)
                    close(fd);
                {
                    sigset_t old_tmask;
                    block_term_sigs(&old_tmask);
                    j1_unlink_temp_at_id(temp_origin, temp, temp_identity_valid ? &temp_identity : NULL);
                    clear_active_temp_file(ACTIVE_TEMP_ZIP);
                    restore_term_sigs(&old_tmask);
                }
                free(temp);
                if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
                free(folder);
                free(archive);
                return reject_zip("zip and unzip could not pack the folder\n", finish);
            }
        }
        {
            sigset_t old_tmask;
            int pub_rc;
            block_term_sigs(&old_tmask);
            pub_rc = j1_publish_temp_at_id(archive, &t, temp_origin, temp, J1_CREATE | J1_FOR_WRITE,
                                           temp_identity_valid ? &temp_identity : NULL);
            clear_active_temp_file(ACTIVE_TEMP_ZIP);
            restore_term_sigs(&old_tmask);
            if (pub_rc != 0) {
                /* j1_publish_temp performs identity-safe cleanup on failure. */
                free(temp);
                if (temp_origin >= 0) close(temp_origin);
                j1_target_free(&t);
                free(folder);
                free(archive);
                return reject_zip("zip and unzip could not pack the folder\n", finish);
            }
        }
        free(temp);
        if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
        free(folder);
        free(archive);
        return 0;
    }
    {
        const char *tmp = getenv("TMPDIR");
        char *scratch = NULL;
        char *unpack_argv[10];
        struct captured listing = {0};
        char fd_path[64];
        /* Pipe through head so run_fetch never captures more than the listing cap. */
        char *list_argv[] = {"bash", "-o", "pipefail", "-c",
            "tar --quoting-style=escape --force-local -tzf \"$1\" | head -c 8388609", "zip-list", fd_path, NULL};
        char *detail_argv[] = {"bash", "-o", "pipefail", "-c",
            "tar --quoting-style=escape --force-local -tvzf \"$1\" | head -c 8388609", "zip-detail", fd_path, NULL};
        struct captured details = {0};
        struct stat archive_stat;
        int archive_fd = -1;
        int code = 1, source = -1, dest = -1, failed = 0, scratch_created = 0;
        size_t entries = 0;
        unsigned long long expanded = 0;
        int folder_created = 0, folder_identity_valid = 0;
        struct stat folder_identity;
        int prev_committed = member_committed, publish_result = 0;
        size_t i, start;
        /* Keep a regular archive open across both tar invocations. The child
           inherits this descriptor for /proc/self/fd, so path swaps do not matter. */
        archive_fd = open(archive, O_RDONLY | O_NONBLOCK);
        if (archive_fd < 0 || fstat(archive_fd, &archive_stat) != 0
            || !S_ISREG(archive_stat.st_mode)) failed = 1;
        if (!failed) snprintf(fd_path, sizeof fd_path, "/proc/self/fd/%d", archive_fd);
        if (tmp == NULL || tmp[0] != '/')
            tmp = "/tmp";
        scratch = malloc(strlen(tmp) + sizeof "/perform-unzip-XXXXXX");
        if (scratch == NULL)
            failed = 1;
        else {
            {
                sigset_t old_tmask;
                sprintf(scratch, "%s/perform-unzip-XXXXXX", tmp);
                block_term_sigs(&old_tmask);
                if (mkdtemp(scratch) == NULL)
                    failed = 1;
                else {
                    scratch_created = 1;
                    register_active_temp_dir(ACTIVE_DIR_UNZIP, AT_FDCWD, scratch);
                }
                restore_term_sigs(&old_tmask);
            }
        }
        /* Reject unsafe member paths before tar can write any scratch entry. */
        if (!failed && (run_fetch(list_argv, -1, &listing, NULL, &code, 30, NULL) != 0
            || code != 0 || listing.failed))
            failed = 1;
        if (listing.length > 8 * 1024 * 1024) failed = 1;
        for (i = 0, start = 0; !failed && i < listing.length; i++) {
            if (listing.data[i] == '\n') {
                size_t j;
                if (i == start || listing.data[start] == '/') {
                    failed = 1;
                    break;
                }
                for (j = start; j < i; j++) {
                    if (listing.data[j] == '\0' || (listing.data[j] == '.'
                        && j + 1 < i && listing.data[j + 1] == '.'
                        && (j == start || listing.data[j - 1] == '/')
                        && (j + 2 == i || listing.data[j + 2] == '/'))) {
                        failed = 1;
                        break;
                    }
                }
                if (++entries > 10000) failed = 1;
                start = i + 1;
            }
        }
        if (start != listing.length)
            failed = 1;
        /* GNU tar's verbose listing exposes each member's expanded size and
           symlink target before extraction. Limit the total to 256 MiB. */
        if (!failed && (run_fetch(detail_argv, -1, &details, NULL, &code, 30, NULL) != 0
            || code != 0 || details.failed || details.length > 8 * 1024 * 1024)) failed = 1;
        {
            size_t line = 0, member = 0;
            for (i = 0; !failed && i < details.length; i++) if (details.data[i] == '\n') {
                const char *p = details.data + line;
                const char *end = details.data + i;
                char *size_end;
                unsigned long long size;
                size_t member_end = member;
                size_t depth = 0;
                while (member_end < listing.length && listing.data[member_end] != '\n') {
                    if (listing.data[member_end] == '/') depth++;
                    member_end++;
                }
                if (member_end >= listing.length || end - p < 3) { failed = 1; break; }
                /* Skip permissions and owner/group columns. */
                for (int field = 0; field < 2; field++) {
                    while (p < end && *p != ' ') p++;
                    while (p < end && *p == ' ') p++;
                }
                if (p >= end || *p < '0' || *p > '9') { failed = 1; break; }
                errno = 0;
                size = strtoull(p, &size_end, 10);
                if (errno || size_end == p || size > 256ULL * 1024 * 1024 - expanded) failed = 1;
                else expanded += size;
                if (!failed && details.data[line] == 'l') {
                    const char *arrow = NULL;
                    for (const char *q = p; q + 4 <= end; q++)
                        if (memcmp(q, " -> ", 4) == 0) arrow = q;
                    if (arrow == NULL) failed = 1;
                    else {
                        char *target = strndup(arrow + 4, (size_t)(end - arrow - 4));
                        if (target == NULL || !zip_link_stays_inside(target, depth)) failed = 1;
                        free(target);
                    }
                }
                member = member_end + 1;
                line = i + 1;
            }
            if (line != details.length || member != listing.length) failed = 1;
        }
        free(details.data);
        free(listing.data);
        if (!failed) {
            unpack_argv[0] = "tar";
            unpack_argv[1] = "--force-local";
            unpack_argv[2] = "--no-same-owner";
            unpack_argv[3] = "-xzf";
            unpack_argv[4] = fd_path;
            unpack_argv[5] = "-C";
            unpack_argv[6] = scratch;
            unpack_argv[7] = NULL;
            code = 1;
            if (run_fetch(unpack_argv, -1, NULL, NULL, &code, 60, NULL) != 0 || code != 0)
                failed = 1;
        }
        if (!failed) {
            source = open(scratch, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
            if (source >= 0) {
                unsigned long long published_bytes = 0;
                if (zip_count_extracted(source, &published_bytes) != 0) failed = 1;
            }
        }
        if (!failed) {
            if (source >= 0 && mkdir(folder, 0777) == 0) {
                folder_created = 1;
                folder_identity_valid = lstat_eintr(folder, &folder_identity) == 0;
                if (!folder_identity_valid) failed = 1;
            }
            else if (source < 0 || errno != EEXIST)
                failed = 1;
            if (!failed) {
                dest = open(folder, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
                if (dest < 0) failed = 1;
                else if ((publish_result = zip_publish_entries(source, dest)) != 0) failed = 1;
            }
        }
        if (archive_fd >= 0) close(archive_fd);
        if (source >= 0)
            close(source);
        if (dest >= 0)
            close(dest);
        if (failed && folder_created) {
            struct stat current;
            if (!folder_identity_valid || lstat_eintr(folder, &current) != 0
                || current.st_dev != folder_identity.st_dev
                || current.st_ino != folder_identity.st_ino
                || rmdir(folder) != 0)
                publish_result = -2;
        }
        if (failed && publish_result != -2)
            member_committed = prev_committed;
        if (failed && publish_result == -2) {
            member_committed = 1;
            no_replay_active++;
        }
        if (scratch_created) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            zip_allow_cleanup(scratch);
            (void)remove_tree(scratch);
            clear_active_temp_dir(ACTIVE_DIR_UNZIP);
            restore_term_sigs(&old_tmask);
        }
        free(scratch);
        if (failed) {
            free(folder);
            free(archive);
            return reject_zip("zip and unzip could not unpack the archive\n", finish);
        }
        member_committed = 1;
    }
    free(folder);
    free(archive);
    return 0;
}

static int role_positive_digits(const struct result_line *line) {
    size_t len, i;
    if (!role_all_digits(line))
        return 0;
    len = role_length(line->text, line->length);
    for (i = 0; i < len; i++) {
        if (line->text[i] != '0')
            return 1;
    }
    return 0;
}

static int role_decimal_le(const struct result_line *a, const struct result_line *b) {
    size_t al = role_length(a->text, a->length);
    size_t bl = role_length(b->text, b->length);
    size_t ai = 0, bi = 0;
    while (ai < al && a->text[ai] == '0') ai++;
    while (bi < bl && b->text[bi] == '0') bi++;
    al -= ai;
    bl -= bi;
    if (al != bl)
        return al < bl;
    return al == 0 || memcmp(a->text + ai, b->text + bi, al) <= 0;
}

static int reject_pdf(const char *prefix, const struct result_line *line, int finish) {
    /* Piece 328. Finish 0 returns without a reason. The composer
       holds every other finish. */
    const char *text = NULL;
    size_t length = 0;
    if (line != NULL && line->length > 0 && line->text != NULL) {
        text = line->text;
        length = line->length;
    }
    return hand_reason_text(prefix, text, length, finish);
}

static int reject_pdf_text(int finish) {
    /* Piece 328. The stored text could not be kept. The composer holds it. */
    static const char text[] = "read the text of a PDF could not write the text\n";
    return hand_reason(text, sizeof text - 1, finish);
}

int read_pdf_text(const struct result_line *lines, size_t count, int show, int finish) {
    char *file = NULL;
    char *first = NULL;
    char *last = NULL;
    char *argv[9];
    int argc = 0;
    struct captured out;
    struct captured err;
    int code = 1;
    if (lines == NULL || (count != 1 && count != 3))
        return 0;
    if (has_nul(&lines[0]) || (count == 3 && (has_nul(&lines[1]) || has_nul(&lines[2]))))
        return reject_pdf("read the text of a PDF could not read ", &lines[0], finish);
    file = copy_c_string(lines[0].text, lines[0].length);
    if (file == NULL)
        return reject_pdf("read the text of a PDF could not read ", &lines[0], finish);
    argv[argc++] = "pdftotext";
    if (count == 3) {
        if (!role_positive_digits(&lines[1])
            || !role_positive_digits(&lines[2])
            || !role_decimal_le(&lines[1], &lines[2])) {
            free(file);
            return reject_pdf(
                "read the text of a PDF could not read the pages of ",
                &lines[0], finish
            );
        }
        first = copy_role_string(&lines[1]);
        last = copy_role_string(&lines[2]);
        if (first == NULL || last == NULL) {
            free(file);
            free(first);
            free(last);
            return reject_pdf(
                "read the text of a PDF could not read the pages of ",
                &lines[0], finish
            );
        }
        argv[argc++] = "-f";
        argv[argc++] = first;
        argv[argc++] = "-l";
        argv[argc++] = last;
    }
    argv[argc++] = "--";
    argv[argc++] = strcmp(file, "-") == 0 ? "./-" : file;
    argv[argc++] = "-";
    argv[argc] = NULL;
    if (run_captured(argv, -1, &out, &err, &code) != 0) {
        free(out.data);
        free(err.data);
        free(file);
        free(first);
        free(last);
        return reject_pdf("read the text of a PDF could not read ", &lines[0], finish);
    }
    if (code != 0 || out.failed) {
        int pages = contains_text(err.data, err.length, "page");
        free(out.data);
        free(err.data);
        free(file);
        free(first);
        free(last);
        if (pages)
            return reject_pdf(
                "read the text of a PDF could not read the pages of ",
                &lines[0], finish
            );
        return reject_pdf("read the text of a PDF could not read ", &lines[0], finish);
    }
    free(err.data);
    /* Piece 328. Finish 2 keeps the later command's line.
       The PDF words stay off the screen and are not kept. */
    if (finish == 2) {
        free(out.data);
        free(file);
        free(first);
        free(last);
        return 0;
    }
    if (show == 0) {
        size_t length = out.length;
        const char *data = out.data == NULL ? "" : out.data;
        int add_nl = length > 0 && data[length - 1] != '\n';
        size_t block_length = length + (add_nl ? 1 : 0);
        char *block = NULL;
        int stored;
        if (block_length == 0) {
            stored = store_block("", 0);
        } else {
            block = malloc(block_length);
            if (block == NULL) {
                stored = -1;
            } else {
                if (length > 0)
                    memcpy(block, data, length);
                if (add_nl)
                    block[length] = '\n';
                stored = store_block(block, block_length);
                free(block);
            }
        }
        free(out.data);
        free(file);
        free(first);
        free(last);
        if (stored != 0)
            return reject_pdf_text(finish);
        return 0;
    }
    if (write_with_newline(NULL, out.data == NULL ? "" : out.data, out.length) != 0) {
        free(out.data);
        free(file);
        free(first);
        free(last);
        return reject_pdf_text(finish);
    }
    free(out.data);
    free(file);
    free(first);
    free(last);
    return 0;
}

static int buf_ident(struct byte_buf *buf, const struct result_line *line) {
    size_t index;
    if (has_nul(line) || buf_char(buf, '"') != 0)
        return -1;
    for (index = 0; index < line->length; index++) {
        char byte = line->text[index];
        if (byte == '"' && buf_char(buf, '"') != 0)
            return -1;
        if (buf_char(buf, byte) != 0)
            return -1;
    }
    return buf_char(buf, '"');
}

static int buf_sql_text(struct byte_buf *buf, const struct result_line *line) {
    static const char hex[] = "0123456789ABCDEF";
    size_t index;
    if (has_nul(line) || buf_str(buf, "CAST(X'") != 0)
        return -1;
    for (index = 0; index < line->length; index++) {
        unsigned char byte = (unsigned char)line->text[index];
        if (buf_char(buf, hex[byte >> 4]) != 0
            || buf_char(buf, hex[byte & 15]) != 0)
            return -1;
    }
    return buf_str(buf, "' AS TEXT)");
}

/* Disable SQLite's double-quoted string fallback in every CLI session.
   Suppress .dbconfig's own output so result capture stays unchanged. */
static const char sql_session_setup[] =
    ".output /dev/null\n.dbconfig dqs_dml off\n.dbconfig dqs_ddl off\n"
    ".timeout 5000\n.output stdout\n";

static int sql_write_session(int fd, const char *sql, size_t length) {
    return write_all(fd, sql_session_setup, sizeof sql_session_setup - 1) == 0
        && write_all(fd, sql, length) == 0 ? 0 : -1;
}

static int database_is_missing(const char *path) {
    struct stat info;
    if (stat(path, &info) == 0)
        return 0;
    return errno == ENOENT;
}

static void sql_unlink_pattern(const char *pattern) {
    unlink(pattern);
    __atomic_signal_fence(__ATOMIC_RELEASE);
    active_sql_temp_on = 0;
}

static int sql_query(
    const char *database, const char *sql, size_t sql_length,
    struct captured *out, int *missing_table
) {
    char pattern[] = "/tmp/perform-sql-XXXXXX";
    int fd;
    char *argv[7];
    struct captured err;
    int code = 1;
    int started;
    if (out != NULL)
        captured_init(out);
    if (missing_table != NULL)
        *missing_table = 0;
    {
        sigset_t tmask, old_tmask;
        sigemptyset(&tmask);
        sigaddset(&tmask, SIGTERM);
        sigaddset(&tmask, SIGINT);
        sigaddset(&tmask, SIGHUP);
        sigaddset(&tmask, SIGQUIT);
        (void)sigprocmask(SIG_BLOCK, &tmask, &old_tmask);
        fd = mkostemp(pattern, O_CLOEXEC);
        if (fd >= 0) {
            memcpy(active_sql_temp_path, pattern, sizeof pattern);
            __atomic_signal_fence(__ATOMIC_RELEASE);
            active_sql_temp_on = 1;
        }
        (void)sigprocmask(SIG_SETMASK, &old_tmask, NULL);
    }
    if (fd < 0)
        return -1;
    if (sql_write_session(fd, sql, sql_length) != 0 || lseek(fd, 0, SEEK_SET) < 0) {
        close(fd);
        sql_unlink_pattern(pattern);
        return -1;
    }
    argv[0] = "sqlite3";
    argv[1] = "-batch";
    /* Ignore the user's ~/.sqliterc so output modes cannot alter results. */
    argv[2] = "-init";
    argv[3] = "/dev/null";
    argv[4] = (char *)database;
    argv[5] = NULL;
    started = run_captured(argv, fd, out, &err, &code);
    sql_unlink_pattern(pattern);
    if (missing_table != NULL)
        *missing_table = contains_text(err.data, err.length, "no such table");
    free(err.data);
    if (started != 0)
        return -1;
    if (out != NULL && out->failed)
        return -1;
    return code;
}

/* §K3: confirm transaction before reaping with waitid(WNOWAIT).
   Returns: 1 = confirmed commit (ack + complete capture + exit 0),
            0 = proven failure before commit (retryable),
           -1 = uncertain outcome (no_replay_active++ set!),
           -2 = required helper could not start, wait, or capture (retryable,
                reported with the operation's "could not run sqlite3" reason). */
static int sql_query_confirmed_at(
    int dirfd, const char *database, const char *sql, size_t sql_length,
    struct captured *out, int *missing_table, int require_reap, int db_fd
) {
    static const char ACK[] = "PERFORM_COMMIT_OK";
    char pattern[] = "/tmp/perform-sql-XXXXXX";
    int sql_fd = -1;
    int out_pipe[2] = {-1, -1};
    int err_pipe[2] = {-1, -1};
    char *argv[7];
    pid_t pid = -1;
    struct captured err;
    int rc;
    int out_eof = 0;
    int err_eof = 0;
    int io_failed = 0;
    siginfo_t si;
    int exited_ok = 0;
    int saw_ack = 0;
    char *exe_path = NULL;
    int sqlite_exe_fd = -1;
    int exec_pipe[2] = {-1, -1};
    int exec_error = 0;
    char **child_envp = NULL;

    captured_init(out);
    captured_init(&err);
    if (missing_table != NULL)
        *missing_table = 0;
    {
        sigset_t tmask, old_tmask;
        sigemptyset(&tmask);
        sigaddset(&tmask, SIGTERM);
        sigaddset(&tmask, SIGINT);
        sigaddset(&tmask, SIGHUP);
        sigaddset(&tmask, SIGQUIT);
        (void)sigprocmask(SIG_BLOCK, &tmask, &old_tmask);
        sql_fd = mkostemp(pattern, O_CLOEXEC);
        if (sql_fd >= 0) {
            memcpy(active_sql_temp_path, pattern, sizeof pattern);
            __atomic_signal_fence(__ATOMIC_RELEASE);
            active_sql_temp_on = 1;
        }
        (void)sigprocmask(SIG_SETMASK, &old_tmask, NULL);
    }
    if (sql_fd < 0)
        return -2;
    if (sql_write_session(sql_fd, sql, sql_length) != 0 || lseek(sql_fd, 0, SEEK_SET) < 0) {
        close(sql_fd);
        sql_unlink_pattern(pattern);
        return -2;
    }
    if (pipe2(out_pipe, O_CLOEXEC) != 0) {
        close(sql_fd);
        sql_unlink_pattern(pattern);
        return -2;
    }
    if (pipe2(err_pipe, O_CLOEXEC) != 0) {
        close(out_pipe[0]);
        close(out_pipe[1]);
        close(sql_fd);
        sql_unlink_pattern(pattern);
        return -2;
    }
    argv[0] = "sqlite3";
    argv[1] = "-batch";
    argv[2] = "-bail";
    argv[3] = "-init";
    argv[4] = "/dev/null";
    argv[5] = (char *)database;
    argv[6] = NULL;
    exe_path = resolve_tool_path("sqlite3", &sqlite_exe_fd);
    child_envp = build_abs_path_env();
    if (!exe_path || !child_envp) rc = ENOENT;
    else if (pipe2(exec_pipe, O_CLOEXEC) != 0) rc = errno ? errno : EIO;
    else {
        sigset_t term_mask, old_term_mask;
        sigemptyset(&term_mask);
        sigaddset(&term_mask, SIGTERM);
        sigaddset(&term_mask, SIGINT);
        sigaddset(&term_mask, SIGHUP);
        sigaddset(&term_mask, SIGQUIT);
        (void)sigprocmask(SIG_BLOCK, &term_mask, &old_term_mask);
        pid = fork();
        if (pid == 0) {
            reset_tool_signals();
            (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
            if (setpgid(0, 0) != 0 || dup2(sql_fd, 0) < 0 || dup2(out_pipe[1], 1) < 0
                || dup2(err_pipe[1], 2) < 0 || (dirfd >= 0 && fchdir(dirfd) != 0)
                || (db_fd >= 0 && fcntl(db_fd, F_SETFD, 0) != 0))
                goto sql_exec_failed;
            close(out_pipe[0]); close(out_pipe[1]);
            close(err_pipe[0]); close(err_pipe[1]);
            if (sql_fd > 2) close(sql_fd);
            exec_resolved_tool_fd(sqlite_exe_fd, exe_path, argv, child_envp);
        sql_exec_failed:
            exec_error = errno;
            /* exec-report pipe is best-effort */
            ssize_t reported = write(exec_pipe[1], &exec_error, sizeof exec_error);
            (void)reported;
            _exit(127);
        }
        rc = pid < 0 ? errno : 0;
        if (rc == 0) {
            (void)setpgid(pid, pid);
            active_fetch_pgid = (sig_atomic_t)pid;
        }
        (void)sigprocmask(SIG_SETMASK, &old_term_mask, NULL);
        close(exec_pipe[1]); exec_pipe[1] = -1;
        if (rc == 0) {
            ssize_t n;
            do { n = read(exec_pipe[0], &exec_error, sizeof exec_error); }
            while (n < 0 && errno == EINTR);
            if (n != 0) {
                int status;
                while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
                if (active_fetch_pgid == (sig_atomic_t)pid)
                    active_fetch_pgid = 0;
                rc = exec_error ? exec_error : EIO;
            }
        }
        close(exec_pipe[0]); exec_pipe[0] = -1;
    }
    if (exec_pipe[0] >= 0) close(exec_pipe[0]);
    if (exec_pipe[1] >= 0) close(exec_pipe[1]);
    if (sqlite_exe_fd >= 0) close(sqlite_exe_fd);
    free(exe_path); free_child_envp(child_envp);
    close(out_pipe[1]);
    close(err_pipe[1]);
    close(sql_fd);
    if (rc != 0) {
        close(out_pipe[0]);
        close(err_pipe[0]);
        sql_unlink_pattern(pattern);
        return -2;
    }
    /* Read both pipes completely, retrying EINTR without losing progress. */
    while (!out_eof || !err_eof) {
        struct pollfd fds[2];
        nfds_t nfds = 0;
        int out_idx = -1, err_idx = -1;
        int pr;
        if (!out_eof) {
            out_idx = (int)nfds;
            fds[nfds].fd = out_pipe[0];
            fds[nfds].events = POLLIN | POLLHUP | POLLERR;
            fds[nfds].revents = 0;
            nfds++;
        }
        if (!err_eof) {
            err_idx = (int)nfds;
            fds[nfds].fd = err_pipe[0];
            fds[nfds].events = POLLIN | POLLHUP | POLLERR;
            fds[nfds].revents = 0;
            nfds++;
        }
        pr = poll(fds, nfds, -1);
        if (pr < 0) {
            if (errno == EINTR)
                continue;
            io_failed = 1;
            break;
        }
        if (out_idx >= 0 && (fds[out_idx].revents & (POLLIN | POLLHUP | POLLERR))) {
            char buf[4096];
            ssize_t got = read(out_pipe[0], buf, sizeof buf);
            if (got < 0) {
                if (errno != EINTR) {
                    io_failed = 1;
                    out_eof = 1;
                }
            } else if (got == 0) {
                out_eof = 1;
            } else {
                if (capture_add(out, buf, (size_t)got) != 0)
                    io_failed = 1;
            }
        }
        if (err_idx >= 0 && (fds[err_idx].revents & (POLLIN | POLLHUP | POLLERR))) {
            char buf[4096];
            ssize_t got = read(err_pipe[0], buf, sizeof buf);
            if (got < 0) {
                if (errno != EINTR) {
                    io_failed = 1;
                    err_eof = 1;
                }
            } else if (got == 0) {
                err_eof = 1;
            } else {
                if (capture_add(&err, buf, (size_t)got) != 0)
                    io_failed = 1;
            }
        }
    }
    close(out_pipe[0]);
    close(err_pipe[0]);
    sql_unlink_pattern(pattern);
    if (missing_table != NULL)
        *missing_table = contains_text(err.data, err.length, "no such table");
    free(err.data);

    /* Observe exit status WITHOUT reaping first (waitid + WNOWAIT). */
    memset(&si, 0, sizeof si);
    for (;;) {
        int wr = waitid(P_PID, (id_t)pid, &si, WEXITED | WNOWAIT);
        if (wr == 0)
            break;
        if (errno == EINTR)
            continue;
        if (require_reap)
            return -2; /* unpublished sibling: helper wait failure, pre-commit */
        /* Lost exit status: outcome is uncertain! */
        no_replay_active++;
        return -1;
    }
    exited_ok = (si.si_code == CLD_EXITED && si.si_status == 0);

    /* Look for the ACK regardless of exit status: the ACK is printed only
       after COMMIT, so an ACK with a non-zero exit still proves the commit. */
    if (!io_failed && !out->failed && out->data != NULL) {
        /* Strip one trailing LF and verify final line is explicit ACK. */
        size_t len = out->length;
        size_t alen = sizeof ACK - 1;
        if (len > 0 && out->data[len - 1] == '\n')
            len--;
        if (len == alen && memcmp(out->data, ACK, alen) == 0) {
            saw_ack = 1;
            out->length = 0;
            out->data[0] = '\0';
        } else if (len > alen && out->data[len - alen - 1] == '\n'
                   && memcmp(out->data + len - alen, ACK, alen) == 0) {
            saw_ack = 1;
            out->length = len - alen;
            out->data[out->length - 1] = '\n';
            out->data[out->length] = '\0';
        }
    }

    /* Final reap. For existing-db confirmed commits, a failed reap is ignored! */
    {
        int status = 0;
        int reap_ok = 0;
        for (;;) {
            pid_t w = waitpid(pid, &status, 0);
            if (w >= 0) {
                if (active_fetch_pgid == (sig_atomic_t)pid)
                    active_fetch_pgid = 0;
                reap_ok = 1;
                break;
            }
            if (errno == EINTR)
                continue;
            break;
        }
        if (saw_ack) {
            if (require_reap) {
                /* Sibling: commit only at publication; helper failure is pre-commit. */
                if (!exited_ok)
                    return -2;
                if (!reap_ok)
                    return -2;
                return 1;
            }
            /* Existing database: §K3 confirms only with ACK AND exit status 0.
               An ACK with a non-zero exit is uncertain: reject, never replay. */
            if (!exited_ok) {
                no_replay_active++;
                return -1;
            }
            member_committed = 1;
            return 1;
        }
    }
    if (require_reap) {
        /* Unpublished sibling: known failure before commit. A helper capture,
           pipe, or signal failure reports the helper reason (§K3, §42). */
        if (io_failed || out->failed || si.si_code != CLD_EXITED)
            return -2;
        return 0; /* clean SQL failure before commit */
    }
    if (io_failed || out->failed || si.si_code != CLD_EXITED) {
        no_replay_active++;
        return -1;
    }
    if (exited_ok) {
        /* Exit 0 means every statement, including COMMIT, ran, but the ACK
           was lost or altered: uncertain, never replay (§G4). */
        no_replay_active++;
        return -1;
    }
    /* Child exited non-zero cleanly under -bail without ACK -> failed before commit. */
    return 0;
}

static int sql_query_confirmed(const char *database, const char *sql, size_t sql_length,
    struct captured *out, int *missing_table, int require_reap) {
    return sql_query_confirmed_at(-1, database, sql, sql_length, out, missing_table, require_reap, -1);
}

/* Pin the inode that J1 validated across helper startup and sqlite3 open. */
static int sql_query_confirmed_target(const struct j1_target *t, const char *sql,
    size_t sql_length, struct captured *out, int *missing_table) {
    int fd = open(t->resolved, O_RDWR | O_NOFOLLOW | O_CLOEXEC);
    struct stat st;
    char path[64];
    int rc;
    if (fd < 0 || fstat(fd, &st) != 0 || !S_ISREG(st.st_mode)
        || st.st_dev != t->dev || st.st_ino != t->ino) {
        if (fd >= 0) close(fd);
        captured_init(out);
        return -2;
    }
    snprintf(path, sizeof path, "/proc/%ld/fd/%d", (long)getpid(), fd);
    /* SQLite resolves the descriptor to a filename for WAL and journal side
       files. Refuse a renamed target before the first persistent SQL write. */
    struct byte_buf guarded;
    static const char begin[] = "BEGIN IMMEDIATE;\n";
    static const char hex[] = "0123456789ABCDEF";
    size_t i;
    buf_init(&guarded);
    if (sql_length < sizeof begin - 1 || memcmp(sql, begin, sizeof begin - 1) != 0
        || buf_str(&guarded, begin) != 0
        || buf_str(&guarded, "CREATE TEMP TABLE perform_path_guard(n INTEGER CHECK(n=1));\n"
                             "INSERT OR ROLLBACK INTO perform_path_guard SELECT "
                             "CASE WHEN file = CAST(X'") != 0) {
        buf_free(&guarded); close(fd); captured_init(out); return -2;
    }
    for (i = 0; t->resolved[i] != '\0'; i++) {
        unsigned char c = (unsigned char)t->resolved[i];
        if (buf_char(&guarded, hex[c >> 4]) != 0
            || buf_char(&guarded, hex[c & 15]) != 0) {
            buf_free(&guarded); close(fd); captured_init(out); return -2;
        }
    }
    if (buf_str(&guarded, "' AS TEXT) THEN 1 ELSE 0 END "
                          "FROM pragma_database_list WHERE name='main';\n") != 0
        || buf_add(&guarded, sql + sizeof begin - 1,
                     sql_length - (sizeof begin - 1)) != 0) {
        buf_free(&guarded); close(fd); captured_init(out); return -2;
    }
    rc = sql_query_confirmed_at(-1, path, guarded.data, guarded.length,
                                out, missing_table, 0, fd);
    buf_free(&guarded);
    close(fd);
    return rc;
}

static int strip_newline(struct captured *out) {
    if (out->data == NULL)
        return 0;
    if (out->length > 0 && out->data[out->length - 1] == '\n') {
        out->length--;
        out->data[out->length] = '\0';
    }
    return 0;
}

static void kept_row_release(void);

/* Quiet save and change keep the id line. A miss keeps no lines. */
static void keep_row_bytes(
    const char *bytes, size_t length, int add_newline, const char *write_message
) {
    size_t total = length + (add_newline ? 1 : 0);
    char *next = malloc(total + 1);
    if (next == NULL)
        reject_fixed(write_message);
    if (length > 0 && bytes != NULL)
        memcpy(next, bytes, length);
    if (add_newline)
        next[length] = '\n';
    next[total] = '\0';
    kept_row_release();
    kept_row = next;
    kept_row_gen++;
    kept_row_length = total;
}

/* After a confirmed commit, id publication failure falls back to empty without rejecting (§G4). */
static char empty_row_fallback[1];

static void kept_row_release(void) {
    if (kept_row != empty_row_fallback)
        free(kept_row);
}

static void keep_row_bytes_soft(const char *bytes, size_t length, int add_newline) {
    size_t total = length + (add_newline ? 1 : 0);
    char *next = malloc(total + 1);
    if (next == NULL) {
        /* Use a distinct non-NULL empty buffer so adopt() sees the change
           and publishes the §G4 zero-byte result. */
        kept_row_release();
        kept_row = empty_row_fallback;
        kept_row_gen++;
        kept_row_length = 0;
        return;
    }
    if (length > 0 && bytes != NULL)
        memcpy(next, bytes, length);
    if (add_newline)
        next[length] = '\n';
    next[total] = '\0';
    kept_row_release();
    kept_row = next;
    kept_row_gen++;
    kept_row_length = total;
}

void save_a_row(const struct result_line *lines, size_t count, int show) {
    struct byte_buf sql;
    char *database;
    size_t index;
    struct captured out;
    struct j1_target t;
    int missing = 0;
    int confirmed;
    char *sibling = NULL;
    int sib_fd = -1, sib_origin = -1;
    struct stat sib_identity = {0};
    int sib_identity_valid = 0;
    int dirfd = -1;

    if (lines == NULL || count < 4 || (count % 2) != 0)
        return;
    database = copy_c_string(lines[0].text, lines[0].length);
    if (database == NULL || has_nul(&lines[0]) || has_nul(&lines[1])) {
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    if (j1_resolve(database, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0) {
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    buf_init(&sql);
    if (buf_str(&sql, "BEGIN IMMEDIATE;\nCREATE TABLE IF NOT EXISTS ") != 0
        || buf_ident(&sql, &lines[1]) != 0
        || buf_str(&sql, " (\"id\" INTEGER PRIMARY KEY") != 0) {
        buf_free(&sql);
        j1_target_free(&t);
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    for (index = 2; index < count; index += 2) {
        size_t len = lines[index].length;
        const char *name = lines[index].text;
        if (len && name[len - 1] == '\n')
            len--;
        if ((len == 2 && strncasecmp(name, "id", 2) == 0)
            || buf_str(&sql, ", ") != 0 || buf_ident(&sql, &lines[index]) != 0
            || buf_str(&sql, " TEXT") != 0) {
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
    }
    if (buf_str(&sql, ");\nINSERT INTO ") != 0 || buf_ident(&sql, &lines[1]) != 0
        || buf_str(&sql, " (") != 0) {
        buf_free(&sql);
        j1_target_free(&t);
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    for (index = 2; index < count; index += 2) {
        if (index > 2 && buf_str(&sql, ", ") != 0) {
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
        if (buf_ident(&sql, &lines[index]) != 0) {
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
    }
    if (buf_str(&sql, ") VALUES (") != 0) {
        buf_free(&sql);
        j1_target_free(&t);
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    for (index = 3; index < count; index += 2) {
        if (index > 3 && buf_str(&sql, ", ") != 0) {
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
        if (buf_sql_text(&sql, &lines[index]) != 0) {
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
    }
    if (buf_str(&sql, ");\nSELECT last_insert_rowid();\nCOMMIT;\nSELECT 'PERFORM_COMMIT_OK';\n") != 0) {
        buf_free(&sql);
        j1_target_free(&t);
        free(database);
        reject_fixed("save a row could not save the row\n");
    }
    {
        struct j1_target locked;
        int now_missing = 0;
        if (j1_lock_parent_dir(&t, &dirfd) != 0
            || j1_verify_locked_parent(dirfd, database, J1_CREATE | J1_FOR_WRITE,
                                       &now_missing, &t, &locked) != 0) {
            j1_unlock_parent_dir(dirfd);
            buf_free(&sql);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
        j1_target_free(&t);
        t = locked;
    }
    if (!t.exists) {
        /* §J1/E3: new database -> prepare complete private sibling, reap, publish with RENAME_NOREPLACE. */
        {
            sigset_t old_tmask;
            int mk_rc;
            block_term_sigs(&old_tmask);
            mk_rc = j1_make_temp_at(&t, ".perform-db-", &sibling, &sib_fd, &sib_origin);
            if (mk_rc == 0)
                register_active_temp_file(ACTIVE_TEMP_DB, sib_origin, sibling);
            restore_term_sigs(&old_tmask);
            if (mk_rc != 0) {
                buf_free(&sql);
                j1_unlock_parent_dir(dirfd);
                j1_target_free(&t);
                free(database);
                reject_fixed("save a row could not save the row\n");
            }
        }
        /* Keep the sibling private (0600) until just before publication (§J1). */
        sib_identity_valid = fstat(sib_fd, &sib_identity) == 0;
        int sib_close_result = close(sib_fd);
        if (!sib_identity_valid || sib_close_result != 0) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            if (sib_identity_valid) j1_unlink_temp_at_id(sib_origin, sibling, &sib_identity);
            else j1_unlink_temp_at(sib_origin, sibling);
            clear_active_temp_file(ACTIVE_TEMP_DB);
            restore_term_sigs(&old_tmask);
            free(sibling);
            if (sib_origin >= 0) { close(sib_origin); sib_origin = -1; }
            buf_free(&sql);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
    }
    confirmed = t.exists
        ? sql_query_confirmed_target(&t, sql.data, sql.length, &out, NULL)
        : sql_query_confirmed_at(sib_origin, strrchr(sibling, '/') + 1,
                                 sql.data, sql.length, &out, NULL, 1, -1);
    buf_free(&sql);
    if (confirmed != 1) {
        free(out.data);
        if (sibling != NULL) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            j1_unlink_temp_at_id(sib_origin, sibling, &sib_identity);
            clear_active_temp_file(ACTIVE_TEMP_DB);
            restore_term_sigs(&old_tmask);
            free(sibling);
            if (sib_origin >= 0) { close(sib_origin); sib_origin = -1; }
        }
        j1_unlock_parent_dir(dirfd);
        j1_target_free(&t);
        free(database);
        if (confirmed == -2 || confirmed == -1)
            reject_fixed("save a row could not run sqlite3\n");
        reject_fixed("save a row could not save the row\n");
    }
    if (sibling != NULL) {
        strip_newline(&out);
        if (!all_digits(out.data, out.length)) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            j1_unlink_temp_at_id(sib_origin, sibling, &sib_identity);
            clear_active_temp_file(ACTIVE_TEMP_DB);
            restore_term_sigs(&old_tmask);
            free(sibling);
            if (sib_origin >= 0) { close(sib_origin); sib_origin = -1; }
            free(out.data);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not write the id\n");
        }
        struct stat cur;
        int close_rc = 0;
        int dfd = openat(sib_origin, strrchr(sibling, '/') + 1,
                         O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
        int prep_ok = !(dfd < 0 || fstat(dfd, &cur) != 0 || !S_ISREG(cur.st_mode)
            || cur.st_dev != sib_identity.st_dev || cur.st_ino != sib_identity.st_ino
            || fchmod(dfd, t.mode) != 0 || fsync(dfd) != 0
            || (close_rc = close(dfd), (dfd = -1), close_rc != 0));
        int pub_rc = -1;
        if (prep_ok) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            pub_rc = j1_publish_temp_at_id(database, &t, sib_origin, sibling, J1_CREATE | J1_FOR_WRITE, &sib_identity);
            if (pub_rc != 0)
                j1_unlink_temp_at_id(sib_origin, sibling, &sib_identity);
            clear_active_temp_file(ACTIVE_TEMP_DB);
            restore_term_sigs(&old_tmask);
        }
        if (!prep_ok || pub_rc != 0) {
            if (dfd >= 0)
                close(dfd);
            if (!prep_ok) {
                sigset_t old_tmask;
                block_term_sigs(&old_tmask);
                j1_unlink_temp_at_id(sib_origin, sibling, &sib_identity);
                clear_active_temp_file(ACTIVE_TEMP_DB);
                restore_term_sigs(&old_tmask);
            }
            free(sibling);
            if (sib_origin >= 0) { close(sib_origin); sib_origin = -1; }
            free(out.data);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(database);
            reject_fixed("save a row could not save the row\n");
        }
        free(sibling);
        if (sib_origin >= 0) { close(sib_origin); sib_origin = -1; }
    }
    j1_unlock_parent_dir(dirfd);
    j1_target_free(&t);
    free(database);
    strip_newline(&out);
    if (!all_digits(out.data, out.length)) {
        /* Confirmed commit takes precedence: fallback to empty id without LF. */
        free(out.data);
        if (show == 0) {
            keep_row_bytes_soft("", 0, 0);
            return;
        }
        return;
    }
    if (show == 0) {
        keep_row_bytes_soft(out.data, out.length, 1);
        free(out.data);
        return;
    }
    (void)write_all(1, out.data, out.length);
    (void)write_all(1, "\n", 1);
    free(out.data);
}

static int row_count_query(
    const char *database, const struct result_line *table,
    const struct result_line *column, const struct result_line *value,
    unsigned long long *out_count, const char *fail_message
) {
    struct byte_buf sql;
    struct captured out;
    int missing = 0;
    int status;
    char *end = NULL;
    buf_init(&sql);
    if (buf_str(&sql, "SELECT COUNT(*) FROM ") != 0 || buf_ident(&sql, table) != 0
        || buf_str(&sql, " WHERE ") != 0 || buf_ident(&sql, column) != 0
        || buf_str(&sql, " = ") != 0 || buf_sql_text(&sql, value) != 0
        || buf_str(&sql, ";\n") != 0)
        reject_fixed(fail_message);
    status = sql_query(database, sql.data, sql.length, &out, &missing);
    buf_free(&sql);
    if (status < 0)
        reject_fixed(fail_message);
    if (status != 0) {
        free(out.data);
        if (missing)
            return 0;
        reject_fixed(fail_message);
    }
    strip_newline(&out);
    if (!all_digits(out.data, out.length)) {
        free(out.data);
        reject_fixed(fail_message);
    }
    errno = 0;
    *out_count = strtoull(out.data, &end, 10);
    if (errno != 0 || end == NULL || *end != '\0') {
        free(out.data);
        reject_fixed(fail_message);
    }
    free(out.data);
    return 1;
}

static int selected_id(
    const char *database, const struct result_line *table,
    const struct result_line *column, const struct result_line *value,
    char **out_id, const char *fail_message
) {
    struct byte_buf sql;
    struct captured out;
    int status;
    buf_init(&sql);
    if (buf_str(&sql, "SELECT \"id\" FROM ") != 0 || buf_ident(&sql, table) != 0
        || buf_str(&sql, " WHERE ") != 0 || buf_ident(&sql, column) != 0
        || buf_str(&sql, " = ") != 0 || buf_sql_text(&sql, value) != 0
        || buf_str(&sql, ";\n") != 0)
        reject_fixed(fail_message);
    status = sql_query(database, sql.data, sql.length, &out, NULL);
    buf_free(&sql);
    if (status != 0) {
        free(out.data);
        reject_fixed(fail_message);
    }
    strip_newline(&out);
    if (!all_digits(out.data, out.length)) {
        free(out.data);
        reject_fixed(fail_message);
    }
    *out_id = out.data;
    return 0;
}

void find_a_row(const struct result_line *lines, size_t count, int show) {
    char *database;
    struct j1_target t;
    int missing = 0;
    unsigned long long matches = 0;
    struct byte_buf sql;
    struct byte_buf quiet;
    struct captured columns;
    struct captured row;
    int status;
    int missing_table = 0;
    size_t cursor;
    if (lines == NULL || count != 4)
        return;
    if (has_nul(&lines[0]))
        reject_fixed("find a row could not run sqlite3\n");
    database = copy_c_string(lines[0].text, lines[0].length);
    if (database == NULL)
        reject_fixed("find a row could not run sqlite3\n");
    memset(&t, 0, sizeof t);
    if (j1_resolve(database, 0, &missing, &t) != 0) {
        free(database);
        if (missing) {
            if (show == 0) {
                char *next = malloc(1);
                if (next == NULL)
                    reject_fixed("find a row could not write the row\n");
                next[0] = '\0';
                kept_row_release();
                kept_row = next;
                kept_row_gen++;
                kept_row_length = 0;
            }
            return;
        }
        reject_fixed("find a row could not run sqlite3\n");
    }
    free(database);
    buf_init(&sql);
    if (buf_str(&sql, "SELECT hex(name) FROM pragma_table_info(") != 0
        || buf_sql_text(&sql, &lines[1]) != 0 || buf_str(&sql, ");\n") != 0) {
        j1_target_free(&t);
        reject_fixed("find a row could not run sqlite3\n");
    }
    status = sql_query(t.resolved, sql.data, sql.length, &columns, &missing_table);
    buf_free(&sql);
    if (status != 0 || missing_table) {
        free(columns.data);
        j1_target_free(&t);
        reject_fixed("find a row could not run sqlite3\n");
    }
    buf_init(&sql);
    if (buf_str(&sql, ".mode list\n.separator |\nSELECT COUNT(*) OVER(), ") != 0) {
        free(columns.data);
        j1_target_free(&t);
        reject_fixed("find a row could not run sqlite3\n");
    }
    cursor = 0;
    {
        /* §43: values one per line with id first, then the remaining
           columns in table order. */
        struct result_line *names = NULL;
        size_t nnames = 0;
        size_t id_index = (size_t)-1;
        int field = 0;
        int pass;
        size_t k;
        while (cursor < columns.length) {
            size_t end = cursor;
            struct result_line *grown;
            char *decoded;
            size_t line_len, byte_index;
            while (end < columns.length && columns.data[end] != '\n')
                end++;
            line_len = end - cursor;
            if (line_len % 2 != 0) goto column_names_failed;
            grown = realloc(names, (nnames + 1) * sizeof *names);
            if (grown == NULL) goto column_names_failed;
            names = grown;
            /* Decode hex in-place (output <= input length; zero extra allocations). */
            decoded = columns.data + cursor;
            for (byte_index = 0; byte_index < line_len / 2; byte_index++) {
                int high, low;
                char left = decoded[byte_index * 2];
                char right = decoded[byte_index * 2 + 1];
                high = left >= '0' && left <= '9' ? left - '0'
                    : left >= 'A' && left <= 'F' ? left - 'A' + 10 : -1;
                low = right >= '0' && right <= '9' ? right - '0'
                    : right >= 'A' && right <= 'F' ? right - 'A' + 10 : -1;
                if (high < 0 || low < 0) goto column_names_failed;
                decoded[byte_index] = (char)((high << 4) | low);
            }
            decoded[byte_index] = '\0';
            names[nnames].text = decoded;
            names[nnames].length = byte_index;
            if (id_index == (size_t)-1 && byte_index == 2
                && (decoded[0] == 'i' || decoded[0] == 'I')
                && (decoded[1] == 'd' || decoded[1] == 'D'))
                id_index = nnames;
            nnames++;
            if (end >= columns.length)
                break;
            cursor = end + 1;
        }
        /* pass 0: the id column; pass 1: every other column in table order */
        for (pass = 0; pass < 2; pass++) {
            for (k = 0; k < nnames; k++) {
                if (pass == 0 ? k != id_index : k == id_index)
                    continue;
                if (field > 0 && buf_str(&sql, ", ") != 0) goto column_names_failed;
                if (buf_str(&sql, "hex(") != 0 || buf_ident(&sql, &names[k]) != 0
                    || buf_char(&sql, ')') != 0) goto column_names_failed;
                field++;
            }
        }
        if (field == 0) {
            free(names); buf_free(&sql); free(columns.data); j1_target_free(&t);
            if (show == 0)
                keep_row_bytes(NULL, 0, 0, "find a row could not write the row\n");
            return;
        }
        free(names);
        goto column_names_done;
    column_names_failed:
        free(names);
        buf_free(&sql);
        free(columns.data);
        j1_target_free(&t);
        reject_fixed("find a row could not run sqlite3\n");
    column_names_done:;
    }
    if (buf_str(&sql, " FROM ") != 0 || buf_ident(&sql, &lines[1]) != 0
        || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0 || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\n") != 0) {
        free(columns.data);
        j1_target_free(&t);
        reject_fixed("find a row could not run sqlite3\n");
    }
    status = sql_query(t.resolved, sql.data, sql.length, &row, NULL);
    buf_free(&sql);
    free(columns.data);
    j1_target_free(&t);
    if (status != 0) {
        free(row.data);
        reject_fixed("find a row could not run sqlite3\n");
    }
    strip_newline(&row);
    /* A miss emits no row. The window count and fields come from one query. */
    if (row.length == 0) {
        free(row.data);
        if (show == 0)
            keep_row_bytes(NULL, 0, 0, "find a row could not write the row\n");
        return;
    }
    {
        char *separator = strchr(row.data, '|');
        char *number_end = NULL;
        if (separator == NULL || !all_digits(row.data, (size_t)(separator - row.data))) {
            free(row.data);
            reject_fixed("find a row could not run sqlite3\n");
        }
        errno = 0;
        matches = strtoull(row.data, &number_end, 10);
        if (errno != 0 || number_end != separator) {
            free(row.data);
            reject_fixed("find a row could not run sqlite3\n");
        }
        if (matches != 1) {
            free(row.data);
            reject_fixed("find a row found more than one row\n");
        }
        cursor = (size_t)(separator - row.data) + 1;
    }
    buf_init(&quiet);
    while (cursor <= row.length) {
        size_t end = cursor;
        size_t hex_index;
        while (end < row.length && row.data[end] != '|')
            end++;
        if (((end - cursor) % 2) != 0) {
            free(row.data);
            buf_free(&quiet);
            reject_fixed("find a row could not run sqlite3\n");
        }
        for (hex_index = cursor; hex_index < end; hex_index += 2) {
            int high = -1;
            int low = -1;
            char byte;
            char left = row.data[hex_index];
            char right = row.data[hex_index + 1];
            if (left >= '0' && left <= '9') high = left - '0';
            else if (left >= 'A' && left <= 'F') high = left - 'A' + 10;
            else if (left >= 'a' && left <= 'f') high = left - 'a' + 10;
            if (right >= '0' && right <= '9') low = right - '0';
            else if (right >= 'A' && right <= 'F') low = right - 'A' + 10;
            else if (right >= 'a' && right <= 'f') low = right - 'a' + 10;
            if (high < 0 || low < 0) {
                free(row.data);
                buf_free(&quiet);
                reject_fixed("find a row could not run sqlite3\n");
            }
            byte = (char)((high << 4) | low);
            if (show == 0) {
                if (buf_char(&quiet, byte) != 0) {
                    free(row.data);
                    buf_free(&quiet);
                    reject_fixed("find a row could not write the row\n");
                }
            } else if (write_all(1, &byte, 1) != 0) {
                free(row.data);
                reject_fixed("find a row could not write the row\n");
            }
        }
        if (show == 0) {
            if (buf_char(&quiet, '\n') != 0) {
                free(row.data);
                buf_free(&quiet);
                reject_fixed("find a row could not write the row\n");
            }
        } else if (write_all(1, "\n", 1) != 0) {
            free(row.data);
            reject_fixed("find a row could not write the row\n");
        }
        if (end >= row.length)
            break;
        cursor = end + 1;
    }
    free(row.data);
    if (show == 0) {
        char *next = malloc(quiet.length + 1);
        if (next == NULL) {
            buf_free(&quiet);
            reject_fixed("find a row could not write the row\n");
        }
        if (quiet.length > 0 && quiet.data != NULL)
            memcpy(next, quiet.data, quiet.length);
        next[quiet.length] = '\0';
        kept_row_release();
        kept_row = next;
        kept_row_gen++;
        kept_row_length = quiet.length;
        buf_free(&quiet);
    }
}

void change_a_row(const struct result_line *lines, size_t count, int show) {
    char *database;
    struct j1_target t;
    int missing = 0;
    unsigned long long matches = 0;
    struct byte_buf sql;
    struct captured out;
    size_t index;
    int confirmed;
    int missing_table = 0;
    char *end;
    char *id;
    size_t id_length;
    if (lines == NULL || count < 6 || (count % 2) != 0)
        return;
    if (has_nul(&lines[0]))
        reject_fixed("change a row could not run sqlite3\n");
    database = copy_c_string(lines[0].text, lines[0].length);
    if (database == NULL)
        reject_fixed("change a row could not run sqlite3\n");
    if (j1_resolve(database, J1_FOR_WRITE, &missing, &t) != 0) {
        free(database);
        if (missing) {
            if (show == 0)
                keep_row_bytes(NULL, 0, 0, "change a row could not write the id\n");
            return;
        }
        reject_fixed("change a row could not run sqlite3\n");
    }
    free(database);
    buf_init(&sql);
    if (buf_str(&sql, "BEGIN IMMEDIATE;\nSELECT COUNT(*) FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nCREATE TEMP TABLE perform_row_guard (n INTEGER CHECK(n = 1));\n"
                         "INSERT OR ROLLBACK INTO perform_row_guard SELECT COUNT(*) FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nUPDATE ") != 0 || buf_ident(&sql, &lines[1]) != 0
        || buf_str(&sql, " SET ") != 0) {
        buf_free(&sql);
        j1_target_free(&t);
        reject_fixed("change a row could not run sqlite3\n");
    }
    for (index = 4; index < count; index += 2) {
        if (index > 4 && buf_str(&sql, ", ") != 0) {
            buf_free(&sql); j1_target_free(&t);
            reject_fixed("change a row could not run sqlite3\n");
        }
        if (buf_ident(&sql, &lines[index]) != 0 || buf_str(&sql, " = ") != 0
            || buf_sql_text(&sql, &lines[index + 1]) != 0) {
            buf_free(&sql); j1_target_free(&t);
            reject_fixed("change a row could not run sqlite3\n");
        }
    }
    if (buf_str(&sql, " WHERE \"id\" = (SELECT \"id\" FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ") AND ") != 0 || buf_ident(&sql, &lines[2]) != 0
        || buf_str(&sql, " = ") != 0 || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, " RETURNING hex(\"id\");\nINSERT OR ROLLBACK INTO perform_row_guard VALUES (changes());\n"
                         "COMMIT;\nSELECT 'PERFORM_COMMIT_OK';\n") != 0) {
        buf_free(&sql); j1_target_free(&t);
        reject_fixed("change a row could not run sqlite3\n");
    }
    confirmed = sql_query_confirmed_target(&t, sql.data, sql.length, &out, &missing_table);
    buf_free(&sql);
    j1_target_free(&t);
    end = out.data != NULL ? strchr(out.data, '\n') : NULL;
    if (end != NULL) {
        *end = '\0';
        if (all_digits(out.data, (size_t)(end - out.data))) {
            char *number_end;
            errno = 0;
            matches = strtoull(out.data, &number_end, 10);
            if (errno != 0 || number_end != end)
                end = NULL;
        } else end = NULL;
    }
    if (confirmed == 0 && end != NULL && matches == 0) {
        free(out.data);
        if (show == 0)
            keep_row_bytes(NULL, 0, 0, "change a row could not write the id\n");
        return;
    }
    if (confirmed == 0 && end != NULL && matches > 1) {
        free(out.data);
        reject_fixed("change a row found more than one row\n");
    }
    if (confirmed == 0 && missing_table) {
        free(out.data);
        if (show == 0)
            keep_row_bytes(NULL, 0, 0, "change a row could not write the id\n");
        return;
    }
    if (confirmed != 1) {
        free(out.data);
        reject_fixed("change a row could not run sqlite3\n");
    }
    id = end != NULL && matches == 1 ? end + 1 : NULL;
    if (id == NULL) {
        free(out.data);
        reject_fixed("change a row could not run sqlite3\n");
    }
    {
        char *line_end = strchr(id, '\n');
        size_t i, hex_length = line_end != NULL ? (size_t)(line_end - id) : 0;
        if (line_end == NULL || (hex_length & 1) != 0) {
            free(out.data);
            reject_fixed("change a row could not run sqlite3\n");
        }
        for (i = 0; i < hex_length / 2; i++) {
            int high, low;
            char a = id[2 * i], b = id[2 * i + 1];
            high = a >= '0' && a <= '9' ? a - '0' : a >= 'A' && a <= 'F' ? a - 'A' + 10 : -1;
            low = b >= '0' && b <= '9' ? b - '0' : b >= 'A' && b <= 'F' ? b - 'A' + 10 : -1;
            if (high < 0 || low < 0) {
                free(out.data);
                reject_fixed("change a row could not run sqlite3\n");
            }
            id[i] = (char)((high << 4) | low);
        }
        id_length = hex_length / 2;
        id[id_length] = '\0';
    }
    if (show == 0) {
        keep_row_bytes_soft(id, id_length, 1);
        free(out.data);
        return;
    }
    (void)write_all(1, id, id_length);
    (void)write_all(1, "\n", 1);
    free(out.data);
}

static int sqlite_hex_line(const char *line) {
    size_t n = 0;
    while (line[n] != '\n' && line[n] != '\0') {
        char c = line[n++];
        if (!((c >= '0' && c <= '9') || (c >= 'A' && c <= 'F')))
            return 0;
    }
    return line[n] == '\n' && (n & 1) == 0;
}

void delete_a_row(const struct result_line *lines, size_t count) {
    char *database;
    struct j1_target t;
    int missing = 0;
    unsigned long long matches = 0;
    struct byte_buf sql;
    struct captured out;
    int confirmed;
    int missing_table = 0;
    char *end;
    if (lines == NULL || count != 4)
        return;
    if (has_nul(&lines[0]))
        reject_fixed("delete a row could not run sqlite3\n");
    database = copy_c_string(lines[0].text, lines[0].length);
    if (database == NULL)
        reject_fixed("delete a row could not run sqlite3\n");
    if (j1_resolve(database, J1_FOR_WRITE, &missing, &t) != 0) {
        free(database);
        if (missing)
            return;
        reject_fixed("delete a row could not run sqlite3\n");
    }
    free(database);
    buf_init(&sql);
    if (buf_str(&sql, "BEGIN IMMEDIATE;\nSELECT COUNT(*) FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nCREATE TEMP TABLE perform_row_guard (n INTEGER CHECK(n = 1));\n"
                         "INSERT OR ROLLBACK INTO perform_row_guard SELECT COUNT(*) FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nSELECT hex(\"id\") FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nDELETE FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0
        || buf_str(&sql, " WHERE \"id\" = (SELECT \"id\" FROM ") != 0
        || buf_ident(&sql, &lines[1]) != 0 || buf_str(&sql, " WHERE ") != 0
        || buf_ident(&sql, &lines[2]) != 0 || buf_str(&sql, " = ") != 0
        || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ") AND ") != 0 || buf_ident(&sql, &lines[2]) != 0
        || buf_str(&sql, " = ") != 0 || buf_sql_text(&sql, &lines[3]) != 0
        || buf_str(&sql, ";\nINSERT OR ROLLBACK INTO perform_row_guard VALUES (changes());\n"
                         "COMMIT;\nSELECT 'PERFORM_COMMIT_OK';\n") != 0) {
        buf_free(&sql); j1_target_free(&t);
        reject_fixed("delete a row could not run sqlite3\n");
    }
    confirmed = sql_query_confirmed_target(&t, sql.data, sql.length, &out, &missing_table);
    buf_free(&sql);
    j1_target_free(&t);
    end = out.data != NULL ? strchr(out.data, '\n') : NULL;
    if (end != NULL) {
        *end = '\0';
        if (all_digits(out.data, (size_t)(end - out.data))) {
            char *number_end;
            errno = 0;
            matches = strtoull(out.data, &number_end, 10);
            if (errno != 0 || number_end != end)
                end = NULL;
        } else end = NULL;
    }
    if (confirmed == 0 && end != NULL && matches == 0) {
        free(out.data);
        return;
    }
    if (confirmed == 0 && end != NULL && matches > 1) {
        free(out.data);
        reject_fixed("delete a row found more than one row\n");
    }
    if (confirmed == 0 && missing_table) {
        free(out.data);
        return;
    }
    if (confirmed != 1 || end == NULL || matches != 1
        || !sqlite_hex_line(end + 1)) {
        free(out.data);
        reject_fixed("delete a row could not run sqlite3\n");
    }
    free(out.data);
}

static int reject_picture(const char *prefix, const struct result_line *line, int finish) {
    /* Piece 334. Finish 0 returns without a reason. The composer
       holds every other finish. */
    const char *text = NULL;
    size_t length = 0;
    if (line != NULL && line->length > 0 && line->text != NULL) {
        text = line->text;
        length = line->length;
    }
    return hand_reason_text(prefix, text, length, finish);
}

static char empty_picture_sentinel[] = "";
static unsigned long kept_picture_gen;
static void release_kept_picture(void) {
    if (kept_picture != NULL && kept_picture != empty_picture_sentinel)
        free(kept_picture);
    kept_picture = NULL;
    kept_picture_length = 0;
}

static int remove_dir_contents_at(int dirfd, int depth, dev_t root_dev) {
    if (depth >= 16) { errno = ELOOP; return -1; }
    int scanfd = dup(dirfd), failed = 0;
    if (scanfd < 0) return -1;
    if (lseek(scanfd, 0, SEEK_SET) < 0) { close(scanfd); return -1; }
    DIR *dir = fdopendir(scanfd);
    if (!dir) { close(scanfd); return -1; }
    struct dirent *entry;
    errno = 0;
    while ((entry = readdir(dir)) != NULL) {
        if (name_is_dot(entry->d_name)) { errno = 0; continue; }
        if (unlinkat(dirfd, entry->d_name, 0) != 0 && errno != ENOENT) {
            if (errno != EISDIR) { failed = 1; errno = 0; continue; }
            int subfd = openat(dirfd, entry->d_name,
                O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
            if (subfd < 0) { if (errno != ENOENT) failed = 1; }
            else {
                struct stat before, now;
                if (fstat(subfd, &before) != 0 || before.st_dev != root_dev
                    || remove_dir_contents_at(subfd, depth + 1, root_dev) != 0
                    || fstatat(dirfd, entry->d_name, &now, AT_SYMLINK_NOFOLLOW) != 0
                    || now.st_dev != before.st_dev || now.st_ino != before.st_ino
                    || unlinkat(dirfd, entry->d_name, AT_REMOVEDIR) != 0) failed = 1;
                close(subfd);
            }
        }
        errno = 0;
    }
    if (errno != 0) failed = 1;
    if (closedir(dir) != 0) failed = 1;
    return failed ? -1 : 0;
}

int resize_an_image(const struct result_line *lines, size_t count, int show, int finish) {
    char *original;
    char *fresh;
    char *width;
    char *height;
    char geometry[128];
    char *argv[6];
    int code = 1;
    int wrote;
    struct j1_target t;
    int missing = 0;
    char *temp = NULL;
    int temp_fd = -1, temp_origin = -1;
    const char *ext;
    if (lines == NULL || count != 4)
        return 0;
    if (has_nul(&lines[0]) || has_nul(&lines[1])
        || !role_positive_digits(&lines[2])
        || !role_positive_digits(&lines[3]))
        return reject_picture("resize an image could not read ", &lines[0], finish);
    original = copy_c_string(lines[0].text, lines[0].length);
    fresh = copy_c_string(lines[1].text, lines[1].length);
    width = copy_role_string(&lines[2]);
    height = copy_role_string(&lines[3]);
    if (original == NULL || fresh == NULL || width == NULL || height == NULL) {
        free(original);
        free(fresh);
        free(width);
        free(height);
        return reject_picture("resize an image could not read ", &lines[0], finish);
    }
    if (same_file_path(original, fresh)) {
        free(fresh);
        free(width);
        free(height);
        free(original);
        return reject_picture(
            "resize an image could not use the same file ", &lines[0], finish
        );
    }
    wrote = snprintf(geometry, sizeof geometry, "%sx%s>", width, height);
    free(width);
    free(height);
    if (wrote < 0 || (size_t)wrote >= sizeof geometry) {
        free(original);
        free(fresh);
        return reject_picture("resize an image could not read ", &lines[0], finish);
    }
    if (j1_resolve(fresh, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0) {
        free(original);
        free(fresh);
        return reject_picture("resize an image could not write ", &lines[1], finish);
    }
    {
        sigset_t old_tmask;
        int mk_rc;
        block_term_sigs(&old_tmask);
        mk_rc = j1_make_temp_at(&t, ".perform-img-", &temp, &temp_fd, &temp_origin);
        if (mk_rc == 0)
            register_active_temp_file(ACTIVE_TEMP_IMG, temp_origin, temp);
        restore_term_sigs(&old_tmask);
        if (mk_rc != 0) {
            if (temp_origin >= 0) close(temp_origin);
            j1_target_free(&t);
            free(original);
            free(fresh);
            return reject_picture("resize an image could not write ", &lines[1], finish);
        }
    }
    struct stat reserved_st, current_st, output_st, work_st;
    int workfd = -1, image_fd = -1, image_ok = 0, image_write_error = 0;
    int work_created = 0, work_identity_valid = 0;
    char work_leaf[64];
    char out_leaf[64];
    char *absolute_original = realpath(original, NULL);
    const char *temp_leaf = strrchr(temp, '/') + 1;
    ext = strrchr(t.resolved, '.');
    if (ext == NULL || strchr(ext, '/') != NULL || strlen(ext) >= 16)
        ext = "";
    snprintf(work_leaf, sizeof work_leaf, ".perform-img-dir-%s", temp_leaf + strlen(".perform-img-"));
    snprintf(out_leaf, sizeof out_leaf, "image%s", ext);
    int reserved_valid = fstat(temp_fd, &reserved_st) == 0;
    if (!reserved_valid) {
        int saved = errno;
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at(temp_origin, temp);
        clear_active_temp_file(ACTIVE_TEMP_IMG);
        restore_term_sigs(&old_tmask);
        close(temp_fd); if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t); free(absolute_original); free(original); free(fresh); free(temp);
        errno = saved;
        return reject_picture("resize an image could not write ", &lines[1], finish);
    }
    if (temp_origin < 0) image_write_error = 1;
    if (temp_origin >= 0) {
        sigset_t old_tmask;
        int mkd_rc;
        block_term_sigs(&old_tmask);
        mkd_rc = mkdirat(temp_origin, work_leaf, 0700);
        if (mkd_rc == 0) {
            work_created = 1;
            register_active_temp_dir(ACTIVE_DIR_IMG, temp_origin, work_leaf);
        }
        restore_term_sigs(&old_tmask);
    }
    if (work_created) {
        workfd = openat(temp_origin, work_leaf,
                        O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (workfd >= 0) {
            if (fstat(workfd, &work_st) == 0 && S_ISDIR(work_st.st_mode)
                && work_st.st_uid == geteuid() && (work_st.st_mode & 0077) == 0)
                work_identity_valid = 1;
            else { image_write_error = 1; close(workfd); workfd = -1; }
        } else image_write_error = 1;
    } else if (temp_origin >= 0) image_write_error = 1;
    if (close(temp_fd) != 0) image_write_error = 1;
    argv[0] = "magick";
    argv[1] = absolute_original;
    argv[2] = "-resize";
    argv[3] = geometry;
    argv[4] = out_leaf;
    argv[5] = NULL;
    if (!image_write_error && workfd >= 0 && absolute_original != NULL
        && run_tool_at(workfd, argv, NULL, &code, 0, NULL) == 0 && code == 0) {
        int scanfd = dup(workfd);
        if (scanfd >= 0) (void)lseek(scanfd, 0, SEEK_SET);
        DIR *entries = scanfd >= 0 ? fdopendir(scanfd) : NULL;
        struct dirent *entry;
        int unexpected = entries == NULL;
        if (entries != NULL) {
            errno = 0;
            while ((entry = readdir(entries)) != NULL) {
                if (strcmp(entry->d_name, ".") != 0
                    && strcmp(entry->d_name, "..") != 0
                    && strcmp(entry->d_name, out_leaf) != 0)
                    unexpected = 1;
                errno = 0;
            }
            if (errno != 0) unexpected = 1;
            closedir(entries);
        } else if (scanfd >= 0) close(scanfd);
        if (unexpected) image_write_error = 1;
        if (!unexpected) {
            image_fd = openat(workfd, out_leaf, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
            if (image_fd >= 0 && fstat(image_fd, &output_st) == 0
                && S_ISREG(output_st.st_mode) && output_st.st_size > 0) {
                if (fchmod(image_fd, t.mode) == 0 && fsync(image_fd) == 0
                    && fstatat(temp_origin, temp_leaf, &current_st, AT_SYMLINK_NOFOLLOW) == 0
                    && current_st.st_dev == reserved_st.st_dev
                    && current_st.st_ino == reserved_st.st_ino
                    && renameat(workfd, out_leaf, temp_origin, temp_leaf) == 0) {
                    reserved_st = output_st;
                    image_ok = 1;
                }
                else image_write_error = 1;
            } else image_write_error = 1;
        }
    }
    if (image_fd >= 0 && close(image_fd) != 0)
        { image_ok = 0; image_write_error = 1; }
    if (work_created && workfd < 0) {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        (void)unlinkat(temp_origin, work_leaf, AT_REMOVEDIR);
        clear_active_temp_dir(ACTIVE_DIR_IMG);
        restore_term_sigs(&old_tmask);
        image_ok = 0; image_write_error = 1;
    }
    if (workfd >= 0) {
        struct stat cur_work;
        if (work_created && work_identity_valid
            && fstatat(temp_origin, work_leaf, &cur_work, AT_SYMLINK_NOFOLLOW) == 0
            && S_ISDIR(cur_work.st_mode) && cur_work.st_dev == work_st.st_dev
            && cur_work.st_ino == work_st.st_ino) {
            sigset_t old_tmask;
            block_term_sigs(&old_tmask);
            int clean = remove_dir_contents_at(workfd, 0, work_st.st_dev);
            int removed = unlinkat(temp_origin, work_leaf, AT_REMOVEDIR);
            clear_active_temp_dir(ACTIVE_DIR_IMG);
            restore_term_sigs(&old_tmask);
            if (clean != 0 || removed != 0) {
                image_ok = 0; image_write_error = 1;
            }
        } else { image_ok = 0; image_write_error = 1; }
        close(workfd);
    }
    free(absolute_original);
    free(original);
    clear_active_temp_dir(ACTIVE_DIR_IMG);
    if (!image_ok) {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        j1_unlink_temp_at_id(temp_origin, temp, reserved_valid ? &reserved_st : NULL);
        clear_active_temp_file(ACTIVE_TEMP_IMG);
        restore_term_sigs(&old_tmask);
        free(temp);
        if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
        if (image_write_error) {
            free(fresh);
            return reject_picture("resize an image could not write ", &lines[1], finish);
        }
        free(fresh);
        return reject_picture("resize an image could not read ", &lines[0], finish);
    }
    int img_pub_rc;
    {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        img_pub_rc = j1_publish_temp_at_id(fresh, &t, temp_origin, temp, J1_CREATE | J1_FOR_WRITE, &reserved_st);
        clear_active_temp_file(ACTIVE_TEMP_IMG);
        restore_term_sigs(&old_tmask);
    }
    if (img_pub_rc != 0) {
        /* j1_publish_temp performs identity-safe cleanup on failure. */
        free(temp);
        if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
        free(fresh);
        return reject_picture("resize an image could not write ", &lines[1], finish);
    }
    free(temp);
    if (temp_origin >= 0) close(temp_origin);
        j1_target_free(&t);
    if (finish == 2) {
        free(fresh);
        return 0;
    }
    if (show == 0) {
        size_t length = strlen(fresh);
        char *next = malloc(length + 2);
        if (next == NULL) {
            /* §G4 confirmed commit: publish a distinct non-NULL zero-byte fallback
               so adopt() never falls back to stale incoming flow, with no diagnostic
               and exit 0 at top level (j1_publish_temp already set member_committed=1). */
            
            free(fresh);
            release_kept_picture();
            kept_picture = empty_picture_sentinel;
            kept_picture_gen++;
            kept_picture_length = 0;
            return 0;
        }
        if (length > 0)
            memcpy(next, fresh, length);
        next[length] = '\n';
        next[length + 1] = '\0';
        free(fresh);
        release_kept_picture();
        kept_picture = next;
        kept_picture_gen++;
        kept_picture_length = length + 1;
        return 0;
    }
    free(fresh);
    return 0;
}

static void release_http(
    char *method, char *address, char *timeout,
    char *out_data, char *err_data, char *body,
    int body_made, const char *body_pattern
) {
    if (body_made) {
        unlink(body_pattern);
        clear_active_temp_file(ACTIVE_TEMP_HTTP_RESP);
    }
    free(method);
    free(address);
    free(timeout);
    free(out_data);
    free(err_data);
    free(body);
}

static int fail_http(const struct result_line *line, int finish) {
    /* Piece 289. Finish 2 writes the reason and lets the other member
       run. An empty set is ready. Lines already kept stay. */
    if (finish == 2) {
        static const char prefix[] = "HTTP request could not reach ";
        write_all(2, prefix, sizeof prefix - 1);
        if (line != NULL && line->length > 0 && line->text != NULL)
            write_all(2, line->text, line->length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    if (finish)
        reject_line("HTTP request could not reach ", line);
    return 1;
}

static int fail_http_missing(int finish) {
    static const char reason[] = "HTTP request could not find curl\n";
    if (finish == 2) {
        write_all(2, reason, sizeof reason - 1);
        if (!results_ready)
            results_ready = 1;
        return 3;
    }
    if (finish)
        reject_fixed(reason);
    return 3;
}

static int fail_http_response(int finish) {
    if (finish)
        reject_fixed("HTTP request could not write the response\n");
    return 2;
}

static int header_name_matches(
    const char *text, size_t length, const char *name
) {
    size_t name_length;
    size_t index;
    if (text == NULL || name == NULL)
        return 0;
    name_length = strlen(name);
    if (length != name_length)
        return 0;
    for (index = 0; index < length; index++) {
        unsigned char left = (unsigned char)text[index];
        unsigned char right = (unsigned char)name[index];
        if (left >= 'A' && left <= 'Z')
            left = (unsigned char)(left - 'A' + 'a');
        if (right >= 'A' && right <= 'Z')
            right = (unsigned char)(right - 'A' + 'a');
        if (left != right)
            return 0;
    }
    return 1;
}

/* A URL is a single-line value. Keep curl from interpreting another protocol
   or accepting whitespace/control bytes in a saved address. */
static char *http_address(const struct result_line *line) {
    size_t length = line->length;
    size_t index;
    char *address;
    if (line->text == NULL)
        return NULL;
    if (length > 0 && line->text[length - 1] == '\n')
        length--;
    if (length < 8)
        return NULL;
    for (index = 0; index < length; index++) {
        unsigned char ch = (unsigned char)line->text[index];
        if (ch <= 0x20 || ch == 0x7f)
            return NULL;
    }
    if (!((length > 7 && header_name_matches(line->text, 7, "http://"))
          || (length > 8 && header_name_matches(line->text, 8, "https://"))))
        return NULL;
    address = copy_c_string(line->text, length);
    return address;
}

#define HTTP_RESPONSE_MAX "16777216" /* 16 MiB; also checked after curl. */

static int http_body_size(FILE *file, size_t *length) {
    struct stat st;
    if (fstat(fileno(file), &st) != 0 || st.st_size < 0
        || st.st_size > 16777216)
        return -1;
    *length = (size_t)st.st_size;
    return 0;
}

/* Piece 445. Header pairs, and the JSON bytes kept by the read just before.
   Finish 3 is the body. A longer count with another finish sends headers
   only. Curl adds Content-Type, Accept, and User-Agent on its own.
   A name the page did not write is removed. Content-Length stays,
   because that is how the body is framed. */
static int http_request_more(
    const struct result_line *lines, size_t count, int report, int send_body
) {
    char *method = NULL;
    char *address = NULL;
    char *timeout = NULL;
    char response_pattern[] = "/tmp/perform-http-XXXXXX";
    char request_pattern[] = "/tmp/perform-http-in-XXXXXX";
    int response_made = 0;
    int request_made = 0;
    int request_fd = -1;
    size_t pairs = 0;
    size_t index;
    int named_type = 0;
    int named_accept = 0;
    int named_agent = 0;
    char **argv = NULL;
    char **headers = NULL;
    char *at_file = NULL;
    size_t slot = 0;
    struct captured out;
    struct captured err;
    int captured = 0;
    int code = 1;
    char *body = NULL;
    size_t body_length = 0;
    int failed = 0;
    FILE *body_file = NULL;

    if (lines == NULL || count < 3 || ((count - 3) % 2) != 0)
        return 0;
    pairs = (count - 3) / 2;
    for (index = 0; index < count; index++) {
        if (has_nul(&lines[index])) {
            failed = 1;
            goto done;
        }
    }
    if (!role_all_digits(&lines[2])
        || (lines[0].length != 3 && lines[0].length != 4)) {
        failed = 1;
        goto done;
    }
    method = copy_c_string(lines[0].text, lines[0].length);
    address = http_address(&lines[1]);
    timeout = copy_role_string(&lines[2]);
    if (method == NULL || address == NULL || timeout == NULL
        || (strcmp(method, "GET") != 0 && strcmp(method, "POST") != 0)) {
        failed = 1;
        goto done;
    }
    for (index = 0; index < pairs; index++) {
        const struct result_line *name = &lines[3 + index * 2];
        size_t name_len = name->length;
        if (name_len > 0 && name->text[name_len - 1] == '\n')
            name_len--;
        if (header_name_matches(name->text, name_len, "Content-Type"))
            named_type = 1;
        if (header_name_matches(name->text, name_len, "Accept"))
            named_accept = 1;
        if (header_name_matches(name->text, name_len, "User-Agent"))
            named_agent = 1;
    }
    {
        sigset_t old_tmask;
        int response_fd;
        block_term_sigs(&old_tmask);
        response_fd = mkstemp(response_pattern);
        if (response_fd >= 0) {
            response_made = 1;
            register_active_temp_file(ACTIVE_TEMP_HTTP_RESP, AT_FDCWD, response_pattern);
        }
        restore_term_sigs(&old_tmask);
        if (response_fd < 0) {
            failed = 1;
            goto done;
        }
        close(response_fd);
    }
    if (send_body) {
        const char *bytes = kept_block == NULL ? "" : kept_block;
        size_t bytes_length = kept_block == NULL ? 0 : kept_block_length;
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        request_fd = mkstemp(request_pattern);
        if (request_fd >= 0) {
            request_made = 1;
            register_active_temp_file(ACTIVE_TEMP_HTTP_REQ, AT_FDCWD, request_pattern);
        }
        restore_term_sigs(&old_tmask);
        if (request_fd < 0) {
            failed = 1;
            goto done;
        }
        if (bytes_length > 0 && write_all(request_fd, bytes, bytes_length) != 0) {
            close(request_fd);
            request_fd = -1;
            failed = 1;
            goto done;
        }
        int close_rc = close(request_fd);
        request_fd = -1;
        if (close_rc != 0) {
            failed = 1;
            goto done;
        }
        at_file = malloc(strlen(request_pattern) + 2);
        if (at_file == NULL) {
            failed = 1;
            goto done;
        }
        at_file[0] = '@';
        memcpy(at_file + 1, request_pattern, strlen(request_pattern) + 1);
    }
    if (pairs > 0) {
        headers = calloc(pairs, sizeof(char *));
        if (headers == NULL) {
            failed = 1;
            goto done;
        }
        for (index = 0; index < pairs; index++) {
            const struct result_line *name = &lines[3 + index * 2];
            const struct result_line *value = &lines[4 + index * 2];
            size_t name_len = name->length;
            size_t value_len = value->length;
            size_t total;
            if (name_len > 0 && name->text[name_len - 1] == '\n')
                name_len--;
            if (value_len > 0 && value->text[value_len - 1] == '\n')
                value_len--;
            if ((name_len > 0 && (memchr(name->text, '\r', name_len) != NULL
                                  || memchr(name->text, '\n', name_len) != NULL))
                || (value_len > 0 && (memchr(value->text, '\r', value_len) != NULL
                                     || memchr(value->text, '\n', value_len) != NULL))) {
                failed = 1;
                goto done;
            }
            total = name_len + 2 + value_len;
            char *header = malloc(total + 1);
            size_t used = 0;
            if (header == NULL) {
                failed = 1;
                goto done;
            }
            headers[index] = header;
            if (name_len > 0 && name->text != NULL) {
                memcpy(header, name->text, name_len);
                used = name_len;
            }
            header[used++] = ':';
            header[used++] = ' ';
            if (value_len > 0 && value->text != NULL) {
                memcpy(header + used, value->text, value_len);
                used += value_len;
            }
            header[used] = '\0';
        }
    }
    argv = calloc(28 + pairs * 2, sizeof(char *));
    if (argv == NULL) {
        failed = 1;
        goto done;
    }
    argv[slot++] = "curl";
    argv[slot++] = "-q";
    argv[slot++] = "--globoff";
    argv[slot++] = "--silent";
    argv[slot++] = "--proto";
    argv[slot++] = "=http,https";
    argv[slot++] = "--max-filesize";
    argv[slot++] = HTTP_RESPONSE_MAX;
    argv[slot++] = "-m";
    argv[slot++] = timeout;
    argv[slot++] = "-X";
    argv[slot++] = method;
    argv[slot++] = "--output";
    argv[slot++] = response_pattern;
    argv[slot++] = "-w";
    argv[slot++] = "%{http_code}";
    /* Curl sets Content-Type when it sees the body, so that option
       comes first and the page's header lines come after it. */
    if (send_body) {
        argv[slot++] = "--data-binary";
        argv[slot++] = at_file;
    }
    for (index = 0; index < pairs; index++) {
        argv[slot++] = "-H";
        argv[slot++] = headers[index];
    }
    if (send_body && !named_type) {
        argv[slot++] = "-H";
        argv[slot++] = "Content-Type:";
    }
    if (!named_accept) {
        argv[slot++] = "-H";
        argv[slot++] = "Accept:";
    }
    if (!named_agent) {
        argv[slot++] = "-H";
        argv[slot++] = "User-Agent:";
    }
    argv[slot++] = "--";
    argv[slot++] = address;
    argv[slot] = NULL;
    {
        int started = run_timed(argv, -1, &out, &err, &code, timeout);
        if (started != 0) {
            captured = 1;
            failed = started == -2 ? 3 : 1;
            goto done;
        }
    }
    captured = 1;
    if (code != 0 || out.failed || out.data == NULL || out.length != 3
        || !all_digits(out.data, out.length) || strcmp(out.data, "000") == 0) {
        failed = 1;
        goto done;
    }
    body_file = fopen(response_pattern, "rb");
    if (body_file == NULL) {
        failed = 1;
        goto done;
    }
    if (fseek(body_file, 0, SEEK_END) != 0) {
        failed = 1;
        goto done;
    }
    if (http_body_size(body_file, &body_length) != 0
        || fseek(body_file, 0, SEEK_SET) != 0) {
        failed = 1;
        goto done;
    }
    body = body_length == 0 ? NULL : malloc(body_length);
    if (body_length > 0 && body == NULL) {
        failed = 1;
        goto done;
    }
    if (body_length > 0 && fread(body, 1, body_length, body_file) != body_length) {
        failed = 1;
        goto done;
    }
    fclose(body_file);
    body_file = NULL;
    unlink(response_pattern);
    clear_active_temp_file(ACTIVE_TEMP_HTTP_RESP);
    response_made = 0;
    if (request_made) {
        unlink(request_pattern);
        clear_active_temp_file(ACTIVE_TEMP_HTTP_REQ);
        request_made = 0;
    }
    if (write_all(1, out.data, 3) != 0 || write_all(1, "\n", 1) != 0
        || (body_length > 0 && write_all(1, body, body_length) != 0)) {
        failed = 2;
        goto done;
    }
done:
    if (request_fd >= 0)
        close(request_fd);
    if (body_file != NULL)
        fclose(body_file);
    if (response_made) {
        unlink(response_pattern);
        clear_active_temp_file(ACTIVE_TEMP_HTTP_RESP);
    }
    if (request_made) {
        unlink(request_pattern);
        clear_active_temp_file(ACTIVE_TEMP_HTTP_REQ);
    }
    if (headers != NULL) {
        for (index = 0; index < pairs; index++)
            free(headers[index]);
        free(headers);
    }
    free(at_file);
    free(argv);
    free(method);
    free(address);
    free(timeout);
    if (captured) {
        free(out.data);
        free(err.data);
    }
    free(body);
    if (failed == 2)
        return fail_http_response(report);
    if (failed == 3)
        return fail_http_missing(report);
    if (failed)
        return fail_http(&lines[1], report);
    return 0;
}

int http_request(const struct result_line *lines, size_t count, int finish) {
    char *method = NULL;
    char *address = NULL;
    char *timeout = NULL;
    char body_pattern[] = "/tmp/perform-http-XXXXXX";
    int body_fd;
    int body_made = 0;
    char *argv[19];
    struct captured out;
    struct captured err;
    int code = 1;
    char *body = NULL;
    size_t body_length = 0;
    /* Piece 445. Finish 3 sends the kept JSON bytes. A longer even
       count sends header pairs. Three lines stay the path below. */
    if (finish == 3 || (lines != NULL && count > 3 && ((count - 3) % 2) == 0))
        return http_request_more(
            lines, count, finish == 3 ? 1 : finish, finish == 3
        );
    if (lines == NULL || count != 3)
        return 0;
    if (has_nul(&lines[0]) || has_nul(&lines[1]) || has_nul(&lines[2])
        || !role_all_digits(&lines[2])
        || (lines[0].length != 3 && lines[0].length != 4))
        return fail_http(&lines[1], finish);
    method = copy_c_string(lines[0].text, lines[0].length);
    address = http_address(&lines[1]);
    timeout = copy_role_string(&lines[2]);
    if (method == NULL || address == NULL || timeout == NULL) {
        release_http(method, address, timeout, NULL, NULL, NULL, 0, NULL);
        return fail_http(&lines[1], finish);
    }
    if (strcmp(method, "GET") != 0 && strcmp(method, "POST") != 0) {
        release_http(method, address, timeout, NULL, NULL, NULL, 0, NULL);
        return fail_http(&lines[1], finish);
    }
    {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        body_fd = mkstemp(body_pattern);
        if (body_fd >= 0) {
            body_made = 1;
            register_active_temp_file(ACTIVE_TEMP_HTTP_RESP, AT_FDCWD, body_pattern);
        }
        restore_term_sigs(&old_tmask);
    }
    if (body_fd < 0) {
        release_http(method, address, timeout, NULL, NULL, NULL, 0, NULL);
        return fail_http(&lines[1], finish);
    }
    close(body_fd);
    argv[0] = "curl";
    argv[1] = "-q";
    argv[2] = "--globoff";
    argv[3] = "--silent";
    argv[4] = "--proto";
    argv[5] = "=http,https";
    argv[6] = "--max-filesize";
    argv[7] = HTTP_RESPONSE_MAX;
    argv[8] = "-m";
    argv[9] = timeout;
    argv[10] = "-X";
    argv[11] = method;
    argv[12] = "--output";
    argv[13] = body_pattern;
    argv[14] = "-w";
    argv[15] = "%{http_code}";
    argv[16] = "--";
    argv[17] = address;
    argv[18] = NULL;
    {
        int started = run_timed(argv, -1, &out, &err, &code, timeout);
        if (started == -2) {
            release_http(
                method, address, timeout, out.data, err.data, NULL,
                body_made, body_pattern
            );
            return fail_http_missing(finish);
        }
        if (started != 0 || code != 0
            || out.failed || out.length != 3 || !all_digits(out.data, out.length)
            || strcmp(out.data, "000") == 0) {
            release_http(
                method, address, timeout, out.data, err.data, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
    }
    free(err.data);
    {
        FILE *body_file = fopen(body_pattern, "rb");
        if (body_file == NULL) {
            release_http(
                method, address, timeout, out.data, NULL, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        if (fseek(body_file, 0, SEEK_END) != 0) {
            fclose(body_file);
            release_http(
                method, address, timeout, out.data, NULL, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        if (http_body_size(body_file, &body_length) != 0) {
            fclose(body_file);
            release_http(
                method, address, timeout, out.data, NULL, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        if (fseek(body_file, 0, SEEK_SET) != 0) {
            fclose(body_file);
            release_http(
                method, address, timeout, out.data, NULL, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        body = body_length == 0 ? NULL : malloc(body_length);
        if (body_length > 0 && body == NULL) {
            fclose(body_file);
            release_http(
                method, address, timeout, out.data, NULL, NULL,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        if (body_length > 0 && fread(body, 1, body_length, body_file) != body_length) {
            fclose(body_file);
            release_http(
                method, address, timeout, out.data, NULL, body,
                body_made, body_pattern
            );
            return fail_http(&lines[1], finish);
        }
        fclose(body_file);
    }
    unlink(body_pattern);
    clear_active_temp_file(ACTIVE_TEMP_HTTP_RESP);
    body_made = 0;
    /* Piece 289. Finish 2 sits beside the later command.
       The request is made. The status and the body stay off the screen. */
    if (finish == 2) {
        release_http(method, address, timeout, out.data, NULL, body, 0, NULL);
        return 0;
    }
    if (write_all(1, out.data, 3) != 0 || write_all(1, "\n", 1) != 0
        || (body_length > 0 && write_all(1, body, body_length) != 0)) {
        release_http(method, address, timeout, out.data, NULL, body, 0, NULL);
        return fail_http_response(finish);
    }
    release_http(method, address, timeout, out.data, NULL, body, 0, NULL);
    return 0;
}

static void release_download(char *address, char *file, char *wait) {
    free(address);
    free(file);
    free(wait);
}

static int fail_download(const struct result_line *line, int finish) {
    /* Piece 200. Finish 0 returns so a retry can continue.
       Piece 283. Finish 2 writes the reason and lets the other member
       run. An empty set is ready. Lines already kept stay. */
    if (finish == 2) {
        static const char prefix[] = "download to a file could not reach ";
        write_all(2, prefix, sizeof prefix - 1);
        if (line != NULL && line->length > 0 && line->text != NULL)
            write_all(2, line->text, line->length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 1;
    }
    if (finish)
        reject_line("download to a file could not reach ", line);
    return 1;
}

static int fail_download_missing(int finish) {
    static const char reason[] = "download to a file could not find curl\n";
    if (finish == 2) {
        write_all(2, reason, sizeof reason - 1);
        if (!results_ready)
            results_ready = 1;
        return 2;
    }
    if (finish)
        reject_fixed(reason);
    return 2;
}

static mode_t download_new_mode(void) {
    mode_t mask = umask(0);
    umask(mask);
    return (mode_t)(0666 & ~mask);
}

/* Resolve the destination. A symlink whose target exists writes
   through to that target. A dangling symlink fails. */
static int fail_download_write(const struct result_line *file, int finish) {
    if (finish == 2) {
        static const char prefix[] = "download to a file could not write ";
        write_all(2, prefix, sizeof prefix - 1);
        if (file != NULL && file->length > 0 && file->text != NULL)
            write_all(2, file->text, file->length);
        write_all(2, "\n", 1);
        if (!results_ready)
            results_ready = 1;
        return 3;
    }
    if (finish)
        reject_line("download to a file could not write ", file);
    return 3;
}

int download_to_a_file(const struct result_line *lines, size_t count, int finish) {
    char *address = NULL;
    char *file = NULL;
    char *wait = NULL;
    char *argv[18];
    struct captured http_status = {0};
    struct j1_target t;
    int missing = 0;
    char *temp = NULL;
    int temp_fd = -1, temp_origin = -1;
    int code = 1;
    long long stall = 0;
    if (lines == NULL || count != 3)
        return 0;
    if (has_nul(&lines[0]) || has_nul(&lines[1]) || has_nul(&lines[2])
        || !role_all_digits(&lines[2]))
        return fail_download(&lines[0], finish);
    address = http_address(&lines[0]);
    file = copy_c_string(lines[1].text, lines[1].length);
    wait = copy_role_string(&lines[2]);
    if (address == NULL || file == NULL || wait == NULL) {
        release_download(address, file, wait);
        return fail_download(&lines[0], finish);
    }
    if (parse_fetch_seconds(wait, &stall) != 0) {
        release_download(address, file, wait);
        return fail_download(&lines[0], finish);
    }
    if (j1_resolve(file, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0) {
        release_download(address, file, wait);
        return fail_download_write(&lines[1], finish);
    }
    char private_leaf[64];
    int private_fd = -1, fd = -1, started = -1, result = 3;
    struct stat temp_identity, private_identity, opened_identity, downloaded;
    int private_valid = 0, private_created = 0, private_identity_valid = 0, temp_valid = 0;
    const off_t max_download = (off_t)256 * 1024 * 1024;
    {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        int mk_rc = j1_make_temp_at(&t, ".perform-dl-", &temp, &temp_fd, &temp_origin);
        if (mk_rc == 0)
            register_active_temp_file(ACTIVE_TEMP_DL, temp_origin, temp);
        restore_term_sigs(&old_tmask);
        if (mk_rc != 0) goto done;
    }
    if (fstat(temp_fd, &temp_identity) != 0) goto done;
    temp_valid = 1;
    { int close_result = close(temp_fd); temp_fd = -1; if (close_result != 0) goto done; }
    /* curl opens its output by name. Keep that name inside a private directory;
       the sibling temp file reserves the final name for atomic publication. */
    {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        if (snprintf(private_leaf, sizeof private_leaf, "%s.d", strrchr(temp, '/') + 1)
            >= (int)sizeof private_leaf || mkdirat(temp_origin, private_leaf, 0700) != 0) {
            restore_term_sigs(&old_tmask);
            goto done;
        }
        private_created = 1;
        register_active_temp_dir(ACTIVE_DIR_MAIL, temp_origin, private_leaf);
        if (fstatat(temp_origin, private_leaf, &private_identity, AT_SYMLINK_NOFOLLOW) == 0)
            private_identity_valid = 1;
        private_fd = openat(temp_origin, private_leaf, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (private_fd < 0 || fstat(private_fd, &opened_identity) != 0) {
            restore_term_sigs(&old_tmask);
            goto done;
        }
        if (private_identity_valid && (opened_identity.st_dev != private_identity.st_dev
            || opened_identity.st_ino != private_identity.st_ino)) {
            restore_term_sigs(&old_tmask);
            goto done;
        }
        /* Never run curl in a directory swapped into the shared parent. */
        if (opened_identity.st_uid != geteuid()
            || (opened_identity.st_mode & 0777) != 0700) {
            restore_term_sigs(&old_tmask);
            goto done;
        }
        private_identity = opened_identity;
        private_identity_valid = 1;
        private_valid = 1;
        /* Steps run serially in this process; the mail directory slot is idle.
           The signal handler removes this directory and its partial body. */
        restore_term_sigs(&old_tmask);
    }
    argv[0] = "curl";
    argv[1] = "-q";
    argv[2] = "--globoff";
    argv[3] = "--silent";
    argv[4] = "--fail";
    argv[5] = "--proto";
    argv[6] = "=http,https";
    argv[7] = "--connect-timeout";
    argv[8] = wait;
    argv[9] = "--max-filesize";
    argv[10] = "268435456";
    argv[11] = "--output";
    argv[12] = "body";
    argv[13] = "--write-out";
    argv[14] = "%{http_code}";
    argv[15] = "--";
    argv[16] = address;
    argv[17] = NULL;
    started = run_tool_at(private_fd, argv, &http_status, &code, stall, "body");
    if (started != 0 || code != 0 || http_status.failed || http_status.length != 3
        || http_status.data == NULL || (memcmp(http_status.data, "200", 3) != 0
        && memcmp(http_status.data, "204", 3) != 0)) {
        result = started == -2 ? 2 : 1;
        goto done;
    }
    fd = openat(private_fd, "body", O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &downloaded) != 0 || !S_ISREG(downloaded.st_mode)
        || downloaded.st_size < 0 || downloaded.st_size > max_download) {
        result = 1;
        goto done;
    }
    if (fchmod(fd, t.mode) != 0 || fsync(fd) != 0) goto done;
    { int close_result = close(fd); fd = -1; if (close_result != 0) goto done; }
    if (renameat(private_fd, "body", temp_origin, strrchr(temp, '/') + 1) != 0)
        goto done;
    temp_identity = downloaded;
    if (j1_publish_temp_at_id(file, &t, temp_origin, temp, J1_CREATE | J1_FOR_WRITE,
                              &temp_identity) != 0) goto done;
    result = 0;
done:
    free(http_status.data);
    if (fd >= 0) close(fd);
    if (temp_fd >= 0) close(temp_fd);
    {
        sigset_t old_tmask;
        block_term_sigs(&old_tmask);
        if (private_fd >= 0) (void)unlinkat(private_fd, "body", 0);
        if (private_valid || (private_created && started == -1)) {
            struct stat current;
            if (fstatat(temp_origin, private_leaf, &current, AT_SYMLINK_NOFOLLOW) == 0
                && current.st_uid == geteuid() && S_ISDIR(current.st_mode)
                && (private_identity_valid
                    ? (current.st_dev == private_identity.st_dev
                       && current.st_ino == private_identity.st_ino)
                    : ((current.st_mode & 0777) == 0700)))
                (void)unlinkat(temp_origin, private_leaf, AT_REMOVEDIR);
        }
        clear_active_temp_dir(ACTIVE_DIR_MAIL);
        if (temp_valid) j1_unlink_temp_at_id(temp_origin, temp, &temp_identity);
        clear_active_temp_file(ACTIVE_TEMP_DL);
        restore_term_sigs(&old_tmask);
    }
    if (private_fd >= 0) close(private_fd);
    if (temp_origin >= 0) close(temp_origin);
    free(temp);
    j1_target_free(&t);
    release_download(address, file, wait);
    if (result == 2) return fail_download_missing(finish);
    if (result == 1) return fail_download(&lines[0], finish);
    if (result == 3) return fail_download_write(&lines[1], finish);
    return 0;
}

static int reject_page(const char *prefix, const struct result_line *line, int finish) {
    /* Piece 331. Finish 0 returns without a reason. The composer
       holds every other finish. */
    const char *text = NULL;
    size_t length = 0;
    if (line != NULL && line->length > 0 && line->text != NULL) {
        text = line->text;
        length = line->length;
    }
    return hand_reason_text(prefix, text, length, finish);
}

static int reject_page_text(int finish) {
    /* Piece 331. The stored text could not be kept. The composer holds it. */
    static const char text[] = "read the text of a web page could not write the text\n";
    return hand_reason(text, sizeof text - 1, finish);
}

int read_web_page(const struct result_line *lines, size_t count, int show, int finish) {
    char *address = NULL;
    char *wait = NULL;
    char connect_option[64];
    char read_option[64];
    char *argv[8];
    struct captured out;
    struct captured err;
    int code = 1;
    if (lines == NULL || count != 2)
        return 0;
    if (has_nul(&lines[0]) || has_nul(&lines[1]) || !role_all_digits(&lines[1]))
        return reject_page("read the text of a web page could not read ", &lines[0], finish);
    address = copy_c_string(lines[0].text, lines[0].length);
    wait = copy_role_string(&lines[1]);
    if (address == NULL || wait == NULL) {
        free(address);
        free(wait);
        return reject_page("read the text of a web page could not read ", &lines[0], finish);
    }
    /* D345. /dev/null is an empty config, so a missing system config
       is not a failure, and no temp file is created. */
    if (snprintf(connect_option, sizeof connect_option, "-connect_timeout=%s", wait) >= (int)sizeof connect_option
        || snprintf(read_option, sizeof read_option, "-read_timeout=%s", wait) >= (int)sizeof read_option) {
        free(address);
        free(wait);
        return reject_page("read the text of a web page could not read ", &lines[0], finish);
    }
    argv[0] = "lynx";
    argv[1] = "-dump";
    argv[2] = "-cfg=/dev/null";
    argv[3] = connect_option;
    argv[4] = read_option;
    argv[5] = "--";
    argv[6] = address;
    argv[7] = NULL;
    if (run_timed(argv, -1, &out, &err, &code, wait) != 0 || code != 0 || out.failed) {
        free(out.data);
        free(err.data);
        free(address);
        free(wait);
        return reject_page("read the text of a web page could not read ", &lines[0], finish);
    }
    free(err.data);
    /* Piece 331. Finish 2 keeps the later command's line.
       The page words stay off the screen and are not kept. */
    if (finish == 2) {
        free(out.data);
        free(address);
        free(wait);
        return 0;
    }
    if (show == 0) {
        size_t length = out.length;
        const char *data = out.data == NULL ? "" : out.data;
        int add_nl = length > 0 && data[length - 1] != '\n';
        size_t block_length = length + (size_t)(add_nl ? 1 : 0);
        char *next = malloc(block_length + 1);
        if (next == NULL) {
            free(out.data);
            free(address);
            free(wait);
            return reject_page_text(finish);
        }
        if (length > 0)
            memcpy(next, data, length);
        if (add_nl)
            next[length] = '\n';
        next[block_length] = '\0';
        free(kept_page);
        kept_page = next;
        kept_page_length = block_length;
        free(out.data);
        free(address);
        free(wait);
        return 0;
    }
    if (write_with_newline(NULL, out.data == NULL ? "" : out.data, out.length) != 0) {
        free(out.data);
        free(address);
        free(wait);
        return reject_page_text(finish);
    }
    free(out.data);
    free(address);
    free(wait);
    return 0;
}

static int fetch_watched_page(const char *address, char **data, size_t *length) {
    /* D345. Each look may take 30 seconds. That limit is a wall-clock
       total for the fetch, separate from the wait between looks. An empty
       config file keeps a missing system config from being a failure. */
    static const char look_timeout[] = "30";
    char connect_option[64];
    char read_option[64];
    char *argv[8];
    struct captured out;
    struct captured err;
    int code = 1;

    *data = NULL;
    *length = 0;
    if (address == NULL)
        return -1;
    if (
        snprintf(connect_option, sizeof connect_option, "-connect_timeout=%s", look_timeout)
            >= (int)sizeof connect_option
        || snprintf(read_option, sizeof read_option, "-read_timeout=%s", look_timeout)
            >= (int)sizeof read_option
    ) {
        return -1;
    }
    argv[0] = "lynx";
    argv[1] = "-dump";
    argv[2] = "-cfg=/dev/null";
    argv[3] = connect_option;
    argv[4] = read_option;
    argv[5] = "--";
    argv[6] = (char *)address;
    argv[7] = NULL;
    if (run_timed(argv, -1, &out, &err, &code, look_timeout) != 0
        || code != 0 || out.failed) {
        free(out.data);
        free(err.data);
        return -1;
    }
    free(err.data);
    if (out.data == NULL) {
        out.data = malloc(1);
        if (out.data == NULL)
            return -1;
        out.data[0] = '\0';
        out.length = 0;
    }
    *data = out.data;
    *length = out.length;
    return 0;
}

struct path_seen {
    char *name;
    size_t length;
    off_t size;
    dev_t dev;
    ino_t ino;
    struct timespec mtime, ctime;
    int looks;
    int reported;
    int baseline;
    int seen;
    int just;
};

static void free_path_seen(struct path_seen *seen, size_t count) {
    size_t index;
    if (seen == NULL)
        return;
    for (index = 0; index < count; index++)
        free(seen[index].name);
    free(seen);
}

struct path_index {
    size_t *slots;
    size_t capacity;
    uint64_t key[2];
};

static uint64_t path_rot(uint64_t value, int bits) {
    return (value << bits) | (value >> (64 - bits));
}

static void path_sip_round(uint64_t *a, uint64_t *b, uint64_t *c, uint64_t *d) {
    *a += *b; *b = path_rot(*b, 13); *b ^= *a; *a = path_rot(*a, 32);
    *c += *d; *d = path_rot(*d, 16); *d ^= *c;
    *a += *d; *d = path_rot(*d, 21); *d ^= *a;
    *c += *b; *b = path_rot(*b, 17); *b ^= *c; *c = path_rot(*c, 32);
}

static uint64_t path_hash(const struct path_index *table, const char *name, size_t length) {
    uint64_t a = table->key[0] ^ UINT64_C(0x736f6d6570736575);
    uint64_t b = table->key[1] ^ UINT64_C(0x646f72616e646f6d);
    uint64_t c = table->key[0] ^ UINT64_C(0x6c7967656e657261);
    uint64_t d = table->key[1] ^ UINT64_C(0x7465646279746573);
    size_t at = 0;
    uint64_t tail = (uint64_t)length << 56;
    while (length - at >= 8) {
        uint64_t word = 0;
        int i;
        for (i = 0; i < 8; i++) word |= (uint64_t)(unsigned char)name[at + i] << (8 * i);
        d ^= word;
        path_sip_round(&a, &b, &c, &d); path_sip_round(&a, &b, &c, &d);
        a ^= word;
        at += 8;
    }
    for (size_t i = 0; at + i < length; i++)
        tail |= (uint64_t)(unsigned char)name[at + i] << (8 * i);
    d ^= tail;
    path_sip_round(&a, &b, &c, &d); path_sip_round(&a, &b, &c, &d);
    a ^= tail; c ^= 0xff;
    path_sip_round(&a, &b, &c, &d); path_sip_round(&a, &b, &c, &d);
    path_sip_round(&a, &b, &c, &d); path_sip_round(&a, &b, &c, &d);
    return a ^ b ^ c ^ d;
}

static int path_index_grow(struct path_index *table, const struct path_seen *seen,
                           size_t count) {
    size_t capacity = table->capacity ? table->capacity : 8;
    size_t *slots;
    do {
        if (capacity > SIZE_MAX / 2 || capacity > SIZE_MAX / (2 * sizeof *slots))
            return -1;
        capacity *= 2;
    } while (count + 1 >= capacity / 2);
    slots = calloc(capacity, sizeof *slots);
    if (slots == NULL) return -1;
    for (size_t i = 0; i < count; i++) {
        size_t slot = path_hash(table, seen[i].name, seen[i].length) & (capacity - 1);
        while (slots[slot]) slot = (slot + 1) & (capacity - 1);
        slots[slot] = i + 1;
    }
    free(table->slots);
    table->slots = slots;
    table->capacity = capacity;
    return 0;
}

static size_t path_index_slot(const struct path_index *table,
                              const struct path_seen *seen, const char *name, size_t length) {
    size_t slot = path_hash(table, name, length) & (table->capacity - 1);
    while (table->slots[slot]) {
        const struct path_seen *row = &seen[table->slots[slot] - 1];
        if (row->length == length && memcmp(row->name, name, length) == 0) break;
        slot = (slot + 1) & (table->capacity - 1);
    }
    return slot;
}

static int path_index_key(struct path_index *table) {
    unsigned char *bytes = (unsigned char *)table->key;
    size_t got = 0;
    while (got < sizeof table->key) {
        ssize_t n = getrandom(bytes + got, sizeof table->key - got, 0);
        if (n > 0) got += (size_t)n;
        else if (n < 0 && errno == EINTR) continue;
        else break;
    }
    if (got < sizeof table->key) {
        int fd = open("/dev/urandom", O_RDONLY | O_CLOEXEC);
        if (fd >= 0) {
            while (got < sizeof table->key) {
                ssize_t n = read(fd, bytes + got, sizeof table->key - got);
                if (n > 0) got += (size_t)n;
                else if (n < 0 && errno == EINTR) continue;
                else break;
            }
            close(fd);
        }
    }
    return got == sizeof table->key ? 0 : -1;
}

static void drop_unseen_files(struct path_seen *seen, size_t *count) {
    size_t write = 0;
    for (size_t read = 0; read < *count; read++) {
        if (!seen[read].seen) free(seen[read].name);
        else {
            if (write != read) seen[write] = seen[read];
            write++;
        }
    }
    *count = write;
}

static int note_ready_file(
    struct path_seen **seen, size_t *count,
    struct path_index *table,
    const char *name, size_t length, const struct stat *info,
    int baseline_pass, int *ready
) {
    size_t slot;
    int index;
    struct path_seen *row;
    char *copy;
    if ((*count + 1) * 2 >= table->capacity
        && path_index_grow(table, *seen, *count) != 0) return -1;
    slot = path_index_slot(table, *seen, name, length);
    index = table->slots[slot] ? (int)table->slots[slot] - 1 : -1;
    if (index >= 0) {
        row = &(*seen)[index];
        row->seen = 1;
        if (row->size != info->st_size || row->dev != info->st_dev
            || row->ino != info->st_ino
            || row->mtime.tv_sec != info->st_mtim.tv_sec
            || row->mtime.tv_nsec != info->st_mtim.tv_nsec
            || row->ctime.tv_sec != info->st_ctim.tv_sec
            || row->ctime.tv_nsec != info->st_ctim.tv_nsec) {
            int reset_looks = row->size != info->st_size
                || row->dev != info->st_dev || row->ino != info->st_ino
                || row->reported || row->baseline;
            row->size = info->st_size;
            row->dev = info->st_dev; row->ino = info->st_ino;
            row->mtime = info->st_mtim; row->ctime = info->st_ctim;
            if (reset_looks)
                row->looks = 1;
            else
                row->looks += 1;
            row->baseline = 0;
            row->reported = 0;
        } else if (row->baseline || row->reported) {
            return 0;
        } else {
            row->looks += 1;
        }
        if (row->looks >= 3) {
            row->reported = 1;
            row->just = 1;
            *ready = 1;
        }
        return 0;
    }
    copy = copy_span(name, length);
    if (copy == NULL)
        return -1;
    row = realloc(*seen, (*count + 1) * sizeof *row);
    if (row == NULL) {
        free(copy);
        return -1;
    }
    *seen = row;
    row = &(*seen)[*count];
    row->name = copy;
    row->length = length;
    row->size = info->st_size;
    row->dev = info->st_dev; row->ino = info->st_ino;
    row->mtime = info->st_mtim; row->ctime = info->st_ctim;
    row->looks = baseline_pass ? 0 : 1;
    row->reported = baseline_pass ? 1 : 0;
    row->baseline = baseline_pass ? 1 : 0;
    row->seen = 1;
    row->just = 0;
    table->slots[slot] = *count + 1;
    *count += 1;
    return 0;
}

static int scan_ready_dir(
    DIR *dir, const char *folder,
    struct path_seen **seen, size_t *count,
    int baseline_pass, int *ready
) {
    struct path_index table = {0};
    int scan_error = 0;
    size_t index;
    size_t folder_length = strlen(folder);
    if (path_index_key(&table) != 0) return -1;
    while ((*count + 1) * 2 >= table.capacity) {
        if (path_index_grow(&table, *seen, *count) != 0) return -1;
    }
    for (index = 0; index < *count; index++) {
        size_t slot = path_index_slot(&table, *seen, (*seen)[index].name, (*seen)[index].length);
        table.slots[slot] = index + 1;
    }
    if (!baseline_pass) {
        for (index = 0; index < *count; index++) {
            (*seen)[index].seen = 0;
            (*seen)[index].just = 0;
        }
    }
    for (;;) {
        struct dirent *entry;
        struct stat info;
        const char *name;
        char *full;
        errno = 0;
        entry = readdir(dir);
        if (entry == NULL) {
            if (errno != 0)
                { scan_error = 1; break; }
            break;
        }
        name = entry->d_name;
        if (
            name[0] == '.'
            && (name[1] == '\0' || (name[1] == '.' && name[2] == '\0'))
        )
            continue;
        full = join_folder(folder, folder_length, name);
        if (full == NULL) { scan_error = 1; break; }
        if (lstat(full, &info) != 0 || !S_ISREG(info.st_mode)) {
            free(full);
            continue;
        }
        free(full);
        if (
            note_ready_file(
                seen, count, &table, name, strlen(name), &info,
                baseline_pass, ready
            ) != 0
        )
            { scan_error = 1; break; }
    }
    free(table.slots);
    if (scan_error) return -1;
    if (!baseline_pass)
        drop_unseen_files(*seen, count);
    return 0;
}

static locale_t name_locale(void) {
    static int tried = 0;
    static locale_t loc;
    if (!tried) {
        loc = newlocale(LC_CTYPE_MASK, "C.UTF-8", (locale_t)0);
        tried = 1;
    }
    return loc;
}

static int utf8_one(
    const unsigned char *text, size_t length, size_t at,
    uint32_t *point, size_t *used
) {
    unsigned char lead;
    size_t need;
    uint32_t value;
    size_t index;
    if (at >= length)
        return 0;
    lead = text[at];
    if (lead < 0x80) {
        *point = lead;
        *used = 1;
        return 1;
    }
    if ((lead & 0xE0) == 0xC0) {
        need = 2;
        value = lead & 0x1F;
        if (lead < 0xC2)
            return 0;
    } else if ((lead & 0xF0) == 0xE0) {
        need = 3;
        value = lead & 0x0F;
    } else if ((lead & 0xF8) == 0xF0) {
        need = 4;
        value = lead & 0x07;
        if (lead > 0xF4)
            return 0;
    } else {
        return 0;
    }
    if (at + need > length)
        return 0;
    for (index = 1; index < need; index++) {
        unsigned char next = text[at + index];
        if ((next & 0xC0) != 0x80)
            return 0;
        value = (value << 6) | (next & 0x3F);
    }
    if (need == 3 && (value < 0x800 || (value >= 0xD800 && value <= 0xDFFF)))
        return 0;
    if (need == 4 && (value < 0x10000 || value > 0x10FFFF))
        return 0;
    *point = value;
    *used = need;
    return 1;
}

static int keep_name_point(uint32_t point, locale_t loc) {
    if (point == '.' || point == '-' || point == ' ' || point == '_')
        return 1;
    if (loc != (locale_t)0)
        return iswalnum_l((wint_t)point, loc) != 0;
    if (point > 0x7F)
        return 0;
    return (point >= '0' && point <= '9')
        || (point >= 'A' && point <= 'Z')
        || (point >= 'a' && point <= 'z');
}

static void name_stem(
    const char *name, size_t length, size_t *stem_length, size_t *suffix_at
) {
    size_t dot = length;
    size_t index;
    for (index = 0; index < length; index++) {
        if (name[index] == '.')
            dot = index;
    }
    if (dot < length) {
        for (index = 0; index < dot; index++) {
            if (name[index] != '.') {
                *stem_length = dot;
                *suffix_at = dot;
                return;
            }
        }
    }
    *stem_length = length;
    *suffix_at = length;
}

/* D211, D382. The destination name is the cleaned stem plus the
   original ending in lowercase. The source stays the original bare name. */
static char *cleaned_bare_name(const char *name) {
    size_t length = strlen(name);
    size_t stem_length;
    size_t suffix_at;
    unsigned char *out;
    size_t used = 0;
    size_t at = 0;
    int last_space = 0;
    locale_t loc = name_locale();
    size_t start;
    size_t end;
    size_t index;
    name_stem(name, length, &stem_length, &suffix_at);
    out = malloc(length + 16);
    if (out == NULL)
        return NULL;
    while (at < stem_length) {
        uint32_t point;
        size_t bytes;
        if (!utf8_one((const unsigned char *)name, stem_length, at, &point, &bytes)) {
            at++;
            continue;
        }
        if (!keep_name_point(point, loc)) {
            at += bytes;
            continue;
        }
        if (point == ' ') {
            if (last_space) {
                at += bytes;
                continue;
            }
            last_space = 1;
        } else
            last_space = 0;
        memcpy(out + used, name + at, bytes);
        used += bytes;
        at += bytes;
    }
    start = 0;
    while (start < used && (out[start] == ' ' || out[start] == '.'))
        start++;
    end = used;
    while (end > start && (out[end - 1] == ' ' || out[end - 1] == '.'))
        end--;
    if (end == start) {
        memcpy(out, "video", 5);
        used = 5;
    } else {
        if (start > 0)
            memmove(out, out + start, end - start);
        used = end - start;
    }
    for (index = suffix_at; index < length; index++) {
        unsigned char letter = (unsigned char)name[index];
        if (letter >= 'A' && letter <= 'Z')
            letter = (unsigned char)(letter - 'A' + 'a');
        out[used++] = letter;
    }
    out[used] = '\0';
    return (char *)out;
}

static char *kept_secret_name;
static size_t kept_secret_name_length;
static char *kept_secret;
static size_t kept_secret_length;

void store_kept_line(const struct result_line *lines, size_t count) {
    const char *data = kept_file == NULL ? "" : kept_file;
    size_t length = kept_file == NULL ? 0 : kept_file_length;
    size_t cut;
    size_t index;
    char *name_copy;
    char *secret_copy;
    if (lines == NULL || count != 1 || has_nul(&lines[0]))
        reject_fixed("send mail could not read a password\n");
    if (length == 0)
        reject_fixed("send mail could not read a password\n");
    cut = length;
    if (data[length - 1] == '\n')
        cut = length - 1;
    if (cut == 0)
        reject_fixed("send mail could not read a password\n");
    for (index = 0; index < cut; index++) {
        if (data[index] == '\n' || data[index] == '\0')
            reject_fixed("send mail could not read a password\n");
    }
    name_copy = copy_c_string(lines[0].text, lines[0].length);
    secret_copy = copy_c_string(data, cut);
    if (name_copy == NULL || secret_copy == NULL)
        reject_fixed("send mail could not read a password\n");
    free(kept_secret_name);
    free(kept_secret);
    kept_secret_name = name_copy;
    kept_secret_name_length = lines[0].length;
    kept_secret = secret_copy;
    kept_secret_length = cut;
}

static int header_has_break(const struct result_line *line) {
    size_t index;
    if (line == NULL || line->text == NULL)
        return 0;
    for (index = 0; index < line->length; index++) {
        if (line->text[index] == '\r' || line->text[index] == '\n')
            return 1;
    }
    return 0;
}

static int buf_curl_quoted(struct byte_buf *buf, const char *text, size_t length) {
    size_t index;
    if (buf_char(buf, '"') != 0)
        return -1;
    for (index = 0; index < length; index++) {
        char byte = text[index];
        if ((byte == '\\' || byte == '"') && buf_char(buf, '\\') != 0)
            return -1;
        if (buf_char(buf, byte) != 0)
            return -1;
    }
    return buf_char(buf, '"');
}

#ifndef PERFORM_MAIL_TIMEOUT_SECONDS
#define PERFORM_MAIL_TIMEOUT_SECONDS 30
#endif

int send_mail(const struct result_line *lines, size_t count) {
    char directory[] = "/tmp/perform-mail-XXXXXX";
    char config_path[PATH_MAX];
    char message_path[PATH_MAX];
    struct byte_buf config;
    struct byte_buf message;
    struct byte_buf url;
    int config_fd;
    int message_fd;
    char *argv[19];
    int code = 1;
    size_t index;
    const char *sender;
    size_t sender_length;
    const char *recipient;
    size_t recipient_length;
    if (lines == NULL || count < 6) {
        reject_fixed("send mail could not read a password\n");
        return 1;
    }
    if (kept_secret == NULL || kept_secret_name == NULL
        || lines[4].length != kept_secret_name_length
        || memcmp(lines[4].text, kept_secret_name, lines[4].length) != 0
        || kept_secret_length == 0) {
        reject_fixed("send mail could not read a password\n");
        return 1;
    }
    for (index = 0; index < 4; index++) {
        if (has_nul(&lines[index])) {
            reject_fixed("send mail could not encrypt the connection\n");
            return 1;
        }
    }
    /* A line break in a header can add another header. Reject the
       sender, recipient, and subject before the message is built. */
    for (index = 1; index < 4; index++) {
        if (header_has_break(&lines[index])) {
            reject_fixed("send mail could not send the message\n");
            return 1;
        }
    }
    {
        sigset_t old_tmask;
        char *made;
        block_term_sigs(&old_tmask);
        made = mkdtemp(directory);
        if (made != NULL)
            register_active_temp_dir(ACTIVE_DIR_MAIL, AT_FDCWD, directory);
        restore_term_sigs(&old_tmask);
        if (made == NULL) {
            reject_fixed("send mail could not encrypt the connection\n");
            return 1;
        }
    }
    if (snprintf(config_path, sizeof config_path, "%s/config", directory) >= (int)sizeof config_path
        || snprintf(message_path, sizeof message_path, "%s/message", directory) >= (int)sizeof message_path) {
        remove_tree(directory);
        clear_active_temp_dir(ACTIVE_DIR_MAIL);
        reject_fixed("send mail could not encrypt the connection\n");
        return 1;
    }
    buf_init(&config);
    buf_init(&message);
    buf_init(&url);
    sender = lines[1].text == NULL ? "" : lines[1].text;
    sender_length = lines[1].length;
    recipient = lines[2].text == NULL ? "" : lines[2].text;
    recipient_length = lines[2].length;
    buf_init(&config);
    if (buf_str(&config, "user = ") != 0
        || buf_curl_quoted(&config, sender, sender_length) != 0) {
        /* The quoted value is user:password, built below if the first quote opened. */
    }
    buf_free(&config);
    buf_init(&config);
    if (buf_str(&config, "user = \"") != 0)
        goto encrypt_fail;
    for (index = 0; index < sender_length; index++) {
        char byte = sender[index];
        if ((byte == '\\' || byte == '"') && buf_char(&config, '\\') != 0)
            goto encrypt_fail;
        if (buf_char(&config, byte) != 0)
            goto encrypt_fail;
    }
    if (buf_char(&config, ':') != 0)
        goto encrypt_fail;
    for (index = 0; index < kept_secret_length; index++) {
        char byte = kept_secret[index];
        if ((byte == '\\' || byte == '"') && buf_char(&config, '\\') != 0)
            goto encrypt_fail;
        if (buf_char(&config, byte) != 0)
            goto encrypt_fail;
    }
    if (buf_str(&config, "\"\n") != 0)
        goto encrypt_fail;
    config_fd = open(config_path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    if (config_fd < 0)
        goto encrypt_fail;
    if (fchmod(config_fd, 0600) != 0
        || write_all(config_fd, config.data, config.length) != 0) {
        close(config_fd);
        goto encrypt_fail;
    }
    {
        int close_result = close(config_fd);
        config_fd = -1;
        if (close_result != 0)
            goto encrypt_fail;
    }
    buf_init(&message);
    if (buf_str(&message, "From: ") != 0
        || buf_add(&message, sender, sender_length) != 0
        || buf_str(&message, "\r\nTo: ") != 0
        || buf_add(&message, recipient, recipient_length) != 0
        || buf_str(&message, "\r\nSubject: ") != 0
        || buf_add(&message, lines[3].text, lines[3].length) != 0
        || buf_str(&message, "\r\n\r\n") != 0)
        goto encrypt_fail;
    for (index = 5; index < count; index++) {
        if (has_nul(&lines[index]) || buf_add(&message, lines[index].text, lines[index].length) != 0
            || buf_str(&message, "\r\n") != 0)
            goto encrypt_fail;
    }
    message_fd = open(message_path, O_CREAT | O_EXCL | O_WRONLY, 0600);
    if (message_fd < 0)
        goto encrypt_fail;
    if (write_all(message_fd, message.data, message.length) != 0) {
        close(message_fd);
        goto encrypt_fail;
    }
    {
        int close_result = close(message_fd);
        message_fd = -1;
        if (close_result != 0)
            goto encrypt_fail;
    }
    buf_init(&url);
    if (lines[0].length >= 7 && memcmp(lines[0].text, "smtp://", 7) == 0) {
        if (buf_add(&url, lines[0].text, lines[0].length) != 0)
            goto encrypt_fail;
    } else if (lines[0].length >= 8 && memcmp(lines[0].text, "smtps://", 8) == 0) {
        if (buf_add(&url, lines[0].text, lines[0].length) != 0)
            goto encrypt_fail;
    } else if (buf_str(&url, "smtp://") != 0
        || buf_add(&url, lines[0].text, lines[0].length) != 0) {
        goto encrypt_fail;
    }
    argv[0] = "curl";
    argv[1] = "-q";
    argv[2] = "--silent";
    argv[3] = "--ssl-reqd";
    argv[4] = "--globoff";
    argv[5] = "--url";
    argv[6] = url.data;
    argv[7] = "--mail-from";
    argv[8] = copy_c_string(sender, sender_length);
    argv[9] = "--mail-rcpt";
    argv[10] = copy_c_string(recipient, recipient_length);
    argv[11] = "--upload-file";
    argv[12] = message_path;
    argv[13] = "-K";
    argv[14] = config_path;
    argv[15] = "--connect-timeout";
    argv[16] = "10";
    argv[17] = "--max-time";
    argv[18] = "30";
    {
        char *full[20];
        int slot;
        for (slot = 0; slot < 19; slot++)
            full[slot] = argv[slot];
        full[19] = NULL;
        if (full[8] == NULL || full[10] == NULL) {
            free(full[8]);
            free(full[10]);
            goto encrypt_fail;
        }
        {
            int started = run_fetch(full, -1, NULL, NULL, &code,
                                    PERFORM_MAIL_TIMEOUT_SECONDS, NULL);
            free(full[8]);
            free(full[10]);
            if (started == -2)
                goto missing_curl;
            if (started == 0)
                member_committed = 1;
            if (started != 0 || code != 0)
                goto encrypt_fail;
        }
    }
    buf_free(&config);
    buf_free(&message);
    buf_free(&url);
    remove_tree(directory);
    clear_active_temp_dir(ACTIVE_DIR_MAIL);
    return 0;
missing_curl:
    buf_free(&config);
    buf_free(&message);
    buf_free(&url);
    remove_tree(directory);
    clear_active_temp_dir(ACTIVE_DIR_MAIL);
    return 2;
encrypt_fail:
    buf_free(&config);
    buf_free(&message);
    buf_free(&url);
    remove_tree(directory);
    clear_active_temp_dir(ACTIVE_DIR_MAIL);
    return 1;
}

