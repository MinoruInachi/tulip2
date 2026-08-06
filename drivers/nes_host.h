/* nes_host.h -- nofrendo, with the host owning the loop.
 *
 * The surface drivers/nes.c (the c_nes MicroPython module) drives. Nothing in
 * here knows about MicroPython or about surfer; it takes a ROM in memory and
 * writes RGB565 into a buffer somebody else owns, which is what makes it
 * testable from a plain C harness (tools/nes_harness.c) with no VM and no
 * window.
 */
#ifndef TULIP_NES_HOST_H
#define TULIP_NES_HOST_H

#include <stddef.h>
#include <stdint.h>

/* int, not bool, for every yes/no below -- deliberately. nofrendo predates
 * <stdbool.h> and rolls its own `typedef enum { false, true } bool` in
 * noftypes.h, so a header included on BOTH sides of that boundary (nes_host.c
 * sees nofrendo's, drivers/nes.c sees MicroPython's) cannot name `bool`
 * without one of the two failing to compile. int is the portable answer and
 * costs nothing at a C API edge. */

/* The NES draws 256x240 but shows 256x224 -- nofrendo crops eight scanlines
 * top and bottom, which is what a CRT's overscan ate and what every cart is
 * composed for. This is the size of the picture, and so the size of the image
 * the app makes. */
#define NES_HOST_W 256
#define NES_HOST_H 224

/* Controller bits, straight from nesinput.h so the app can name them without
 * pulling nofrendo's headers into the module. */
#define NES_PAD_A      0x01
#define NES_PAD_B      0x02
#define NES_PAD_SELECT 0x04
#define NES_PAD_START  0x08
#define NES_PAD_UP     0x10
#define NES_PAD_DOWN   0x20
#define NES_PAD_LEFT   0x40
#define NES_PAD_RIGHT  0x80

/* Which console the cart was made for. AUTO reads the header -- NES 2.0's
 * timing byte, or iNES byte 9 -- and falls back to NTSC, because that is
 * what the header usually says regardless of the truth: the byte is optional
 * and the bulk of circulating dumps zero it. (The SMB (Europe) that prompted
 * all this is a zeroed header on a PAL game.) Hence the explicit overrides,
 * which the app puts on a key. */
#define NES_TV_AUTO 0
#define NES_TV_NTSC 1
#define NES_TV_PAL  2

/* Start a cart. `rom` is the whole .nes file and MUST stay alive and unmoved
 * until nes_host_stop(): nofrendo does not copy it, it points its PRG and CHR
 * banks straight into these bytes (nes_rom.c's rom_loadrom, which the ESP32
 * port rewrote from fread into pointer arithmetic). Returns NULL on success,
 * else a static string saying what was wrong. */
/* sample_rate is the APU's, and the caller passes AMY's own so nothing has to
 * resample: nofrendo's APU renders at whatever rate it is created with. 0 asks
 * for a silent machine (the harness), which still CLOCKS the APU -- some carts
 * take their IRQ from it -- and simply never renders any of it. */
const char *nes_host_start(const uint8_t *rom, size_t len, int sample_rate,
                           int tv);

void nes_host_stop(void);
int nes_host_running(void);

/* The console's own frame rate: 60.0988 for an NTSC cart, 50.0070 for PAL.
 * The number the host paces against and the app displays -- never write 60
 * down. */
double nes_host_fps(void);
int nes_host_is_pal(void);

/* Emulated frames since the cart started. frames/wall-seconds must come out
 * at nes_host_fps() on every host, which is the property the app is built
 * around. */
uint32_t nes_host_frames(void);

/* Samples apu_render has been given since the cart started. The APU's
 * envelopes, sweeps and length counters are clocked inside that render (see
 * nes_host_apu_view), so this is how a caller asks whether the emulator's
 * sound clock is running at all -- a count, not the microseconds in
 * nes_host_profile, which are too small to read on a millisecond host
 * clock. Frozen while frames_done climbs is a game playing on over a stuck
 * chord, which is exactly what a full ring used to cause. */
uint32_t nes_host_apu_samples(void);

/* Run exactly one NES frame and write the picture to `dst` as RGB565.
 * `stride_bytes` is dst's row pitch, so the caller can hand us a window into a
 * bigger image. Returns false once the cart has powered itself off.
 *
 * The conversion happens INSIDE this call, from nofrendo's own blit callback,
 * so the 8bpp intermediate is never copied twice. */
int nes_host_frame(uint16_t *dst, int stride_bytes);

/* Latch controller 1. `bits` is an OR of NES_PAD_*; it stays set until the
 * next call, because a NES pad is a level and not an edge. */
void nes_host_pad(uint32_t bits);

/* Soft reset, the console's own reset button. */
void nes_host_reset(void);

/* What the APU's four tone channels are DOING right now, resolved -- after
 * the envelope, the sweep, the length and linear counters, every silencing
 * condition the render path applies. The emulator remains the sequencer; a
 * caller (drivers/nes_apu_amy.h via c_nes) can voice this on a real synth
 * instead of playing the rendered samples.
 *
 * Volumes are the DAC's own 0..15 and a silenced channel reports vol 0 (the
 * triangle, which has no volume, reports 15 or 0). Frequencies are Hz,
 * already on the cart's own CPU clock -- NTSC or PAL, per the TV system
 * above. noise_hz is the LFSR's clock rate, which is what pitches the hiss;
 * noise_short is the 93-step mode, which reads as a buzzy TONE at
 * noise_hz/93 rather than as hiss. The DMC is reported but not described:
 * it plays samples, not tones, and the direct path is how those sound. */
typedef struct {
    float pulse_hz[2];
    int   pulse_vol[2];      /* 0..15, 0 = silenced */
    int   pulse_duty16[2];   /* high 16ths of the cycle: 2, 4, 8 or 12 */
    float tri_hz;
    int   tri_vol;           /* 15 sounding, 0 silent */
    float noise_hz;
    int   noise_vol;
    int   noise_short;
    int   dmc_on;
} nes_apu_view;

void nes_host_apu_view(nes_apu_view *out);

/* Render `n` mono signed-16 samples of APU output into dst. Returns how many
 * were written (0 with no cart, or when started at rate 0).
 *
 * Call it once per emulated frame, AFTER nes_host_frame(): nofrendo's APU is
 * clocked by the frame and this reads out whatever that frame produced, which
 * is what its own ports do. It stays here, AMY-free, so tools/nes_harness.c
 * still links with no synth anywhere near it -- the AMY side is
 * drivers/nes_audio.h. */
int nes_host_audio(int16_t *dst, int n);

/* Samples the APU makes in one NES frame at the rate it was started with --
 * 735 at 44100. The nominal figure; the caller is expected to pull slightly
 * more or less to keep its own buffer level (see drivers/nes_audio.h). */
int nes_host_audio_frame_samples(void);

/* ---- profiling ------------------------------------------------------
 *
 * "the emulator costs 7.9 ms a frame" is four things in a trench coat --
 * the 6502, the PPU's pixel work, our palette blit and the APU's render
 * -- and answering "which" by subtraction only ever gets you so far. So
 * the phases are timed here, where they happen.
 *
 * The CLOCK IS THE HOST'S, installed rather than called: this file is
 * the layer that knows nothing about MicroPython, which is what lets
 * tools/nes_harness.c build it with no VM anywhere. Leave the hook NULL
 * and every timer reads zero and costs a predictable branch. */
extern uint32_t (*nes_host_clock_us)(void);

/* Microseconds accumulated since the last call, and ZEROED by it.
 * `emu` is the whole of nes_emulate_frame -- 6502, PPU and blit
 * together -- so the PPU's own share is emu - blit. */
void nes_host_profile(uint32_t *emu, uint32_t *blit, uint32_t *apu);

#endif /* TULIP_NES_HOST_H */
