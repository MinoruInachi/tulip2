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
#define TULIP_BIOS_MINOR 2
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
