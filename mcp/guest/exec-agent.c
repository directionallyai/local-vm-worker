/*
 * lvx-agent: runs one command per TCP connection inside the guest (DEV, UNATTESTED, no auth: the only way in is the
 * host's netmux pipe, which opens guest ports on behalf of the MCP server).
 *
 * Request (host -> guest), all integers u32 big-endian:
 *   "LVX1" timeout_ms argc { len bytes }*argc cwd_len cwd stdin_len stdin
 * Response (guest -> host), a sequence of frames: u8 type, u32 len, payload
 *   1 stdout bytes    2 stderr bytes
 *   3 exit: i32 code (exit status, or -signal), u8 timed_out      (last frame)
 *   4 error: message, the command never ran                       (last frame)
 *
 * Each connection is handled in a forked process; the command runs in its own session (process group) so a timeout
 * kills everything it started.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define PORT 7000
#define MAX_ARGS 4096
#define MAX_FIELD (16u << 20)

static int read_all(int fd, void *buf, size_t n) {
    char *p = buf;
    while (n) {
        ssize_t r = read(fd, p, n);
        if (r < 0 && errno == EINTR) continue;
        if (r <= 0) return -1;
        p += r; n -= (size_t)r;
    }
    return 0;
}

static int write_all(int fd, const void *buf, size_t n) {
    const char *p = buf;
    while (n) {
        ssize_t w = write(fd, p, n);
        if (w < 0 && errno == EINTR) continue;
        if (w <= 0) return -1;
        p += w; n -= (size_t)w;
    }
    return 0;
}

static int read_u32(int fd, uint32_t *v) {
    uint32_t be;
    if (read_all(fd, &be, 4)) return -1;
    *v = ntohl(be);
    return 0;
}

static char *read_field(int fd, uint32_t *len_out) {
    uint32_t len;
    if (read_u32(fd, &len) || len > MAX_FIELD) return NULL;
    char *buf = malloc(len + 1);
    if (!buf) return NULL;
    if (read_all(fd, buf, len)) { free(buf); return NULL; }
    buf[len] = 0;
    if (len_out) *len_out = len;
    return buf;
}

static int frame(int fd, uint8_t type, const void *data, uint32_t len) {
    unsigned char head[5];
    uint32_t be = htonl(len);
    head[0] = type;
    memcpy(head + 1, &be, 4);
    if (write_all(fd, head, 5)) return -1;
    return len ? write_all(fd, data, len) : 0;
}

static void fail(int fd, const char *msg) {
    frame(fd, 4, msg, (uint32_t)strlen(msg));
    _exit(0);
}

static long long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static void handle(int conn) {
    char magic[4];
    uint32_t timeout_ms, argc, cwd_len, in_len;
    if (read_all(conn, magic, 4) || memcmp(magic, "LVX1", 4)) fail(conn, "bad request magic");
    if (read_u32(conn, &timeout_ms) || read_u32(conn, &argc)) fail(conn, "truncated request");
    if (argc == 0 || argc > MAX_ARGS) fail(conn, "argv must have 1..4096 entries");
    char **argv = calloc(argc + 1, sizeof(char *));
    for (uint32_t i = 0; i < argc; i++)
        if (!(argv[i] = read_field(conn, NULL))) fail(conn, "truncated argv");
    char *cwd = read_field(conn, &cwd_len);
    char *in = read_field(conn, &in_len);
    if (!cwd || !in) fail(conn, "truncated request");

    int pin[2], pout[2], perr[2], pexec[2];
    if (pipe(pin) || pipe(pout) || pipe(perr) || pipe2(pexec, O_CLOEXEC)) fail(conn, "pipe failed");
    pid_t pid = fork();
    if (pid < 0) fail(conn, "fork failed");
    if (pid == 0) {
        setsid();
        dup2(pin[0], 0); dup2(pout[1], 1); dup2(perr[1], 2);
        for (int fd = 3; fd < 1024; fd++) if (fd != pexec[1]) close(fd);
        signal(SIGPIPE, SIG_DFL);
        if (cwd_len && chdir(cwd)) {
            dprintf(pexec[1], "chdir %s: %s", cwd, strerror(errno));
            _exit(127);
        }
        char *envp[] = {"PATH=/work/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", "HOME=/root",
                        "TERM=dumb", "LANG=C.UTF-8", NULL};
        execvpe(argv[0], argv, envp);
        dprintf(pexec[1], "exec %s: %s", argv[0], strerror(errno));
        _exit(127);
    }
    close(pin[0]); close(pout[1]); close(perr[1]); close(pexec[1]);

    char errbuf[512];
    ssize_t en = read(pexec[0], errbuf, sizeof errbuf - 1); /* EOF on success (CLOEXEC), message on failure */
    if (en > 0) {
        waitpid(pid, NULL, 0);
        errbuf[en] = 0;
        fail(conn, errbuf);
    }

    fcntl(pin[1], F_SETFL, O_NONBLOCK);
    uint32_t in_off = 0;
    if (in_len == 0) { close(pin[1]); pin[1] = -1; }
    int out = pout[0], err = perr[0], timed_out = 0;
    long long deadline = timeout_ms ? now_ms() + timeout_ms : 0;
    char buf[16384];
    while (out >= 0 || err >= 0) {
        struct pollfd p[3];
        int n = 0, iout = -1, ierr = -1, iin = -1;
        if (out >= 0) { iout = n; p[n].fd = out; p[n++].events = POLLIN; }
        if (err >= 0) { ierr = n; p[n].fd = err; p[n++].events = POLLIN; }
        if (pin[1] >= 0) { iin = n; p[n].fd = pin[1]; p[n++].events = POLLOUT; }
        int wait = -1;
        if (deadline) {
            long long left = deadline - now_ms();
            if (left <= 0) { timed_out = 1; kill(-pid, SIGKILL); deadline = 0; continue; }
            wait = left > 1000 ? 1000 : (int)left;
        }
        int r = poll(p, n, wait);
        if (r < 0 && errno == EINTR) continue;
        if (r < 0) break;
        if (iin >= 0 && p[iin].revents) {
            ssize_t w = write(pin[1], in + in_off, in_len - in_off);
            if (w > 0) in_off += (uint32_t)w;
            if (w < 0 && errno != EAGAIN && errno != EINTR) in_off = in_len;
            if (in_off >= in_len) { close(pin[1]); pin[1] = -1; }
        }
        int *fds[2] = {&out, &err};
        int idx[2] = {iout, ierr};
        for (int k = 0; k < 2; k++) {
            if (idx[k] < 0 || !p[idx[k]].revents) continue;
            ssize_t got = read(*fds[k], buf, sizeof buf);
            if (got > 0) {
                if (frame(conn, (uint8_t)(k + 1), buf, (uint32_t)got)) { kill(-pid, SIGKILL); _exit(0); }
            } else if (got == 0 || (errno != EINTR && errno != EAGAIN)) {
                close(*fds[k]); *fds[k] = -1;
            }
        }
    }
    if (pin[1] >= 0) close(pin[1]);
    int status = 0;
    while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    if (timed_out) kill(-pid, SIGKILL); /* leftovers of the group */
    int32_t code = WIFEXITED(status) ? WEXITSTATUS(status) : WIFSIGNALED(status) ? -WTERMSIG(status) : -1;
    unsigned char tail[5];
    uint32_t be = htonl((uint32_t)code);
    memcpy(tail, &be, 4);
    tail[4] = (unsigned char)timed_out;
    frame(conn, 3, tail, 5);
    shutdown(conn, SHUT_WR);
    _exit(0);
}

int main(void) {
    signal(SIGPIPE, SIG_IGN);
    struct sigaction sa = {0};
    sa.sa_handler = SIG_IGN;
    sa.sa_flags = SA_NOCLDWAIT; /* connection handlers and orphans (we may be pid 1) are reaped by the kernel */
    sigaction(SIGCHLD, &sa, NULL);

    int s = socket(AF_INET, SOCK_STREAM, 0), one = 1;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in addr = {.sin_family = AF_INET, .sin_port = htons(PORT), .sin_addr.s_addr = htonl(INADDR_ANY)};
    if (s < 0 || bind(s, (struct sockaddr *)&addr, sizeof addr) || listen(s, 64)) {
        perror("lvx-agent: listen");
        return 1;
    }
    printf("lvx-agent ready on %d\n", PORT);
    fflush(stdout);
    for (;;) {
        int c = accept(s, NULL, NULL);
        if (c < 0) continue;
        pid_t pid = fork();
        if (pid == 0) {
            close(s);
            signal(SIGCHLD, SIG_DFL); /* the handler waits for its own command */
            handle(c);
        }
        close(c);
    }
}
