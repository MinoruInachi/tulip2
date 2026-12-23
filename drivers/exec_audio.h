/* exec_audio.h -- an exclusive app's OWN SAMPLES, in and out, through AMY.
 * Included by exec.c and nothing else.
 *
 * TWO RINGS, and the program pushes and pulls; there is no callback. A
 * callback would put the program's code on the audio thread, where the
 * interpreter would need a second context to run it and where deleting
 * the program's task could free code that is running. With a ring the
 * audio thread only ever touches memory of ours.
 *
 * OUT is an AMY OSCILLATOR, which is what makes it mixable: the hook
 * below fills AMY's external input block, and the waves AUDIO_EXT0 and
 * AUDIO_EXT1 play its two channels. The first write starts that pair on
 * TULIP_AUDIO_OSC, on a bus of their own, and from then on they take a
 * filter, an envelope, a level or the bus's effects like any other.
 *
 * IN is a copy of AMY's input block, the one AUDIO_IN0/1 play from: the
 * ADC on a board that has one, a computer's playback over USB on one
 * that has not, the microphone on a desktop or a page that opened it.
 *
 * THE TRIGGER IS THE BUS POSTPROCESS HOOK, for bus 0, on every target.
 * It runs once a block, after the render has read both input blocks and
 * before the next one starts. The block-done hook never fires in a
 * browser, and the per-oscillator render hook runs after the filter.
 */
#ifndef TULIP_EXEC_AUDIO_H
#define TULIP_EXEC_AUDIO_H

#define XA_RING  8192u                  /* frames each way, 170 ms or more */
#define XA_MASK  (XA_RING - 1u)
/* what a reader may be behind before it is moved up: the audio thread
 * overwrites, so stay clear of the blocks it is about to write */
#define XA_IN_MAX (XA_RING - 4u * AMY_BLOCK_SIZE)

/* Read by nes_audio.h too: on web a backgrounded NES silences the
 * AUDIO_EXT0 oscillator from its render hook, and this one is ours. */
volatile int tulip_exec_audio_on;

static struct {
    int16_t *out, *in;                  /* made at first use and kept */
    volatile uint32_t out_w;            /* the program's */
    volatile uint32_t out_r;            /* the audio thread's */
    volatile uint32_t in_w;             /* the audio thread's */
    uint32_t in_r;                      /* the program's */
    volatile int in_on;
    int hooked, was_on;
    int dry;                            /* blocks since it last had any */
    void (*prev)(uint16_t, SAMPLE *, uint16_t);
} XA;

static void xa_hook(uint16_t bus, SAMPLE *buf, uint16_t len)
{
    /* the others first: the USB gadget writes the input block from here */
    if (XA.prev)
        XA.prev(bus, buf, len);
    if (bus != 0)
        return;

    int on = __atomic_load_n(&tulip_exec_audio_on, __ATOMIC_ACQUIRE);
    if (on || XA.was_on) {
        static output_sample_type blk[AMY_BLOCK_SIZE * AMY_NCHANS];
        uint32_t r = XA.out_r, have = 0;
        if (on)
            have = __atomic_load_n(&XA.out_w, __ATOMIC_ACQUIRE) - r;
        if (have > AMY_BLOCK_SIZE)
            have = AMY_BLOCK_SIZE;
        XA.dry = have ? 0 : XA.dry + 1;
        /* what there is, then silence: AMY plays this block again and
         * again until somebody changes it, so it is never left alone */
        for (uint32_t i = 0; i < AMY_BLOCK_SIZE; i++) {
            const int16_t *s = &XA.out[((r + i) & XA_MASK) * 2];
            blk[i * AMY_NCHANS] = i < have ? s[0] : 0;
            blk[i * AMY_NCHANS + 1] = i < have ? s[1] : 0;
        }
        __atomic_store_n(&XA.out_r, r + have, __ATOMIC_RELEASE);
        amy_set_external_input_buffer(blk);
        XA.was_on = on;
    }

    if (__atomic_load_n(&XA.in_on, __ATOMIC_ACQUIRE) && amy_in_block != NULL) {
        uint32_t w = XA.in_w;
        for (uint32_t i = 0; i < AMY_BLOCK_SIZE; i++) {
            int16_t *d = &XA.in[((w + i) & XA_MASK) * 2];
            d[0] = amy_in_block[i * AMY_NCHANS];
            d[1] = amy_in_block[i * AMY_NCHANS + 1];
        }
        __atomic_store_n(&XA.in_w, w + AMY_BLOCK_SIZE, __ATOMIC_RELEASE);
    }
}

static int16_t *xa_ring(void)
{
#if EXEC_RTOS
    return heap_caps_calloc(XA_RING, 4, MALLOC_CAP_SPIRAM);
#else
    return calloc(XA_RING, 4);
#endif
}

/* Claimed once and never let go. "Is mine on top?" is the wrong test for
 * a chained hook: somebody who chained over us since would be made our
 * `prev` while we are theirs, and the chain would be a circle. An empty
 * slot is the one safe sign that it was taken from us. */
static void xa_install(void)
{
    if (XA.hooked && amy_global.config.amy_external_bus_postprocess_hook != NULL)
        return;
    XA.prev = amy_global.config.amy_external_bus_postprocess_hook;
    amy_global.config.amy_external_bus_postprocess_hook = xa_hook;
    XA.hooked = 1;
}

static uint32_t xa_queued(void)
{
    if (!tulip_exec_audio_on)
        return 0;
    return XA.out_w - __atomic_load_n(&XA.out_r, __ATOMIC_ACQUIRE);
}

/* For a host that renders AHEAD (amy_web.c): would the next block be a
 * gap in what the program is playing? Only for a few blocks, since a
 * program that has stopped writing is quiet on purpose and must not hold
 * the rest of AMY back. */
int tulip_exec_audio_starved(void);
int tulip_exec_audio_starved(void)
{
    return tulip_exec_audio_on && XA.dry < 16 && xa_queued() < AMY_BLOCK_SIZE;
}

/* -> how many frames were taken; never waits. */
static int32_t xa_write(const int16_t *src, int32_t n)
{
    if (src == NULL || n <= 0)
        return 0;
    if (!tulip_exec_audio_on) {
        if (XA.out == NULL && (XA.out = xa_ring()) == NULL)
            return 0;
        xa_install();
        XA.out_w = XA.out_r;
        XA.dry = 0;
        /* TIMES TEN, and the ten is AMY's: every bus is scaled by 0.1 on
         * the way out, headroom for oscillators that sum. This makes the
         * program's full scale full scale (usb_gadget.c does the same). */
        char m[64];
        for (int c = 0; c < 2; c++) {
            snprintf(m, sizeof(m), "v%dw%dy%da10Q%dl1", TULIP_AUDIO_OSC + c,
                     AUDIO_EXT0 + c, TULIP_AUDIO_BUS, c);
            amy_add_message(m);
        }
        __atomic_store_n(&tulip_exec_audio_on, 1, __ATOMIC_RELEASE);
    }
    uint32_t w = XA.out_w, space = XA_RING - xa_queued();
    uint32_t k = (uint32_t)n < space ? (uint32_t)n : space;
    uint32_t at = w & XA_MASK, run = XA_RING - at;
    if (run > k)
        run = k;
    memcpy(&XA.out[at * 2], src, run * 4);
    memcpy(XA.out, src + run * 2, (k - run) * 4);
    __atomic_store_n(&XA.out_w, w + k, __ATOMIC_RELEASE);
    return (int32_t)k;
}

/* -> how many frames there were, oldest first; never waits. The first
 * call starts the listening, so it returns 0. */
static int32_t xa_read(int16_t *dst, int32_t n)
{
    if (dst == NULL || n <= 0)
        return 0;
    if (!XA.in_on) {
        if (XA.in == NULL && (XA.in = xa_ring()) == NULL)
            return 0;
        xa_install();
        XA.in_r = XA.in_w;
        __atomic_store_n(&XA.in_on, 1, __ATOMIC_RELEASE);
        return 0;
    }
    uint32_t w = __atomic_load_n(&XA.in_w, __ATOMIC_ACQUIRE);
    if (w - XA.in_r > XA_IN_MAX)
        XA.in_r = w - XA_IN_MAX;        /* too far behind: the oldest is gone */
    uint32_t k = w - XA.in_r;
    if (k > (uint32_t)n)
        k = (uint32_t)n;
    uint32_t at = XA.in_r & XA_MASK, run = XA_RING - at;
    if (run > k)
        run = k;
    memcpy(dst, &XA.in[at * 2], run * 4);
    memcpy(dst + run * 2, XA.in, (k - run) * 4);
    XA.in_r += k;
    return (int32_t)k;
}

/* The program has gone. The rings stay: the audio thread may be in one. */
static void xa_stop(void)
{
    __atomic_store_n(&tulip_exec_audio_on, 0, __ATOMIC_RELEASE);
    __atomic_store_n(&XA.in_on, 0, __ATOMIC_RELEASE);
}

#endif
