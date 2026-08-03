/* nes_host.c -- the platform layer nofrendo calls "osd", written for tulip5.
 *
 * It replaces the vendored tree's esp32/osd.c and esp32/video_audio.c, which
 * between them wanted an SD card, a FreeRTOS video task, an ILI9341 and an
 * Odroid gamepad. None of that exists here: tulip5 hands the emulator a ROM
 * already in memory, runs one frame per surfer frame from the host loop, and
 * takes the picture as RGB565 pixels written straight into an image surfer
 * composites.
 *
 * WHAT THIS FILE IS NOT: it is not a driver for any hardware, and it does not
 * know about MicroPython or about surfer. That keeps it testable from a plain
 * C harness with no VM and no window (tools/nes_harness.c), which is how the
 * emulator was brought up before a single line of binding existed.
 *
 * NO SOUND. The APU is still built and still clocked -- some carts take their
 * IRQ from it, so removing it would change emulation and not just silence --
 * but nothing drains it and osd_setsound throws the callback away. Sound is a
 * separate job: it means an AMY sink and a rate conversion from the NES's
 * ~1.79 MHz-derived output, and the ask here was 60 fps video.
 */

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <noftypes.h>
#include <bitmap.h>
#include <gui.h>
#include <log.h>
#include <nes.h>
#include <nes_pal.h>
#include <nesinput.h>
#include <nofrendo.h>
#include <osd.h>
#include <vid_drv.h>

#include "nes_host.h"

/* ---------------------------------------------------------------- state -- */

/* Where this frame's picture goes. Set by nes_host_frame() just before the
 * emulator runs, read by custom_blit() from inside it. A static rather than a
 * parameter because nofrendo's video driver is a fixed vtable with no user
 * pointer -- the same reason its own ports all keep a file-static surface. */
static uint16_t *out_pixels;
static int       out_stride_px;

/* NES palette index -> RGB565. Built once, when nofrendo hands us the palette.
 * 256 entries and not 64: the PPU's colour emphasis bits index above the 64
 * real colours, and nofrendo bakes those into the same table. */
static uint16_t pal565[256];

/* The "screen" nofrendo thinks it is drawing to. With custom_blit set,
 * vid_flush() never touches it -- it exists because vid_findmode() locks it
 * once and reads its dimensions for the log line. Allocated for real rather
 * than faked onto a one-byte dummy (which is what the ESP32 port did): a
 * line[] table pointing past its own buffer is the kind of thing that is fine
 * until somebody adds a clear(). */
static bitmap_t *screen_bmp;

static int snd_rate;               /* APU render rate; 0 = never render */
/* Emulated frames since the cart started. The console's speed is the whole
 * question this app exists to get right, and this is the only way to measure
 * it: divide by wall seconds and it must be ~60 whatever the host is doing. */
static uint32_t frames_done;
static const uint8_t *rom_bytes;   /* borrowed, not owned -- see nes_host.h */
static nes_t         *machine;
static bool           running;

/* Controller 1. nofrendo reads this through the pointer it was registered
 * with, so setting .data is the whole of "press a button". */
static nesinput_t joypad0 = { INP_JOYPAD0, 0 };

/* ------------------------------------------------------------ video drv -- */

static int  vd_init(int width, int height)  { (void)width; (void)height; return 0; }
static void vd_shutdown(void)               { }
static int  vd_set_mode(int w, int h)       { (void)w; (void)h; return 0; }

/* A no-op clear is what keeps screen_bmp write-only-in-theory: vid_findmode
 * calls bmp_clear() on it only when the driver offers no clear of its own. */
static void vd_clear(uint8 color)           { (void)color; }

static bitmap_t *vd_lock_write(void)        { return screen_bmp; }

static void vd_set_palette(rgb_t *pal)
{
    for (int i = 0; i < 256; i++) {
        /* Native RGB565, NOT byte-swapped. The ESP32 port swapped here
         * because its ILI9341 takes big-endian pixels off SPI; surfer's
         * framebuffer is host-order RGB565 (surfer.h, SURF_FMT_RGB565), so a
         * swap here would come out as a blue-for-red picture. */
        pal565[i] = (uint16_t)(((pal[i].r >> 3) << 11) |
                               ((pal[i].g >> 2) <<  5) |
                                (pal[i].b >> 3));
    }
}

/* The one per-pixel loop in the whole path, and it is unavoidable: the PPU
 * renders palette INDICES and a compositor blits COLOURS, so somebody has to
 * walk 57k pixels. It is here rather than in surfer deliberately -- surfer's
 * rule is no per-pixel loops in ITS frame path, and this is the emulator's
 * output stage, the same shape as a video decoder writing into a surface.
 *
 * num_dirties is ignored: nofrendo only ever reports whole-frame dirt for a
 * driver like this one, and a NES frame is 57k pixels either way. */
static void vd_custom_blit(bitmap_t *bmp, int num_dirties, rect_t *dirty_rects)
{
    (void)num_dirties;
    (void)dirty_rects;

    if (!out_pixels || !bmp)
        return;

    const int w = bmp->width  < NES_HOST_W ? bmp->width  : NES_HOST_W;
    const int h = bmp->height < NES_HOST_H ? bmp->height : NES_HOST_H;

    for (int y = 0; y < h; y++) {
        const uint8_t *src = (const uint8_t *)bmp->line[y];
        uint16_t      *dst = out_pixels + (size_t)y * out_stride_px;
        for (int x = 0; x < w; x++)
            dst[x] = pal565[src[x]];
    }
}

static viddriver_t tulip_driver = {
    "tulip5/surfer",  /* name */
    vd_init,          /* init */
    vd_shutdown,      /* shutdown */
    vd_set_mode,      /* set_mode */
    vd_set_palette,   /* set_palette */
    vd_clear,         /* clear */
    vd_lock_write,    /* lock_write */
    NULL,             /* free_write -- screen_bmp outlives every frame */
    vd_custom_blit,   /* custom_blit */
    false             /* invalidate */
};

/* ------------------------------------------------------------- osd hooks -- */

void osd_getvideoinfo(vidinfo_t *info)
{
    info->default_width  = NES_HOST_W;
    info->default_height = NES_HOST_H;
    info->driver         = &tulip_driver;
}

void osd_getsoundinfo(sndinfo_t *info)
{
    /* AMY's own rate when there is one, so nothing resamples. Still answered
     * when the caller asked for silence: nes_create() sizes the APU from this
     * and a zero rate divides by zero inside apu_create. */
    info->sample_rate = snd_rate ? snd_rate : 22050;
    info->bps         = 16;   /* signed 16-bit mono, per apu_process */
}

/* nofrendo hands us the APU's render function here, once per cart. Keeping it
 * is the whole of "sound": apu_process(buf, n) renders n samples of whatever
 * the last emulated frame left the APU in. */
static void (*apu_render)(void *buffer, int size);

void osd_setsound(void (*playfunc)(void *buffer, int size))
{
    apu_render = playfunc;
}

int nes_host_audio(int16_t *dst, int n)
{
    if (!running || !apu_render || !snd_rate || n <= 0)
        return 0;
    apu_render(dst, n);   /* signed 16-bit mono; sample_bits below says so */
    return n;
}

int nes_host_audio_frame_samples(void)
{
    /* NES_REFRESH_RATE, not 60: the console is 60.0988 Hz and nofrendo's own
     * constant is what the APU was created with. */
    return snd_rate ? snd_rate / NES_REFRESH_RATE : 0;
}

/* nofrendo's ROM source. The ESP32 port rewrote nes_rom.c to point its PRG and
 * CHR banks into whatever this returns instead of fread()ing them, which is
 * why the caller's buffer has to outlive the cart. */
char *osd_getromdata(void)
{
    return (char *)rom_bytes;
}

int  osd_init(void)      { return 0; }
void osd_shutdown(void)  { }

/* Input is PUSHED here (nes_host_pad) rather than pulled, because the keys
 * belong to whatever app is on screen and only tulip5 knows which that is --
 * the same rule the key queue follows everywhere else in this repo. */
void osd_getinput(void)  { }
void osd_getmouse(int *x, int *y, int *button)
{
    if (x) *x = 0;
    if (y) *y = 0;
    if (button) *button = 0;
}

/* nofrendo's frame pacing came from a periodic timer incrementing
 * nofrendo_ticks. The host paces us now (one nes_host_frame per surfer frame),
 * so there is no timer to install and nothing reads the counter. */
volatile int nofrendo_ticks = 0;
int osd_installtimer(int frequency, void *func, int funcsize,
                     void *counter, int countersize)
{
    (void)frequency; (void)func; (void)funcsize;
    (void)counter; (void)countersize;
    return 0;
}

void osd_fullname(char *fullname, const char *shortname)
{
    strncpy(fullname, shortname, PATH_MAX - 1);
    fullname[PATH_MAX - 1] = '\0';
}

char *osd_newextension(char *string, char *ext) { (void)ext; return string; }
int   osd_makesnapname(char *filename, int len) { (void)filename; (void)len; return -1; }

int osd_main(int argc, char *argv[]) { (void)argc; (void)argv; return 0; }

/* ------------------------------------------------------------- the stubs -- */
/* Four of the vendored tree's files are not in tulip5's build, and what the
 * files we DO build still expect from them lives here:
 *
 *   nofrendo.c        owns main() and a cart-swapping loop we replaced
 *   gui.c             draws a debug GUI into the emulator's own bitmap
 *   event.c           a key-to-action table for a keyboard we do not have;
 *                     it is the only caller of the gui_toggle* family and of
 *                     the save-state slots, so dropping it drops those too
 *   nesstate.c        SNSS save states, straight onto an Odroid SD card
 *   libsnss/libsnss.c the file format underneath nesstate.c
 *
 * Save states are the one real feature lost here, and they are lost because
 * the vendored implementation is an SD-card path and a display lock rather
 * than anything about the NES. Doing them properly on tulip5 means writing
 * through appdata (python/appdata.py), which is its own job. */

/* Was in esp32/video_audio.c. nes.c reads it once, in nes_emulate_start: true
 * means a cart starts from a console reset rather than from a restored state.
 * With no save states there is nothing else it could be. */
bool forceConsoleReset = true;

/* Was in nesstate.c, which loaded battery-backed cart RAM off the SD card.
 * Carts that save (Zelda, Metroid) start with a blank save file instead of
 * finding one -- they do not misbehave, they just have no saves yet. */
void load_sram(void) { }
void save_sram(void) { }

void gui_sendmsg(int color, char *format, ...)
{
    /* Worth having rather than dropping: this is how nofrendo reports an
     * unsupported mapper, and that is the commonest reason a ROM will not
     * start. It goes to stdout, which on tulip5 is the serial console. */
    va_list ap;
    (void)color;
    va_start(ap, format);
    vprintf(format, ap);
    va_end(ap);
    printf("\n");
}

/* Verbatim from gui.c, and it is NOT dead code even with the GUI gone:
 * nes_ppu.c copies it into curpal[192..205] every time it rebuilds the
 * palette, so leaving it out is a link error and zeroing it would put
 * fourteen blacks where the top of the palette should be. The NES itself only
 * reaches 0..191 (64 colours x colour emphasis), so nothing on screen depends
 * on these -- but an overlay drawn into the emulator's own bitmap would. */
rgb_t gui_pal[GUI_TOTALCOLORS] =
{
   { 0x00, 0x00, 0x00 }, /* black      */
   { 0x3F, 0x3F, 0x3F }, /* dark gray  */
   { 0x7F, 0x7F, 0x7F }, /* gray       */
   { 0xBF, 0xBF, 0xBF }, /* light gray */
   { 0xFF, 0xFF, 0xFF }, /* white      */
   { 0xFF, 0x00, 0x00 }, /* red        */
   { 0x00, 0xFF, 0x00 }, /* green      */
   { 0x00, 0x00, 0xFF }, /* blue       */
   { 0xFF, 0xFF, 0x00 }, /* yellow     */
   { 0xFF, 0xAF, 0x00 }, /* orange     */
   { 0xFF, 0x00, 0xFF }, /* purple     */
   { 0x3F, 0x7F, 0x7F }, /* teal       */
   { 0x00, 0x2A, 0x00 }, /* dk. green  */
   { 0x00, 0x00, 0x3F }  /* dark blue  */
};

void gui_setrefresh(int frequency) { (void)frequency; }
void gui_frame(bool draw)          { (void)draw; }
int  gui_init(void)                { return 0; }
void gui_shutdown(void)            { }
void gui_tick(int ticks)           { (void)ticks; }

void main_insert(const char *filename, system_t type) { (void)filename; (void)type; }
void main_eject(void) { }
void main_quit(void)  { running = false; }

/* --------------------------------------------------------------- the API -- */

const char *nes_host_start(const uint8_t *rom, size_t len, int sample_rate)
{
    snd_rate = sample_rate > 0 ? sample_rate : 0;
    frames_done = 0;
    if (running)
        nes_host_stop();

    if (!rom || len < 16)
        return "not a ROM (too short)";
    if (memcmp(rom, "NES\x1a", 4) != 0)
        return "not an iNES ROM (bad magic)";

    rom_bytes = rom;

    if (log_init())
        return "log_init failed";

    if (!screen_bmp) {
        screen_bmp = bmp_create(NES_HOST_W, NES_HOST_H, 0);
        if (!screen_bmp)
            return "out of memory (screen)";
    }

    /* What nofrendo.c's main_loop + internal_insert did, minus the cart-swap
     * loop and the GUI. Order matters: vid_init has to have run before
     * nes_insertcart, because inserting a cart sets the palette. */
    if (vid_init(NES_HOST_W, NES_HOST_H, &tulip_driver))
        return "video init failed";

    machine = nes_create();
    if (!machine)
        return "out of memory (nes_create)";

    /* The filename is only ever used for messages and for the .sav name; the
     * bytes come from osd_getromdata(). */
    if (nes_insertcart("rom.nes", machine)) {
        nes_destroy(&machine);
        return "could not load ROM (unsupported mapper?)";
    }

    vid_setmode(NES_HOST_W, NES_HOST_H);

    input_register(&joypad0);

    running = true;
    nes_emulate_start();
    return NULL;
}

void nes_host_stop(void)
{
    if (machine)
        nes_destroy(&machine);
    machine    = NULL;
    running    = false;
    rom_bytes  = NULL;
    out_pixels = NULL;
    apu_render = NULL;   /* it points into the context nes_destroy just freed */
}

int nes_host_running(void) { return running ? 1 : 0; }
uint32_t nes_host_frames(void) { return frames_done; }

int nes_host_frame(uint16_t *dst, int stride_bytes)
{
    if (!running)
        return false;

    out_pixels    = dst;
    out_stride_px = stride_bytes / 2;   /* RGB565: two bytes a pixel */

    /* dst == NULL is a CATCH-UP frame: advance the console but do not draw.
     * nofrendo's own draw_flag skips the PPU's pixel work as well as the
     * blit, so a caught-up frame costs a fraction of a shown one -- which is
     * what makes running two in a video frame affordable when the host is
     * slower than the NES. */
    bool alive = dst ? nes_emulate_frame() : nes_emulate_frame_nodraw();
    if (alive)
        frames_done++;

    out_pixels = NULL;                  /* nothing may blit outside a frame */

    if (!alive)
        running = false;
    return alive;
}

void nes_host_pad(uint32_t bits)
{
    joypad0.data = (int)(bits & 0xff);
}

void nes_host_reset(void)
{
    if (running)
        nes_reset(SOFT_RESET);
}
