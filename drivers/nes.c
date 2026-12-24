/* nes.c -- `c_nes`, the MicroPython surface over nofrendo.
 *
 * The split is deliberate and matches how c_amy sits over AMY: drivers/nes_host.c
 * is the emulator with no VM in it (and is brought up by a plain C harness,
 * tools/nes_harness.c), and this file is the only place that knows about
 * MicroPython or about surfer.
 *
 * The API is six calls, and the shape of it is the app model's:
 *
 *     c_nes.start(rom_bytes)      load a cart
 *     c_nes.frame(image)          run ONE frame into a surfer Image
 *     c_nes.pad(bits)             latch controller 1
 *     c_nes.reset()  .stop()  .running()
 *
 * `frame` runs one NES frame per call and RETURNS, because tulip2's host owns
 * the loop -- an app that sat in its own while() is an app nothing else can
 * run beside (CLAUDE.md, "The host owns the loop"). One call per surfer frame
 * is also what makes the 60 fps lock the app's business: the NES's own frame
 * rate is 60.0988 Hz and the panel's is 60.4, so nothing here tries to be
 * clever about time. Sixty calls, sixty frames.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#ifdef ESP_PLATFORM
#include "esp_heap_caps.h"     /* the ROM wants internal SRAM; see c_nes_start */
#endif

#include "py/obj.h"
#include "py/mphal.h"
#include "py/runtime.h"

#include "surfer.h"
#include "nes_host.h"
/* the APU into AMY as an AUDIO_EXT oscillator; the two-clocks problem and
 * the ring that solves it are all in here */
#include "nes_audio.h"

/* A microsecond clock for the no-audio path. mp_hal_ticks_us() is
 * MicroPython's own and exists on every port we build. */
/* ...and where its big buffers come from (nofrendo_compat.h) */
extern void *(*nofrendo_calloc)(size_t n, int hot);
static void *nes_calloc(size_t n, int hot)
{
    return hot ? tulip_hot_calloc(n) : tulip_ext_calloc(n);
}

static uint32_t nes_now_us(void) { return (uint32_t)mp_hal_ticks_us(); }

/* Profiling accumulators for the two phases that live on THIS side of the
 * boundary; nes_host.c times the three on its own (see nes_host.h). */
static uint32_t prof_produce, prof_flush;

/* ---- where the picture goes ----
 *
 * A surfer Image, reached through its PUBLIC surface: the buffer protocol for
 * the pixels, .stride/.w/.h/.format to describe them, .flush() to publish
 * them. Nothing here knows how surfer lays its Image object out.
 *
 * That is duck-typed on purpose rather than checked against
 * surfer_image_type. Anything exposing those five names is a valid target --
 * a test harness handing us a bytearray-backed stand-in, say -- and the
 * checks below are about the only things that would actually corrupt memory.
 *
 * STRIDE, NOT w*2. On the P4 an image allocation is 64-byte aligned in both
 * directions, so 256 pixels of RGB565 are 512 bytes of picture inside a
 * 512-byte stride today and would sit inside a wider one the moment the
 * width changed. Assuming w*2 works on a desktop and shears on the panel. */
typedef struct {
    uint16_t *px;
    int       stride;   /* BYTES per row */
} nes_target;

static int attr_int(mp_obj_t o, qstr name)
{
    return mp_obj_get_int(mp_load_attr(o, name));
}

static nes_target image_arg(mp_obj_t o)
{
    mp_buffer_info_t buf;
    mp_get_buffer_raise(o, &buf, MP_BUFFER_WRITE);

    if (attr_int(o, MP_QSTR_format) != SURF_FMT_RGB565)
        mp_raise_ValueError(MP_ERROR_TEXT("nes needs an RGB565 image"));
    if (attr_int(o, MP_QSTR_w) < NES_HOST_W ||
        attr_int(o, MP_QSTR_h) < NES_HOST_H)
        mp_raise_ValueError(MP_ERROR_TEXT("image smaller than 256x224"));

    nes_target t = { (uint16_t *)buf.buf, attr_int(o, MP_QSTR_stride) };

    /* The emulator writes NES_HOST_H rows at this stride; anything less
     * behind the pointer is a buffer overrun, so check rather than trust the
     * attributes to agree with the buffer. */
    if (t.stride < NES_HOST_W * 2 ||
        buf.len < (size_t)t.stride * NES_HOST_H)
        mp_raise_ValueError(MP_ERROR_TEXT("image buffer too small"));
    return t;
}

/* ---- the cart ----
 *
 * Our own copy, not the caller's bytes. nofrendo does not copy a ROM: it points
 * its PRG and CHR banks straight into the buffer osd_getromdata() returns and
 * reads them for the life of the cart. A MicroPython bytes object is on the GC
 * heap, and the app that read the file is entitled to drop its reference the
 * moment start() comes back. */
static uint8_t *rom_copy;

/* c_nes.start(rom_bytes, audio=True, tv=TV_AUTO)
 *
 * The APU is created at AMY's OWN sample rate so nothing resamples: nofrendo
 * renders at whatever rate it is told. audio=False still clocks the APU --
 * some carts take their IRQ from it, so switching it off would change
 * emulation and not merely silence it -- and simply never reads it out.
 *
 * tv is TV_AUTO / TV_NTSC / TV_PAL: which console the cart was made for,
 * which is a fact about the CART the header mostly fails to record -- see
 * nes_host.h. The app owns remembering the answer per ROM. */
static mp_obj_t c_nes_start(size_t n_args, const mp_obj_t *args)
{
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_READ);
    bool audio = n_args < 2 || mp_obj_is_true(args[1]);
    int  tv    = n_args < 3 ? NES_TV_AUTO : mp_obj_get_int(args[2]);

    /* Lend the platform-free layer a clock, so its phases can time
     * themselves (nes_host.h). Installed rather than called, because that
     * file must keep building with no MicroPython in tools/nes_harness.c. */
    nes_host_clock_us = nes_now_us;
    nofrendo_calloc = nes_calloc;

    nes_host_stop();
    nes_aud_stop();
    if (rom_copy) { free(rom_copy); rom_copy = NULL; }

    /* INTERNAL SRAM FIRST, and it is worth asking for: the ESP32 port
     * points nofrendo's PRG and CHR banks straight INTO this copy rather
     * than reading through them, so the 6502 fetches every instruction
     * and the PPU every tile from here. malloc() would put anything over
     * IDF's 16 KB threshold in PSRAM.
     *
     * FALLING BACK IS NOT OPTIONAL. SMB is 40 KB, but carts run past
     * 512 KB and internal SRAM is 768 KB with a machine already living
     * in it -- so a big cart takes the external heap and simply runs at
     * the old speed, rather than failing to load. */
#ifdef ESP_PLATFORM
    rom_copy = heap_caps_malloc(buf.len, MALLOC_CAP_INTERNAL | MALLOC_CAP_8BIT);
    if (!rom_copy)
        rom_copy = malloc(buf.len);
#else
    rom_copy = malloc(buf.len);
#endif
    if (!rom_copy)
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for ROM"));
    memcpy(rom_copy, buf.buf, buf.len);

    const char *err = nes_host_start(rom_copy, buf.len,
                                     audio ? AMY_SAMPLE_RATE : 0, tv);
    if (err) {
        nes_host_stop();     /* it may have got as far as its buffers */
        free(rom_copy);
        rom_copy = NULL;
        mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("%s"), err);
    }
    if (audio && !nes_aud_start()) {
        nes_host_stop();
        free(rom_copy);
        rom_copy = NULL;
        mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("no room for NES audio"));
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_nes_start_obj, 1, 3, c_nes_start);

/* c_nes.apu_state() -- the four tone channels, resolved, as a 12-tuple:
 *
 *   (p0_hz, p0_vol, p0_duty16,  p1_hz, p1_vol, p1_duty16,
 *    tri_hz, tri_vol,  noise_hz, noise_vol, noise_short,  dmc_on)
 *
 * Everything the render path would apply -- envelope, sweep, length and
 * linear counters -- is already applied: a silent channel is vol 0, no
 * further interpretation needed. Hz are on the cart's own CPU clock (so a
 * PAL cart's pitches are PAL). duty16 is the high part of the 16-step cycle
 * (2, 4, 8, 12). This is what the app's "AMY simulation" voices; the
 * emulator stays the sequencer and AMY replaces only the DAC. */
static mp_obj_t c_nes_apu_state(void)
{
    nes_apu_view v;
    nes_host_apu_view(&v);

    mp_obj_t t[12] = {
        mp_obj_new_float((mp_float_t)v.pulse_hz[0]),
        MP_OBJ_NEW_SMALL_INT(v.pulse_vol[0]),
        MP_OBJ_NEW_SMALL_INT(v.pulse_duty16[0]),
        mp_obj_new_float((mp_float_t)v.pulse_hz[1]),
        MP_OBJ_NEW_SMALL_INT(v.pulse_vol[1]),
        MP_OBJ_NEW_SMALL_INT(v.pulse_duty16[1]),
        mp_obj_new_float((mp_float_t)v.tri_hz),
        MP_OBJ_NEW_SMALL_INT(v.tri_vol),
        mp_obj_new_float((mp_float_t)v.noise_hz),
        MP_OBJ_NEW_SMALL_INT(v.noise_vol),
        MP_OBJ_NEW_SMALL_INT(v.noise_short),
        MP_OBJ_NEW_SMALL_INT(v.dmc_on),
    };
    return mp_obj_new_tuple(12, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_apu_state_obj, c_nes_apu_state);

/* The console's frame rate (60.0988 or 50.0070) and which it is. What the
 * status line shows and what a speed test asserts against -- never 60. */
static mp_obj_t c_nes_fps(void)
{
    return mp_obj_new_float(nes_host_fps());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_fps_obj, c_nes_fps);

static mp_obj_t c_nes_is_pal(void)
{
    return mp_obj_new_bool(nes_host_is_pal());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_is_pal_obj, c_nes_is_pal);

static mp_obj_t c_nes_stop(void)
{
    nes_aud_stop();
    nes_host_stop();
    if (rom_copy) { free(rom_copy); rom_copy = NULL; }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_stop_obj, c_nes_stop);

static mp_obj_t c_nes_running(void)
{
    return mp_obj_new_bool(nes_host_running());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_running_obj, c_nes_running);

/* Run one frame straight into the image's pixels. False once the cart has
 * powered itself off -- the app quits on that rather than showing a frozen
 * picture forever.
 *
 * FLUSHING IS OURS, damaging is the caller's, and the split is not arbitrary.
 * We are the thing that wrote the pixels, so publishing them is our job and a
 * caller cannot forget it -- which matters because forgetting is invisible
 * everywhere except on the panel, where the PPA reads physical memory and the
 * CPU's writes are still in cache. The sprite, on the other hand, belongs to
 * the app: damage() takes a NODE, and holding a node reference here just to
 * call it would be this module knowing about the scene graph for no reason. */
static mp_obj_t c_nes_frame(mp_obj_t img_in)
{
    nes_target t = image_arg(img_in);

    /* HOW MANY NES FRAMES, not one. The console's speed must not be a
     * property of the display: one frame per call is right only when the host
     * happens to run at exactly 60 Hz, and is half speed at 30 and double at
     * 120. The count comes from AMY's clock when there is sound (which also
     * keeps the pitch exactly right -- see nes_audio.h) and from the wall
     * otherwise -- including when the audio device stalls mid-session, which
     * frames_due detects and hands to the wall itself.
     *
     * Only the LAST frame draws. The others pass NULL, which runs the console
     * without the PPU's pixel work, so catching up is cheap and nobody sees a
     * frame that was going to be overwritten anyway. */
    int n = nes_aud_frames_due(nes_now_us());
    bool alive = true;
    for (int i = 0; i < n && alive; i++)
        alive = nes_host_frame(i == n - 1 ? t.px : NULL, t.stride);

    uint32_t t0 = nes_now_us();
    if (alive && n > 0)
        nes_aud_produce(n);
    prof_produce += nes_now_us() - t0;

    t0 = nes_now_us();
    mp_obj_t m[2];
    mp_load_method(img_in, MP_QSTR_flush, m);
    mp_call_method_n_kw(0, 0, m);
    prof_flush += nes_now_us() - t0;

    return mp_obj_new_bool(alive);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_nes_frame_obj, c_nes_frame);

static mp_obj_t c_nes_pad(mp_obj_t bits_in)
{
    nes_host_pad((uint32_t)mp_obj_get_int(bits_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_nes_pad_obj, c_nes_pad);

static mp_obj_t c_nes_reset(void)
{
    nes_host_reset();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_reset_obj, c_nes_reset);

/* Samples waiting to be played -- the only way to see the clock reconciliation
 * without an oscilloscope. Pinned at 0 is underrun (frames are not arriving);
 * near the ring size is overrun.
 *
 * READ IT AS A SAWTOOTH, not a setpoint. A frame's worth goes in at once and
 * this can only be called from Python between frames, so what you see is
 * always just after a top-up -- roughly 750..1500 against a target of 768 is
 * the healthy picture. nes_audio.h has the long version. */
static mp_obj_t c_nes_audio_level(void)
{
    return MP_OBJ_NEW_SMALL_INT(nes_aud_level());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_audio_level_obj, c_nes_audio_level);

/* c_nes.audio_osc(n) -- ARM direct audio (any n >= 0) or disarm it (-1).
 * It used to carry a machine-wide oscillator number, but synth.py no
 * longer hands raw osc numbers out; the web render hook recognises the
 * direct-audio oscillator by its AUDIO_EXT0 wave instead (nes_audio.h).
 *
 * Only the WEB path reads the latch (the render hook is per-oscillator;
 * see nes_audio.h), but the call exists on every target so the app has
 * one thing to call and the platforms cannot drift. Returns whether that
 * path is armed, which is the only way a test can see it from Python. */
/* c_nes.audio_taken() -- samples the CONSUMER has taken, free-running.
 *
 * The only honest "is direct audio actually playing" from Python, and it
 * exists because the obvious proxies do not work: the ring LEVEL sits
 * around the target whether or not anything is draining it (the control
 * loop stops producing when it looks full), so a healthy reading and a
 * dead consumer are the same number. This one is monotonic and only the
 * consumer moves it -- if it advances, blocks are reaching the mixer. */
static mp_obj_t c_nes_audio_taken(void)
{
    return mp_obj_new_int_from_uint(nes_aud_r);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_audio_taken_obj, c_nes_audio_taken);

/* c_nes.apu_rendered() -- samples the APU has been asked to render, ever.
 *
 * The PRODUCER's twin of audio_taken above, and the same argument for
 * existing: the render is what clocks the APU's envelopes, sweeps and
 * length counters, so this is the only way Python can ask whether the
 * emulator's sound is running at all. Frozen while frames() climbs is a
 * game playing on over a stuck chord -- what a full ring used to cause on
 * web, where nothing drains it in AMY-simulation mode. */
static mp_obj_t c_nes_apu_rendered(void)
{
    return mp_obj_new_int_from_uint(nes_host_apu_samples());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_apu_rendered_obj, c_nes_apu_rendered);

static mp_obj_t c_nes_audio_osc(mp_obj_t osc_in)
{
    nes_aud_set_osc(mp_obj_get_int(osc_in));
#ifdef __EMSCRIPTEN__
    return mp_obj_new_bool(
        amy_global.config.amy_external_render_hook == nes_aud_render);
#else
    return mp_obj_new_bool(
        amy_global.config.amy_external_block_done_hook == nes_aud_block_done);
#endif
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_nes_audio_osc_obj, c_nes_audio_osc);

/* Emulated frames since start. frames/elapsed must be ~60 whatever the host
 * runs at -- that is the whole contract, and the only way to check it. */
static mp_obj_t c_nes_frames(void)
{
    return mp_obj_new_int_from_uint(nes_host_frames());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_frames_obj, c_nes_frames);

/* c_nes.profile() -> (emu, blit, apu, produce, flush) microseconds since the
 * last call, and ZEROED by it.
 *
 * "the emulator costs 7.9 ms" is four things at once, and which one it is
 * decides what there is to do about it: `emu` is the whole of
 * nes_emulate_frame, `blit` the palette->RGB565 walk inside it (so the
 * PPU's own share is emu - blit), `apu` the audio render, `produce` the
 * ring copy around it, `flush` publishing the image's pixels. */
static mp_obj_t c_nes_profile(void)
{
    uint32_t emu = 0, blit = 0, apu = 0;
    nes_host_profile(&emu, &blit, &apu);
    mp_obj_t t[5] = {
        mp_obj_new_int_from_uint(emu),
        mp_obj_new_int_from_uint(blit),
        mp_obj_new_int_from_uint(apu),
        mp_obj_new_int_from_uint(prof_produce),
        mp_obj_new_int_from_uint(prof_flush),
    };
    prof_produce = prof_flush = 0;
    return mp_obj_new_tuple(5, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_nes_profile_obj, c_nes_profile);

static const mp_rom_map_elem_t c_nes_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR_frames), MP_ROM_PTR(&c_nes_frames_obj)},
    {MP_ROM_QSTR(MP_QSTR_profile), MP_ROM_PTR(&c_nes_profile_obj)},
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_nes)},
    {MP_ROM_QSTR(MP_QSTR_start),    MP_ROM_PTR(&c_nes_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_stop),     MP_ROM_PTR(&c_nes_stop_obj)},
    {MP_ROM_QSTR(MP_QSTR_running),  MP_ROM_PTR(&c_nes_running_obj)},
    {MP_ROM_QSTR(MP_QSTR_frame),    MP_ROM_PTR(&c_nes_frame_obj)},
    {MP_ROM_QSTR(MP_QSTR_pad),      MP_ROM_PTR(&c_nes_pad_obj)},
    {MP_ROM_QSTR(MP_QSTR_reset),    MP_ROM_PTR(&c_nes_reset_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_level), MP_ROM_PTR(&c_nes_audio_level_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_osc), MP_ROM_PTR(&c_nes_audio_osc_obj)},
    {MP_ROM_QSTR(MP_QSTR_apu_rendered), MP_ROM_PTR(&c_nes_apu_rendered_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_taken), MP_ROM_PTR(&c_nes_audio_taken_obj)},

    {MP_ROM_QSTR(MP_QSTR_fps),    MP_ROM_PTR(&c_nes_fps_obj)},
    {MP_ROM_QSTR(MP_QSTR_is_pal), MP_ROM_PTR(&c_nes_is_pal_obj)},
    {MP_ROM_QSTR(MP_QSTR_apu_state), MP_ROM_PTR(&c_nes_apu_state_obj)},

    /* Which console the cart was made for -- start()'s tv argument. */
    {MP_ROM_QSTR(MP_QSTR_TV_AUTO), MP_ROM_INT(NES_TV_AUTO)},
    {MP_ROM_QSTR(MP_QSTR_TV_NTSC), MP_ROM_INT(NES_TV_NTSC)},
    {MP_ROM_QSTR(MP_QSTR_TV_PAL),  MP_ROM_INT(NES_TV_PAL)},

    /* The picture's size, so the app never writes 256 or 224 down. */
    {MP_ROM_QSTR(MP_QSTR_W), MP_ROM_INT(NES_HOST_W)},
    {MP_ROM_QSTR(MP_QSTR_H), MP_ROM_INT(NES_HOST_H)},

    /* Controller bits, named rather than numbered at the call site. */
    {MP_ROM_QSTR(MP_QSTR_A),      MP_ROM_INT(NES_PAD_A)},
    {MP_ROM_QSTR(MP_QSTR_B),      MP_ROM_INT(NES_PAD_B)},
    {MP_ROM_QSTR(MP_QSTR_SELECT), MP_ROM_INT(NES_PAD_SELECT)},
    {MP_ROM_QSTR(MP_QSTR_START),  MP_ROM_INT(NES_PAD_START)},
    {MP_ROM_QSTR(MP_QSTR_UP),     MP_ROM_INT(NES_PAD_UP)},
    {MP_ROM_QSTR(MP_QSTR_DOWN),   MP_ROM_INT(NES_PAD_DOWN)},
    {MP_ROM_QSTR(MP_QSTR_LEFT),   MP_ROM_INT(NES_PAD_LEFT)},
    {MP_ROM_QSTR(MP_QSTR_RIGHT),  MP_ROM_INT(NES_PAD_RIGHT)},
};
static MP_DEFINE_CONST_DICT(c_nes_module_globals, c_nes_globals_table);

const mp_obj_module_t c_nes_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_nes_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_nes, c_nes_module);
