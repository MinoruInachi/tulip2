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

static int same_n(const uint8_t *a, const char *w, int n)
{
    for (int i = 0; i < n; i++)
        if (a[i] != (uint8_t)w[i]) return 0;
    return 1;
}

/* the file "jacks" is 1 when the driver has patched every output into its
 * input (c_exec.jacks_loop), 0 for a computer as it is */
static void jacks(const tulip_bios_t *b, int loop)
{
    tulip_midi_t m;
    tulip_gate_t g;
    if (!loop) {
        say((b->jacks() & ~TULIP_HAS_MIDI(0)) == 0, "a computer has MIDI at most");
        say(b->cv_out(0, 1000, 0) == TULIP_NO_JACK && b->cv_in(0) == TULIP_NO_JACK_CV
            && b->gate_out(1, 0) == TULIP_NO_JACK && b->gate_in(&g) == TULIP_NO_JACK
            && g.rises == 0, "...and says so for the rest");
        return;
    }
    say(b->jacks() == (TULIP_HAS_MIDI(0) | TULIP_HAS_CV_OUT | TULIP_HAS_CV_IN
                       | TULIP_HAS_GATE), "jacks() says what is there");
    say(b->midi_read(&m) == 0 && b->midi_read(&m) == 0, "MIDI from before it began is gone");
    uint32_t t0 = b->micros();
    b->file_write("ready", "1", 1);         /* the driver sends a note */
    while (!b->midi_read(&m) && b->micros() - t0 < 3000000) b->present();
    say(m.n == 3 && same_n(m.bytes, "\x92\x40\x50", 3) && m.port == 2, "MIDI comes in");
    say(m.us - t0 < 3000000, "...with when it did");
    static const uint8_t four[] = {0x90, 60, 100, 0x80, 60, 0, 0xf8, 0xc0, 5};
    int32_t n = b->midi_write(four, 9, TULIP_MIDI_ALL);
    int ok = n == 9;
    static const uint8_t len[] = {3, 3, 1, 2};
    for (int i = 0, k = 0; i < 4; k += len[i++])
        ok &= b->midi_read(&m) == 1 && m.n == len[i] && same_n(m.bytes, (const char *)four + k, m.n);
    say(ok && b->midi_read(&m) == 0, "several messages go out as themselves");
    static const uint8_t junk[] = {60, 0x90, 60, 100, 62, 100};
    say(b->midi_write(junk, 6, -1) == 0 && b->midi_write(junk + 1, 5, -1) == 3
        && b->midi_write(junk + 1, 2, -1) == 0 && b->midi_write(0, 3, -1) == 0
        && b->midi_write(four, -1, -1) == 0, "what is not a message does not go");
    static const uint8_t sx[] = {0xf0, 0x7d, 1, 0xf7};
    say(b->midi_write(sx, 4, 0) == 4 && b->midi_write(sx, 3, 0) == 0, "a whole sysex does");
    say(b->midi_write(four, 3, TULIP_MIDI_USB) == TULIP_NO_JACK
        && b->midi_write(four, 3, 9) == TULIP_NO_JACK, "no port, no jack");
    static const uint8_t off[] = {0x80, 60, 0};
    b->midi_write(off, 3, -1);
    say(b->cv_out(0, 1250, 0) == 0 && b->cv_in(0) == 1250, "CV 1");
    say(b->cv_out(1, -2500, 0) == 0 && b->cv_in(1) == -2500 && b->cv_in(0) == 1250, "CV 2");
    say(b->cv_out(0, 99999, 0) == 0 && b->cv_in(0) == 10000, "no more than 10 V");
    say(b->cv_out(2, 0, 0) == TULIP_NO_JACK && b->cv_in(-1) == TULIP_NO_JACK_CV, "no CV 3");
    say(b->gate_in(0) == 0 && b->gate_out(1, 0) == 0 && b->gate_out(1, 0) == 0
        && b->gate_in(&g) == 1 && g.on == 1 && g.rises == 1, "the gate, up once");
    b->gate_out(0, 0);
    b->gate_out(1, 0);
    say(b->gate_in(&g) == 1 && g.rises == 2 && g.rise_us == g.edge_us, "...and again");
    b->cv_out(1, 500, 123456);
    b->gate_out(0, 123476);
    static const uint8_t left[] = {0x93, 77, 90};
    b->midi_write(left, 3, -1);             /* on, and never off */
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
    say(b->file_list(buf, sizeof(buf)) == 29 && same(buf, "deep\njacks\nmode\nsave.dat\nurl\n"),
        "lists its folder");
    say(b->file_list(buf, 6) == 29 && same(buf, "deep\n"), "...or what of it fits");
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

    char loop = 0;
    b->file_read("jacks", &loop, 1, 0);
    jacks(b, loop == '1');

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
