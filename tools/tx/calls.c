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
    say(b->file_list(buf, sizeof(buf)) == 19 && same(buf, "deep\nmode\nsave.dat\n"),
        "lists its folder");
    say(b->file_list(buf, 6) == 19 && same(buf, "deep\n"), "...or what of it fits");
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
        return 7;
    }
    if (mode == 'o') {
        n = wait(b->high_scores(9999));
        say(n > 0 && same(buf, "120 callsdriver\n"), "signed out: the table still comes");
        say(wait(b->kv_set("k", "1")) == TULIP_SIGNED_OUT, "signed out: a write says so");
        return 7;
    }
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
