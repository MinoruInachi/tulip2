/* calls.c -- every file and TULIP WORLD call once, for `make test-tx`,
 * which runs the calls.tx beside this. After changing it:
 *
 *     python3 tools/mktx.py tools/tx/calls.c -o tools/tx/calls.tx
 *
 * A line of log per check, "ok ..." or "FAIL ...". The file "mode" says
 * what to expect of TULIP WORLD: s signed in, o signed out, x offline. */
#include "tulip_bios.h"

static const tulip_bios_t *B;
static char buf[2048];
static uint8_t big[70000];
static char url[200];

static void say(int ok, const char *what)
{
    char m[120];
    int k = 0;
    for (const char *p = ok ? "ok " : "FAIL "; *p;) m[k++] = *p++;
    while (*what && k < 118) m[k++] = *what++;
    m[k] = 0;
    B->log(m);
}

static int same(const char *a, const char *b)
{
    while (*a && *a == *b) a++, b++;
    return *a == *b;
}

static int32_t wait(int32_t t)
{
    int32_t n = t;
    uint32_t t0 = B->millis();
    if (t > 0)
        while ((n = B->poll(t, buf, sizeof(buf))) == TULIP_PENDING
               && B->millis() - t0 < 9000)
            B->present();
    return n;
}

/* the file "url" is a server on this machine; what it serves is in
 * tools/test_tx.py */
static const char *at(const char *path)
{
    static char u[300];
    int k = 0;
    for (const char *p = url; *p;) u[k++] = *p++;
    while (*path) u[k++] = *path++;
    u[k] = 0;
    return u;
}

static void web(const tulip_bios_t *b)
{
    int32_t n = wait(b->http_get(at("/bytes")));
    say(n == 5 && buf[0] == 'a' && buf[1] == 0 && buf[2] == (char)0xff && buf[4] == 'z',
        "http_get brings back the bytes, whatever they are");
    n = wait(b->http_get(at("/moved")));
    say(n == 5 && buf[0] == 'a', "...from where it was sent on to");
    say(wait(b->http_get(at("/missing"))) == TULIP_HTTP(404), "a missing page says 404");
    say(wait(b->http_get(at("/round"))) == TULIP_HTTP(302), "going round in circles stops");
    n = wait(b->http_post(at("/echo"), "text/x-tulip", "one\0two", 7));
    say(n == 20 && same(buf, "text/x-tulip") && buf[13] == 'o' && buf[17] == 't',
        "http_post sends a body and its type");
    n = wait(b->http_post(at("/echo"), 0, 0, 0));
    say(n == 25 && same(buf, "application/octet-stream"), "...or neither");
    say(wait(b->http_get(at("/huge"))) == TULIP_REFUSED, "3 MB is too much");
    say(wait(b->http_get(at("/huge-unsaid"))) == TULIP_REFUSED, "...said or not");
    say(wait(b->http_get("http://127.0.0.1:1/")) == TULIP_OFFLINE, "nobody there");
    static const char *no[] = {"", "ftp://x/", "http://", "http:///x", "file:///etc/passwd",
                               "http://a b/", "http://a/\r\nX-World-Token: 1", 0};
    int bad = b->http_get(0) != TULIP_BAD_NAME;
    for (int i = 0; no[i]; i++) bad |= b->http_get(no[i]) != TULIP_BAD_NAME;
    bad |= b->http_post(at("/echo"), "a\r\nb: c", "x", 1) != TULIP_BAD_NAME;
    say(!bad, "what is not a web address is refused at once");
    int32_t t[7];
    for (int i = 0; i < 7; i++) t[i] = b->http_get(at("/slow"));
    bad = t[6] != TULIP_REFUSED;
    for (int i = 0; i < 6; i++) bad |= wait(t[i]) != 5;
    say(!bad, "six at once, and not seven");
}

int tx_main(const tulip_bios_t *b)
{
    B = b;
    char mode = 0;
    say(b->file_read("mode", &mode, 1, 0) == 1, "reads a file put in its folder");

    say(b->file_size("save.dat") == TULIP_NOT_FOUND, "a missing file has no size");
    say(b->file_read("save.dat", buf, 9, 0) == TULIP_NOT_FOUND, "...and cannot be read");
    say(b->file_write("save.dat", "hello", 5) == 5, "writes");
    say(b->file_append("save.dat", " there", 6) == 6, "appends");
    say(b->file_size("save.dat") == 11, "knows its size");
    say(b->file_read("save.dat", buf, 100, 6) == 5 && buf[0] == 't' && buf[4] == 'e',
        "reads from an offset, as far as the end");
    say(b->file_read("save.dat", buf, 100, 11) == 0, "reads nothing at the end");
    say(b->file_write("save.dat", "bye", 3) == 3 && b->file_size("save.dat") == 3,
        "a write replaces the file");
    say(b->file_write("deep/er/x", "1", 1) == 1 && b->file_size("deep/er/x") == 1,
        "makes the folders a name needs");
    for (int i = 0; i < 70000; i++) big[i] = (uint8_t)(i * 7 + (i >> 8));
    say(b->file_write("big.bin", big, 70000) == 70000, "writes 70000 bytes");
    for (int i = 0; i < 70000; i++) big[i] = 0;
    int bad = b->file_read("big.bin", big, 70000, 0) != 70000;
    for (int i = 0; i < 70000; i++) bad |= big[i] != (uint8_t)(i * 7 + (i >> 8));
    say(!bad, "...and reads the same ones back");
    say(b->file_delete("big.bin") == 0 && b->file_size("big.bin") == TULIP_NOT_FOUND
        && b->file_delete("big.bin") == TULIP_NOT_FOUND, "deletes, once");
    say(b->file_list(buf, sizeof(buf)) == 23 && same(buf, "deep\nmode\nsave.dat\nurl\n"),
        "lists its folder");
    say(b->file_list(buf, 6) == 23 && same(buf, "deep\n"), "...or what of it fits");
    static const char *no[] = {"../secret", "/etc/passwd", "a/../../secret", "", ".",
                               "a//b", "C:\\x", "deep/..", 0};
    bad = 0;
    for (int i = 0; no[i]; i++)
        bad |= b->file_size(no[i]) != TULIP_BAD_NAME
               || b->file_read(no[i], buf, 9, 0) != TULIP_BAD_NAME
               || b->file_write(no[i], "x", 1) != TULIP_BAD_NAME
               || b->file_append(no[i], "x", 1) != TULIP_BAD_NAME
               || b->file_delete(no[i]) != TULIP_BAD_NAME;
    say(!bad && b->file_size(0) == TULIP_BAD_NAME, "no name leaves the folder");

    int32_t n = b->user(buf, sizeof(buf));
    say(mode == 'o' ? n == 0 : n > 0, "user() is who is signed in");
    say(b->kv_get("no spaces") == TULIP_BAD_NAME, "a bad key is refused at once");
    say(b->kv_set("k", "{nope") == TULIP_REFUSED, "...and so is bad JSON");
    say(b->poll(999, buf, 9) == TULIP_NOT_FOUND, "a ticket nobody gave is no answer");
    if (mode == 'x') {
        say(wait(b->high_scores(5)) == TULIP_OFFLINE, "offline: scores say so");
        say(wait(b->kv_get("k")) == TULIP_OFFLINE, "offline: a read says so");
        say(wait(b->http_get("http://example.com/")) == TULIP_OFFLINE, "offline: so does the web");
        return 7;
    }
    if (mode == 'o') {
        n = wait(b->high_scores(9999));
        say(n > 0 && same(buf, "120 callsdriver\n"), "signed out: the table still comes");
        say(wait(b->kv_set("k", "1")) == TULIP_SIGNED_OUT, "signed out: a write says so");
        return 7;
    }
    n = b->file_read("url", url, sizeof(url) - 1, 0);
    if (n > 0) web(b);
    say(wait(b->kv_get("nothing")) == 0 && buf[0] == 0, "a key nobody wrote is empty");
    uint32_t t0 = b->millis();
    int32_t t = b->kv_set("k", "[1, \"two\"]");
    say(t > 0 && b->millis() - t0 < 50, "a write does not wait");
    say(wait(t) == 0, "...and lands");
    say(b->poll(t, buf, 9) == TULIP_NOT_FOUND, "an answer is given once");
    n = wait(b->kv_get("k"));
    say(n == 10 && same(buf, "[1, \"two\"]"), "reads it back");
    t = b->kv_get("k");
    while ((n = b->poll(t, buf, 4)) == TULIP_PENDING) b->present();
    say(n == 10 && same(buf, "[1,") && b->poll(t, buf, 64) == 10,
        "too small a buffer can ask again");
    n = wait(b->high_scores(0));
    say(n >= 0, "looks at the scores");
    n = wait(b->high_scores(120));
    say(n > 0 && same(buf, "120 callsdriver\n"), "posts one");
    n = wait(b->high_scores(80));
    say(n > 0 && same(buf, "120 callsdriver\n"), "a worse one changes nothing");
    b->kv_set("parting", "true");           /* and leaves without asking */
    return 7;
}
