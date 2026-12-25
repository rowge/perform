#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/fs.h>
#include <sys/file.h>
#include <limits.h>
#include <locale.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <regex.h>
#include <string.h>
#include <sys/prctl.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/select.h>
#include <sys/wait.h>
#include <time.h>
#include <sys/time.h>
#include <setjmp.h>
#include <unistd.h>
#include <wctype.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>

extern char **environ;

static volatile sig_atomic_t member_committed;
static void perform_fatal_oom_exit(const char *msg, size_t len);
#include "runtime/commands.inc"
#include "runtime/text_files.inc"
#include "runtime/find_values.inc"
#include "runtime/paths.inc"
#include "runtime/table_json.inc"
#include "runtime/processes.inc"
#include "runtime/services.inc"
#include "runtime/lines_clock_listen.inc"
#include "compose_runtime.c"
