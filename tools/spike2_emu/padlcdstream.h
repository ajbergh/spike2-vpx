#ifndef PADLCDSTREAM_H
#define PADLCDSTREAM_H

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <netinet/tcp.h>
#include <poll.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>

#include "padlcdframe.h"

/* Latest-frame Native LCD publisher: streams over loopback TCP when a Windows
 * plugin connects, and falls back to atomic /dev/shm file replacement when no
 * TCP client is attached or when PAD_NATIVE_LCD_TRANSPORT=file. */
struct padlcd_stream {
    pthread_mutex_t lock;
    struct padlcd_frame pending_frame;
    struct padlcd_frame *latest_frame;
    int pending;
    int stop;
    int started;
    int wake_pipe[2];
    int listen_fd;
    int client_fd;
    uint16_t port;
    char *path;
    char *staging_path;
    char *port_path;
    char *port_staging_path;
    pthread_t thread;
};

static int padlcd_set_nonblock_cloexec(int fd)
{
    int flags = fcntl(fd, F_GETFL, 0);
    if (flags < 0 || fcntl(fd, F_SETFL, flags | O_NONBLOCK) < 0)
        return -1;
    int fdflags = fcntl(fd, F_GETFD, 0);
    if (fdflags >= 0)
        (void)fcntl(fd, F_SETFD, fdflags | FD_CLOEXEC);
    return 0;
}

static long long padlcd_mono_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000LL + ts.tv_nsec / 1000000LL;
}

static void padlcd_stream_wake(const struct padlcd_stream *s)
{
    const unsigned char wake = 1;
    while (write(s->wake_pipe[1], &wake, 1) < 0 && errno == EINTR) {
    }
    /* A full pipe already has a wakeup queued. */
}

static void padlcd_stream_write_file(const struct padlcd_stream *s, const struct padlcd_frame *frame)
{
    FILE *file = fopen(s->staging_path, "wb");
    if (!file)
        return;
    const size_t bytes = PADLCD_FRAME_PACKET_BYTES;
    int complete = fwrite(frame, 1, bytes, file) == bytes;
    if (fclose(file) == 0 && complete)
        (void)rename(s->staging_path, s->path);
}

static int padlcd_stream_write_port(const struct padlcd_stream *s, uint16_t port)
{
    FILE *file = fopen(s->port_staging_path, "wb");
    if (!file)
        return -1;
    int wrote = fprintf(file, "%u\n", (unsigned)port);
    if (fclose(file) != 0 || wrote <= 0) {
        (void)unlink(s->port_staging_path);
        return -1;
    }
    if (rename(s->port_staging_path, s->port_path) != 0) {
        (void)unlink(s->port_staging_path);
        return -1;
    }
    return 0;
}

static int padlcd_stream_send_all(int fd, const void *buf, size_t len, int timeout_ms)
{
    const unsigned char *ptr = buf;
    size_t sent = 0;
    const long long deadline = padlcd_mono_ms() + timeout_ms;
    while (sent < len && padlcd_mono_ms() < deadline) {
        ssize_t n = send(fd, ptr + sent, len - sent, MSG_NOSIGNAL);
        if (n > 0) {
            sent += (size_t)n;
            continue;
        }
        if (n < 0 && errno == EINTR)
            continue;
        if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) {
            long long remain = deadline - padlcd_mono_ms();
            if (remain <= 0)
                return -1;
            struct pollfd pfd;
            pfd.fd = fd;
            pfd.events = POLLOUT;
            pfd.revents = 0;
            int rc = poll(&pfd, 1, (int)remain);
            if (rc < 0 && errno == EINTR)
                continue;
            if (rc > 0 && (pfd.revents & POLLOUT)
                && !(pfd.revents & (POLLERR | POLLHUP | POLLNVAL)))
                continue;
            return -1;
        }
        return -1;
    }
    return sent == len ? 0 : -1;
}

static int padlcd_stream_accept_latest(struct padlcd_stream *s)
{
    int accepted = 0;
    for (;;) {
        int fd = accept(s->listen_fd, NULL, NULL);
        if (fd < 0) {
            if (errno == EINTR)
                continue;
            break;
        }
        if (padlcd_set_nonblock_cloexec(fd) != 0) {
            close(fd);
            continue;
        }
        int one = 1;
        (void)setsockopt(fd, IPPROTO_TCP, TCP_NODELAY, &one, sizeof one);
        if (s->client_fd >= 0)
            close(s->client_fd);
        s->client_fd = fd;
        accepted = 1;
    }
    return accepted;
}

static void *padlcd_stream_worker(void *argument)
{
    struct padlcd_stream *s = argument;
    struct padlcd_frame *frame = s->latest_frame;
    int has_frame = 0;

    for (;;) {
        struct pollfd pfds[3];
        int nfds = 0;
        int wake_idx = nfds;
        int listen_idx = -1;
        int client_idx = -1;

        pfds[nfds].fd = s->wake_pipe[0];
        pfds[nfds].events = POLLIN;
        pfds[nfds].revents = 0;
        nfds++;

        if (s->listen_fd >= 0) {
            listen_idx = nfds;
            pfds[nfds].fd = s->listen_fd;
            pfds[nfds].events = POLLIN;
            pfds[nfds].revents = 0;
            nfds++;
        }
        if (s->client_fd >= 0) {
            client_idx = nfds;
            pfds[nfds].fd = s->client_fd;
            pfds[nfds].events = POLLIN;
            pfds[nfds].revents = 0;
            nfds++;
        }

        int rc = poll(pfds, (nfds_t)nfds, -1);
        if (rc < 0) {
            if (errno == EINTR)
                continue;
            break;
        }

        if (pfds[wake_idx].revents & POLLIN) {
            char drain[64];
            while (read(s->wake_pipe[0], drain, sizeof drain) > 0) {
            }
        }

        int stopping = 0;
        int got_new_frame = 0;
        pthread_mutex_lock(&s->lock);
        stopping = s->stop;
        if (s->pending) {
            memcpy(frame, &s->pending_frame, sizeof *frame);
            s->pending = 0;
            got_new_frame = 1;
            has_frame = 1;
        }
        pthread_mutex_unlock(&s->lock);
        if (stopping)
            break;

        int disconnected = 0;
        if (client_idx >= 0 && pfds[client_idx].revents) {
            char probe;
            ssize_t pr = recv(s->client_fd, &probe, 1, MSG_DONTWAIT);
            if (pr == 0 || (pr < 0 && errno != EAGAIN && errno != EWOULDBLOCK)
                || (pfds[client_idx].revents & (POLLHUP | POLLERR | POLLNVAL))) {
                close(s->client_fd);
                s->client_fd = -1;
                disconnected = 1;
            }
        }

        int new_client = 0;
        if (listen_idx >= 0 && (pfds[listen_idx].revents & POLLIN))
            new_client = padlcd_stream_accept_latest(s);

        if (s->client_fd >= 0 && (got_new_frame || (new_client && has_frame))) {
            if (padlcd_stream_send_all(s->client_fd, frame, PADLCD_FRAME_PACKET_BYTES, 250) == 0)
                continue;
            close(s->client_fd);
            s->client_fd = -1;
            disconnected = 1;
        }
        if (s->client_fd < 0 && has_frame && (got_new_frame || disconnected))
            padlcd_stream_write_file(s, frame);
    }

    return NULL;
}

static int padlcd_stream_open_listener(struct padlcd_stream *s)
{
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return -1;
    if (padlcd_set_nonblock_cloexec(fd) != 0) {
        close(fd);
        return -1;
    }
    int one = 1;
    (void)setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);

    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    addr.sin_port = 0;
    if (bind(fd, (struct sockaddr *)&addr, sizeof addr) != 0 || listen(fd, 2) != 0) {
        close(fd);
        return -1;
    }
    socklen_t addrlen = sizeof addr;
    if (getsockname(fd, (struct sockaddr *)&addr, &addrlen) != 0) {
        close(fd);
        return -1;
    }
    uint16_t port = ntohs(addr.sin_port);
    if (!port || padlcd_stream_write_port(s, port) != 0) {
        close(fd);
        return -1;
    }
    s->listen_fd = fd;
    s->port = port;
    return 0;
}

static void padlcd_stream_cleanup_resources(struct padlcd_stream *s)
{
    if (s->client_fd >= 0) {
        close(s->client_fd);
        s->client_fd = -1;
    }
    if (s->listen_fd >= 0) {
        close(s->listen_fd);
        s->listen_fd = -1;
    }
    if (s->wake_pipe[0] >= 0) {
        close(s->wake_pipe[0]);
        s->wake_pipe[0] = -1;
    }
    if (s->wake_pipe[1] >= 0) {
        close(s->wake_pipe[1]);
        s->wake_pipe[1] = -1;
    }
    if (s->port_path)
        (void)unlink(s->port_path);
    if (s->port_staging_path)
        (void)unlink(s->port_staging_path);
    free(s->path);
    free(s->staging_path);
    free(s->port_path);
    free(s->port_staging_path);
    free(s->latest_frame);
    s->path = s->staging_path = s->port_path = s->port_staging_path = NULL;
    s->port = 0;
}

static int padlcd_stream_start(struct padlcd_stream *s, const char *path, const char *transport)
{
    memset(s, 0, sizeof *s);
    s->wake_pipe[0] = s->wake_pipe[1] = s->listen_fd = s->client_fd = -1;
    if (!path || !*path)
        return 0;
    if (pthread_mutex_init(&s->lock, NULL) != 0)
        return 0;
    if (pipe(s->wake_pipe) != 0
        || padlcd_set_nonblock_cloexec(s->wake_pipe[0]) != 0
        || padlcd_set_nonblock_cloexec(s->wake_pipe[1]) != 0) {
        padlcd_stream_cleanup_resources(s);
        pthread_mutex_destroy(&s->lock);
        return 0;
    }
    s->path = strdup(path);
    if (!s->path) {
        padlcd_stream_cleanup_resources(s);
        pthread_mutex_destroy(&s->lock);
        return 0;
    }
    if (asprintf(&s->staging_path, "%s.tmp", path) < 0)
        s->staging_path = NULL;
    if (asprintf(&s->port_path, "%s.port", path) < 0)
        s->port_path = NULL;
    if (asprintf(&s->port_staging_path, "%s.port.tmp", path) < 0)
        s->port_staging_path = NULL;
    s->latest_frame = malloc(sizeof *s->latest_frame);
    if (!s->staging_path || !s->port_path || !s->port_staging_path || !s->latest_frame) {
        padlcd_stream_cleanup_resources(s);
        pthread_mutex_destroy(&s->lock);
        return 0;
    }

    (void)unlink(s->port_path);
    int use_tcp = !transport || !*transport || strcasecmp(transport, "file") != 0;
    if (use_tcp)
        (void)padlcd_stream_open_listener(s);

    if (pthread_create(&s->thread, NULL, padlcd_stream_worker, s) != 0) {
        padlcd_stream_cleanup_resources(s);
        pthread_mutex_destroy(&s->lock);
        return 0;
    }
    s->started = 1;
    return 1;
}

static void padlcd_stream_publish_rgba(struct padlcd_stream *s, const unsigned char *rgba,
                                       int width, int height, uint64_t sequence)
{
    if (!s->started || pthread_mutex_trylock(&s->lock) != 0)
        return;
    s->pending_frame.magic = PADLCD_FRAME_MAGIC;
    s->pending_frame.sequence = sequence;
    unsigned char *out = s->pending_frame.rgb;
    for (int y = 0; y < PADLCD_FRAME_HEIGHT; ++y) {
        const int sy = height - 1 - (y * height / PADLCD_FRAME_HEIGHT);
        const unsigned char *row = rgba + (size_t)sy * width * 4;
        for (int x = 0; x < PADLCD_FRAME_WIDTH; ++x) {
            const unsigned char *pixel = row + (x * width / PADLCD_FRAME_WIDTH) * 4;
            *out++ = pixel[0];
            *out++ = pixel[1];
            *out++ = pixel[2];
        }
    }
    s->pending = 1;
    pthread_mutex_unlock(&s->lock);

    padlcd_stream_wake(s);
}

static void padlcd_stream_stop(struct padlcd_stream *s)
{
    if (!s->started)
        return;
    pthread_mutex_lock(&s->lock);
    s->stop = 1;
    pthread_mutex_unlock(&s->lock);
    padlcd_stream_wake(s);
    pthread_join(s->thread, NULL);
    s->started = 0;
    padlcd_stream_cleanup_resources(s);
    pthread_mutex_destroy(&s->lock);
}

#endif
