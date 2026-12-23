/* tulip_bios.h -- what an EXCLUSIVE APP is handed (docs/exec_design.md).
 *
 * An exclusive app is a C program that takes the whole Tulip until it
 * exits: no task bar, no other app, no compositor. It is given ONE
 * pointer, to the table below, and calls nothing else by name. This
 * header is the whole contract, and it is written to be included by a
 * program that includes nothing else of ours.
 *
 *     #include "tulip_bios.h"
 *     int tx_main(const tulip_bios_t *b) {
 *         while (!b->should_exit()) {
 *             ... draw into b->fb, b->stride BYTES a row ...
 *             b->present();        // shows it, waits for the panel,
 *         }                        // and brings in this frame's input
 *         return 0;
 *     }
 *
 * EVERY ARGUMENT AND RESULT IS AN INTEGER OR A POINTER, never a float:
 * the same program is meant to run under an interpreter on the desktop
 * and web builds, where a call crosses out of the guest machine and a
 * float argument would be one more register file to carry across.
 *
 * VERSIONING: fields are only ever ADDED AT THE END. `version` is
 * (major << 16) | minor and `size` is the table's size in bytes as the
 * FIRMWARE built it, so a program can test for a call newer than the
 * one it was written against before it uses it. A major bump is a
 * break and the loader refuses the program.
 */
#ifndef TULIP_BIOS_H
#define TULIP_BIOS_H

#include <stdint.h>

#define TULIP_BIOS_MAJOR 0
#define TULIP_BIOS_MINOR 5
#define TULIP_BIOS_VERSION ((TULIP_BIOS_MAJOR << 16) | TULIP_BIOS_MINOR)

/* ---- keys ----------------------------------------------------------
 * A key event is a code and its modifiers. A printable key's code is
 * its Unicode codepoint (so 'a' is 97 and shift is already applied);
 * the rest are below. HELD keys are not here: arrows, WASD, space and
 * friends are already merged into pad 0, which is what a game should
 * read for movement. */
#define TULIP_KEY_LEFT      0x110000
#define TULIP_KEY_RIGHT     0x110001
#define TULIP_KEY_UP        0x110002
#define TULIP_KEY_DOWN      0x110003
#define TULIP_KEY_PGUP      0x110004
#define TULIP_KEY_PGDN      0x110005
#define TULIP_KEY_HOME      0x110006
#define TULIP_KEY_END       0x110007
#define TULIP_KEY_BACKSPACE 0x110008
#define TULIP_KEY_DELETE    0x110009
#define TULIP_KEY_ENTER     0x11000a
#define TULIP_KEY_ESC       0x11000b

#define TULIP_MOD_SHIFT 1
#define TULIP_MOD_CTRL  2

typedef struct {
    uint32_t code;
    uint32_t mods;
} tulip_key_t;

/* ---- pads ----------------------------------------------------------
 * Four slots. Slot 0 is whatever "player one" is: a USB pad, a Qw/ST
 * Pad, the joystick module AND the keyboard, OR'd together. */
#define TULIP_PAD_UP     0x001
#define TULIP_PAD_DOWN   0x002
#define TULIP_PAD_LEFT   0x004
#define TULIP_PAD_RIGHT  0x008
#define TULIP_PAD_A      0x010
#define TULIP_PAD_B      0x020
#define TULIP_PAD_X      0x040
#define TULIP_PAD_Y      0x080
#define TULIP_PAD_L      0x100
#define TULIP_PAD_R      0x200
#define TULIP_PAD_START  0x400
#define TULIP_PAD_SELECT 0x800

typedef struct {
    uint32_t buttons;           /* TULIP_PAD_* */
    int32_t lx, ly, rx, ry;     /* sticks, -32767..32767, up negative */
} tulip_pad_t;

/* ---- your own samples -----------------------------------------------
 * What audio_write() and audio_read() below move: FRAMES, each a left
 * and a right int16_t, audio_rate() of them a second. ASK: it is 44100
 * on some Tulips and 48000 on others, and the same .tx runs on both.
 *
 * What you write is played by a pair of ordinary AMY oscillators,
 * TULIP_AUDIO_OSC (left) and the one after it (right), on a bus of their
 * own. So amy() can treat it like any other sound:
 *
 *     b->amy("v1000F800G1R3");         a low-pass on the left
 *     b->amy("v1001F800G1R3");         and on the right
 *     b->amy("y1M0.5,250,,0.5");       echo on that bus only
 *     b->amy("y1V0.5");                that bus's level
 *
 * The first write is what starts the pair, so send those after it. */
#define TULIP_AUDIO_OSC  1000
#define TULIP_AUDIO_BUS  1

/* ---- files and TULIP WORLD: what can go wrong ----------------------
 * Every one of those calls answers with one of these when it cannot do
 * what was asked, and with 0 or more when it can. */
#define TULIP_NOT_FOUND  (-1)   /* no such file */
#define TULIP_BAD_NAME   (-2)   /* not a name a program may use */
#define TULIP_FAILED     (-3)   /* the disk would not: full, or read only */
#define TULIP_PENDING    (-10)  /* the answer has not come yet: ask again */
#define TULIP_OFFLINE    (-11)  /* nobody there: no network, or no answer */
#define TULIP_SIGNED_OUT (-12)  /* writing needs an account: settings, World */
#define TULIP_REFUSED    (-13)  /* it said no; the console says why, after */

/* http_get() and http_post(): the server answered, and not with a 2xx.
 * TULIP_HTTP(404) is what "no such page" comes back as. */
#define TULIP_HTTP(status) (-1000 - (status))

/* ---- MIDI, CV and gate ----------------------------------------------
 * jacks() says what this Tulip has, as these bits. A desktop or a
 * browser has MIDI and no CV or gate. */
#define TULIP_MIDI_ALL   (-1)   /* midi_write(): out of every port */
#define TULIP_MIDI_TRS   0      /* the jack; the chosen port on a computer */
#define TULIP_MIDI_USB   1
#define TULIP_MIDI_BLE   3      /* Bluetooth, while something is connected */
#define TULIP_HAS_MIDI(port) (1 << (port))
#define TULIP_HAS_CV_OUT 0x100
#define TULIP_HAS_CV_IN  0x200
#define TULIP_HAS_GATE   0x400  /* in and out */

#define TULIP_NO_JACK    (-20)  /* this Tulip has not got one */
#define TULIP_NO_JACK_CV (-2147483647)  /* cv_in(), where -20 is a voltage */

typedef struct {
    int32_t n;                  /* bytes in the message: 1 to 3 */
    int32_t port;               /* TULIP_MIDI_* it came in on */
    uint32_t us;                /* when it came in, on micros()'s clock */
    uint8_t bytes[8];           /* the status byte first, always */
} tulip_midi_t;

typedef struct {
    int32_t on;                 /* the level now */
    uint32_t rises;             /* how many times it has gone high */
    uint32_t rise_us;           /* when it last did, on micros()'s clock */
    uint32_t edge_us;           /* ...and when it last changed at all */
} tulip_gate_t;

/* ---- touch --------------------------------------------------------- */
typedef struct {
    int32_t id;                 /* stable while the finger is down */
    int32_t x, y;               /* screen pixels */
} tulip_touch_t;

typedef struct tulip_bios {
    uint32_t version;           /* TULIP_BIOS_VERSION of the firmware */
    uint32_t size;              /* sizeof(tulip_bios_t) there */

    /* ---- video: one RGB565 buffer the size of the screen ----------
     * Row y starts `stride` BYTES after row y - 1; do not assume
     * width * 2. Nothing reaches the glass until present().
     *
     * `fb` CHANGES AT EVERY present(), and what the new one holds is
     * some older frame, not the one just shown: read b->fb again each
     * frame and draw all of it. (The panel has three buffers and the
     * program is handed them in turn, which is what makes a frame cost
     * no copy.) A program that keeps a pointer across present(), or
     * repaints only what moved, flickers between old frames. */
    uint16_t *fb;
    int32_t width, height, stride;

    /* Show `fb`, wait for the panel's next frame, and take in the
     * input that arrived meanwhile. Call it once a frame: it is also
     * how the machine's own housekeeping (the radio, MIDI, the way
     * out) gets its turn. */
    void (*present)(void);

    /* ---- input, as of the last present() -------------------------- */
    int32_t (*key)(tulip_key_t *out);              /* 1 while there are more */
    void (*pad)(int32_t slot, tulip_pad_t *out);
    int32_t (*touches)(tulip_touch_t *out, int32_t max);    /* how many */

    /* ---- sound: AMY ------------------------------------------------
     * A wire message, the same text amy.send() builds: "v0w0f440l1".
     * The program starts with a silent synth and every oscillator
     * free; whatever it leaves sounding is cleared when it exits. */
    void (*amy)(const char *wire);
    uint32_t (*amy_ms)(void);       /* AMY's clock, for scheduling */

    /* ---- time ------------------------------------------------------ */
    uint32_t (*millis)(void);
    uint32_t (*micros)(void);       /* wraps every 71 minutes */

    /* ---- memory: freed for the program when it exits ---------------- */
    void *(*alloc)(uint32_t bytes);
    void (*release)(void *p);

    /* ---- the way out ------------------------------------------------
     * should_exit() turns true when the person has asked to leave
     * (ctrl-Q). A program that ignores it is stopped anyway a moment
     * later. exit() does not return. */
    int32_t (*should_exit)(void);
    void (*exit)(int32_t code);

    /* A line on Tulip's console, seen after the program exits. */
    void (*log)(const char *line);

    /* ---- your own samples (0.2) -------------------------------------
     * None of the three waits. audio_write() queues up to `n` frames and
     * returns how many it took: fewer when the queue (8192 frames) is
     * full. audio_queued() is how many are still waiting to be heard,
     * which is both the delay before a new one sounds and how long you
     * may be away before there is a gap. Top it up every frame to more
     * than your slowest frame lasts; 2048 is about 45 ms.
     *
     * audio_read() gives up to `n` frames of the audio input, oldest
     * first, and returns how many there were. The first call starts the
     * listening and returns 0. Read all there is each frame: one that
     * falls about 160 ms behind loses the oldest. */
    int32_t (*audio_write)(const int16_t *frames, int32_t n);
    int32_t (*audio_read)(int16_t *frames, int32_t n);
    int32_t (*audio_queued)(void);
    int32_t (*audio_rate)(void);    /* frames a second, both ways */

    /* ---- files (0.3) ------------------------------------------------
     * A program has ONE FOLDER, named after it and beside it: game.tx
     * keeps its files in game/, on the card if that is where it is.
     * Names are relative to that ("save.dat", "levels/one.bin") and
     * cannot leave it. Put what the program loads there, and it finds
     * its saves there next time. The folder is made by the first write.
     *
     * These wait for the disk. A read is quick; a write can take longer
     * than a frame, so save between levels rather than in the middle.
     *
     *   file_size    how many bytes, or TULIP_NOT_FOUND
     *   file_read    up to `max` bytes from `offset` on; how many it got,
     *                0 at the end
     *   file_write   the whole file, replacing any there was. The old one
     *                is kept until the new one is safely written
     *   file_append  onto the end, making the file if need be
     *   file_list    the names in the folder, one a line; the length of
     *                the text, as poll() below counts it */
    int32_t (*file_size)(const char *name);
    int32_t (*file_read)(const char *name, void *out, int32_t max, int32_t offset);
    int32_t (*file_write)(const char *name, const void *data, int32_t n);
    int32_t (*file_append)(const char *name, const void *data, int32_t n);
    int32_t (*file_delete)(const char *name);
    int32_t (*file_list)(char *out, int32_t max);

    /* ---- TULIP WORLD (0.3) ------------------------------------------
     * The shared store every player's Tulip reads and writes, under this
     * program's own name (game.tx). It is a request to a server, so none
     * of these waits: the first three return a TICKET, and poll()
     * says TULIP_PENDING until its answer is in. Ask once a frame and
     * carry on drawing. Tulip makes the request; a program has no other
     * way onto the network.
     *
     *   high_scores  post `score` for the person signed in if it is their
     *                best, and fetch the table. The answer is a line a
     *                player, best first: "4200 brian\n". Zero or less
     *                only fetches, which needs no account. It is the table
     *                TULIP WORLD's leaderboard shows
     *   kv_get       a value, as JSON text; an empty answer if nobody has
     *                written it
     *   kv_set       write one, JSON text of up to 16 KB ("[1,2]", "7",
     *                "\"hi\""). The answer is empty
     *   poll         TULIP_PENDING, another error, or the length of the
     *                answer, which is put in `out` with a zero after it. A
     *                length of `max` or more means it did not all fit:
     *                ask again with a bigger one
     *   user         the name signed in, and its length: 0 for nobody */
    int32_t (*high_scores)(int32_t score);
    int32_t (*kv_get)(const char *key);
    int32_t (*kv_set)(const char *key, const char *json);
    int32_t (*poll)(int32_t ticket, char *out, int32_t max);
    int32_t (*user)(char *out, int32_t max);

    /* ---- the web (0.4) ----------------------------------------------
     * A page or a file from any server, http or https. Each returns a
     * TICKET, or a negative number at once if the request makes no
     * sense, and poll() above gives the answer: the bytes that came
     * back, up to 1 MB, whatever they are. (The zero poll() puts after
     * them is not counted.)
     *
     * Redirects are followed for http_get. `type` is the body's, such as
     * "application/json", or 0 for plain bytes. The console says which
     * sites a program talked to when it ends. In a browser the other
     * server has to allow it, as for any web page. */
    int32_t (*http_get)(const char *url);
    int32_t (*http_post)(const char *url, const char *type,
                         const void *data, int32_t n);

    /* ---- MIDI, CV and gate (0.5) ------------------------------------
     * None of these waits for a frame. Call them whenever you like, and
     * read the inputs as often as you need to.
     *
     *   midi_read   the next message that came in, 1; or 0 when there are
     *               no more. Whole messages, never running status. System
     *               exclusive does not arrive, and clock (0xF8) arrives
     *               over USB and in a browser but not on the TRS jack
     *   midi_write  one message or several, whole; how many bytes went,
     *               which stops short at anything that is not one. Notes
     *               still on when the program ends are turned off for it
     *   cv_out      `mv` millivolts, -10000 to 10000, on jack 0 or 1 (CV 1
     *               and CV 2)
     *   cv_in       the millivolts there now, or TULIP_NO_JACK_CV. Fresh
     *               about every 4 ms
     *   gate_out    high or low. Low again when the program ends
     *   gate_in     the level, and in `out` (or 0) the edges: counted and
     *               timed as they happen, so none is missed between looks
     *
     * `when` is 0 for now, or a moment on amy_ms()'s clock, which is hit
     * to about a millisecond and a half whatever the frame rate is. Book
     * a little ahead: up to 64 moments, CV and gate together. A gate and
     * a voltage for the same moment move in that order. */
    int32_t (*jacks)(void);
    int32_t (*midi_read)(tulip_midi_t *out);
    int32_t (*midi_write)(const uint8_t *bytes, int32_t n, int32_t port);
    int32_t (*cv_out)(int32_t jack, int32_t mv, uint32_t when);
    int32_t (*cv_in)(int32_t jack);
    int32_t (*gate_out)(int32_t on, uint32_t when);
    int32_t (*gate_in)(tulip_gate_t *out);
} tulip_bios_t;

/* ---- asking for a smaller screen ------------------------------------
 * Writing every pixel of the panel costs about 24 ms a frame on the
 * hardware. A program that says
 *
 *     TULIP_TX_SCALE(2);
 *
 * at file scope, once, is given a screen half the size each way and the
 * display hardware enlarges it: a quarter of the pixels to draw. `width`
 * and `height` are then the small screen's, and touches arrive in its
 * pixels. 1 to 8. It is a note in the .tx file's header, put there by
 * tools/mktx.py, so nobody has to remember it when starting the
 * program; `tulip.exclusive(name, scale=n)` still overrides it. A
 * program compiled INTO the firmware has no header and the line does
 * nothing there. */
#ifdef TULIP_TX
#define TULIP_TX_SCALE(n) \
    __asm__(".globl tulip_tx_scale\n.set tulip_tx_scale, " #n)
#else
#define TULIP_TX_SCALE(n) struct tulip_tx_scale_unused
#endif

/* What the firmware calls. */
typedef int (*tulip_main_t)(const tulip_bios_t *b);

#endif
