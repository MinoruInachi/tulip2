/* exec_jacks.h -- an exclusive app's MIDI, CV and gate (tulip_bios.h has
 * what each call promises). Included by exec.c and nothing else.
 *
 * THESE DO NOT GO THROUGH PYTHON, because a jack is where a frame of
 * delay is heard. MIDI in is the ring the drivers already fill from
 * their own threads (midi_q.h, or the page's queue on the web), and the
 * program is its only reader while it runs, since midi.poll() does not.
 * CV and gate are amy_p4.c's own functions, booked times included. Two
 * things are Python's and are asked for: configuring a gate pin the
 * first time it is used (gate.py owns the pins), and Bluetooth MIDI out,
 * which is Python altogether. */
#ifndef TULIP_EXEC_JACKS_H
#define TULIP_EXEC_JACKS_H

/* the drivers' side */
extern int tulip_midi_take(uint8_t *out, uint8_t *port, uint32_t *us);
extern void tulip_midi_put(const uint8_t *bytes, int n, uint8_t port);
#if defined(__EMSCRIPTEN__)
extern void tulip_midi_web_out(const uint8_t *bytes, int n);
#endif
#if defined(ESP_PLATFORM)
extern int  tulip_jacks_have(void);
extern void tulip_midi_out_port(uint8_t port, uint8_t *bytes, uint32_t n);
extern void tulip_cv_now(int ch, float volts);
extern int  tulip_cv_gate_book(int is_gate, int ch, uint32_t when, float v);
extern float tulip_cv_read(int ch);
extern void tulip_gate_now(int on);
extern int  tulip_gate_ready(int input);
extern void tulip_gate_read(int *on, uint32_t *rises, uint32_t *rise_us,
                            uint32_t *edge_us);
extern void tulip_cv_gate_stop(void);
#endif

static struct {
    int midi;                   /* ports there are, a bit each (1 << port) */
    int hw;                     /* 0: a picture run, which touches no jack */
    int used;                   /* the program booked or set something */
    uint8_t on[16][16];         /* notes it left on, a bit each */
} J;

/* c_exec.jacks_loop(True): a build with no jacks pretends its outputs
 * are patched into its inputs, and keeps a list of what was asked. For
 * make test-tx; nothing else turns it on. */
#define XJ_LOG 32
static struct {
    int on;
    int32_t cv[2];
    int gate;
    uint32_t rises, rise_us, edge_us;
    int n;
    struct { int32_t what, value; uint32_t when; } log[XJ_LOG];
} L;

static int32_t xj_have(void)
{
    int32_t m = J.midi;
#if defined(ESP_PLATFORM)
    if (J.hw)
        m |= tulip_jacks_have();
#else
    if (J.hw && L.on)
        m |= TULIP_HAS_CV_OUT | TULIP_HAS_CV_IN | TULIP_HAS_GATE;
#endif
    return m;
}

static int32_t xj_midi_read(tulip_midi_t *m)
{
    uint8_t port = 0;
    memset(m, 0, sizeof(*m));
    if (J.midi == 0)
        return 0;
    m->n = tulip_midi_take(m->bytes, &port, &m->us);
    m->port = port;
    return m->n > 0;
}

/* Bytes the message starting at p takes, 0 if that is not the start of
 * one or it is not all there. A port is handed whole messages: USB and
 * Bluetooth wrap each one up, and cannot be given half. */
static int32_t xj_midi_len(const uint8_t *p, int32_t n)
{
    int32_t k;
    uint8_t s = p[0];
    if (s < 0x80 || s == 0xF7)
        return 0;
    if (s == 0xF0) {
        for (k = 1; k < n && p[k] != 0xF7; k++)
            if (p[k] & 0x80)
                return 0;
        return k < n && k < 4096 ? k + 1 : 0;
    }
    if (s >= 0xF4)
        k = 1;
    else if ((s & 0xF0) == 0xC0 || (s & 0xF0) == 0xD0 || s == 0xF1 || s == 0xF3)
        k = 2;
    else
        k = 3;
    if (k > n)
        return 0;
    for (int32_t i = 1; i < k; i++)
        if (p[i] & 0x80)
            return 0;
    return k;
}

/* One whole message to every port but Bluetooth. */
static void xj_midi_send(uint8_t *p, int32_t n, int32_t port)
{
    uint8_t s = p[0] & 0xF0, ch = p[0] & 0x0F;
    if (s == 0x90 && p[2])
        J.on[ch][p[1] >> 3] |= (uint8_t)(1 << (p[1] & 7));
    else if (s == 0x80 || s == 0x90)
        J.on[ch][p[1] >> 3] &= (uint8_t)~(1 << (p[1] & 7));
    if (L.on) {                 /* patched into the input, and nowhere else */
        tulip_midi_put(p, (int)n, port < 0 ? 0 : (uint8_t)port);
        return;
    }
#if defined(__EMSCRIPTEN__)
    if (port <= 0)
        tulip_midi_web_out(p, (int)n);
#else
    if (port < 0)
        amy_external_midi_output(p, (uint32_t)n);
    else if (port < 3)
#if defined(ESP_PLATFORM)
        tulip_midi_out_port((uint8_t)port, p, (uint32_t)n);
#else
        amy_external_midi_output_port((uint8_t)port, p, (uint32_t)n);
#endif
#endif
}

static void xj_log(int32_t what, int32_t value, uint32_t when)
{
    if (L.n < XJ_LOG) {
        L.log[L.n].what = what;
        L.log[L.n].value = value;
        L.log[L.n++].when = when;
    }
}

static int32_t xj_cv_out(int32_t ch, int32_t mv, uint32_t when)
{
    if (ch < 0 || ch > 1 || !(xj_have() & TULIP_HAS_CV_OUT))
        return TULIP_NO_JACK;
    if (mv > 10000)
        mv = 10000;
    if (mv < -10000)
        mv = -10000;
    J.used = 1;
#if defined(ESP_PLATFORM)
    if (when)
        return tulip_cv_gate_book(0, ch, when, (float)mv / 1000.0f)
               ? 0 : TULIP_FAILED;
    tulip_cv_now(ch, (float)mv / 1000.0f);
#else
    xj_log(ch, mv, when);
    L.cv[ch] = mv;
#endif
    return 0;
}

static int32_t xj_cv_in(int32_t ch)
{
    if (ch < 0 || ch > 1 || !(xj_have() & TULIP_HAS_CV_IN))
        return TULIP_NO_JACK_CV;
#if defined(ESP_PLATFORM)
    float v = tulip_cv_read(ch) * 1000.0f;
    return (int32_t)(v < 0 ? v - 0.5f : v + 0.5f);
#else
    return L.cv[ch];
#endif
}

static int32_t xj_gate_out(int32_t on, uint32_t when)
{
    J.used = 1;
#if defined(ESP_PLATFORM)
    if (when)
        return tulip_cv_gate_book(1, 0, when, on ? 1.0f : 0.0f)
               ? 0 : TULIP_FAILED;
    tulip_gate_now(on != 0);
#else
    xj_log(2, on != 0, when);
    if (L.gate != (on != 0)) {
        L.gate = on != 0;
        L.edge_us = (uint32_t)mp_hal_ticks_us();
        if (on) {
            L.rises++;
            L.rise_us = L.edge_us;
        }
    }
#endif
    return 0;
}

static int32_t xj_gate_in(tulip_gate_t *g)
{
    tulip_gate_t t;
    memset(&t, 0, sizeof(t));
#if defined(ESP_PLATFORM)
    int on;
    tulip_gate_read(&on, &t.rises, &t.rise_us, &t.edge_us);
    t.on = on;
#else
    t.on = L.gate;
    t.rises = L.rises;
    t.rise_us = L.rise_us;
    t.edge_us = L.edge_us;
#endif
    if (g)
        *g = t;
    return t.on;
}

/* The program has gone. What it booked must not fire into whoever has
 * the rack next, and a gate left high is a note that never ends. The CV
 * stays where it was: a pitch that jumped to 0 V would be heard in the
 * tail of the last note. Python sends the note-offs (midi_held). */
static void xj_stop(void)
{
#if defined(ESP_PLATFORM)
    if (J.used)
        tulip_cv_gate_stop();
#else
    if (J.used)
        L.gate = 0;
#endif
    J.used = 0;
}

#endif
