/* nes_audio.h -- the NES APU into AMY, as an AUDIO_EXT oscillator.
 *
 * AMY can be handed a block of samples from outside and play it as an
 * oscillator: `amy_set_external_input_buffer()` fills amy_external_in_block,
 * and an osc with wave=AUDIO_EXT0 renders channel 0 of it (oscillators.c,
 * render_external_audio_in). So the NES becomes one oscillator on the machine
 * the rest of tulip2 already shares -- it goes through the mixer, it takes a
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
 * TWO TRIGGERS, ONE RING, and the asymmetry is amy's rather than ours.
 * `amy_external_block_done_hook` never fires in a browser: amy's
 * __EMSCRIPTEN__ branch does not call amy_block_processed() at all
 * (amy.c's amy_fill_buffer has the call commented out on that side), so
 * nes_aud_fill() never ran there and amy_external_in_block stayed the zeros
 * amy init left in it -- direct audio was silent on web and worked
 * everywhere else, which is exactly what was reported.
 *
 * So on web the trigger is `amy_external_render_hook`, which IS called on
 * every target, from amy_render(), once per audible oscillator per block.
 * It hands out the osc's own mono buffer in amy's SAMPLE format; we fill it
 * from the same ring and return 0, which is the part worth getting right --
 * returning 1 means "handled" and amy then does NOT mix the buffer, i.e.
 * silence. Returning 0 puts the NES through mix_with_pan like any other
 * oscillator, so pan and instrument level still apply.
 *
 * Everything else is shared: one ring, one producer, one control loop. Only
 * WHICH callback empties the ring differs, because only that differs in amy
 * -- audio_tap.h makes the same split for the same reason ("refresh only
 * where the hook is NOT feeding us").
 */
#ifndef TULIP_NES_AUDIO_H
#define TULIP_NES_AUDIO_H

#include "lazy_mem.h"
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

/* Where the loop steers to, and it has to cover the app's WORST frame, not
 * its typical one -- a frame longer than this empties the ring and AMY
 * gets a hole.
 *
 * It was 3 blocks (17.4 ms), chosen against a typical frame. Measured on
 * the P4X with SMB, the host frame is p50 15.8 ms, p90 23.7 and MAX 31.2:
 * emulating one NES frame is 7.9 ms on its own and compose takes the rest
 * of the vsync period, so a tenth of all frames were longer than the whole
 * ring. 2048 samples is 46 ms, past that maximum, and still a quarter of
 * the ring. The cost is latency between a jump and its sound, which on an
 * emulator nobody can pick out; the cost of the old number was a hole in
 * the audio every tenth frame.
 *
 * IN SAMPLES, NOT BLOCKS. It was written `8 * AMY_BLOCK_SIZE`, which
 * named the 46 ms only while a block was 256 samples: the build's block
 * is 128 now (BLOCK_SIZE_BITS=7), and a target that halved with it --
 * 23 ms, under that p90 -- would have put the hole back for one frame in
 * ten with nothing in this file having changed. A depth is a TIME. */
#define NES_AUD_TARGET 2048
#if NES_AUD_TARGET % AMY_BLOCK_SIZE
#error "nes_audio: the ring target must be a whole number of AMY blocks"
#endif

/* The ring, and the producer's scratch behind it, one block: allocated by
 * nes_aud_start and freed by nes_aud_stop, since 24 KB of internal RAM is a
 * lot to hold for a console nobody has switched on (lazy_mem.h). The audio
 * thread reads it, so it is freed only once `busy` says that thread is not
 * in the middle of a block. */
#define NES_AUD_TMP 4096
static int16_t          *nes_aud_ring;
static volatile bool     nes_aud_busy;   /* the audio thread is reading it */
static volatile uint32_t nes_aud_w;      /* producer only */
static volatile uint32_t nes_aud_r;      /* consumer only */
static volatile bool     nes_aud_on;     /* producing? */

/* SAMPLES AMY ASKED FOR, whether or not the ring had them. This is what
 * paces the console, and using `r` instead was a bug you could hear.
 *
 * The consumer advances `r` ONLY when it finds a whole block waiting; an
 * empty ring writes silence and leaves `r` alone (see nes_aud_fill). Pace
 * off `r` and an underrun therefore tells the console to run SLOWER --
 * which empties the ring again, which slows it further. A droop that
 * holds itself down.
 *
 * It was measured exactly, and the arithmetic is the proof: the console's
 * rate came out as the FRACTION OF BLOCKS THAT GOT REAL AUDIO, to a third
 * of a percent. NTSC took 95.2% of the samples amy rendered and ran 57.3
 * of 60.10 (97.2%); PAL took 97.5% and ran 48.7 of 50.01 (97.4%). Not a
 * slow emulator -- an emulator being told to be slow.
 *
 * Demand is the honest measure because AMY consumes a block every 5.8 ms
 * no matter what we do. A late frame should cost a short silence and
 * nothing else; the console keeps its rate and catches up. */
static volatile uint32_t nes_aud_demand;
static uint32_t          nes_aud_last_demand;
/* smoothed samples-consumed-per-call; see nes_aud_frames_due */
static float             nes_aud_rate;
#ifndef __EMSCRIPTEN__
static void (*nes_aud_prev_hook)(void);
#endif
/* fractional NES frames the console still owes; see nes_aud_frames_due */
static float             nes_aud_owed;
/* consecutive calls that measured nothing consumed while the clock was
 * nominally running; see the stall note in nes_aud_frames_due */
static int               nes_aud_stalled;

static inline uint32_t nes_aud_level(void)
{
    return nes_aud_w - nes_aud_r;        /* free-running: wraps correctly */
}

/* exec_audio.h and media.c: an exclusive program, or a sound file, is
 * playing through AMY's external input, and a NES must not write over it.
 * (apps/nes.py plays its simulated APU while a file has the input.) */
extern volatile int tulip_exec_audio_on, tulip_media_on;

/* ---- consumer: the audio thread ------------------------------------- */

#ifndef __EMSCRIPTEN__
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
    nes_aud_demand += AMY_BLOCK_SIZE;   /* asked for, had it or not */
    nes_aud_busy = true;                /* BEFORE `on` is read; see stop */
    __sync_synchronize();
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
    __sync_synchronize();
    nes_aud_busy = false;
    if (!tulip_exec_audio_on && !tulip_media_on)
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
#endif /* !__EMSCRIPTEN__ */

/* ---- consumer: the WEB trigger -------------------------------------- */

/* Whether direct audio is ARMED (any value >= 0 from the app) or off
 * (0xffff, what the AMY-simulation mode sets so the two modes cannot
 * both feed the mixer). It used to hold a machine-wide oscillator
 * NUMBER, matched against the render hook's argument -- but synth.py no
 * longer hands raw osc numbers out (every osc lives inside some synth's
 * voice and amy places it), so the render hook now recognises its
 * oscillator by WAVE instead: an osc playing AUDIO_EXT0 reads amy's
 * one global external-input buffer by definition (oscillators.c), so
 * "the EXT0 osc" and "our osc" are the same thing on this machine. */
static uint16_t nes_aud_osc = 0xffff;

#ifdef __EMSCRIPTEN__
static uint8_t (*nes_aud_prev_render)(uint16_t, SAMPLE *, uint16_t);

/* One block of the NES straight into the EXT0 oscillator's buffer.
 *
 * Runs on the audio thread like nes_aud_fill, under the same rules: no VM,
 * no allocation, no lock. An empty ring writes SILENCE for the same reason
 * -- the buffer is whatever render_osc_wave left in it otherwise, and a
 * backgrounded app is meant to fall quiet rather than repeat a block.
 *
 * `synth[osc]` can be NULL for an osc amy reserved but never configured
 * (patches.c allocates lazily), so the NULL check is not paranoia.
 *
 * Returns 0 ALWAYS, including for oscillators that are not ours: 0 means
 * "not handled", which is what makes amy mix the buffer normally. */
static uint8_t nes_aud_render(uint16_t osc, SAMPLE *buf, uint16_t len)
{
    if (tulip_exec_audio_on || tulip_media_on || nes_aud_osc == 0xffff || osc >= AMY_OSCS
        || synth[osc] == NULL || synth[osc]->wave != AUDIO_EXT0)
        return nes_aud_prev_render ? nes_aud_prev_render(osc, buf, len) : 0;

    nes_aud_demand += len;              /* asked for, had it or not */
    if (!nes_aud_on || nes_aud_level() < len) {
        for (uint16_t i = 0; i < len; i++)
            buf[i] = 0;
        return 0;
    }
    uint32_t r = nes_aud_r;
    for (uint16_t i = 0; i < len; i++)
        buf[i] = F2S(nes_aud_ring[(r + i) & NES_AUD_MASK] / 32768.0f);
    nes_aud_r = r + len;
    return 0;
}
#endif /* __EMSCRIPTEN__ */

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
#ifdef __EMSCRIPTEN__
    /* The block-done hook is never called in a browser (see the head of
     * this file), so the per-oscillator render hook is the trigger there. */
    if (amy_global.config.amy_external_render_hook != nes_aud_render) {
        nes_aud_prev_render = amy_global.config.amy_external_render_hook;
        amy_global.config.amy_external_render_hook = nes_aud_render;
    }
#else
    if (amy_global.config.amy_external_block_done_hook == nes_aud_block_done)
        return;
    nes_aud_prev_hook = amy_global.config.amy_external_block_done_hook;
    amy_global.config.amy_external_block_done_hook = nes_aud_block_done;
#endif
}

/* Which oscillator direct audio rides on, or -1 for none. The app calls
 * this to ARM the path (any value >= 0 -- the number itself stopped
 * meaning anything when synth.py stopped handing out raw osc numbers;
 * the web render hook matches by wave now, see nes_aud_render). Setting
 * it to -1 is how the AMY-simulation mode makes sure only one of the
 * two is feeding the mixer.
 *
 * Kept on every target even though only web reads it, so the app has ONE
 * thing to call and cannot get the platforms out of step. */
static void nes_aud_set_osc(int osc)
{
    uint16_t was = nes_aud_osc;
    nes_aud_osc = (osc < 0) ? 0xffff : (uint16_t)osc;
#ifdef __EMSCRIPTEN__
    /* ON WEB THE RING GOES STALE WHILE NOBODY IS LISTENING, because the
     * consumer there is per-oscillator (nes_aud_render) and simulation mode
     * points it at no oscillator at all. Whatever was in the ring when the
     * switch happened would otherwise be the first ~186 ms played on the way
     * back to direct audio -- a burst of history under the picture. Drop it,
     * and let produce refill from where the console actually is.
     *
     * Safe to touch `r` here and NOWHERE ELSE: this build's output is a
     * ScriptProcessorNode on the main thread, so the consumer is the same
     * thread as this call. On every other target `r` belongs to the audio
     * thread and the producer may not write it -- which costs nothing there,
     * since amy's block-done hook drains in both modes and the ring never
     * goes stale in the first place. */
    if (was != nes_aud_osc) {
        nes_aud_r = nes_aud_w;   /* empty, not rewound: `w` is the console's */
        nes_aud_on = false;      /* ...and prime a cushion again, as at start */
    }
#else
    (void)was;
#endif
}

/* ---- producer: the app's frame ------------------------------------- */

/* false when there is no memory for the ring */
static bool nes_aud_start(void)
{
    if (nes_aud_ring == NULL)
        nes_aud_ring = tulip_ext_calloc((NES_AUD_RING + NES_AUD_TMP)
                                        * sizeof(int16_t));
    if (nes_aud_ring == NULL)
        return false;
    nes_aud_r = nes_aud_w = 0;
    nes_aud_demand = nes_aud_last_demand = 0;
    nes_aud_rate = 0.0f;
    nes_aud_owed = 0.0f;
    nes_aud_stalled = 0;
    nes_aud_on = false;          /* stays quiet until the ring has a cushion */
    nes_aud_install();
    return true;
}

static void nes_aud_stop(void)
{
    nes_aud_on = false;
    __sync_synchronize();
    while (nes_aud_busy)         /* one block's copy, microseconds. On web the */
        ;                        /* consumer is this thread, so never true */
    free(nes_aud_ring);
    nes_aud_ring = NULL;
    nes_aud_r = nes_aud_w = 0;
    nes_aud_demand = nes_aud_last_demand = 0;
    nes_aud_rate = 0.0f;
    nes_aud_owed = 0.0f;
    nes_aud_stalled = 0;
}

/* HOW MANY NES FRAMES THIS CALL OWES, and the samples to match.
 *
 * This is the fix for a bug worth naming, because the shape of it is easy to
 * write again: the emulator used to advance exactly one frame per call, which
 * silently made THE CONSOLE'S SPEED A PROPERTY OF THE DISPLAY. Right at 60 Hz,
 * 0.6% fast on the P4X's 60.4, half speed on a 30 fps host and DOUBLE on a
 * 120 Hz one -- and the music with it, because a frame's worth of APU state
 * was being stretched or squeezed into whatever a frame's worth of samples
 * happened to be.
 *
 * So the console is slaved to AMY'S CLOCK instead, and that choice is the
 * point. Wall time would do for the picture, but audio is the fussier master:
 * tie the frame count to samples CONSUMED and every emulated frame yields
 * exactly one frame's worth of samples by construction, so the pitch is right
 * and the ring cannot drift. It costs 0.16% of speed (44100/735 = 60.0 Hz
 * against the NES's 60.0988) which is a fifth of a frame a second -- nobody
 * can see or hear that, and everybody can hear a chipmunk soundtrack.
 *
 * With no audio there is no such clock, so the caller falls back to wall time
 * (see nes_aud_frames_due_wall).
 *
 * The fractional accumulator is what makes it smooth: a video frame is a
 * non-integer number of AMY blocks (2.87 at 256 samples, 5.7 at 128), so
 * the answer alternates 0/1/1/2 rather than being a clean 1,
 * and rounding each call instead of carrying the remainder would jitter the
 * console by a frame either way for ever. */
static int nes_aud_frames_due_wall(uint32_t now_us);

#define NES_AUD_STALL_CALLS 15   /* ~250 ms at a 60 Hz host */

static int nes_aud_frames_due(uint32_t now_us)
{
    int base = nes_host_audio_frame_samples();
    if (base <= 0)
        return nes_aud_frames_due_wall(now_us);

    uint32_t d        = nes_aud_demand;
    uint32_t consumed = d - nes_aud_last_demand;
    nes_aud_last_demand = d;

    /* THE AUDIO CLOCK CAN DIE, and the console must not die with it. The
     * consumer is AMY's render thread; on a desktop that is a CoreAudio
     * device that can stall, vanish, or never start (found by exactly
     * that: a Mac whose output device stopped rendering left the NES
     * frozen at two frames, because consumed stayed 0 so nothing was ever
     * owed). A quarter second of "on, and nothing taken" flips pacing to
     * the wall clock; one real sample consumed flips it back, so a device
     * that recovers hands the clock back to the fussier master. */
    if (consumed > 0) {
        nes_aud_stalled = 0;
    } else if (nes_aud_on && ++nes_aud_stalled >= NES_AUD_STALL_CALLS) {
        return nes_aud_frames_due_wall(now_us);
    }

    /* Priming: nothing has been consumed yet, so the measurement is
     * meaningless and one frame a call is the right guess until the ring has
     * a cushion. */
    float want;
    if (!nes_aud_on) {
        want = (float)base;
        nes_aud_rate = (float)base;
    } else {
        /* SMOOTH THE RATE, because the raw measurement is quantised to
         * whole AMY blocks and the console can see the quantisation.
         * A non-integer count of blocks falls inside a host frame (2.87
         * at the 256-sample block this was measured with; 5.7 at the
         * 128 the build has now), so `consumed` alternates 512 and 768
         * -- and an NTSC cart, which wants a steady one frame
         * per host frame on this panel, instead ran two on 36 of 300 and
         * none on 37. The average was right and the MOTION was not, which
         * is judder by another name.
         *
         * Safe to lag, because the depth term below is what actually
         * holds the console to AMY's clock: this only decides how the
         * same number of frames is spread out.
         *
         * Both halves of this earn their place -- measured on the P4X,
         * irregular host frames out of 600, NTSC / PAL:
         *
         *   smoothed + gain 1/64    4% / 16%   (runs of 1)
         *   RAW      + gain 1/64   20% / 20%   (runs of 3)
         *   smoothed + gain 1/8    23% / 16%   (runs of 11)
         *
         * PAL's 16% is not a fault: 50 Hz on a 60 Hz panel must repeat
         * one frame in six, and doing it evenly is the best there is. */
        if (nes_aud_rate <= 0.0f)
            nes_aud_rate = (float)consumed;
        else
            nes_aud_rate += ((float)consumed - nes_aud_rate) * 0.125f;

        /* GENTLY. The depth term only has to stop slow drift, and it is
         * read at an arbitrary point in a BURSTY production cycle -- a
         * whole frame's samples go in at once, so `level` swings by a
         * frame's worth (735 at NTSC) depending on when it is sampled.
         * At a gain of 1/8 that is +/-92 samples of "want", i.e. an extra
         * console frame roughly every eight -- and measured on the P4X it
         * was exactly that: 73 doubled frames and 66 dropped ones in 600,
         * in runs up to 11. The average rate was right and the cadence
         * was hunting, which is what judder is.
         *
         * 1/64 corrects a full frame of error in about a second, which is
         * far quicker than anything that can drift a ring this deep. */
        int32_t err = (int32_t)NES_AUD_TARGET - (int32_t)nes_aud_level();
        want = nes_aud_rate + (float)err / 64.0f;
        if (want < 0.0f) want = 0.0f;
    }

    nes_aud_owed += want / (float)base;

    int n = (int)nes_aud_owed;
    /* A stall is not a licence to emulate a second in one go: drop the debt
     * rather than freeze the machine catching up with it. */
    if (n > 4) n = 4, nes_aud_owed = 0.0f;
    else nes_aud_owed -= (float)n;
    return n;
}

/* Wall-clock pacing: for a cart started with audio off, and the fallback
 * whenever the audio clock is not answering (above). Same contract.
 * nes_host_fps(), not 60.0988: a PAL cart owes 50.007 frames a second. */
static int nes_aud_frames_due_wall(uint32_t now_us)
{
    static uint32_t last_us;
    if (!last_us) { last_us = now_us; return 1; }
    uint32_t dt = now_us - last_us;
    last_us = now_us;
    if (dt > 200000) dt = 200000;          /* a long pause is not a debt */
    nes_aud_owed += (float)dt * (float)nes_host_fps() / 1000000.0f;
    int n = (int)nes_aud_owed;
    if (n > 4) n = 4, nes_aud_owed = 0.0f;
    else nes_aud_owed -= (float)n;
    return n;
}

/* Exactly one frame's worth of samples per emulated frame -- which is what
 * keeps the pitch honest. The count comes from how many frames actually ran,
 * never from a clock, so a dropped or doubled frame carries its own audio.
 *
 * **THE RENDER IS THE APU'S CLOCK, SO A FULL RING MAY NOT SKIP IT.** Envelopes,
 * sweeps and length counters are all clocked inside apu_process (nes_host.c
 * says so where nes_host_apu_view reads them), so `apu_render` is not merely
 * how the samples are fetched -- it is the only thing that advances the APU
 * at all. This used to clamp `want` to the room left in the ring and return
 * early when that was zero, which turns "nobody is listening" into "the APU
 * stops", and the AMY simulation then reads a FREEZE-FRAME: whichever
 * channels were sounding at that instant sound for ever.
 *
 * It is permanent ON WEB IN SIMULATION MODE, which is how it was reported --
 * noise that never stops, and only in a browser. The consumer there is
 * nes_aud_render, gated on the armed latch and the EXT0 wave, and
 * simulation mode disarms it (-1): nothing drains the ring,
 * so it fills in NES_AUD_RING / 735 frames -- about eleven, a fifth of a
 * second -- and the APU stops there and then. The stall detector does not
 * save it: that hands PACING to the wall clock, which keeps the console
 * asking for frames, straight into a ring with no room. The picture is
 * unaffected either way -- nes_host_frame runs from its own count in
 * drivers/nes.c -- so the game plays on over a stuck chord. The desktop
 * escapes it because its consumer is amy's block-done hook, which drains
 * every block regardless of which mode is up.
 *
 * The same trap is reachable on every target, and this file already
 * documents the way in: a stalled output device stops the consumer, and
 * frames_due hands pacing to the wall clock so the console keeps running --
 * straight into a full ring. So the fix belongs here rather than in the web
 * path. Render the frames that ran, always; store what fits and drop the
 * rest, because an overflowed ring is a delivery problem and the emulator's
 * clock is not. */
static void nes_aud_produce(int frames)
{
    int base = nes_host_audio_frame_samples();
    if (base <= 0 || frames <= 0 || nes_aud_ring == NULL)
        return;

    int32_t want = frames * base;

    int16_t *tmp = nes_aud_ring + NES_AUD_RING;
    if (want > NES_AUD_TMP)
        want = NES_AUD_TMP;

    int got = nes_host_audio(tmp, want);
    if (got <= 0)
        return;

    /* Only now does the ring get a say, and only over how much is KEPT. */
    uint32_t room = NES_AUD_RING - nes_aud_level() - 1;
    if ((uint32_t)got > room)
        got = (int)room;
    if (got <= 0)
        return;

    uint32_t w = nes_aud_w;
    for (int i = 0; i < got; i++)
        nes_aud_ring[(w + i) & NES_AUD_MASK] = tmp[i];
    nes_aud_w = w + (uint32_t)got;

    if (!nes_aud_on && nes_aud_level() >= (uint32_t)NES_AUD_TARGET)
        nes_aud_on = true;
}

#endif /* TULIP_NES_AUDIO_H */
