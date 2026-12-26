/* C306. One step, then the next, for a tree the exact matchers did not take.
   The plan bytes are the tree. Each step's result is the flow the next step reads.
   A step this file cannot place exits. The compiler's Python check should have
   refused that shape before a binary was written. */
#include <sys/mman.h>
static void compose_oom(void);

struct retry_err_frame {
    int err_fd;
    int saved_fd;
    struct retry_err_frame *prev;
};
static struct retry_err_frame *retry_err_top = NULL;
static pid_t retry_err_owner_pid = 0;
static int retry_err_exit_registered = 0;

static int copy_retry_err(int fd) {
    char buf[4096];
    ssize_t n;
    if (lseek(fd, 0, SEEK_SET) < 0)
        return -1;
    for (;;) {
        n = read(fd, buf, sizeof buf);
        if (n < 0 && errno == EINTR)
            continue;
        if (n <= 0)
            break;
        if (write_all(2, buf, (size_t)n) != 0)
            return -1;
    }
    return n < 0 ? -1 : 0;
}

static void flush_active_retry_err(void) {
    struct retry_err_frame *f = retry_err_top;
    if (f == NULL || getpid() != retry_err_owner_pid)
        return;
    retry_err_top = NULL;
    while (f != NULL) {
        struct retry_err_frame *prev = f->prev;
        if (dup2(f->saved_fd, 2) >= 0) {
            if (prev != NULL)
                (void)lseek(2, 0, SEEK_END);
            (void)copy_retry_err(f->err_fd);
        }
        if (f->err_fd >= 0) close(f->err_fd);
        if (f->saved_fd >= 0) close(f->saved_fd);
        f = prev;
    }
}

static int open_retry_err(void) {
    int fd = memfd_create("perform-retry-err", MFD_CLOEXEC);
    if (fd >= 0)
        return fd;
    const char *dir = getenv("TMPDIR");
    if (dir == NULL || *dir == '\0')
        dir = "/tmp";
    size_t len = strlen(dir);
    const char suffix[] = "/perform-retry-err-XXXXXX";
    char *path = malloc(len + sizeof suffix);
    if (path == NULL)
        compose_oom();
    memcpy(path, dir, len);
    memcpy(path + len, suffix, sizeof suffix);
    fd = mkostemp(path, O_CLOEXEC);
    int saved_errno = errno;
    if (fd >= 0)
        unlink(path);
    free(path);
    if (fd < 0)
        errno = saved_errno;
    return fd;
}

/* The flowing result is one tagged value. Kind travels with the bytes.
   FLOW_ABSENT is no produced result. FLOW_TEXT is produced ordinary
   bytes, including length 0. FLOW_SECONDS is produced bytes that D384
   allows format a time to read. */
enum flow_kind {
    FLOW_ABSENT = 0,
    FLOW_TEXT = 1,
    FLOW_SECONDS = 2
};

struct csv_header_ref {
    size_t refs;
    char bytes[];
};

static struct csv_header_ref *csv_header_new(const char *text, size_t len) {
    struct csv_header_ref *ref = malloc(sizeof *ref + len + 1);
    if (ref == NULL)
        compose_oom();
    ref->refs = 1;
    memcpy(ref->bytes, text, len);
    ref->bytes[len] = 0;
    return ref;
}

struct flow_value {
    char *bytes;
    size_t len;
    enum flow_kind kind;
    char *path;
    size_t path_len;
    int empty_scalar;
    int committed;
    char *display;
    size_t display_len;
    int raw_json;
    char *raw_json_bytes;
    size_t raw_json_len;
    char *csv_header;
    struct csv_header_ref *csv_header_ref;
    size_t csv_header_len;
    size_t csv_header_id;
    char *cap_groups[3];
    size_t cap_lens[3];
    int cap_present;
    char *zone;
    size_t zone_len;
    int watched_ctx;
    int quiet;
    char *watched_dir;
    size_t watched_dir_len;
    int has_members;
    char **member_items;
    size_t *member_lens;
    size_t member_count;
};

/* §G4 no_replay_active is declared in runtime/commands.inc. */
/* Workers return the replay decision even when their own error was handled. */
#define AT_ONCE_NO_REPLAY 2
#define AT_ONCE_COMMITTED_OK 4
#define AT_ONCE_COMMITTED_FAIL 5
#define AT_ONCE_TRANSPORT_EXIT 125
#define AT_ONCE_TRANSPORT_NO_REPLAY 126

static int member_no_replay_base = 0;

static void member_transport_exit(void) {
    int had_workers = has_any_tracked_worker_locked();
    int no_replay = (no_replay_active > member_no_replay_base
        || member_committed
        || had_workers);
    cleanup_children_for_fatal_exit();
    _exit(no_replay ? AT_ONCE_TRANSPORT_NO_REPLAY : AT_ONCE_TRANSPORT_EXIT);
}

static struct flow_value flow;
static struct flow_value from_saved_last;
static int from_last_active = 0;
static struct flow_value cap;
/* 1 only when THIS kept result was already written. */
static int flow_result_written;
static int flow_self_printed;
#define flow_bytes (flow.bytes)
#define flow_len (flow.len)
#define flow_path (flow.path)
#define flow_path_len (flow.path_len)
#define cap_body (cap.bytes)
#define cap_body_len (cap.len)
struct source_snap {
    int live;
    char *bytes;
    size_t len;
    char *path;
    size_t path_len;
};
/* D381. live is 1 while the last successful read is still the live file
   source. A parent step does not export a nested read when that parent
   finishes. The remembered bytes are the full file from that read. */
static struct source_snap file_source;
/* D338, amended by D341. The last in-order block that stopped keeps
   the 1-based step number in these digits. A block that finished,
   and no block yet, leave the digits empty. A later block replaces this. */
static char compose_block_digits[16];
static size_t compose_block_digits_len;
/* D383. Unhandled failures stay pending after a later success.
   live_status is a command status other than 0. live_block is an
   in-order stop. live_reject is any other rejection. orphan counts
   live failures whose reporting value was overwritten before a read. */
struct pending_snap {
    int live_status;
    int live_block;
    int live_reject;
    int orphan;
    unsigned status_gen;
    unsigned block_gen;
};
static struct pending_snap pending;
/* Status lines held while an earlier retry try is still quiet. A try
   that sticks writes them. A try that will run again drops them. D314. */
static char *status_note;
static size_t status_note_len;
/* A quiet retry keeps its final status reason until the caller reads status. */
static char *quiet_retry_reason;
static size_t quiet_retry_reason_len;
static unsigned quiet_retry_status_gen;
/* An at-once member is another process. It sends back only the status
   lines it held, and only when the parent says the try stuck. */
static int note_write_fd = -1;
static size_t note_send_from;
static char *watch_batch;
static size_t watch_batch_len;
/* The folder a path watch is listing. A move of the path joins it. */
static char *watch_folder;
/* 1 while a repeat walks the paths that changed. An inner repeat of
   another list clears this, so the path is that list's member. */
static int watch_changed_member;
/* D382. Destination the preceding move or copy wrote under a watch. */
static char *watch_moved_file;
static size_t watch_moved_file_len;
/* The page a page watch just read after a change. Later lines say the new text. */
static char *page_new_text;
static size_t page_new_text_len;
static int page_new_ready;
/* 1 while a watch runs the steps under it. A write of changed then shows. */
static int watch_write_shows;
/* C58. Inside a listen route, the request text is this request's body. */
static const char *request_body;
static size_t request_body_len;
/* 1 when a hand back ran in this capture. Separate from capture length,
   so an empty hand back is not the previous result. */
static int hand_back_happened;
/* C224. The fail message for the reply now being answered. */
static char *reply_fail_body;
static size_t reply_fail_len;
/* 1 when that body belongs to fail with a short message. A choose
   that handles the test leaves the body off the screen. Any other
   handled test still writes the reason. */
static int reply_fail_keep;
/* The step now running. A companion helper that used to exit jumps
   back here, so the catcher can hold the failure. */
static jmp_buf *compose_fail_jmp;
struct step_context;
struct step_result;
/* Current step rules for companion callbacks, which carry no context. */
static const struct step_context *active_ctx;
/* Current step outcome for helpers that carry no result argument. */
static struct step_result *active_result;
static void write_caught_fail(const struct step_context *ctx);
static void release_handled_failure(const struct step_context *ctx);
static void add_bytes(char **buf, size_t *len, const char *data, size_t count);
/* D380. A choose test keeps capture quiet, and keeps the reason
   step_failed would otherwise drop. Nested tests use a stack. */
static char *quiet_reason[64];
static size_t quiet_reason_len[64];
static int quiet_reason_depth;
static void push_quiet_reason(void);
static void stash_quiet_reason(const char *bytes, size_t len);
static size_t quiet_reason_mark(void);
static void drop_quiet_reason(size_t mark);
static void finish_choose_test_reason(int failed_test, size_t status_mark);
static void drop_status_note(size_t mark);
static const char *member_bytes;
static size_t member_len;
static int member_ready;
/* The outer line stays while a nested repeat is not over the lines. D314. */
static const char *line_bytes;
static size_t line_len;
static int line_ready;
/* D321. The line is the member until a step produces a new result. */
static int line_from_member;
/* D322. A name passes lines on. That pass is not a write. */
static int flow_named;
/* 1 at the start of a repeat pass, until a step produces a result.
   A search then reads the member, not the empty flow. */
static int pass_input;
static int compose_argc;
/* D327. The words after the program name, one path on each line. */
static char *video_files_bytes;
static size_t video_files_len;
static int video_files_ready;
/* The flow of a text field is the text. The block stays the raw JSON
   value so the next field can read it. Any step that replaces the
   result clears that mark. C256. C195. */
static int compose_field_raw;
static char **compose_argv;

/* §K2 operand tags */
#define P906_TAG_QUOTED       1
#define P906_TAG_NUMBER       2
#define P906_TAG_LAST         3
#define P906_TAG_MEMBER       4
#define P906_TAG_STORED       5
#define P906_TAG_STATUS       6
#define P906_TAG_BLOCK_FAILED 7
#define P906_TAG_FIXED        8
#define P906_TAG_DEST         9
#define P906_TAG_LABEL        10

/* §K2 roles (1..25) */
#define P906_ROLE_VALUE       1
#define P906_ROLE_PATH        2
#define P906_ROLE_WHOLE       3
#define P906_ROLE_POS         4
#define P906_ROLE_COUNT       5
#define P906_ROLE_DURATION    6
#define P906_ROLE_NAME        7
#define P906_ROLE_STORED_NAME 8
#define P906_ROLE_MARKER      9
#define P906_ROLE_EXPR        10
#define P906_ROLE_LABEL       11
#define P906_ROLE_SWITCH      12
#define P906_ROLE_MODE        13
#define P906_ROLE_ENV         14
#define P906_ROLE_SCHEDULE    15
#define P906_ROLE_SPAN        16
#define P906_ROLE_FORMAT      17
#define P906_ROLE_PATTERN     18
#define P906_ROLE_DELIM       19
#define P906_ROLE_JSON        20
#define P906_ROLE_ROW         21
#define P906_ROLE_GROUP       22
#define P906_ROLE_KEY         23
#define P906_ROLE_ZONE        24
#define P906_ROLE_DATE        25

struct cnode {
    int kind;             /* 1=operand, 2=separator, 3=step */
    uint32_t token;       /* operation id 1..75 */
    uint32_t line;
    uint32_t col;
    uint8_t op_form;
    uint32_t output_slot; /* 0 or 1..slot_count */
    int has_source;
    struct cnode *source; /* optional from operand, excluded from kids */
    uint8_t role;         /* 1..25 */
    uint8_t tag;          /* 1..10 */
    uint32_t slot;        /* 1..slot_count on tags 5 and 9 */
    uint8_t capture;      /* 0..3 (nonzero only on tags 3 and 5) */
    char *prefix;
    uint32_t prefix_len;
    uint8_t sep_label;    /* 0..3 */
    char *phrase;
    uint32_t phrase_len;
    char *text;
    uint32_t text_len;
    int quoted;
    struct cnode *kids;
    uint32_t nkids;
};

struct bytes {
    const char *data;
    size_t len;
};

struct span {
    const char *text;
    size_t length;
};

struct name_slot {
    char *name;
    size_t name_len;
    int present;
    struct flow_value val;
    char *bytes;       /* synced view of val.bytes */
    size_t bytes_len;  /* synced view of val.len */
};

/* P906 slot table: 1-indexed (name_slots[1..slot_table_count]). Slot 0 is unused sentinel. */
static struct name_slot *name_slots;
static size_t name_count;       /* equals slot_table_count + 1 when allocated */
static uint32_t slot_table_count;
static struct flow_value member_val;

struct snap {
    char *block;
    size_t block_len;
    char *file;
    size_t file_len;
    char *output;
    size_t output_len;
    char *hash;
    size_t hash_len;
    char *row;
    size_t row_len;
    unsigned long row_gen;
    char *match;
    size_t match_len;
    char *value;
    size_t value_len;
    char *page;
    size_t page_len;
    char *picture;
    size_t picture_len;
    unsigned long picture_gen;
    char *formatted;
    size_t formatted_len;
};

/* Parent rules for the step now running. A1 moved the three parent
   fields. A2 moves holding, capture, member, and search name. A3 moves
   catch depth, listen depth, and report. */
struct step_context {
    /* D339, amended. The token of the step directly above the step now
       running. 0 is the root. -1 is a value inside another step, so a
       choose used as a test or as a math side does not report to the
       step outside that value. */
    int direct_parent;
    /* 1 only while the step now running is the step a retry is retrying.
       A block nested further in does not count. C307. */
    int retry_parent;
    /* 1 only while the listen reply step itself is running. A step under
       that reply is not the reply. C223. */
    int reply_direct;
    /* How many holding scopes surround this step. A held step does not
       print its own result. */
    int holding;
    /* 1 when a hand back keeps the lines for the caller instead of
       writing them. */
    int capture;
    /* 1 while this process is an at-once member. */
    int member;
    /* 1 while a search is running the name steps under it. */
    int search_name;
    /* C53. A failure inside do several in order, or inside retry, is
       caught. The process exits 1 only when nothing is catching that
       failure. Each in-order block, each retry of a step that is not
       itself a command, each choose test, and each listen reply adds
       one. Sixty-four is the limit. */
    int catch_depth;
    /* How many listen replies are on the stack. A fail inside one is
       the HTTP body, not a line on standard error. C224. */
    int listen_depth;
    /* 1 when this step may write a failure reason. A choose test and
       an earlier retry try set 0. */
    int report;
};

/* Outcome of the step now running. A4 moves retry exhaustion and kind.
   A5 moves the finished-command pair and the block stop pointer.
   A6 moves failed, order failure, and stop.
   A7 moves output ownership and failed-command origin.
   A8 moves generation-tagged builtin read evidence. */
struct step_result {
    /* D314. The step that just failed is an exhausted retry. A repeat
       and an at-once member do not treat that as a rejected pass. */
    int retry_exhausted;
    /* 1 status, 2 block, 3 reject. Set when a retry exhausts. */
    int retry_kind;
    /* D339. The command that just finished had a status other than 0.
       A choose reads this after its path. The next step clears it. */
    int command_failed;
    const struct cnode *failed_command;
    /* The command a block just stopped on, when its status was not 0.
       The block or the retry writes the reason, then clears this. D311. */
    const struct cnode *status_stop_step;
    int failed;
    /* The failure that escaped an in-order block. A choose around that
       block is not the block, and a later step in the same path still runs.
       The block sets this. A caught block clears it. */
    int order_failed;
    int stopped;
    /* 1 only when THIS invocation produced its own bytes. */
    int kept_own_output;
    /* 1 when the flow is the output of a command that failed as the last
       step of its path. A choose around that command is not the command,
       and the output is still written. A retry calls the command on its
       own and does not set this. */
    int from_failed_command;
    /* D383. A generation is the pending counter at the read. Zero is valid. */
    int status_read;
    unsigned status_read_gen;
    int block_read;
    unsigned block_read_gen;
};

static struct step_result run_step(const struct cnode *step, int last,
                                   const struct step_context *ctx,
                                   const struct step_result *prior);
static void run_guarded(const struct cnode *step, int last,
                        const struct step_context *ctx,
                        struct step_result *out);
static size_t repeat_members(const struct cnode *step, struct flow_value **out, uint32_t *step_at);

/* Run one child with this parent. The caller's context stays unchanged. */
static struct step_result run_under(struct step_context ctx, int parent,
                                    const struct cnode *step, int last,
                                    const struct step_result *prior) {
    ctx.direct_parent = parent;
    return run_step(step, last, &ctx, prior);
}

static void compose_oom(void) {
    static const char reason[] = "the program ran out of memory\n";
    flush_active_retry_err();
    write_all(2, reason, sizeof reason - 1);
    if (perform_member_fatal_exit_cb != NULL)
        perform_member_fatal_exit_cb();
    exit(1);
}

static void compose_bad_plan(void) {
    static const char reason[] = "invalid Perform plan\n";
    flush_active_retry_err();
    write_all(2, reason, sizeof reason - 1);
    exit(1);
}

static void report_line(const char *prefix, const char *text, size_t len) {
    /* One write. Two members share this stream, and split writes tear
       the line. The bytes stay the prefix, the text, and a newline. */
    size_t plen;
    char *buf;
    if (text == NULL)
        len = 0;
    plen = strlen(prefix);
    buf = malloc(plen + len + 1);
    if (buf == NULL)
        compose_oom();
    memcpy(buf, prefix, plen);
    if (len > 0)
        memcpy(buf + plen, text, len);
    buf[plen + len] = '\n';
    if (active_ctx != NULL && !active_ctx->report) {
        stash_quiet_reason(buf, plen + len + 1);
        free(buf);
        return;
    }
    write_all(2, buf, plen + len + 1);
    free(buf);
}

static void compose_refuse(const struct cnode *step) {
    char prefix[64];
    int wrote = snprintf(
        prefix, sizeof prefix, "line %u: this step could not run ",
        step == NULL ? 0u : step->line
    );
    if (wrote < 0)
        wrote = 0;
    write_all(2, prefix, (size_t)wrote);
    if (step != NULL && step->phrase != NULL && step->phrase_len > 0)
        write_all(2, step->phrase, step->phrase_len);
    write_all(2, "\n", 1);
    exit(1);
}

static void mark_step_failed(void) {
    if (active_result != NULL)
        active_result->failed = 1;
}

/* A step whose own rule rejects it. An in-order block, a retry, or a
   listen reply contains it, because those steps are catchers. A choose
   is a branch. It does not contain the rejection, so wrapping the step
   in choose yes does not change what the program does. Nothing else
   holding it ends the process. D347. */
static void step_rejected(void) {
    if (active_ctx != NULL && active_ctx->catch_depth > 0) {
        mark_step_failed();
        return;
    }
    exit(1);
}

/* One runtime failure. The bytes are the reason. A quiet earlier try
   drops the line. Inside a listen the line is the 500 body and stays
   off standard error. A nested block prints that body later. Anywhere
   else the line goes to standard error. Then a catcher holds it, or
   the process exits. leave is for a companion helper that cannot
   return: the jump goes back to the step. */
static void step_failed(const char *bytes, size_t len, int leave) {
    int catch_depth = active_ctx == NULL ? 0 : active_ctx->catch_depth;
    int listen_depth = active_ctx == NULL ? 0 : active_ctx->listen_depth;
    int report = active_ctx == NULL ? 1 : active_ctx->report;
    int contained = catch_depth > 0 || listen_depth > 0;
    reply_fail_keep = 0;
    if (bytes == NULL)
        len = 0;
    if (!report) {
        /* D380. Capture stays quiet, but a choose test keeps the reason.
           A quiet retry is not a choose test. Ordinary reasons then wait
           in the status note until the try that sticks. */
        if (quiet_reason_depth > 0)
            stash_quiet_reason(bytes, len);
        else if (bytes != NULL && len > 0)
            add_bytes(&status_note, &status_note_len, bytes, len);
        free(reply_fail_body);
        reply_fail_body = NULL;
        reply_fail_len = 0;
        if (contained)
            mark_step_failed();
        else
            exit(1);
        if (leave && compose_fail_jmp != NULL)
            longjmp(*compose_fail_jmp, 1);
        return;
    }
    if (listen_depth > 0) {
        size_t body_len = len;
        char *copy;
        free(reply_fail_body);
        reply_fail_body = NULL;
        reply_fail_len = 0;
        copy = malloc(body_len + 1);
        if (copy == NULL)
            compose_oom();
        if (body_len > 0)
            memcpy(copy, bytes, body_len);
        copy[body_len] = '\0';
        reply_fail_body = copy;
        reply_fail_len = body_len;
        mark_step_failed();
        if (leave && compose_fail_jmp != NULL)
            longjmp(*compose_fail_jmp, 1);
        return;
    }
    if (len > 0 && write_all(2, bytes, len) != 0) {
        if (active_ctx != NULL && active_ctx->member)
            member_transport_exit();
    }
    if (!contained)
        exit(1);
    mark_step_failed();
    if (leave && compose_fail_jmp != NULL)
        longjmp(*compose_fail_jmp, 1);
}

static void fail_step(const char *prefix, const char *text, size_t len) {
    size_t plen;
    char *buf;
    if (prefix == NULL)
        prefix = "";
    if (text == NULL)
        len = 0;
    plen = strlen(prefix);
    buf = malloc(plen + len + 2);
    if (buf == NULL)
        compose_oom();
    memcpy(buf, prefix, plen);
    if (len > 0)
        memcpy(buf + plen, text, len);
    buf[plen + len] = '\n';
    buf[plen + len + 1] = '\0';
    step_failed(buf, plen + len + 1, 0);
    free(buf);
}

static void composer_fail_hold(const char *bytes, size_t len) {
    step_failed(bytes, len, 0);
}

static void composer_fail_unwind(const char *bytes, size_t len) {
    /* Record only. The companion frees its buffer, then jumps. */
    step_failed(bytes, len, 0);
}

static struct result_line *active_unwind_lines;
static size_t active_unwind_count;
static void free_collected(struct result_line *lines, size_t count);

static void composer_unwind_jump(void) {
    int catch_depth = active_ctx == NULL ? 0 : active_ctx->catch_depth;
    int listen_depth = active_ctx == NULL ? 0 : active_ctx->listen_depth;
    if ((catch_depth > 0 || listen_depth > 0)
        && compose_fail_jmp != NULL) {
        if (active_unwind_lines != NULL) {
            struct result_line *to_free = active_unwind_lines;
            size_t to_free_count = active_unwind_count;
            active_unwind_lines = NULL;
            active_unwind_count = 0;
            free_collected(to_free, to_free_count);
        }
        longjmp(*compose_fail_jmp, 1);
    }
}

/* Copy the rules and add one catcher. The caller keeps its own depth. */
static struct step_context catcher_copy(struct step_context ctx) {
    if (ctx.catch_depth >= 64)
        compose_oom();
    ctx.catch_depth++;
    return ctx;
}

static void note_status_replaced(void) {
    if (quiet_retry_reason != NULL) {
        if (pending.live_status && pending.status_gen == quiet_retry_status_gen)
            write_all(2, quiet_retry_reason, quiet_retry_reason_len);
        free(quiet_retry_reason);
        quiet_retry_reason = NULL;
        quiet_retry_reason_len = 0;
    }
    pending.status_gen++;
    if (pending.live_status) {
        pending.live_status = 0;
        pending.orphan++;
    }
}

static void record_live_status(void) {
    pending.live_status = 1;
}

static void record_live_block(void) {
    pending.live_block = 1;
}

static void record_live_reject(void) {
    pending.live_reject = 1;
}

static void record_retry_kind(int kind) {
    if (kind == 1)
        record_live_status();
    else if (kind == 2)
        record_live_block();
    else if (kind == 3)
        record_live_reject();
}

static void adopt_retry(struct step_result *out, struct step_result got) {
    if (out == NULL)
        return;
    out->retry_exhausted = got.retry_exhausted;
    out->retry_kind = got.retry_kind;
    out->command_failed = got.command_failed;
    out->failed_command = got.failed_command;
    out->status_stop_step = got.status_stop_step;
    out->failed = got.failed;
    out->order_failed = got.order_failed;
    out->stopped = got.stopped;
    out->kept_own_output = got.kept_own_output;
    out->from_failed_command = got.from_failed_command;
}

/* Latest read wins for each built-in, even if that generation no longer matches. */
static void merge_reads(struct step_result *dst, const struct step_result *src) {
    if (dst == NULL || src == NULL)
        return;
    if (src->status_read) {
        dst->status_read = 1;
        dst->status_read_gen = src->status_read_gen;
    }
    if (src->block_read) {
        dst->block_read = 1;
        dst->block_read_gen = src->block_read_gen;
    }
}

static void adopt_child(struct step_result *out, struct step_result got) {
    adopt_retry(out, got);
    merge_reads(out, &got);
}

static void note_status_read(void) {
    if (active_result == NULL)
        return;
    active_result->status_read = 1;
    active_result->status_read_gen = pending.status_gen;
}

static void note_block_read(void) {
    if (active_result == NULL)
        return;
    active_result->block_read = 1;
    active_result->block_read_gen = pending.block_gen;
}

static int pending_unhandled(void) {
    return pending.live_status || pending.live_block
        || pending.live_reject || pending.orphan;
}

static void snapshot_pending(struct pending_snap *snap) {
    *snap = pending;
}

static void restore_pending(const struct pending_snap *snap) {
    pending.live_reject = snap->live_reject;
    pending.orphan = snap->orphan;
    if (snap->live_status) {
        if (pending.status_gen != snap->status_gen) {
            pending.live_status = 0;
            pending.orphan++;
        } else {
            pending.live_status = 1;
        }
    } else {
        pending.live_status = 0;
    }
    if (snap->live_block) {
        if (pending.block_gen != snap->block_gen) {
            pending.live_block = 0;
            pending.orphan++;
        } else {
            pending.live_block = 1;
        }
    } else {
        pending.live_block = 0;
    }
}

/* D383, Claude amendment. Defer only when the failure still has to
   reach the enclosing retry or the direct choose test. Compare, math,
   and change-a-time operands keep parent -1, so a block used as that
   operand is recorded. */
static int failure_propagates(const struct step_context *ctx) {
    if (ctx->retry_parent)
        return 1;
    if (ctx->direct_parent == -2)
        return 1;
    return 0;
}

static int retry_failure_deferred(const struct step_context *ctx) {
    if (failure_propagates(ctx))
        return 1;
    if (ctx->direct_parent == 31 || ctx->direct_parent == 1
        || ctx->direct_parent == 21)
        return 1;
    return 0;
}

static int block_failure_deferred(const struct step_context *ctx) {
    return failure_propagates(ctx);
}

static void clear_flow_path(void) {
    free(flow_path);
    flow_path = NULL;
    flow_path_len = 0;
}

static char *dup_buf_owned(const char *src, size_t len) {
    char *copy = malloc(len + 1);
    if (copy == NULL)
        compose_oom();
    if (len > 0 && src != NULL)
        memcpy(copy, src, len);
    copy[len] = '\0';
    return copy;
}

static void flow_free(struct flow_value *value) {
    size_t i;
    if (value == NULL)
        return;
    free(value->bytes);
    free(value->display);
    free(value->path);
    free(value->raw_json_bytes);
    if (value->csv_header_ref != NULL) {
        if (--value->csv_header_ref->refs == 0)
            free(value->csv_header_ref);
    } else {
        free(value->csv_header);
    }
    for (i = 0; i < 3; i++)
        free(value->cap_groups[i]);
    free(value->zone);
    free(value->watched_dir);
    if (value->member_items != NULL) {
        for (i = 0; i < value->member_count; i++)
            free(value->member_items[i]);
        free(value->member_items);
    }
    free(value->member_lens);
    memset(value, 0, sizeof *value);
    value->kind = FLOW_ABSENT;
}

static void flow_copy_into(struct flow_value *dst, const struct flow_value *src) {
    size_t i;
    flow_free(dst);
    if (src == NULL)
        return;
    dst->kind = src->kind;
    dst->len = src->len;
    dst->path_len = src->path_len;
    dst->empty_scalar = src->empty_scalar;
    dst->committed = src->committed;
    if (src->display) {
        dst->display = dup_buf_owned(src->display, src->display_len);
        dst->display_len = src->display_len;
    }
    dst->raw_json = src->raw_json;
    dst->raw_json_len = src->raw_json_len;
    dst->csv_header_len = src->csv_header_len;
    dst->csv_header_id = src->csv_header_id;
    dst->cap_present = src->cap_present;
    dst->zone_len = src->zone_len;
    dst->watched_ctx = src->watched_ctx;
    dst->quiet = src->quiet;
    dst->watched_dir_len = src->watched_dir_len;
    dst->has_members = src->has_members;
    dst->member_count = src->member_count;
    if (src->bytes != NULL || src->kind != FLOW_ABSENT)
        dst->bytes = dup_buf_owned(src->bytes, src->len);
    if (src->path != NULL)
        dst->path = dup_buf_owned(src->path, src->path_len);
    if (src->raw_json_bytes != NULL)
        dst->raw_json_bytes = dup_buf_owned(src->raw_json_bytes, src->raw_json_len);
    if (src->csv_header_ref != NULL) {
        dst->csv_header_ref = src->csv_header_ref;
        dst->csv_header_ref->refs++;
        dst->csv_header = dst->csv_header_ref->bytes;
    } else if (src->csv_header != NULL) {
        dst->csv_header_ref = csv_header_new(src->csv_header, src->csv_header_len);
        dst->csv_header = dst->csv_header_ref->bytes;
    }
    for (i = 0; i < 3; i++) {
        dst->cap_lens[i] = src->cap_lens[i];
        if (src->cap_groups[i] != NULL)
            dst->cap_groups[i] = dup_buf_owned(src->cap_groups[i], src->cap_lens[i]);
    }
    if (src->zone != NULL)
        dst->zone = dup_buf_owned(src->zone, src->zone_len);
    if (src->watched_dir != NULL)
        dst->watched_dir = dup_buf_owned(src->watched_dir, src->watched_dir_len);
    if (src->has_members && src->member_count > 0 && src->member_items != NULL) {
        dst->member_items = calloc(src->member_count, sizeof *dst->member_items);
        dst->member_lens = calloc(src->member_count, sizeof *dst->member_lens);
        if (dst->member_items == NULL || dst->member_lens == NULL)
            compose_oom();
        for (i = 0; i < src->member_count; i++) {
            dst->member_lens[i] = src->member_lens[i];
            dst->member_items[i] = dup_buf_owned(src->member_items[i], src->member_lens[i]);
        }
    }
}

static struct flow_value flow_save(void) {
    struct flow_value saved;
    memset(&saved, 0, sizeof saved);
    flow_copy_into(&saved, &flow);
    return saved;
}

static void flow_restore(struct flow_value *saved) {
    if (saved == NULL)
        return;
    flow_free(&flow);
    flow = *saved;
    memset(saved, 0, sizeof *saved);
}

static void flow_take(char *next, size_t len, enum flow_kind kind) {
    flow_free(&flow);
    flow.bytes = next;
    flow.len = len;
    flow.kind = kind == FLOW_ABSENT ? FLOW_TEXT : kind;
    if (active_result != NULL)
        active_result->kept_own_output = 1;
    flow_result_written = 0;
    flow_self_printed = 0;
    /* A new result is not the previous field's raw value, and it did
       not come from the file the previous read named. C256. C195.
       D321. It also replaces the member meaning of the line.
       D322. A later result is a write again. */
    compose_field_raw = 0;
    line_from_member = 0;
    flow_named = 0;
    pass_input = 0;
    clear_flow_path();
}

static void flow_produce(const char *data, size_t len, enum flow_kind kind) {
    flow_take(dup_buf_owned(data, len), len, kind);
}

static void flow_produce_seconds(const char *data, size_t len) {
    flow_produce(data, len, FLOW_SECONDS);

}

static void flow_produce_empty(void) {
    flow_produce("", 0, FLOW_TEXT);
}

static void flow_drop_failed(struct step_result *out) {
    flow_free(&flow);
    if (out != NULL)
        out->kept_own_output = 0;
    flow_result_written = 0;
    compose_field_raw = 0;
}

static int flow_is_seconds(void) {
    return flow.kind == FLOW_SECONDS;
}

static const char *flow_text(size_t *len) {
    if (flow.kind == FLOW_ABSENT || flow.bytes == NULL) {
        if (len != NULL)
            *len = 0;
        return "";
    }
    if (len != NULL)
        *len = flow.len;
    return flow.bytes;
}

static void set_flow(const char *data, size_t len) {
    flow_produce(data, len, FLOW_TEXT);
}

static void clear_flow(void) {
    flow_produce_empty();
}

/* C192. The phrase is the bytes that step kept. Until that step runs,
   the letters on the page stay the letters. */
struct flow_phrase_slot {
    const char *name;
    char *bytes;
    size_t len;
    int set;
};

static struct flow_phrase_slot flow_phrase_slots[] = {
    { "the sorted lines", NULL, 0, 0 },
    { "the kept lines", NULL, 0, 0 },
    { "the remaining lines", NULL, 0, 0 },
    { "the column", NULL, 0, 0 },
    { "the groups", NULL, 0, 0 },
    { "the number", NULL, 0, 0 },
    { "the time", NULL, 0, 0 },
    { "the token", NULL, 0, 0 },
    { "each file that was found", NULL, 0, 0 },
    { "the rows", NULL, 0, 0 },
    { "each row", NULL, 0, 0 },
    { "matching lines", NULL, 0, 0 },
};

static void remember_flow(const char *name) {
    (void)name;
}

static void add_bytes(char **buf, size_t *len, const char *data, size_t count) {
    char *next;
    if (count > (size_t)-1 - *len - 1)
        compose_oom();
    next = realloc(*buf, *len + count + 1);
    if (next == NULL)
        compose_oom();
    if (count > 0 && data != NULL)
        memcpy(next + *len, data, count);
    *len += count;
    next[*len] = '\0';
    *buf = next;
}

static void push_quiet_reason(void) {
    if (quiet_reason_depth >= 64)
        compose_oom();
    quiet_reason[quiet_reason_depth] = NULL;
    quiet_reason_len[quiet_reason_depth] = 0;
    quiet_reason_depth++;
}

static void stash_quiet_reason(const char *bytes, size_t len) {
    if (quiet_reason_depth <= 0 || bytes == NULL || len == 0)
        return;
    add_bytes(
        &quiet_reason[quiet_reason_depth - 1],
        &quiet_reason_len[quiet_reason_depth - 1],
        bytes,
        len
    );
}

static size_t quiet_reason_mark(void) {
    if (quiet_reason_depth <= 0)
        return 0;
    return quiet_reason_len[quiet_reason_depth - 1];
}

static void drop_quiet_reason(size_t mark) {
    if (quiet_reason_depth <= 0)
        return;
    if (mark > quiet_reason_len[quiet_reason_depth - 1])
        mark = quiet_reason_len[quiet_reason_depth - 1];
    quiet_reason_len[quiet_reason_depth - 1] = mark;
    if (mark == 0) {
        free(quiet_reason[quiet_reason_depth - 1]);
        quiet_reason[quiet_reason_depth - 1] = NULL;
    }
}

/* After the test, write the kept reason when this try may speak.
   A quiet outer try keeps it for the retry. A nested test hands it
   to the outer test. An ordinary miss writes only a nested rejection
   that a choose inside the test already handled. */
static void finish_choose_test_reason(int failed_test, size_t status_mark) {
    char *bytes;
    size_t len;
    if (status_note != NULL && status_note_len > status_mark) {
        if (failed_test) {
            stash_quiet_reason(
                status_note + status_mark, status_note_len - status_mark
            );
            drop_status_note(status_mark);
        } else if (active_ctx == NULL || active_ctx->report) {
            if (write_all(2, status_note + status_mark,
                          status_note_len - status_mark) != 0) {
                if (active_ctx != NULL && active_ctx->member)
                    member_transport_exit();
            }
            drop_status_note(status_mark);
        }
    }
    if (quiet_reason_depth <= 0)
        return;
    bytes = quiet_reason[quiet_reason_depth - 1];
    len = quiet_reason_len[quiet_reason_depth - 1];
    if (len > 0 && bytes != NULL) {
        if (active_ctx == NULL || active_ctx->report) {
            if (write_all(2, bytes, len) != 0) {
                if (active_ctx != NULL && active_ctx->member)
                    member_transport_exit();
            }
        } else if (quiet_reason_depth > 1) {
            quiet_reason_depth--;
            stash_quiet_reason(bytes, len);
            quiet_reason_depth++;
        } else {
            add_bytes(&status_note, &status_note_len, bytes, len);
        }
    }
    free(quiet_reason[quiet_reason_depth - 1]);
    quiet_reason[quiet_reason_depth - 1] = NULL;
    quiet_reason_len[quiet_reason_depth - 1] = 0;
    quiet_reason_depth--;
}

static void discard_choose_test_reason(size_t status_mark) {
    drop_status_note(status_mark);
    if (quiet_reason_depth <= 0)
        return;
    free(quiet_reason[quiet_reason_depth - 1]);
    quiet_reason[quiet_reason_depth - 1] = NULL;
    quiet_reason_len[quiet_reason_depth - 1] = 0;
    quiet_reason_depth--;
}

static void slot_snapshot_all(int **present_out, struct flow_value **vals_out) {
    uint32_t i;
    int *pres;
    struct flow_value *vals;
    if (slot_table_count == 0) {
        *present_out = NULL;
        *vals_out = NULL;
        return;
    }
    pres = calloc((size_t)slot_table_count + 1, sizeof *pres);
    vals = calloc((size_t)slot_table_count + 1, sizeof *vals);
    if (pres == NULL || vals == NULL)
        compose_oom();
    for (i = 1; i <= slot_table_count; i++) {
        pres[i] = name_slots[i].present;
        if (name_slots[i].present)
            flow_copy_into(&vals[i], &name_slots[i].val);
    }
    *present_out = pres;
    *vals_out = vals;
}

static void slot_restore_all(int *pres, struct flow_value *vals) {
    uint32_t i;
    if (pres == NULL || vals == NULL)
        return;
    for (i = 1; i <= slot_table_count; i++) {
        flow_free(&name_slots[i].val);
        name_slots[i].present = pres[i];
        if (pres[i])
            name_slots[i].val = vals[i];
        else
            flow_free(&vals[i]);
        name_slots[i].bytes = pres[i] ? name_slots[i].val.bytes : NULL;
        name_slots[i].bytes_len = pres[i] ? name_slots[i].val.len : 0;
        memset(&vals[i], 0, sizeof vals[i]);
    }
    free(pres);
    free(vals);
}

static uint8_t *slot_save_presence(void) {
    uint32_t i;
    uint8_t *p;
    if (slot_table_count == 0)
        return NULL;
    p = calloc((size_t)slot_table_count + 1, 1);
    if (p == NULL)
        compose_oom();
    for (i = 1; i <= slot_table_count; i++)
        p[i] = (uint8_t)(name_slots[i].present ? 1 : 0);
    return p;
}

static void slot_clear_new_locals(uint8_t *was_present) {
    uint32_t i;
    if (was_present == NULL)
        return;
    for (i = 1; i <= slot_table_count; i++) {
        if (!was_present[i] && name_slots[i].present) {
            flow_free(&name_slots[i].val);
            name_slots[i].present = 0;
            name_slots[i].bytes = NULL;
            name_slots[i].bytes_len = 0;
        }
    }
    free(was_present);
}

static void slot_set_value(uint32_t slot, const struct flow_value *src) {
    if (slot == 0 || slot > slot_table_count || name_slots == NULL)
        compose_bad_plan();
    flow_copy_into(&name_slots[slot].val, src);
    if (name_slots[slot].val.kind == FLOW_ABSENT) {
        name_slots[slot].val.kind = FLOW_TEXT;
        if (name_slots[slot].val.bytes == NULL)
            name_slots[slot].val.bytes = dup_buf_owned("", 0);
        name_slots[slot].val.len = 0;
    }
    name_slots[slot].present = 1;
    name_slots[slot].bytes = name_slots[slot].val.bytes;
    name_slots[slot].bytes_len = name_slots[slot].val.len;
}

static void slot_set_bytes(uint32_t slot, const char *data, size_t blen) {
    struct flow_value v;
    memset(&v, 0, sizeof v);
    v.kind = FLOW_TEXT;
    v.bytes = dup_buf_owned(data == NULL ? "" : data, blen);
    v.len = blen;
    slot_set_value(slot, &v);
    flow_free(&v);
}

static void slot_append_bytes(uint32_t slot, const char *data, size_t blen) {
    size_t old;
    size_t gap = 0;
    char *joined;
    if (slot == 0 || slot > slot_table_count || name_slots == NULL)
        compose_bad_plan();
    if (!name_slots[slot].present) {
        slot_set_bytes(slot, data, blen);
        return;
    }
    if (blen == 0)
        return;
    old = name_slots[slot].val.len;
    if (old > 0 && name_slots[slot].val.bytes != NULL
        && name_slots[slot].val.bytes[old - 1] != '\n')
        gap = 1;
    joined = malloc(old + gap + blen + 1);
    if (joined == NULL)
        compose_oom();
    if (old > 0 && name_slots[slot].val.bytes != NULL)
        memcpy(joined, name_slots[slot].val.bytes, old);
    if (gap)
        joined[old] = '\n';
    if (blen > 0 && data != NULL)
        memcpy(joined + old + gap, data, blen);
    joined[old + gap + blen] = '\0';
    flow_free(&name_slots[slot].val);
    name_slots[slot].val.kind = FLOW_TEXT;
    name_slots[slot].val.bytes = joined;
    name_slots[slot].val.len = old + gap + blen;
    name_slots[slot].present = 1;
    name_slots[slot].bytes = joined;
    name_slots[slot].bytes_len = old + gap + blen;
}

static void slot_append_value(uint32_t slot, const struct flow_value *src) {
    if (slot == 0 || slot > slot_table_count || name_slots == NULL)
        compose_bad_plan();
    if (!name_slots[slot].present) {
        slot_set_value(slot, src);
        return;
    }
    if (src->len == 0)
        return;
    if (name_slots[slot].val.len == 0) {
        slot_set_value(slot, src);
        return;
    }
    slot_append_bytes(slot, src->bytes == NULL ? "" : src->bytes, src->len);
}

static void remember(const char *name, size_t nlen, const char *data, size_t blen) {
    size_t index;
    for (index = 1; index < name_count; index++) {
        if (name_slots[index].name_len == nlen
            && memcmp(name_slots[index].name, name, nlen) == 0) {
            slot_set_bytes((uint32_t)index, data, blen);
            return;
        }
    }
}

static void remember_another(const char *name, size_t nlen, const char *data, size_t blen) {
    size_t index;
    for (index = 1; index < name_count; index++) {
        if (name_slots[index].name_len == nlen
            && memcmp(name_slots[index].name, name, nlen) == 0) {
            slot_append_bytes((uint32_t)index, data, blen);
            return;
        }
    }
}

static int stored_name(const char *name, size_t nlen, struct bytes *out);

static int kid_bare_word(const struct cnode *kid, const char *word) {
    struct bytes ignored;
    (void)ignored;
    if (kid == NULL || kid->kind != 1 || kid->tag != P906_TAG_FIXED)
        return 0;
    return (kid->text != NULL && same_word(kid->text, kid->text_len, word));
}

static void clear_choose_builtin_reads(
    const struct cnode *step, const struct step_result *reads
) {
    if (reads == NULL)
        return;
    if (step->kids[0].kind == 1) {
        if (step->kids[0].tag == P906_TAG_STATUS
            && reads->status_read && reads->status_read_gen == pending.status_gen)
            pending.live_status = 0;
        if (step->kids[0].tag == P906_TAG_BLOCK_FAILED
            && reads->block_read && reads->block_read_gen == pending.block_gen)
            pending.live_block = 0;
        return;
    }
    if (step->kids[0].kind == 3 && step->kids[0].token == 5) {
        if (reads->status_read && reads->status_read_gen == pending.status_gen)
            pending.live_status = 0;
        if (reads->block_read && reads->block_read_gen == pending.block_gen)
            pending.live_block = 0;
    }
}

static int stored_name(const char *name, size_t nlen, struct bytes *out) {
    size_t index;
    for (index = 1; index < name_count; index++) {
        if (!name_slots[index].present)
            continue;
        if (name_slots[index].name_len == nlen
            && memcmp(name_slots[index].name, name, nlen) == 0) {
            out->data = name_slots[index].bytes == NULL
                ? "" : name_slots[index].bytes;
            out->len = name_slots[index].bytes_len;
            return 1;
        }
    }
    return 0;
}

static void load_video_files(void) {
    int index;
    if (video_files_ready)
        return;
    video_files_ready = 1;
    if (compose_argv == NULL)
        return;
    for (index = 1; index < compose_argc; index++) {
        const char *word = compose_argv[index];
        size_t nlen = word == NULL ? 0 : strlen(word);
        add_bytes(&video_files_bytes, &video_files_len, word == NULL ? "" : word, nlen);
        add_bytes(&video_files_bytes, &video_files_len, "\n", 1);
    }
}

/* no_newline means do not add a line break. real means a name or a phrase,
   not the letters on the page. Choose reads real. Writing reads no_newline. */
static void set_real(int *real) {
    if (real != NULL)
        *real = 1;
}

static int resolve_text(
    const char *text, size_t len, struct bytes *out, int *no_newline, int *real
) {
    size_t index;
    *no_newline = 0;
    if (real != NULL)
        *real = 0;
    out->data = "";
    out->len = 0;
    for (index = 0; index < name_count; index++) {
        if (name_slots[index].name_len == len
            && (len == 0 || memcmp(name_slots[index].name, text, len) == 0)) {
            out->data = name_slots[index].bytes == NULL ? "" : name_slots[index].bytes;
            out->len = name_slots[index].bytes_len;
            /* C266. No stored lines write nothing. An empty name is not a blank line. */
            if (out->len == 0)
                *no_newline = 1;
            set_real(real);
            return 0;
        }
    }
    /* A later line is `the value of` plus one spelling of a switch. */
    if (len >= sizeof "the value of " - 1
        && text != NULL
        && memcmp(text, "the value of ", sizeof "the value of " - 1) == 0) {
        const char *spelling = text + (sizeof "the value of " - 1);
        size_t spelling_len = len - (sizeof "the value of " - 1);
        const char *value = "";
        size_t value_len = 0;
        if (argument_value(spelling, spelling_len, &value, &value_len)) {
            out->data = value;
            out->len = value_len;
            *no_newline = value_len == 0
                || (value != NULL && value[value_len - 1] == '\n');
            set_real(real);
            return 0;
        }
    }
    /* The phrase is the lines search stored under the name the failure.
       A stored name of these exact letters already won above. When that
       name was never stored, the letters stay the letters on the page. */
    if (same_word(text, len, "the failing lines")
        || same_word(text, len, "the file named in the failure")) {
        struct bytes held;
        if (stored_name("the failure", sizeof "the failure" - 1, &held)) {
            out->data = held.data;
            out->len = held.len;
            if (out->len == 0)
                *no_newline = 1;
            set_real(real);
            return 0;
        }
    }
    if (same_word(text, len, "command status")) {
        out->data = kept_status;
        out->len = strlen(kept_status);
        note_status_read();
        set_real(real);
        return 0;
    }
    /* D341. A stored name of these letters already won above. The value
       is the step number when the last in-order block stopped, and no
       bytes when that block finished or no block has run. */
    if (same_word(text, len, "block failed")) {
        if (compose_block_digits_len > 0) {
            out->data = compose_block_digits;
            out->len = compose_block_digits_len;
        } else {
            out->data = "";
            out->len = 0;
            *no_newline = 1;
        }
        note_block_read();
        set_real(real);
        return 0;
    }
    if (request_body != NULL && same_word(text, len, "the request text")) {
        /* C58. The phrase has this meaning only while a request is answered.
           A stored name of these letters already won above. */
        out->data = request_body;
        out->len = request_body_len;
        *no_newline = 1;
        set_real(real);
        return 0;
    }
    if (same_word(text, len, "the paths that changed")) {
        /* C307. The watch batch stays, even after a child replaces the flow. */
        out->data = watch_batch == NULL ? "" : watch_batch;
        out->len = watch_batch_len;
        *no_newline = 1;
        set_real(real);
        return 0;
    }
    if (page_new_ready && same_word(text, len, "the new text")) {
        /* The page stays, even after a write clears the ordinary result. */
        out->data = page_new_text == NULL ? "" : page_new_text;
        out->len = page_new_text_len;
        *no_newline = out->len == 0
            || (out->data != NULL && out->data[out->len - 1] == '\n');
        set_real(real);
        return 0;
    }
    /* D309. The cleared flow must not win over the current line.
       D314. A nested repeat that is not over the lines leaves this.
       D321. A step that produced a new result wins over the member. */
    if (line_ready && line_from_member && same_word(text, len, "the line")) {
        out->data = line_bytes == NULL ? "" : line_bytes;
        out->len = line_len;
        set_real(real);
        return 0;
    }
    if (same_word(text, len, "the text") || same_word(text, len, "the line")
        || same_word(text, len, "the lines") || same_word(text, len, "the results")) {
        /* A written line is followed by a line break. A result that
           already ends in one does not gain a second. Empty writes nothing. */
        out->data = flow_text(&out->len);
        *no_newline = out->len == 0
            || (out->data != NULL && out->data[out->len - 1] == '\n');
        set_real(real);
        return 0;
    }
    if (member_ready
        && (same_word(text, len, "the file") || same_word(text, len, "the row")
            || same_word(text, len, "the path"))) {
        out->data = member_bytes == NULL ? "" : member_bytes;
        out->len = member_len;
        set_real(real);
        return 0;
    }
    if (kept_match != NULL && same_word(text, len, "the match")) {
        out->data = kept_match;
        out->len = kept_match_length;
    } else if (kept_first != NULL && same_word(text, len, "the first part")) {
        out->data = kept_first;
        out->len = kept_first_length;
    } else if (kept_second != NULL && same_word(text, len, "the second part")) {
        out->data = kept_second;
        out->len = kept_second_length;
    } else if (kept_third != NULL && same_word(text, len, "the third part")) {
        out->data = kept_third;
        out->len = kept_third_length;
    } else if (kept_hash != NULL && same_word(text, len, "the hash")) {
        out->data = kept_hash;
        out->len = kept_hash_length;
    } else if (kept_value != NULL && same_word(text, len, "the value")) {
        out->data = kept_value;
        out->len = kept_value_length;
    } else if (kept_page != NULL && same_word(text, len, "the page text")) {
        out->data = kept_page;
        out->len = kept_page_length;
    } else if (kept_picture != NULL && same_word(text, len, "the picture")) {
        out->data = kept_picture;
        out->len = kept_picture_length;
    } else if (!member_ready && kept_row != NULL && same_word(text, len, "the row")) {
        out->data = kept_row;
        out->len = kept_row_length;
    } else if (command_finished() && (
            same_word(text, len, "the command text")
            || same_word(text, len, "the last lines of the command"))) {
        out->data = kept_output == NULL ? "" : kept_output;
        out->len = kept_output == NULL ? 0 : kept_output_length;
    } else if (kept_search_mark && same_word(text, len, "the Err and E lines")) {
        out->data = kept_matches == NULL ? "" : kept_matches;
        out->len = kept_matches == NULL ? 0 : kept_matches_length;
    } else {
        size_t slot;
        int found = 0;
        /* D327. Always the words after the program name, even when there
           are none. A stored name of these letters already won above. */
        if (same_word(text, len, "the video files")) {
            load_video_files();
            out->data = video_files_bytes == NULL ? "" : video_files_bytes;
            out->len = video_files_len;
            found = 1;
        }
        for (slot = 0; slot < sizeof flow_phrase_slots / sizeof flow_phrase_slots[0] && !found; slot++) {
            if (!flow_phrase_slots[slot].set)
                continue;
            if (!same_word(text, len, flow_phrase_slots[slot].name))
                continue;
            out->data = flow_phrase_slots[slot].bytes == NULL
                ? "" : flow_phrase_slots[slot].bytes;
            out->len = flow_phrase_slots[slot].len;
            found = 1;
            break;
        }
        if (!found) {
            /* The letters on the page. real stays 0. */
            out->data = text == NULL ? "" : text;
            out->len = len;
            return 0;
        }
    }
    /* A stored phrase that already ends in a line break needs no extra break.
       An empty one writes nothing. Any other one gains one line break. */
    set_real(real);
    *no_newline = out->len == 0 || (out->data != NULL && out->data[out->len - 1] == '\n');
    return 0;
}

/* Ordinary quoted data is literal. Path lookup has its own rule. */
static int resolve_value_kid(
    const struct cnode *kid, struct flow_value *out_val, int *no_newline, int *real
) {
    memset(out_val, 0, sizeof *out_val);
    out_val->kind = FLOW_TEXT;
    *no_newline = 0;
    if (real != NULL)
        *real = 0;
    if (kid == NULL) {
        out_val->bytes = dup_buf_owned("", 0);
        *no_newline = 1;
        return 0;
    }
    switch (kid->tag) {
    case P906_TAG_QUOTED:
    case P906_TAG_NUMBER:
    case P906_TAG_FIXED:
    case P906_TAG_LABEL: {
        const char *t = kid->text == NULL ? "" : kid->text;
        out_val->bytes = dup_buf_owned(t, kid->text_len);
        out_val->len = kid->text_len;
        out_val->empty_scalar = kid->tag == P906_TAG_QUOTED && !kid->text_len;
        *no_newline = (out_val->len == 0 || (t[out_val->len - 1] == '\n'));
        return 0;
    }
    case P906_TAG_LAST: {
        if (kid->capture >= 1 && kid->capture <= 3) {
            const struct flow_value *cap_src = from_last_active ? &from_saved_last : &flow;
            size_t gi = (size_t)(kid->capture - 1);
            const char *g = "";
            size_t gl = 0;
            if (cap_src->cap_present && cap_src->cap_groups[gi] != NULL) {
                g = cap_src->cap_groups[gi];
                gl = cap_src->cap_lens[gi];
            }
            out_val->bytes = dup_buf_owned(g, gl);
            out_val->len = gl;
        } else {
            flow_copy_into(out_val, from_last_active ? &from_saved_last : &flow);
            if (out_val->kind == FLOW_ABSENT) {
                out_val->kind = FLOW_TEXT;
                out_val->bytes = dup_buf_owned("", 0);
                out_val->len = 0;
            }
        }
        *no_newline = (out_val->len == 0
            || (out_val->bytes != NULL && out_val->bytes[out_val->len - 1] == '\n'));
        set_real(real);
        return 0;
    }
    case P906_TAG_MEMBER: {
        if (member_val.kind != FLOW_ABSENT && member_val.bytes != NULL) {
            flow_copy_into(out_val, &member_val);
        } else if (member_ready && member_bytes != NULL) {
            out_val->bytes = dup_buf_owned(member_bytes, member_len);
            out_val->len = member_len;
        } else {
            out_val->bytes = dup_buf_owned("", 0);
            out_val->len = 0;
        }
        *no_newline = (out_val->len == 0
            || (out_val->bytes != NULL && out_val->bytes[out_val->len - 1] == '\n'));
        set_real(real);
        return 0;
    }
    case P906_TAG_STORED: {
        struct name_slot *ns;
        if (kid->slot == 0 || kid->slot > slot_table_count || name_slots == NULL)
            compose_bad_plan();
        ns = &name_slots[kid->slot];
        if (!ns->present) {
            out_val->bytes = dup_buf_owned("", 0);
            out_val->len = 0;
            *no_newline = 1;
            set_real(real);
            return -1;
        }
        if (kid->capture >= 1 && kid->capture <= 3) {
            size_t gi = (size_t)(kid->capture - 1);
            const char *g = "";
            size_t gl = 0;
            if (ns->val.cap_present && ns->val.cap_groups[gi] != NULL) {
                g = ns->val.cap_groups[gi];
                gl = ns->val.cap_lens[gi];
            }
            out_val->bytes = dup_buf_owned(g, gl);
            out_val->len = gl;
        } else {
            flow_copy_into(out_val, &ns->val);
        }
        *no_newline = (out_val->len == 0
            || (out_val->bytes != NULL && out_val->bytes[out_val->len - 1] == '\n'));
        set_real(real);
        return 0;
    }
    case P906_TAG_STATUS: {
        size_t sl = strlen(kept_status);
        out_val->bytes = dup_buf_owned(kept_status, sl);
        out_val->len = sl;
        note_status_read();
        set_real(real);
        return 0;
    }
    case P906_TAG_BLOCK_FAILED: {
        if (compose_block_digits_len > 0) {
            out_val->bytes = dup_buf_owned(compose_block_digits, compose_block_digits_len);
            out_val->len = compose_block_digits_len;
        } else {
            out_val->bytes = dup_buf_owned("", 0);
            out_val->len = 0;
            *no_newline = 1;
        }
        note_block_read();
        set_real(real);
        return 0;
    }
    case P906_TAG_DEST: {
        struct name_slot *ns;
        if (kid->slot == 0 || kid->slot > slot_table_count || name_slots == NULL)
            compose_bad_plan();
        ns = &name_slots[kid->slot];
        out_val->bytes = dup_buf_owned(ns->name, ns->name_len);
        out_val->len = ns->name_len;
        return 0;
    }
    default:
        compose_bad_plan();
        return -1;
    }
}

static int resolve_kid(
    const struct cnode *kid, struct bytes *out, int *no_newline, int *real
) {
    /* Static scratch ring so callers using borrowed struct bytes remain valid
       across up to 16 simultaneous calls within one step. */
    static char *ring[16];
    static size_t ring_idx;
    struct flow_value v;
    int rc = resolve_value_kid(kid, &v, no_newline, real);
    if (!v.len)
        *no_newline = !v.empty_scalar;
    free(ring[ring_idx]);
    ring[ring_idx] = v.bytes;
    out->data = v.bytes == NULL ? "" : v.bytes;
    out->len = v.len;
    v.bytes = NULL;
    v.len = 0;
    flow_free(&v);
    ring_idx = (ring_idx + 1) & 15;
    return rc;
}

static void write_resolved(int fd, const struct cnode *line) {
    struct bytes got;
    int exact = 0;
    resolve_kid(line, &got, &exact, NULL);
    if (got.len > 0 && write_all(fd, got.data, got.len) != 0)
        compose_oom();
    if (!exact && (got.len == 0 || got.data[got.len - 1] != '\n')) {
        if (write_all(fd, "\n", 1) != 0)
            compose_oom();
    }
}

static size_t split_lines(const char *data, size_t len, struct span **out) {
    size_t count = 0;
    size_t index = 0;
    size_t at = 0;
    if (len == 0 || data == NULL) {
        *out = NULL;
        return 0;
    }
    while (index < len) {
        size_t end = index;
        while (end < len && data[end] != '\n')
            end++;
        count++;
        if (end >= len)
            break;
        index = end + 1;
        if (index == len)
            break;
    }
    *out = calloc(count, sizeof **out);
    if (*out == NULL)
        compose_oom();
    index = 0;
    while (index < len && at < count) {
        size_t end = index;
        while (end < len && data[end] != '\n')
            end++;
        (*out)[at].text = data + index;
        (*out)[at].length = end - index;
        at++;
        if (end >= len)
            break;
        index = end + 1;
        if (index == len)
            break;
    }
    return count;
}

static int collect_texts(
    const struct cnode *step, struct result_line **lines, size_t *count
) {
    uint32_t index;
    size_t texts = 0;
    size_t at = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            texts++;
    }
    *count = texts;
    if (texts == 0) {
        *lines = NULL;
        return 0;
    }
    *lines = calloc(texts, sizeof **lines);
    if (*lines == NULL)
        return -1;
    for (index = 0; index < step->nkids; index++) {
        struct bytes got;
        int exact = 0;
        char *copy;
        if (step->kids[index].kind != 1)
            continue;
        resolve_kid(&step->kids[index], &got, &exact, NULL);
        copy = malloc(got.len + 1);
        if (copy == NULL)
            return -1;
        if (got.len > 0)
            memcpy(copy, got.data, got.len);
        copy[got.len] = '\0';
        (*lines)[at].text = copy;
        (*lines)[at].length = got.len;
        at++;
        (void)exact;
    }
    return 0;
}

/* Validate the entire value before handing a path to a C string API. */
static int resolve_path_kid(const struct cnode *kid, struct bytes *out) {
    int exact;
    if (resolve_kid(kid, out, &exact, NULL) != 0)
        return -1;
    if (out->len && out->data[out->len - 1] == '\n')
        out->len--;
    return !out->len || memchr(out->data, '\0', out->len)
        || memchr(out->data, '\n', out->len) || memchr(out->data, '\r', out->len)
        ? -1 : 0;
}

static int resolve_single_line_kid(const struct cnode *kid, struct bytes *out) {
    int exact;
    if (resolve_kid(kid, out, &exact, NULL) != 0)
        return -1;
    if (out->len && out->data[out->len - 1] == '\n')
        out->len--;
    return memchr(out->data, '\0', out->len)
        || memchr(out->data, '\n', out->len)
        ? -1 : 0;
}

/* D374. A data line resolves. A fixed word stays the letters on the
   page. A path line follows the one-line rule. */
enum {
    ROLE_DATA = 0,
    ROLE_WORD = 1,
    ROLE_PATH = 2,
    ROLE_SINGLE = 3
};

static int collect_step_lines(
    const struct cnode *step, struct result_line **lines, size_t *count
);
static void free_collected(struct result_line *lines, size_t count);
static int step_line_role(
    const struct cnode *step, uint32_t at, uint32_t n
);
static uint32_t text_kid_count(const struct cnode *step);

static void take_snap(struct snap *shot) {
    shot->block = kept_block;
    shot->block_len = kept_block_length;
    shot->file = kept_file;
    shot->file_len = kept_file_length;
    shot->output = kept_output;
    shot->output_len = kept_output_length;
    shot->hash = kept_hash;
    shot->hash_len = kept_hash_length;
    shot->row = kept_row;
    shot->row_len = kept_row_length;
    shot->row_gen = kept_row_gen;
    shot->match = kept_match;
    shot->match_len = kept_match_length;
    shot->value = kept_value;
    shot->value_len = kept_value_length;
    shot->page = kept_page;
    shot->page_len = kept_page_length;
    shot->picture = kept_picture;
    shot->picture_len = kept_picture_length;
    shot->picture_gen = kept_picture_gen;
    shot->formatted = kept_formatted;
    shot->formatted_len = kept_formatted_length;
}

static int changed_buf(char *now, size_t now_len, char *then, size_t then_len) {
    return now != then || now_len != then_len;
}

static void adopt(const struct snap *shot) {
    if (changed_buf(kept_file, kept_file_length, shot->file, shot->file_len)) {
        set_flow(kept_file == NULL ? "" : kept_file, kept_file == NULL ? 0 : kept_file_length);
        return;
    }
    if (changed_buf(kept_output, kept_output_length, shot->output, shot->output_len)) {
        set_flow(
            kept_output == NULL ? "" : kept_output,
            kept_output == NULL ? 0 : kept_output_length
        );
        return;
    }
    if (changed_buf(kept_block, kept_block_length, shot->block, shot->block_len)) {
        set_flow(
            kept_block == NULL ? "" : kept_block,
            kept_block == NULL ? 0 : kept_block_length
        );
        return;
    }
    if (changed_buf(kept_hash, kept_hash_length, shot->hash, shot->hash_len)) {
        set_flow(kept_hash == NULL ? "" : kept_hash, kept_hash == NULL ? 0 : kept_hash_length);
        return;
    }
    if (kept_row_gen != shot->row_gen
        || changed_buf(kept_row, kept_row_length, shot->row, shot->row_len)) {
        set_flow(kept_row == NULL ? "" : kept_row, kept_row == NULL ? 0 : kept_row_length);
        return;
    }
    if (changed_buf(kept_match, kept_match_length, shot->match, shot->match_len)) {
        set_flow(
            kept_match == NULL ? "" : kept_match,
            kept_match == NULL ? 0 : kept_match_length
        );
        return;
    }
    if (changed_buf(kept_value, kept_value_length, shot->value, shot->value_len)) {
        set_flow(
            kept_value == NULL ? "" : kept_value,
            kept_value == NULL ? 0 : kept_value_length
        );
        return;
    }
    if (changed_buf(kept_page, kept_page_length, shot->page, shot->page_len)) {
        set_flow(kept_page == NULL ? "" : kept_page, kept_page == NULL ? 0 : kept_page_length);
        return;
    }
    if (kept_picture_gen != shot->picture_gen
        || changed_buf(kept_picture, kept_picture_length, shot->picture, shot->picture_len)) {
        set_flow(
            kept_picture == NULL ? "" : kept_picture,
            kept_picture == NULL ? 0 : kept_picture_length
        );
        return;
    }
    if (changed_buf(
            kept_formatted, kept_formatted_length, shot->formatted, shot->formatted_len
        )) {
        set_flow(
            kept_formatted == NULL ? "" : kept_formatted,
            kept_formatted == NULL ? 0 : kept_formatted_length
        );
    }
}

static void sync_block(void) {
    compose_field_raw = 0;
    if (store_block(flow_len == 0 ? "" : flow_bytes, flow_len) != 0)
        compose_oom();
}

static char *cap_file;
static int cap_saved = -1;

static int dup2_retry(int from, int to) {
    for (;;) {
        if (dup2(from, to) >= 0)
            return 0;
        if (errno != EINTR)
            return -1;
    }
}

static void cap_restore_stdout(const char *tmp_path) {
    static const char reason[] = "the program could not read the captured lines\n";
    if (cap_saved < 0)
        return;
    if (dup2_retry(cap_saved, 1) != 0) {
        if (tmp_path != NULL) {
            unlink(tmp_path);
            clear_active_temp_file(ACTIVE_TEMP_CAP);
        } else if (cap_file != NULL) {
            unlink(cap_file);
            clear_active_temp_file(ACTIVE_TEMP_CAP);
        }
        if (cap_file != NULL) {
            free(cap_file);
            cap_file = NULL;
        }
        close(cap_saved);
        cap_saved = -1;
        write_all(2, reason, sizeof reason - 1);
        exit(1);
    }
    close(cap_saved);
    cap_saved = -1;
}

static int cap_begin(void) {
    char tmpl[] = "/tmp/perform-cap-XXXXXX";
    sigset_t old_tmask;
    int fd;
    block_term_sigs(&old_tmask);
    fd = mkstemp(tmpl);
    if (fd >= 0)
        register_active_temp_file(ACTIVE_TEMP_CAP, AT_FDCWD, tmpl);
    restore_term_sigs(&old_tmask);
    if (fd < 0)
        return -1;
    cap_saved = dup(1);
    if (cap_saved < 0) {
        close(fd);
        unlink(tmpl);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        return -1;
    }
    if (dup2_retry(fd, 1) != 0) {
        close(cap_saved);
        cap_saved = -1;
        close(fd);
        unlink(tmpl);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        return -1;
    }
    close(fd);
    cap_file = copy_span(tmpl, strlen(tmpl));
    if (cap_file == NULL) {
        cap_restore_stdout(tmpl);
        unlink(tmpl);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        return -1;
    }
    return 0;
}

static int cap_end_flow(void) {
    int fd;
    char *data = NULL;
    size_t len = 0;
    char buf[4096];
    cap_restore_stdout(NULL);
    if (cap_file == NULL) {
        flow_drop_failed(active_result);
        fail_step("the program could not read the captured lines", "", 0);
        return -1;
    }
    fd = open(cap_file, O_RDONLY);
    if (fd < 0) {
        unlink(cap_file);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        free(cap_file);
        cap_file = NULL;
        flow_drop_failed(active_result);
        fail_step("the program could not read the captured lines", "", 0);
        return -1;
    }
    for (;;) {
        ssize_t got = read(fd, buf, sizeof buf);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            close(fd);
            unlink(cap_file);
            clear_active_temp_file(ACTIVE_TEMP_CAP);
            free(cap_file);
            cap_file = NULL;
            free(data);
            flow_drop_failed(active_result);
            fail_step("the program could not read the captured lines", "", 0);
            return -1;
        }
        if (got == 0)
            break;
        add_bytes(&data, &len, buf, (size_t)got);
    }
    if (close(fd) != 0) {
        unlink(cap_file);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        free(cap_file);
        cap_file = NULL;
        free(data);
        flow_drop_failed(active_result);
        fail_step("the program could not read the captured lines", "", 0);
        return -1;
    }
    unlink(cap_file);
    clear_active_temp_file(ACTIVE_TEMP_CAP);
    free(cap_file);
    cap_file = NULL;
    set_flow(data == NULL ? "" : data, len);
    free(data);
    return 0;
}

/* The companion returned a failure. Put standard output back and drop
   whatever the failed step wrote. The caller reports the reason. */
static void cap_abort(void) {
    cap_restore_stdout(NULL);
    if (cap_file != NULL) {
        unlink(cap_file);
        clear_active_temp_file(ACTIVE_TEMP_CAP);
        free(cap_file);
        cap_file = NULL;
    }
    flow_drop_failed(active_result);
}

static void strip_one_nl(const char **text, size_t *len) {
    if (*len > 0 && (*text)[*len - 1] == '\n')
        (*len)--;
}

static int numbers_hold(const char *left, size_t left_len, const char *right, size_t right_len, const char *word) {
    long long a = 0;
    long long b = 0;
    int both = whole_number_text(left, left_len, &a) && whole_number_text(right, right_len, &b);
    int order = both ? (a < b ? -1 : a > b ? 1 : 0) : order_bytes(left, left_len, right, right_len);
    if (same_word(word, strlen(word), "equal"))
        return order == 0;
    if (same_word(word, strlen(word), "not equal"))
        return order != 0;
    if (same_word(word, strlen(word), "less than"))
        return order < 0;
    if (same_word(word, strlen(word), "greater than"))
        return order > 0;
    if (same_word(word, strlen(word), "less than or equal"))
        return order <= 0;
    if (same_word(word, strlen(word), "greater than or equal"))
        return order >= 0;
    return -1;
}

static char *own_bytes(const char *data, size_t len) {
    char *copy = malloc(len + 1);
    if (copy == NULL)
        compose_oom();
    if (len > 0 && data != NULL)
        memcpy(copy, data, len);
    copy[len] = '\0';
    return copy;
}

static char *nested_diag_path;
static size_t nested_diag_path_len;

static void nested_diag_clear(void) {
    free(nested_diag_path);
    nested_diag_path = NULL;
    nested_diag_path_len = 0;
}

static void nested_diag_take_flow(void) {
    nested_diag_clear();
    if (flow.path != NULL) {
        nested_diag_path = own_bytes(flow.path, flow.path_len);
        nested_diag_path_len = flow.path_len;
    }
}

static void nested_diag_take_cap(void) {
    nested_diag_clear();
    if (cap.path != NULL) {
        nested_diag_path = own_bytes(cap.path, cap.path_len);
        nested_diag_path_len = cap.path_len;
    }
}

static void source_snap_save(struct source_snap *shot) {
    shot->live = file_source.live;
    shot->len = file_source.len;
    shot->path_len = file_source.path_len;
    shot->bytes = NULL;
    shot->path = NULL;
    if (!file_source.live)
        return;
    shot->bytes = own_bytes(
        file_source.bytes == NULL ? "" : file_source.bytes, file_source.len
    );
    shot->path = own_bytes(
        file_source.path == NULL ? "" : file_source.path, file_source.path_len
    );
}

static void source_snap_restore(struct source_snap *shot) {
    file_source.live = shot->live;
    if (shot->live) {
        free(file_source.bytes);
        file_source.bytes = shot->bytes;
        file_source.len = shot->len;
        free(file_source.path);
        file_source.path = shot->path;
        file_source.path_len = shot->path_len;
        shot->bytes = NULL;
        shot->path = NULL;
    }
    free(shot->bytes);
    free(shot->path);
    shot->bytes = NULL;
    shot->path = NULL;
}

static void cap_restore_value(struct flow_value *saved) {
    flow_free(&cap);
    cap = *saved;
    memset(saved, 0, sizeof *saved);
}

/* Evaluate child step and return full owned flow_value.
   Ordinary operands (parent != -2) restore enclosing name_slots (§E4). */
static int eval_child_value(int parent, const struct cnode *child,
                            struct flow_value *val_out,
                            const struct step_context *ctx,
                            struct step_result *out) {
    struct step_context child_ctx;
    struct flow_value saved_flow;
    struct flow_value saved_cap_value;
    struct flow_value nested_copy;
    int saved_mark;
    int saved_written;
    int saved_pass;
    char *saved_block;
    size_t saved_block_len;
    int saved_raw;
    int saved_printed;
    int saved_from_member;
    int saved_named;
    int saved_hand;
    struct source_snap saved_source;
    int *saved_pres = NULL;
    struct flow_value *saved_slots = NULL;
    memset(val_out, 0, sizeof *val_out);
    if (child->kind == 1) {
        int exact = 0;
        int real = 0;
        resolve_value_kid(child, val_out, &exact, &real);
        (void)exact;
        (void)real;
        nested_diag_clear();
        return val_out->kind == FLOW_SECONDS;
    }
    if (child->kind != 3)
        compose_refuse(child);
    if (parent != -2)
        slot_snapshot_all(&saved_pres, &saved_slots);
    saved_flow = flow_save();
    memset(&nested_copy, 0, sizeof nested_copy);
    flow_copy_into(&nested_copy, &saved_flow);
    flow_free(&flow);
    flow = nested_copy;
    memset(&saved_cap_value, 0, sizeof saved_cap_value);
    flow_copy_into(&saved_cap_value, &cap);
    flow_free(&cap);
    saved_mark = out->kept_own_output;
    out->kept_own_output = 0;
    saved_written = flow_result_written;
    saved_printed = flow_self_printed;
    saved_pass = pass_input;
    saved_raw = compose_field_raw;
    saved_from_member = line_from_member;
    saved_named = flow_named;
    saved_hand = hand_back_happened;
    saved_block = NULL;
    saved_block_len = 0;
    if (kept_block != NULL) {
        saved_block = own_bytes(kept_block, kept_block_length);
        saved_block_len = kept_block_length;
    }
    source_snap_save(&saved_source);
    flow_self_printed = 0;
    flow_result_written = 0;
    hand_back_happened = 0;
    child_ctx = *ctx;
    child_ctx.holding++;
    child_ctx.capture = 1;
    child_ctx.retry_parent = 0;
    child_ctx.reply_direct = 0;
    adopt_child(out, run_under(child_ctx, parent, child, 0, out));
    if (out->failed) {
        flow_free(val_out);
        nested_diag_clear();
        flow_free(&cap);
    } else if (hand_back_happened) {
        flow_copy_into(val_out, &cap);
        if (val_out->kind == FLOW_ABSENT) {
            val_out->kind = FLOW_TEXT;
            val_out->bytes = dup_buf_owned("", 0);
            val_out->len = 0;
        }
        nested_diag_take_cap();
        flow_free(&cap);
    } else {
        flow_copy_into(val_out, &flow);
        nested_diag_take_flow();
        flow_free(&cap);
    }
    flow_restore(&saved_flow);
    cap_restore_value(&saved_cap_value);
    if (saved_block == NULL) {
        free(kept_block);
        kept_block = NULL;
        kept_block_length = 0;
    } else if (store_block(saved_block, saved_block_len) != 0) {
        compose_oom();
    }
    free(saved_block);
    compose_field_raw = saved_raw;
    line_from_member = saved_from_member;
    flow_named = saved_named;
    flow_self_printed = saved_printed;
    flow_result_written = saved_written;
    out->kept_own_output = saved_mark;
    pass_input = saved_pass;
    source_snap_restore(&saved_source);
    hand_back_happened = saved_hand;
    if (parent != -2)
        slot_restore_all(saved_pres, saved_slots);
    return val_out->kind == FLOW_SECONDS;
}

/* Return 1 when the nested result is FLOW_SECONDS. */
static int eval_child_under(int parent, const struct cnode *child,
                             const char **text, size_t *len,
                             const struct step_context *ctx,
                             struct step_result *out) {
    struct flow_value got_val;
    int is_sec = eval_child_value(parent, child, &got_val, ctx, out);
    *text = own_bytes(got_val.bytes == NULL ? "" : got_val.bytes, got_val.len);
    *len = got_val.len;
    flow_free(&got_val);
    return is_sec;
}

static void eval_child(const struct cnode *child, const char **text, size_t *len,
                       const struct step_context *ctx,
                       struct step_result *out) {
    eval_child_under(-1, child, text, len, ctx, out);
}

/* D327. Compare reads matching lines as the count of kept search lines.
   A stored name of those letters is the stored name. No search is 0. */
static int side_is_matching_count(const struct cnode *item) {
    struct bytes ignored;
    (void)ignored;
    if (item == NULL || item->kind != 1 || item->tag != P906_TAG_FIXED)
        return 0;
    return same_word(item->text, item->text_len, "matching lines");
}

static char *matching_count_text(size_t *out_len) {
    const char *data = "";
    size_t len = 0;
    size_t slot;
    struct span *rows = NULL;
    size_t row_count;
    char *digits;
    int wrote;
    for (slot = 0; slot < sizeof flow_phrase_slots / sizeof flow_phrase_slots[0]; slot++) {
        if (!flow_phrase_slots[slot].set)
            continue;
        if (strcmp(flow_phrase_slots[slot].name, "matching lines") != 0)
            continue;
        data = flow_phrase_slots[slot].bytes == NULL ? "" : flow_phrase_slots[slot].bytes;
        len = flow_phrase_slots[slot].len;
        break;
    }
    row_count = split_lines(data, len, &rows);
    free(rows);
    digits = malloc(32);
    if (digits == NULL)
        compose_oom();
    wrote = snprintf(digits, 32, "%zu", row_count);
    if (wrote < 1)
        compose_oom();
    *out_len = (size_t)wrote;
    return digits;
}

static int compare_holds(const struct cnode *step, const struct step_context *ctx,
                         struct step_result *out) {
    const struct cnode *items[3];
    uint32_t index;
    int count = 0;
    const char *left;
    const char *right;
    const char *word;
    size_t left_len;
    size_t right_len;
    size_t word_len;
    int held;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 2)
            continue;
        if (count == 3)
            compose_refuse(step);
        items[count++] = &step->kids[index];
    }
    if (count != 3 || items[2]->kind != 1)
        compose_refuse(step);
    eval_child(items[0], &left, &left_len, ctx, out);
    if (out->command_failed)
        record_live_status();
    if (out->failed) {
        free((void *)left);
        return 0;
    }
    if (side_is_matching_count(items[0])) {
        free((void *)left);
        left = matching_count_text(&left_len);
    }
    eval_child(items[1], &right, &right_len, ctx, out);
    if (out->command_failed)
        record_live_status();
    if (out->failed) {
        free((void *)left);
        free((void *)right);
        return 0;
    }
    if (side_is_matching_count(items[1])) {
        free((void *)right);
        right = matching_count_text(&right_len);
    }
    word = items[2]->text;
    word_len = items[2]->text_len;
    strip_one_nl(&left, &left_len);
    strip_one_nl(&right, &right_len);
    held = numbers_hold(left, left_len, right, right_len, word);
    free((void *)left);
    free((void *)right);
    (void)word_len;
    if (held < 0)
        compose_refuse(step);
    return held;
}

static struct step_result run_range(
    const struct cnode *kids, uint32_t from, uint32_t to, int last, int parent,
    const struct step_context *ctx, const struct step_result *prior
) {
    uint32_t index;
    uint32_t final_step = to;
    struct step_result running;
    memset(&running, 0, sizeof running);
    if (prior != NULL)
        running = *prior;
    /* The last step of a last choose is the last step. A name on that
       path stores the result and does not write it. C306. */
    if (last) {
        for (index = from; index < to; index++) {
            if (kids[index].kind == 3)
                final_step = index;
        }
    }
    for (index = from; index < to; index++) {
        if (kids[index].kind != 3)
            continue;
        adopt_child(
            &running,
            run_under(*ctx, parent, &kids[index], last && index == final_step, &running)
        );
        /* D310 and D314. An exhausted retry with a later step does not
           stop that step. The same holds when the retry sits at the end
           of a nested branch and a step still follows that branch.
           A failed in-order block does not stop the step after it.
           A choose that ends on that block is the same failure.
           A retry or a block that nothing follows still fails. */
        if (running.failed
            && (kids[index].token == 29 || kids[index].token == 31
                || running.retry_exhausted || running.order_failed)) {
            uint32_t later;
            for (later = index + 1; later < to; later++) {
                if (kids[later].kind != 3)
                    continue;
                running.failed = 0;
                if (parent == 1 && running.retry_exhausted && running.retry_kind != 0
                    && ctx->member == 0 && ctx->listen_depth == 0)
                    record_retry_kind(running.retry_kind);
                running.retry_exhausted = 0;
                running.order_failed = 0;
                break;
            }
        }
        /* C53, C135. A failed step stops the later steps beside it.
           A later pass of repeat does not run. */
        if (running.failed)
            return running;
        if (running.stopped && ctx->holding)
            return running;
    }
    return running;
}

static uint32_t dash_at(const struct cnode *step, uint32_t which) {
    uint32_t index;
    uint32_t seen = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 2) {
            if (seen == which)
                return index;
            seen++;
        }
    }
    return step->nkids;
}

/* D379. After one trailing line break is removed, a resolved line or a
   successful captured result holds only when the remaining bytes are
   nonempty and are not exactly no, 0, or false, and are not only
   spaces or tabs. */
static int choose_bytes_hold(const char *text, size_t len) {
    size_t index;
    if (text == NULL || len == 0)
        return 0;
    if (same_word(text, len, "no") || same_word(text, len, "0")
        || same_word(text, len, "false"))
        return 0;
    for (index = 0; index < len; index++) {
        if (text[index] != ' ' && text[index] != '\t')
            return 1;
    }
    return 0;
}

static void remember_file_source(void) {
    free(file_source.bytes);
    file_source.bytes = own_bytes(
        kept_file == NULL ? "" : kept_file,
        kept_file == NULL ? 0 : kept_file_length
    );
    file_source.len = kept_file == NULL ? 0 : kept_file_length;
    free(file_source.path);
    file_source.path = own_bytes(
        kept_path == NULL ? "" : kept_path,
        kept_path == NULL ? 0 : kept_path_length
    );
    file_source.path_len = kept_path == NULL ? 0 : kept_path_length;
}

static void restore_file_source(void) {
    if (file_source.path == NULL)
        return;
    free(kept_path);
    kept_path = own_bytes(file_source.path, file_source.path_len);
    kept_path_length = file_source.path_len;
    free(kept_file);
    kept_file = own_bytes(
        file_source.bytes == NULL ? "" : file_source.bytes,
        file_source.len
    );
    kept_file_length = file_source.len;
}

static int name_is_one_line(const struct cnode *step) {
    uint32_t index;
    uint32_t texts = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            texts++;
    }
    return texts == 1;
}

struct runtime_snap;
static void runtime_snap_save(struct runtime_snap *s);
static void runtime_snap_restore(const struct runtime_snap *s, int keep_controls);
static void runtime_snap_free(struct runtime_snap *s);

/* Wait: use heap allocation helper because runtime_snap is defined below. */
static struct runtime_snap *runtime_snap_alloc_save(void);
static void runtime_snap_restore_free(struct runtime_snap *s, int keep_controls);
static void restore_opt(char **dst, size_t *dlen, const char *src, size_t slen);

/* A false result shares the unlabelled miss path with rejection. A
   nonrejecting test, such as a simple comparison, has no such merge. */
static int test_can_reject(const struct cnode *test) {
    if (test->kind != 3)
        return 0;
    switch (test->token) {
    case 57:
        return test->nkids != 0;
    case 29:
        if (test->nkids == 2 && test->kids[0].tag != P906_TAG_NUMBER
                && test->kids[0].tag != P906_TAG_QUOTED)
            return 1;
        break;
    case 2:
        if (test->nkids > 1 && test->kids[1].kind == 1)
            for (uint32_t i = 0; i < test->nkids && test->kids[i].kind == 1; i++)
                if (test->kids[i].tag != P906_TAG_QUOTED && test->kids[i].tag != P906_TAG_NUMBER)
                    return 1;
        break;
    case 1:
    case 5:
    case 21:
    case 31:
        break;
    default:
        return 1;
    }
    for (uint32_t i = 0; i < test->nkids; i++) {
        if (!i && test->token == 1 && test->op_form != 2)
            continue;
        if (test->token == 31 && test->kids[i].token == 31)
            continue;
        if (test_can_reject(&test->kids[i]))
            return 1;
    }
    return 0;
}

static void do_choose(const struct cnode *step, int last, const struct step_context *ctx,
                     struct step_result *out) {
    uint32_t first = dash_at(step, 0);
    uint32_t second = dash_at(step, 1);
    uint32_t third = dash_at(step, 2);
    uint8_t form = step->op_form;
    int is_form_a = (form >= 2);
    int has_missing = (form == 2 || form == 4);
    int has_error = (form == 1 || form == 3 || form == 4);
    int held = 0;
    int test_missing = 0;
    struct runtime_snap *test_snap = NULL;
    int incoming_live = file_source.live;
    char *saved_source_bytes = NULL;
    size_t saved_source_len = 0;
    char *saved_source_path = NULL;
    size_t saved_source_path_len = 0;
    int preserve_source = 0;
    uint32_t start = 0;
    uint32_t end = 0;
    struct step_context below = *ctx;
    int failed_test = 0;
    struct pending_snap choose_snap;
    /* The step that called this choose. Children of the path see this
       choose, not that step. */
    int above = ctx->direct_parent;
    /* C307. The choose is the step a retry runs. A block on a path is not. */
    below.retry_parent = 0;
    below.reply_direct = 0;
    if (first >= step->nkids || second >= step->nkids || first == 0)
        compose_refuse(step);
    /* D381. A nested read in the test must not replace the incoming
       file source. Copy it before the test runs. */
    if (incoming_live) {
        saved_source_bytes = own_bytes(
            file_source.bytes == NULL ? "" : file_source.bytes,
            file_source.len
        );
        saved_source_len = file_source.len;
        saved_source_path = own_bytes(
            file_source.path == NULL ? "" : file_source.path,
            file_source.path_len
        );
        saved_source_path_len = file_source.path_len;
    }
    /* D383. Snapshot before the test. A failed test restores with
       overwrite preservation, so the test leaves no pending failure. */
    uint8_t *before_test = form == 0 && test_can_reject(&step->kids[0])
        ? slot_save_presence() : NULL;
    snapshot_pending(&choose_snap);
    if (step->kids[0].kind == 3)
        test_snap = runtime_snap_alloc_save();
    /* Start each choose with empty read evidence. Earlier reads stay
       with the caller and are merged after this choose returns. */
    out->status_read = 0;
    out->status_read_gen = 0;
    out->block_read = 0;
    out->block_read_gen = 0;
    last_read_errno = 0;
    if (step->kids[0].kind == 1) {
        struct bytes got;
        int no_newline = 0;
        int real = 0;
        int named = 0;
        size_t slot;
        /* D379. A quoted choose test is the letters on the page.
           It holds only when those letters are yes. */
        (void)named;
        (void)slot;
        if (step->kids[0].tag == P906_TAG_QUOTED
            || step->kids[0].tag == P906_TAG_NUMBER
            || step->kids[0].tag == P906_TAG_FIXED) {
            const char *tv = step->kids[0].text == NULL ? "" : step->kids[0].text;
            size_t tl = step->kids[0].text_len;
            strip_one_nl(&tv, &tl);
            held = choose_bytes_hold(tv, tl);
        } else if (step->kids[0].tag == P906_TAG_STATUS) {
            held = status_is_zero();
            note_status_read();
        } else {
            resolve_kid(&step->kids[0], &got, &no_newline, &real);
            (void)no_newline;
            strip_one_nl(&got.data, &got.len);
            if (real)
                held = choose_bytes_hold(got.data, got.len);
            else
                held = same_word(got.data, got.len, "yes");
        }
        /* D381. A plain-line test does not change the result. */
        preserve_source = 1;
    } else if (step->kids[0].kind == 3 && step->kids[0].token == 5) {
        /* D349. The catcher covers the test only. A step on a path is
           still not contained. D347. D380. Capture stays quiet. A
           rejected compare writes the kept reason, then the missed path. */
        {
            struct step_context test_ctx = catcher_copy(below);
            const struct step_context *saved_active = active_ctx;
            size_t status_mark = status_note_len;
            push_quiet_reason();
            test_ctx.report = 0;
            active_ctx = &test_ctx;
            held = compare_holds(&step->kids[0], &test_ctx, out);
            active_ctx = saved_active;
            /* A side whose own rule rejects it sets failed and
               never sets failed_test. Write that reason before clearing. */
            if (out->failed) {
                char block_digits_save[16];
                int block_digits_len_save = (int)compose_block_digits_len;
                char status_save[32];
                int was_cmd_failed = out->command_failed;
                int was_retry_kind = out->retry_kind;
                memcpy(block_digits_save, compose_block_digits, sizeof block_digits_save);
                memcpy(status_save, kept_status, sizeof status_save);
                held = 0;
                failed_test = 1;
                if (test_snap != NULL) {
                    runtime_snap_restore_free(test_snap, 1);
                    test_snap = NULL;
                }
                if (block_digits_len_save > 0) {
                    memcpy(compose_block_digits, block_digits_save, sizeof compose_block_digits);
                    compose_block_digits_len = (size_t)block_digits_len_save;
                }
                if (was_cmd_failed || was_retry_kind == 1)
                    memcpy(kept_status, status_save, sizeof kept_status);
                finish_choose_test_reason(1, status_mark);
                release_handled_failure(ctx);
                out->failed = 0;
                out->retry_exhausted = 0;
                out->order_failed = 0;
                restore_pending(&choose_snap);
                preserve_source = 1;
            } else {
                if (test_snap != NULL) {
                    runtime_snap_free(test_snap);
                    free(test_snap);
                    test_snap = NULL;
                }
                finish_choose_test_reason(0, status_mark);
                if (step->kids[0].output_slot > 0) {
                    if (held)
                        slot_set_bytes(step->kids[0].output_slot, "yes\n", 4);
                    else
                        slot_set_bytes(step->kids[0].output_slot, "", 0);
                }
                if (is_form_a) {
                    if (held)
                        flow_produce("yes\n", 4, FLOW_TEXT);
                    else
                        flow_produce_empty();
                }
                preserve_source = 1;
            }
        }
        if (out->command_failed)
            record_live_status();
    } else if (step->kids[0].kind == 3) {
        const char *text = NULL;
        size_t len = 0;
        struct flow_value test_val;
        int can_be_seconds;
        int block = step->kids[0].token == 31;
        memset(&test_val, 0, sizeof test_val);
        /* D343. The test runs in capture. It does not print.
           D349. The catcher covers the test only, so a rejected step
           can take the missed path. A step on a path is still D347.
           D380. A rejected test writes its kept reason. */
        {
            struct step_context test_ctx = catcher_copy(below);
            const struct step_context *saved_active = active_ctx;
            size_t status_mark = status_note_len;
            push_quiet_reason();
            test_ctx.report = 0;
            active_ctx = &test_ctx;
            can_be_seconds = eval_child_value(-2, &step->kids[0], &test_val, &test_ctx, out);
            text = test_val.bytes;
            len = test_val.len;
            active_ctx = saved_active;
            /* A stopped block clears the contained-failure flag and keeps
               the step number. An exhausted retry and a rejected step leave
               the flag set. Each of those is a failed test. */
            failed_test = out->failed
                || (block && compose_block_digits_len > 0);
            if (failed_test) {
                int test_errno = (step->kids[0].token == 7) ? last_read_errno : 0;
                int block_digits_len_save = (int)compose_block_digits_len;
                char block_digits_save[16];
                char status_save[32];
                int was_order_failed = out->order_failed;
                int was_retry_exhausted = out->retry_exhausted;
                int was_retry_kind = out->retry_kind;
                memcpy(block_digits_save, compose_block_digits, sizeof block_digits_save);
                memcpy(status_save, kept_status, sizeof status_save);
                test_missing = (has_missing && step->kids[0].token == 7 && test_errno == ENOENT);
                held = 0;
                if (test_snap != NULL) {
                    /* §F2: Restore incoming result, names, field/member, and pending snapshot.
                       Keep applicable reported command status or failed block number readable. */
                    runtime_snap_restore_free(test_snap, 1);
                    test_snap = NULL;
                }
                if (block && block_digits_len_save > 0) {
                    memcpy(compose_block_digits, block_digits_save, sizeof compose_block_digits);
                    compose_block_digits_len = (size_t)block_digits_len_save;
                }
                if (out->command_failed || was_retry_kind == 1) {
                    memcpy(kept_status, status_save, sizeof kept_status);
                }
                restore_pending(&choose_snap);
                if (test_missing) {
                    /* §F2: X emits nothing. */
                    discard_choose_test_reason(status_mark);
                    release_handled_failure(ctx);
                    out->failed = 0;
                    out->retry_exhausted = 0;
                    out->order_failed = 0;
                } else if (form == 2) {
                    /* §F2: Form A with only X leaves non-ENOENT rejection uncovered. */
                    finish_choose_test_reason(1, status_mark);
                    flow_free(&test_val);
                    if (ctx->catch_depth == 0 && ctx->listen_depth == 0) {
                        free(saved_source_bytes);
                        free(saved_source_path);
                        exit(1);
                    }
                    out->failed = 1;
                    out->order_failed = was_order_failed;
                    out->retry_exhausted = was_retry_exhausted;
                    out->retry_kind = was_retry_kind;
                    free(saved_source_bytes);
                    free(saved_source_path);
                    return;
                } else {
                    /* Form B, B+E, A+E, A+X+E: emit reason once and contain. */
                    finish_choose_test_reason(1, status_mark);
                    release_handled_failure(ctx);
                    out->failed = 0;
                    out->retry_exhausted = 0;
                    out->order_failed = 0;
                }
            } else {
                if (test_snap != NULL) {
                    runtime_snap_free(test_snap);
                    free(test_snap);
                    test_snap = NULL;
                }
                finish_choose_test_reason(0, status_mark);
            }
        }
        if (!failed_test) {
            /* D379. A successful captured result uses the same rule
               after one trailing newline strip. The path still reads
               the bytes the test kept. */
            {
                const char *hold_text = text;
                size_t hold_len = len;
                strip_one_nl(&hold_text, &hold_len);
                held = choose_bytes_hold(hold_text, hold_len);
            }
            flow_free(&flow);
            flow = test_val;
            memset(&test_val, 0, sizeof test_val);
            pass_input = 0;
            if (flow.raw_json && flow.raw_json_bytes != NULL) {
                restore_opt(&kept_block, &kept_block_length, flow.raw_json_bytes, flow.raw_json_len);
                compose_field_raw = 1;
            } else {
                compose_field_raw = 0;
            }
            if (flow.csv_header != NULL) {
                if (kept_table_header == NULL || kept_table_header_id != flow.csv_header_id) {
                    restore_opt(&kept_table_header, &kept_table_header_len, flow.csv_header, flow.csv_header_len);
                    kept_table_header_id = flow.csv_header_id;
                }
            }
            if (nested_diag_path != NULL) {
                free(flow.path);
                flow.path = nested_diag_path;
                flow.path_len = nested_diag_path_len;
                nested_diag_path = NULL;
                nested_diag_path_len = 0;
            }
            (void)can_be_seconds;
        }
        flow_free(&test_val);
        /* D381. Search or count as the test only picks the path.
           A failed captured test restores the earlier result. Any
           other successful captured test replaces the result. */
        if (failed_test
            || step->kids[0].token == 13
            || step->kids[0].token == 26)
            preserve_source = 1;
    } else {
        compose_refuse(step);
    }
    if (preserve_source)
        file_source.live = incoming_live;
    else
        file_source.live = 0;
    if (preserve_source && incoming_live) {
        free(file_source.bytes);
        file_source.bytes = saved_source_bytes;
        file_source.len = saved_source_len;
        free(file_source.path);
        file_source.path = saved_source_path;
        file_source.path_len = saved_source_path_len;
        saved_source_bytes = NULL;
        saved_source_path = NULL;
    }
    free(saved_source_bytes);
    free(saved_source_path);
    /* D339. The test is not the path. A command there does not decide
       that this choose failed. A finished command with a status other
       than 0 is not a failed test. */
    if (!failed_test) {
        clear_choose_builtin_reads(step, out);
        if (out->command_failed)
            record_live_status();
    }
    out->command_failed = 0;
    out->failed_command = NULL;
    if (test_snap != NULL) {
        runtime_snap_free(test_snap);
        free(test_snap);
        test_snap = NULL;
    }
    if (form == 0) {
        /* B: T --- H --- M */
        if (held && !failed_test) { start = first + 1; end = second; }
        else { start = second + 1; end = step->nkids; }
    } else if (form == 1) {
        /* B+E: T --- H --- M --- on error E */
        if (third >= step->nkids) compose_bad_plan();
        if (failed_test) { start = third + 1; end = step->nkids; }
        else if (held) { start = first + 1; end = second; }
        else { start = second + 1; end = third; }
    } else if (form == 2) {
        /* A+X: T --- on success S --- on missing X */
        if (!failed_test) { start = first + 1; end = second; }
        else { start = second + 1; end = step->nkids; }
    } else if (form == 3) {
        /* A+E: T --- on success S --- on error E */
        if (!failed_test) { start = first + 1; end = second; }
        else { start = second + 1; end = step->nkids; }
    } else if (form == 4) {
        /* A+X+E: T --- on success S --- on missing X --- on error E */
        if (third >= step->nkids) compose_bad_plan();
        if (!failed_test) { start = first + 1; end = second; }
        else if (test_missing) { start = second + 1; end = third; }
        else { start = third + 1; end = step->nkids; }
    } else {
        compose_bad_plan();
    }
    if (!held && !failed_test)
        slot_clear_new_locals(before_test);
    else
        free(before_test);
    /* C306. The path reads the result the test left. A compare puts the
       earlier result back. The word nothing leaves no lines. */
    if (end == start + 1 && step->kids[start].kind == 1
        && step->kids[start].tag == P906_TAG_FIXED
        && same_word(step->kids[start].text, step->kids[start].text_len, "nothing")) {
        flow_produce_empty();
        return;
    }
    adopt_child(out, run_range(step->kids, start, end, last, step->token, &below, out));
    /* D339, amended. The step directly above this choose decides.
       A block, a retry, or a listen reply takes the failure.
       A last root exits 1 and keeps the command's output.
       A root that is not last does not decide the exit.
       Any other step passes the command flag up, and that step's
       own rule decides. choose yes does not change the outcome.
       An inner choose earlier on an outer path leaves the flag.
       The next step clears it, so the later steps still run. */
    if (out->command_failed) {
        if (above == 31 || above == 29 || above == 38) {
            out->failed = 1;
            if (ctx->catch_depth > 0)
                out->status_stop_step = out->failed_command;
        }
    }
    /* B4. choose yes does not swallow an exhausted retry. The kind
       stays until the real catcher or the continuation decides. */
    if (out->retry_exhausted && out->retry_kind != 0
        && !retry_failure_deferred(ctx))
        record_retry_kind(out->retry_kind);
}

/* D309. The group line is exactly the lines, and nothing else is. */
static int group_is_lines(const struct cnode *step) {
    uint32_t index;
    uint32_t text_count = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            text_count++;
        else if (step->kids[index].kind == 3)
            break;
    }
    return text_count == 1
        && !step->kids[0].quoted
        && same_word(step->kids[0].text, step->kids[0].text_len, "the lines");
}

/* True only when this repeat walks the watch batch. A quoted line, a
   second group line, or a stored name of those letters does not. */
static int walks_changed(const struct cnode *repeat) {
    struct bytes held;
    uint32_t index;
    uint32_t texts = 0;
    const struct cnode *group = NULL;
    if (repeat == NULL)
        return 0;
    for (index = 0; index < repeat->nkids; index++) {
        if (repeat->kids[index].kind == 1) {
            texts++;
            if (group == NULL)
                group = &repeat->kids[index];
        } else if (repeat->kids[index].kind == 3) {
            break;
        }
    }
    (void)held;
    if (texts != 1 || group == NULL)
        return 0;
    if (group->tag != P906_TAG_FIXED)
        return 0;
    return same_word(group->text, group->text_len, "the paths that changed");
}

/* A result phrase or a stored name is a list, one member per line.
   real means resolve_text treated the line as a name or a phrase. */
static int repeat_group_splits(const struct cnode *kid) {
    if (kid == NULL)
        return 0;
    return (kid->tag == P906_TAG_LAST
        || kid->tag == P906_TAG_MEMBER
        || kid->tag == P906_TAG_STORED
        || kid->tag == P906_TAG_STATUS
        || kid->tag == P906_TAG_BLOCK_FAILED);
}

static void flow_populate_json_array_members(struct flow_value *v);

static void do_repeat(const struct cnode *step, int last, const struct step_context *ctx,
                     struct step_result *out) {
    uint32_t step_at = 0;
    struct flow_value *members = NULL;
    size_t member_count = 0;
    size_t at;
    char *acc = NULL;
    size_t acc_len = 0;
    char *printed = NULL;
    size_t printed_len = 0;
    int saved_stopped = out->stopped;
    int completed = 0;
    int saved_ready = member_ready;
    const char *saved_member = member_bytes;
    size_t saved_member_len = member_len;
    struct flow_value saved_member_val;
    memset(&saved_member_val, 0, sizeof saved_member_val);
    flow_copy_into(&saved_member_val, &member_val);
    int saved_line_ready = line_ready;
    const char *saved_line_bytes = line_bytes;
    size_t saved_line_len = line_len;
    int saved_from_member = line_from_member;
    int saved_named = flow_named;
    int saved_changed = watch_changed_member;
    int over_lines = group_is_lines(step);
    /* Join the watched folder only while this repeat walks the changed
       paths. A nested repeat of another list uses that list's member. */
    watch_changed_member = walks_changed(step);
    member_count = repeat_members(step, &members, &step_at);
    out->stopped = 0;
    {
        struct step_context pass_ctx = *ctx;
        pass_ctx.holding++;
        pass_ctx.retry_parent = 0;
        pass_ctx.reply_direct = 0;
        for (at = 0; at < member_count; at++) {
            uint8_t *pass_slot_pres;
            if (out->stopped || out->failed)
                break;
            pass_slot_pres = slot_save_presence();
            member_bytes = members[at].bytes;
            member_len = members[at].len;
            member_ready = 1;
            flow_copy_into(&member_val, &members[at]);
            watch_changed_member = walks_changed(step) || member_val.watched_ctx;
            flow_free(&flow);
            flow_copy_into(&flow, &member_val);
            if (member_val.raw_json && member_val.raw_json_bytes != NULL) {
                restore_opt(&kept_block, &kept_block_length, member_val.raw_json_bytes, member_val.raw_json_len);
                compose_field_raw = 1;
            } else {
                compose_field_raw = 0;
            }
            if (member_val.csv_header != NULL) {
                if (kept_table_header == NULL || kept_table_header_id != member_val.csv_header_id) {
                    restore_opt(&kept_table_header, &kept_table_header_len, member_val.csv_header, member_val.csv_header_len);
                    kept_table_header_id = member_val.csv_header_id;
                }
            }
            file_source.live = 0;
            if (watch_changed_member) {
                free(watch_moved_file);
                watch_moved_file = NULL;
                watch_moved_file_len = 0;
            }
            pass_input = 1;
            flow_self_printed = 0;
            flow_result_written = 0;
            /* D321. Set this after produce-empty, which drops the mark.
               A nested repeat that is not over the lines keeps the outer line. */
            if (over_lines) {
                line_ready = 1;
                line_bytes = member_bytes;
                line_len = member_len;
                line_from_member = 1;
            } else {
                line_from_member = saved_from_member;
            }
            adopt_child(
                out,
                run_range(step->kids, step_at, step->nkids, 0, step->token, &pass_ctx, out)
            );
            /* D314. An exhausted retry is not a rejected pass. C135.
               D383, Claude amendment. The repeat swallows that retry,
               so record the failure the retry deferred or left pending. */
            if (out->failed && out->retry_exhausted) {
                if (ctx->member == 0)
                    record_retry_kind(out->retry_kind);
                out->failed = 0;
                out->retry_exhausted = 0;
            }
            slot_clear_new_locals(pass_slot_pres);
            if (out->failed || out->stopped)
                break;
            completed++;
            if (!flow_self_printed && !pass_input && !flow.quiet && flow_len > 0) {
                if (acc_len > 0 && acc[acc_len - 1] != '\n')
                    add_bytes(&acc, &acc_len, "\n", 1);
                add_bytes(&acc, &acc_len, flow_bytes, flow_len);
                if (!flow_named) {
                    if (printed_len > 0 && printed[printed_len - 1] != '\n')
                        add_bytes(&printed, &printed_len, "\n", 1);
                    add_bytes(&printed, &printed_len, flow_bytes, flow_len);
                }
            }
        }
    }
    /* D309. A nested repeat must not drop the outer line. The steps
       after it, still inside the repeat of the lines, read that member. */
    member_ready = saved_ready;
    member_bytes = saved_member;
    member_len = saved_member_len;
    flow_free(&member_val);
    member_val = saved_member_val;
    memset(&saved_member_val, 0, sizeof saved_member_val);
    line_ready = saved_line_ready;
    line_bytes = saved_line_bytes;
    line_len = saved_line_len;
    line_from_member = saved_from_member;
    flow_named = saved_named;
    out->stopped = saved_stopped;
    /* A rejected repeat with no completed pass keeps nothing.
       Claude M1. Successful zero passes still install empty text. */
    if (out->failed && completed == 0) {
        flow_drop_failed(out);
    } else {
        set_flow(acc == NULL ? "" : acc, acc_len);
    }
    /* A nested repeat whose group is not the lines does not clear
       an outer line. set_flow drops that mark. Put it back. */
    if (!over_lines)
        line_from_member = saved_from_member;
    /* A containing choice or retry can still suppress the entire result. */
    if (last && !out->failed && printed_len != acc_len) {
        flow.display = printed ? printed : dup_buf_owned("", 0);
        flow.display_len = printed_len;
        printed = NULL;
    }
    watch_changed_member = saved_changed;
    free(acc);
    free(printed);
    for (at = 0; at < member_count; at++)
        flow_free(&members[at]);
    free(members);
}

static void do_name(const struct cnode *step, int last, const struct step_context *ctx) {
    uint32_t texts = 0;
    uint32_t index;
    const struct cnode *first = NULL;
    const struct cnode *second = NULL;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind != 1)
            continue;
        if (texts == 0)
            first = &step->kids[index];
        else if (texts == 1)
            second = &step->kids[index];
        texts++;
    }
    if (first == NULL)
        compose_refuse(step);
    if (first->tag != P906_TAG_DEST || first->slot == 0)
        compose_bad_plan();
    if (texts == 1) {
        slot_set_value(first->slot, &flow);
        pass_input = 0;
    } else if (ctx->search_name && second != NULL && (step->op_form == 4 || second->tag == P906_TAG_LABEL)) {
        /* C199. The second line is a label. Each kept line replaces
           the matching line. The name holds those lines. It is not printed. */
        struct span *rows = NULL;
        size_t row_count = split_lines(
            flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows
        );
        char *held = NULL;
        size_t held_len = 0;
        size_t row;
        /* C199. The label is the letters on the page. Only the matching
           line is replaced. A stored name in those letters stays letters. */
        const char *label = second->text == NULL ? "" : second->text;
        size_t label_len = second->text_len;
        for (row = 0; row < row_count; row++) {
            size_t cursor = 0;
            while (cursor < label_len) {
                size_t remain = label_len - cursor;
                if (remain >= 2 && (label[cursor] == '{' || label[cursor] == '}')
                    && label[cursor] == label[cursor + 1]) {
                    add_bytes(&held, &held_len, label + cursor, 1);
                    cursor += 2;
                } else if (remain >= 2 && label[cursor] == '{' && label[cursor + 1] == '}') {
                    add_bytes(&held, &held_len, rows[row].text, rows[row].length);
                    cursor += 2;
                } else {
                    add_bytes(&held, &held_len, label + cursor, 1);
                    cursor++;
                }
            }
            add_bytes(&held, &held_len, "\n", 1);
        }
        free(rows);
        slot_set_bytes(first->slot, held == NULL ? "" : held, held_len);
        free(held);
    } else {
        struct flow_value v;
        int exact = 0;
        resolve_value_kid(second, &v, &exact, NULL);
        slot_append_value(first->slot, &v);
        flow_free(&v);
        (void)exact;
    }
    /* D322. The stored lines stay in the flow for the next step.
       They are not an extra write. */
    flow_named = 1;
    if (last) {
        flow_self_printed = 1;
        flow_result_written = 1;
    }
}

/* A written empty scalar contributes a blank line. A zero-line result does not. */
static void assemble_hand_lines(
    const struct cnode *step, char **out, size_t *out_len
) {
    uint32_t index;
    *out = NULL;
    *out_len = 0;
    for (index = 0; index < step->nkids; index++) {
        struct bytes got;
        int exact = 0;
        if (step->kids[index].kind != 1)
            continue;
        resolve_kid(&step->kids[index], &got, &exact, NULL);
        if (got.len > 0)
            add_bytes(out, out_len, got.data, got.len);
        if (!exact)
            add_bytes(out, out_len, "\n", 1);
    }
}

static void do_hand(const struct cnode *step, const struct step_context *ctx) {
    char *lines = NULL;
    size_t lines_len = 0;
    int quoted_seconds = step->nkids == 1 && step->kids[0].quoted;
    assemble_hand_lines(step, &lines, &lines_len);
    if (ctx->capture) {
        if (quoted_seconds)
            flow_produce_seconds(lines == NULL ? "" : lines, lines_len);
        else
            flow_produce(lines == NULL ? "" : lines, lines_len, FLOW_TEXT);
        flow_free(&cap);
        flow_copy_into(&cap, &flow);
        hand_back_happened = 1;
    } else {
        if (lines_len > 0 && write_all(1, lines, lines_len) != 0) {
            free(lines);
            fail_step("hand back a result could not write the lines", "", 0);
            return;
        }
        if (quoted_seconds)
            flow_produce_seconds(lines == NULL ? "" : lines, lines_len);
        else
            flow_produce(lines == NULL ? "" : lines, lines_len, FLOW_TEXT);
        hand_back_happened = 1;
    }
    free(lines);
    /* D331. A hand back that is not the last root still writes.
       Later steps run. The tail does not write these lines again. */
    flow_self_printed = 1;
    flow_result_written = 1;
}

static void join_reply_lines(
    const struct cnode *reply, char **body, size_t *body_len
);

static void do_fail(const struct cnode *step, const struct step_context *ctx) {
    char *body = NULL;
    size_t body_len = 0;
    uint32_t index;
    int any = 0;
    /* C224. Inside a listen, the message is the 500 body, not a line on
       standard error. That stays true when the fail sits in a block or a
       choose. C223. An earlier retry try stays quiet. C307. A block that
       holds the failure clears the body, so it is not a later 500.
       The same helper carries every other step's reason. */
    if (ctx->listen_depth > 0) {
        join_reply_lines(step, &body, &body_len);
        step_failed(body == NULL ? "" : body, body_len, 0);
        if (ctx->report)
            reply_fail_keep = 1;
        free(body);
        return;
    }
    /* Astra #2. Assemble the message even when a quiet retry will
       hold it. Choose tests still assemble through quiet_reason_depth. */
    if (ctx->listen_depth <= 0) {
        for (index = 0; index < step->nkids; index++) {
            struct bytes got;
            int exact = 0;
            if (step->kids[index].kind != 1)
                continue;
            resolve_kid(&step->kids[index], &got, &exact, NULL);
            if (got.len > 0)
                add_bytes(&body, &body_len, got.data, got.len);
            if (!exact && (got.len == 0 || got.data == NULL || got.data[got.len - 1] != '\n'))
                add_bytes(&body, &body_len, "\n", 1);
            any = 1;
        }
    }
    if (!any) {
        free(body);
        body = NULL;
        body_len = 0;
    }
    step_failed(body == NULL ? "" : body, body_len, 0);
    free(body);
}

static void do_read(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    if (step->op_form == 1) {
        /* §J2 standard input: read real fd 0 from current position to EOF. */
        char *data = NULL;
        size_t len = 0;
        if (read_all_fd(0, &data, &len) != 0) {
            fail_step("read a file could not read standard input", "", 0);
            return;
        }
        flow_produce_seconds(data == NULL ? "" : data, len);
        free(data);
        free(flow_path);
        flow_path = NULL;
        flow_path_len = 0;
        free(kept_path);
        kept_path = NULL;
        kept_path_length = 0;
        file_source.live = 0;
        return;
    }
    if (collect_step_lines(step, &lines, &count) != 0 || count < 1)
        compose_refuse(step);
    if (lines[0].length == 0
        || memchr(lines[0].text, '\n', lines[0].length) != NULL
        || memchr(lines[0].text, '\r', lines[0].length) != NULL
        || memchr(lines[0].text, '\0', lines[0].length) != NULL) {
        fail_step(
            "read a file could not read ", lines[0].text, lines[0].length
        );
        free_collected(lines, count);
        return;
    }
    errno = 0;
    if (read_a_file(lines, count, 0, 0, 0) != 0) {
        if (last_read_errno == 0) {
            struct stat st;
            if (stat(lines[0].text, &st) != 0)
                last_read_errno = errno;
        }
        fail_step(
            "read a file could not read ", lines[0].text, lines[0].length
        );
        free_collected(lines, count);
        return;
    }
    flow_produce_seconds(
        kept_file == NULL ? "" : kept_file,
        kept_file == NULL ? 0 : kept_file_length
    );
    free(flow_path);
    flow_path = malloc(lines[0].length + 1);
    if (flow_path == NULL)
        compose_oom();
    if (lines[0].length > 0)
        memcpy(flow_path, lines[0].text, lines[0].length);
    flow_path[lines[0].length] = '\0';
    flow_path_len = lines[0].length;
    free_collected(lines, count);
}

static mode_t writer_mode(const struct cnode *step) {
    const struct cnode *kid;
    const char *p;
    size_t n;
    mode_t mode = 0;
    if (step->nkids == 0)
        return (mode_t)-1;
    kid = &step->kids[step->nkids - 1];
    if (kid->kind != 1 || kid->role != P906_ROLE_MODE)
        return (mode_t)-1;
    p = kid->text;
    n = kid->text_len;
    if ((n != 10 && n != 11) || memcmp(p, "mode \"", 6) != 0 || p[n - 1] != '"')
        compose_bad_plan();
    for (size_t i = 6; i < n - 1; i++) {
        if (p[i] < '0' || p[i] > '7')
            compose_bad_plan();
        mode = (mode << 3) | (mode_t)(p[i] - '0');
    }
    if (mode > 0777)
        compose_bad_plan();
    return mode;
}

static int write_text_is_changed(const char *data, size_t len) {
    if (data == NULL)
        return 0;
    if (len == 7 && memcmp(data, "changed", 7) == 0)
        return 1;
    return len == 8 && memcmp(data, "changed\n", 8) == 0;
}

static void write_parts(const struct cnode *step, int append_mode) {
    uint32_t index;
    int exact_bytes = (!append_mode && step->op_form == 1);
    int seen_marker = 0;
    int seen_path = 0;
    int no_newline = 0;
    int show_changed = 0;
    char *path = NULL;
    size_t path_len = 0;
    char *payload = NULL;
    size_t payload_len = 0;
    const char *reason = append_mode
        ? "append could not write the file "
        : "write a file could not write the file ";
    struct j1_target t0, t;
    int missing = 0;
    int dirfd = -1;

    for (index = 0; index < step->nkids; index++) {
        struct bytes got;
        int exact = 0;
        if (step->kids[index].kind != 1 || step->kids[index].role == P906_ROLE_MODE)
            continue;
        if (exact_bytes && !seen_marker) {
            seen_marker = 1;
            continue;
        }
        if (!seen_path) {
            if (resolve_path_kid(&step->kids[index], &got) != 0) {
                fail_step(reason, got.data, got.len);
                return;
            }
            path_len = got.len;
            path = malloc(path_len + 1);
            if (path == NULL)
                compose_oom();
            if (path_len > 0)
                memcpy(path, got.data, path_len);
            path[path_len] = '\0';
            seen_path = 1;
            continue;
        }
        resolve_kid(&step->kids[index], &got, &exact, NULL);
        if (exact_bytes) {
            /* §J2 exact bytes: raw buffer and length, no conversion. */
            if (got.len > 0)
                add_bytes(&payload, &payload_len, got.data, got.len);
            break;
        }
        show_changed = watch_write_shows && !append_mode
            && write_text_is_changed(got.data, got.len);
        if (exact) {
            if (got.len > 0)
                add_bytes(&payload, &payload_len, got.data, got.len);
            if (show_changed && got.len > 0)
                (void)write_all(1, got.data, got.len);
        } else {
            if (got.len > 0)
                add_bytes(&payload, &payload_len, got.data, got.len);
            if (show_changed && got.len > 0)
                (void)write_all(1, got.data, got.len);
            if (got.len == 0 || got.data[got.len - 1] != '\n') {
                add_bytes(&payload, &payload_len, "\n", 1);
                if (show_changed)
                    (void)write_all(1, "\n", 1);
            }
        }
    }
    if (!seen_path || path == NULL) {
        free(payload);
        compose_refuse(step);
    }
    if (memchr(path, '\0', path_len) != NULL) {
        free(payload);
        fail_step(reason, path, path_len);
        free(path);
        return;
    }

    if (!append_mode) {
        if (j1_resolve(path, J1_CREATE | J1_FOR_WRITE, &missing, &t) != 0
            || j1_stage_publish_mode(path, &t, payload == NULL ? "" : payload,
                                payload_len, J1_CREATE | J1_FOR_WRITE, writer_mode(step)) != 0) {
            j1_target_free(&t);
            free(payload);
            fail_step(reason, path, path_len);
            free(path);
            return;
        }
        j1_target_free(&t);
        free(payload);
        free(path);
        flow_produce_empty();
        return;
    }

    /* §J1/E2 parallel file append: parent-directory flock (O_RDONLY|O_DIRECTORY|O_CLOEXEC).
       NO unlocked fallback. */
    if (j1_resolve(path, J1_CREATE | J1_FOR_WRITE, &missing, &t0) != 0) {
        free(payload);
        fail_step(reason, path, path_len);
        free(path);
        return;
    }
    if (j1_lock_parent_dir(&t0, &dirfd) != 0) {
        j1_target_free(&t0);
        free(payload);
        fail_step(reason, path, path_len);
        free(path);
        return;
    }
    if (j1_verify_locked_parent(dirfd, path, J1_CREATE | J1_FOR_WRITE, &missing, &t0, &t) != 0) {
        j1_unlock_parent_dir(dirfd);
        j1_target_free(&t0);
        free(payload);
        fail_step(reason, path, path_len);
        free(path);
        return;
    }
    j1_target_free(&t0);
    {
        char *old = NULL;
        size_t old_len = 0;
        char *combined = NULL;
        size_t combined_len;
        if (t.exists) {
            if (j1_read_file_exact(t.resolved, &old, &old_len) != 0) {
                j1_unlock_parent_dir(dirfd);
                j1_target_free(&t);
                free(payload);
                fail_step("append could not read the file ", path, path_len);
                free(path);
                return;
            }
        }
        if (payload_len > (size_t)-1 - old_len) {
            free(old);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(payload);
            fail_step(reason, path, path_len);
            free(path);
            return;
        }
        combined_len = old_len + payload_len;
        combined = malloc(combined_len == 0 ? 1 : combined_len);
        if (combined == NULL) {
            free(old);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            free(payload);
            compose_oom();
        }
        if (old_len > 0)
            memcpy(combined, old, old_len);
        if (payload_len > 0)
            memcpy(combined + old_len, payload, payload_len);
        free(old);
        free(payload);
        if (j1_stage_publish(path, &t, combined, combined_len, J1_CREATE | J1_FOR_WRITE) != 0) {
            free(combined);
            j1_unlock_parent_dir(dirfd);
            j1_target_free(&t);
            fail_step(reason, path, path_len);
            free(path);
            return;
        }
        free(combined);
    }
    j1_unlock_parent_dir(dirfd);
    j1_target_free(&t);
    free(path);
    flow_produce_empty();
}

static int compare_names(const void *left, const void *right) {
    return strcmp(*(char *const *)left, *(char *const *)right);
}

static void do_list(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    char *folder;
    DIR *dir;
    struct dirent *entry;
    char **names = NULL;
    size_t found = 0;
    size_t index;
    char *out = NULL;
    size_t out_len = 0;
    if (collect_step_lines(step, &lines, &count) != 0) {
        free_collected(lines, count);
        compose_oom();
    }
    if (count == 0) {
        folder = copy_span(".", 1);
    } else {
        folder = copy_span(lines[0].text, lines[0].length);
    }
    if (folder == NULL) {
        free_collected(lines, count);
        compose_oom();
    }
    dir = opendir(folder);
    if (dir == NULL) {
        fail_step("list a directory could not read ", folder, strlen(folder));
        free(folder);
        free_collected(lines, count);
        return;
    }
    errno = 0;
    while ((entry = readdir(dir)) != NULL) {
        char **grown;
        size_t nlen;
        errno = 0;
        if (strcmp(entry->d_name, ".") == 0 || strcmp(entry->d_name, "..") == 0)
            continue;
        nlen = strlen(entry->d_name);
        if (memchr(entry->d_name, '\n', nlen) != NULL) {
            errno = EINVAL;
            break;
        }
        if (found == (size_t)-1 || found + 1 > (size_t)-1 / sizeof *names)
            compose_oom();
        grown = realloc(names, (found + 1) * sizeof *names);
        if (grown == NULL)
            compose_oom();
        names = grown;
        names[found] = copy_span(entry->d_name, nlen);
        if (names[found] == NULL)
            compose_oom();
        found++;
    }
    if (errno != 0) {
        size_t nfail;
        closedir(dir);
        for (nfail = 0; nfail < found; nfail++)
            free(names[nfail]);
        free(names);
        fail_step("list a directory could not read ", folder, strlen(folder));
        free(folder);
        free_collected(lines, count);
        return;
    }
    closedir(dir);
    free(folder);
    qsort(names, found, sizeof *names, compare_names);
    for (index = 0; index < found; index++) {
        add_bytes(&out, &out_len, names[index], strlen(names[index]));
        add_bytes(&out, &out_len, "\n", 1);
        free(names[index]);
    }
    free(names);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("each file that was found");
    free_collected(lines, count);
}

static void do_find_name(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    if (find_files_by_name(lines, count, 4) != 0) {
        free_collected(lines, count);
        step_rejected();
        return;
    }
    free_collected(lines, count);
    set_flow(
        kept_block == NULL ? "" : kept_block,
        kept_block == NULL ? 0 : kept_block_length
    );
    remember_flow("each file that was found");
}

static void do_search(const struct cnode *step, const struct step_context *ctx,
                     struct step_result *out) {
    struct result_line *needles = NULL;
    size_t needle_count = 0;
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    char *matched = NULL;
    size_t matched_len = 0;
    struct flow_value pre_search = flow_save();
    const char *source = flow_bytes == NULL ? "" : flow_bytes;
    size_t source_len = flow_len;
    if (pass_input && member_ready) {
        source = member_bytes == NULL ? "" : member_bytes;
        source_len = member_len;
    }
    if (collect_texts(step, &needles, &needle_count) != 0)
        compose_oom();
    for (index = 0; index < needle_count; index++) {
        if (needles[index].length > 0 && needles[index].text[needles[index].length - 1] == '\n')
            needles[index].length--;
    }
    row_count = split_lines(source, source_len, &rows);
    for (index = 0; index < row_count; index++) {
        size_t needle;
        int hit = 0;
        for (needle = 0; needle < needle_count; needle++) {
            if (line_contains(
                    rows[index].text, rows[index].length,
                    needles[needle].text, needles[needle].length
                )) {
                hit = 1;
                break;
            }
        }
        if (!hit)
            continue;
        add_bytes(&matched, &matched_len, rows[index].text, rows[index].length);
        add_bytes(&matched, &matched_len, "\n", 1);
    }
    free(rows);
    set_flow(matched == NULL ? "" : matched, matched_len);
    free(matched);
    remember_flow("matching lines");
    {
        struct step_context name_ctx = *ctx;
        const struct step_context *saved_active = active_ctx;
        struct flow_value matches_val = flow_save();
        name_ctx.search_name = 1;
        active_ctx = &name_ctx;
        for (index = 0; index < step->nkids; index++) {
            const struct cnode *ch = &step->kids[index];
            if (ch->kind != 3)
                continue;
            if (ch->token == 4 && ch->op_form != 4) {
                uint32_t tc = 0, ci;
                for (ci = 0; ci < ch->nkids; ci++)
                    if (ch->kids[ci].kind == 1) tc++;
                if (tc == 2) {
                    struct flow_value env_src;
                    memset(&env_src, 0, sizeof env_src);
                    flow_copy_into(&env_src, from_last_active ? &from_saved_last : &pre_search);
                    flow_free(&flow);
                    flow = env_src;
                    adopt_child(out, run_under(name_ctx, step->token, ch, 0, out));
                    flow_free(&flow);
                    flow_copy_into(&flow, &matches_val);
                    continue;
                }
            }
            adopt_child(out, run_under(name_ctx, step->token, ch, 0, out));
        }
        flow_free(&matches_val);
        active_ctx = saved_active;
    }
    flow_free(&pre_search);
}

static size_t *line_delim_prefix(const char *delim, size_t length) {
    if (length == 0 || length > (size_t)-1 / sizeof(size_t)) compose_oom();
    size_t *prefix = malloc(length * sizeof *prefix);
    if (prefix == NULL) compose_oom();
    prefix[0] = 0;
    for (size_t i = 1, matched = 0; i < length; i++) {
        while (matched && delim[i] != delim[matched]) matched = prefix[matched - 1];
        if (delim[i] == delim[matched]) matched++;
        prefix[i] = matched;
    }
    return prefix;
}

static int extract_sort_field(
    const char *row, size_t row_len,
    int use_spaces, const char *delim, size_t delim_len, const size_t *prefix,
    long long wanted_field,
    const char **out_text, size_t *out_len
) {
    long long field = 1;
    size_t pos = 0;
    if (wanted_field < 1)
        return 0;
    if (use_spaces) {
        while (pos < row_len && row[pos] == ' ')
            pos++;
        while (pos < row_len) {
            size_t start = pos;
            while (pos < row_len && row[pos] != ' ')
                pos++;
            if (field == wanted_field) {
                *out_text = row + start;
                *out_len = pos - start;
                return 1;
            }
            field++;
            while (pos < row_len && row[pos] == ' ')
                pos++;
        }
        return 0;
    }
    if (delim_len == 0)
        return 0;
    for (;;) {
        size_t start = pos;
        size_t found = row_len;
        size_t match = find_block_linear(row, row_len, pos, delim, delim_len, prefix);
        if (match != (size_t)-1) found = match;
        if (field == wanted_field) {
            *out_text = row + start;
            *out_len = found - start;
            return 1;
        }
        if (found == row_len)
            return 0;
        pos = found + delim_len;
        field++;
    }
}

static int positive_number(const char *text, size_t len, long long *number) {
    strip_one_nl(&text, &len);
    return whole_number_text(text, len, number) && *number > 0;
}

static int valid_delimiter(const char *text, size_t *len) {
    strip_one_nl(&text, len);
    return *len && !memchr(text, '\n', *len) && !memchr(text, '\0', *len);
}

struct composed_sort_entry {
    struct span row;
    long long number;
    size_t orig;
    int numeric;
    int reverse;
};

static int compare_composed_sort(const void *left, const void *right) {
    const struct composed_sort_entry *a = left, *b = right;
    int order;
    if (a->numeric)
        order = a->number < b->number ? -1 : a->number > b->number ? 1 : 0;
    else
        order = order_bytes(a->row.text, a->row.length, b->row.text, b->row.length);
    if (order != 0)
        return a->reverse ? -order : order;
    return a->orig < b->orig ? -1 : a->orig > b->orig ? 1 : 0;
}

static void do_sort(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    int reverse = 0;
    int force_numeric = 0;
    int has_field = 0;
    int use_spaces = 0;
    const char *delim = "";
    size_t delim_len = 0;
    long long field_num = 0;
    int numeric = 1;
    long long *numbers;
    struct composed_sort_entry *entries;
    char *out = NULL;
    size_t out_len = 0;
    uint8_t form = step->op_form;
    size_t *field_prefix = NULL;

    if (collect_step_lines(step, &lines, &count) != 0 || count < 1) {
        free_collected(lines, count);
        compose_refuse(step);
    }
    if (form == 0) {
        reverse = 0;
    } else if (form == 1) {
        reverse = 1;
    } else if (form == 2) {
        force_numeric = 1;
        reverse = 0;
    } else if (form == 3) {
        force_numeric = 1;
        reverse = 1;
    } else if (form == 4 || form == 5) {
        force_numeric = 1;
        reverse = (form == 5);
        has_field = 1;
        if (count != 3) {
            free_collected(lines, count);
            compose_refuse(step);
        }
        use_spaces = step->kids[1].tag == P906_TAG_FIXED;
        delim = lines[1].text;
        delim_len = lines[1].length;
        if (!use_spaces && !valid_delimiter(delim, &delim_len)) {
            free_collected(lines, count);
            fail_step("sort lines could not use delimiter", "", 0);
            return;
        }
        if (!positive_number(lines[2].text, lines[2].length, &field_num)) {
            free_collected(lines, count);
            fail_step("sort lines could not use positive number", "", 0);
            return;
        }
    } else {
        free_collected(lines, count);
        compose_refuse(step);
    }

    if (has_field && !use_spaces) field_prefix = line_delim_prefix(delim, delim_len);
    row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
    numbers = calloc(row_count == 0 ? 1 : row_count, sizeof *numbers);
    if (numbers == NULL) {
        free(rows);
        free_collected(lines, count);
        compose_oom();
    }
    for (index = 0; index < row_count; index++) {
        const char *key = rows[index].text;
        size_t key_len = rows[index].length;
        int ok = 1;
        if (has_field) {
            ok = extract_sort_field(
                rows[index].text, rows[index].length,
                use_spaces, delim, delim_len, field_prefix, field_num,
                &key, &key_len
            );
        }
        if (!ok || !whole_number_text(key, key_len, &numbers[index])) {
            if (force_numeric) {
                char msg[160];
                int n;
                if (has_field) {
                    n = snprintf(
                        msg, sizeof msg,
                        "sort lines expected a whole number in field %lld of input row %zu",
                        field_num, index + 1
                    );
                } else {
                    n = snprintf(
                        msg, sizeof msg,
                        "sort lines expected a whole number in input row %zu",
                        index + 1
                    );
                }
                free(rows);
                free(numbers);
                free(field_prefix);
                free_collected(lines, count);
                if (n < 0 || (size_t)n >= sizeof msg)
                    compose_oom();
                fail_step(msg, "", 0);
                return;
            }
            numeric = 0;
        }
    }
    if (row_count > (size_t)-1 / sizeof *entries)
        compose_oom();
    entries = malloc((row_count == 0 ? 1 : row_count) * sizeof *entries);
    if (entries == NULL)
        compose_oom();
    for (index = 0; index < row_count; index++) {
        entries[index].row = rows[index];
        entries[index].number = numbers[index];
        entries[index].orig = index;
        entries[index].numeric = numeric;
        entries[index].reverse = reverse;
    }
    qsort(entries, row_count, sizeof *entries, compare_composed_sort);
    for (index = 0; index < row_count; index++) {
        add_bytes(&out, &out_len, entries[index].row.text, entries[index].row.length);
        add_bytes(&out, &out_len, "\n", 1);
    }
    free(entries);
    free(rows);
    free(numbers);
    free(field_prefix);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("the sorted lines");
    free_collected(lines, count);
}

static void do_replace(const struct cnode *step) {
    uint32_t start = step->op_form == 1;
    uint32_t cut = dash_at(step, 0);
    struct result_line *lines = NULL;
    struct cnode values = *step;
    size_t count, old_count, index;
    const char *path;
    size_t path_len;
    if (cut >= step->nkids || cut <= start)
        compose_refuse(step);
    old_count = cut - start;
    /* collect_texts skips the separator and owns every line, even after
       subsequent resolutions have recycled all the scratch buffers. */
    values.kids += start;
    values.nkids -= start;
    if (collect_texts(&values, &lines, &count) != 0)
        compose_oom();
    for (index = 0; index < count; index++)
        strip_one_nl(&lines[index].text, &lines[index].length);
    if (old_count == 1 && lines[0].length == 0) {
        free_collected(lines, count);
        fail_step("replace text could not write the lines", "", 0);
        return;
    }
    if (step->op_form == 0) {
        char *result = NULL;
        size_t length = 0;
        if (replace_bytes(lines, count, old_count, flow_bytes, flow_len, &result, &length))
            compose_oom();
        set_flow(result == NULL ? "" : result, length);
        free(result);
        free_collected(lines, count);
        return;
    }
    restore_file_source();
    if (!file_source.live) {
        free_collected(lines, count);
        fail_step("replace text could not write the file ", "", 0);
        return;
    }
    if (replace_text(lines, count, old_count, 0, NULL, 0, 0, 0) != 0) {
        path = kept_path == NULL ? "" : kept_path;
        path_len = kept_path == NULL ? 0 : kept_path_length;
        free_collected(lines, count);
        fail_step("replace text could not write the file ", path, path_len);
        return;
    }
    free_collected(lines, count);
    set_flow(
        kept_file == NULL ? "" : kept_file,
        kept_file == NULL ? 0 : kept_file_length
    );
    flow.committed = 1;
    member_committed = 1;
}

static void do_split(const struct cnode *step) {
    uint32_t dashes = 0;
    uint32_t index;
    uint32_t cut = 0;
    char *out = NULL;
    size_t out_len = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 2) {
            dashes++;
            cut = index;
        }
    }
    if (dashes == 0) {
        assemble_hand_lines(step, &out, &out_len);
        set_flow(out == NULL ? "" : out, out_len);
        free(out);
        return;
    }
    {
        char *block = NULL;
        size_t block_len = 0;
        char *delim = NULL;
        size_t delim_len = 0;
        int any_before = 0;
        size_t at = 0;
        for (index = 0; index < cut; index++) {
            struct bytes got;
            int exact = 0;
            if (step->kids[index].kind != 1)
                continue;
            if (any_before)
                add_bytes(&block, &block_len, "\n", 1);
            any_before = 1;
            resolve_kid(&step->kids[index], &got, &exact, NULL);
            add_bytes(&block, &block_len, got.data, got.len);
            (void)exact;
        }
        for (index = cut + 1; index < step->nkids; index++) {
            struct bytes got;
            int exact = 0;
            if (step->kids[index].kind != 1)
                continue;
            resolve_kid(&step->kids[index], &got, &exact, NULL);
            add_bytes(&delim, &delim_len, got.data, got.len);
            (void)exact;
        }
        if (!any_before) {
            free(block);
            block = NULL;
            block_len = 0;
            add_bytes(&block, &block_len, flow_bytes == NULL ? "" : flow_bytes, flow_len);
        }
        if (!valid_delimiter(delim, &delim_len)) {
            free(block);
            free(delim);
            fail_step("split and join lines could not use delimiter", "", 0);
            return;
        } else {
            size_t *prefix = NULL;
            if (delim_len > (size_t)-1 / sizeof *prefix
                || (prefix = malloc(delim_len * sizeof *prefix)) == NULL) {
                free(block);
                free(delim);
                compose_oom();
            }
            prefix[0] = 0;
            for (size_t i = 1, matched = 0; i < delim_len; i++) {
                while (matched && delim[i] != delim[matched])
                    matched = prefix[matched - 1];
                if (delim[i] == delim[matched])
                    matched++;
                prefix[i] = matched;
            }
            while (at <= block_len) {
                size_t end = find_block_linear(
                    block, block_len, at, delim, delim_len, prefix
                );
                if (end == (size_t)-1)
                    end = block_len;
                add_bytes(&out, &out_len, block + at, end - at);
                add_bytes(&out, &out_len, "\n", 1);
                if (end >= block_len)
                    break;
                at = end + delim_len;
            }
            free(prefix);
        }
        free(block);
        free(delim);
        set_flow(out == NULL ? "" : out, out_len);
        free(out);
    }
}

/* D342, amended. The value after the first = may be a stored name or a
   phrase. A value in quotes is those letters, with the quote pair
   removed, and is not resolved. A trailing line break on a resolved
   value is not part of the value. */
static void expand_env_values(struct result_line *lines, size_t count) {
    size_t index;
    if (lines == NULL)
        return;
    for (index = 0; index < count; index++) {
        const char *text = lines[index].text == NULL ? "" : lines[index].text;
        size_t len = lines[index].length;
        size_t at;
        struct bytes got;
        int no_newline = 0;
        int real = 0;
        char *built;
        size_t value_len;
        for (at = 0; at < len; at++) {
            if (text[at] == '=')
                break;
        }
        if (at >= len)
            continue;
        value_len = len - at - 1;
        /* Option 1. MARK="blue" sets blue. MARK="color" stays the
           letters color even when a stored name color exists. */
        if (value_len >= 2
            && text[at + 1] == '"'
            && text[at + value_len] == '"') {
            size_t middle = value_len - 2;
            built = malloc(at + 1 + middle + 1);
            if (built == NULL)
                compose_oom();
            if (at > 0)
                memcpy(built, text, at);
            built[at] = '=';
            if (middle > 0)
                memcpy(built + at + 1, text + at + 2, middle);
            built[at + 1 + middle] = '\0';
            free((void *)lines[index].text);
            lines[index].text = built;
            lines[index].length = at + 1 + middle;
            continue;
        }
        resolve_text(text + at + 1, value_len, &got, &no_newline, &real);
        if (!real)
            continue;
        value_len = got.len;
        if (value_len > 0 && got.data != NULL && got.data[value_len - 1] == '\n')
            value_len--;
        built = malloc(at + 1 + value_len + 1);
        if (built == NULL)
            compose_oom();
        if (at > 0)
            memcpy(built, text, at);
        built[at] = '=';
        if (value_len > 0 && got.data != NULL)
            memcpy(built + at + 1, got.data, value_len);
        built[at + 1 + value_len] = '\0';
        free((void *)lines[index].text);
        lines[index].text = built;
        lines[index].length = at + 1 + value_len;
    }
}

static int collect_env_lines(
    const struct cnode *env_step, struct result_line **lines, size_t *count
) {
    uint32_t i;
    size_t n = 0;
    size_t at = 0;
    *lines = NULL;
    *count = 0;
    if (env_step == NULL)
        return 0;
    for (i = 0; i < env_step->nkids; i++) {
        if (env_step->kids[i].kind == 1)
            n++;
    }
    if (n == 0)
        return 0;
    *lines = calloc(n, sizeof **lines);
    if (*lines == NULL)
        compose_oom();
    for (i = 0; i < env_step->nkids; i++) {
        const struct cnode *k = &env_step->kids[i];
        if (k->kind != 1)
            continue;
        if (k->prefix != NULL && k->prefix_len > 0) {
            struct bytes got;
            int no_nl = 0, real = 0;
            size_t vlen;
            char *built;
            resolve_kid(k, &got, &no_nl, &real);
            vlen = got.len;
            if (real && vlen > 0 && got.data != NULL && got.data[vlen - 1] == '\n')
                vlen--;
            built = malloc(k->prefix_len + 1 + vlen + 1);
            if (built == NULL)
                compose_oom();
            memcpy(built, k->prefix, k->prefix_len);
            built[k->prefix_len] = '=';
            if (vlen > 0 && got.data != NULL)
                memcpy(built + k->prefix_len + 1, got.data, vlen);
            built[k->prefix_len + 1 + vlen] = '\0';
            (*lines)[at].text = built;
            (*lines)[at].length = k->prefix_len + 1 + vlen;
        } else {
            (*lines)[at].text = dup_buf_owned(k->text == NULL ? "" : k->text, k->text_len);
            (*lines)[at].length = k->text_len;
        }
        at++;
    }
    *count = at;
    return 0;
}

static const struct cnode *env_child(const struct cnode *step) {
    uint32_t index;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 3 && step->kids[index].token == 24)
            return &step->kids[index];
    }
    return NULL;
}

/* D382. Unquoted the moved file is the destination the preceding move
   or copy wrote. A stored name of those letters still wins. Quoted
   the moved file stays letters unless that stored name exists. */
static void resolve_moved_file(
    const struct cnode *step, struct result_line *lines, size_t count
) {
    uint32_t index;
    size_t at = 0;
    static const char words[] = "the moved file";
    const size_t words_len = sizeof words - 1;
    if (watch_folder == NULL || lines == NULL)
        return;
    for (index = 0; index < step->nkids; index++) {
        const struct cnode *kid = &step->kids[index];
        struct bytes held;
        const char *use = NULL;
        size_t use_len = 0;
        char *copy;
        if (kid->kind != 1)
            continue;
        if (at >= count)
            break;
        if (
            lines[at].length == words_len
            && lines[at].text != NULL
            && memcmp(lines[at].text, words, words_len) == 0
        ) {
            (void)held;
            if (kid->tag == P906_TAG_FIXED && watch_moved_file != NULL) {
                use = watch_moved_file;
                use_len = watch_moved_file_len;
            }
            if (use != NULL) {
                copy = malloc(use_len + 1);
                if (copy == NULL)
                    compose_oom();
                if (use_len > 0)
                    memcpy(copy, use, use_len);
                copy[use_len] = '\0';
                free((void *)lines[at].text);
                lines[at].text = copy;
                lines[at].length = use_len;
            }
        }
        at++;
    }
}

static void remember_moved_file(const char *path, size_t length) {
    char *copy;
    if (watch_folder == NULL)
        return;
    copy = malloc(length + 1);
    if (copy == NULL)
        compose_oom();
    if (length > 0 && path != NULL)
        memcpy(copy, path, length);
    copy[length] = '\0';
    free(watch_moved_file);
    watch_moved_file = copy;
    watch_moved_file_len = length;
}

static struct result_line command_executable;

static int do_command(const struct cnode *step, int finish) {
    struct result_line *lines = NULL;
    size_t count = 0;
    struct result_line *env = NULL;
    size_t env_count = 0;
    const struct cnode *env_step = env_child(step);
    int rc;
    if (collect_texts(step, &lines, &count) != 0 || count < 1)
        compose_refuse(step);
    resolve_moved_file(step, lines, count);
    if (env_step != NULL && collect_env_lines(env_step, &env, &env_count) != 0)
        compose_oom();
    rc = run_a_command(lines, count, 0, finish, env, env_count);
    /* A delayed diagnostic can outlive the declaring block or retry attempt. */
    free((void *)command_executable.text);
    command_executable = lines[0];
    lines[0].text = NULL;
    if (rc == 0)
        flow_produce(kept_output, kept_output == NULL ? 0 : kept_output_length, FLOW_TEXT);
    free_collected(lines, count);
    free_collected(env, env_count);
    file_source.live = 0;
    return rc;
}

static void do_wait(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    if (collect_texts(step, &lines, &count) != 0)
        compose_oom();
    if (count == 1 && lines[0].length > 0 && lines[0].text != NULL
        && lines[0].text[lines[0].length - 1] == '\n')
        lines[0].length--;
    if (wait_seconds(lines, count, 0) != 0) {
        fail_step(
            "wait could not pause for ",
            count > 0 ? lines[0].text : "",
            count > 0 ? lines[0].length : 0
        );
        free_collected(lines, count);
        return;
    }
    free_collected(lines, count);
    flow_produce_empty();
}

static void do_count(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *text;
    size_t text_len;
    struct span *words = NULL;
    size_t word_count = 0;
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    unsigned long long total = 0;
    char digits[32];
    int wrote;
    if (collect_texts(step, &lines, &count) != 0 || count > 1)
        compose_refuse(step);
    if (count == 0) {
        row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
        free(rows);
        free_collected(lines, count);
        wrote = snprintf(digits, sizeof digits, "%zu\n", row_count);
        if (wrote < 1)
            compose_oom();
        set_flow(digits, (size_t)wrote);
        return;
    }
    text = lines[0].text;
    text_len = lines[0].length;
    /* The checker validates the prefix and nonempty terms. Match the
       longest separator first, preserving internal spaces in each term. */
    if (text_len > 15 && !memcmp(text + text_len - 6, " lines", 6))
        text_len -= 6;
    for (size_t start = 9, at = start; at <= text_len; at++) {
        size_t left = text_len - at;
        size_t sep = left >= 6 && !memcmp(text + at, ", and ", 6) ? 6
            : left >= 5 && !memcmp(text + at, " and ", 5) ? 5
            : left >= 2 && !memcmp(text + at, ", ", 2) ? 2 : 0;
        if (left && !sep)
            continue;
        struct span *grown = realloc(words, (word_count + 1) * sizeof *words);
        if (!grown)
            compose_oom();
        words = grown;
        words[word_count].text = text + start;
        words[word_count++].length = at - start;
        if (!left)
            break;
        start = at + sep;
        at = start - 1;
    }
    /* D325. Count reads the previous result. No earlier result counts 0.
       The hidden output of the last command is not this text. */
    row_count = split_lines(
        flow_bytes == NULL ? "" : flow_bytes,
        flow_len,
        &rows
    );
    for (index = 0; index < row_count; index++) {
        size_t word;
        int match = 0;
        for (word = 0; word < word_count; word++) {
            if (words[word].length == 0)
                continue;
            if (line_contains(
                    rows[index].text, rows[index].length,
                    words[word].text, words[word].length))
                match = 1;
        }
        if (match)
            total++;
    }
    free(rows);
    free(words);
    free_collected(lines, count);
    wrote = snprintf(digits, sizeof digits, "%llu\n", total);
    if (wrote < 1)
        compose_oom();
    set_flow(digits, (size_t)wrote);
}

static void free_collected(struct result_line *lines, size_t count);

/* Ordinary math owns the collect_texts array. Nested math owns each
   eval_child string. The stack array built is never freed. */
static void drop_math_lines(struct result_line *lines, size_t count, int nested) {
    size_t at;
    if (lines == NULL)
        return;
    if (!nested) {
        free_collected(lines, count);
        return;
    }
    for (at = 0; at < count; at++)
        free((void *)lines[at].text);
}

static void do_math(const struct cnode *step, const struct step_context *ctx,
                   struct step_result *out) {
    struct result_line *lines = NULL;
    struct result_line built[3];
    size_t count = 0;
    long long left = 0;
    long long right = 0;
    long long result = 0;
    __int128 wide;
    char digits[40];
    int wrote;
    int nested = 0;
    uint32_t index;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 3)
            nested = 1;
    }
    if (nested) {
        int got = 0;
        for (index = 0; index < step->nkids && got < 3; index++) {
            const char *value;
            size_t len;
            if (step->kids[index].kind == 2)
                continue;
            /* D374. The operator stays the letters on the page. */
            if (got == 2 && step->kids[index].kind == 1) {
                value = own_bytes(
                    step->kids[index].text == NULL ? "" : step->kids[index].text,
                    step->kids[index].text_len
                );
                len = step->kids[index].text_len;
            } else
                eval_child(&step->kids[index], &value, &len, ctx, out);
            built[got].text = value;
            built[got].length = len;
            got++;
            if (out->failed) {
                drop_math_lines(built, (size_t)got, 1);
                return;
            }
        }
        if (got != 3) {
            drop_math_lines(built, (size_t)got, 1);
            compose_refuse(step);
        }
        lines = built;
        count = 3;
    } else {
        if (collect_step_lines(step, &lines, &count) != 0) {
            free_collected(lines, count);
            compose_oom();
        }
        if (count != 3) {
            free_collected(lines, count);
            compose_refuse(step);
        }
    }
    /* C307. One trailing line break is not part of the number. */
    if (lines[0].length > 0 && lines[0].text[lines[0].length - 1] == '\n')
        lines[0].length--;
    if (lines[1].length > 0 && lines[1].text[lines[1].length - 1] == '\n')
        lines[1].length--;
    if (!whole_number_text(lines[0].text, lines[0].length, &left)) {
        fail_step("math could not use ", lines[0].text, lines[0].length);
        drop_math_lines(lines, count, nested);
        return;
    }
    if (!whole_number_text(lines[1].text, lines[1].length, &right)) {
        fail_step("math could not use ", lines[1].text, lines[1].length);
        drop_math_lines(lines, count, nested);
        return;
    }
    if (same_word(lines[2].text, lines[2].length, "add"))
        wide = (__int128)left + (__int128)right;
    else if (same_word(lines[2].text, lines[2].length, "subtract"))
        wide = (__int128)left - (__int128)right;
    else if (same_word(lines[2].text, lines[2].length, "multiply"))
        wide = (__int128)left * (__int128)right;
    else if (same_word(lines[2].text, lines[2].length, "divide")) {
        if (right == 0) {
            step_failed("math could not divide by zero\n", 30, 0);
            drop_math_lines(lines, count, nested);
            return;
        }
        wide = (__int128)left / (__int128)right;
    } else if (same_word(lines[2].text, lines[2].length, "modulo")) {
        if (right == 0) {
            step_failed("math could not divide by zero\n", 30, 0);
            drop_math_lines(lines, count, nested);
            return;
        }
        wide = (__int128)left % (__int128)right;
    } else if (same_word(lines[2].text, lines[2].length, "least"))
        wide = left < right ? left : right;
    else if (same_word(lines[2].text, lines[2].length, "greatest"))
        wide = left > right ? left : right;
    else {
        drop_math_lines(lines, count, nested);
        compose_refuse(step);
    }
    if (wide > (__int128)9223372036854775807LL || wide < -((__int128)9223372036854775807LL) - 1) {
        step_failed("math could not use the result\n", 30, 0);
        drop_math_lines(lines, count, nested);
        return;
    }
    result = (long long)wide;
    wrote = snprintf(digits, sizeof digits, "%lld\n", result);
    if (wrote < 1) {
        drop_math_lines(lines, count, nested);
        compose_oom();
    }
    flow_produce_seconds(digits, (size_t)wrote);
    drop_math_lines(lines, count, nested);
}

static void do_take(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    long long field = 0;
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    char *out = NULL;
    size_t out_len = 0;
    int spaces;
    size_t *prefix = NULL;
    if (collect_step_lines(step, &lines, &count) != 0 || count != 2)
        compose_refuse(step);
    spaces = step->kids[0].tag == P906_TAG_FIXED;
    if (!spaces && !valid_delimiter(lines[0].text, &lines[0].length)) {
        free_collected(lines, count);
        fail_step("take a field could not use delimiter", "", 0);
        return;
    }
    if (!positive_number(lines[1].text, lines[1].length, &field)) {
        free_collected(lines, count);
        fail_step("take a field could not use positive number", "", 0);
        return;
    }
    if (!spaces) prefix = line_delim_prefix(lines[0].text, lines[0].length);
    row_count = split_lines(flow_bytes, flow_len, &rows);
    for (index = 0; index < row_count; index++) {
        const char *cell;
        size_t len;
        if (extract_sort_field(rows[index].text, rows[index].length, spaces,
                               lines[0].text, lines[0].length, prefix, field, &cell, &len))
            add_bytes(&out, &out_len, cell, len);
        add_bytes(&out, &out_len, "\n", 1);
    }
    free(prefix);
    free_collected(lines, count);
    free(rows);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("the column");
}

static size_t row_fields(const char *row, size_t len, int spaces,
                         const char *delim, size_t delim_len, const size_t *prefix) {
    size_t count = 0, pos = 0;
    if (spaces) {
        while (pos < len) {
            while (pos < len && row[pos] == ' ') pos++;
            if (pos == len) break;
            count++;
            while (pos < len && row[pos] != ' ') pos++;
        }
    } else {
        count = 1;
        while (pos < len) {
            size_t found = find_block_linear(row, len, pos, delim, delim_len, prefix);
            if (found == (size_t)-1) break;
            count++;
            pos = found + delim_len;
        }
    }
    return count;
}

static void do_keep(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    long long want = 0;
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    size_t start;
    int last;
    char *out = NULL;
    size_t out_len = 0;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_refuse(step);
    if (step->op_form >= 2) {
        long long field;
        int spaces;
        const char *delim;
        size_t delim_len;
        size_t *prefix = NULL;
        const char *value = NULL;
        size_t value_len = 0;
        if (count != (step->op_form == 2 ? 4u : 3u)) compose_refuse(step);
        spaces = step->kids[1].tag == P906_TAG_FIXED;
        delim = lines[1].text;
        delim_len = lines[1].length;
        if (!spaces && !valid_delimiter(delim, &delim_len)) {
            free_collected(lines, count);
            fail_step("keep lines could not use delimiter", "", 0);
            return;
        }
        if (!positive_number(lines[2].text, lines[2].length, &field)) {
            free_collected(lines, count);
            fail_step("keep lines could not use positive number", "", 0);
            return;
        }
        if (step->op_form == 2) {
            value = lines[3].text;
            value_len = lines[3].length;
            strip_one_nl(&value, &value_len);
        }
        if (!spaces) prefix = line_delim_prefix(delim, delim_len);
        row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
        if (step->op_form == 3 && row_count == 0) {
            free(rows);
            free(prefix);
            free_collected(lines, count);
            fail_step("keep lines expected input row 1", "", 0);
            return;
        }
        for (index = 0; index < row_count; index++) {
            if (step->op_form == 3) {
                if (rows[index].length == 0 || row_fields(rows[index].text, rows[index].length,
                        spaces, delim, delim_len, prefix) != (size_t)field) {
                    char msg[96];
                    snprintf(msg, sizeof msg, "keep lines expected %lld fields in input row %zu", field, index + 1);
                    free(rows);
                    free(prefix);
                    free_collected(lines, count);
                    fail_step(msg, "", 0);
                    return;
                }
            } else {
                const char *got;
                size_t got_len;
                if (!extract_sort_field(rows[index].text, rows[index].length,
                        spaces, delim, delim_len, prefix, field, &got, &got_len)
                    || got_len != value_len || memcmp(got, value, got_len) != 0)
                    continue;
            }
            add_bytes(&out, &out_len, rows[index].text, rows[index].length);
            add_bytes(&out, &out_len, "\n", 1);
        }
        free(rows);
        free(prefix);
        set_flow(out == NULL ? "" : out, out_len);
        free(out);
        remember_flow("the kept lines");
        free_collected(lines, count);
        return;
    }
    if (count != 2) compose_refuse(step);
    last = same_word(lines[0].text, lines[0].length, "last");
    if (!last && !same_word(lines[0].text, lines[0].length, "first"))
        compose_refuse(step);
    {
        const char *qt = lines[1].text;
        size_t ql = lines[1].length;
        strip_one_nl(&qt, &ql);
        if (!whole_number_text(qt, ql, &want) || want < 0) {
            free_collected(lines, count);
            fail_step("keep lines could not use the count", "", 0);
            return;
        }
    }
    row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
    if ((size_t)want >= row_count)
        start = 0;
    else if (last)
        start = row_count - (size_t)want;
    else
        start = 0;
    for (index = start; index < row_count; index++) {
        if (!last && (size_t)want <= index - start)
            break;
        add_bytes(&out, &out_len, rows[index].text, rows[index].length);
        add_bytes(&out, &out_len, "\n", 1);
        if (!last && index - start + 1 == (size_t)want)
            break;
    }
    free(rows);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("the kept lines");
    free_collected(lines, count);
}

static uint64_t composed_line_hash(const char *text, size_t length,
                                   const uint64_t key[2]) {
    return block_hash(text, length, key);
}

static size_t *composed_line_slots(size_t count, size_t *capacity) {
    size_t cap = 2;
    if (count > (size_t)-1 / 2)
        compose_oom();
    while (cap < count * 2) {
        if (cap > (size_t)-1 / 2)
            compose_oom();
        cap *= 2;
    }
    if (cap > (size_t)-1 / sizeof(size_t))
        compose_oom();
    *capacity = cap;
    size_t *slots = calloc(cap, sizeof *slots);
    if (slots == NULL)
        compose_oom();
    return slots;
}

static size_t *composed_line_slot(size_t *slots, size_t capacity,
                                  const struct span *rows, size_t index, const uint64_t key[2]) {
    size_t at = (size_t)composed_line_hash(rows[index].text, rows[index].length, key)
                & (capacity - 1);
    while (slots[at] != 0) {
        const struct span *prior = &rows[slots[at] - 1];
        if (rows[index].length == prior->length
            && (prior->length == 0 || memcmp(rows[index].text, prior->text,
                                             prior->length) == 0))
            break;
        at = (at + 1) & (capacity - 1);
    }
    return &slots[at];
}

static void do_drop(const struct cnode *step) {
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    char *out = NULL;
    size_t out_len = 0;
    (void)step;
    row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
    size_t capacity;
    uint64_t key[2];
    block_hash_key(key);
    size_t *slots = composed_line_slots(row_count, &capacity);
    for (index = 0; index < row_count; index++) {
        size_t *slot = composed_line_slot(slots, capacity, rows, index, key);
        if (*slot != 0)
            continue;
        *slot = index + 1;
        add_bytes(&out, &out_len, rows[index].text, rows[index].length);
        add_bytes(&out, &out_len, "\n", 1);
    }
    free(slots);
    free(rows);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("the remaining lines");
}

static void do_groups(const struct cnode *step) {
    struct span *rows = NULL;
    size_t row_count;
    size_t index;
    unsigned long long *counts;
    int *used;
    char *out = NULL;
    size_t out_len = 0;
    (void)step;
    row_count = split_lines(flow_bytes == NULL ? "" : flow_bytes, flow_len, &rows);
    if (row_count > (size_t)-1 / sizeof *counts || row_count > (size_t)-1 / sizeof *used)
        compose_oom();
    counts = calloc(row_count == 0 ? 1 : row_count, sizeof *counts);
    used = calloc(row_count == 0 ? 1 : row_count, sizeof *used);
    if (counts == NULL || used == NULL)
        compose_oom();
    size_t capacity;
    uint64_t key[2];
    block_hash_key(key);
    size_t *slots = composed_line_slots(row_count, &capacity);
    for (index = 0; index < row_count; index++) {
        size_t *slot = composed_line_slot(slots, capacity, rows, index, key);
        if (*slot != 0) {
            counts[*slot - 1]++;
        } else {
            *slot = index + 1;
            counts[index] = 1;
            used[index] = 1;
        }
    }
    free(slots);
    for (index = 0; index < row_count; index++) {
        char digits[32];
        int wrote;
        if (!used[index])
            continue;
        wrote = snprintf(digits, sizeof digits, "%llu ", counts[index]);
        if (wrote < 1)
            compose_oom();
        add_bytes(&out, &out_len, digits, (size_t)wrote);
        add_bytes(&out, &out_len, rows[index].text, rows[index].length);
        add_bytes(&out, &out_len, "\n", 1);
    }
    free(rows);
    free(counts);
    free(used);
    set_flow(out == NULL ? "" : out, out_len);
    free(out);
    remember_flow("the groups");
}

static void do_random(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    long long limit = 0;
    unsigned long long limit_u;
    unsigned long long span;
    unsigned long long draw;
    char digits[32];
    int wrote;
    if (collect_texts(step, &lines, &count) != 0 || count != 1)
        compose_refuse(step);
    strip_one_nl(&lines[0].text, &lines[0].length);
    if (!whole_number_text(lines[0].text, lines[0].length, &limit) || limit <= 0) {
        fail_step("random number could not draw ", lines[0].text, lines[0].length);
        free_collected(lines, count);
        return;
    }
    limit_u = (unsigned long long)limit;
    span = (~(unsigned long long)0 / limit_u) * limit_u;
    for (;;) {
        unsigned char bytes[8];
        int index;
        if (fill_random(bytes, sizeof bytes) != 0) {
            fail_step(
                "random number could not draw ", lines[0].text, lines[0].length
            );
            free_collected(lines, count);
            return;
        }
        draw = 0;
        for (index = 0; index < 8; index++)
            draw = (draw << 8) | bytes[index];
        if (draw < span)
            break;
    }
    wrote = snprintf(digits, sizeof digits, "%llu\n", draw % limit_u);
    if (wrote < 1)
        compose_oom();
    set_flow(digits, (size_t)wrote);
    remember_flow("the number");
    free_collected(lines, count);
}

static void seconds_flow(int keep_phrase) {
    char digits[40];
    int wrote = snprintf(digits, sizeof digits, "%lld\n", (long long)kept_seconds);
    if (wrote < 1)
        compose_oom();
    flow_produce_seconds(digits, (size_t)wrote);
    if (kept_zone != NULL) {
        size_t zl = strlen(kept_zone);
        free(flow.zone);
        flow.zone = dup_buf_owned(kept_zone, zl);
        flow.zone_len = zl;
    }
    /* C102 and C103. current time does not produce this phrase. C29, C192. */
    if (keep_phrase)
        remember_flow("the time");
}

static void do_time(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    struct result_line *prev_lines = active_unwind_lines;
    size_t prev_count = active_unwind_count;
    if (collect_texts(step, &lines, &count) != 0)
        compose_oom();
    if (count)
        strip_one_nl(&lines[0].text, &lines[0].length);
    active_unwind_lines = lines;
    active_unwind_count = count;
    current_time(lines, count, 0);
    active_unwind_lines = prev_lines;
    active_unwind_count = prev_count;
    free_collected(lines, count);
    seconds_flow(0);
}

static void do_format(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    size_t len = 0;
    char *out;
    const char *text = flow_text(&len);
    long long seconds;
    struct result_line *prev_lines = active_unwind_lines;
    size_t prev_count = active_unwind_count;
    strip_one_nl(&text, &len);
    if (!flow_is_seconds() || !whole_number_text(text, len, &seconds)
        || (time_t)seconds != seconds) {
        reject_format();
        return;
    }
    /* format_a_time performs the single §E1 trailing-LF strip and rejects
       embedded LF/NUL; use collect_texts so stored values are not stripped twice. */
    if (collect_texts(step, &lines, &count) != 0)
        compose_oom();
    keep_zone(flow.zone ? flow.zone : "UTC", flow.zone ? flow.zone_len : 3);
    active_unwind_lines = lines;
    active_unwind_count = count;
    format_a_time(lines, count, 0, (time_t)seconds);
    active_unwind_lines = prev_lines;
    active_unwind_count = prev_count;
    out = malloc(kept_formatted_length + 2);
    if (out == NULL)
        compose_oom();
    if (kept_formatted_length > 0 && kept_formatted != NULL)
        memcpy(out, kept_formatted, kept_formatted_length);
    out[kept_formatted_length] = '\n';
    out[kept_formatted_length + 1] = '\0';
    set_flow(out, kept_formatted_length + 1);
    free(out);
    free_collected(lines, count);
}

static void do_written(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    struct result_line *prev_lines = active_unwind_lines;
    size_t prev_count = active_unwind_count;
    if (collect_texts(step, &lines, &count) != 0)
        compose_oom();
    strip_one_nl(&lines[0].text, &lines[0].length);
    active_unwind_lines = lines;
    active_unwind_count = count;
    read_written_time(lines, count, 3);
    active_unwind_lines = prev_lines;
    active_unwind_count = prev_count;
    free_collected(lines, count);
    seconds_flow(1);
}

static void do_change(const struct cnode *step, const struct step_context *ctx,
                     struct step_result *out) {
    struct flow_value moment;
    struct result_line lines[3];
    struct bytes span;
    int exact;
    eval_child_value(66, &step->kids[0], &moment, ctx, out);
    if (out->failed)
        return;
    resolve_kid(&step->kids[2], &span, &exact, NULL);
    lines[0] = (struct result_line){moment.bytes, moment.len};
    lines[1] = (struct result_line){step->kids[1].text, step->kids[1].text_len};
    lines[2] = (struct result_line){span.data, span.len};
    strip_one_nl(&lines[0].text, &lines[0].length);
    strip_one_nl(&lines[2].text, &lines[2].length);
    keep_zone(moment.zone ? moment.zone : "UTC", moment.zone ? moment.zone_len : 3);
    change_a_time(lines, 3, 0);
    flow_free(&moment);
    if (out->failed)
        return;
    seconds_flow(1);
}

static void do_hash(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    if (hash_file(lines, count, 0, 0) != 0) {
        fail_step(
            "hash could not read ",
            count > 0 ? lines[0].text : "",
            count > 0 ? lines[0].length : 0
        );
        free_collected(lines, count);
        return;
    }
    free_collected(lines, count);
    set_flow(kept_hash == NULL ? "" : kept_hash, kept_hash == NULL ? 0 : kept_hash_length);
}

static void do_workdir(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    char *named = NULL;
    size_t size = 64;
    size_t length;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    if (count > 0
        && (lines[0].length == 0
            || memchr(lines[0].text, '\n', lines[0].length) != NULL
            || memchr(lines[0].text, '\r', lines[0].length) != NULL
            || memchr(lines[0].text, '\0', lines[0].length) != NULL)) {
        fail_step(
            "working directory could not change to ",
            lines[0].text, lines[0].length
        );
        free_collected(lines, count);
        return;
    }
    if (working_directory(lines, count, 0, 0) != 0) {
        fail_step(
            "working directory could not change to ",
            count > 0 ? lines[0].text : "",
            count > 0 ? lines[0].length : 0
        );
        free_collected(lines, count);
        return;
    }
    for (;;) {
        char *next = realloc(named, size);
        if (next == NULL)
            compose_oom();
        named = next;
        if (getcwd(named, size) != NULL)
            break;
        if (errno != ERANGE)
            compose_oom();
        size *= 2;
    }
    length = strlen(named);
    if (length > 1 && named[length - 1] == '/')
        length--;
    add_bytes(&named, &length, "\n", 1);
    /* add_bytes may move named and already added the newline into a new length.
       The pointer named was updated. The length includes the newline. */
    set_flow(named, length);
    free(named);
    free_collected(lines, count);
}

static void do_how_long(const struct cnode *step, const struct step_context *ctx,
                       struct step_result *out) {
    struct timespec start;
    struct timespec end;
    long long seconds;
    char digits[40];
    int wrote;
    const struct cnode *inner = NULL;
    uint32_t index;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 3)
            inner = &step->kids[index];
    }
    if (inner == NULL)
        compose_refuse(step);
    if (clock_gettime(CLOCK_MONOTONIC, &start) != 0)
        compose_oom();
    {
        struct step_context inner_ctx = *ctx;
        inner_ctx.retry_parent = 0;
        inner_ctx.reply_direct = 0;
        adopt_child(out, run_under(inner_ctx, step->token, inner, 0, out));
    }
    if (clock_gettime(CLOCK_MONOTONIC, &end) != 0)
        compose_oom();
    seconds = (long long)end.tv_sec - (long long)start.tv_sec;
    if (end.tv_nsec < start.tv_nsec)
        seconds--;
    if (seconds < 0)
        seconds = 0;
    wrote = snprintf(digits, sizeof digits, "%lld\n", seconds);
    if (wrote < 1)
        compose_oom();
    set_flow(digits, (size_t)wrote);
    if (out->retry_exhausted && out->retry_kind != 0
        && ctx->member == 0 && ctx->listen_depth == 0
        && !retry_failure_deferred(ctx))
        record_retry_kind(out->retry_kind);
}

/* D313. A caught fail inside a listen is a line on the screen. A fail
   that still belongs to the reply stays the 500 body. */
static void write_caught_fail(const struct step_context *ctx) {
    if (ctx->listen_depth <= 0 || reply_fail_body == NULL || reply_fail_len == 0)
        return;
    if (write_all(2, reply_fail_body, reply_fail_len) != 0 && ctx->member)
        member_transport_exit();
    if (reply_fail_body[reply_fail_len - 1] != '\n'
        && write_all(2, "\n", 1) != 0 && ctx->member)
        member_transport_exit();
}

static void release_handled_failure(const struct step_context *ctx) {
    if (!reply_fail_keep)
        write_caught_fail(ctx);
    free(reply_fail_body);
    reply_fail_body = NULL;
    reply_fail_len = 0;
    reply_fail_keep = 0;
}

static void finish_caught(int failed, const struct step_context *ctx,
                         struct step_result *out) {
    /* C307. The block contains its failure. A retry sees it only when
       this block is the step that retry runs. An outer block, a repeat,
       and an at-once member do not. The root loop still sees a failure
       nothing else caught. A listen reply that is this block stays failed
       so the route can answer 500. C223. Holding stays set for the whole
       listen, and that must not hide the reply itself.
       The exhausted mark belongs to the retry that set it. A block must
       not carry that mark out to the step beside the block. The retry
       sets the mark again after this block returns.
       A choose does not catch the block. The mark lets the step after
       that choose still run. A block that nothing follows still fails. */
    out->retry_exhausted = 0;
    out->order_failed = 0;
    if (!failed) {
        out->failed = 0;
        return;
    }
    if (ctx->retry_parent) {
        out->failed = 1;
        return;
    }
    if (ctx->reply_direct) {
        out->failed = 1;
        return;
    }
    if (ctx->catch_depth > 0 || ctx->member || ctx->holding) {
        out->failed = 0;
        /* D383, Claude amendment. A nested block, or a block inside a
           repeat, swallows the stop. The live block is recorded after
           set_block_result, so that write does not orphan this stop. */
        /* This block held the failure. That message is not a later 500.
           Inside a listen it is a line on the screen. D313. */
        write_caught_fail(ctx);
        free(reply_fail_body);
        reply_fail_body = NULL;
        reply_fail_len = 0;
        return;
    }
    out->failed = 1;
    out->order_failed = 1;
}

/* A quiet try keeps the line. A try that is allowed to speak writes it. */
static void note_status_bytes(const char *bytes, size_t len,
                             const struct step_context *ctx) {
    if (bytes == NULL || len == 0)
        return;
    if (ctx->report) {
        if (write_all(2, bytes, len) != 0) {
            if (ctx->member)
                member_transport_exit();
        }
        return;
    }
    add_bytes(&status_note, &status_note_len, bytes, len);
}

static void drop_status_note(size_t mark) {
    if (mark > status_note_len)
        mark = status_note_len;
    status_note_len = mark;
    if (mark == 0) {
        free(status_note);
        status_note = NULL;
    }
}

static void flush_status_note(const struct step_context *ctx) {
    if (status_note_len > 0 && status_note != NULL
        && write_all(2, status_note, status_note_len) != 0) {
        if (ctx->member)
            member_transport_exit();
    }
    free(status_note);
    status_note = NULL;
    status_note_len = 0;
}

/* D311. The command finished. The reason names the status and the command. */
static void report_finished_status(const struct cnode *step,
                                  const struct step_context *ctx) {
    char prefix[80];
    char *full = NULL;
    size_t full_len = 0;
    int wrote;
    if (step == NULL)
        return;
    wrote = snprintf(
        prefix, sizeof prefix,
        "run a command finished with status %s ",
        kept_status
    );
    if (wrote < 0)
        wrote = 0;
    if ((size_t)wrote >= sizeof prefix)
        wrote = (int)sizeof prefix - 1;
    add_bytes(&full, &full_len, prefix, (size_t)wrote);
    if (command_executable.text != NULL)
        add_bytes(&full, &full_len, command_executable.text, command_executable.length);
    add_bytes(&full, &full_len, "\n", 1);
    note_status_bytes(full, full_len, ctx);
    free(full);
}

/* A command that cannot start. A quiet try holds the line. A try that
   may speak writes it now. */
static void note_command_failure(const struct cnode *step,
                                const struct step_context *ctx) {
    const char *reason;
    char *full = NULL;
    size_t full_len = 0;
    if (step == NULL)
        return;
    reason = command_failure_reason();
    add_bytes(&full, &full_len, reason, strlen(reason));
    /* D342. A missing environment name is the whole line. */
    if (command_failure_includes_command() && command_executable.text != NULL)
        add_bytes(&full, &full_len, command_executable.text, command_executable.length);
    add_bytes(&full, &full_len, "\n", 1);
    note_status_bytes(full, full_len, ctx);
    free(full);
}

/* D341. Empty means the last block finished, or no block has run.
   A stop keeps the 1-based step number. Choose holds because those
   digits are not empty. */

static void set_block_result(int step_number) {
    int wrote;
    /* D383. A later block replaces block failed. A live stop whose
       reporting value is gone becomes an orphan. */
    pending.block_gen++;
    if (pending.live_block) {
        pending.live_block = 0;
        pending.orphan++;
    }
    if (step_number <= 0) {
        compose_block_digits_len = 0;
        compose_block_digits[0] = '\0';
        return;
    }
    wrote = snprintf(
        compose_block_digits, sizeof compose_block_digits, "%d", step_number
    );
    if (wrote < 1 || (size_t)wrote >= sizeof compose_block_digits)
        compose_oom();
    compose_block_digits_len = (size_t)wrote;
}

static void do_order(const struct cnode *step, int last, const struct step_context *ctx,
                    struct step_result *out) {
    /* C53. A failure skips the rest of this block. Steps after the block
       still run. A repeat still does the next member. The last step of a
       last block is the last step. A name there stores and does not write. */
    uint32_t index;
    uint32_t final_step = step->nkids;
    int failed;
    int step_number = 0;
    int stopped_at = 0;
    uint8_t *block_slot_pres = slot_save_presence();
    struct step_context child = catcher_copy(*ctx);
    const struct step_context *saved_active = active_ctx;
    child.retry_parent = 0;
    child.reply_direct = 0;
    active_ctx = &child;
    out->failed = 0;
    if (last) {
        for (index = 0; index < step->nkids; index++) {
            if (step->kids[index].kind == 3)
                final_step = index;
        }
    }
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind != 3)
            continue;
        step_number++;
        {
            out->kept_own_output = 0;
            adopt_child(
                out,
                run_under(child, step->token, &step->kids[index], last && index == final_step, out)
            );
            if (out->failed) {
                stopped_at = step_number;
                if (!out->kept_own_output)
                    flow_drop_failed(out);
                break;
            }
        }
        if (out->stopped && ctx->holding)
            break;
    }
    failed = out->failed;
    active_ctx = saved_active;
    finish_caught(failed, ctx, out);
    /* D341. This block is now the last one. A stop keeps the step
       number. A block that finishes clears it. */
    set_block_result(failed ? stopped_at : 0);
    /* A retry that will run this block again writes the reason on its
       last try. A block that held the failure, or that nothing retries,
       writes it now. D311. */
    if (out->status_stop_step != NULL && !(failed && ctx->retry_parent)) {
        report_finished_status(out->status_stop_step, ctx);
        out->status_stop_step = NULL;
    }
    slot_clear_new_locals(block_slot_pres);
}

struct slot_snap {
    int present;
    struct flow_value val;
};

struct runtime_snap {
    struct flow_value flow_val;
    struct flow_value cap_val;
    struct flow_value member_val;
    int hand_back_happened;
    int flow_named;
    int flow_self_printed;
    int flow_result_written;
    int pass_input;
    int line_from_member;
    int compose_field_raw;
    int member_ready;
    const char *member_bytes;
    size_t member_len;
    int line_ready;
    const char *line_bytes;
    size_t line_len;
    struct source_snap file_source_snap;
    struct pending_snap pending_snap;
    char *quiet_reason;
    size_t quiet_reason_len;
    unsigned quiet_reason_gen;
    char status_buf[32];
    char block_digits[16];
    size_t block_digits_len;
    char *watch_moved;
    size_t watch_moved_len;
    char *page_new;
    size_t page_new_len;
    int page_new_ready;
    char *table_header;
    size_t table_header_len;
    size_t table_header_id;
    char *kept_block;
    size_t kept_block_len;
    char *kept_file;
    size_t kept_file_len;
    char *kept_output;
    size_t kept_output_len;
    char *kept_hash;
    size_t kept_hash_len;
    char *kept_row;
    size_t kept_row_len;
    char *kept_match;
    size_t kept_match_len;
    char *kept_first;
    size_t kept_first_len;
    char *kept_second;
    size_t kept_second_len;
    char *kept_third;
    size_t kept_third_len;
    char *kept_value;
    size_t kept_value_len;
    char *kept_page;
    size_t kept_page_len;
    char *kept_picture;
    size_t kept_picture_len;
    char *kept_formatted;
    size_t kept_formatted_len;
    time_t kept_seconds;
    int kept_seconds_ready;
    char *kept_zone;
    size_t kept_zone_len;
    struct slot_snap *slots;
    uint32_t slot_count;
};

static void dup_opt(char **dst, size_t *dlen, const char *src, size_t slen) {
    if (src == NULL) {
        *dst = NULL;
        *dlen = 0;
    } else {
        *dst = dup_buf_owned(src, slen);
        *dlen = slen;
    }
}

static void runtime_snap_save(struct runtime_snap *s) {
    uint32_t i;
    memset(s, 0, sizeof *s);
    flow_copy_into(&s->flow_val, &flow);
    flow_copy_into(&s->cap_val, &cap);
    flow_copy_into(&s->member_val, &member_val);
    s->hand_back_happened = hand_back_happened;
    s->flow_named = flow_named;
    s->flow_self_printed = flow_self_printed;
    s->flow_result_written = flow_result_written;
    s->pass_input = pass_input;
    s->line_from_member = line_from_member;
    s->compose_field_raw = compose_field_raw;
    s->member_ready = member_ready;
    s->member_bytes = member_bytes;
    s->member_len = member_len;
    s->line_ready = line_ready;
    s->line_bytes = line_bytes;
    s->line_len = line_len;
    source_snap_save(&s->file_source_snap);
    snapshot_pending(&s->pending_snap);
    dup_opt(&s->quiet_reason, &s->quiet_reason_len,
            quiet_retry_reason, quiet_retry_reason_len);
    s->quiet_reason_gen = quiet_retry_status_gen;
    memcpy(s->status_buf, kept_status, sizeof s->status_buf);
    memcpy(s->block_digits, compose_block_digits, sizeof s->block_digits);
    s->block_digits_len = compose_block_digits_len;
    dup_opt(&s->watch_moved, &s->watch_moved_len, watch_moved_file, watch_moved_file_len);
    dup_opt(&s->page_new, &s->page_new_len, page_new_text, page_new_text_len);
    s->page_new_ready = page_new_ready;
    dup_opt(&s->table_header, &s->table_header_len, kept_table_header, kept_table_header_len);
    s->table_header_id = kept_table_header_id;
    dup_opt(&s->kept_block, &s->kept_block_len, kept_block, kept_block_length);
    dup_opt(&s->kept_file, &s->kept_file_len, kept_file, kept_file_length);
    dup_opt(&s->kept_output, &s->kept_output_len, kept_output, kept_output_length);
    dup_opt(&s->kept_hash, &s->kept_hash_len, kept_hash, kept_hash_length);
    dup_opt(&s->kept_row, &s->kept_row_len, kept_row, kept_row_length);
    dup_opt(&s->kept_match, &s->kept_match_len, kept_match, kept_match_length);
    dup_opt(&s->kept_first, &s->kept_first_len, kept_first, kept_first_length);
    dup_opt(&s->kept_second, &s->kept_second_len, kept_second, kept_second_length);
    dup_opt(&s->kept_third, &s->kept_third_len, kept_third, kept_third_length);
    dup_opt(&s->kept_value, &s->kept_value_len, kept_value, kept_value_length);
    dup_opt(&s->kept_page, &s->kept_page_len, kept_page, kept_page_length);
    dup_opt(&s->kept_picture, &s->kept_picture_len, kept_picture, kept_picture_length);
    dup_opt(&s->kept_formatted, &s->kept_formatted_len, kept_formatted, kept_formatted_length);
    s->kept_seconds = kept_seconds;
    s->kept_seconds_ready = kept_seconds_ready;
    dup_opt(&s->kept_zone, &s->kept_zone_len, kept_zone, kept_zone == NULL ? 0 : strlen(kept_zone));
    s->slot_count = slot_table_count;
    if (slot_table_count > 0) {
        s->slots = calloc((size_t)slot_table_count + 1, sizeof *s->slots);
        if (s->slots == NULL)
            compose_oom();
        for (i = 1; i <= slot_table_count; i++) {
            s->slots[i].present = name_slots[i].present;
            if (name_slots[i].present)
                flow_copy_into(&s->slots[i].val, &name_slots[i].val);
        }
    }
}

static void restore_opt(char **dst, size_t *dlen, const char *src, size_t slen) {
    free(*dst);
    if (src == NULL) {
        *dst = NULL;
        if (dlen != NULL) *dlen = 0;
    } else {
        *dst = dup_buf_owned(src, slen);
        if (dlen != NULL) *dlen = slen;
    }
}

static void runtime_snap_restore(const struct runtime_snap *s, int keep_controls) {
    uint32_t i;
    flow_copy_into(&flow, &s->flow_val);
    flow_copy_into(&cap, &s->cap_val);
    flow_copy_into(&member_val, &s->member_val);
    hand_back_happened = s->hand_back_happened;
    flow_named = s->flow_named;
    flow_self_printed = s->flow_self_printed;
    flow_result_written = s->flow_result_written;
    pass_input = s->pass_input;
    line_from_member = s->line_from_member;
    compose_field_raw = s->compose_field_raw;
    member_ready = s->member_ready;
    member_bytes = s->member_bytes;
    member_len = s->member_len;
    line_ready = s->line_ready;
    line_bytes = s->line_bytes;
    line_len = s->line_len;
    {
        struct source_snap fs_copy;
        memset(&fs_copy, 0, sizeof fs_copy);
        fs_copy.live = s->file_source_snap.live;
        dup_opt(&fs_copy.bytes, &fs_copy.len, s->file_source_snap.bytes, s->file_source_snap.len);
        dup_opt(&fs_copy.path, &fs_copy.path_len, s->file_source_snap.path, s->file_source_snap.path_len);
        source_snap_restore(&fs_copy);
    }
    restore_pending(&s->pending_snap);
    restore_opt(&quiet_retry_reason, &quiet_retry_reason_len,
                s->quiet_reason, s->quiet_reason_len);
    quiet_retry_status_gen = s->quiet_reason_gen;
    if (!keep_controls) {
        memcpy(kept_status, s->status_buf, sizeof kept_status);
        memcpy(compose_block_digits, s->block_digits, sizeof compose_block_digits);
        compose_block_digits_len = s->block_digits_len;
    }
    restore_opt(&watch_moved_file, &watch_moved_file_len, s->watch_moved, s->watch_moved_len);
    restore_opt(&page_new_text, &page_new_text_len, s->page_new, s->page_new_len);
    page_new_ready = s->page_new_ready;
    restore_opt(&kept_table_header, &kept_table_header_len, s->table_header, s->table_header_len);
    kept_table_header_id = s->table_header_id;
    restore_opt(&kept_block, &kept_block_length, s->kept_block, s->kept_block_len);
    restore_opt(&kept_file, &kept_file_length, s->kept_file, s->kept_file_len);
    restore_opt(&kept_output, &kept_output_length, s->kept_output, s->kept_output_len);
    restore_opt(&kept_hash, &kept_hash_length, s->kept_hash, s->kept_hash_len);
    kept_row_release();
    kept_row = NULL;
    restore_opt(&kept_row, &kept_row_length, s->kept_row, s->kept_row_len);
    restore_opt(&kept_match, &kept_match_length, s->kept_match, s->kept_match_len);
    restore_opt(&kept_first, &kept_first_length, s->kept_first, s->kept_first_len);
    restore_opt(&kept_second, &kept_second_length, s->kept_second, s->kept_second_len);
    restore_opt(&kept_third, &kept_third_length, s->kept_third, s->kept_third_len);
    restore_opt(&kept_value, &kept_value_length, s->kept_value, s->kept_value_len);
    restore_opt(&kept_page, &kept_page_length, s->kept_page, s->kept_page_len);
    release_kept_picture();
    restore_opt(&kept_picture, &kept_picture_length, s->kept_picture, s->kept_picture_len);
    restore_opt(&kept_formatted, &kept_formatted_length, s->kept_formatted, s->kept_formatted_len);
    kept_seconds = s->kept_seconds;
    kept_seconds_ready = s->kept_seconds_ready;
    restore_opt(&kept_zone, NULL, s->kept_zone, s->kept_zone_len);
    for (i = 1; i <= s->slot_count && i <= slot_table_count; i++) {
        name_slots[i].present = s->slots[i].present;
        if (s->slots[i].present) {
            flow_copy_into(&name_slots[i].val, &s->slots[i].val);
            name_slots[i].bytes = name_slots[i].val.bytes;
            name_slots[i].bytes_len = name_slots[i].val.len;
        } else {
            flow_free(&name_slots[i].val);
            name_slots[i].bytes = NULL;
            name_slots[i].bytes_len = 0;
        }
    }
}

static void runtime_snap_free(struct runtime_snap *s) {
    uint32_t i;
    flow_free(&s->flow_val);
    flow_free(&s->cap_val);
    flow_free(&s->member_val);
    free(s->file_source_snap.bytes);
    free(s->file_source_snap.path);
    free(s->quiet_reason);
    free(s->watch_moved);
    free(s->page_new);
    free(s->table_header);
    free(s->kept_block);
    free(s->kept_file);
    free(s->kept_output);
    free(s->kept_hash);
    free(s->kept_row);
    free(s->kept_match);
    free(s->kept_first);
    free(s->kept_second);
    free(s->kept_third);
    free(s->kept_value);
    free(s->kept_page);
    free(s->kept_picture);
    free(s->kept_formatted);
    free(s->kept_zone);
    if (s->slots != NULL) {
        for (i = 1; i <= s->slot_count; i++)
            flow_free(&s->slots[i].val);
        free(s->slots);
    }
    memset(s, 0, sizeof *s);
}

static struct runtime_snap *runtime_snap_alloc_save(void) {
    struct runtime_snap *s = calloc(1, sizeof *s);
    if (s == NULL)
        compose_oom();
    runtime_snap_save(s);
    return s;
}

static void runtime_snap_restore_free(struct runtime_snap *s, int keep_controls) {
    if (s == NULL)
        return;
    runtime_snap_restore(s, keep_controls);
    runtime_snap_free(s);
    free(s);
}

static void do_retry(const struct cnode *step, int last, const struct step_context *ctx,
                    struct step_result *out) {
    /* C313. No line is two tries. A count is the most tries. A count of
       "0" is one try. C311. An exhausted retry sets the failure and
       returns. A later step still runs. C312. The last try that will
       not be run again writes a finished command's status. */
    struct result_line *lines = NULL;
    size_t count = 0;
    const struct cnode *inner = NULL;
    long long tries = 2;
    long long at;
    uint32_t index;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 3)
            inner = &step->kids[index];
    }
    if (inner == NULL)
        compose_refuse(step);
    if (collect_texts(step, &lines, &count) != 0)
        compose_oom();
    if (step->op_form & 1) {
        const char *rt_s = lines[0].text;
        size_t rt_l = lines[0].length;
        strip_one_nl(&rt_s, &rt_l);
        if (!whole_number_text(rt_s, rt_l, &tries) || tries < 0) {
            free_collected(lines, count);
            fail_step("retry a step could not use count", "", 0);
            return;
        }
        if (tries == 0)
            tries = 1;
    }
    free_collected(lines, count);
    /* D383. Snapshot after this retry's start recorded any previous
       sibling. Each try restores that snapshot first. */
    struct runtime_snap full_snap;
    int saved_no_replay = no_replay_active;
    runtime_snap_save(&full_snap);
    out->retry_kind = 0;
    out->failed = 0;
    {
        struct step_context try_ctx = catcher_copy(*ctx);
        const struct step_context *saved_active = active_ctx;
        try_ctx.retry_parent = 1;
        for (at = 0; at < tries; at++) {
            int last_try = (at + 1 == tries);
            size_t note_mark = status_note_len;
            size_t quiet_mark = quiet_reason_mark();
            int attempt_err = open_retry_err();
            int saved_err = fcntl(2, F_DUPFD_CLOEXEC, 3);
            struct retry_err_frame err_frame = { attempt_err, saved_err, retry_err_top };
            if (attempt_err < 0 || saved_err < 0) {
                if (attempt_err >= 0) close(attempt_err);
                if (saved_err >= 0) close(saved_err);
                runtime_snap_free(&full_snap);
                compose_oom();
            }
            if (!retry_err_exit_registered) {
                if (atexit(flush_active_retry_err) != 0)
                    compose_oom();
                retry_err_exit_registered = 1;
            }
            if (getpid() != retry_err_owner_pid)
                err_frame.prev = NULL;
            retry_err_owner_pid = getpid();
            retry_err_top = &err_frame;
            if (dup2(attempt_err, 2) < 0)
                compose_oom();
            runtime_snap_restore(&full_snap, 0);
            out->command_failed = 0;
            out->failed_command = NULL;
            out->status_stop_step = NULL;
            try_ctx.report = last_try ? ctx->report : 0;
            active_ctx = &try_ctx;
            out->failed = 0;
            out->kept_own_output = 0;
            adopt_child(out, run_under(try_ctx, step->token, inner, last, out));
            active_ctx = saved_active;
            if (dup2(saved_err, 2) < 0)
                compose_oom();
            if (!out->failed || last_try || no_replay_active != saved_no_replay) {
                if (copy_retry_err(attempt_err) != 0)
                    compose_oom();
            }
            retry_err_top = err_frame.prev;
            close(attempt_err);
            close(saved_err);
            if (!out->failed) {
                if (!hand_back_happened) {
                    flow_copy_into(&cap, &full_snap.cap_val);
                    hand_back_happened = full_snap.hand_back_happened;
                }
                if (ctx->report)
                    flush_status_note(ctx);
                for (uint32_t si = 1; si <= slot_table_count; si++) {
                    if (!full_snap.slots[si].present && name_slots[si].present) {
                        flow_free(&name_slots[si].val);
                        name_slots[si].present = 0;
                    }
                }
                runtime_snap_free(&full_snap);
                return;
            }
            if (!last_try && no_replay_active == saved_no_replay) {
                drop_status_note(note_mark);
                drop_quiet_reason(quiet_mark);
            } else {
                break;
            }
        }
        active_ctx = saved_active;
    }
    {
        int kind = 3;
        char final_status[32];
        char final_block[16];
        size_t final_block_len = compose_block_digits_len;
        memcpy(final_status, kept_status, sizeof final_status);
        memcpy(final_block, compose_block_digits, sizeof final_block);
        if (inner->token == 31)
            kind = 2;
        else if (inner->token == 23 || out->command_failed
            || out->failed_command != NULL)
            kind = 1;
        else if (inner->token == 1 && compose_block_digits_len > 0
            && out->order_failed)
            kind = 2;
        if (out->retry_exhausted && out->retry_kind != 0)
            kind = out->retry_kind;
        out->retry_kind = kind;
        /* §G4: Restore input state before exposing final status/block report and issuing final reason once. */
        runtime_snap_restore(&full_snap, 1);
        if (kind == 1)
            memcpy(kept_status, final_status, sizeof kept_status);
        else
            memcpy(kept_status, full_snap.status_buf, sizeof kept_status);
        if (kind == 2) {
            memcpy(compose_block_digits, final_block, sizeof compose_block_digits);
            compose_block_digits_len = final_block_len;
        } else {
            memcpy(compose_block_digits, full_snap.block_digits, sizeof compose_block_digits);
            compose_block_digits_len = full_snap.block_digits_len;
        }
        flow_produce_empty();
        if (out->status_stop_step != NULL
            && (!(step->op_form & 2) || kind != 1)) {
            char saved_status[32];
            memcpy(saved_status, kept_status, sizeof saved_status);
            memcpy(kept_status, final_status, sizeof kept_status);
            report_finished_status(out->status_stop_step, ctx);
            memcpy(kept_status, saved_status, sizeof kept_status);
        }
        out->status_stop_step = NULL;
        if ((step->op_form & 2) && kind == 1 && final_status[0] != '\0') {
            char prefix[80];
            int n = snprintf(prefix, sizeof prefix,
                             "run a command finished with status %s ", final_status);
            if (n > 0 && (size_t)n < sizeof prefix) {
                free(quiet_retry_reason);
                quiet_retry_reason = NULL;
                quiet_retry_reason_len = 0;
                add_bytes(&quiet_retry_reason, &quiet_retry_reason_len, prefix, (size_t)n);
                if (command_executable.text != NULL)
                    add_bytes(&quiet_retry_reason, &quiet_retry_reason_len,
                              command_executable.text, command_executable.length);
                add_bytes(&quiet_retry_reason, &quiet_retry_reason_len, "\n", 1);
                quiet_retry_status_gen = pending.status_gen;
            }
        }
        if (ctx->report)
            flush_status_note(ctx);
        out->failed = 1;
        out->retry_exhausted = 1;
        runtime_snap_free(&full_snap);
    }
}


static size_t repeat_members(const struct cnode *step, struct flow_value **out, uint32_t *step_at) {
    uint32_t count = 0;
    size_t n, i;
    int exact;
    struct flow_value *members;
    while (count < step->nkids && step->kids[count].kind == 1)
        count++;
    *step_at = count;
    *out = NULL;
    if (count == 1 && repeat_group_splits(&step->kids[0])) {
        struct flow_value v;
        struct span *rows = NULL;
        resolve_value_kid(&step->kids[0], &v, &exact, NULL);
        n = v.has_members ? v.member_count : split_lines(v.bytes, v.len, &rows);
        members = calloc(n, sizeof *members);
        if (n && !members)
            compose_oom();
        for (i = 0; i < n; i++) {
            struct flow_value *m = &members[i];
            const char *data = v.has_members ? v.member_items[i] : rows[i].text;
            size_t len = v.has_members ? v.member_lens[i] : rows[i].length;
            if (!v.has_members && n == 1) {
                flow_copy_into(m, &v);
                m->bytes[len] = '\0';
            } else {
                m->kind = FLOW_TEXT;
                m->bytes = dup_buf_owned(data, len);
                if (v.csv_header) {
                    m->csv_header_ref = v.csv_header_ref;
                    if (m->csv_header_ref != NULL) {
                        m->csv_header_ref->refs++;
                        m->csv_header = m->csv_header_ref->bytes;
                    } else {
                        m->csv_header_ref = csv_header_new(v.csv_header, v.csv_header_len);
                        m->csv_header = m->csv_header_ref->bytes;
                    }
                    m->csv_header_len = v.csv_header_len;
                    m->csv_header_id = v.csv_header_id;
                }
                if (v.raw_json) {
                    m->raw_json = 1;
                    m->raw_json_bytes = dup_buf_owned(data, len);
                    m->raw_json_len = len;
                    flow_populate_json_array_members(m);
                }
                if (v.watched_ctx && v.watched_dir) {
                    m->watched_ctx = 1;
                    m->watched_dir = dup_buf_owned(v.watched_dir, v.watched_dir_len);
                    m->watched_dir_len = v.watched_dir_len;
                }
            }
            m->len = len;
            m->empty_scalar = len == 0;
        }
        free(rows);
        flow_free(&v);
    } else {
        /* Resolve the entire group before work can change any source. */
        n = count;
        members = calloc(n, sizeof *members);
        if (n && !members)
            compose_oom();
        for (i = 0; i < n; i++) {
            struct flow_value *m = &members[i];
            resolve_value_kid(&step->kids[i], m, &exact, NULL);
            if (m->len && m->bytes[m->len - 1] == '\n')
                m->bytes[--m->len] = '\0';
            const char *reason = memchr(m->bytes, '\n', m->len)
                ? "embedded line break" :
                (memchr(m->bytes, '\0', m->len) ? "zero byte" : NULL);
            if (reason != NULL) {
                char detail[96];
                snprintf(detail, sizeof detail, "member %zu: %s", i + 1, reason);
                for (size_t k = 0; k <= i; k++)
                    flow_free(&members[k]);
                free(members);
                fail_step("repeat could not use group ", detail, strlen(detail));
                return 0;
            }
            m->empty_scalar = m->len == 0;
        }
    }
    *out = members;
    return n;
}

static void send_status_note(void) {
    /* The bytes before note_send_from belonged to the parent. This
       process only returns the lines it held after it started. */
    if (note_write_fd < 0)
        return;
    if (status_note != NULL && status_note_len > note_send_from
        && write_all(
            note_write_fd, status_note + note_send_from,
            status_note_len - note_send_from
        ) != 0)
        member_transport_exit();
    close(note_write_fd);
    note_write_fd = -1;
}

/* Record whether a reaped worker forbids retry replay (§G4).
   Returns -1 on transport failure, 0 otherwise. */
static int record_worker_exit(int status, int *saw_committed) {
    if (WIFSIGNALED(status)) {
        no_replay_active++;
        return 0;
    }
    if (WIFEXITED(status)) {
        int code = WEXITSTATUS(status);
        if (code == AT_ONCE_TRANSPORT_NO_REPLAY) {
            member_committed = 1;
            no_replay_active++;
            if (saw_committed != NULL)
                *saw_committed = 1;
            return -1;
        }
        if (code == AT_ONCE_TRANSPORT_EXIT)
            return -1;
        if (code == AT_ONCE_NO_REPLAY || code == AT_ONCE_NO_REPLAY + 1) {
            member_committed = 1;
            no_replay_active++;
            if (saw_committed != NULL)
                *saw_committed = 1;
        } else if (code == AT_ONCE_COMMITTED_OK || code == AT_ONCE_COMMITTED_FAIL) {
            member_committed = 1;
            if (saw_committed != NULL)
                *saw_committed = 1;
        }
    }
    return 0;
}

/* Read one member's note pipe into that member's buffer.
   -1 is a fatal read error, 0 is EOF, 1 is bytes or a nonblocking wait. */
static int drain_member_note(int *fd, char **buf, size_t *len) {
    char tmp[4096];
    int saw = 0;
    if (*fd < 0)
        return 0;
    for (;;) {
        ssize_t got = read(*fd, tmp, sizeof tmp);
        if (got < 0) {
            if (errno == EINTR)
                continue;
            if (errno == EAGAIN || errno == EWOULDBLOCK)
                return 1;
            return -1;
        }
        if (got == 0) {
            close(*fd);
            *fd = -1;
            return 0;
        }
        add_bytes(buf, len, tmp, (size_t)got);
        saw = 1;
    }
    return saw;
}

static int member_done_fd = -1;
static uint32_t member_done_index = 0;

static void send_done_index(int fd, uint32_t idx) {
    if (fd < 0)
        return;
    (void)write_all(fd, (const char *)&idx, sizeof idx);
    close(fd);
}

static void member_child(
    const struct cnode *repeat, uint32_t step_at, const struct flow_value *member, int last,
    const struct step_context *ctx, const struct step_result *inherited
) {
    int my_done_fd = member_done_fd;
    uint32_t my_done_index = member_done_index;
    int saved_no_replay = no_replay_active;
    member_no_replay_base = saved_no_replay;
    in_member_child = 1;
    perform_member_fatal_exit_cb = member_transport_exit;
    member_done_fd = -1;
    member_done_index = 0;
    note_send_from = status_note_len;
    member_bytes = member->bytes;
    member_len = member->len;
    member_ready = 1;
    flow_copy_into(&member_val, member);
    watch_changed_member = walks_changed(repeat) || member_val.watched_ctx;
    {
        int member_is_line = group_is_lines(repeat);
        int kept_from = line_from_member;
        flow_free(&flow);
        flow_copy_into(&flow, &member_val);
        if (member_val.raw_json && member_val.raw_json_bytes != NULL) {
            restore_opt(&kept_block, &kept_block_length, member_val.raw_json_bytes, member_val.raw_json_len);
            compose_field_raw = 1;
        } else {
            compose_field_raw = 0;
        }
        if (member_val.csv_header != NULL) {
            if (kept_table_header == NULL || kept_table_header_id != member_val.csv_header_id) {
                restore_opt(&kept_table_header, &kept_table_header_len, member_val.csv_header, member_val.csv_header_len);
                kept_table_header_id = member_val.csv_header_id;
            }
        }
        pass_input = 1;
        file_source.live = 0;
        flow_self_printed = 0;
        flow_result_written = 0;
        /* Isolate inherited parent capture. Nested tests still capture. */
        flow_free(&cap);
        hand_back_happened = 0;
        if (member_is_line) {
            line_ready = 1;
            line_bytes = member->bytes;
            line_len = member->len;
            line_from_member = 1;
        } else {
            line_from_member = kept_from;
        }
    }
    {
        struct step_context member_ctx = *ctx;
        const struct step_context *saved_ctx = active_ctx;
        member_ctx.holding++;
        member_ctx.capture = 0;
        member_ctx.member = 1;
        member_ctx.retry_parent = 0;
        member_ctx.reply_direct = 0;
        active_ctx = &member_ctx;
        /* D382. Each changed-paths member starts with no moved file. */
        if (watch_changed_member) {
            free(watch_moved_file);
            watch_moved_file = NULL;
            watch_moved_file_len = 0;
        }
        {
            struct step_result member_out;
            memset(&member_out, 0, sizeof member_out);
            /* The fork copies the parent's command state. The first
               member step still sees that pair and stop pointer. */
            if (inherited != NULL) {
                member_out.command_failed = inherited->command_failed;
                member_out.failed_command = inherited->failed_command;
                member_out.status_stop_step = inherited->status_stop_step;
                member_out.failed = inherited->failed;
                member_out.order_failed = inherited->order_failed;
                member_out.from_failed_command = inherited->from_failed_command;
            }
            member_out.stopped = 0;
            member_out = run_range(
                repeat->kids, step_at, repeat->nkids, 0, repeat->token,
                &member_ctx, &member_out
            );
            /* D314. An exhausted retry does not drop this member. */
            if (member_out.failed && member_out.retry_exhausted) {
                member_out.failed = 0;
                member_out.retry_exhausted = 0;
            }
            if (member_out.stopped)
                pass_input = 1;
            if (member_out.failed) {
                /* The member is another process. Its fail cannot become the
                   reply body. An inner block already wrote the line and cleared
                   the body, so this writes only a fail that is still held. D313. */
                write_caught_fail(&member_ctx);
                send_status_note();
                send_done_index(my_done_fd, my_done_index);
                _exit(no_replay_active > saved_no_replay ? AT_ONCE_NO_REPLAY + 1
                    : (member_committed ? AT_ONCE_COMMITTED_FAIL : 1));
            }
        }
        /* The result pipe carries named lines for later steps.
           D322. A last-root named pass stays off that print. */
        {
            if (!pass_input && !flow_self_printed && !flow.quiet && flow_len > 0 && (!last || !flow_named)
                && write_all(1, flow_bytes, flow_len) != 0)
                member_transport_exit();
            send_status_note();
            send_done_index(my_done_fd, my_done_index);
            active_ctx = saved_ctx;
            _exit(no_replay_active > saved_no_replay ? AT_ONCE_NO_REPLAY
                : (member_committed ? AT_ONCE_COMMITTED_OK : 0));
        }
    }
}

static int set_cloexec(int fd) {
    int flags;
    for (;;) {
        flags = fcntl(fd, F_GETFD);
        if (flags >= 0)
            break;
        if (errno != EINTR)
            return -1;
    }
    for (;;) {
        if (fcntl(fd, F_SETFD, flags | FD_CLOEXEC) == 0)
            return 0;
        if (errno != EINTR)
            return -1;
    }
}

static int set_nonblock(int fd) {
    int flags;
    for (;;) {
        flags = fcntl(fd, F_GETFL);
        if (flags >= 0)
            break;
        if (errno != EINTR)
            return -1;
    }
    for (;;) {
        if (fcntl(fd, F_SETFL, flags | O_NONBLOCK) == 0)
            return 0;
        if (errno != EINTR)
            return -1;
    }
}

static int dup2_retry_child(int from, int to) {
    for (;;) {
        if (dup2(from, to) >= 0)
            return 0;
        if (errno != EINTR)
            return -1;
    }
}

static int start_member(
    pid_t *pid, int *rd, int *note_rd, const struct cnode *repeat,
    uint32_t step_at, const struct flow_value *member, int *open_rds, int *open_notes,
    uint32_t open_count, int done_rd, int done_wr, uint32_t job_index, int last,
    const struct step_context *ctx, const struct step_result *inherited
) {
    int pipes[2];
    int notes[2];
    pid_t child;
    uint32_t index;
    if (pipe(pipes) != 0)
        return -1;
    if (pipe(notes) != 0) {
        close(pipes[0]);
        close(pipes[1]);
        return -1;
    }
    /* A started command must not keep the member's note pipe open.
       Otherwise the parent waits until that command exits. */
    if (set_cloexec(pipes[0]) != 0 || set_cloexec(pipes[1]) != 0
        || set_cloexec(notes[0]) != 0 || set_cloexec(notes[1]) != 0) {
        close(pipes[0]);
        close(pipes[1]);
        close(notes[0]);
        close(notes[1]);
        return -1;
    }
    {
        sigset_t old_mask;
        int track_rc = 0;
        int sync_fd[2] = { -1, -1 };
        if (pipe2(sync_fd, O_CLOEXEC) != 0) {
            close(pipes[0]);
            close(pipes[1]);
            close(notes[0]);
            close(notes[1]);
            return -1;
        }
        pid_list_block_sigs(&old_mask);
        child = fork();
        if (child > 0) {
            char dummy;
            ssize_t got;
            close(sync_fd[1]);
            do {
                got = read(sync_fd[0], &dummy, 1);
            } while (got < 0 && errno == EINTR);
            close(sync_fd[0]);
            track_rc = track_worker_pid_locked(child);
        }
        if (child == 0) {
            close(sync_fd[0]);
            if (setsid() < 0)
                (void)setpgid(0, 0);
            reset_worker_pids_in_child();
            signal(SIGPIPE, SIG_DFL);
            ensure_worker_term_handler();
            if (isatty(0)) {
                int dn = open("/dev/null", O_RDONLY);
                if (dn >= 0) {
                    (void)dup2(dn, 0);
                    close(dn);
                }
            }
            signal(SIGTTOU, SIG_IGN);
            signal(SIGTTIN, SIG_IGN);
            close(sync_fd[1]);
        }
        pid_list_restore_sigs(&old_mask);
        if (child < 0) {
            close(sync_fd[0]);
            close(sync_fd[1]);
        }
        if (child > 0 && track_rc != 0) {
            close(pipes[0]);
            close(pipes[1]);
            close(notes[0]);
            close(notes[1]);
            no_replay_active++;
            return -1;
        }
    }
    if (child < 0) {
        close(pipes[0]);
        close(pipes[1]);
        close(notes[0]);
        close(notes[1]);
        return -1;
    }
    if (child == 0) {
        for (index = 0; index < open_count; index++) {
            if (open_rds[index] >= 0)
                close(open_rds[index]);
            if (open_notes[index] >= 0)
                close(open_notes[index]);
        }
        if (dup2_retry_child(pipes[1], 1) != 0)
            _exit(AT_ONCE_TRANSPORT_EXIT);
        if (pipes[0] != 1) close(pipes[0]);
        if (pipes[1] != 1) close(pipes[1]);
        if (notes[0] != 1) close(notes[0]);
        if (done_rd >= 0 && done_rd != 1)
            close(done_rd);
        note_write_fd = notes[1];
        member_done_fd = done_wr;
        member_done_index = job_index;
        member_child(repeat, step_at, member, last, ctx, inherited);
    }
    close(pipes[1]);
    close(notes[1]);
    *pid = child;
    *rd = pipes[0];
    *note_rd = notes[0];
    return 0;
}

static int collect_done_member(
    pid_t pid, int *alive_slot, uint32_t *running, uint32_t *finished,
    char **note_buf, size_t *note_len, const char *out_buf, size_t out_len,
    char **all, size_t *all_len, int wait_flags, int *reaped, int *saw_committed,
    const struct step_context *ctx
) {
    int status = 0;
    pid_t waited;
    {
        sigset_t old_mask;
        siginfo_t si;
        int wrc;
        *reaped = 0;
        pid_list_block_sigs(&old_mask);
        memset(&si, 0, sizeof si);
        do {
            wrc = waitid(P_PID, (id_t)pid, &si,
                         WEXITED | WNOWAIT | ((wait_flags & WNOHANG) ? WNOHANG : 0));
        } while (wrc < 0 && errno == EINTR);
        if (wrc < 0) {
            if (errno == ECHILD)
                pid_list_remove_locked(&worker_list, pid);
            pid_list_restore_sigs(&old_mask);
            return -1;
        }
        if (wrc == 0 && si.si_pid == 0) {
            pid_list_restore_sigs(&old_mask);
            return 0;
        }
        if ((si.si_code == CLD_KILLED || si.si_code == CLD_DUMPED)
            && pid > 0 && pid != getpgrp()) {
            struct timespec grace = { 0, 50000000L };
            signal_worker_target(pid, SIGTERM);
            nanosleep(&grace, NULL);
            signal_worker_target(pid, SIGKILL);
        }
        do {
            waited = waitpid(pid, &status, 0);
        } while (waited < 0 && errno == EINTR);
        if (waited < 0) {
            if (errno == ECHILD)
                pid_list_remove_locked(&worker_list, pid);
            pid_list_restore_sigs(&old_mask);
            return -1;
        }
        pid_list_remove_locked(&worker_list, pid);
        pid_list_restore_sigs(&old_mask);
    }
    *reaped = 1;
    *alive_slot = 0;
    (*running)--;
    (*finished)++;
    if (record_worker_exit(status, saw_committed) != 0)
        return -1;
    if (*note_len > 0)
        add_bytes(&status_note, &status_note_len, *note_buf, *note_len);
    if (WIFSIGNALED(status)) {
        char sigbuf[64];
        int sn = snprintf(sigbuf, sizeof sigbuf,
                          "do several at once member stopped by signal %d\n",
                          WTERMSIG(status));
        if (sn > 0 && (size_t)sn < sizeof sigbuf)
            note_status_bytes(sigbuf, (size_t)sn, ctx);
    }
    free(*note_buf);
    *note_buf = NULL;
    *note_len = 0;
    /* C52. Lines are kept in the order members finish. */
    if (WIFEXITED(status) && (WEXITSTATUS(status) == 0 || WEXITSTATUS(status) == AT_ONCE_NO_REPLAY || WEXITSTATUS(status) == AT_ONCE_COMMITTED_OK)
        && out_len > 0) {
        if (*all_len > 0 && (*all)[*all_len - 1] != '\n')
            add_bytes(all, all_len, "\n", 1);
        add_bytes(all, all_len, out_buf, out_len);
    }
    return 0;
}

static int once_max_rem_depth(const struct cnode *node) {
    int best = 0;
    uint32_t i;
    if (node == NULL)
        return 0;
    for (i = 0; i < node->nkids; i++) {
        int sub = once_max_rem_depth(&node->kids[i]);
        if (sub > best)
            best = sub;
    }
    if (node->has_source && node->source != NULL) {
        int sub = once_max_rem_depth(node->source);
        if (sub > best)
            best = sub;
    }
    if (node->kind == 3 && node->token == 30)
        return best < 1000 ? best + 1 : 1000;
    return best;
}

static void do_once(const struct cnode *step, int last, const struct step_context *ctx,
                   const struct step_result *out) {
    long long limit = 1;
    uint32_t index;
    uint32_t jobs;
    uint32_t started = 0;
    uint32_t running = 0;
    uint32_t finished = 0;
    uint32_t step_at = 0;
    uint32_t cap;
    const struct cnode *repeat = NULL;
    struct flow_value *members = NULL;
    size_t member_count;
    char **outs;
    size_t *out_lens;
    pid_t *pids;
    int *rds;
    int *note_rds;
    int *alive;
    char **notes;
    size_t *note_lens;
    int done_fd[2] = { -1, -1 };
    uint32_t *done_q = NULL;
    uint8_t *done_seen = NULL;
    size_t done_head = 0;
    int once_saw_committed = 0;
    size_t done_tail = 0;
    unsigned char done_buf[sizeof(uint32_t)];
    size_t done_buf_len = 0;
    int retry_soon = 0;
    sig_atomic_t prev_grace_ms = active_shutdown_grace_ms;
    char *all = NULL;
    size_t all_len = 0;
    prepare_running_command();
    if (step->nkids == 0 || step->kids[0].kind != 1)
        compose_refuse(step);
    struct bytes jobs_limit;
    int exact;
    resolve_kid(&step->kids[0], &jobs_limit, &exact, NULL);
    if (!positive_number(jobs_limit.data, jobs_limit.len, &limit)) {
        fail_step("do several at once could not use positive number", "", 0);
        return;
    }
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 3) {
            repeat = &step->kids[index];
            break;
        }
    }
    if (repeat == NULL || repeat->token != 2)
        compose_refuse(step);
    member_count = repeat_members(repeat, &members, &step_at);
    jobs = (uint32_t)member_count;
    cap = limit > 1000000 ? 1000000 : (uint32_t)limit;
    outs = calloc(jobs == 0 ? 1 : jobs, sizeof *outs);
    out_lens = calloc(jobs == 0 ? 1 : jobs, sizeof *out_lens);
    pids = calloc(jobs == 0 ? 1 : jobs, sizeof *pids);
    rds = calloc(jobs == 0 ? 1 : jobs, sizeof *rds);
    note_rds = calloc(jobs == 0 ? 1 : jobs, sizeof *note_rds);
    alive = calloc(jobs == 0 ? 1 : jobs, sizeof *alive);
    notes = calloc(jobs == 0 ? 1 : jobs, sizeof *notes);
    note_lens = calloc(jobs == 0 ? 1 : jobs, sizeof *note_lens);
    done_q = calloc(jobs == 0 ? 1 : jobs, sizeof *done_q);
    done_seen = calloc(jobs == 0 ? 1 : jobs, sizeof *done_seen);
    if (outs == NULL || out_lens == NULL || pids == NULL || rds == NULL
        || note_rds == NULL || alive == NULL || notes == NULL
        || note_lens == NULL || done_q == NULL || done_seen == NULL)
        compose_oom();
    for (index = 0; index < jobs; index++) {
        rds[index] = -1;
        note_rds[index] = -1;
    }
    if (jobs > 0) {
        if (pipe(done_fd) != 0) {
            goto once_transport;
        }
        if (set_cloexec(done_fd[0]) != 0 || set_cloexec(done_fd[1]) != 0
            || set_nonblock(done_fd[0]) != 0) {
            goto once_transport;
        }
    }
    {
        int rem_once = once_max_rem_depth(repeat);
        active_shutdown_grace_ms = (sig_atomic_t)(600 + rem_once * 150);
    }
    while (finished < jobs) {
        int transport_failed = 0;
        while (running < cap && started < jobs) {
            if (start_member(
                    &pids[started], &rds[started], &note_rds[started], repeat,
                    step_at, &members[started], rds, note_rds, started,
                    done_fd[0], done_fd[1], started, last, ctx, out) != 0) {
                transport_failed = 1;
                break;
            }
            if (set_nonblock(rds[started]) != 0
                || set_nonblock(note_rds[started]) != 0) {
                alive[started] = 1;
                started++;
                running++;
                transport_failed = 1;
                break;
            }
            alive[started] = 1;
            started++;
            running++;
        }
        if (transport_failed)
            goto once_transport;
        if (started == jobs && done_fd[1] >= 0) {
            close(done_fd[1]);
            done_fd[1] = -1;
        }
        if (running == 0)
            break;
        {
            struct pollfd *fds = calloc((size_t)running * 2 + 1, sizeof *fds);
            uint32_t slot = 0;
            uint32_t job;
            int ready;
            if (fds == NULL)
                compose_oom();
            for (job = 0; job < started; job++) {
                if (!alive[job])
                    continue;
                if (rds[job] >= 0) {
                    fds[slot].fd = rds[job];
                    fds[slot].events = POLLIN;
                    slot++;
                }
                if (note_rds[job] >= 0) {
                    fds[slot].fd = note_rds[job];
                    fds[slot].events = POLLIN;
                    slot++;
                }
            }
            if (done_fd[0] >= 0) {
                fds[slot].fd = done_fd[0];
                fds[slot].events = POLLIN;
                slot++;
            }
            ready = poll(fds, slot, retry_soon ? 10 : -1);
            free(fds);
            if (ready < 0) {
                if (errno == EINTR)
                    continue;
                goto once_transport;
            }
            retry_soon = 0;
            for (job = 0; job < started; job++) {
                int note_state;
                if (!alive[job])
                    continue;
                note_state = drain_member_note(
                    &note_rds[job], &notes[job], &note_lens[job]
                );
                if (note_state < 0)
                    goto once_transport;
                if (rds[job] >= 0) {
                    for (;;) {
                        char buf[4096];
                        ssize_t got = read(rds[job], buf, sizeof buf);
                        if (got < 0) {
                            if (errno == EINTR)
                                continue;
                            if (errno == EAGAIN || errno == EWOULDBLOCK)
                                break;
                            goto once_transport;
                        }
                        if (got == 0) {
                            close(rds[job]);
                            rds[job] = -1;
                            break;
                        }
                        add_bytes(&outs[job], &out_lens[job], buf, (size_t)got);
                    }
                }
            }
            if (done_fd[0] >= 0) {
                for (;;) {
                    unsigned char tmp[256];
                    ssize_t got = read(done_fd[0], tmp, sizeof tmp);
                    if (got < 0) {
                        if (errno == EINTR)
                            continue;
                        if (errno == EAGAIN || errno == EWOULDBLOCK)
                            break;
                        goto once_transport;
                    }
                    if (got == 0) {
                        close(done_fd[0]);
                        done_fd[0] = -1;
                        break;
                    }
                    {
                        ssize_t off = 0;
                        while (off < got) {
                            size_t need = sizeof(uint32_t) - done_buf_len;
                            size_t take = (size_t)(got - off);
                            if (take > need)
                                take = need;
                            memcpy(done_buf + done_buf_len, tmp + off, take);
                            done_buf_len += take;
                            off += (ssize_t)take;
                            if (done_buf_len == sizeof(uint32_t)) {
                                uint32_t done_job = 0;
                                memcpy(&done_job, done_buf, sizeof(uint32_t));
                                done_buf_len = 0;
                                if (done_job < started && alive[done_job]
                                    && !done_seen[done_job]) {
                                    done_seen[done_job] = 1;
                                    done_q[done_tail++] = done_job;
                                }
                            }
                        }
                    }
                }
            }
            /* Collect jobs that reported completion in exact FIFO order. */
            while (done_head < done_tail) {
                uint32_t done_job = done_q[done_head];
                int reaped = 0;
                if (!alive[done_job]) {
                    done_head++;
                    continue;
                }
                if (rds[done_job] >= 0 || note_rds[done_job] >= 0)
                    break;
                if (collect_done_member(
                        pids[done_job], &alive[done_job], &running, &finished,
                        &notes[done_job], &note_lens[done_job],
                        outs[done_job], out_lens[done_job],
                        &all, &all_len, 0, &reaped, &once_saw_committed, ctx) != 0)
                    goto once_transport;
                done_head++;
            }
            /* Fallback for children killed by signal before writing done_fd. */
            for (job = 0; job < started; job++) {
                int reaped = 0;
                if (!alive[job] || rds[job] >= 0 || note_rds[job] >= 0
                    || done_seen[job])
                    continue;
                if (collect_done_member(
                        pids[job], &alive[job], &running, &finished,
                        &notes[job], &note_lens[job],
                        outs[job], out_lens[job],
                        &all, &all_len, WNOHANG, &reaped, &once_saw_committed, ctx) != 0)
                    goto once_transport;
                if (!reaped)
                    retry_soon = 1;
            }
        }
        continue;
once_transport:
        {
            uint32_t reap;
            if (done_fd[0] >= 0)
                close(done_fd[0]);
            if (done_fd[1] >= 0)
                close(done_fd[1]);
            for (reap = 0; reap < started; reap++) {
                if (rds[reap] >= 0)
                    close(rds[reap]);
                if (note_rds[reap] >= 0)
                    close(note_rds[reap]);
            }
            if (started > 0) {
                int *statuses = calloc(started, sizeof *statuses);
                pid_t *waited_pids = calloc(started, sizeof *waited_pids);
                if (statuses != NULL && waited_pids != NULL) {
                    kill_and_reap_worker_batch(
                        pids, alive, started, statuses, waited_pids,
                        worker_shutdown_grace_ms());
                    for (reap = 0; reap < started; reap++) {
                        if (waited_pids[reap] > 0)
                            (void)record_worker_exit(statuses[reap], &once_saw_committed);
                    }
                } else {
                    sigset_t ot_mask;
                    no_replay_active++;
                    pid_list_block_sigs(&ot_mask);
                    terminate_worker_list_unlocked(worker_shutdown_grace_ms());
                    pid_list_restore_sigs(&ot_mask);
                }
                free(statuses);
                free(waited_pids);
            }
            if (once_saw_committed)
                no_replay_active++;
            for (reap = 0; reap < started; reap++) {
                free(outs[reap]);
                free(notes[reap]);
            }
            for (index = 0; index < member_count; index++)
                flow_free(&members[index]);
            free(members);
            free(outs);
            free(out_lens);
            free(pids);
            free(rds);
            free(note_rds);
            free(alive);
            free(notes);
            free(note_lens);
            free(done_q);
            free(done_seen);
            free(all);
            active_shutdown_grace_ms = prev_grace_ms;
            fail_step("do several at once could not wait for a member", "", 0);
            return;
        }
    }
    active_shutdown_grace_ms = prev_grace_ms;
    if (done_fd[0] >= 0)
        close(done_fd[0]);
    if (done_fd[1] >= 0)
        close(done_fd[1]);
    set_flow(all == NULL ? "" : all, all_len);
    free(all);
    for (index = 0; index < jobs; index++)
        free(outs[index]);
    for (index = 0; index < member_count; index++)
        flow_free(&members[index]);
    free(members);
    free(outs);
    free(out_lens);
    free(pids);
    free(rds);
    free(note_rds);
    free(alive);
    for (index = 0; index < jobs; index++)
        free(notes[index]);
    free(notes);
    free(note_lens);
    free(done_q);
    free(done_seen);
}

static void sleep_seconds(long long seconds) {
    struct timespec left;
    if (seconds < 0)
        seconds = 0;
    left.tv_sec = (time_t)seconds;
    left.tv_nsec = 0;
    while (nanosleep(&left, &left) != 0) {
        if (errno != EINTR)
            break;
    }
}

static void free_clock_lines(struct result_line *lines, size_t count) {
    size_t index;
    if (lines == NULL)
        return;
    for (index = 0; index < count; index++)
        free((void *)lines[index].text);
    free(lines);
}

static void clock_could_not(const struct cnode *step) {
    char line[80];
    int wrote = snprintf(
        line, sizeof line, "line %u: this step could not run clock\n",
        step == NULL ? 0u : step->line
    );
    if (wrote < 0 || (size_t)wrote >= sizeof line)
        wrote = (int)strlen(line);
    step_failed(line, (size_t)wrote, 0);
}

static int clock_two(const char *text, int *out) {
    if (text[0] < '0' || text[0] > '9' || text[1] < '0' || text[1] > '9')
        return 0;
    *out = (text[0] - '0') * 10 + (text[1] - '0');
    return 1;
}

/* HH:MM or HH:MM:SS, and nothing after it. */
static int clock_hms(
    const char *text, size_t len, int *hour, int *minute, int *second
) {
    if (len != 5 && len != 8)
        return 0;
    if (text[2] != ':' || !clock_two(text, hour) || !clock_two(text + 3, minute))
        return 0;
    *second = 0;
    if (len == 8) {
        if (text[5] != ':' || !clock_two(text + 6, second))
            return 0;
    }
    return *hour <= 23 && *minute <= 59 && *second <= 59;
}

static int clock_weekday(const char *text, size_t len, int *weekday) {
    static const char *names[] = {
        "Sunday", "Monday", "Tuesday", "Wednesday",
        "Thursday", "Friday", "Saturday"
    };
    int index;
    for (index = 0; index < 7; index++) {
        if (same_word(text, len, names[index])) {
            *weekday = index;
            return 1;
        }
    }
    return 0;
}

static int clock_span(const char *text, size_t len, long *period) {
    const char *number;
    const char *unit;
    size_t number_len;
    size_t unit_len;
    const char *space;
    long long count;
    long long scale;
    long long product;
    if (len < 7 || memcmp(text, "every ", 6) != 0)
        return 0;
    number = text + 6;
    space = memchr(number, ' ', len - 6);
    if (space == NULL)
        return 0;
    number_len = (size_t)(space - number);
    unit = space + 1;
    unit_len = len - 6 - number_len - 1;
    if (unit_len == 0 || memchr(unit, ' ', unit_len) != NULL)
        return 0;
    if (!whole_number_text(number, number_len, &count) || count < 1)
        return 0;
    if (same_word(unit, unit_len, "second") || same_word(unit, unit_len, "seconds"))
        scale = 1;
    else if (same_word(unit, unit_len, "minute") || same_word(unit, unit_len, "minutes"))
        scale = 60;
    else if (same_word(unit, unit_len, "hour") || same_word(unit, unit_len, "hours"))
        scale = 3600;
    else
        return 0;
    if (count > 9223372036854775807LL / scale)
        return 0;
    product = count * scale;
    if (product > (long long)LONG_MAX)
        return 0;
    *period = (long)product;
    return 1;
}

/* mode 0 is a span. mode 1 is a day or a weekday. weekday -1 is every day. */
static int clock_schedule(
    const char *text, size_t len, int *mode, long *period,
    int *hour, int *minute, int *second, int *weekday
) {
    static const char daily[] = "every day at ";
    const char *rest;
    size_t rest_len;
    size_t index;
    if (text == NULL)
        return 0;
    if (len >= sizeof daily - 1 && memcmp(text, daily, sizeof daily - 1) == 0) {
        if (!clock_hms(
            text + (sizeof daily - 1), len - (sizeof daily - 1),
            hour, minute, second
        ))
            return 0;
        *weekday = -1;
        *mode = 1;
        return 1;
    }
    if (len >= 6 && memcmp(text, "every ", 6) == 0) {
        rest = text + 6;
        rest_len = len - 6;
        for (index = 0; index + 4 <= rest_len; index++) {
            size_t name_len;
            if (memcmp(rest + index, " at ", 4) != 0)
                continue;
            name_len = index;
            if (!clock_weekday(rest, name_len, weekday))
                break;
            if (!clock_hms(
                rest + index + 4, rest_len - name_len - 4, hour, minute, second
            ))
                return 0;
            *mode = 1;
            return 1;
        }
    }
    if (!clock_span(text, len, period))
        return 0;
    *mode = 0;
    return 1;
}

static uint8_t *begin_event(struct step_result *out) {
    *out = (struct step_result){0};
    pending = (struct pending_snap){0};
    kept_status[0] = '\0';
    compose_block_digits_len = 0;
    file_source.live = 0;
    flow_free(&member_val);
    member_ready = line_ready = line_from_member = 0;
    flow_free(&cap);
    hand_back_happened = 0;
    flow_free(&flow);
    flow_self_printed = flow_result_written = flow_named = pass_input = 0;
    return slot_save_presence();
}

static int run_event(const struct cnode *step, struct step_context ctx,
                     struct step_result *out, uint8_t *locals) {
    for (uint32_t i = 0; i < step->nkids; i++) {
        if (step->kids[i].kind != 3)
            continue;
        adopt_child(out, run_under(ctx, step->token, &step->kids[i], 0, out));
        if (out->failed || out->stopped)
            break;
    }
    slot_clear_new_locals(locals);
    return out->failed || out->stopped;
}

static void do_clock(const struct cnode *step, const struct step_context *ctx,
                    struct step_result *out) {
    /* D104. The schedule is a day, a weekday, or a span. D352. No zone
       line uses UTC. D219. A zone that cannot be read writes the zone
       line and returns, so a block or a retry contains it. After a
       firing, the next tick is counted from now, so a tick that landed
       during the firing is not made up. */
    struct result_line *lines = NULL;
    size_t count = 0;
    char *zone_copy = NULL;
    const char *zone = "UTC";
    int mode = 0;
    long period = 1;
    int hour = 0;
    int minute = 0;
    int second = 0;
    int weekday = -1;
    int first = 1;
    struct step_context held = *ctx;
    const struct step_context *saved_active = active_ctx;
    held.holding++;
    active_ctx = &held;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    if (count < 1 || count > 2
        || !clock_schedule(
            lines[0].text, lines[0].length, &mode, &period,
            &hour, &minute, &second, &weekday
        )) {
        free_clock_lines(lines, count);
        clock_could_not(step);
        active_ctx = saved_active;
        return;
    }
    if (count == 2) {
        const char *zone_ptr = lines[1].text;
        size_t zone_len = lines[1].length;
        /* §E1 single-line role: strip at most one final LF (ROLE_DATA does not strip). */
        strip_one_nl(&zone_ptr, &zone_len);
        if (!zone_is_file(zone_ptr, zone_len)) {
            fail_step(
                "clock could not read the zone ",
                zone_ptr, zone_len
            );
            free_clock_lines(lines, count);
            active_ctx = saved_active;
            return;
        }
        zone_copy = copy_span(zone_ptr, zone_len);
        if (zone_copy == NULL)
            compose_oom();
        zone = zone_copy;
    }
    free_clock_lines(lines, count);
    for (;;) {
        struct timespec now;
        struct timespec next;
        long offset = 0;
        int rc;
        uint32_t index;
        if (clock_gettime(CLOCK_REALTIME, &now) != 0) {
            sleep_seconds(1);
            continue;
        }
        if (offset_for(zone, now.tv_sec, &offset) != 0) {
            if (zone_copy != NULL) {
                fail_step(
                    "clock could not read the zone ", zone_copy, strlen(zone_copy)
                );
                free(zone_copy);
                active_ctx = saved_active;
                return;
            }
            sleep_seconds(1);
            continue;
        }
        if (mode == 0) {
            rc = next_from_midnight(
                now.tv_sec, now.tv_nsec, first, offset, period, &next.tv_sec
            );
        } else {
            rc = next_clock_time(
                now.tv_sec, now.tv_nsec, first, zone,
                hour, minute, second, weekday, &next.tv_sec
            );
        }
        if (rc != 0) {
            sleep_seconds(1);
            continue;
        }
        next.tv_nsec = 0;
        first = 0;
        do {
            rc = clock_nanosleep(CLOCK_REALTIME, TIMER_ABSTIME, &next, NULL);
        } while (rc == EINTR);
        if (rc != 0) {
            sleep_seconds(1);
            continue;
        }
        if (run_event(step, held, out, begin_event(out))) {
            free(zone_copy);
            active_ctx = saved_active;
            return;
        }
    }
}

static void ready_batch(
    struct path_seen *seen, size_t count, char **out, size_t *out_len
) {
    char **names = NULL;
    size_t found = 0;
    size_t index;
    *out = NULL;
    *out_len = 0;
    for (index = 0; index < count; index++) {
        char **grown;
        if (!seen[index].just)
            continue;
        if (found == (size_t)-1 || found + 1 > (size_t)-1 / sizeof *names)
            compose_oom();
        grown = realloc(names, (found + 1) * sizeof *names);
        if (grown == NULL)
            compose_oom();
        names = grown;
        names[found++] = seen[index].name;
    }
    qsort(names, found, sizeof *names, compare_names);
    for (index = 0; index < found; index++) {
        add_bytes(out, out_len, names[index], strlen(names[index]));
        add_bytes(out, out_len, "\n", 1);
    }
    free(names);
}

static void watch_rejected(const struct result_line *path) {
    const char *text = "";
    size_t length = 0;
    if (path != NULL && path->text != NULL) {
        text = path->text;
        length = path->length;
    }
    fail_step("watch a path could not watch ", text, length);
}

static const struct cnode *nth_text_kid(const struct cnode *step, uint32_t want) {
    uint32_t index;
    uint32_t seen = 0;
    if (step == NULL)
        return NULL;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind != 1)
            continue;
        if (seen == want)
            return &step->kids[index];
        seen++;
    }
    return NULL;
}

static int kid_says(const struct cnode *kid, const char *word) {
    size_t length;
    if (kid == NULL || kid->kind != 1 || kid->text == NULL || word == NULL)
        return 0;
    length = strlen(word);
    return kid->text_len == length && memcmp(kid->text, word, length) == 0;
}

static int p906_role_to_collect_role(uint8_t r) {
    if (r == P906_ROLE_PATH)
        return ROLE_PATH;
    if (r == P906_ROLE_MARKER || r == P906_ROLE_MODE)
        return ROLE_WORD;
    if (r == P906_ROLE_PATTERN || r == P906_ROLE_KEY)
        return ROLE_SINGLE;
    return ROLE_DATA;
}

static int step_line_role(
    const struct cnode *step, uint32_t at, uint32_t n
) {
    const struct cnode *kid = nth_text_kid(step, at);
    (void)n;
    if (kid != NULL && kid->role >= 1 && kid->role <= 25)
        return p906_role_to_collect_role(kid->role);
    const struct cnode *first = nth_text_kid(step, 0);
    switch (step->token) {
    case 7:
    case 10:
    case 11:
    case 19:
    case 25:
    case 37:
    case 48:
        return ROLE_PATH;
    case 8:
    case 9:
        return at == 0 ? ROLE_PATH : ROLE_DATA;
    case 12:
        return at == 0 ? ROLE_WORD : ROLE_PATH;
    case 16:
    case 17:
        if (kid_says(first, "lines"))
            return at == 0 ? ROLE_WORD : ROLE_PATH;
        return ROLE_PATH;
    case 22:
        return at == 0 ? ROLE_WORD : ROLE_DATA;
    case 32:
        return at == 1 ? ROLE_PATH : ROLE_DATA;
    case 33:
        return at == 0 ? ROLE_WORD : ROLE_DATA;
    case 34:
        if (kid_says(first, "column"))
            return at == 0 ? ROLE_WORD : ROLE_DATA;
        return ROLE_PATH;
    case 35:
        if (step->kids[at].tag == P906_TAG_FIXED
            && (kid_says(&step->kids[at], "row") || kid_says(&step->kids[at], "minimal quotes")
                || kid_says(&step->kids[at], "whole") || kid_says(&step->kids[at], "columns")))
            return ROLE_WORD;
        return at == ((step->op_form & 4) ? 1 : 0)
            + ((step->op_form & 3) ? 1 : 0) ? ROLE_PATH : ROLE_DATA;
    case 36:
        return at == 0 ? ROLE_PATH : ROLE_DATA;
    case 38:
        if (at == 0)
            return ROLE_DATA;
        return ((at - 1) % 2) == 0 ? ROLE_WORD : ROLE_DATA;
    case 39:
        return at == 1 ? ROLE_PATH : ROLE_DATA;
    case 42:
    case 43:
    case 44:
    case 45:
        return at == 0 ? ROLE_PATH : ROLE_DATA;
    case 47:
        return at == 2 ? ROLE_WORD : ROLE_DATA;
    case 53:
        return at == 0 ? ROLE_WORD : ROLE_PATH;
    case 54:
        return at == 0 ? ROLE_PATH : ROLE_DATA;
    case 55:
        return at < 2 ? ROLE_PATH : ROLE_DATA;
    case 57:
        return (at % 2) == 1 ? ROLE_WORD : ROLE_DATA;
    case 58:
    case 59:
        if (n == 3) {
            if (at == 0)
                return ROLE_PATH;
            if (at == 1)
                return ROLE_WORD;
            return ROLE_DATA;
        }
        return at == 0 ? ROLE_WORD : ROLE_DATA;
    case 60:
        if (n == 2)
            return at == 0 ? ROLE_PATH : ROLE_WORD;
        return ROLE_WORD;
    case 61:
        return ROLE_WORD;
    case 63:
        if (at == 0)
            return kid_says(first, "spaces") ? ROLE_WORD : ROLE_DATA;
        return ROLE_DATA;
    case 64:
        return at == 0 ? ROLE_WORD : ROLE_DATA;
    case 66:
        if (n == 2)
            return at == 0 ? ROLE_WORD : ROLE_DATA;
        return at == 1 ? ROLE_WORD : ROLE_DATA;
    case 69:
        return at == 0 ? ROLE_WORD : ROLE_DATA;
    default:
        return ROLE_DATA;
    }
}

static int collect_step_lines(
    const struct cnode *step, struct result_line **lines, size_t *count
) {
    uint32_t index;
    uint32_t texts = 0;
    uint32_t at = 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            texts++;
    }
    *count = texts;
    if (texts == 0) {
        *lines = NULL;
        return 0;
    }
    *lines = calloc(texts, sizeof **lines);
    if (*lines == NULL)
        return -1;
    for (index = 0; index < step->nkids; index++) {
        struct bytes got;
        int flag = 0;
        char *copy;
        const char *data;
        size_t len;
        int role;
        if (step->kids[index].kind != 1)
            continue;
        role = step_line_role(step, at, texts);
        if (role == ROLE_WORD) {
            data = step->kids[index].text == NULL ? "" : step->kids[index].text;
            len = step->kids[index].text_len;
        } else if (role == ROLE_PATH && step->token < 70) {
            /* Operations 70–75 validate raw paths in their specified order. */
            if (resolve_path_kid(&step->kids[index], &got) != 0) {
                static const char *const reasons[70] = {
                    [7] = "read a file could not read ",
                    [10] = "list a directory could not read ",
                    [11] = "find files by name could not read ",
                    [12] = "move, copy, or delete could not replace ",
                    [16] = "read JSON could not read ",
                    [17] = "write JSON could not write ",
                    [25] = "working directory could not change to ",
                    [32] = "watch a path could not watch ",
                    [34] = "read a table could not read ",
                    [35] = "write a table could not write ",
                    [36] = "read a config file could not read ",
                    [39] = "download to a file could not write ",
                    [42] = "save a row could not save the row",
                    [43] = "find a row could not run sqlite3",
                    [44] = "change a row could not run sqlite3",
                    [45] = "delete a row could not run sqlite3",
                    [48] = "hash could not read ",
                    [53] = "zip and unzip could not pack the folder",
                    [54] = "read the text of a PDF could not read ",
                    [55] = "resize an image could not write ",
                    [58] = "find files by age could not read ",
                    [59] = "find files by size could not read ",
                    [60] = "find files by permission could not read ",
                };
                const char *reason = reasons[step->token];
                if (step->token == 12 && at == 1)
                    reason = kid_says(&step->kids[0], "move") ? "move, copy, or delete could not move "
                        : kid_says(&step->kids[0], "copy") ? "move, copy, or delete could not copy "
                        : "move, copy, or delete could not delete ";
                if (step->token == 53 && step->op_form == 1)
                    reason = "zip and unzip could not unpack the archive";
                if (step->token == 54 && step->op_form == 1)
                    reason = "read the text of a PDF could not read the pages of ";
                if (step->token == 55 && at == 0)
                    reason = "resize an image could not read ";
                if (reason == NULL)
                    compose_bad_plan();
                free_collected(*lines, at);
                fail_step(reason, got.data, reason[strlen(reason) - 1] == ' ' ? got.len : 0);
                longjmp(*compose_fail_jmp, 1);
            }
            data = got.data;
            len = got.len;
        } else if (role == ROLE_SINGLE) {
            if (resolve_single_line_kid(&step->kids[index], &got) != 0) {
                static const char *const reasons[70] = {
                    [11] = "find files by name could not use pattern",
                    [18] = "get one field could not use key",
                    [33] = "match a pattern could not use the pattern ",
                    [34] = "read a table could not use key",
                    [35] = "write a table could not write ",
                    [36] = "read a config file could not use key",
                };
                const char *reason = step->token < 70 ? reasons[step->token] : NULL;
                int show_detail;
                if (reason == NULL)
                    compose_bad_plan();
                if (step->token == 35) {
                    const char *p = at > 1 ? (*lines)[1].text : "";
                    size_t plen = at > 1 ? (*lines)[1].length : 0;
                    fail_step(reason, p, plen);
                    free_collected(*lines, at);
                    longjmp(*compose_fail_jmp, 1);
                }
                show_detail = reason[strlen(reason) - 1] == ' '
                    && memchr(got.data, '\0', got.len) == NULL;
                free_collected(*lines, at);
                fail_step(reason, got.data, show_detail ? got.len : 0);
                longjmp(*compose_fail_jmp, 1);
            }
            data = got.data;
            len = got.len;
        } else {
            resolve_kid(&step->kids[index], &got, &flag, NULL);
            data = got.data;
            len = got.len;
        }
        copy = malloc(len + 1);
        if (copy == NULL) {
            free_collected(*lines, at);
            *lines = NULL;
            *count = 0;
            return -1;
        }
        if (len > 0 && data != NULL)
            memcpy(copy, data, len);
        copy[len] = '\0';
        (*lines)[at].text = copy;
        (*lines)[at].length = len;
        at++;
        (void)flag;
    }
    return 0;
}

static uint32_t text_kid_count(const struct cnode *step) {
    uint32_t index;
    uint32_t count = 0;
    if (step == NULL)
        return 0;
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            count++;
    }
    return count;
}

static void free_collected(struct result_line *lines, size_t count) {
    size_t at;
    if (lines == NULL)
        return;
    for (at = 0; at < count; at++)
        free((void *)lines[at].text);
    free(lines);
}

static void do_watch(const struct cnode *step, const struct step_context *ctx,
                    struct step_result *out) {
    /* C75. The first line is the seconds. The second line is the path.
       A file already there is not a change. Three looks at the same size
       make a new file ready. The ready names are the flow, so a repeat
       can walk the paths that changed. This step does not finish. */
    struct result_line *lines = NULL;
    size_t count = 0;
    char *folder;
    DIR *dir;
    struct path_seen *seen = NULL;
    size_t seen_count = 0;
    int ready = 0;
    struct step_context held = *ctx;
    const struct step_context *saved_active = active_ctx;
    held.holding++;
    active_ctx = &held;
    if (collect_step_lines(step, &lines, &count) != 0 || count < 2)
        compose_refuse(step);
    {
        const char *interval = lines[0].text;
        size_t interval_len = lines[0].length;
        long long secs = 0;
        size_t k;
        int digits_ok = 1;
        strip_one_nl(&interval, &interval_len);
        if (interval == NULL || interval_len == 0)
            digits_ok = 0;
        for (k = 0; digits_ok && k < interval_len; k++) {
            if (interval[k] < '0' || interval[k] > '9')
                digits_ok = 0;
        }
        if (!digits_ok || !whole_number_text(interval, interval_len, &secs) || secs <= 0) {
            fail_step("watch a path could not use positive number", NULL, 0);
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
    }
    folder = copy_span(lines[1].text, lines[1].length);
    if (folder == NULL)
        compose_oom();
    dir = opendir(folder);
    if (dir == NULL && errno == ENOTDIR) {
        /* §32 Single-file watch: report bare name carrying parent folder after 3 stable looks. */
        struct stat wst;
        struct stat last_seen_st;
        char *parent_dir = NULL;
        char *bare_name = NULL;
        int pending = 0;
        int stable_looks = 0;
        int absent = 0;
        if (stat(folder, &wst) != 0 || !S_ISREG(wst.st_mode)) {
            free(folder);
            watch_rejected(&lines[1]);
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        if (j1_split_parent_leaf(folder, &parent_dir, &bare_name) != 0) {
            free(folder);
            watch_rejected(&lines[1]);
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        last_seen_st = wst;
        free(watch_folder);
        watch_folder = parent_dir;
        for (;;) {
            struct stat cur_st;
            uint32_t widx;
            int saved_shows = watch_write_shows;
            int changed;
            if (wait_seconds(&lines[0], 1, 0) != 0) {
                fail_step("wait could not pause for ", lines[0].text, lines[0].length);
                free(watch_folder); watch_folder = NULL;
                free(bare_name); free(folder);
                active_ctx = saved_active;
                free_collected(lines, count);
                return;
            }
            if (stat(folder, &cur_st) != 0) {
                if (errno == ENOENT || errno == ENOTDIR) {
                    /* §32: a disappearance does not contribute a name; keep watching. */
                    absent = 1;
                    pending = 0;
                    stable_looks = 0;
                    continue;
                }
                watch_rejected(&lines[1]);
                free(watch_folder); watch_folder = NULL;
                free(bare_name); free(folder);
                active_ctx = saved_active;
                free_collected(lines, count);
                return;
            }
            if (!S_ISREG(cur_st.st_mode)) {
                watch_rejected(&lines[1]);
                free(watch_folder); watch_folder = NULL;
                free(bare_name); free(folder);
                active_ctx = saved_active;
                free_collected(lines, count);
                return;
            }
            changed = absent
                      || cur_st.st_dev != wst.st_dev
                      || cur_st.st_ino != wst.st_ino
                      || cur_st.st_size != wst.st_size
                      || cur_st.st_mtim.tv_sec != wst.st_mtim.tv_sec
                      || cur_st.st_mtim.tv_nsec != wst.st_mtim.tv_nsec;
            if (!pending && !changed)
                continue;
            absent = 0;
            if (!pending) {
                pending = 1;
                last_seen_st = cur_st;
                stable_looks = 1;
                continue;
            }
            if (cur_st.st_size == last_seen_st.st_size) {
                stable_looks++;
                last_seen_st = cur_st;
            } else {
                last_seen_st = cur_st;
                stable_looks = 1;
            }
            if (stable_looks < 3)
                continue;
            wst = cur_st;
            pending = 0;
            stable_looks = 0;
            {
                size_t blen = strlen(bare_name);
                char *bline = malloc(blen + 2);
                if (bline == NULL) compose_oom();
                memcpy(bline, bare_name, blen);
                bline[blen] = '\n';
                bline[blen + 1] = '\0';
                free(watch_batch);
                watch_batch = bline;
                watch_batch_len = blen + 1;
            }
            uint8_t *locals = begin_event(out);
            set_flow(watch_batch, watch_batch_len);
            flow.watched_ctx = 1;
            free(flow.watched_dir);
            flow.watched_dir_len = strlen(parent_dir);
            flow.watched_dir = dup_buf_owned(parent_dir, flow.watched_dir_len);
            watch_write_shows = 1;
            free(watch_moved_file);
            watch_moved_file = NULL;
            watch_moved_file_len = 0;
            if (run_event(step, held, out, locals)) {
                watch_write_shows = saved_shows;
                free(watch_folder); watch_folder = NULL;
                free(bare_name); free(folder);
                active_ctx = saved_active;
                free_collected(lines, count);
                return;
            }
            watch_write_shows = saved_shows;
        }
    }
    if (dir == NULL) {
        watch_rejected(&lines[1]);
        active_ctx = saved_active;
        free_collected(lines, count);
        return;
    }
    if (scan_ready_dir(dir, folder, &seen, &seen_count, 1, &ready) != 0) {
        closedir(dir);
        watch_rejected(&lines[1]);
        active_ctx = saved_active;
        free_collected(lines, count);
        return;
    }
    closedir(dir);
    free(watch_folder);
    watch_folder = folder;
    for (;;) {
        char *batch = NULL;
        size_t batch_len = 0;
        uint32_t index;
        int saved_shows = watch_write_shows;
        if (wait_seconds(&lines[0], 1, 0) != 0) {
            fail_step(
                "wait could not pause for ", lines[0].text, lines[0].length
            );
            watch_folder = NULL;
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        dir = opendir(folder);
        if (dir == NULL) {
            watch_rejected(&lines[1]);
            watch_folder = NULL;
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        ready = 0;
        if (scan_ready_dir(dir, folder, &seen, &seen_count, 0, &ready) != 0) {
            closedir(dir);
            watch_rejected(&lines[1]);
            watch_folder = NULL;
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        closedir(dir);
        if (!ready)
            continue;
        ready_batch(seen, seen_count, &batch, &batch_len);
        free(watch_batch);
        watch_batch = batch;
        watch_batch_len = batch_len;
        uint8_t *locals = begin_event(out);
        set_flow(watch_batch == NULL ? "" : watch_batch, watch_batch_len);
        flow.watched_ctx = 1;
        free(flow.watched_dir);
        flow.watched_dir_len = strlen(folder);
        flow.watched_dir = dup_buf_owned(folder, flow.watched_dir_len);
        watch_write_shows = 1;
        free(watch_moved_file);
        watch_moved_file = NULL;
        watch_moved_file_len = 0;
        if (run_event(step, held, out, locals)) {
            watch_write_shows = saved_shows;
            watch_folder = NULL;
            active_ctx = saved_active;
            free_collected(lines, count);
            return;
        }
        watch_write_shows = saved_shows;
    }
}

/* C223, C224, C225. Method and exact path pick one route.
   A query string stays on the path, so it does not match a shorter path. */
static const struct cnode *listen_route(
    const struct cnode *step, const struct result_line *routes,
    const char *method, size_t method_len,
    const char *path, size_t path_len
) {
    /* Resolution at setup omits each reply step from the line array. */
    size_t at = 1;
    for (uint32_t i = 1; i + 2 < step->nkids; i += 3, at += 2) {
        if (span_eq(method, method_len, routes[at].text, routes[at].length)
            && span_eq(path, path_len, routes[at + 1].text, routes[at + 1].length))
            return &step->kids[i + 2];
    }
    return NULL;
}

/* The body is the reply lines. A written line is that line and a line break. */
static void join_reply_lines(
    const struct cnode *reply, char **body, size_t *body_len
) {
    uint32_t index;
    *body = NULL;
    *body_len = 0;
    for (index = 0; index < reply->nkids; index++) {
        struct bytes got;
        int exact = 0;
        if (reply->kids[index].kind != 1)
            continue;
        resolve_kid(&reply->kids[index], &got, &exact, NULL);
        if (got.len > 0)
            add_bytes(body, body_len, got.data, got.len);
        if (!exact && (got.len == 0 || got.data == NULL || got.data[got.len - 1] != '\n'))
            add_bytes(body, body_len, "\n", 1);
    }
}

static void do_listen(const struct cnode *step, const struct step_context *ctx,
                     struct step_result *out) {
    struct result_line *lines = NULL;
    size_t count = 0;
    int port = 0;
    int server = -1;
    struct step_context listen_ctx = *ctx;
    /* The one-route listen ignores a client that has already hung up.
       A composed listen does the same, or that hangup stops the process. */
    signal(SIGPIPE, SIG_IGN);
    listen_ctx.holding++;
    listen_ctx.capture = 1;
    active_ctx = &listen_ctx;
    if (collect_step_lines(step, &lines, &count) != 0 || count < 1)
        compose_refuse(step);
    for (size_t i = 2; i < count; i += 2)
        strip_one_nl(&lines[i].text, &lines[i].length);
    if (port_number(lines[0].text, lines[0].length, &port) != 0
        || open_listen(port, &server) != 0)
        reject_listen_port(lines[0].text, lines[0].length);
    for (;;) {
        struct sockaddr_in peer;
        socklen_t peer_length = sizeof peer;
        int client = accept(server, (struct sockaddr *)&peer, &peer_length);
        char *block = NULL;
        size_t block_length = 0;
        size_t header_end = 0;
        const char *method = NULL;
        size_t method_length = 0;
        const char *path = NULL;
        size_t path_length = 0;
        const char *req_body = NULL;
        size_t req_body_length = 0;
        const struct cnode *reply;
        char *owned = NULL;
        size_t owned_len = 0;
        const char *body = NULL;
        size_t body_len = 0;
        int status = 200;
        const char *reason = "OK";
        if (client < 0) {
            if (errno == EINTR)
                continue;
            exit(1);
        }
        if (set_cloexec(client) != 0) {
            close(client);
            exit(1);
        }
        if (read_request(
                client, &block, &block_length, &header_end,
                &req_body, &req_body_length
            ) != 0
            || request_target(
                block, header_end, &method, &method_length,
                &path, &path_length
            ) != 0) {
            free(block);
            close(client);
            continue;
        }
        uint8_t *locals = begin_event(out);
        request_body = req_body == NULL ? "" : req_body;
        request_body_len = req_body_length;
        set_flow(req_body == NULL ? "" : req_body, req_body_length);
        reply = listen_route(step, lines, method, method_length, path, path_length);
        if (reply == NULL) {
            send_http(client, 404, "Not Found", NULL, 0);
        } else if (reply->token == 6 || reply->token == 28) {
            /* A fail reply is the message, not a line on standard error.
               The listen keeps going. A hand-back reply uses the same
               assembly as stdout and capture. */
            if (reply->token == 6)
                assemble_hand_lines(reply, &owned, &owned_len);
            else
                join_reply_lines(reply, &owned, &owned_len);
            body = owned;
            body_len = owned_len;
            if (reply->token == 28) {
                status = 500;
                reason = "Internal Server Error";
            }
            send_http(
                client, status, reason,
                body_len == 0 ? NULL : body, body_len
            );
        } else {
            struct step_context reply_ctx = catcher_copy(listen_ctx);
            int failed;
            /* C223. One request does not finish the listen. A rejected
               reply answers 500 and the process stays up. */
            flow_free(&cap);
            hand_back_happened = 0;
            free(reply_fail_body);
            reply_fail_body = NULL;
            reply_fail_len = 0;
            out->failed = 0;
            reply_ctx.listen_depth++;
            reply_ctx.retry_parent = 0;
            reply_ctx.reply_direct = 1;
            active_ctx = &reply_ctx;
            adopt_child(out, run_under(reply_ctx, step->token, reply, 0, out));
            active_ctx = &listen_ctx;
            /* D350. A command that is this reply leaves the flag set.
               choose yes already sets failed when this listen
               is the step above it. Any other reply step clears the
               flag, so a nested command still follows its own parent.
               There is no fail message, so the 500 body stays empty. */
            failed = out->failed || out->command_failed;
            out->failed = 0;
            if (failed) {
                send_http(
                    client, 500, "Internal Server Error",
                    reply_fail_len == 0 ? NULL : reply_fail_body,
                    reply_fail_len
                );
            } else if (hand_back_happened) {
                send_http(
                    client, 200, "OK",
                    cap_body_len == 0 ? NULL : cap_body, cap_body_len
                );
            } else {
                body = flow_bytes == NULL ? "" : flow_bytes;
                body_len = flow_len;
                send_http(
                    client, 200, "OK",
                    body_len == 0 ? NULL : body, body_len
                );
            }
        }
        free(reply_fail_body);
        reply_fail_body = NULL;
        reply_fail_len = 0;
        slot_clear_new_locals(locals);
        free(owned);
        request_body = NULL;
        request_body_len = 0;
        free(block);
        close(client);
    }
}

static void do_page(const struct cnode *step, const struct step_context *ctx,
                   struct step_result *out) {
    struct result_line *lines = NULL;
    size_t count = 0;
    char *prev = NULL;
    size_t prev_len = 0;
    int have = 0;
    struct step_context held = *ctx;
    const struct step_context *saved_active = active_ctx;
    char *address = NULL;
    held.holding++;
    active_ctx = &held;
    if (collect_texts(step, &lines, &count) != 0 || count < 2) {
        free_collected(lines, count);
        compose_refuse(step);
    }
    /* The first line is the wait between looks, the same pause wait
       uses, including a fraction. The second line is the address.
       Each look has its own 30 second limit. D345. */
    address = copy_c_string(lines[1].text, lines[1].length);
    if (address == NULL)
        compose_oom();
    for (;;) {
        char *page = NULL;
        size_t page_len = 0;
        uint32_t index;
        /* A start that fails, and a lynx that starts and exits nonzero,
           are both an address that cannot be read. Empty output from a
           failed lynx is not a page, and the watch does not sleep on it.
           Lynx's own complaint stays off the error screen. */
        if (fetch_watched_page(address, &page, &page_len) != 0) {
            free(page);
            free_collected(lines, count);
            fail_step("watch a page could not read ", address, strlen(address));
            free(prev);
            free(address);
            active_ctx = saved_active;
            return;
        }
        if (have && (
                page_len != prev_len
                || memcmp(
                    page == NULL ? "" : page,
                    prev == NULL ? "" : prev,
                    page_len
                ) != 0
            )) {
            uint8_t *locals = begin_event(out);
            set_flow(page == NULL ? "" : page, page == NULL ? 0 : page_len);
            free(page_new_text);
            page_new_text = malloc((page == NULL ? 0 : page_len) + 1);
            if (page_new_text == NULL)
                compose_oom();
            if (page != NULL && page_len > 0)
                memcpy(page_new_text, page, page_len);
            page_new_text[page == NULL ? 0 : page_len] = '\0';
            page_new_text_len = page == NULL ? 0 : page_len;
            page_new_ready = 1;
            {
                int saved_shows = watch_write_shows;
                watch_write_shows = 1;
                if (run_event(step, held, out, locals)) {
                    watch_write_shows = saved_shows;
                    free(page);
                    free(prev);
                    free(address);
                    active_ctx = saved_active;
                    free_collected(lines, count);
                    return;
                }
                watch_write_shows = saved_shows;
            }
        }
        free(prev);
        prev = page;
        prev_len = page_len;
        have = 1;
        if (wait_seconds(&lines[0], 1, 0) != 0) {
            size_t wait_len = lines[0].length;
            char *wait_text = copy_c_string(lines[0].text, wait_len);
            free_collected(lines, count);
            fail_step(
                "wait could not pause for ", wait_text, wait_len
            );
            free(wait_text);
            free(prev);
            free(address);
            active_ctx = saved_active;
            return;
        }
    }
}

static void flow_populate_json_array_members(struct flow_value *v) {
    size_t p;
    size_t cap_m = 0, n_m = 0;
    char **items_m = NULL;
    size_t *lens_m = NULL;
    if (v == NULL || !v->raw_json || v->raw_json_bytes == NULL || v->has_members)
        return;
    p = json_skip_ws(v->raw_json_bytes, v->raw_json_len, 0);
    if (p >= v->raw_json_len || v->raw_json_bytes[p] != '[')
        return;
    p = json_skip_ws(v->raw_json_bytes, v->raw_json_len, p + 1);
    if (p < v->raw_json_len && v->raw_json_bytes[p] == ']') {
        v->has_members = 1;
        return;
    }
    for (;;) {
        size_t elem_end;
        p = json_skip_ws(v->raw_json_bytes, v->raw_json_len, p);
        elem_end = json_value(v->raw_json_bytes, v->raw_json_len, p, 0);
        if (elem_end == (size_t)-1 || elem_end <= p)
            break;
        if (n_m == cap_m) {
            cap_m = cap_m == 0 ? 8 : cap_m * 2;
            items_m = realloc(items_m, cap_m * sizeof *items_m);
            lens_m = realloc(lens_m, cap_m * sizeof *lens_m);
            if (items_m == NULL || lens_m == NULL)
                compose_oom();
        }
        items_m[n_m] = dup_buf_owned(v->raw_json_bytes + p, elem_end - p);
        lens_m[n_m] = elem_end - p;
        n_m++;
        p = json_skip_ws(v->raw_json_bytes, v->raw_json_len, elem_end);
        if (p < v->raw_json_len && v->raw_json_bytes[p] == ',') {
            p++;
            continue;
        }
        if (p < v->raw_json_len && v->raw_json_bytes[p] == ']') {
            v->has_members = 1;
            v->member_items = items_m;
            v->member_lens = lens_m;
            v->member_count = n_m;
            items_m = NULL;
            lens_m = NULL;
        }
        break;
    }
    if (items_m != NULL) {
        size_t i;
        for (i = 0; i < n_m; i++) free(items_m[i]);
        free(items_m);
        free(lens_m);
    }
}

static void match_each_line(const struct result_line *lines, int whole) {
    char *pattern = copy_c_string(lines[1].text, lines[1].length);
    struct span *rows = NULL;
    size_t n, i, out_len = 0;
    char *out = NULL;
    if (pattern == NULL) {
        free(pattern);
        fail_step("match a pattern could not use the pattern ", lines[1].text, lines[1].length);
        return;
    }
    n = split_lines(lines[2].text, lines[2].length, &rows);
    if (n == 0) {
        /* With no lines nothing compiles the pattern; still reject an invalid one. */
        regmatch_t probe[4];
        if (bounded_pattern_exec(pattern, "", 0, probe) < 0) {
            free(pattern);
            free(rows);
            fail_step("match a pattern could not use the pattern ",
                      lines[1].text, lines[1].length);
            return;
        }
    }
    for (i = 0; i < n; i++) {
        regmatch_t found[4];  /* bounded_pattern_exec writes 4 groups */
        int status;
        int matched;
        status = bounded_pattern_exec(pattern, rows[i].text, rows[i].length, found);
        if (status < 0) {
            free(pattern);
            free(rows);
            free(out);
            fail_step("match a pattern could not use the pattern ",
                      lines[1].text, lines[1].length);
            return;
        }
        matched = status == 0;
        if (whole && matched)
            matched = found[0].rm_so == 0 && (size_t)found[0].rm_eo == rows[i].length;
        if (matched) {
            add_bytes(&out, &out_len, rows[i].text, rows[i].length);
            add_bytes(&out, &out_len, "\n", 1);
        }
    }
    free(pattern);
    free(rows);
    free(kept_match);
    kept_match = out == NULL ? dup_buf_owned("", 0) : out;
    kept_match_length = out_len;
    keep_one_part(&kept_first, &kept_first_length, NULL, 0, 0);
    keep_one_part(&kept_second, &kept_second_length, NULL, 0, 0);
    keep_one_part(&kept_third, &kept_third_length, NULL, 0, 0);
}

static void leaf_show(const struct cnode *step, int kind) {
    struct result_line *lines = NULL;
    size_t count = 0;
    struct snap shot;
    char *field_text = NULL;
    size_t field_text_len = 0;
    int field_text_set = 0;
    int json_lines = 0;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    json_lines = (kind == 16 && (step->op_form == 2 || step->op_form == 3))
        || (kind == 17 && step->op_form == 1);
    if (kind >= 16 && kind <= 18 && flow.raw_json && flow.raw_json_bytes != NULL) {
        if (store_block(flow.raw_json_bytes, flow.raw_json_len) != 0)
            compose_oom();
    } else {
        sync_block();
    }
    take_snap(&shot);
    if (kind == 16) {
        if (step->op_form == 0) {
            if (read_json(NULL, 0, 0, 0) != 0) {
                fail_step("read JSON could not read the input", "", 0);
                free_collected(lines, count);
                return;
            }
        } else if (step->op_form == 2) {
            if (read_json_input_lines(0, 0) != 0) {
                fail_step("read JSON could not read the input", "", 0);
                free_collected(lines, count);
                return;
            }
        } else if (read_json(lines, count, 0, 0) != 0) {
            const char *miss = "";
            size_t miss_len = 0;
            if (step->op_form == 3 && count >= 2) {
                miss = lines[1].text;
                miss_len = lines[1].length;
            } else if (count > 0) {
                miss = lines[0].text;
                miss_len = lines[0].length;
            } else {
                fail_step("read JSON could not read the input", "", 0);
                free_collected(lines, count);
                return;
            }
            if (json_parse_failed) {
                char *detail = malloc(miss_len + 64);
                if (detail == NULL) compose_oom();
                memcpy(detail, miss, miss_len);
                if (json_bad_line)
                    snprintf(detail + miss_len, 64, " at line %zu", json_bad_line);
                else
                    detail[miss_len] = '\0';
                fail_step("read JSON invalid JSON in ", detail, strlen(detail));
                free(detail);
            } else {
                fail_step("read JSON could not read ", miss, miss_len);
            }
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 17) {
        /* Finish 4 writes the reason and returns. A block, a retry,
           or a choose holds that failure. */
        if (write_json(lines, count - (writer_mode(step) != (mode_t)-1), 0, 4, writer_mode(step)) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 18) {
        /* The raw value stays in the block. The next field reads an object,
           and a string is not read as an object. C256. C195: the result a
           later step reads is the text, with the quotes off. */
        char *before = kept_block;
        if (get_one_field(lines, 1, 0, 0) != 0) {
            const char *name = "";
            size_t name_len = 0;
            if (count > 0) {
                name = lines[0].text;
                name_len = lines[0].length;
            }
            fail_step("get one field could not find ", name, name_len);
            free_collected(lines, count);
            return;
        }
        if (step->op_form != 0 && kept_block != NULL) {
            static const char *types[] = {"", "string", "number", "boolean", "array", "object", "null"};
            const char *actual;
            unsigned char first = (unsigned char)kept_block[json_skip_ws(kept_block, kept_block_length, 0)];
            if (first == '"') actual = "string";
            else if (first == '-' || (first >= '0' && first <= '9')) actual = "number";
            else if (first == 't' || first == 'f') actual = "boolean";
            else if (first == '[') actual = "array";
            else if (first == '{') actual = "object";
            else actual = "null";
            if (strcmp(types[step->op_form], actual) != 0) {
                size_t name_len = lines[0].length;
                size_t cap = name_len + 100;
                char *detail = malloc(cap);
                if (detail == NULL) compose_oom();
                snprintf(detail, cap, "%.*s expected %s, got %s",
                         (int)name_len, lines[0].text, types[step->op_form], actual);
                fail_step("get one field key ", detail, strlen(detail));
                free(detail);
                free_collected(lines, count);
                return;
            }
        }
        if (kept_block != before && kept_block != NULL
            && kept_block_length >= 2 && kept_block[0] == '"'
            && kept_block[kept_block_length - 1] == '"') {
            if (json_decode_string(
                    kept_block, 0, kept_block_length,
                    &field_text, &field_text_len
                ) == 0)
                field_text_set = 1;
            else {
                fail_step("get one field could not find ",
                          count > 0 ? lines[0].text : "",
                          count > 0 ? lines[0].length : 0);
                free_collected(lines, count);
                return;
            }
        }
    }
    else if (kind == 33) {
        if (step->op_form >= 2)
            match_each_line(lines, step->op_form == 3);
        else if (match_a_pattern(lines, count, 0, 4) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 36) {
        if (read_a_config_file(lines, count, 0, 4) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 42)
        save_a_row(lines, count, 0);
    else if (kind == 43)
        find_a_row(lines, count, 0);
    else if (kind == 44)
        change_a_row(lines, count, 0);
    else if (kind == 52) {
        if (read_web_page(lines, count, 0, 4) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 54) {
        if (read_pdf_text(lines, count, 0, 4) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    else if (kind == 55) {
        if (resize_an_image(lines, count, 0, 4) != 0) {
            step_rejected();
            free_collected(lines, count);
            return;
        }
    }
    adopt(&shot);
    if ((kind == 42 || kind == 44 || kind == 55) && !active_result->failed) {
        flow.committed = 1;
        member_committed = 1;
    }
    /* B5. No-line read JSON and successful write JSON produce text. */
    if (kind == 16 || kind == 17) {
        set_flow(
            kept_block == NULL ? "" : kept_block,
            kept_block == NULL ? 0 : kept_block_length
        );
        if (kind == 17 && !active_result->failed) {
            flow.committed = 1;
            member_committed = 1;
        }
    }
    /* Adopt copies the raw block into the flow. A text field then
       replaces that flow with the text. The block stays raw, and the
       next field reads that block. */
    if (kind == 33 && !active_result->failed) {
        flow.cap_present = 1;
        free(flow.cap_groups[0]);
        free(flow.cap_groups[1]);
        free(flow.cap_groups[2]);
        flow.cap_groups[0] = kept_first != NULL ? dup_buf_owned(kept_first, kept_first_length) : NULL;
        flow.cap_lens[0] = kept_first != NULL ? kept_first_length : 0;
        flow.cap_groups[1] = kept_second != NULL ? dup_buf_owned(kept_second, kept_second_length) : NULL;
        flow.cap_lens[1] = kept_second != NULL ? kept_second_length : 0;
        flow.cap_groups[2] = kept_third != NULL ? dup_buf_owned(kept_third, kept_third_length) : NULL;
        flow.cap_lens[2] = kept_third != NULL ? kept_third_length : 0;
    }
    if (kind == 16 || kind == 17 || kind == 18) {
        flow.raw_json = 1;
        free(flow.raw_json_bytes);
        flow.raw_json_bytes = kept_block != NULL ? dup_buf_owned(kept_block, kept_block_length) : NULL;
        flow.raw_json_len = kept_block != NULL ? kept_block_length : 0;
        if (kept_block != NULL && kept_block_length > 0) {
            if (json_lines) {
                struct span *jrows = NULL;
                size_t jn = split_lines(kept_block, kept_block_length, &jrows);
                size_t ji, kept_n = 0;
                if (jn > 0) {
                    flow.member_items = calloc(jn, sizeof *flow.member_items);
                    flow.member_lens = calloc(jn, sizeof *flow.member_lens);
                    if (flow.member_items == NULL || flow.member_lens == NULL)
                        compose_oom();
                    for (ji = 0; ji < jn; ji++) {
                        const char *ld = jrows[ji].text;
                        size_t ll = jrows[ji].length;
                        if (ll > 0 && ld[ll - 1] == '\r')
                            ll--;
                        if (ll == 0)
                            continue;
                        flow.member_items[kept_n] = dup_buf_owned(ld, ll);
                        flow.member_lens[kept_n] = ll;
                        kept_n++;
                    }
                    flow.member_count = kept_n;
                    flow.has_members = 1;
                }
                free(jrows);
            } else {
                flow_populate_json_array_members(&flow);
            }
        }
    }
    if (field_text_set) {
        char *raw_save = kept_block != NULL ? dup_buf_owned(kept_block, kept_block_length) : NULL;
        size_t raw_save_len = kept_block != NULL ? kept_block_length : 0;
        set_flow(field_text_len == 0 ? "" : field_text, field_text_len);
        free(field_text);
        flow.raw_json = 1;
        flow.raw_json_bytes = raw_save;
        flow.raw_json_len = raw_save_len;
        compose_field_raw = 1;
    }
    /* D327. The lines form keeps each raw line. A later repeat walks them. */
    if (json_lines)
        remember_flow("each row");
    free_collected(lines, count);
}
/* The companion wants each name, then how many stored lines, then
   those lines. A name with more than one line is the reason. */
static int compare_stored_secret(
    const struct cnode *step, const char **bad, size_t *bad_len
) {
    struct result_line asked[2];
    uint32_t asked_slots[2];
    size_t asked_count = 0;
    struct bytes held[2];
    struct span *rows[2];
    size_t row_count[2];
    size_t side;
    struct result_line *payload = NULL;
    size_t used = 0;
    char *digits[2];
    uint32_t index;
    int failed;
    rows[0] = NULL;
    rows[1] = NULL;
    digits[0] = NULL;
    digits[1] = NULL;
    row_count[0] = 0;
    row_count[1] = 0;
    *bad = "";
    *bad_len = 0;
    /* The lines are stored names. A name that holds lines must not be
       read back as the name itself. */
    for (index = 0; index < step->nkids && asked_count < 2; index++) {
        if (step->kids[index].kind != 1)
            continue;
        uint32_t s = step->kids[index].slot;
        if (step->kids[index].tag != P906_TAG_STORED || s == 0 || s > slot_table_count)
            compose_bad_plan();
        asked_slots[asked_count] = s;
        asked[asked_count].text = name_slots[s].name;
        asked[asked_count].length = name_slots[s].name_len;
        asked_count++;
    }
    if (asked_count != 2)
        return 0;
    for (side = 0; side < 2; side++) {
        if (!name_slots[asked_slots[side]].present) {
            *bad = asked[side].text;
            *bad_len = asked[side].length;
            free(rows[0]);
            free(rows[1]);
            return 1;
        }
        held[side].data = name_slots[asked_slots[side]].bytes == NULL ? "" : name_slots[asked_slots[side]].bytes;
        held[side].len = name_slots[asked_slots[side]].bytes_len;
        row_count[side] = split_lines(held[side].data, held[side].len, &rows[side]);
        if (row_count[side] > 1) {
            *bad = asked[side].text;
            *bad_len = asked[side].length;
            free(rows[0]);
            free(rows[1]);
            return 1;
        }
    }
    payload = calloc(4 + row_count[0] + row_count[1], sizeof *payload);
    if (payload == NULL)
        compose_oom();
    for (side = 0; side < 2; side++) {
        size_t row;
        int wrote;
        digits[side] = malloc(16);
        if (digits[side] == NULL)
            compose_oom();
        wrote = snprintf(digits[side], 16, "%zu", row_count[side]);
        if (wrote < 1)
            compose_oom();
        payload[used].text = asked[side].text;
        payload[used].length = asked[side].length;
        used++;
        payload[used].text = digits[side];
        payload[used].length = (size_t)wrote;
        used++;
        for (row = 0; row < row_count[side]; row++) {
            payload[used].text = rows[side][row].text;
            payload[used].length = rows[side][row].length;
            used++;
        }
    }
    failed = compare_a_secret(payload, used, 0);
    free(payload);
    free(digits[0]);
    free(digits[1]);
    free(rows[0]);
    free(rows[1]);
    return failed;
}

/* The third line is one stored name. Each line it holds is one taken username. */
static int user_id_from_taken(struct result_line *lines, size_t count) {
    struct span *rows = NULL;
    size_t row_count;
    struct result_line *payload;
    size_t index;
    int failed;
    if (lines == NULL || count < 3)
        return new_user_id(lines, count, 0);
    row_count = split_lines(
        lines[2].text == NULL ? "" : lines[2].text, lines[2].length, &rows
    );
    payload = calloc(2 + row_count, sizeof *payload);
    if (payload == NULL)
        compose_oom();
    payload[0] = lines[0];
    payload[1] = lines[1];
    for (index = 0; index < row_count; index++) {
        payload[2 + index].text = rows[index].text;
        payload[2 + index].length = rows[index].length;
    }
    failed = new_user_id(payload, 2 + row_count, 0);
    free(payload);
    free(rows);
    return failed;
}

/* The already published bytes include the header. A repeat walks only
   nonblank data records, with the table's own header on each row. */
static void table_result(char *bytes, size_t len) {
    struct span *rows = NULL;
    size_t i, n = split_lines(bytes, len, &rows);
    flow_take(bytes, len, FLOW_TEXT);
    flow.committed = 1;
    member_committed = 1;
    flow.has_members = 1;
    flow.member_items = calloc(n, sizeof *flow.member_items);
    flow.member_lens = calloc(n, sizeof *flow.member_lens);
    if (n && (!flow.member_items || !flow.member_lens))
        compose_oom();
    for (i = 0; i < n; i++) {
        const char *row = rows[i].text;
        size_t size = rows[i].length;
        if (size && row[size - 1] == '\r')
            size--;
        if (!size)
            continue;
        if (!flow.csv_header) {
            flow.csv_header_ref = csv_header_new(row, size);
            flow.csv_header = flow.csv_header_ref->bytes;
            flow.csv_header_len = size;
            flow.csv_header_id = fresh_table_header_id();
        } else {
            flow.member_items[flow.member_count] = dup_buf_owned(row, size);
            flow.member_lens[flow.member_count++] = size;
        }
    }
    free(rows);
}

static void leaf_capture(const struct cnode *step, int kind) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const struct cnode *body = NULL;
    uint32_t index;
    int finish = 1;
    if (collect_step_lines(step, &lines, &count) != 0)
        compose_oom();
    /* Three lines are column, the column name, and the row. */
    if (kind == 34 && count == 3 && lines[0].text != NULL
        && same_word(lines[0].text, lines[0].length, "column")) {
        char *decoded = NULL;
        const char *cell = "";
        size_t cell_len = 0;
        const char *row = lines[2].text == NULL ? "" : lines[2].text;
        size_t row_len = lines[2].length;
        if (row_len > 0 && row[row_len - 1] == '\n')
            row_len--;
        {
            const struct cnode *row_kid = nth_text_kid(step, 2);
            char *saved_hdr = kept_table_header;
            size_t saved_hdr_len = kept_table_header_len;
            size_t saved_hdr_id = kept_table_header_id;
            struct flow_value row_val = {0};
            int rnl = 0;
            if (row_kid != NULL)
                resolve_value_kid(row_kid, &row_val, &rnl, NULL);
            kept_table_header = row_val.csv_header;
            kept_table_header_len = row_val.csv_header_len;
            kept_table_header_id = row_val.csv_header_id;
            read_table_named_cell(
                row, row_len,
                lines[1].text == NULL ? "" : lines[1].text,
                lines[1].length,
                &cell, &cell_len, &decoded
            );
            kept_table_header = saved_hdr;
            kept_table_header_len = saved_hdr_len;
            kept_table_header_id = saved_hdr_id;
            flow_free(&row_val);
        }
        if (cell_len == 0)
            flow_produce_empty();
        else {
            char *kept = malloc(cell_len + 2);
            if (kept == NULL)
                compose_oom();
            memcpy(kept, cell, cell_len);
            kept[cell_len] = '\n';
            kept[cell_len + 1] = '\0';
            set_flow(kept, cell_len + 1);
            free(kept);
        }
        free(decoded);
        free_collected(lines, count);
        return;
    }
    if (kind == 35) {
        char *bytes = NULL;
        size_t length = 0;
        int form = step->op_form;
        mode_t mode = writer_mode(step);
        size_t body_count = count - (mode != (mode_t)-1);
        size_t path_at = (form & 4 ? 1 : 0) + ((form & 3) ? 1 : 0);
        unsigned char *markers = calloc(body_count ? body_count : 1, 1);
        if (!markers)
            compose_oom();
        for (size_t i = 0; i < body_count && i < step->nkids; i++)
            markers[i] = step->kids[i].tag == P906_TAG_FIXED
                && same_word(step->kids[i].text, step->kids[i].text_len, "row");
        int rc = write_a_table(lines, markers, body_count, 0, form, &bytes, &length, mode);
        free(markers);
        if (rc)
            fail_step(rc == 2 ? "write a table could not write " : "write a table could not read ",
                      lines[path_at].text, lines[path_at].length);
        else
            table_result(bytes, length);
        free_collected(lines, count);
        return;
    }
    if (kind == 22) {
        for (index = 0; index < step->nkids; index++) {
            if (step->kids[index].kind == 3)
                body = &step->kids[index];
        }
        if (body != NULL) {
            struct flow_value value;
            eval_child_value(22, body, &value, active_ctx, active_result);
            if (active_result->failed) {
                free_collected(lines, count);
                return;
            }
            if (store_block(value.bytes, value.len) != 0)
                compose_oom();
            flow_free(&value);
            finish = 3;
        }
    }
    int failed = 0;
    const char *prefix = NULL;
    const char *detail = "";
    size_t detail_len = 0;
    if (cap_begin() != 0) {
        fail_step("the program could not capture the lines", "", 0);
        free_collected(lines, count);
        return;
    }
    /* Finish 0 returns the failure instead of ending the process.
       The block can hold it. C53. The words are the ones the companion
       writes when it does end the process. */
    if (kind == 22) {
        if (finish == 3)
            failed = http_request_more(lines, count, 0, 1);
        else
            failed = http_request(lines, count, 0);
        if (failed == 2) {
            prefix = "HTTP request could not write the response";
        } else if (failed == 3) {
            prefix = "HTTP request could not find curl";
        } else {
            prefix = "HTTP request could not reach ";
            if (count > 1 && lines[1].text != NULL) {
                detail = lines[1].text;
                detail_len = lines[1].length;
            }
        }
    } else if (kind == 27) {
        failed = user_id_from_taken(lines, count);
        prefix = "new user id could not make a username";
    } else if (kind == 34) {
        failed = read_a_table(lines, count, 0);
        if (failed == 4) {
            prefix = "read a table could not write the lines";
            detail = "";
            detail_len = 0;
        } else {
            prefix = "read a table could not read ";
            if (count > 0 && lines[0].text != NULL) {
                detail = lines[0].text;
                detail_len = lines[0].length;
            }
        }
    } else if (kind == 49) {
        failed = compare_stored_secret(step, &detail, &detail_len);
        /* A write of yes failed. The names were fine, so this is not
           the stored-name sentence. */
        if (failed == 2)
            prefix = "compare a secret could not write the result";
        else
            prefix = "compare a secret could not use the stored name ";
    } else if (kind == 50) {
        failed = random_token(lines, count, 0);
        prefix = "random token could not draw ";
        if (count > 0 && lines[0].text != NULL) {
            detail = lines[0].text;
            detail_len = lines[0].length;
        }
    } else if (kind == 57) {
        failed = program_arguments(lines, count, compose_argc, compose_argv, 0);
        if (!failed && count == 0 && kept_lines != NULL && kept_lines_length > 0) {
            if (write_all(1, kept_lines, kept_lines_length) != 0)
                failed = 1;
        } else if (!failed && count >= 2 && (count % 2) == 0) {
            uint32_t pi;
            for (pi = 1; pi < step->nkids; pi += 2) {
                if (step->kids[pi].tag == P906_TAG_DEST && step->kids[pi].slot > 0) {
                    if (program_arguments(lines, count, compose_argc, compose_argv, (int)(pi / 2)) != 0) {
                        failed = 1;
                        break;
                    }
                    {
                        const char *sv = kept_switch_word != NULL ? kept_switch_word : kept_switch;
                        size_t sl = kept_switch_word != NULL ? kept_switch_word_length : strlen(kept_switch);
                        slot_set_bytes(step->kids[pi].slot, sv, sl);
                    }
                }
            }
        }
    } else if (kind == 58 || kind == 59 || kind == 60) {
        int strict = (kind == 58 && (step->op_form & 2) != 0);
        size_t eff_count = strict && count > 0 ? count - 1 : count;
        int named = kind == 60 ? eff_count == 2 : eff_count == 3;
        if (kind == 58 || kind == 59)
            strip_one_nl(&lines[eff_count - 1].text, &lines[eff_count - 1].length);
        if (kind == 58) {
            failed = find_files_by_age_ex(lines, eff_count, 0, strict);
            if (failed && age_last_err != NULL) {
                prefix = age_last_err;
                detail = "";
                detail_len = 0;
            } else {
                prefix = "find files by age could not read ";
            }
        } else if (kind == 59) {
            failed = find_files_by_size(lines, count, 0);
            prefix = "find files by size could not read ";
        } else {
            failed = find_files_by_permission(lines, count, 0);
            prefix = "find files by permission could not read ";
        }
        if (failed == -1) {
            prefix = kind == 58 ? "find files by age could not use span"
                                : "find files by size could not use span";
        } else if (!(kind == 58 && failed && age_last_err != NULL)) {
            if (named && lines[0].text != NULL) {
                detail = lines[0].text;
                detail_len = lines[0].length;
            } else {
                detail = ".";
                detail_len = 1;
            }
        }
    }
    if (failed) {
        cap_abort();
        drop_staged_table_header();
        if (prefix != NULL)
            fail_step(prefix, detail, detail_len);
        else
            step_rejected();
        free_collected(lines, count);
        return;
    }
    if (cap_end_flow() != 0) {
        drop_staged_table_header();
        free_collected(lines, count);
        return;
    }
    if (kind == 34 && count == 1) {
        commit_staged_table_header();
        if (kept_table_header != NULL) {
            if (flow.csv_header_ref != NULL) {
                if (--flow.csv_header_ref->refs == 0) free(flow.csv_header_ref);
            } else {
                free(flow.csv_header);
            }
            flow.csv_header_ref = csv_header_new(kept_table_header, kept_table_header_len);
            flow.csv_header = flow.csv_header_ref->bytes;
            flow.csv_header_len = kept_table_header_len;
            flow.csv_header_id = kept_table_header_id;
        }
    }
    if (kind == 57 && count == 0 && compose_argc >= 2 && compose_argv != NULL) {
        size_t ai, am = (size_t)(compose_argc - 1);
        if (flow.member_items != NULL) {
            size_t mi;
            for (mi = 0; mi < flow.member_count; mi++) free(flow.member_items[mi]);
            free(flow.member_items);
            free(flow.member_lens);
            flow.member_items = NULL;
            flow.member_lens = NULL;
            flow.member_count = 0;
        }
        flow.member_items = calloc(am, sizeof *flow.member_items);
        flow.member_lens = calloc(am, sizeof *flow.member_lens);
        if (flow.member_items == NULL || flow.member_lens == NULL)
            compose_oom();
        for (ai = 0; ai < am; ai++) {
            const char *aw = compose_argv[ai + 1] == NULL ? "" : compose_argv[ai + 1];
            size_t al = strlen(aw);
            flow.member_items[ai] = dup_buf_owned(aw, al);
            flow.member_lens[ai] = al;
        }
        flow.member_count = am;
        flow.has_members = 1;
    }
    if (kind == 50)
        remember_flow("the token");
    /* D327. The whole table keeps the data rows, after the column names. */
    if (kind == 34 && count == 1)
        remember_flow("the rows");
    free_collected(lines, count);
}

static void do_mail(const struct cnode *step) {
    /* D335. The fifth text line is a stored name. The secret bytes stay
       off the command line. A bad password is rejected here, so a block
       can contain it, and send_mail is not called. */
    struct result_line *lines = NULL;
    size_t count = 0;
    size_t at = 0;
    uint32_t index;
    int seen = 0;
    int secret_ok = 0;
    static const char reason[] = "send mail could not read a password\n";
    for (index = 0; index < step->nkids; index++) {
        if (step->kids[index].kind == 1)
            count++;
    }
    if (count > 0) {
        lines = calloc(count, sizeof *lines);
        if (lines == NULL)
            compose_oom();
    }
    for (index = 0; index < step->nkids; index++) {
        struct bytes got;
        int exact = 0;
        char *copy;
        const struct cnode *kid;
        size_t free_at;
        if (step->kids[index].kind != 1)
            continue;
        kid = &step->kids[index];
        if (seen == 4) {
            uint32_t s = kid->slot;
            if (kid->tag != P906_TAG_STORED || s == 0 || s > slot_table_count
                || !name_slots[s].present
                || take_mail_secret(
                    name_slots[s].name, name_slots[s].name_len,
                    name_slots[s].bytes == NULL ? "" : name_slots[s].bytes,
                    name_slots[s].bytes_len
                ) != 0) {
                for (free_at = 0; free_at < at; free_at++)
                    free((void *)lines[free_at].text);
                free(lines);
                step_failed(reason, sizeof reason - 1, 0);
                return;
            }
            copy = dup_buf_owned(name_slots[s].name, name_slots[s].name_len);
            lines[at].text = copy;
            lines[at].length = name_slots[s].name_len;
            secret_ok = 1;
        } else {
            resolve_kid(kid, &got, &exact, NULL);
            copy = malloc(got.len + 1);
            if (copy == NULL)
                compose_oom();
            if (got.len > 0 && got.data != NULL)
                memcpy(copy, got.data, got.len);
            copy[got.len] = '\0';
            lines[at].text = copy;
            lines[at].length = got.len;
            (void)exact;
        }
        at++;
        seen++;
    }
    if (!secret_ok) {
        for (at = 0; at < count; at++)
            free((void *)lines[at].text);
        free(lines);
        step_failed(reason, sizeof reason - 1, 0);
        return;
    }
    {
        int mail_failed = send_mail(lines, count);
        for (at = 0; at < count; at++)
            free((void *)lines[at].text);
        free(lines);
        if (mail_failed == 2) {
            fail_step("send mail could not find curl", "", 0);
            return;
        }
        if (mail_failed) {
            fail_step("send mail could not encrypt the connection", "", 0);
            return;
        }
        flow_produce_empty();
    }
}

/* A path watch reports bare names. A move of the path reads the
   watched folder. The four-line folder form writes the cleaned name
   with the original ending in lowercase. D382. */
static void watch_move_copy_or_delete(
    const struct cnode *step, struct result_line *lines, size_t count,
    const struct step_result *out
) {
    char *joined = NULL;
    char *cleaned = NULL;
    char *dest = NULL;
    const char *held = NULL;
    size_t held_len = 0;
    struct result_line moved[4];
    const char *bare;
    const struct cnode *source_kid = nth_text_kid(step, 1);
    struct flow_value src_meta;
    const char *src_watch_dir = NULL;
    size_t src_watch_len = 0;
    int source_is_path = 0;
    int copying;
    int replacing = (step->op_form & 16) != 0;
    memset(&src_meta, 0, sizeof src_meta);
    free(watch_moved_file);
    watch_moved_file = NULL;
    watch_moved_file_len = 0;
    if (source_kid != NULL && !source_kid->quoted) {
        if (source_kid->tag == P906_TAG_MEMBER || source_kid->tag == P906_TAG_LAST || source_kid->tag == P906_TAG_STORED) {
            int snl = 0, sreal = 0;
            if (resolve_value_kid(source_kid, &src_meta, &snl, &sreal) == 0
                && src_meta.watched_ctx && src_meta.watched_dir != NULL) {
                source_is_path = 1;
                src_watch_dir = src_meta.watched_dir;
                src_watch_len = src_meta.watched_dir_len;
            }
        } else if (watch_changed_member && watch_folder != NULL && kid_says(source_kid, "the path")) {
            source_is_path = 1;
            src_watch_dir = watch_folder;
            src_watch_len = strlen(watch_folder);
        }
    }
    if (
        src_watch_dir != NULL
        && count >= 2
        && source_is_path
    ) {
        joined = join_folder(
            src_watch_dir, src_watch_len, lines[1].text
        );
        if (joined == NULL)
            compose_oom();
        held = lines[1].text;
        held_len = lines[1].length;
        bare = held;
        lines[1].text = joined;
        lines[1].length = strlen(joined);
    } else
        bare = count >= 2 ? lines[1].text : NULL;
    if (
        src_watch_dir != NULL
        && source_is_path
        && count == (size_t)(4 + replacing)
        && (same_word(lines[0].text, lines[0].length, "move")
            || same_word(lines[0].text, lines[0].length, "copy"))
        && same_word(lines[2].text, lines[2].length, "the folder")
    ) {
        cleaned = cleaned_bare_name(bare == NULL ? "" : bare);
        if (cleaned == NULL)
            compose_oom();
        dest = join_folder(lines[3].text, lines[3].length, cleaned);
        if (dest == NULL)
            compose_oom();
        moved[0] = lines[0];
        moved[1] = lines[1];
        moved[2].text = dest;
        moved[2].length = strlen(dest);
        if (replacing) moved[3] = lines[4];
        move_copy_or_delete(moved, 3 + replacing);
        if (!out->failed)
            remember_moved_file(dest, strlen(dest));
        if (held != NULL) {
            lines[1].text = held;
            lines[1].length = held_len;
        }
        free(cleaned);
        free(dest);
        free(joined);
        flow_free(&src_meta);
        return;
    }
    copying = count >= 1
        && same_word(lines[0].text, lines[0].length, "copy");
    move_copy_or_delete(lines, count);
    if (
        !out->failed
        && count == (size_t)(3 + replacing)
        && (
            copying
            || same_word(lines[0].text, lines[0].length, "move")
        )
    )
        remember_moved_file(lines[2].text, lines[2].length);
    if (held != NULL) {
        lines[1].text = held;
        lines[1].length = held_len;
    }
    free(joined);
    flow_free(&src_meta);
}


/* === Operations 70..75 (Stage E) === */

static int strip_one_path_nl(const char *in, size_t in_len, const char **out, size_t *out_len) {
    if (in == NULL)
        return -1;
    if (in_len > 0 && in[in_len - 1] == '\n')
        in_len--;
    if (in_len == 0)
        return -1;
    for (size_t i = 0; i < in_len; i++) {
        if (in[i] == '\0' || in[i] == '\n' || in[i] == '\r')
            return -1;
    }
    *out = in;
    *out_len = in_len;
    return 0;
}

static void do_file_exists(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *raw = NULL;
    size_t raw_len = 0;
    char *probe = NULL;
    struct stat st;
    if (collect_step_lines(step, &lines, &count) != 0 || count != 1) {
        free_collected(lines, count);
        compose_refuse(step);
    }
    if (strip_one_path_nl(lines[0].text, lines[0].length, &raw, &raw_len) != 0) {
        free_collected(lines, count);
        fail_step("file exists could not use the path", "", 0);
        return;
    }
    probe = malloc(raw_len + 1);
    if (probe == NULL) {
        free_collected(lines, count);
        compose_oom();
    }
    memcpy(probe, raw, raw_len);
    probe[raw_len] = '\0';
    /* §70: trailing slashes must never force a final link to be followed,
       while still reporting ENOTDIR on a regular file like reg.txt/. */
    {
        size_t plen = raw_len;
        while (plen > 1 && probe[plen - 1] == '/')
            plen--;
        if (plen < raw_len) {
            char saved_ch = probe[plen];
            probe[plen] = '\0';
            if (lstat(probe, &st) == 0 && S_ISLNK(st.st_mode)) {
                free(probe);
                free_collected(lines, count);
                flow_produce_empty();
                return;
            }
            probe[plen] = saved_ch;
        }
    }
    if (lstat(probe, &st) != 0) {
        int saved = errno;
        free(probe);
        if (saved == ENOENT) {
            free_collected(lines, count);
            flow_produce_empty();
            return;
        }
        fail_step("file exists could not inspect ", raw, raw_len);
        free_collected(lines, count);
        return;
    }
    free(probe);
    free_collected(lines, count);
    if (S_ISREG(st.st_mode))
        flow_produce("yes\n", 4, FLOW_TEXT);
    else
        flow_produce_empty();
}

static int sfc_same_stat(const struct stat *a, const struct stat *b) {
    return a->st_dev == b->st_dev
        && a->st_ino == b->st_ino
        && a->st_size == b->st_size
        && a->st_mtim.tv_sec == b->st_mtim.tv_sec
        && a->st_mtim.tv_nsec == b->st_mtim.tv_nsec
        && a->st_ctim.tv_sec == b->st_ctim.tv_sec
        && a->st_ctim.tv_nsec == b->st_ctim.tv_nsec;
}

static int sfc_open_check(
    const char *path, size_t path_len,
    int separate, int allow_missing,
    int *fd_out, struct stat *st_out, int *absent_out
) {
    struct stat entry_st;
    struct stat fd_st;
    int fd;
    *fd_out = -1;
    *absent_out = 0;
    if (separate) {
        int found_link = 0;
        if (j1_check_no_symlink_components(path, &found_link) != 0) {
            int saved = errno;
            if (saved == ENOENT) {
                if (allow_missing) {
                    *absent_out = 1;
                    return 0;
                }
                fail_step("same file contents could not find ", path, path_len);
                return -1;
            }
            fail_step("same file contents could not inspect ", path, path_len);
            return -1;
        }
        if (found_link) {
            fail_step("same file contents cannot follow a symbolic link in ", path, path_len);
            return -1;
        }
        if (lstat(path, &entry_st) != 0) {
            int saved = errno;
            if (saved == ENOENT && allow_missing) {
                *absent_out = 1;
                return 0;
            }
            if (saved == ENOENT)
                fail_step("same file contents could not find ", path, path_len);
            else
                fail_step("same file contents could not inspect ", path, path_len);
            return -1;
        }
    } else {
        if (stat(path, &entry_st) != 0) {
            int saved = errno;
            if (saved == ENOENT && allow_missing) {
                *absent_out = 1;
                return 0;
            }
            if (saved == ENOENT)
                fail_step("same file contents could not find ", path, path_len);
            else
                fail_step("same file contents could not inspect ", path, path_len);
            return -1;
        }
    }
    if (!S_ISREG(entry_st.st_mode)) {
        fail_step("same file contents requires a regular file ", path, path_len);
        return -1;
    }
    for (;;) {
        fd = open(path, O_RDONLY | O_CLOEXEC | (separate ? O_NOFOLLOW : 0));
        if (fd < 0 && errno == EINTR)
            continue;
        break;
    }
    if (fd < 0) {
        int saved = errno;
        if (saved == ENOENT)
            fail_step("same file contents detected a change in ", path, path_len);
        else if (separate && saved == ELOOP)
            fail_step("same file contents cannot follow a symbolic link in ", path, path_len);
        else
            fail_step("same file contents could not read ", path, path_len);
        return -1;
    }
    if (fstat(fd, &fd_st) != 0) {
        close(fd);
        fail_step("same file contents detected a change in ", path, path_len);
        return -1;
    }
    if (!S_ISREG(fd_st.st_mode) || !sfc_same_stat(&entry_st, &fd_st)) {
        close(fd);
        fail_step("same file contents detected a change in ", path, path_len);
        return -1;
    }
    *fd_out = fd;
    *st_out = fd_st;
    return 0;
}

static int sfc_recheck(
    const char *path, size_t path_len,
    int fd, const struct stat *orig, int separate, int was_absent
) {
    struct stat path_st;
    struct stat fd_st;
    if (was_absent) {
        int rc = separate ? lstat(path, &path_st) : stat(path, &path_st);
        if (rc != 0 && errno == ENOENT)
            return 0;
        fail_step("same file contents detected a change in ", path, path_len);
        return -1;
    }
    if (fstat(fd, &fd_st) != 0 || !sfc_same_stat(orig, &fd_st)) {
        fail_step("same file contents detected a change in ", path, path_len);
        return -1;
    }
    if (separate) {
        int found_link = 0;
        if (j1_check_no_symlink_components(path, &found_link) != 0
            || found_link
            || lstat(path, &path_st) != 0
            || !sfc_same_stat(orig, &path_st)) {
            fail_step("same file contents detected a change in ", path, path_len);
            return -1;
        }
    } else {
        if (stat(path, &path_st) != 0 || !sfc_same_stat(orig, &path_st)) {
            fail_step("same file contents detected a change in ", path, path_len);
            return -1;
        }
    }
    return 0;
}

static void do_same_file_contents(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *r1 = NULL, *r2 = NULL;
    size_t r1_len = 0, r2_len = 0;
    char *p1 = NULL, *p2 = NULL;
    int opt_second = (step->op_form & 1) != 0;
    int separate = (step->op_form & 2) != 0;
    int fd1 = -1, fd2 = -1;
    struct stat st1, st2;
    int absent1 = 0, absent2 = 0;
    int equal = 1;
    int failed = 0;

    if (collect_step_lines(step, &lines, &count) != 0 || count < 2) {
        free_collected(lines, count);
        compose_refuse(step);
    }
    if (strip_one_path_nl(lines[0].text, lines[0].length, &r1, &r1_len) != 0) {
        free_collected(lines, count);
        fail_step("same file contents could not use the first path", "", 0);
        return;
    }
    if (strip_one_path_nl(lines[1].text, lines[1].length, &r2, &r2_len) != 0) {
        free_collected(lines, count);
        fail_step("same file contents could not use the second path", "", 0);
        return;
    }
    p1 = copy_span(r1, r1_len);
    p2 = copy_span(r2, r2_len);
    if (p1 == NULL || p2 == NULL) {
        free(p1);
        free(p2);
        free_collected(lines, count);
        compose_oom();
    }
    if (sfc_open_check(p1, r1_len, separate, 0, &fd1, &st1, &absent1) != 0) {
        failed = 1;
        goto done;
    }
    if (sfc_open_check(p2, r2_len, separate, opt_second, &fd2, &st2, &absent2) != 0) {
        failed = 1;
        goto done;
    }
    if (absent2) {
        if (sfc_recheck(p1, r1_len, fd1, &st1, separate, 0) != 0
            || sfc_recheck(p2, r2_len, -1, NULL, separate, 1) != 0) {
            failed = 1;
            goto done;
        }
        equal = 0;
        goto done;
    }
    if (separate && st1.st_dev == st2.st_dev && st1.st_ino == st2.st_ino) {
        fail_step("same file contents requires separate files", "", 0);
        failed = 1;
        goto done;
    }
    {
        unsigned char b1[65536];
        unsigned char b2[65536];
        off_t compared = 0;
        for (;;) {
            size_t g1 = 0, g2 = 0;
            while (g1 < sizeof b1) {
                ssize_t n = read(fd1, b1 + g1, sizeof b1 - g1);
                if (n < 0) {
                    if (errno == EINTR) continue;
                    fail_step("same file contents could not read ", p1, r1_len);
                    failed = 1;
                    goto done;
                }
                if (n == 0) {
                    if (compared + (off_t)g1 < st1.st_size) {
                        fail_step("same file contents detected a change in ", p1, r1_len);
                        failed = 1;
                        goto done;
                    }
                    break;
                }
                g1 += (size_t)n;
            }
            while (g2 < sizeof b2) {
                ssize_t n = read(fd2, b2 + g2, sizeof b2 - g2);
                if (n < 0) {
                    if (errno == EINTR) continue;
                    fail_step("same file contents could not read ", p2, r2_len);
                    failed = 1;
                    goto done;
                }
                if (n == 0) {
                    if (compared + (off_t)g2 < st2.st_size) {
                        fail_step("same file contents detected a change in ", p2, r2_len);
                        failed = 1;
                        goto done;
                    }
                    break;
                }
                g2 += (size_t)n;
            }
            if (g1 != g2 || memcmp(b1, b2, g1) != 0) {
                equal = 0;
                break;
            }
            if (g1 == 0) break;
            compared += (off_t)g1;
        }
    }
    if (sfc_recheck(p1, r1_len, fd1, &st1, separate, 0) != 0
        || sfc_recheck(p2, r2_len, fd2, &st2, separate, 0) != 0) {
        failed = 1;
        goto done;
    }

done:
    if (fd1 >= 0) close(fd1);
    if (fd2 >= 0) close(fd2);
    free(p1);
    free(p2);
    free_collected(lines, count);
    if (failed)
        return;
    if (equal)
        flow_produce("yes\n", 4, FLOW_TEXT);
    else
        flow_produce_empty();
}

static void do_join_path(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    size_t i;
    char *acc = NULL;
    size_t acc_len = 0;
    int saw_abs_later = 0;
    int saw_dotdot = 0;
    if (collect_step_lines(step, &lines, &count) != 0 || count < 2) {
        free_collected(lines, count);
        compose_refuse(step);
    }
    /* §72 strict validation order across ALL inputs: (1) shape/invalid, (2) abs later, (3) any .. */
    for (i = 0; i < count; i++) {
        char *norm = NULL;
        size_t norm_len = 0;
        int had_dd = 0;
        int is_abs = 0;
        if (j1_normalize_path(lines[i].text, lines[i].length, 0, &norm, &norm_len, &had_dd, &is_abs) != 0) {
            free_collected(lines, count);
            fail_step("join path could not use the path", "", 0);
            return;
        }
        free(norm);
        if (i > 0 && is_abs)
            saw_abs_later = 1;
        if (had_dd)
            saw_dotdot = 1;
    }
    if (saw_abs_later) {
        free_collected(lines, count);
        fail_step("join path requires a relative component", "", 0);
        return;
    }
    if (saw_dotdot) {
        free_collected(lines, count);
        fail_step("join path cannot use a parent component", "", 0);
        return;
    }
    for (i = 0; i < count; i++) {
        char *norm = NULL;
        size_t norm_len = 0;
        int had_dd = 0;
        int is_abs = 0;
        if (j1_normalize_path(lines[i].text, lines[i].length, 1, &norm, &norm_len, &had_dd, &is_abs) != 0) {
            free(acc);
            free_collected(lines, count);
            fail_step(had_dd ? "join path cannot use a parent component" : "join path could not use the path", "", 0);
            return;
        }
        if (i == 0) {
            acc = norm;
            acc_len = norm_len;
        } else {
            size_t jlen = acc_len + 1 + norm_len;
            char *joined = malloc(jlen + 1);
            char *jnorm = NULL;
            size_t jnorm_len = 0;
            int jdd = 0, jabs = 0;
            if (joined == NULL) {
                free(norm);
                free(acc);
                free_collected(lines, count);
                compose_oom();
            }
            memcpy(joined, acc, acc_len);
            joined[acc_len] = '/';
            memcpy(joined + acc_len + 1, norm, norm_len);
            joined[jlen] = '\0';
            free(acc);
            free(norm);
            if (j1_normalize_path(joined, jlen, 1, &jnorm, &jnorm_len, &jdd, &jabs) != 0) {
                free(joined);
                free_collected(lines, count);
                fail_step(jdd ? "join path cannot use a parent component" : "join path could not use the path", "", 0);
                return;
            }
            free(joined);
            acc = jnorm;
            acc_len = jnorm_len;
        }
    }
    free_collected(lines, count);
    add_bytes(&acc, &acc_len, "\n", 1);
    set_flow(acc, acc_len);
    free(acc);
}

static void do_file_name(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *src_bytes = NULL;
    size_t src_len = 0;
    char *norm = NULL;
    size_t norm_len = 0;
    int had_dd = 0, is_abs = 0;
    const char *slash;
    const char *base;
    size_t blen;
    char *out = NULL;
    size_t out_len = 0;
    if (collect_step_lines(step, &lines, &count) != 0) {
        free_collected(lines, count);
        compose_oom();
    }
    if (count == 1) {
        src_bytes = lines[0].text;
        src_len = lines[0].length;
    } else if (count == 0) {
        src_bytes = flow_bytes == NULL ? "" : flow_bytes;
        src_len = flow_len;
    } else {
        free_collected(lines, count);
        compose_refuse(step);
    }
    if (j1_normalize_path(src_bytes, src_len, 0, &norm, &norm_len, &had_dd, &is_abs) != 0) {
        free_collected(lines, count);
        fail_step("file name could not use the path", "", 0);
        return;
    }
    free_collected(lines, count);
    if (norm_len == 1 && (norm[0] == '/' || norm[0] == '.')) {
        free(norm);
        fail_step("file name requires a final component", "", 0);
        return;
    }
    slash = strrchr(norm, '/');
    base = slash == NULL ? norm : slash + 1;
    blen = strlen(base);
    add_bytes(&out, &out_len, base, blen);
    add_bytes(&out, &out_len, "\n", 1);
    free(norm);
    set_flow(out, out_len);
    free(out);
}

static void do_parent_folder(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *src_bytes = NULL;
    size_t src_len = 0;
    char *norm = NULL;
    size_t norm_len = 0;
    int had_dd = 0, is_abs = 0;
    const char *slash;
    char *out = NULL;
    size_t out_len = 0;
    if (collect_step_lines(step, &lines, &count) != 0) {
        free_collected(lines, count);
        compose_oom();
    }
    if (count == 1) {
        src_bytes = lines[0].text;
        src_len = lines[0].length;
    } else if (count == 0) {
        src_bytes = flow_bytes == NULL ? "" : flow_bytes;
        src_len = flow_len;
    } else {
        free_collected(lines, count);
        compose_refuse(step);
    }
    if (j1_normalize_path(src_bytes, src_len, 0, &norm, &norm_len, &had_dd, &is_abs) != 0) {
        free_collected(lines, count);
        fail_step("parent folder could not use the path", "", 0);
        return;
    }
    free_collected(lines, count);
    slash = strrchr(norm, '/');
    if (slash == NULL) {
        add_bytes(&out, &out_len, ".\n", 2);
    } else if (slash == norm) {
        add_bytes(&out, &out_len, "/\n", 2);
    } else {
        add_bytes(&out, &out_len, norm, (size_t)(slash - norm));
        add_bytes(&out, &out_len, "\n", 1);
    }
    free(norm);
    set_flow(out, out_len);
    free(out);
}

static void do_relative_path(const struct cnode *step) {
    struct result_line *lines = NULL;
    size_t count = 0;
    const char *path_bytes = NULL;
    size_t path_len = 0;
    const char *base_bytes = NULL;
    size_t base_len = 0;
    char *np = NULL, *nb = NULL;
    size_t np_len = 0, nb_len = 0;
    int p_dd = 0, b_dd = 0;
    int p_abs = 0, b_abs = 0;
    int p_bad = 0, b_bad = 0;
    char *out = NULL;
    size_t out_len = 0;
    if (collect_step_lines(step, &lines, &count) != 0) {
        free_collected(lines, count);
        compose_oom();
    }
    if (count == 1) {
        path_bytes = flow_bytes == NULL ? "" : flow_bytes;
        path_len = flow_len;
        base_bytes = lines[0].text;
        base_len = lines[0].length;
    } else {
        free_collected(lines, count);
        compose_refuse(step);
    }
    p_bad = j1_normalize_path(path_bytes, path_len, 1, &np, &np_len, &p_dd, &p_abs) != 0;
    if (p_bad && !p_dd) {
        free(np);
        free_collected(lines, count);
        fail_step("relative path could not use the path", "", 0);
        return;
    }
    b_bad = j1_normalize_path(base_bytes, base_len, 1, &nb, &nb_len, &b_dd, &b_abs) != 0;
    free_collected(lines, count);
    if (b_bad && !b_dd) {
        free(np);
        free(nb);
        fail_step("relative path could not use the base", "", 0);
        return;
    }
    if (p_dd || b_dd) {
        free(np);
        free(nb);
        fail_step("relative path cannot use a parent component", "", 0);
        return;
    }
    if (p_abs != b_abs) {
        free(np);
        free(nb);
        fail_step("relative path requires matching path types", "", 0);
        return;
    }
    if (strcmp(nb, ".") == 0) {
        add_bytes(&out, &out_len, np, np_len);
        add_bytes(&out, &out_len, "\n", 1);
    } else if (strcmp(nb, "/") == 0) {
        if (strcmp(np, "/") == 0) {
            add_bytes(&out, &out_len, ".\n", 2);
        } else {
            add_bytes(&out, &out_len, np + 1, np_len - 1);
            add_bytes(&out, &out_len, "\n", 1);
        }
    } else if (strcmp(np, nb) == 0) {
        add_bytes(&out, &out_len, ".\n", 2);
    } else if (np_len > nb_len && memcmp(np, nb, nb_len) == 0 && np[nb_len] == '/') {
        add_bytes(&out, &out_len, np + nb_len + 1, np_len - nb_len - 1);
        add_bytes(&out, &out_len, "\n", 1);
    } else {
        free(np);
        free(nb);
        fail_step("relative path is outside the base", "", 0);
        return;
    }
    free(np);
    free(nb);
    set_flow(out, out_len);
    free(out);
}

static void run_step_inner(const struct cnode *step, int last,
                           const struct step_context *ctx,
                           struct step_result *out) {
    struct result_line *lines = NULL;
    size_t count = 0;
    int incoming_live = file_source.live;
    out->retry_exhausted = 0;
    /* D383. A previous command, or a choose whose path ended on a
       command, still has the flag set. Record that live status, then
       clear. Inside a retry try the record stays provisional. */
    if (out->command_failed)
        record_live_status();
    out->command_failed = 0;
    out->failed_command = NULL;
    /* §K2/§K3: Evaluate separate 'from' source operand while keeping incoming 'last' for sibling operands. */
    struct flow_value prev_from_last;
    int prev_from_active = from_last_active;
    int did_from_save = 0;
    memset(&prev_from_last, 0, sizeof prev_from_last);
    if (step->has_source && step->source != NULL) {
        struct flow_value src_val;
        int no_nl = 0, real = 0;
        prev_from_last = from_saved_last;
        memset(&from_saved_last, 0, sizeof from_saved_last);
        flow_copy_into(&from_saved_last, &flow);
        from_last_active = 1;
        did_from_save = 1;
        resolve_value_kid(step->source, &src_val, &no_nl, &real);
        (void)no_nl;
        (void)real;
        flow_free(&flow);
        flow = src_val;
        if (step->token == 37 && (step->source->tag == P906_TAG_NUMBER
                                  || step->source->tag == P906_TAG_QUOTED))
            flow.kind = FLOW_SECONDS;
        memset(&src_val, 0, sizeof src_val);
        /* Sync legacy .inc globals from owned value metadata for §K3 consistency. */
        if (flow.raw_json && flow.raw_json_bytes != NULL) {
            restore_opt(&kept_block, &kept_block_length, flow.raw_json_bytes, flow.raw_json_len);
            compose_field_raw = 1;
        } else {
            restore_opt(&kept_block, &kept_block_length, flow.bytes, flow.len);
            compose_field_raw = 0;
        }
        if (flow.csv_header != NULL) {
            if (kept_table_header == NULL || kept_table_header_id != flow.csv_header_id) {
                restore_opt(&kept_table_header, &kept_table_header_len, flow.csv_header, flow.csv_header_len);
                kept_table_header_id = flow.csv_header_id;
            }
        }
        if (flow.kind == FLOW_SECONDS) {
            long long secs = 0;
            if (whole_number_text(flow.bytes == NULL ? "" : flow.bytes, flow.len, &secs)) {
                kept_seconds = (time_t)secs;
                kept_seconds_ready = 1;
            }
            if (flow.zone != NULL)
                restore_opt(&kept_zone, NULL, flow.zone, flow.zone_len);
        } else {
            kept_seconds_ready = 0;
        }
        file_source.live = 0;
        incoming_live = 0;
        pass_input = 0;
        line_from_member = 0;
        flow_named = 0;
        flow_result_written = 0;
    }
    switch (step->token) {
    case 1:
        do_choose(step, last, ctx, out);
        break;
    case 2:
        do_repeat(step, last, ctx, out);
        break;
    case 3:
        out->stopped = 1;
        break;
    case 4:
        do_name(step, last, ctx);
        break;
    case 5: {
        int held = compare_holds(step, ctx, out);
        /* D346. A match keeps yes. A miss keeps nothing, so a later
           choose that reads the text does not hold. */
        if (out->failed)
            break;
        if (held)
            set_flow("yes\n", 4);
        else
            flow_produce_empty();
        break;
    }
    case 6:
        do_hand(step, ctx);
        break;
    case 7:
        do_read(step);
        break;
    case 8:
        write_parts(step, 0);
        break;
    case 9:
        write_parts(step, 1);
        break;
    case 10:
        do_list(step);
        break;
    case 11:
        do_find_name(step);
        break;
    case 12:
        if (collect_step_lines(step, &lines, &count) != 0)
            compose_oom();
        watch_move_copy_or_delete(step, lines, count, out);
        if (!out->failed) {
            if (watch_folder != NULL && watch_moved_file != NULL) {
                char *qline = malloc(watch_moved_file_len + 2);
                if (qline == NULL) compose_oom();
                memcpy(qline, watch_moved_file, watch_moved_file_len);
                qline[watch_moved_file_len] = '\n';
                qline[watch_moved_file_len + 1] = '\0';
                flow_produce(qline, watch_moved_file_len + 1, FLOW_TEXT);
                flow.quiet = 1;
                free(qline);
            }
            else
                flow_produce_empty();
        }
        break;
    case 13:
        do_search(step, ctx, out);
        break;
    case 14:
        do_replace(step);
        break;
    case 15:
        do_split(step);
        break;
    case 16:
    case 17:
    case 18:
    case 33:
    case 36:
    case 42:
    case 43:
    case 44:
    case 52:
    case 54:
    case 55:
        leaf_show(step, (int)step->token);
        break;
    case 19:
        do_time(step);
        break;
    case 20:
        do_wait(step);
        break;
    case 21:
        do_how_long(step, ctx, out);
        break;
    case 22:
    case 27:
    case 34:
    case 35:
    case 49:
    case 50:
    case 57:
    case 58:
    case 59:
    case 60:
        leaf_capture(step, (int)step->token);
        break;
    case 23: {
        const struct cnode *inner = step;
        int direct = ctx->direct_parent == 31 || ctx->direct_parent == 29;
        if (do_command(inner, 0) != 0) {
            if (direct)
                note_command_failure(inner, ctx);
            else
                hand_reason_text(command_failure_reason(), command_executable.text,
                                 command_failure_includes_command() ? command_executable.length : 0, 1);
            out->failed = 1;
        } else if (!status_is_zero()) {
            if (direct) {
                out->status_stop_step = step;
                out->failed = 1;
            } else {
                out->command_failed = 1;
                out->failed_command = step;
            }
        }
        break;
    }
    case 24:
        compose_refuse(step);
        break;
    case 25:
        do_workdir(step);
        break;
    case 26:
        do_count(step);
        break;
    case 28:
        do_fail(step, ctx);
        break;
    case 29:
        do_retry(step, last, ctx, out);
        break;
    case 30:
        do_once(step, last, ctx, out);
        break;
    case 31:
        do_order(step, last, ctx, out);
        break;
    case 32:
        do_watch(step, ctx, out);
        break;
    case 37:
        do_format(step);
        break;
    case 38:
        do_listen(step, ctx, out);
        break;
    case 39:
        if (collect_step_lines(step, &lines, &count) != 0)
            compose_oom();
        /* D318. Finish 0 reports nothing and returns. The reason is
           written here, and only when this try is allowed to speak. */
        {
            int downloaded = download_to_a_file(lines, count, 0);
            if (downloaded != 0) {
            const char *address = "";
            size_t address_len = 0;
            int missing = downloaded == 2;
            int local_write = downloaded == 3;
            const char *dpath = "";
            size_t dpath_len = 0;
            if (count > 0 && lines != NULL && lines[0].text != NULL) {
                address = lines[0].text;
                address_len = lines[0].length;
            }
            if (count > 1 && lines != NULL && lines[1].text != NULL) {
                dpath = lines[1].text;
                dpath_len = lines[1].length;
            }
            if (local_write) {
                fail_step("download to a file could not write ", dpath, dpath_len);
            } else if (!last && ctx->holding == 0 && ctx->catch_depth == 0
                && ctx->listen_depth == 0 && !ctx->member) {
                if (ctx->report) {
                    if (missing) {
                        static const char missing_curl[] =
                            "download to a file could not find curl\n";
                        write_all(2, missing_curl, sizeof missing_curl - 1);
                    } else {
                        static const char prefix[] =
                            "download to a file could not reach ";
                        write_all(2, prefix, sizeof prefix - 1);
                        if (address_len > 0)
                            write_all(2, address, address_len);
                        write_all(2, "\n", 1);
                    }
                } else if (missing) {
                    static const char missing_curl[] =
                        "download to a file could not find curl\n";
                    stash_quiet_reason(missing_curl, sizeof missing_curl - 1);
                } else {
                    static const char prefix[] =
                        "download to a file could not reach ";
                    stash_quiet_reason(prefix, sizeof prefix - 1);
                    if (address_len > 0)
                        stash_quiet_reason(address, address_len);
                    stash_quiet_reason("\n", 1);
                }
                out->failed = 1;
            } else if (missing) {
                fail_step("download to a file could not find curl", "", 0);
            } else {
                fail_step(
                    "download to a file could not reach ", address, address_len
                );
            }
            } else {
                flow_produce_empty();
            }
        }
        break;
    case 40: {
        const struct cnode *env_step = env_child(step);
        struct result_line *env = NULL;
        size_t env_count = 0;
        if (collect_texts(step, &lines, &count) != 0)
            compose_oom();
        if (env_step != NULL && collect_env_lines(env_step, &env, &env_count) != 0)
            compose_oom();
        /* D333. Finish 2 writes the reason and returns. A block contains
           the failure. Outside a block the process exits 1. */
        int started_command = start_a_command(lines, count, env, env_count, 2);
        if (started_command != 0) {
            step_rejected();
            break;
        }
        flow_produce_empty();
        break;
    }
    case 41:
        if (collect_texts(step, &lines, &count) != 0)
            compose_oom();
        if (stop_a_running_command(lines, count, 4) != 0) {
            step_rejected();
            break;
        }
        flow_produce_empty();
        break;
    case 45:
        if (collect_step_lines(step, &lines, &count) != 0)
            compose_oom();
        delete_a_row(lines, count);
        if (!out->failed)
            flow_produce_empty();
        break;
    case 46:
        do_random(step);
        break;
    case 47:
        do_math(step, ctx, out);
        break;
    case 48:
        do_hash(step);
        break;
    case 51:
        do_mail(step);
        break;
    case 53:
        if (collect_step_lines(step, &lines, &count) != 0)
            compose_oom();
        if (zip_and_unzip(lines, count, 4) != 0) {
            step_rejected();
            break;
        }
        flow_produce_empty();
        break;
    case 56:
        /* D348. The helper wrote the reason. A block or a retry contains
           it. A missing command returns before pkexec starts. */
        if (collect_texts(step, &lines, &count) != 0)
            compose_oom();
        if (raise_privileges(lines, count) != 0) {
            step_rejected();
            break;
        }
        flow_produce_empty();
        break;
    case 61:
        do_sort(step);
        break;
    case 62:
        do_drop(step);
        break;
    case 63:
        do_take(step);
        break;
    case 64:
        do_keep(step);
        break;
    case 65:
        do_written(step);
        break;
    case 66:
        do_change(step, ctx, out);
        break;
    case 67:
        do_groups(step);
        break;
    case 68:
        do_page(step, ctx, out);
        break;
    case 69:
        do_clock(step, ctx, out);
        break;
    case 70:
        do_file_exists(step);
        break;
    case 71:
        do_same_file_contents(step);
        break;
    case 72:
        do_join_path(step);
        break;
    case 73:
        do_file_name(step);
        break;
    case 74:
        do_parent_folder(step);
        break;
    case 75:
        do_relative_path(step);
        break;
    default:
        compose_refuse(step);
        break;
    }
    free_collected(lines, count);
    /* D381. A successful read sets the live file source. A one-line
       name keeps it. Replace keeps it after a file write. A finished
       parent does not export a nested read. Any other step clears it. */
    if (did_from_save) {
        flow_free(&from_saved_last);
        from_saved_last = prev_from_last;
        from_last_active = prev_from_active;
    }
    /* §K1/§K3: Publish header 'as NAME' directly into checked output_slot on success. */
    if ((!out->failed || (step->token == 29 && out->retry_exhausted)) && step->output_slot > 0) {
        if (step->token == 12 && watch_moved_file != NULL) {
            char *sline = malloc(watch_moved_file_len + 2);
            if (sline == NULL) compose_oom();
            memcpy(sline, watch_moved_file, watch_moved_file_len);
            sline[watch_moved_file_len] = '\n';
            sline[watch_moved_file_len + 1] = '\0';
            slot_set_bytes(step->output_slot, sline, watch_moved_file_len + 1);
            free(sline);
        } else {
            struct flow_value pub;
            memset(&pub, 0, sizeof pub);
            flow_copy_into(&pub, &flow);
            if (pub.kind == FLOW_ABSENT) {
                pub.kind = FLOW_TEXT;
                pub.bytes = dup_buf_owned("", 0);
                pub.len = 0;
            }
            slot_set_value(step->output_slot, &pub);
            flow_free(&pub);
        }
        flow_named = 1;
        if (last && !flow_self_printed) {
            flow_self_printed = 1;
            flow_result_written = 1;
        }
    }
    if (step->token == 7 && step->op_form != 1 && !out->failed) {
        file_source.live = 1;
        remember_file_source();
    } else if (step->token == 4 && name_is_one_line(step) && !out->failed) {
        file_source.live = incoming_live;
    } else if (step->token == 14 && !out->failed && incoming_live) {
        file_source.live = 1;
        remember_file_source();
    } else {
        file_source.live = 0;
    }
    /* D339, amended. A command and a choose pass the failure flag on.
       The choose sets the caught failure only for a block, a retry, a
       listen reply, or a last root. Every other step clears the flag,
       so a repeat or a how-long does not leak a status. The next step
       also clears it at the start. A command earlier on the same path
       does not stop the later steps. An inner choose earlier on an
       outer path does not either. */
    if (step->token != 23 && step->token != 1) {
        /* D383. Record by container, then clear the command flag.
           A stopped block records only the stop. A retry records in
           do_retry. Listen, watch, clock, and at-once keep their
           own exit rules. */
        if (ctx->member == 0 && ctx->listen_depth == 0) {
            if (step->token == 2 || step->token == 21) {
                if (out->command_failed)
                    record_live_status();
            } else if (step->token == 31) {
                if (compose_block_digits_len > 0 && !block_failure_deferred(ctx))
                    record_live_block();
            } else if (step->token == 29) {
                if (out->retry_exhausted && !retry_failure_deferred(ctx))
                    record_retry_kind(out->retry_kind);
            } else if (step->token != 30 && step->token != 32
                && step->token != 38 && step->token != 68
                && step->token != 69) {
                if (out->command_failed)
                    record_live_status();
                if (out->failed && ctx->catch_depth == 0
                    && !out->retry_exhausted && !out->order_failed
                    && ctx->holding == 0)
                    record_live_reject();
            }
        }
        out->command_failed = 0;
        out->failed_command = NULL;
    }
}

static void run_guarded(const struct cnode *step, int last,
                        const struct step_context *ctx,
                        struct step_result *out) {
    jmp_buf *saved = compose_fail_jmp;
    const struct step_context *saved_ctx = active_ctx;
    struct step_result *saved_result = active_result;
    struct flow_value saved_from_fl;
    int saved_from_act = from_last_active;
    jmp_buf here;
    int failed_before = out->failed;
    memset(&saved_from_fl, 0, sizeof saved_from_fl);
    if (from_last_active)
        flow_copy_into(&saved_from_fl, &from_saved_last);
    out->kept_own_output = 0;
    if (setjmp(here) != 0) {
        compose_fail_jmp = saved;
        active_ctx = saved_ctx;
        active_result = saved_result;
        flow_free(&from_saved_last);
        from_saved_last = saved_from_fl;
        from_last_active = saved_from_act;
        if (step != NULL && step->token != 21 && out->failed
            && !out->kept_own_output)
            flow_drop_failed(out);
        return;
    }
    compose_fail_jmp = &here;
    active_ctx = ctx;
    active_result = out;
    run_step_inner(step, last, ctx, out);
    compose_fail_jmp = saved;
    active_ctx = saved_ctx;
    active_result = saved_result;
    flow_free(&saved_from_fl);
    if (step != NULL && step->token != 21 && out->failed && !failed_before
        && !out->kept_own_output)
        flow_drop_failed(out);
}

static struct step_result run_step(const struct cnode *step, int last,
                                   const struct step_context *ctx,
                                   const struct step_result *prior) {
    struct step_result out;
    memset(&out, 0, sizeof out);
    if (prior != NULL) {
        out.retry_kind = prior->retry_kind;
        out.command_failed = prior->command_failed;
        out.failed_command = prior->failed_command;
        out.status_stop_step = prior->status_stop_step;
        out.failed = prior->failed;
        out.order_failed = prior->order_failed;
        out.stopped = prior->stopped;
        out.from_failed_command = prior->from_failed_command;
    }
    run_guarded(step, last, ctx, &out);
    return out;
}

struct cur {
    const unsigned char *p;
    const unsigned char *end;
};

static int read_u32(struct cur *cur, uint32_t *out) {
    if ((size_t)(cur->end - cur->p) < 4)
        return -1;
    *out = (uint32_t)cur->p[0]
        | ((uint32_t)cur->p[1] << 8)
        | ((uint32_t)cur->p[2] << 16)
        | ((uint32_t)cur->p[3] << 24);
    cur->p += 4;
    return 0;
}

static int read_u8(struct cur *cur, uint8_t *out) {
    if (cur->p >= cur->end)
        return -1;
    *out = *cur->p++;
    return 0;
}

static int read_blob(struct cur *cur, char **out, uint32_t *out_len) {
    uint32_t len;
    char *copy;
    if (read_u32(cur, &len) != 0)
        return -1;
    if ((size_t)(cur->end - cur->p) < (size_t)len)
        return -1;
    copy = malloc((size_t)len + 1);
    if (copy == NULL)
        compose_oom();
    if (len > 0)
        memcpy(copy, cur->p, len);
    copy[len] = '\0';
    cur->p += len;
    *out = copy;
    *out_len = len;
    return 0;
}

static int p906_is_ident(const char *s, uint32_t len) {
    uint32_t i;
    if (len == 0 || s == NULL)
        return 0;
    if (!((s[0] >= 'A' && s[0] <= 'Z') || (s[0] >= 'a' && s[0] <= 'z') || s[0] == '_'))
        return 0;
    for (i = 1; i < len; i++) {
        unsigned char c = (unsigned char)s[i];
        if (!((c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z')
              || (c >= '0' && c <= '9') || c == '_'))
            return 0;
    }
    return 1;
}

static int p906_is_reserved_slot(const char *s, uint32_t len) {
    static const char *const reserved[] = {
        "append", "as", "choose", "clock", "column", "columns", "compare",
        "count", "environment", "first", "from", "hash", "label", "last",
        "lines", "math", "nothing", "repeat", "spaces", "stop", "wait",
    };
    size_t i;
    for (i = 0; i < sizeof reserved / sizeof reserved[0]; i++) {
        size_t rl = strlen(reserved[i]);
        if (len == rl && memcmp(s, reserved[i], rl) == 0)
            return 1;
    }
    return 0;
}

static uint8_t p906_expected_source_role(uint8_t op) {
    if (op == 16 || op == 17 || op == 18) return 20;
    if (op == 73 || op == 74 || op == 75) return 2;
    if (op == 37) return 3;
    return 1;
}

static int validate_p906_choose(const struct cnode *node) {
    uint32_t seps[4];
    uint8_t labels[4];
    uint32_t nsep = 0;
    uint32_t i;
    static const uint8_t want_0[] = {0, 0};
    static const uint8_t want_1[] = {0, 0, 3};
    static const uint8_t want_2[] = {1, 2};
    static const uint8_t want_3[] = {1, 3};
    static const uint8_t want_4[] = {1, 2, 3};
    const uint8_t *want = NULL;
    uint32_t want_n = 0;

    if (node->op_form == 0) { want = want_0; want_n = 2; }
    else if (node->op_form == 1) { want = want_1; want_n = 3; }
    else if (node->op_form == 2) { want = want_2; want_n = 2; }
    else if (node->op_form == 3) { want = want_3; want_n = 2; }
    else if (node->op_form == 4) { want = want_4; want_n = 3; }
    else return -1;

    for (i = 0; i < node->nkids; i++) {
        if (node->kids[i].kind == 2) {
            if (nsep >= 4) return -1;
            seps[nsep] = i;
            labels[nsep] = node->kids[i].sep_label;
            nsep++;
        }
    }
    if (nsep != want_n) return -1;
    for (i = 0; i < want_n; i++) {
        if (labels[i] != want[i]) return -1;
    }
    if (seps[0] != 1) return -1;
    if (node->kids[0].kind != 1 && node->kids[0].kind != 3) return -1;
    if ((node->op_form == 2 || node->op_form == 4)
        && (node->kids[0].kind != 3 || node->kids[0].token != 7))
        return -1;
    for (i = 0; i + 1 < nsep; i++) {
        if (seps[i + 1] <= seps[i] + 1) return -1;
    }
    if (node->nkids <= seps[nsep - 1] + 1) return -1;
    return 0;
}

static uint8_t p906_expected_role(
    uint8_t op, uint8_t form, uint32_t idx, uint32_t total_body,
    const struct cnode *c, uint8_t parent_op
) {
    switch (op) {
    case 1:
        if (c->tag == P906_TAG_FIXED && same_word(c->text, c->text_len, "nothing"))
            return P906_ROLE_MARKER;
        return P906_ROLE_VALUE;
    case 2: return 22;
    case 4:
        if (idx == 0) return 7;
        if (parent_op == 13 && form == 4) return 11;
        return P906_ROLE_VALUE;
    case 5: return idx == 2 ? P906_ROLE_MARKER : P906_ROLE_VALUE;
    case 6: return P906_ROLE_VALUE;
    case 7: return form == 1 ? P906_ROLE_MARKER : 2;
    case 8:
        if (c->tag == P906_TAG_FIXED && c->role == P906_ROLE_MODE && idx + 1 == total_body) return P906_ROLE_MODE;
        if (form == 1) return idx == 0 ? P906_ROLE_MARKER : (idx == 1 ? 2 : P906_ROLE_VALUE);
        return idx == 0 ? 2 : P906_ROLE_VALUE;
    case 9: return idx == 0 ? 2 : P906_ROLE_VALUE;
    case 10: return 2;
    case 11: return (form == 1 && idx == 0) ? 2 : P906_ROLE_PATTERN;
    case 12:
        if (idx == 0) return P906_ROLE_MARKER;
        if ((form & 16) && idx + 1 == total_body) return P906_ROLE_MARKER;
        if (idx == 2 && ((form & 7) == 3 || (form & 7) == 4)) return P906_ROLE_MARKER;
        return 2;
    case 13: return (c->tag == P906_TAG_LABEL) ? 11 : P906_ROLE_VALUE;
    case 14: return (form == 1 && idx == 0) ? P906_ROLE_MARKER : P906_ROLE_VALUE;
    case 15:
        if (form == 1 && idx + 1 == total_body)
            return c->tag == P906_TAG_FIXED ? P906_ROLE_MARKER : 19;
        return P906_ROLE_VALUE;
    case 16: return ((form == 2 || form == 3) && idx == 0) ? P906_ROLE_MARKER : 2;
    case 17: if (c->tag == P906_TAG_FIXED && c->role == P906_ROLE_MODE && idx + 1 == total_body) return P906_ROLE_MODE;
        return (form == 1 && idx == 0) ? P906_ROLE_MARKER : 2;
    case 18: return idx == 1 ? P906_ROLE_MARKER : P906_ROLE_KEY;
    case 19: return 24;
    case 20: return 6;
    case 22: return idx == 0 ? P906_ROLE_MARKER : (idx == 2 ? 4 : P906_ROLE_VALUE);
    case 23:
    case 40: return P906_ROLE_VALUE;
    case 24: return 14;
    case 25: return 2;
    case 26: return 10;
    case 27: return idx == 2 ? 8 : P906_ROLE_VALUE;
    case 28: return P906_ROLE_VALUE;
    case 29: return (c->tag == P906_TAG_FIXED && idx == (uint32_t)(form & 1)) ? P906_ROLE_MARKER : 5;
    case 30: return idx == 0 ? 4 : 22;
    case 32: return idx == 1 ? 2 : (idx == 0 ? 4 : P906_ROLE_VALUE);
    case 33: return idx == 0 || idx == 3 ? P906_ROLE_MARKER : (idx == 1 ? P906_ROLE_PATTERN : P906_ROLE_VALUE);
    case 34:
        if (form == 1) return idx == 0 ? P906_ROLE_MARKER : (idx == 1 ? P906_ROLE_KEY : P906_ROLE_ROW);
        return 2;
    case 35:
        if (c->tag == P906_TAG_FIXED && c->role == P906_ROLE_MODE && idx + 1 == total_body) return P906_ROLE_MODE;
        if ((form & 4) && idx == 0) return P906_ROLE_MARKER;
        idx -= (form & 4) ? 1 : 0;
        if ((form & 3) == 1) return idx == 0 ? P906_ROLE_MARKER : (idx == 1 ? 2 : P906_ROLE_KEY);
        if ((form & 3) == 2) return idx == 0 || idx == 2 || c->tag == P906_TAG_FIXED
            ? P906_ROLE_MARKER : (idx == 1 ? 2 : P906_ROLE_VALUE);
        return idx == 0 ? 2 : P906_ROLE_VALUE;
    case 36: return idx == 0 ? 2 : P906_ROLE_KEY;
    case 37: return 17;
    case 38: return idx == 0 ? 4 : P906_ROLE_VALUE;
    case 39: return idx == 1 ? 2 : (idx == 2 ? 4 : P906_ROLE_VALUE);
    case 41: return P906_ROLE_VALUE;
    case 42:
    case 43:
    case 44:
    case 45: return idx == 0 ? 2 : P906_ROLE_VALUE;
    case 46: return 4;
    case 47: return idx == 2 ? P906_ROLE_MARKER : P906_ROLE_WHOLE;
    case 48: return 2;
    case 49: return 8;
    case 50: return idx == 0 ? 4 : P906_ROLE_VALUE;
    case 51: return idx == 4 ? 8 : P906_ROLE_VALUE;
    case 52: return idx == 1 ? 4 : P906_ROLE_VALUE;
    case 53: return idx == 0 ? P906_ROLE_MARKER : 2;
    case 54: return idx == 0 ? 2 : 4;
    case 55: return (idx == 0 || idx == 1) ? 2 : 4;
    case 56: return P906_ROLE_VALUE;
    case 57: return (idx % 2 == 0) ? 12 : P906_ROLE_MODE;
    case 58: {
        int strict = (form & 2) != 0;
        int explicit_dir = (form & 1) != 0;
        uint32_t off = explicit_dir ? 1 : 0;
        if (strict && idx + 1 == total_body) return P906_ROLE_MARKER;
        if (explicit_dir && idx == 0) return 2;
        if (idx == off) return P906_ROLE_MARKER;
        return 16;
    }
    case 59: {
        int explicit_dir = (form & 1) != 0;
        uint32_t off = explicit_dir ? 1 : 0;
        if (explicit_dir && idx == 0) return 2;
        if (idx == off) return P906_ROLE_MARKER;
        return 16;
    }
    case 60: {
        int explicit_dir = (form & 1) != 0;
        uint32_t off = explicit_dir ? 1 : 0;
        if (explicit_dir && idx == 0) return 2;
        if (idx == off) return P906_ROLE_MARKER;
        return P906_ROLE_VALUE;
    }
    case 61:
        if (idx == 0) return P906_ROLE_MARKER;
        if (idx == 1) return c->tag == P906_TAG_FIXED ? P906_ROLE_MARKER : 19;
        return 4;
    case 63:
        if (idx == 0) return c->tag == P906_TAG_FIXED ? P906_ROLE_MARKER : 19;
        return 4;
    case 64:
        if (form >= 2) return idx == 0 || (idx == 1 && c->tag == P906_TAG_FIXED) ? P906_ROLE_MARKER : (idx == 1 ? 19 : (idx == 2 ? 4 : P906_ROLE_VALUE));
        return idx == 0 ? P906_ROLE_MARKER : 5;
    case 65:
        return idx == 0 ? 25 : 17;
    case 66:
        if (idx == 0) return P906_ROLE_WHOLE;
        if (idx == 1) return P906_ROLE_MARKER;
        return 16;
    case 68:
        return idx == 0 ? 4 : P906_ROLE_VALUE;
    case 69:
        return idx == 0 ? 15 : 24;
    case 70:
        return 2;
    case 71:
        return (idx == 0 || idx == 1) ? 2 : P906_ROLE_MARKER;
    case 72:
    case 73:
    case 74:
    case 75:
        return 2;
    default: return 0;
    }
}

static int p906_from_permitted(uint8_t op) {
    switch (op) {
    case 13: case 14: case 16: case 17: case 18:
    case 26: case 37: case 61: case 62: case 63:
    case 64: case 67: case 73: case 74: case 75:
        return 1;
    default:
        return 0;
    }
}

static int p906_arity_ok(uint8_t op, uint32_t n) {
    static const uint8_t min_k[76] = {
        0, 5, 2, 0, 1, 3, 1, 1, 1, 2, 1, 1, 2, 1, 2, 2,
        0, 1, 1, 0, 1, 1, 3, 1, 1, 1, 0, 3, 1, 1, 2, 1,
        3, 3, 1, 2, 2, 1, 4, 3, 1, 0, 4, 4, 6, 4, 1, 3,
        1, 2, 2, 7, 2, 3, 1, 4, 1, 0, 2, 2, 1, 1, 0, 2,
        2, 1, 3, 0, 3, 2, 1, 2, 2, 0, 0, 1
    };
    static const int16_t max_k[76] = {
        0, -1, -1, 0, 2, 3, -1, 1, -1, -1, 1, 2, 4, -1, -1, -1,
        2, 3, 2, 1, 1, 1, -1, -1, -1, 1, 1, 3, -1, 3, 2, -1,
        -1, 4, 3, -1, 2, 1, -1, 3, -1, 0, -1, 4, -1, 4, 1, 3,
        1, 2, 2, -1, 2, 3, 3, 4, -1, -1, 4, 3, 2, 3, 0, 2,
        4, 1, 3, 0, -1, -1, 1, 4, -1, 0, 0, 1
    };
    if (op == 0 || op > 75) return 0;
    if (n < min_k[op]) return 0;
    if (max_k[op] >= 0 && n > (uint32_t)max_k[op]) return 0;
    if ((op == 42 || op == 44) && (n % 2) != 0) return 0;
    return 1;
}

static int validate_p906_tree(const struct cnode *node, uint8_t parent_op) {
    uint32_t i;
    uint32_t seps = 0, sep_at = 0;
    uint8_t op = (uint8_t)node->token;
    if (!p906_arity_ok(op, node->nkids))
        return -1;
    if (node->has_source && node->source != NULL) {
        if (!p906_from_permitted(op))
            return -1;
        if (node->source->role != p906_expected_source_role(op))
            return -1;
        if (node->source->tag == P906_TAG_DEST)
            return -1;
    }
    if (op == 1) {
        if (validate_p906_choose(node) != 0)
            return -1;
    } else if (op == 4) {
        if (node->op_form >= 2 && parent_op != 13)
            return -1;
        if (node->nkids < 1 || node->kids[0].kind != 1
            || node->kids[0].tag != P906_TAG_DEST || node->kids[0].slot == 0)
            return -1;
        if (node->op_form == 4 && (node->nkids < 2 || node->kids[1].kind != 1
            || node->kids[1].role != 11))
            return -1;
    } else if (op == 49) {
        if (node->nkids != 2)
            return -1;
        for (i = 0; i < 2; i++) {
            if (node->kids[i].kind != 1 || node->kids[i].tag != P906_TAG_STORED
                || node->kids[i].slot == 0 || node->kids[i].role != 8)
                return -1;
        }
    } else if (op == 7) {
        if (node->op_form == 1) {
            if (node->nkids != 1 || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "standard input"))
                return -1;
        } else if (node->nkids >= 1 && node->kids[0].kind == 1 && node->kids[0].tag == P906_TAG_FIXED) {
            return -1;
        }
    } else if (op == 8) {
        if (node->op_form == 1) {
            if (node->nkids != 3 + (node->kids[node->nkids - 1].role == P906_ROLE_MODE) || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "exact bytes"))
                return -1;
        } else if (node->nkids >= 1 && node->kids[0].kind == 1 && node->kids[0].tag == P906_TAG_FIXED) {
            return -1;
        }
    } else if (op == 14) {
        if (node->op_form == 1) {
            if (node->nkids < 1 || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "in place"))
                return -1;
        } else if (node->nkids >= 1 && node->kids[0].kind == 1 && node->kids[0].tag == P906_TAG_FIXED) {
            return -1;
        }
    } else if (op == 16) {
        if (node->op_form == 0 && node->nkids != 0) return -1;
        if (node->op_form == 1 && node->nkids != 1) return -1;
        if (node->op_form == 2 || node->op_form == 3) {
            uint32_t want_n = (node->op_form == 2) ? 1u : 2u;
            if (node->nkids != want_n || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "lines"))
                return -1;
        } else if (node->nkids >= 1 && node->kids[0].kind == 1 && node->kids[0].tag == P906_TAG_FIXED) {
            return -1;
        }
    } else if (op == 17) {
        if (node->op_form == 1) {
            if (node->nkids < 1 || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "lines"))
                return -1;
        } else if (node->nkids >= 1 && node->kids[0].kind == 1 && node->kids[0].tag == P906_TAG_FIXED) {
            return -1;
        }
    } else if (op == 18) {
        static const char *types[] = {"", "type string", "type number", "type boolean", "type array", "type object", "type null"};
        if (node->nkids != (node->op_form ? 2u : 1u)) return -1;
        if (node->op_form && (node->kids[1].kind != 1 || node->kids[1].tag != P906_TAG_FIXED
            || !same_word(node->kids[1].text, node->kids[1].text_len, types[node->op_form]))) return -1;
    } else if (op == 22) {
        uint8_t base = node->op_form & 1;
        if (node->nkids < 1 || node->kids[0].kind != 1)
            return -1;
        if (base == 0 && !same_word(node->kids[0].text, node->kids[0].text_len, "GET"))
            return -1;
        if (base == 1 && !same_word(node->kids[0].text, node->kids[0].text_len, "POST"))
            return -1;
    } else if (op == 29) {
        uint32_t marker = node->op_form & 1;
        if (node->nkids != 1u + marker + ((node->op_form & 2) != 0))
            return -1;
        if ((node->op_form & 2) && (node->kids[marker].kind != 1
            || node->kids[marker].tag != P906_TAG_FIXED
            || !same_word(node->kids[marker].text,
                          node->kids[marker].text_len, "quiet failure")))
            return -1;
    } else if (op == 33) {
        if (node->nkids != (node->op_form >= 2 ? 4u : 3u) || node->kids[0].kind != 1)
            return -1;
        if (node->op_form >= 2 && (node->kids[3].kind != 1 || node->kids[3].tag != P906_TAG_FIXED || !same_word(node->kids[3].text, node->kids[3].text_len, "each line"))) return -1;
        if (node->op_form == 0 && !same_word(node->kids[0].text, node->kids[0].text_len, "search"))
            return -1;
        if (node->op_form >= 2 && !same_word(node->kids[0].text, node->kids[0].text_len, node->op_form == 2 ? "search" : "whole")) return -1;
        if (node->op_form == 1 && !same_word(node->kids[0].text, node->kids[0].text_len, "whole"))
            return -1;
    } else if (op == 34) {
        if (node->op_form == 1) {
            if (node->nkids != 3 || node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED
                || !same_word(node->kids[0].text, node->kids[0].text_len, "column"))
                return -1;
        } else if (node->nkids != 1) {
            return -1;
        }
    } else if (op == 35) {
        uint32_t off = (node->op_form & 4) ? 1 : 0;
        if (off && (node->kids[0].tag != P906_TAG_FIXED
            || !same_word(node->kids[0].text, node->kids[0].text_len, "minimal quotes")))
            return -1;
        if ((node->op_form & 3) == 1 && (node->nkids <= off || node->kids[off].tag != P906_TAG_FIXED
            || !same_word(node->kids[off].text, node->kids[off].text_len, "columns"))) return -1;
        if ((node->op_form & 3) == 2 && (node->nkids <= off + 2
            || node->kids[off].tag != P906_TAG_FIXED
            || !same_word(node->kids[off].text, node->kids[off].text_len, "whole")
            || node->kids[off + 2].tag != P906_TAG_FIXED
            || !same_word(node->kids[off + 2].text, node->kids[off + 2].text_len, "columns"))) return -1;
    } else if (op == 12) {
        uint8_t b = node->op_form & 7;
        if (node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED) return -1;
        if (b == 0 && !same_word(node->kids[0].text, node->kids[0].text_len, "delete")) return -1;
        if ((b == 1 || b == 3) && !same_word(node->kids[0].text, node->kids[0].text_len, "move")) return -1;
        if ((b == 2 || b == 4) && !same_word(node->kids[0].text, node->kids[0].text_len, "copy")) return -1;
        unsigned extra = (node->op_form & 16) != 0;
        if (extra && (b == 0 || node->kids[node->nkids - 1].kind != 1
            || node->kids[node->nkids - 1].tag != P906_TAG_FIXED
            || !same_word(node->kids[node->nkids - 1].text,
                node->kids[node->nkids - 1].text_len, "replace"))) return -1;
        if (b == 0 && node->nkids != 2) return -1;
        if ((b == 1 || b == 2) && node->nkids != 3 + extra) return -1;
        if ((b == 3 || b == 4) && (node->nkids != 4 + extra || node->kids[2].kind != 1
            || node->kids[2].tag != P906_TAG_FIXED
            || !same_word(node->kids[2].text, node->kids[2].text_len, "the folder")))
            return -1;
    } else if (op == 26) {
        if (node->op_form == 0 && node->nkids != 0) return -1;
        if (node->op_form == 1 && node->nkids != 1) return -1;
    } else if (op == 38) {
        if (node->nkids < 4 || ((node->nkids - 1) % 3) != 0) return -1;
    } else if (op == 57) {
        if (node->op_form == 0 && node->nkids != 0)
            return -1;
        if (node->op_form == 1 && (node->nkids < 2 || (node->nkids % 2) != 0))
            return -1;
        if (node->op_form == 1) {
            for (i = 1; i < node->nkids; i += 2) {
                if (node->kids[i].kind != 1 || node->kids[i].tag != P906_TAG_DEST || node->kids[i].slot == 0)
                    return -1;
            }
        }
    } else if (op == 53) {
        if (node->kids[0].kind != 1) return -1;
        if (node->op_form == 0 && !same_word(node->kids[0].text, node->kids[0].text_len, "zip")) return -1;
        if (node->op_form == 1 && !same_word(node->kids[0].text, node->kids[0].text_len, "unzip")) return -1;
    } else if (op == 64) {
        if (node->kids[0].kind != 1 || node->kids[0].tag != P906_TAG_FIXED) return -1;
        if (node->op_form == 0 && !same_word(node->kids[0].text, node->kids[0].text_len, "first")) return -1;
        if (node->op_form == 1 && !same_word(node->kids[0].text, node->kids[0].text_len, "last")) return -1;
        if (node->op_form >= 2 && (node->nkids != (node->op_form == 2 ? 4u : 3u) || !same_word(node->kids[0].text, node->kids[0].text_len, node->op_form == 2 ? "where field" : "require fields"))) return -1;
    } else if (op == 60) {
        if (node->nkids != 1 + node->op_form
            || node->kids[node->op_form].tag != P906_TAG_FIXED)
            return -1;
    } else if (op == 66) {
        if (node->nkids != 3 || node->kids[1].tag != P906_TAG_FIXED
            || (!kid_says(&node->kids[1], "add") && !kid_says(&node->kids[1], "subtract")))
            return -1;
    }

    for (i = 0; i < node->nkids; i++) {
        const struct cnode *c = &node->kids[i];
        if (c->kind == 2) {
            seps++;
            sep_at = i;
            if (op == 1) {
                /* validated by validate_p906_choose */
            } else if ((op == 14 || op == 51 || (op == 15 && node->op_form == 1))
                       && c->sep_label == 0) {
                /* legal plain --- separator */
            } else {
                return -1;
            }
        } else if (c->kind == 1) {
            uint8_t want_r = p906_expected_role(op, node->op_form, i, node->nkids, c, parent_op);
            if (c->role == P906_ROLE_MODE && (op == 8 || op == 17 || op == 35)) {
                if (i + 1 != node->nkids || c->tag != P906_TAG_FIXED)
                    return -1;
                (void)writer_mode(node);
            }

            if (c->tag == P906_TAG_DEST && !(op == 4 && i == 0) && !(op == 57 && (i % 2 == 1)))
                return -1;
            if (c->tag == P906_TAG_LABEL && !(op == 13 || (op == 4 && node->op_form == 4 && parent_op == 13 && i == 1)))
                return -1;
            if (want_r != 0 && c->role != want_r) {
                if (!(op == 24 && c->role == 14))
                    return -1;
            }
        } else if (c->kind == 3) {
            if (validate_p906_tree(c, op) != 0)
                return -1;
        }
    }
    if (op == 14) {
        uint32_t min_sep = (node->op_form == 1) ? 2 : 1;
        if (seps != 1 || sep_at < min_sep)
            return -1;
    } else if (op == 15) {
        if (node->op_form == 1) {
            if (seps != 1 || sep_at < 1 || sep_at + 2 != node->nkids)
                return -1;
        } else if (seps != 0) {
            return -1;
        }
    } else if (op == 51) {
        if (seps != 1 || sep_at != 5 || sep_at + 1 >= node->nkids)
            return -1;
    }
    return 0;
}

static int p906_form_valid(uint8_t op, uint8_t form) {
    switch (op) {
    case 1: return form <= 4;
    case 4: return form <= 4;
    case 7: return form <= 1;
    case 8: return form <= 1;
    case 11: return form <= 1;
    case 12: {
        uint8_t base = form & 7;
        uint8_t watched = form & 8;
        if ((form & ~31) != 0) return 0;
        if ((form & 16) && base == 0) return 0;
        if (base == 0) return watched == 0;
        if (base == 1 || base == 2) return 1;
        if (base == 3 || base == 4) return watched != 0;
        return 0;
    }
    case 13: return form <= 1;
    case 14: return form <= 1;
    case 15: return form <= 1;
    case 16: return form <= 3;
    case 17: return form <= 1;
    case 18: return form <= 6;
    case 19: return form <= 1;
    case 22: return form <= 3;
    case 23: return form <= 1;
    case 26: return form <= 1;
    case 29: return form <= 3;
    case 33: return form <= 3;
    case 34: return form <= 1;
    case 35: return form <= 6 && (form & 3) != 3;
    case 40: return form <= 1;
    case 53: return form <= 1;
    case 54: return form <= 1;
    case 57: return form <= 1;
    case 58: return form <= 3;
    case 59: return form <= 1;
    case 60: return form <= 1;
    case 61: return form <= 5;
    case 64: return form <= 3;
    case 69: return form <= 1;
    case 71: return form <= 3;
    default: return form == 0;
    }
}

static int parse_p906_operand(
    struct cur *cur, struct cnode *node, uint32_t max_slot, int in_env
) {
    uint8_t rtag;
    memset(node, 0, sizeof *node);
    if (read_u8(cur, &rtag) != 0 || rtag != 0x02)
        return -1;
    if (read_u32(cur, &node->line) || read_u32(cur, &node->col)
        || read_u8(cur, &node->role) || read_u8(cur, &node->tag)
        || read_u32(cur, &node->slot) || read_u8(cur, &node->capture)
        || read_blob(cur, &node->prefix, &node->prefix_len)
        || read_blob(cur, &node->text, &node->text_len))
        return -1;
    if (node->line < 1 || node->col < 1)
        return -1;
    if (node->role < 1 || node->role > 25)
        return -1;
    if (node->tag < 1 || node->tag > 10)
        return -1;
    /* Slot bounds: positive ONLY on tags 5 and 9, zero elsewhere. */
    if (node->tag == P906_TAG_STORED || node->tag == P906_TAG_DEST) {
        if (node->slot == 0 || node->slot > max_slot)
            return -1;
    } else {
        if (node->slot != 0)
            return -1;
    }
    /* Capture bounds: 1..3 ONLY on tags 3 and 5, zero elsewhere. */
    if (node->capture > 3)
        return -1;
    if (node->capture != 0
        && node->tag != P906_TAG_LAST && node->tag != P906_TAG_STORED)
        return -1;
    /* Prefix: empty except env assignment inside op 24. */
    if (node->prefix_len > 0) {
        if (!in_env || !p906_is_ident(node->prefix, node->prefix_len))
            return -1;
    }
    /* Payload constraints by tag (§K2). */
    switch (node->tag) {
    case P906_TAG_LAST:
    case P906_TAG_MEMBER:
    case P906_TAG_STORED:
    case P906_TAG_STATUS:
    case P906_TAG_BLOCK_FAILED:
        if (node->text_len != 0)
            return -1;
        break;
    case P906_TAG_FIXED:
        if (node->text_len == 0)
            return -1;
        break;
    case P906_TAG_DEST:
        if (node->role == P906_ROLE_MODE) {
            if (!(same_word(node->text, node->text_len, "value")
                  || same_word(node->text, node->text_len, "yes or no")))
                return -1;
        } else if (node->text_len != 0) {
            return -1;
        }
        break;
    case P906_TAG_NUMBER:
        if (node->text_len == 0)
            return -1;
        break;
    default:
        break;
    }
    node->kind = 1;
    node->quoted = (node->tag == P906_TAG_QUOTED || node->tag == P906_TAG_LABEL);
    return 0;
}

static uint8_t p906_child_role(const struct cnode *c) {
    return c->kind == 1 ? c->role : 0;
}

static int parse_p906_step(
    struct cur *cur, struct cnode *node, uint32_t max_slot, int depth
) {
    uint8_t rtag;
    uint8_t op;
    uint8_t src_present;
    uint32_t nkids;
    uint32_t i;
    if (depth > 256)
        return -1;
    memset(node, 0, sizeof *node);
    if (read_u8(cur, &rtag) != 0 || rtag != 0x01)
        return -1;
    if (read_u32(cur, &node->line) || read_u32(cur, &node->col)
        || read_u8(cur, &op) || read_u8(cur, &node->op_form)
        || read_u32(cur, &node->output_slot) || read_u8(cur, &src_present))
        return -1;
    if (node->line < 1 || node->col < 1)
        return -1;
    if (op < 1 || op > 75)
        return -1;
    if (!p906_form_valid(op, node->op_form))
        return -1;
    if (node->output_slot > max_slot)
        return -1;
    if (src_present > 1)
        return -1;
    node->kind = 3;
    node->token = op;
    node->has_source = src_present;
    if (src_present) {
        node->source = calloc(1, sizeof *node->source);
        if (node->source == NULL)
            compose_oom();
        if (parse_p906_operand(cur, node->source, max_slot, 0) != 0)
            return -1;
    }
    if (read_u32(cur, &nkids) != 0)
        return -1;
    if (nkids > (uint32_t)(cur->end - cur->p))
        return -1;
    node->nkids = nkids;
    if (nkids > 0) {
        node->kids = calloc(nkids, sizeof *node->kids);
        if (node->kids == NULL)
            compose_oom();
        for (i = 0; i < nkids; i++) {
            uint8_t ktag;
            if (cur->p >= cur->end)
                return -1;
            ktag = *cur->p;
            if (ktag == 0x01) {
                if (parse_p906_step(cur, &node->kids[i], max_slot, depth + 1) != 0)
                    return -1;
            } else if (ktag == 0x02) {
                if (parse_p906_operand(cur, &node->kids[i], max_slot, op == 24) != 0)
                    return -1;
            } else if (ktag == 0x03) {
                uint8_t slabel;
                cur->p++;
                node->kids[i].kind = 2;
                if (read_u32(cur, &node->kids[i].line)
                    || read_u32(cur, &node->kids[i].col)
                    || read_u8(cur, &slabel))
                    return -1;
                if (node->kids[i].line < 1 || node->kids[i].col < 1 || slabel > 3)
                    return -1;
                node->kids[i].sep_label = slabel;
            } else {
                return -1;
            }
        }
    }
    /* §K2 asymmetric child role validation (1-based indices). */
    if (op == 5) {
        if (nkids != 3) return -1;
        if (node->kids[0].kind == 1 && p906_child_role(&node->kids[0]) != P906_ROLE_VALUE) return -1;
        if (node->kids[1].kind == 1 && p906_child_role(&node->kids[1]) != P906_ROLE_VALUE) return -1;
        if (node->kids[2].kind != 1 || node->kids[2].role != P906_ROLE_MARKER) return -1;
    } else if (op == 33) {
        if (nkids != (node->op_form >= 2 ? 4u : 3u)) return -1;
        if (node->kids[0].kind != 1 || node->kids[0].role != P906_ROLE_MARKER) return -1;
        if (node->op_form >= 2 && node->kids[3].role != P906_ROLE_MARKER) return -1;
        if (node->kids[1].kind == 1 && p906_child_role(&node->kids[1]) != P906_ROLE_PATTERN) return -1;
        if (node->kids[2].kind == 1 && p906_child_role(&node->kids[2]) != P906_ROLE_VALUE) return -1;
    } else if (op == 34 && node->op_form == 1) {
        if (nkids != 3) return -1;
        if (node->kids[0].kind != 1 || node->kids[0].role != P906_ROLE_MARKER) return -1;
        if (node->kids[1].kind == 1 && p906_child_role(&node->kids[1]) != P906_ROLE_KEY) return -1;
        if (node->kids[2].kind == 1 && p906_child_role(&node->kids[2]) != P906_ROLE_ROW) return -1;
    } else if (op == 47) {
        if (nkids != 3) return -1;
        if (node->kids[0].kind == 1 && p906_child_role(&node->kids[0]) != P906_ROLE_WHOLE) return -1;
        if (node->kids[1].kind == 1 && p906_child_role(&node->kids[1]) != P906_ROLE_WHOLE) return -1;
        if (node->kids[2].kind != 1 || node->kids[2].role != P906_ROLE_MARKER) return -1;
    }
    return 0;
}

void compose_program(
    const struct result_line *lines, size_t count, int argc, char **argv
) {
    struct cur cur;
    uint32_t nroots = 0;
    uint32_t index;
    struct cnode *roots;
    struct step_context root = { .report = 1 };
    composer_fail = composer_fail_hold;
    composer_fail_leave = composer_fail_unwind;
    composer_unwind = composer_unwind_jump;
    if (lines == NULL || count < 1 || lines[0].text == NULL || lines[0].length < 12)
        compose_bad_plan();
    if (memcmp(lines[0].text, "P906", 4) != 0)
        compose_bad_plan();
    (void)j1_get_umask();
    compose_argc = argc;
    compose_argv = argv;
    signal(SIGPIPE, SIG_IGN);
    flow.kind = FLOW_ABSENT;
    cap.kind = FLOW_ABSENT;
    member_val.kind = FLOW_ABSENT;
    cur.p = (const unsigned char *)lines[0].text + 4;
    cur.end = (const unsigned char *)lines[0].text + lines[0].length;
    if (read_u32(&cur, &slot_table_count) != 0)
        compose_bad_plan();
    if (slot_table_count > (uint32_t)(cur.end - cur.p))
        compose_bad_plan();
    name_count = (size_t)slot_table_count + 1;
    name_slots = calloc(name_count, sizeof *name_slots);
    if (name_slots == NULL)
        compose_oom();
    for (index = 1; index <= slot_table_count; index++) {
        uint32_t slen = 0;
        char *sp = NULL;
        if (read_blob(&cur, &sp, &slen) != 0 || !p906_is_ident(sp, slen)
            || p906_is_reserved_slot(sp, slen))
            compose_bad_plan();
        name_slots[index].name = sp;
        name_slots[index].name_len = slen;
        name_slots[index].present = 0;
        name_slots[index].val.kind = FLOW_ABSENT;
    }
    if (read_u32(&cur, &nroots) != 0 || nroots == 0)
        compose_bad_plan();
    if (nroots > (uint32_t)(cur.end - cur.p))
        compose_bad_plan();
    roots = calloc(nroots, sizeof *roots);
    if (roots == NULL)
        compose_oom();
    for (index = 0; index < nroots; index++) {
        if (parse_p906_step(&cur, &roots[index], slot_table_count, 0) != 0)
            compose_bad_plan();
    }
    /* §K2: Reject any trailing bytes before any effects. */
    if (cur.p != cur.end)
        compose_bad_plan();
    for (index = 0; index < nroots; index++) {
        if (validate_p906_tree(&roots[index], 0) != 0)
            compose_bad_plan();
    }
    {
        struct step_result prior;
        memset(&prior, 0, sizeof prior);
        for (index = 0; index < nroots; index++) {
        int last = index + 1 == nroots;
        prior.failed = 0;
        prior.order_failed = 0;
        /* Each root step prints what it would print alone. An earlier
           hand back must not hide the last step's bytes. */
        flow_self_printed = 0;
        flow_result_written = 0;
        prior.from_failed_command = 0;
        prior = run_step(&roots[index], last, &root, &prior);
        if (last && prior.command_failed)
            record_live_status();
        /* A caught failure still lets the next root step run. The last
           root step's failure is the process result. D332. A failed last
           command still writes its own output. It does not write the
           status line. A retry or a block is not that command, so an
           earlier step's lines stay put. */
        if (prior.failed) {
            if (last) {
                if (quiet_retry_reason != NULL && pending.live_status
                    && pending.status_gen == quiet_retry_status_gen)
                    write_all(2, quiet_retry_reason, quiet_retry_reason_len);
                if ((roots[index].token == 23 || prior.from_failed_command)
                    && !flow_named && !flow_result_written && flow_len > 0) {
                    if (write_all(1, flow_bytes, flow_len) != 0)
                        exit(1);
                }
                exit(1);
            }
            prior.failed = 0;
        }
        }
    }
    if (!flow_named && !flow_result_written && flow.kind != FLOW_ABSENT && flow_len > 0) {
        if (write_all(1, flow.display ? flow.display : flow_bytes,
                      flow.display ? flow.display_len : flow_len) != 0 && !flow.committed)
            exit(1);
    }
    /* D383. A last hand back still writes. An unhandled failure that
       a later success did not read still exits 1. */
    if (pending_unhandled()) {
        if (quiet_retry_reason != NULL && pending.live_status
            && pending.status_gen == quiet_retry_status_gen)
            write_all(2, quiet_retry_reason, quiet_retry_reason_len);
        exit(1);
    }
}
