/* nes_audio.h -- the NES APU into AMY, as an AUDIO_EXT oscillator.
 *
 * AMY can be handed a block of samples from outside and play it as an
 * oscillator: `amy_set_external_input_buffer()` fills amy_external_in_block,
 * and an osc with wave=AUDIO_EXT0 renders channel 0 of it (oscillators.c,
 * render_external_audio_in). So the NES becomes one oscillator on the machine
 * the rest of tulip5 already shares -- it goes through the mixer, it takes a
 * synth's amplitude, and gamma9001 can be playing at the same time.
 *
 * TWO CLOCKS, AND THEY DO NOT AGREE. That is the whole difficulty and
 * everything below is about it:
 *
 *   * the EMULATOR produces a frame's worth of audio when the app's frame()
 *     runs, which is the PANEL's rate -- 60.4 Hz on the P4X, whatever vsync
 *     gives on a desktop, and 0 while the app is backgrounded.
 *   * AMY consumes exactly AMY_BLOCK_SIZE samples per rendered block, at
 *     AMY_SAMPLE_RATE, on the audio thread, forever.
 *
 * Feeding one block per video frame would be wrong in both directions at once
 * (735 samples produced against 256 consumed, at rates that differ by half a
 * percent). So there is a ring between them, and the producer renders
 * slightly more or fewer samples each frame to hold the ring near a target
 * depth. That is a control loop rather than a fudge: it absorbs the 60 vs
 * 60.4 difference, a dropped frame, and the app being switched away from.
 *
 * THE RING IS SINGLE-PRODUCER / SINGLE-CONSUMER and lock-free, because the
 * two ends are different threads and one of them is the audio thread.
 * midi_q.h makes the same bargain for the same reason: NOTHING on the
 * consumer side may touch the VM or take a lock. Free-running counters with a
 * power-of-two mask, one writer to `w`, one to `r`.
 *
 * NO SOUND ON WEB, and it fails to SILENCE rather than to noise.
 * amy_external_block_done_hook never fires in a browser -- amy's
 * __EMSCRIPTEN__ branch calls a JS hook instead, which audio_tap.h documents
 * for the same reason -- so nes_aud_fill() never runs there and
 * amy_external_in_block stays the zeros amy init left in it. The picture is
 * unaffected. Fixing it means a different hook: amy_external_render_hook is
 * called from amy_render() and so does run on web, but it is per-oscillator
 * and hands out amy's fixed-point SAMPLE rather than int16, which is a
 * conversion and a second code path rather than a wire-up.
 */
#ifndef TULIP_NES_AUDIO_H
#define TULIP_NES_AUDIO_H

#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "amy.h"
#include "nes_host.h"

/* ~186 ms at 44100. Big enough that a slow frame cannot empty it and small
 * enough to be 16 KB, which on the P4 is nothing. Power of two: the mask is
 * the whole of the wrap logic. */
#define NES_AUD_RING 8192
#define NES_AUD_MASK (NES_AUD_RING - 1)

/* Where the loop steers to. Three AMY blocks is ~17 ms of slack at 44100 --
 * enough to ride out a long frame, short enough not to be heard as lag
 * between a jump and its sound. */
#define NES_AUD_TARGET (3 * AMY_BLOCK_SIZE)

static int16_t          nes_aud_ring[NES_AUD_RING];
static volatile uint32_t nes_aud_w;      /* producer only */
static volatile uint32_t nes_aud_r;      /* consumer only */
static volatile bool     nes_aud_on;     /* producing? */
static uint32_t          nes_aud_last_r; /* producer's view of `r`, for the
                                          * rate measurement in produce() */
static void (*nes_aud_prev_hook)(void);

static inline uint32_t nes_aud_level(void)
{
    return nes_aud_w - nes_aud_r;        /* free-running: wraps correctly */
}

/* ---- consumer: the audio thread ------------------------------------- */

/* One AMY block, mono NES fanned out to both channels.
 *
 * Runs from amy's block-done hook, i.e. on the audio thread, so it does
 * arithmetic and a memcpy and nothing else -- no VM, no allocation, no lock.
 *
 * An empty ring writes SILENCE rather than leaving the last block in place.
 * That matters: AUDIO_EXT reads whatever is in amy_external_in_block every
 * block, so a stalled producer would otherwise loop the last 256 samples
 * forever, which is a loud buzz and not a pause. A backgrounded app stops
 * calling frame(), so this is the normal way the NES goes quiet. */
static void nes_aud_fill(void)
{
    static output_sample_type blk[AMY_BLOCK_SIZE * AMY_NCHANS];

    uint32_t have = nes_aud_level();
    if (!nes_aud_on || have < AMY_BLOCK_SIZE) {
        memset(blk, 0, sizeof blk);
    } else {
        uint32_t r = nes_aud_r;
        for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
            int16_t s = nes_aud_ring[(r + i) & NES_AUD_MASK];
            blk[i * AMY_NCHANS]     = s;
            blk[i * AMY_NCHANS + 1] = s;
        }
        nes_aud_r = r + AMY_BLOCK_SIZE;
    }
    amy_set_external_input_buffer(blk);
}

static void nes_aud_block_done(void)
{
    /* Fill for the NEXT block: this fires after one has been rendered, which
     * is the latest moment the buffer can be replaced without racing the
     * render that is reading it. */
    nes_aud_fill();
    if (nes_aud_prev_hook)
        nes_aud_prev_hook();
}

/* Claimed on first use rather than at boot, which is midi.py's rule and for
 * midi.py's reason: amy_start() overwrites hook slots, so whoever wants one
 * takes it when it wants it. CHAINED, because audio_tap.h is already in this
 * slot and dropping it would silently stop every level meter in the machine.
 *
 * Never uninstalled. The cost when no cart is running is one predictable
 * branch per block, and an uninstall would have to unpick a chain somebody
 * else may have extended since. */
static void nes_aud_install(void)
{
    if (amy_global.config.amy_external_block_done_hook == nes_aud_block_done)
        return;
    nes_aud_prev_hook = amy_global.config.amy_external_block_done_hook;
    amy_global.config.amy_external_block_done_hook = nes_aud_block_done;
}

/* ---- producer: the app's frame ------------------------------------- */

static void nes_aud_start(void)
{
    nes_aud_r = nes_aud_w = nes_aud_last_r = 0;
    nes_aud_on = false;          /* stays quiet until the ring has a cushion */
    nes_aud_install();
}

static void nes_aud_stop(void)
{
    nes_aud_on = false;
    nes_aud_r = nes_aud_w = nes_aud_last_r = 0;
}

/* Render one video frame's audio, steered to hold the ring near target.
 *
 * PRODUCE WHAT WAS CONSUMED, then nudge. The consumer advances `r` by exactly
 * AMY_BLOCK_SIZE per block, so the samples it took since the last call is a
 * direct MEASUREMENT of AMY's rate as seen from here -- and matching it needs
 * no assumption about how fast frames are arriving, which is the point: the
 * panel is 60.4 Hz on the P4X and 60.0 on a desktop, and neither is AMY's
 * 44100/256. A fixed 735 a frame drifts into a click, periodically, forever.
 *
 * The error term is small and does the other job: it centres the LEVEL after
 * a hiccup. Measured at decision time it sits between about -250 and +50 --
 * one AMY block either side of target, which is the tightest this can be,
 * because the consumer moves in 256-sample steps and a frame is 2.9 of them.
 *
 * A NOTE ON READING nes_aud_level() FROM PYTHON, because it misled me for an
 * hour: production is BURSTY (a whole frame's worth in one go) and c_nes only
 * ever runs this from inside frame(), so any level a Python caller observes
 * is the level immediately AFTER a top-up -- about one frame's worth above
 * what the controller saw. It sawtooths between roughly 750 and 1500 with a
 * target of 768, and that is healthy. Do not "fix" the apparent offset.
 */
static void nes_aud_produce(void)
{
    int base = nes_host_audio_frame_samples();
    if (base <= 0)
        return;

    uint32_t r        = nes_aud_r;
    uint32_t consumed = r - nes_aud_last_r;
    nes_aud_last_r = r;

    int32_t err  = (int32_t)NES_AUD_TARGET - (int32_t)nes_aud_level();
    int32_t want = nes_aud_on ? (int32_t)consumed + err / 8 : base;
    if (want < 0) want = 0;
    if (want > base * 4) want = base * 4;   /* a long stall is not a licence
                                             * to render a second in one go */

    /* never overrun the ring; dropping is better than corrupting */
    uint32_t room = NES_AUD_RING - nes_aud_level() - 1;
    if ((uint32_t)want > room) want = (int32_t)room;
    if (want <= 0)
        return;

    static int16_t tmp[4096];
    if (want > (int)(sizeof tmp / sizeof tmp[0]))
        want = (int)(sizeof tmp / sizeof tmp[0]);

    int got = nes_host_audio(tmp, want);
    if (got <= 0)
        return;

    uint32_t w = nes_aud_w;
    for (int i = 0; i < got; i++)
        nes_aud_ring[(w + i) & NES_AUD_MASK] = tmp[i];
    nes_aud_w = w + (uint32_t)got;

    /* Only start handing blocks out once there is a cushion, or the first
     * second is a stutter while the ring fills. */
    if (!nes_aud_on && nes_aud_level() >= (uint32_t)NES_AUD_TARGET)
        nes_aud_on = true;
}

#endif /* TULIP_NES_AUDIO_H */
