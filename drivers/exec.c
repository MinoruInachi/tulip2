/* exec.c -- `c_exec`: running an EXCLUSIVE APP (docs/exec_design.md).
 *
 * An exclusive app is a C program that owns the machine until it exits.
 * This file is the half of that which has to be C: the program's own
 * thread, the BIOS table it is handed (drivers/tulip_bios.h), and the
 * handshake with the MicroPython task that is waiting on it.
 * python/exclusive.py is the other half -- the takeover, the frame it
 * presents, the input it brings in, and putting the machine back.
 *
 * THE PROGRAM RUNS ON A THREAD OF ITS OWN and the MicroPython task
 * SERVES it. That is the DOS arrangement: the program loops, and when
 * it wants something only the system can do it asks and waits. Three
 * things follow from the split:
 *
 *   - present() can be Python. Showing a frame is `img.flush()`,
 *     `sprite.damage()` and `surfer.tick()`, which already exist, pump
 *     the window on a desktop and read the keyboard everywhere. The
 *     program blocks in present() while the MicroPython task does it.
 *   - the input the program reads is a SNAPSHOT taken during that
 *     service, written while the program is blocked. Nothing here is
 *     shared between two running threads, so nothing here is locked.
 *   - a program that hangs is one that stopped asking, which the
 *     waiting side can see (wait() times out) and act on.
 *
 * WHAT A PROGRAM IS: a function compiled into the firmware and named
 * in `builtins[]` below, or a .tx FILE built on a computer by
 * tools/mktx.py and loaded here (device only; see tx_load). Both are
 * handed the same table and neither can tell which it is.
 *
 * THREADS: FreeRTOS on the device, pthreads on macOS and Linux. Web has
 * no threads and Windows is not wired yet; there supported() is False
 * and start() says so. (The design's answer for those is the
 * interpreter, which needs no thread at all.)
 */
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <stdio.h>

#include "py/runtime.h"
#include "py/objarray.h"
#include "py/mphal.h"
#include "py/mpthread.h"

#include "tulip_bios.h"
#include "amy.h"
#include "surfer.h"

#if defined(ESP_PLATFORM)
#define EXEC_RTOS 1
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "esp_timer.h"
#include "esp_heap_caps.h"
#include "esp_cache.h"
#include "exec_mem.h"
#elif !defined(__EMSCRIPTEN__) && !defined(_WIN32)
#define EXEC_PTHREAD 1
#include <pthread.h>
#include <time.h>
#include <errno.h>
#endif

#ifndef EXEC_RTOS
#define EXEC_RTOS 0
#endif
#ifndef EXEC_PTHREAD
#define EXEC_PTHREAD 0
#endif
#define EXEC_HAVE (EXEC_RTOS || EXEC_PTHREAD)

#include "exec_audio.h"
#include "exec_jacks.h"

/* what the program is asking for; wait() hands these to Python */
enum { REQ_NONE = 0, REQ_PRESENT = 1, REQ_EXIT = 2, REQ_LOG = 3,
       REQ_CALL = 4 };

/* the calls Python answers (files and TULIP WORLD), numbered as they
 * come in the table: c_exec.call() hands one over, reply() answers it.
 * python/txcalls.py has the same list. */
enum { OP_FILE_SIZE = 17, OP_FILE_READ, OP_FILE_WRITE, OP_FILE_APPEND,
       OP_FILE_DELETE, OP_FILE_LIST, OP_HIGH_SCORES, OP_KV_GET, OP_KV_SET,
       OP_POLL, OP_USER, OP_HTTP_GET, OP_HTTP_POST, OP_END };
/* answered here (exec_jacks.h), and two things Python does for them */
enum { BIOS_JACKS = OP_END, BIOS_MIDI_READ, BIOS_MIDI_WRITE, BIOS_CV_OUT,
       BIOS_CV_IN, BIOS_GATE_OUT, BIOS_GATE_IN, BIOS_END };
enum { OP_BLE_SEND = 100, OP_GATE_SETUP = 101 };
enum { ST_IDLE = 0, ST_RUNNING = 1, ST_DONE = 2 };

#define KEYS_N    64
#define TOUCH_N   10
#define ALLOCS_N  64

/* ---- the programs compiled in ------------------------------------- */
extern int tx_demo_main(const tulip_bios_t *b);

static const struct { const char *name; tulip_main_t entry; } builtins[] = {
    { "demo", tx_demo_main },
};
#define BUILTINS_N ((int)(sizeof(builtins) / sizeof(builtins[0])))

static struct {
    volatile int state;
    volatile int req;
    volatile int kill;          /* the program is to stop at its next call */
    volatile int want_exit;     /* the person asked; should_exit() says so */
    volatile int in_bios;       /* inside a call that may hold a lock */
    int exit_code;
    tulip_main_t entry;
    tulip_bios_t bios;

    tulip_key_t keys[KEYS_N];
    int key_r, key_w;
    tulip_pad_t pads[4];
    tulip_touch_t touch[TOUCH_N];
    int ntouch;

    void *allocs[ALLOCS_N];
    char text[200];
    struct {                    /* REQ_CALL: what was asked, and the answer */
        int op;
        const char *name;       /* or NULL */
        const char *type;       /* http_post's, or NULL */
        int32_t a;              /* the offset, score or ticket */
        void *buf;              /* the program's own memory, or NULL */
        int32_t n;
        int w;                  /* ...which the answer goes into */
        int32_t ret;
    } c;
    void *code;                 /* a loaded program's memory, or NULL */
    uint32_t code_size;
    int code_where;             /* 0 compiled in, 1 internal RAM, 2 PSRAM,
                                 * 3 interpreted */
    int interp;                 /* the program is running in exec_rv.h */
    int interp_end;             /* ...and ends once its last line is read */

#if EXEC_RTOS
    TaskHandle_t task;
    SemaphoreHandle_t s_req, s_ack;
#elif EXEC_PTHREAD
    pthread_t thread;
    int joined;
    pthread_mutex_t mu;
    pthread_cond_t cv;
    int req_ready, ack_ready;
#endif
} X;

/* ---- the two semaphores, per platform ------------------------------ */
#if EXEC_RTOS

static void give_req(void) { xSemaphoreGive(X.s_req); }
static void give_ack(void) { xSemaphoreGive(X.s_ack); }
static void take_ack(void) { xSemaphoreTake(X.s_ack, portMAX_DELAY); }
static int take_req(int ms)
{
    TickType_t t = pdMS_TO_TICKS(ms);
    if (ms > 0 && t == 0)
        t = 1;
    return xSemaphoreTake(X.s_req, t) == pdTRUE;
}
static void thread_end(void) { vTaskDelete(NULL); for (;;) { } }
static uint32_t now_us(void) { return (uint32_t)esp_timer_get_time(); }

#elif EXEC_PTHREAD

static void give_req(void)
{
    pthread_mutex_lock(&X.mu);
    X.req_ready = 1;
    pthread_cond_broadcast(&X.cv);
    pthread_mutex_unlock(&X.mu);
}
static void give_ack(void)
{
    pthread_mutex_lock(&X.mu);
    X.ack_ready = 1;
    pthread_cond_broadcast(&X.cv);
    pthread_mutex_unlock(&X.mu);
}
static void take_ack(void)
{
    pthread_mutex_lock(&X.mu);
    while (!X.ack_ready)
        pthread_cond_wait(&X.cv, &X.mu);
    X.ack_ready = 0;
    pthread_mutex_unlock(&X.mu);
}
static int take_req(int ms)
{
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    ts.tv_sec += ms / 1000;
    ts.tv_nsec += (long)(ms % 1000) * 1000000L;
    if (ts.tv_nsec >= 1000000000L) {
        ts.tv_sec += 1;
        ts.tv_nsec -= 1000000000L;
    }
    int got = 0;
    pthread_mutex_lock(&X.mu);
    while (!X.req_ready) {
        if (pthread_cond_timedwait(&X.cv, &X.mu, &ts) == ETIMEDOUT)
            break;
    }
    if (X.req_ready) {
        X.req_ready = 0;
        got = 1;
    }
    pthread_mutex_unlock(&X.mu);
    return got;
}
static void thread_end(void) { pthread_exit(NULL); }
static uint32_t now_us(void)
{
    /* the clock midi_q.h stamps with, so the two can be compared */
    return (uint32_t)mp_hal_ticks_us();
}

#endif

/* ---- the program's side -------------------------------------------- */
#if EXEC_HAVE

/* The one way a program's thread ends, whether it returned, called
 * exit() or was told to stop. Never returns. */
static void leave(int code)
{
    X.exit_code = code;
    X.state = ST_DONE;
    X.req = REQ_EXIT;
    give_req();
    thread_end();
}

/* Ask the MicroPython task for something and wait for it. */
static void request(int code)
{
    X.in_bios = 1;
    X.req = code;
    give_req();
    take_ack();
    X.in_bios = 0;
    if (X.kill)
        leave(-1);
}

static void b_present(void) { request(REQ_PRESENT); }

static int32_t b_key(tulip_key_t *out)
{
    if (X.key_r == X.key_w)
        return 0;
    if (out)
        *out = X.keys[X.key_r];
    X.key_r = (X.key_r + 1) % KEYS_N;
    return 1;
}

static void b_pad(int32_t slot, tulip_pad_t *out)
{
    if (!out)
        return;
    if (slot < 0 || slot > 3) {
        memset(out, 0, sizeof(*out));
        return;
    }
    *out = X.pads[slot];
}

static int32_t b_touches(tulip_touch_t *out, int32_t max)
{
    int n = X.ntouch < max ? X.ntouch : max;
    if (n < 0 || !out)
        return 0;
    memcpy(out, X.touch, (size_t)n * sizeof(tulip_touch_t));
    return n;
}

static void b_amy(const char *wire)
{
    /* amy_add_message wants a buffer it may write to, and takes a lock
     * of its own: in_bios is what keeps a forced stop from landing
     * while that lock is held. */
    char buf[256];
    size_t n = wire ? strlen(wire) : 0;
    if (n == 0 || n >= sizeof(buf))
        return;
    memcpy(buf, wire, n + 1);
    X.in_bios = 1;
    amy_add_message(buf);
    X.in_bios = 0;
    if (X.kill)
        leave(-1);
}

/* in_bios for b_amy's reason: the first call of each sends AMY messages
 * or takes memory, both under a lock. */
static int32_t b_audio_write(const int16_t *frames, int32_t n)
{
    X.in_bios = 1;
    int32_t k = xa_write(frames, n);
    X.in_bios = 0;
    if (X.kill)
        leave(-1);
    return k;
}

static int32_t b_audio_read(int16_t *frames, int32_t n)
{
    X.in_bios = 1;
    int32_t k = xa_read(frames, n);
    X.in_bios = 0;
    if (X.kill)
        leave(-1);
    return k;
}

static int32_t b_audio_queued(void)
{
    if (X.kill)
        leave(-1);
    return (int32_t)xa_queued();
}

static int32_t b_audio_rate(void) { return AMY_SAMPLE_RATE; }
static uint32_t b_amy_ms(void) { return amy_sysclock(); }
static uint32_t b_micros(void) { return now_us(); }
static uint32_t b_millis(void) { return now_us() / 1000u; }

static void *b_alloc(uint32_t bytes)
{
    for (int i = 0; i < ALLOCS_N; i++) {
        if (X.allocs[i] == NULL) {
            void *p;
#if EXEC_RTOS
            p = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM);
            if (p == NULL)
                p = malloc(bytes);
#else
            p = malloc(bytes);
#endif
            X.allocs[i] = p;
            return p;
        }
    }
    return NULL;                    /* the table of them is full */
}

static void b_release(void *p)
{
    if (p == NULL)
        return;
    for (int i = 0; i < ALLOCS_N; i++) {
        if (X.allocs[i] == p) {
            X.allocs[i] = NULL;
            free(p);
            return;
        }
    }
}

static int32_t b_should_exit(void) { return X.want_exit || X.kill; }
static void b_exit(int32_t code) { leave(code); }

static void b_log(const char *line)
{
    size_t n = line ? strlen(line) : 0;
    if (n >= sizeof(X.text))
        n = sizeof(X.text) - 1;
    memcpy(X.text, line ? line : "", n);
    X.text[n] = 0;
    request(REQ_LOG);
}

static int32_t ask(int op, const char *name, int32_t a, const void *buf,
                   int32_t n, int w)
{
    X.c.op = op;
    X.c.name = name;
    X.c.type = op == OP_HTTP_POST ? X.c.type : NULL;
    X.c.a = a;
    X.c.buf = buf && n > 0 ? (void *)(uintptr_t)buf : NULL;
    X.c.n = n > 0 ? n : 0;
    X.c.w = w;
    X.c.ret = TULIP_FAILED;
    request(REQ_CALL);
    return X.c.ret;
}

static int32_t b_file_size(const char *f) { return ask(OP_FILE_SIZE, f, 0, NULL, 0, 0); }
static int32_t b_file_read(const char *f, void *out, int32_t max, int32_t off)
{
    return ask(OP_FILE_READ, f, off, out, max, 1);
}
static int32_t b_file_write(const char *f, const void *d, int32_t n)
{
    return ask(OP_FILE_WRITE, f, 0, d, n, 0);
}
static int32_t b_file_append(const char *f, const void *d, int32_t n)
{
    return ask(OP_FILE_APPEND, f, 0, d, n, 0);
}
static int32_t b_file_delete(const char *f) { return ask(OP_FILE_DELETE, f, 0, NULL, 0, 0); }
static int32_t b_file_list(char *out, int32_t max) { return ask(OP_FILE_LIST, NULL, 0, out, max, 1); }
static int32_t b_high_scores(int32_t score) { return ask(OP_HIGH_SCORES, NULL, score, NULL, 0, 0); }
static int32_t b_kv_get(const char *k) { return ask(OP_KV_GET, k, 0, NULL, 0, 0); }
static int32_t b_kv_set(const char *k, const char *json)
{
    return ask(OP_KV_SET, k, 0, json, json ? (int32_t)strlen(json) : 0, 0);
}
static int32_t b_poll(int32_t t, char *out, int32_t max)
{
    return ask(OP_POLL, NULL, t, out, max, 1);
}
static int32_t b_user(char *out, int32_t max) { return ask(OP_USER, NULL, 0, out, max, 1); }
static int32_t b_http_get(const char *url) { return ask(OP_HTTP_GET, url, 0, NULL, 0, 0); }
static int32_t b_http_post(const char *url, const char *type, const void *d, int32_t n)
{
    X.c.type = type;
    return ask(OP_HTTP_POST, url, 0, d, n, 0);
}

/* in_bios for b_amy's reason: a driver's lock may be held in any of these */
static void kept(void)
{
    X.in_bios = 0;
    if (X.kill)
        leave(-1);
}

static int32_t b_jacks(void) { return xj_have(); }

static int32_t b_midi_read(tulip_midi_t *out)
{
    tulip_midi_t m;
    X.in_bios = 1;
    int32_t got = xj_midi_read(&m);
    kept();
    if (out)
        *out = m;
    return got;
}

static int32_t b_midi_write(const uint8_t *p, int32_t n, int32_t port)
{
    if (port >= 0 && (port > 3 || !(J.midi >> port & 1)))
        return TULIP_NO_JACK;
    int32_t at = 0, k;
    while (p && at < n && J.midi && (k = xj_midi_len(p + at, n - at)) > 0) {
        X.in_bios = 1;
        xj_midi_send((uint8_t *)(uintptr_t)p + at, k, port);
        kept();
        if ((port < 0 || port == TULIP_MIDI_BLE)
            && (J.midi & TULIP_HAS_MIDI(TULIP_MIDI_BLE)))
            ask(OP_BLE_SEND, NULL, 0, p + at, k, 0);
        at += k;
    }
    return at;
}

static int32_t b_cv_out(int32_t ch, int32_t mv, uint32_t when)
{
    X.in_bios = 1;
    int32_t r = xj_cv_out(ch, mv, when);
    kept();
    return r;
}

static int32_t b_cv_in(int32_t ch)
{
    if (X.kill)
        leave(-1);
    return xj_cv_in(ch);
}

/* gate.py configures the pin, once, the first time a program wants it */
static int gate_there(int input)
{
    if (!(xj_have() & TULIP_HAS_GATE))
        return 0;
#if defined(ESP_PLATFORM)
    if (!tulip_gate_ready(input))
        ask(OP_GATE_SETUP, NULL, input, NULL, 0, 0);
    return tulip_gate_ready(input);
#else
    (void)input;
    return 1;
#endif
}

static int32_t b_gate_out(int32_t on, uint32_t when)
{
    if (!gate_there(0))
        return TULIP_NO_JACK;
    X.in_bios = 1;
    int32_t r = xj_gate_out(on, when);
    kept();
    return r;
}

static int32_t b_gate_in(tulip_gate_t *out)
{
    if (X.kill)
        leave(-1);
    if (!gate_there(1)) {
        if (out)
            memset(out, 0, sizeof(*out));
        return TULIP_NO_JACK;
    }
    return xj_gate_in(out);
}

#if EXEC_RTOS
static void program_thread(void *arg)
{
    (void)arg;
    leave(X.entry(&X.bios));
}
#elif EXEC_PTHREAD
static void *program_thread(void *arg)
{
    (void)arg;
    leave(X.entry(&X.bios));
    return NULL;
}
#endif

#endif /* EXEC_HAVE */

/* ---- a program from a file ------------------------------------------
 *
 * tools/mktx.py's format: a 32-byte header, one position-independent
 * image, and a list of the words in it that hold an address. Loading is
 * a copy, a zeroed tail, and adding the load address to each of those
 * words. Nothing is looked up by name: the program reaches the machine
 * through the BIOS table it is handed and through nothing else.
 *
 * WHERE IT GOES (exec_mem.h has the measurement). Fast internal RAM if
 * there is any, which on a running Tulip there is not; otherwise PSRAM,
 * which runs code at full speed. RUN ON THE ELECROW BOARD 2026-12-21:
 * a program in PSRAM works, and the cache pair below (write back the
 * data cache, invalidate the instruction cache) is the right one. What
 * must never be used is the low-power RAM that MALLOC_CAP_EXEC also
 * hands out: code there ran 40 times slower.
 */
#define TX_HEADER   32
#define TX_MAX_MEM  (8u * 1024u * 1024u)

static inline uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16)
           | ((uint32_t)p[3] << 24);
}

/* Checks a .tx and says why not; NULL when it is sound. */
__attribute__((unused)) static const char *tx_check(const uint8_t *d, size_t n)
{
    if (n < TX_HEADER || memcmp(d, "TTX1", 4) != 0)
        return "not a .tx file";
    uint32_t major = d[4] | (d[5] << 8), minor = d[6] | (d[7] << 8);
    uint32_t image = rd32(d + 8), mem = rd32(d + 12), entry = rd32(d + 16);
    uint32_t nrel = rd32(d + 20);
    if (major != TULIP_BIOS_MAJOR)
        return "built for a different Tulip BIOS";
    if (minor > TULIP_BIOS_MINOR)
        return "built for a newer Tulip: update this one";
    if (image == 0 || (image & 3) || mem < image || mem > TX_MAX_MEM
        || entry >= image || nrel > image / 4
        || (size_t)TX_HEADER + image + (size_t)nrel * 4 != n)
        return "damaged .tx file";
    const uint8_t *rel = d + TX_HEADER + image;
    for (uint32_t i = 0; i < nrel; i++) {
        uint32_t off = rd32(rel + i * 4);
        if (off > image - 4 || rd32(d + TX_HEADER + off) > mem)
            return "damaged .tx file";
    }
    return NULL;
}

#if EXEC_RTOS
/* -> NULL, or a sentence. On success X.code / code_size / code_where /
 * entry are set. `where`: 0 wherever it fits, 1 internal only, 2 PSRAM. */
static const char *tx_load(const uint8_t *d, size_t n, int where)
{
    const char *bad = tx_check(d, n);
    if (bad)
        return bad;
    uint32_t image = rd32(d + 8), mem = rd32(d + 12), entry = rd32(d + 16);
    uint32_t nrel = rd32(d + 20);
    size_t size = mem;
    int got = 0;
    /* exec_mem.h: internal RAM only when it is the fast kind, PSRAM
     * otherwise. In practice that is PSRAM, since a running Tulip has
     * almost no internal RAM free. */
    uint8_t *p = exec_mem_alloc(&size, where == 2, &got);
    if (p == NULL)
        return "no memory to load the program into";
    memcpy(p, d + TX_HEADER, image);
    memset(p + image, 0, size - image);
    const uint8_t *rel = d + TX_HEADER + image;
    for (uint32_t i = 0; i < nrel; i++) {
        uint32_t off = rd32(rel + i * 4);
        uint32_t v = rd32(p + off) + (uint32_t)(uintptr_t)p;
        memcpy(p + off, &v, 4);
    }
    exec_mem_ready(p, size);
    X.code = p;
    X.code_size = size;
    X.code_where = got;
    X.entry = (tulip_main_t)(uintptr_t)(p + entry);
    return NULL;
}
#endif

/* ---- a program from a file, INTERPRETED ------------------------------
 *
 * Everywhere but the device a .tx runs in exec_rv.h: no thread, and so
 * no semaphores. c_exec.wait() IS the program running -- it interprets
 * until the program asks for something (a frame shown, a line logged,
 * the end) or the time it was given is up, and returns what a thread
 * would have signalled. That is also what lets a browser run one: there
 * is nothing to block on, only a call that returns.
 *
 * The BIOS calls are served here from the registers. The table the
 * program sees is a copy in ITS memory with ITS addresses in it: the
 * screen at RV_FB wherever ours really is, and each call an address in
 * RV_TRAP's range.
 */
#if !EXEC_RTOS
#include "exec_rv.h"

#define INTERP_STACK   (256u * 1024u)
#define INTERP_CALLS   BIOS_END               /* tulip_bios.h's function pointers */
#define INTERP_SLICE   200000u          /* instructions between clock reads */

static rv_vm *VM;
static uint32_t vm_bios[64];            /* the program's copy of the table */

static void interp_fb(void)
{
    if (VM == NULL)
        return;
    rv_region *r = &VM->rg[RV_RG_FB];
    r->base = RV_FB;
    r->writable = 1;
    r->host = (uint8_t *)X.bios.fb;
    r->size = X.bios.fb ? (uint32_t)X.bios.stride * (uint32_t)X.bios.height : 0;
    vm_bios[2] = RV_FB;
    vm_bios[5] = (uint32_t)X.bios.stride;
}

static void interp_free(void)
{
    if (VM == NULL)
        return;
    free(VM->rg[RV_RG_IMAGE].host);
    free(VM->rg[RV_RG_STACK].host);
    for (int i = 0; i < RV_HEAPS; i++)
        free(VM->rg[RV_RG_HEAP0 + i].host);
    free(VM);
    VM = NULL;
}

/* -> NULL, or a sentence. The caller has set X.bios's screen fields. */
static const char *interp_load(const uint8_t *d, size_t n)
{
    const char *bad = tx_check(d, n);
    if (bad)
        return bad;
    uint32_t image = rd32(d + 8), mem = rd32(d + 12), entry = rd32(d + 16);
    uint32_t nrel = rd32(d + 20);
    interp_free();
    VM = calloc(1, sizeof(*VM));
    uint8_t *im = calloc(1, mem + 8);
    uint8_t *st = calloc(1, INTERP_STACK);
    if (VM == NULL || im == NULL || st == NULL) {
        free(im);
        free(st);
        free(VM);
        VM = NULL;
        return "no memory to load the program into";
    }
    memcpy(im, d + TX_HEADER, image);
    const uint8_t *rel = d + TX_HEADER + image;
    for (uint32_t i = 0; i < nrel; i++) {
        uint32_t off = rd32(rel + i * 4);
        uint32_t v = rd32(im + off) + RV_IMAGE;
        memcpy(im + off, &v, 4);
    }
    VM->rg[RV_RG_IMAGE] = (rv_region){ RV_IMAGE, mem, im, 1 };
    VM->rg[RV_RG_STACK] = (rv_region){ RV_STACK - INTERP_STACK, INTERP_STACK, st, 1 };
    VM->rg[RV_RG_BIOS] = (rv_region){ RV_BIOS, sizeof(vm_bios), (uint8_t *)vm_bios, 0 };
    VM->last_r = RV_RG_IMAGE;
    VM->last_w = RV_RG_STACK;
    VM->reserved = 0xffffffffu;

    /* the table as a 32-bit program lays it out: six words of screen,
     * then one word a call, in tulip_bios.h's order */
    memset(vm_bios, 0, sizeof(vm_bios));
    vm_bios[0] = TULIP_BIOS_VERSION;
    vm_bios[1] = (6 + INTERP_CALLS) * 4;
    vm_bios[3] = (uint32_t)X.bios.width;
    vm_bios[4] = (uint32_t)X.bios.height;
    for (int i = 0; i < INTERP_CALLS; i++)
        vm_bios[6 + i] = RV_TRAP + (uint32_t)i * 4;
    interp_fb();

    VM->x[2] = RV_STACK - 16;           /* sp */
    VM->x[1] = RV_RETURN;               /* ra: tx_main's return */
    VM->x[10] = RV_BIOS;                /* a0: the table */
    VM->pc = RV_IMAGE + entry;
    X.code = im;
    X.code_size = mem;
    X.code_where = 3;
    return NULL;
}

static void interp_done(int code)
{
    X.exit_code = code;
    X.state = ST_DONE;
    X.req = REQ_EXIT;
}

static char interp_name[1100];          /* the file, key or URL in a call */
static char interp_type[120];

/* Room for one of those calls' buffers in the program's memory, checked
 * here so Python is handed a plain pointer. */
static void interp_buf(uint32_t at, int32_t n, int w)
{
    X.c.w = w;
    X.c.n = 0;
    X.c.buf = NULL;
    if (at == 0 || n <= 0)
        return;
    X.c.buf = rv_mem(VM, at, (uint32_t)n, w);
    X.c.n = n;
}

/* The length of the string at `at`, no more than `cap`. */
static int32_t interp_strlen(uint32_t at, int32_t cap)
{
    int32_t k = 0;
    while (at && k < cap && *rv_mem(VM, at + (uint32_t)k, 1, 0) != 0
           && VM->fault == NULL)
        k++;
    return k;
}

/* That string, copied out. NULL for a null pointer. */
static const char *interp_str(uint32_t at, char *out, int32_t cap)
{
    if (at == 0)
        return NULL;
    int32_t k = interp_strlen(at, cap - 1);
    for (int32_t i = 0; i < k; i++)
        out[i] = (char)*rv_mem(VM, at + (uint32_t)i, 1, 0);
    out[k] = 0;
    return out;
}

/* Files, TULIP WORLD and the web: laid out for Python to answer. */
static int interp_ask(int op, uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3)
{
    X.c.op = op;
    X.c.name = X.c.type = NULL;
    X.c.a = 0;
    X.c.ret = TULIP_FAILED;
    interp_buf(0, 0, 0);
    if ((op >= OP_FILE_SIZE && op <= OP_FILE_DELETE)
        || op == OP_KV_GET || op == OP_KV_SET
        || op == OP_HTTP_GET || op == OP_HTTP_POST)
        X.c.name = interp_str(a0, interp_name, (int32_t)sizeof(interp_name));
    switch (op) {
    case OP_FILE_READ:   interp_buf(a1, (int32_t)a2, 1); X.c.a = (int32_t)a3; break;
    case OP_FILE_WRITE:
    case OP_FILE_APPEND: interp_buf(a1, (int32_t)a2, 0); break;
    case OP_FILE_LIST:
    case OP_USER:        interp_buf(a0, (int32_t)a1, 1); break;
    case OP_HIGH_SCORES: X.c.a = (int32_t)a0; break;
    case OP_KV_SET:      interp_buf(a1, interp_strlen(a1, 65536), 0); break;
    case OP_POLL:  X.c.a = (int32_t)a0; interp_buf(a1, (int32_t)a2, 1); break;
    case OP_HTTP_POST:
        X.c.type = interp_str(a1, interp_type, (int32_t)sizeof(interp_type));
        interp_buf(a2, (int32_t)a3, 0);
        break;
    default: break;
    }
    if (VM->fault != NULL)
        return 0;
    X.req = REQ_CALL;
    return 1;
}

/* One BIOS call. 1 when Python has something to do before the program
 * runs on. */
static int interp_call(void)
{
    uint32_t *x = VM->x;
    uint32_t a0 = x[10], a1 = x[11];
    switch (VM->call) {
    case 0:                                     /* present */
        X.req = REQ_PRESENT;
        return 1;
    case 1:                                     /* key */
        if (X.key_r == X.key_w) {
            x[10] = 0;
        } else {
            if (a0)
                memcpy(rv_mem(VM, a0, sizeof(tulip_key_t), 1),
                       &X.keys[X.key_r], sizeof(tulip_key_t));
            X.key_r = (X.key_r + 1) % KEYS_N;
            x[10] = 1;
        }
        return 0;
    case 2: {                                   /* pad */
        tulip_pad_t none;
        memset(&none, 0, sizeof(none));
        if (a1)
            memcpy(rv_mem(VM, a1, sizeof(tulip_pad_t), 1),
                   a0 < 4 ? &X.pads[a0] : &none, sizeof(tulip_pad_t));
        return 0;
    }
    case 3: {                                   /* touches */
        int n = X.ntouch < (int)a1 ? X.ntouch : (int)a1;
        if (n <= 0 || !a0) {
            x[10] = 0;
            return 0;
        }
        memcpy(rv_mem(VM, a0, (uint32_t)n * sizeof(tulip_touch_t), 1),
               X.touch, (size_t)n * sizeof(tulip_touch_t));
        x[10] = (uint32_t)n;
        return 0;
    }
    case 4:                                     /* amy */
    case 12: {                                  /* log */
        /* a string in the program's memory: a byte at a time, since
         * nothing says where it ends until the zero is found */
        char buf[256];
        size_t cap = VM->call == 4 ? sizeof(buf) : sizeof(X.text);
        size_t k = 0;
        while (a0 && k < cap - 1) {
            char c = (char)*rv_mem(VM, a0 + (uint32_t)k, 1, 0);
            if (c == 0 || VM->fault)
                break;
            buf[k++] = c;
        }
        buf[k] = 0;
        if (VM->call == 4) {
            if (k)
                amy_add_message(buf);
            return 0;
        }
        memcpy(X.text, buf, k + 1);
        X.req = REQ_LOG;
        return 1;
    }
    case 5: x[10] = amy_sysclock(); return 0;
    case 6: x[10] = (uint32_t)(mp_hal_ticks_us() / 1000u); return 0;
    case 7: x[10] = (uint32_t)mp_hal_ticks_us(); return 0;
    case 8:                                     /* alloc */
        x[10] = 0;
        if (a0 == 0 || a0 > RV_SLOT)
            return 0;
        for (int i = 0; i < RV_HEAPS; i++) {
            rv_region *r = &VM->rg[RV_RG_HEAP0 + i];
            if (r->size == 0) {
                r->host = calloc(1, a0);
                if (r->host == NULL)
                    return 0;
                r->base = RV_HEAP + (uint32_t)i * RV_SLOT;
                r->size = a0;
                r->writable = 1;
                x[10] = r->base;
                return 0;
            }
        }
        return 0;
    case 9:                                     /* release */
        for (int i = 0; i < RV_HEAPS; i++) {
            rv_region *r = &VM->rg[RV_RG_HEAP0 + i];
            if (r->size && r->base == a0) {
                free(r->host);
                r->host = NULL;
                r->size = 0;
                VM->last_r = VM->last_w = RV_RG_STACK;
            }
        }
        return 0;
    case 10: x[10] = (uint32_t)(X.want_exit || X.kill); return 0;
    case 11:                                    /* exit */
        interp_done((int)a0);
        return 1;
    case 13:                                    /* audio_write */
    case 14: {                                  /* audio_read */
        int32_t n = (int32_t)a1;
        x[10] = 0;
        if (a0 == 0 || n <= 0)
            return 0;
        if (n > (int32_t)XA_RING)
            n = (int32_t)XA_RING;
        int reading = VM->call == 14;
        int16_t *p = (int16_t *)(void *)rv_mem(VM, a0, (uint32_t)n * 4, reading);
        if (VM->fault == NULL)
            x[10] = (uint32_t)(reading ? xa_read(p, n) : xa_write(p, n));
        return 0;
    }
    case 15: x[10] = xa_queued(); return 0;
    case 16: x[10] = AMY_SAMPLE_RATE; return 0;
    case BIOS_JACKS: x[10] = (uint32_t)xj_have(); return 0;
    case BIOS_MIDI_READ: {
        tulip_midi_t m;
        x[10] = (uint32_t)xj_midi_read(&m);
        if (a0)
            memcpy(rv_mem(VM, a0, sizeof(m), 1), &m, sizeof(m));
        return 0;
    }
    case BIOS_MIDI_WRITE: {
        int32_t n = (int32_t)a1, port = (int32_t)x[12], at = 0, k;
        x[10] = 0;
        if (port >= 0 && (port > 3 || !(J.midi >> port & 1))) {
            x[10] = (uint32_t)TULIP_NO_JACK;
            return 0;
        }
        if (a0 == 0 || n <= 0 || !J.midi)
            return 0;
        uint8_t *p = rv_mem(VM, a0, (uint32_t)n, 0);
        if (VM->fault != NULL)
            return 0;
        while (at < n && (k = xj_midi_len(p + at, n - at)) > 0) {
            xj_midi_send(p + at, k, port);
            at += k;
        }
        x[10] = (uint32_t)at;
        return 0;
    }
    case BIOS_CV_OUT:
        x[10] = (uint32_t)xj_cv_out((int32_t)a0, (int32_t)a1, x[12]);
        return 0;
    case BIOS_CV_IN: x[10] = (uint32_t)xj_cv_in((int32_t)a0); return 0;
    case BIOS_GATE_OUT:
        x[10] = (uint32_t)(xj_have() & TULIP_HAS_GATE
                           ? xj_gate_out((int32_t)a0, a1) : TULIP_NO_JACK);
        return 0;
    case BIOS_GATE_IN: {
        tulip_gate_t g;
        memset(&g, 0, sizeof(g));
        x[10] = (uint32_t)(xj_have() & TULIP_HAS_GATE
                           ? xj_gate_in(&g) : TULIP_NO_JACK);
        if (a0)
            memcpy(rv_mem(VM, a0, sizeof(g), 1), &g, sizeof(g));
        return 0;
    }
    default:
        if (VM->call >= OP_FILE_SIZE && VM->call < OP_END)
            return interp_ask(VM->call, a0, a1, x[12], x[13]);
        VM->fault = "called something this Tulip's BIOS has not got";
        VM->fault_at = (uint32_t)VM->call;
        return 0;
    }
}

/* Run the program for up to `ms`. 1 when X.req says what it wants. */
static int interp_wait(int ms)
{
    if (X.state != ST_RUNNING)
        return 1;
    if (X.req != REQ_NONE)
        return 1;                       /* asked, and not yet answered */
    if (X.interp_end) {                 /* its last words have been read */
        interp_done(X.exit_code);
        return 1;
    }
    uint32_t t0 = (uint32_t)mp_hal_ticks_us();
    for (;;) {
        int why = rv_run(VM, INTERP_SLICE);
        if (why == RV_CALL && VM->fault == NULL) {
            if (interp_call())
                return 1;
            if (VM->fault == NULL)
                continue;
            why = RV_FAULT;
            VM->fault_pc = VM->pc;
        }
        if (why == RV_DONE) {
            interp_done((int)VM->x[10]);
            return 1;
        }
        if (why == RV_FAULT || VM->fault != NULL) {
            /* said as a line first, so whoever ran it reads why */
            snprintf(X.text, sizeof(X.text),
                     "stopped: the program %s (0x%08x, at +0x%x)",
                     VM->fault, (unsigned)VM->fault_at,
                     (unsigned)(VM->fault_pc - RV_IMAGE));
            X.exit_code = -2;
            X.interp_end = 1;
            X.req = REQ_LOG;
            return 1;
        }
        if ((uint32_t)mp_hal_ticks_us() - t0 >= (uint32_t)ms * 1000u)
            return 0;
    }
}
#endif /* !EXEC_RTOS */

/* ---- what Python calls ---------------------------------------------- */

/* c_exec.supported() -- can this build run a .tx at all? Yes, now:
 * natively on the device and interpreted everywhere else.
 * c_exec.native() is whether the programs compiled IN can run, which
 * wants a thread. */
static mp_obj_t c_exec_supported(void)
{
    return mp_const_true;
}
static mp_obj_t c_exec_native(void)
{
    return mp_obj_new_bool(EXEC_HAVE);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_native_obj, c_exec_native);
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_supported_obj, c_exec_supported);

static mp_obj_t c_exec_programs(void)
{
    mp_obj_t t[BUILTINS_N];
    for (int i = 0; i < BUILTINS_N; i++)
        t[i] = mp_obj_new_str(builtins[i].name, strlen(builtins[i].name));
    return mp_obj_new_tuple(BUILTINS_N, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_programs_obj, c_exec_programs);

/* c_exec.start(program, target[, where]) -- run a program, drawing into
 * `target`: (w, h) for surfer's direct mode, or a surfer Image (anything
 * with the buffer protocol and .w/.h/.stride). `program` is the NAME of one compiled in, or the
 * BYTES of a .tx file (copied; the caller may drop them). `where`
 * picks a loaded program's memory: 0 wherever it fits, 1 internal RAM
 * only, 2 PSRAM. The caller keeps the image alive until finish(). */
static mp_obj_t c_exec_start(size_t n_args, const mp_obj_t *args)
{
    mp_obj_t name_in = args[0], img = args[1];
    int where = n_args > 2 ? mp_obj_get_int(args[2]) : 0;
    (void)where;
    if (X.state != ST_IDLE)
        mp_raise_msg(&mp_type_OSError,
                     MP_ERROR_TEXT("an exclusive app is already running"));
    /* a NAME is a program compiled in; BYTES are a .tx file's contents */
    tulip_main_t entry = NULL;
    mp_buffer_info_t file = { NULL, 0, 0 };
    if (mp_obj_is_str(name_in)) {
        const char *name = mp_obj_str_get_str(name_in);
        for (int i = 0; i < BUILTINS_N; i++)
            if (strcmp(builtins[i].name, name) == 0)
                entry = builtins[i].entry;
        if (entry == NULL)
            mp_raise_msg(&mp_type_ValueError, MP_ERROR_TEXT("no such program"));
#if !EXEC_HAVE
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT(
            "the built-in programs do not run on this build; a .tx file does"));
#endif
    } else {
        mp_get_buffer_raise(name_in, &file, MP_BUFFER_READ);
        const char *bad = tx_check(file.buf, file.len);
        if (bad)
            mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("%s"), bad);
    }

    /* WHERE IT DRAWS. A (w, h) tuple is surfer's direct mode, which the
     * caller has already switched on: the panel's own buffer, a new one
     * every frame (frame() below). Anything else is an image the caller
     * shows behind a sprite, for a backend with no direct mode. */
    void *fb;
    int w, h;
    int32_t stride;
    if (mp_obj_is_type(img, &mp_type_tuple)) {
        size_t tn;
        mp_obj_t *t;
        mp_obj_get_array(img, &tn, &t);
        if (tn != 2)
            mp_raise_msg(&mp_type_ValueError, MP_ERROR_TEXT("want (w, h)"));
        w = mp_obj_get_int(t[0]);
        h = mp_obj_get_int(t[1]);
        fb = surf_direct_fb(&stride);
        if (fb == NULL)
            mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("direct mode is not on"));
    } else {
        mp_buffer_info_t buf;
        mp_get_buffer_raise(img, &buf, MP_BUFFER_WRITE);
        w = mp_obj_get_int(mp_load_attr(img, MP_QSTR_w));
        h = mp_obj_get_int(mp_load_attr(img, MP_QSTR_h));
        stride = mp_obj_get_int(mp_load_attr(img, MP_QSTR_stride));
        fb = buf.buf;
        if (w > 0 && h > 0 && (size_t)stride * h > buf.len)
            mp_raise_msg(&mp_type_ValueError, MP_ERROR_TEXT("bad image"));
    }
    if (w <= 0 || h <= 0 || stride < w * 2)
        mp_raise_msg(&mp_type_ValueError, MP_ERROR_TEXT("bad image"));

#if EXEC_RTOS
    if (X.s_req == NULL) {
        X.s_req = xSemaphoreCreateBinary();
        X.s_ack = xSemaphoreCreateBinary();
    }
    xSemaphoreTake(X.s_req, 0);         /* nothing left over from last time */
    xSemaphoreTake(X.s_ack, 0);
#elif EXEC_PTHREAD
    static int made;
    if (!made) {
        pthread_mutex_init(&X.mu, NULL);
        pthread_cond_init(&X.cv, NULL);
        made = 1;
    }
    X.req_ready = X.ack_ready = 0;
    X.joined = 0;
#endif

    memset(J.on, 0, sizeof(J.on));
    J.used = 0;
    X.req = REQ_NONE;
    X.kill = X.want_exit = X.in_bios = 0;
    X.exit_code = 0;
    X.key_r = X.key_w = 0;
    X.ntouch = 0;
    memset(X.pads, 0, sizeof(X.pads));
    memset(X.allocs, 0, sizeof(X.allocs));
    X.text[0] = 0;
    X.entry = entry;
    X.code = NULL;
    X.code_size = 0;
    X.code_where = 0;
    X.interp = X.interp_end = 0;
#if EXEC_RTOS
    if (file.buf != NULL) {
        const char *bad = tx_load(file.buf, file.len, where);
        if (bad)
            mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s"), bad);
    }
#endif

    tulip_bios_t *b = &X.bios;
    memset(b, 0, sizeof(*b));
    b->version = TULIP_BIOS_VERSION;
    b->size = sizeof(*b);
    b->fb = (uint16_t *)fb;
    b->width = w;
    b->height = h;
    b->stride = stride;
#if !EXEC_RTOS
    if (file.buf != NULL) {
        /* interpreted: no thread, and the table it sees is its own */
        const char *bad = interp_load(file.buf, file.len);
        if (bad)
            mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s"), bad);
        X.interp = 1;
        X.state = ST_RUNNING;
        return mp_const_none;
    }
#endif
#if EXEC_HAVE
    b->present = b_present;
    b->key = b_key;
    b->pad = b_pad;
    b->touches = b_touches;
    b->amy = b_amy;
    b->amy_ms = b_amy_ms;
    b->millis = b_millis;
    b->micros = b_micros;
    b->alloc = b_alloc;
    b->release = b_release;
    b->should_exit = b_should_exit;
    b->exit = b_exit;
    b->log = b_log;
    b->audio_write = b_audio_write;
    b->audio_read = b_audio_read;
    b->audio_queued = b_audio_queued;
    b->audio_rate = b_audio_rate;
    b->file_size = b_file_size;
    b->file_read = b_file_read;
    b->file_write = b_file_write;
    b->file_append = b_file_append;
    b->file_delete = b_file_delete;
    b->file_list = b_file_list;
    b->high_scores = b_high_scores;
    b->kv_get = b_kv_get;
    b->kv_set = b_kv_set;
    b->poll = b_poll;
    b->user = b_user;
    b->http_get = b_http_get;
    b->http_post = b_http_post;
    b->jacks = b_jacks;
    b->midi_read = b_midi_read;
    b->midi_write = b_midi_write;
    b->cv_out = b_cv_out;
    b->cv_in = b_cv_in;
    b->gate_out = b_gate_out;
    b->gate_in = b_gate_in;

    X.state = ST_RUNNING;
#if EXEC_RTOS
    /* The MicroPython task's own core and priority: while it waits the
     * program has the core, and while it serves the program is blocked,
     * so the two never compete. */
    if (xTaskCreatePinnedToCore(program_thread, "tulip_tx", 16384, NULL,
                                uxTaskPriorityGet(NULL), &X.task,
                                xPortGetCoreID()) != pdPASS) {
        X.state = ST_IDLE;
        if (X.code != NULL) {
            heap_caps_free(X.code);
            X.code = NULL;
        }
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("no task for the program"));
    }
#elif EXEC_PTHREAD
    if (pthread_create(&X.thread, NULL, program_thread, NULL) != 0) {
        X.state = ST_IDLE;
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("no thread for the program"));
    }
#endif
#endif /* EXEC_HAVE */
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_exec_start_obj, 2, 3, c_exec_start);

/* c_exec.wait(ms) -> what the program wants: 0 nothing yet, 1 a frame
 * presented, 2 it has ended, 3 a line for the console (text()), 4 a
 * call for Python to answer (call(), then reply() instead of ack()). */
static mp_obj_t c_exec_wait(mp_obj_t ms_in)
{
    int ms = mp_obj_get_int(ms_in);
    if (X.state == ST_IDLE)
        return MP_OBJ_NEW_SMALL_INT(REQ_EXIT);
#if !EXEC_RTOS
    if (X.interp)
        return MP_OBJ_NEW_SMALL_INT(interp_wait(ms) ? X.req : REQ_NONE);
#endif
    /* Without the GIL: on the device a Bluetooth keyboard's reports are
     * Python, and they would wait out the whole of the program's frame. */
#if EXEC_HAVE
    MP_THREAD_GIL_EXIT();
    int got = take_req(ms);
    MP_THREAD_GIL_ENTER();
#else
    int got = 0;
    (void)ms;
#endif
    return MP_OBJ_NEW_SMALL_INT(got ? X.req : REQ_NONE);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_exec_wait_obj, c_exec_wait);

/* c_exec.ack() -- the request is served; the program runs on. */
static mp_obj_t c_exec_ack(void)
{
#if !EXEC_RTOS
    if (X.interp) {
        if (X.state == ST_RUNNING)
            X.req = REQ_NONE;           /* the next wait() runs it on */
        return mp_const_none;
    }
#endif
#if EXEC_HAVE
    if (X.state == ST_RUNNING)
        give_ack();
#endif
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_ack_obj, c_exec_ack);

/* c_exec.call() -> (op, name, a, buf, type): what a CALL request asks.
 * `name` and `type` are bytes or None; `buf` is a memoryview of the PROGRAM'S OWN MEMORY or
 * None, good only until reply(): never keep it. */
static mp_obj_t c_exec_call(void)
{
    mp_obj_t t[5] = {
        MP_OBJ_NEW_SMALL_INT(X.c.op),
        X.c.name ? mp_obj_new_bytes((const byte *)X.c.name, strlen(X.c.name))
                 : mp_const_none,
        mp_obj_new_int(X.c.a),
        X.c.buf ? mp_obj_new_memoryview(
                      (byte)('B' | (X.c.w ? MP_OBJ_ARRAY_TYPECODE_FLAG_RW : 0)),
                      (size_t)X.c.n, X.c.buf)
                : mp_const_none,
        X.c.type ? mp_obj_new_bytes((const byte *)X.c.type, strlen(X.c.type))
                 : mp_const_none,
    };
    return mp_obj_new_tuple(5, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_call_obj, c_exec_call);

/* c_exec.reply(n) -- its answer, and the program runs on. */
static mp_obj_t c_exec_reply(mp_obj_t n_in)
{
    X.c.ret = (int32_t)mp_obj_get_int(n_in);
#if !EXEC_RTOS
    if (X.interp && VM != NULL)
        VM->x[10] = (uint32_t)X.c.ret;
#endif
    return c_exec_ack();
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_exec_reply_obj, c_exec_reply);

/* c_exec.jacks(midi_ports, cv_gate) -- what the program may use: a bit
 * per MIDI port (1 << port), and whether CV and gate are to be touched
 * at all. Before start(), and again when Bluetooth comes or goes. */
static mp_obj_t c_exec_jacks(mp_obj_t midi_in, mp_obj_t hw_in)
{
    J.midi = mp_obj_get_int(midi_in);
    J.hw = mp_obj_is_true(hw_in);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_exec_jacks_obj, c_exec_jacks);

/* c_exec.midi_held() -> [(channel, note), ...] it turned on and not off,
 * the channel from 0. */
static mp_obj_t c_exec_midi_held(void)
{
    mp_obj_t l = mp_obj_new_list(0, NULL);
    for (int ch = 0; ch < 16; ch++)
        for (int n = 0; n < 128; n++)
            if (J.on[ch][n >> 3] >> (n & 7) & 1) {
                mp_obj_t t[2] = { MP_OBJ_NEW_SMALL_INT(ch), MP_OBJ_NEW_SMALL_INT(n) };
                mp_obj_list_append(l, mp_obj_new_tuple(2, t));
            }
    return l;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_midi_held_obj, c_exec_midi_held);

/* c_exec.jacks_loop(on) -> [(jack, value, when), ...] asked for since the
 * last call: jack 0 and 1 are CV, 2 the gate. For tests, off the board. */
static mp_obj_t c_exec_jacks_loop(mp_obj_t on)
{
    mp_obj_t l = mp_obj_new_list(0, NULL);
    for (int i = 0; i < L.n; i++) {
        mp_obj_t t[3] = { mp_obj_new_int(L.log[i].what), mp_obj_new_int(L.log[i].value),
                          mp_obj_new_int_from_uint(L.log[i].when) };
        mp_obj_list_append(l, mp_obj_new_tuple(3, t));
    }
    memset(&L, 0, sizeof(L));
    L.on = mp_obj_is_true(on);
    return l;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_exec_jacks_loop_obj, c_exec_jacks_loop);

static mp_obj_t c_exec_text(void)
{
    return mp_obj_new_str(X.text, strlen(X.text));
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_text_obj, c_exec_text);

/* The three below write the program's input. ONLY between wait()
 * returning a request and ack(): the program is blocked then, which is
 * the whole of the locking. */
static mp_obj_t c_exec_key(mp_obj_t code_in, mp_obj_t mods_in)
{
    int next = (X.key_w + 1) % KEYS_N;
    if (next != X.key_r) {              /* full: the newest is dropped */
        X.keys[X.key_w].code = (uint32_t)mp_obj_get_int(code_in);
        X.keys[X.key_w].mods = (uint32_t)mp_obj_get_int(mods_in);
        X.key_w = next;
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_exec_key_obj, c_exec_key);

/* c_exec.pad(slot, buttons, lx, ly, rx, ry) */
static mp_obj_t c_exec_pad(size_t n, const mp_obj_t *a)
{
    (void)n;
    int slot = mp_obj_get_int(a[0]);
    if (slot < 0 || slot > 3)
        return mp_const_none;
    tulip_pad_t *p = &X.pads[slot];
    p->buttons = (uint32_t)mp_obj_get_int(a[1]);
    p->lx = mp_obj_get_int(a[2]);
    p->ly = mp_obj_get_int(a[3]);
    p->rx = mp_obj_get_int(a[4]);
    p->ry = mp_obj_get_int(a[5]);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_exec_pad_obj, 6, 6, c_exec_pad);

/* c_exec.touches(seq of (id, x, y)) -- surfer.touches()'s own shape */
static mp_obj_t c_exec_touches(mp_obj_t seq)
{
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(seq, &n, &items);
    int k = 0;
    for (size_t i = 0; i < n && k < TOUCH_N; i++) {
        size_t m;
        mp_obj_t *t;
        mp_obj_get_array(items[i], &m, &t);
        if (m < 3)
            continue;
        X.touch[k].id = mp_obj_get_int(t[0]);
        X.touch[k].x = mp_obj_get_int(t[1]);
        X.touch[k].y = mp_obj_get_int(t[2]);
        k++;
    }
    X.ntouch = k;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_exec_touches_obj, c_exec_touches);

/* c_exec.ask_exit() -- the person wants out; should_exit() turns true. */
static mp_obj_t c_exec_ask_exit(void)
{
    X.want_exit = 1;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_ask_exit_obj, c_exec_ask_exit);

/* c_exec.kill() -> True once the program is stopped or stopping.
 *
 * The polite half works everywhere: the flag makes the program's next
 * BIOS call its last. The forced half is the device's alone -- a task
 * can be deleted, a pthread running somebody's loop cannot safely be --
 * and it will not land while the program is inside a call that may
 * hold one of AMY's locks, which would leave the synth wedged for
 * everybody. False means "not yet, ask again". */
static mp_obj_t c_exec_kill(void)
{
    if (X.state != ST_RUNNING)
        return mp_const_true;
    X.kill = 1;
    X.want_exit = 1;
#if !EXEC_RTOS
    if (X.interp) {
        /* it only ever runs inside wait(): not running it again is the
         * whole of stopping it */
        interp_done(-1);
        return mp_const_true;
    }
#endif
#if EXEC_RTOS
    vTaskSuspend(X.task);
    if (X.state != ST_RUNNING) {
        /* it ended by itself in the meantime, or is ending in leave() */
        vTaskResume(X.task);
        return mp_const_true;
    }
    if (X.in_bios) {
        vTaskResume(X.task);
        give_ack();                 /* if it is waiting on us, let it see the flag */
        return mp_const_false;
    }
    vTaskDelete(X.task);
    X.exit_code = -1;
    X.state = ST_DONE;
    return mp_const_true;
#elif EXEC_PTHREAD
    give_ack();
    return mp_const_false;
#else
    return mp_const_true;
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_kill_obj, c_exec_kill);

static mp_obj_t c_exec_running(void)
{
    return mp_obj_new_bool(X.state == ST_RUNNING);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_running_obj, c_exec_running);

/* c_exec.finish() -> the program's exit code, with everything it took
 * through the BIOS handed back. Only once it has ended. */
static mp_obj_t c_exec_finish(void)
{
    if (X.state == ST_RUNNING)
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("still running"));
    if (X.state == ST_IDLE)
        return mp_const_none;
    xa_stop();
    xj_stop();
#if !EXEC_RTOS
    if (X.interp) {
        interp_free();
        X.code = NULL;
        X.interp = X.interp_end = 0;
        X.bios.fb = NULL;
        X.state = ST_IDLE;
        return MP_OBJ_NEW_SMALL_INT(X.exit_code);
    }
#endif
#if EXEC_PTHREAD
    if (!X.joined) {
        pthread_join(X.thread, NULL);
        X.joined = 1;
    }
#endif
    for (int i = 0; i < ALLOCS_N; i++) {
        if (X.allocs[i] != NULL) {
            free(X.allocs[i]);
            X.allocs[i] = NULL;
        }
    }
#if EXEC_RTOS
    if (X.code != NULL) {
        heap_caps_free(X.code);
        X.code = NULL;
    }
#endif
    X.bios.fb = NULL;
    X.state = ST_IDLE;
    return MP_OBJ_NEW_SMALL_INT(X.exit_code);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_finish_obj, c_exec_finish);

/* c_exec.loaded() -> (where, address, bytes) of the running program:
 * where is 0 compiled in, 1 internal RAM, 2 PSRAM. */
static mp_obj_t c_exec_loaded(void)
{
    mp_obj_t t[3] = {
        MP_OBJ_NEW_SMALL_INT(X.code_where),
        mp_obj_new_int_from_uint((mp_uint_t)(uintptr_t)X.code),
        mp_obj_new_int_from_uint(X.code_size),
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_loaded_obj, c_exec_loaded);

/* c_exec.frame() -- direct mode: the frame just shown is gone to the
 * panel, and the program draws its next one into whatever surfer says
 * is the buffer now. Between the present and ack(), like the input. */
static mp_obj_t c_exec_frame(void)
{
    int32_t stride = 0;
    void *fb = surf_direct_fb(&stride);
    if (fb != NULL && X.state == ST_RUNNING) {
        X.bios.fb = (uint16_t *)fb;
        X.bios.stride = stride;
#if !EXEC_RTOS
        if (X.interp)
            interp_fb();
#endif
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_frame_obj, c_exec_frame);

/* c_exec.amy_defaults() -- put AMY's own standing synths back (the
 * channel-1 Juno a plugged-in keyboard plays, the drums on 10). The
 * reset an exclusive app is given and leaves behind forgets them, and
 * nothing in Python can rebuild them: they are amy's, not synth.py's. */
extern void amy_default_synths(void);
static mp_obj_t c_exec_amy_defaults(void)
{
    amy_default_synths();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_exec_amy_defaults_obj, c_exec_amy_defaults);

static const mp_rom_map_elem_t c_exec_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR_amy_defaults), MP_ROM_PTR(&c_exec_amy_defaults_obj) },
    { MP_ROM_QSTR(MP_QSTR_loaded), MP_ROM_PTR(&c_exec_loaded_obj) },
    { MP_ROM_QSTR(MP_QSTR_frame), MP_ROM_PTR(&c_exec_frame_obj) },
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_exec) },
    { MP_ROM_QSTR(MP_QSTR_supported), MP_ROM_PTR(&c_exec_supported_obj) },
    { MP_ROM_QSTR(MP_QSTR_native), MP_ROM_PTR(&c_exec_native_obj) },
    { MP_ROM_QSTR(MP_QSTR_programs), MP_ROM_PTR(&c_exec_programs_obj) },
    { MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_exec_start_obj) },
    { MP_ROM_QSTR(MP_QSTR_wait), MP_ROM_PTR(&c_exec_wait_obj) },
    { MP_ROM_QSTR(MP_QSTR_ack), MP_ROM_PTR(&c_exec_ack_obj) },
    { MP_ROM_QSTR(MP_QSTR_jacks), MP_ROM_PTR(&c_exec_jacks_obj) },
    { MP_ROM_QSTR(MP_QSTR_midi_held), MP_ROM_PTR(&c_exec_midi_held_obj) },
    { MP_ROM_QSTR(MP_QSTR_jacks_loop), MP_ROM_PTR(&c_exec_jacks_loop_obj) },
    { MP_ROM_QSTR(MP_QSTR_call), MP_ROM_PTR(&c_exec_call_obj) },
    { MP_ROM_QSTR(MP_QSTR_reply), MP_ROM_PTR(&c_exec_reply_obj) },
    { MP_ROM_QSTR(MP_QSTR_text), MP_ROM_PTR(&c_exec_text_obj) },
    { MP_ROM_QSTR(MP_QSTR_key), MP_ROM_PTR(&c_exec_key_obj) },
    { MP_ROM_QSTR(MP_QSTR_pad), MP_ROM_PTR(&c_exec_pad_obj) },
    { MP_ROM_QSTR(MP_QSTR_touches), MP_ROM_PTR(&c_exec_touches_obj) },
    { MP_ROM_QSTR(MP_QSTR_ask_exit), MP_ROM_PTR(&c_exec_ask_exit_obj) },
    { MP_ROM_QSTR(MP_QSTR_kill), MP_ROM_PTR(&c_exec_kill_obj) },
    { MP_ROM_QSTR(MP_QSTR_running), MP_ROM_PTR(&c_exec_running_obj) },
    { MP_ROM_QSTR(MP_QSTR_finish), MP_ROM_PTR(&c_exec_finish_obj) },
    { MP_ROM_QSTR(MP_QSTR_PRESENT), MP_ROM_INT(REQ_PRESENT) },
    { MP_ROM_QSTR(MP_QSTR_EXIT), MP_ROM_INT(REQ_EXIT) },
    { MP_ROM_QSTR(MP_QSTR_LOG), MP_ROM_INT(REQ_LOG) },
    { MP_ROM_QSTR(MP_QSTR_CALL), MP_ROM_INT(REQ_CALL) },
};
static MP_DEFINE_CONST_DICT(c_exec_globals, c_exec_globals_table);

const mp_obj_module_t c_exec_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&c_exec_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_exec, c_exec_module);
