/* icshim.c - LD_PRELOAD shim for Stern's conagent binary.
 *
 * Loaded ONLY into /games/conagent (never into ./game) when the local private
 * Insider Connected server is active (PAD_INSIDER=1):
 *   1. Redirects Stern backend URLs (api.sternpinball.io, :8345 time sync,
 *      and AWS CloudWatch logs) to PAD_IC_URL (default http://127.0.0.1:18443)
 *      inside curl_easy_setopt(CURLOPT_URL).
 *   2. Drops CURLOPT_INTERFACE when talking to loopback (127.0.0.1/localhost),
 *      since pinning eth0 on Linux breaks loopback connects.
 *   3. No-ops ifup/ifdown in system() so conagent never tears down WSL's eth0.
 */
#define _GNU_SOURCE
#include <stdarg.h>
#include <stddef.h>

extern void *dlsym(void *, const char *);
#define RTLD_NEXT ((void *)-1L)
extern long write(int, const void *, unsigned long);
extern char *getenv(const char *);
extern int snprintf(char *, unsigned long, const char *, ...);
extern int strncmp(const char *, const char *, unsigned long);
extern char *strstr(const char *, const char *);
extern size_t strlen(const char *);

#define CURLOPT_SSL_VERIFYPEER 64
#define CURLOPT_SSL_VERIFYHOST 81
#define CURLOPT_URL            10002
#define CURLOPT_INTERFACE      10062
#define CURLOPTTYPE_OFF_T_LO   30000
#define CURLOPTTYPE_OFF_T_HI   40000

static void ic_log(const char *s)
{
    unsigned long n = 0;
    while (s[n]) n++;
    write(2, s, n);
}

static const char *ic_base_url(void)
{
    static const char *base = (const char *)-1;
    if (base == (const char *)-1) {
        const char *e = getenv("PAD_IC_URL");
        base = (e && e[0]) ? e : "http://127.0.0.1:18443";
    }
    return base;
}

static int ic_is_loopback_base(void)
{
    const char *b = ic_base_url();
    return (!strncmp(b, "http://127.", 11) ||
            !strncmp(b, "https://127.", 12) ||
            !strncmp(b, "http://localhost", 16) ||
            !strncmp(b, "https://localhost", 17));
}

static int host_ends_with(const char *host, unsigned long hlen, const char *suf)
{
    unsigned long slen = (unsigned long)strlen(suf);
    if (hlen < slen) return 0;
    return strncmp(host + (hlen - slen), suf, slen) == 0;
}

/* Match scheme://host[:port]<rest> for Stern/AWS hosts and rewrite to base<rest>. */
static const char *ic_rewrite_url(const char *url, char *buf, unsigned long bufsz)
{
    const char *p, *host, *rest, *colon;
    const char *base;
    unsigned long host_len, name_len, base_len;
    int match = 0;

    if (!url) return url;
    if (!strncmp(url, "https://", 8)) p = url + 8;
    else if (!strncmp(url, "http://", 7)) p = url + 7;
    else return url;

    host = p;
    colon = 0;
    while (*p && *p != '/' && *p != '?') {
        if (*p == ':' && !colon) colon = p;
        p++;
    }
    rest = p;
    host_len = (unsigned long)(rest - host);
    name_len = colon ? (unsigned long)(colon - host) : host_len;

    if ((name_len == 19 && !strncmp(host, "api.sternpinball.io", 19)) ||
        (name_len == 15 && !strncmp(host, "sternpinball.io", 15)) ||
        host_ends_with(host, name_len, ".sternpinball.io")) {
        match = 1;
    } else if (name_len == 28 && !strncmp(host, "logs.us-west-1.amazonaws.com", 28)) {
        base = ic_base_url();
        base_len = (unsigned long)strlen(base);
        while (base_len > 0 && base[base_len - 1] == '/') base_len--;
        snprintf(buf, bufsz, "%.*s/__cloudwatch", (int)base_len, base);
        return buf;
    }

    if (!match) return url;

    base = ic_base_url();
    base_len = (unsigned long)strlen(base);
    while (base_len > 0 && base[base_len - 1] == '/') base_len--;

    if (*rest == '/' || *rest == '?')
        snprintf(buf, bufsz, "%.*s%s", (int)base_len, base, rest);
    else
        snprintf(buf, bufsz, "%.*s/", (int)base_len, base);
    return buf;
}

typedef int (*setopt_ptr_fn)(void *, int, void *);
typedef int (*setopt_off_fn)(void *, int, long long);

int ic_curl_easy_setopt(void *handle, int option, ...) __asm__("curl_easy_setopt");
int ic_curl_easy_setopt(void *handle, int option, ...)
{
    static void *real_fn;
    va_list ap;
    int rc;

    if (!real_fn) real_fn = dlsym(RTLD_NEXT, "curl_easy_setopt");
    if (!real_fn) return 43; /* CURLE_BAD_FUNCTION_ARGUMENT */

    va_start(ap, option);
    if (option >= CURLOPTTYPE_OFF_T_LO && option < CURLOPTTYPE_OFF_T_HI) {
        long long v = va_arg(ap, long long);
        va_end(ap);
        return ((setopt_off_fn)real_fn)(handle, option, v);
    }

    {
        void *arg = va_arg(ap, void *);
        va_end(ap);

        if (option == CURLOPT_INTERFACE && ic_is_loopback_base()) {
            return 0; /* CURLE_OK: do not bind eth0 for 127.0.0.1 */
        }
        if (option == CURLOPT_URL && arg) {
            char rewritten[1024];
            const char *orig = (const char *)arg;
            const char *out = ic_rewrite_url(orig, rewritten, sizeof rewritten);
            if (out != orig) {
                char logb[1152];
                snprintf(logb, sizeof logb, "[icshim] URL %s -> %s\n", orig, out);
                ic_log(logb);
                return ((setopt_ptr_fn)real_fn)(handle, option, (void *)out);
            }
        }
        rc = ((setopt_ptr_fn)real_fn)(handle, option, arg);
    }
    return rc;
}

static int is_net_cmd(const char *cmd)
{
    const char *p = cmd;
    while (*p == ' ' || *p == '\t') p++;
    if ((!strncmp(p, "ifup", 4) && (p[4] == ' ' || p[4] == '\t' || p[4] == '\0')) ||
        (!strncmp(p, "/sbin/ifup", 10) && (p[10] == ' ' || p[10] == '\t' || p[10] == '\0')) ||
        (!strncmp(p, "ifdown", 6) && (p[6] == ' ' || p[6] == '\t' || p[6] == '\0')) ||
        (!strncmp(p, "/sbin/ifdown", 12) && (p[12] == ' ' || p[12] == '\t' || p[12] == '\0'))) {
        return 1;
    }
    return 0;
}

int ic_system(const char *cmd) __asm__("system");
int ic_system(const char *cmd)
{
    static int (*real_system)(const char *);
    char b[320];
    if (!real_system) real_system = dlsym(RTLD_NEXT, "system");
    if (cmd && is_net_cmd(cmd)) {
        snprintf(b, sizeof b, "[icshim] system(\"%.240s\") -> 0 (guarded)\n", cmd);
        ic_log(b);
        return 0;
    }
    return real_system ? real_system(cmd) : -1;
}
