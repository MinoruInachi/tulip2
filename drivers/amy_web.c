/* AMY in the browser: the same synth, played through Web Audio.
 *
 * The third c_amy — drivers/amy_p4.c drives I2S on the device,
 * drivers/amy_desktop.c drives miniaudio on a laptop, and this drives an
 * AudioContext in a tab. The Python surface is the same one, because
 * python/synth.py and python/midi.py are written against it and neither
 * should learn which target it is on.
 *
 * THREE THINGS ARE DELIBERATELY DIFFERENT FROM amy's OWN WEB BUILD, and
 * each is a constraint tulip2's variant imposes rather than a preference:
 *
 * 1. AMY RENDERS ON THE MAIN THREAD, AHEAD OF TIME, and an AudioWorklet
 *    only PLAYS what it is sent. amy's own build renders inside the
 *    worklet, which needs -sWASM_WORKERS=1, hence SharedArrayBuffer,
 *    hence COOP and COEP headers on whatever serves the page. Posting
 *    samples to a worklet needs none of that.
 *
 *    This was miniaudio's ScriptProcessorNode, and it CRACKLED. That
 *    path was asked for AMY's 64-sample block and gave its minimum, 256:
 *    5.3 ms of sound per callback, on the thread that also draws the
 *    frame. Any frame longer than that was a missed buffer, and Chrome
 *    plays the OLD one again rather than going quiet. Measured with
 *    tools/bench_web_audio.mjs. See the queue below.
 *
 * 2. NO ASYNCIFY. tulip2's web variant has it off deliberately — a
 *    suspend inside the VM wedges it — and amy needs it only for
 *    miniaudio's worklet init, which is not used here.
 *
 * 3. NO emscripten_set_main_loop. amy_live_start_web() installs one, and
 *    it would fight tulip's rAF-driven tulip.frame(): two loops, one
 *    canvas. What that loop actually does is three lines (replay
 *    sequencer ticks to the page hook, flush outgoing MIDI clock, read
 *    CV globals), so start() opens the output and c_amy.pump() does
 *    the rest from tulip's own tick.
 *
 * AND THE BROWSER WILL NOT MAKE A SOUND UNTIL A HUMAN CLICKS. An
 * AudioContext created without a user gesture starts suspended, which is
 * a rule no amount of C can talk its way around. start() is therefore
 * safe to call early and again later: it reports whether audio is
 * actually running, and the host page calls it once more on the first
 * touch or keypress.
 */
#include <string.h>

#include "emscripten.h"
#include "py/obj.h"
#include "py/runtime.h"

/* amy.h defines `true`/`false` as macros of its own, and by here
 * MicroPython's headers have already brought in a definition the port
 * builds -Werror against. Undef locally rather than relax the warning
 * for every file in the build. */
#undef true
#undef false
#include "amy.h"
#include "audio_tap.h"
#include "pcm_mem.h"

/* ------------------------------------------------------------------
 * The lock amy asks for, which this configuration does not need.
 *
 * amy.c's __EMSCRIPTEN__ branch acquires an emscripten_lock_t around the
 * delta queue, because amy's OWN web build always renders in an
 * AudioWorklet — a genuine second thread, genuinely needing a lock.
 * Those primitives live in -sWASM_WORKERS=1, which is the flag that
 * drags in SharedArrayBuffer and the COOP/COEP headers this build exists
 * to avoid, so they are simply not linked here and the build fails on
 * undefined symbols.
 *
 * Here AMY only ever runs on the main thread: the render, the VM and
 * tulip's frame loop are all the browser's one thread (the worklet is
 * handed finished samples and never enters the wasm), and a mutex between a thread and itself protects nothing. So
 * these are no-ops, and they are CORRECT no-ops rather than a papering
 * over — the invariant amy's lock defends (only one writer in the delta
 * queue at a time) is already guaranteed by the platform.
 *
 * The day AMY renders INSIDE a worklet, DELETE THESE. They would then be
 * silently wrong in the worst way: a data race in the audio path.
 */
bool emscripten_lock_busyspin_wait_acquire(volatile uint32_t *lock,
                                           double max_wait_ms)
{
    (void)lock;
    (void)max_wait_ms;
    return true;
}

void emscripten_lock_release(volatile uint32_t *lock)
{
    (void)lock;
}

/* amy 1.2.187 added a render lock beside the queue's and initialises
 * both; the same argument covers it. */
void emscripten_lock_init(volatile uint32_t *lock)
{
    (void)lock;
}

static bool amy_running;
static bool web_audio_in;

#ifdef GAMMA9001
/* The Gamma 9001 drum banks (presets 256+): a raw int16 blob amy is
 * handed before it renders. Linked into the wasm as C data, which is
 * what amy's own web build does and what the desktop does here; the
 * device mmaps the same bytes from its `drums` flash partition instead.
 * Until the pointer is set those presets do not fall silent — they fall
 * through to ROM sample 0 — so setting it is not optional decoration. */
extern const int16_t gamma9001_pcm_data[];
#endif

/* ------------------------------------------------------------------
 * The output: AMY rendered ahead, and a queue the audio thread drains.
 *
 * `target` is how many frames are kept in front of the speakers, and it
 * is the whole trade: a main thread busy for longer than that is a hole,
 * and every note is that much later. 2048 is 43 ms, two and a half frames
 * at 60 Hz. A machine that runs dry twice in five seconds is given more,
 * up to 6144; one long stall (an app being imported) is not evidence of a
 * slow machine and changes nothing. A clean minute gives a step back.
 *
 * What asks for more is the WORKLET, a message every 512 frames played,
 * so a tab in the background goes on sounding with its frame loop asleep.
 *
 * Where there is no AudioWorklet (a page on plain http that is not
 * localhost), the same queue is drained by a ScriptProcessorNode with a
 * buffer big enough to survive a frame.
 */
extern output_sample_type *amy_in_block;
int tulip_exec_audio_starved(void);          /* exec.c */

#define WEB_RENDER_MAX 2048                  /* frames in one go */
#define WEB_IN_RING    8192                  /* the microphone, frames */
static float web_out[WEB_RENDER_MAX * AMY_NCHANS];
static float web_in[WEB_IN_RING];
static uint32_t web_in_w, web_in_r;

/* Render up to `frames` into web_out, `queued` being what is already
 * waiting to be heard. -> frames rendered. */
EMSCRIPTEN_KEEPALIVE int tulip_web_render(int frames, int queued)
{
    int done = 0;
    if (!amy_running)
        return 0;
    if (frames > WEB_RENDER_MAX)
        frames = WEB_RENDER_MAX;
    while (done + AMY_BLOCK_SIZE <= frames) {
        /* an exclusive program makes its samples a frame at a time; while
         * there is still sound in hand, wait for it rather than render
         * the gap (exec_audio.h) */
        if (queued + done > 768 && tulip_exec_audio_starved())
            break;
        bool mic = web_audio_in && web_in_w - web_in_r >= AMY_BLOCK_SIZE;
        for (int i = 0; i < AMY_BLOCK_SIZE; i++) {
            float v = mic ? web_in[(web_in_r + i) % WEB_IN_RING] : 0.0f;
            v = v > 1.0f ? 1.0f : v < -1.0f ? -1.0f : v;
            for (int c = 0; c < AMY_NCHANS; c++)
                amy_in_block[i * AMY_NCHANS + c] = (int16_t)(v * 32767.0f);
        }
        if (mic)
            web_in_r += AMY_BLOCK_SIZE;
        const int16_t *b = amy_simple_fill_buffer();
        bt_in_block();          /* no block-done hook here; see audio_tap.h */
        for (int i = 0; i < AMY_BLOCK_SIZE * AMY_NCHANS; i++)
            web_out[done * AMY_NCHANS + i] = b[i] / 32768.0f;
        done += AMY_BLOCK_SIZE;
    }
    return done;
}

/* One mono sample from the microphone; too far behind and the oldest go. */
EMSCRIPTEN_KEEPALIVE void tulip_web_mic(float v)
{
    web_in[web_in_w++ % WEB_IN_RING] = v;
    if (web_in_w - web_in_r > WEB_IN_RING / 2)
        web_in_r = web_in_w - WEB_IN_RING / 4;
}

EM_JS(void, web_audio_open, (int rate, float *out, int most), {
    var BASE = 2048, TOP = 6144;
    var ctx = new (window.AudioContext || window.webkitAudioContext)({ sampleRate: rate });
    var A = globalThis.__tulip_audio = {
        ctx: ctx, node: null, mic: null, target: BASE,
        sent: 0, played: 0, dry: 0, dryAt: -1e9, calmAt: 0
    };
    A.stats = function () {
        return { target: A.target, dry: A.dry, queued: A.sent - A.played,
                 worklet: !!(A.node && A.node.port) };
    };
    A.fill = function (put) {
        while (true) {
            var queued = A.sent - A.played;
            var want = Math.min(A.target - queued, most);
            if (want <= 0) return;
            var n = _tulip_web_render(want, queued);
            if (n <= 0) return;
            A.sent += n;
            put(HEAPF32.slice(out >> 2, (out >> 2) + n * 2));
            if (want === most) return;      /* leave the frame loop a turn */
        }
    };
    A.ranDry = function () {
        var now = performance.now();
        A.dry++;
        if (now - A.dryAt < 5000) A.target = Math.min(A.target + 1024, TOP);
        A.dryAt = A.calmAt = now;
    };
    A.calm = function () {
        if (A.target > BASE && performance.now() - A.calmAt > 60000) {
            A.target -= 1024;
            A.calmAt = performance.now();
        }
    };

    /* the queue itself, stereo and interleaved. Shared by both nodes. */
    var Queue = "(class { constructor() { this.q = []; this.at = 0; this.live = false; }" +
        " take(L, R) { let i = 0; const n = L.length;" +
        "  while (i < n && this.q.length) { const b = this.q[0];" +
        "   while (i < n && this.at < b.length) { L[i] = b[this.at++]; R[i++] = b[this.at++]; }" +
        "   if (this.at >= b.length) { this.q.shift(); this.at = 0; } }" +
        "  for (let k = i; k < n; k++) L[k] = R[k] = 0;" +
        "  return i; } })";

    if (ctx.audioWorklet) {
        var src = "const Queue = " + Queue + ";" +
            "registerProcessor('tulip-out', class extends AudioWorkletProcessor {" +
            " constructor() { super(); this.s = new Queue(); this.n = 0; this.played = 0; this.dry = 0; this.live = false;" +
            "  this.port.onmessage = (e) => { this.s.q.push(e.data); }; }" +
            " process(_i, o) { const c = o[0], got = this.s.take(c[0], c[1] || c[0]);" +
            "  this.played += got;" +
            "  if (got === c[0].length) this.live = true;" +
            "  else if (this.live) { this.live = false; this.dry = 1; }" +
            "  if (++this.n >= 4) { this.port.postMessage([this.played, this.dry]); this.n = 0; this.dry = 0; }" +
            "  return true; } });" +
            "registerProcessor('tulip-mic', class extends AudioWorkletProcessor {" +
            " process(i) { if (i[0][0]) this.port.postMessage(i[0][0].slice()); return true; } });";
        A.url = URL.createObjectURL(new Blob([src], { type: "text/javascript" }));
        ctx.audioWorklet.addModule(A.url).then(function () {
            var node = A.node = new AudioWorkletNode(ctx, "tulip-out",
                { numberOfInputs: 0, outputChannelCount: [2] });
            var put = function (b) { node.port.postMessage(b, [b.buffer]); };
            node.port.onmessage = function (e) {
                A.played = e.data[0];
                if (e.data[1]) A.ranDry(); else A.calm();
                A.fill(put);
            };
            node.connect(ctx.destination);
            A.fill(put);
        }).catch(function (e) { console.warn("tulip: no audio output: " + e); });
    } else {
        var Q = (0, eval)(Queue), s = new Q();
        var node = A.node = ctx.createScriptProcessor(2048, 0, 2);
        var put = function (b) { s.q.push(b); };
        node.onaudioprocess = function (e) {
            A.fill(put);
            A.played += s.take(e.outputBuffer.getChannelData(0),
                               e.outputBuffer.getChannelData(1));
        };
        node.connect(ctx.destination);
    }
});

/* The microphone, on a context of its own at whatever rate the hardware
 * has (Firefox will not join a microphone to a context at another rate),
 * brought to AMY's by linear interpolation. The output is not touched. */
EM_JS(void, web_audio_mic, (int on), {
    var A = globalThis.__tulip_audio;
    if (!A) return;
    if (A.mic) {
        var old = A.mic;
        A.mic = null;
        old.off = true;
        if (old.stream) old.stream.getTracks().forEach(function (t) { t.stop(); });
        old.ctx.close();
    }
    if (!on) return;
    if (!A.url || !navigator.mediaDevices) {
        console.warn("tulip: no audio input on this page");
        return;
    }
    var M = A.mic = { ctx: new AudioContext(), stream: null, off: false };
    Promise.all([navigator.mediaDevices.getUserMedia({ audio: true, video: false }),
                 M.ctx.audioWorklet.addModule(A.url)]).then(function (r) {
        M.stream = r[0];
        if (M.off) { r[0].getTracks().forEach(function (t) { t.stop(); }); return; }
        var node = M.node = new AudioWorkletNode(M.ctx, "tulip-mic", { numberOfOutputs: 0 });
        var step = M.ctx.sampleRate / A.ctx.sampleRate, at = 0, last = 0;
        node.port.onmessage = function (e) {
            var x = e.data, n = x.length;       /* at: 0 is `last`, 1 is x[0] */
            for (; at < n; at += step) {
                var i = Math.floor(at), a = i ? x[i - 1] : last;
                _tulip_web_mic(a + (x[i] - a) * (at - i));
            }
            at -= n;
            last = x[n - 1];
        };
        M.src = M.ctx.createMediaStreamSource(r[0]);
        M.src.connect(node);
        M.ctx.resume();
    }).catch(function (e) { console.warn("tulip: no audio input: " + e); });
});

/* Is the page's AudioContext actually running? Created without a user
 * gesture it exists but is SUSPENDED and plays nothing, which looks
 * exactly like a synth that is not working. */
EM_JS(int, amy_web_audio_running, (void), {
    var A = globalThis.__tulip_audio;
    if (!A) return -1;
    globalThis.__tulip_audio_ctx = A.ctx;
    return A.ctx.state === "running" ? 1 : 0;
});

/* Nudge a suspended context: the host page calls this on the first click
 * or keypress. */
EM_JS(void, amy_web_audio_resume, (void), {
    var A = globalThis.__tulip_audio;
    if (A) A.ctx.resume().catch(function () { });
});

static bool web_amy_start(void)
{
    if (amy_running)
        return true;

    amy_config_t c = amy_default_config();
    c.audio = AMY_AUDIO_IS_MINIAUDIO;
    c.playback_device_id = -1;
    c.capture_device_id = -1;
    /* Audio in is OFF until somebody asks. Opening a duplex device makes
     * the browser prompt for the microphone, and a page that asks for the
     * mic to play a drum machine is a page people close. c_amy.audio_in()
     * below is how the host page turns it on. */
    c.features.audio_in = web_audio_in;

    /* Parity with the other two: synth 1 is playable the moment tulip
     * boots. The startup bleep is OFF here and only here — it would fire
     * into a suspended context and be silently swallowed, so its one job
     * (proving the chain works) it cannot do. */
    c.features.default_synths = 1;
    c.features.startup_bleep = 0;

    /* Pool sizes IDENTICAL to the other targets. An app allocating
     * through python/synth.py has to get the same answer everywhere or
     * "it worked on the desktop" means nothing. */
    c.max_oscs = 1024;
    c.max_voices = 192;
    c.max_sequencer_tags = 1024;

    /* 16 FX buses -- bus 0 is the machine's shared default, 1..15 are
     * handed out per app by synth.py so each gets its own volume and
     * effects. Same number on every target for the pool-size rule. A
     * bus costs a few KB of mix buffers even idle; its effects allocate
     * only when switched on. */
    c.max_buses = 16;

    amy_start(c);
    audio_tap_install();   /* the output tap; see audio_tap.h */
#ifdef GAMMA9001
    amy_set_gamma9001_pcm(gamma9001_pcm_data);
#endif
    amy_global.running = 1;
    amy_running = true;
    web_audio_open(AMY_SAMPLE_RATE, web_out, WEB_RENDER_MAX);
    return true;
}

/* ------------------------------------------------------------------ */

static mp_obj_t c_amy_start(void)
{
    bool ok = web_amy_start();
    amy_web_audio_resume();          /* harmless outside a gesture */
    return mp_obj_new_bool(ok);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_start_obj, c_amy_start);

/* 1 running, 0 suspended (needs a gesture), -1 no context at all. The
 * host page shows this rather than guessing, because "no sound" has
 * three very different causes here. */
static mp_obj_t c_amy_audio_state(void)
{
    return MP_OBJ_NEW_SMALL_INT(amy_web_audio_running());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_audio_state_obj, c_amy_audio_state);

/* amy's own package does `import c_amy; live = _amy.live` inside a try
 * that catches ImportError ONLY — so on a build where c_amy exists but
 * has no live(), `import amy` dies with an AttributeError nothing
 * catches. Both other drivers export it; this is the third. Audio is
 * already live by the time anything can call it, so like theirs it
 * returns None. */
static mp_obj_t c_amy_live(void)
{
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_live_obj, c_amy_live);

/* The two clocks. synth.py reads both — ticks_ms for scheduling a
 * message a few ms out, seq_tick for a playhead — and BOTH card games
 * stir them into their shuffle seed, so a build without them cannot
 * even import rally. The other two drivers have had them all along;
 * this one did not, and every app that touched synth.ticks_ms() died
 * with an AttributeError the moment it was tapped. */
static mp_obj_t c_amy_ticks_ms(void)
{
    return mp_obj_new_int_from_uint(amy_sysclock());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_ticks_ms_obj, c_amy_ticks_ms);

static mp_obj_t c_amy_seq_tick(void)
{
    return mp_obj_new_int_from_uint(amy_global.sequencer_tick_count);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_seq_tick_obj, c_amy_seq_tick);

static mp_obj_t c_amy_resume(void)
{
    amy_web_audio_resume();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_resume_obj, c_amy_resume);

/* c_amy.audio_in(on) — open or close the microphone.
 *
 * THE PROMPT IS THE POINT. Turning this on makes the browser ask for the
 * microphone, which is why it is a checkbox on the page and not the
 * default, and why it can only be answered by a user gesture. A refusal
 * is a line in the browser's console and silence on the input. */
static mp_obj_t c_amy_audio_in(mp_obj_t on_in)
{
    bool want = mp_obj_is_true(on_in);
    if (want == web_audio_in)
        return mp_obj_new_bool(web_audio_in);
    web_audio_in = want;
    if (amy_running) {
        amy_global.config.features.audio_in = want ? 1 : 0;
        web_in_r = web_in_w;
        web_audio_mic(want);
    }
    return mp_obj_new_bool(web_audio_in);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_audio_in_obj, c_amy_audio_in);

/* What amy's own main_loop__em does, minus the CV globals this build has
 * no hardware for. tulip.py calls it once a frame. */
static mp_obj_t c_amy_pump(void)
{
    if (amy_running) {
        sequencer_check_and_call_js_hook();
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_pump_obj, c_amy_pump);

static mp_obj_t c_amy_send_wire(mp_obj_t msg_in)
{
    static char buf[4096];
    size_t len;
    const char *s = mp_obj_str_get_data(msg_in, &len);
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("amy not running"));
    if (len >= sizeof buf)
        mp_raise_ValueError(MP_ERROR_TEXT("amy message too long"));
    memcpy(buf, s, len);
    buf[len] = 0;
    amy_add_message(buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_send_wire_obj, c_amy_send_wire);

/* The SYSEX-MARKED wire path — amy's Python package sends a transfer's
 * PAYLOAD chunks (load_sample_bytes, transfer_file) through this so
 * base64 sample data can never be misread as a regular command. Same
 * bounce buffer as send_wire, different entry point on amy's side.
 * Without it memory-PCM loading raises NotImplementedError. */
static mp_obj_t c_amy_send_wire_from_sysex(mp_obj_t msg_in)
{
    static char buf[4096];
    size_t len;
    const char *s = mp_obj_str_get_data(msg_in, &len);
    if (!amy_running)
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("amy not running"));
    if (len >= sizeof buf)
        mp_raise_ValueError(MP_ERROR_TEXT("amy message too long"));
    memcpy(buf, s, len);
    buf[len] = 0;
    amy_send_wire_from_sysex(buf);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_send_wire_from_sysex_obj,
                                 c_amy_send_wire_from_sysex);

/* Feed a message in as if it had arrived, so AMY plays it. The MIDI
 * PORTS are drivers/midi_web.c's business — this build has no
 * amy_external_midi_input_hook ring, because Web MIDI hands bytes to JS
 * and JS is the same thread. midi.py stitches the two together: c_midi
 * carries the ports, this carries "and let AMY hear it". */
static mp_obj_t c_amy_midi_bytes(mp_obj_t buf_in)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(buf_in, &bi, MP_BUFFER_READ);
    if (bi.len)
        amy_event_midi_message_received((uint8_t *)bi.buf, (uint32_t)bi.len, 0);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_midi_bytes_obj, c_amy_midi_bytes);

/* A DICT keyed by name, exactly as amy_desktop.c and amy_p4.c return —
 * python/synth.py does limits()["oscs"], so a tuple here is not a
 * different-but-equivalent shape, it is a TypeError inside synth.reset()
 * at boot, which on web means a black canvas. */
/* c_amy.pcm_len(preset) — how many frames amy would actually play for a
 * PCM preset, or 0 if it has nothing for it.
 *
 * This is the only way to ask whether the drum BANKS are really there.
 * A missing blob does not make preset 256 silent: pcm.c clamps any
 * preset past the ROM bank to sample 0, so a bank pad plays a TR-808
 * bass drum instead — right length, wrong drum, no error. Comparing
 * lengths is what separates "loaded" from "fell through", and it is
 * what `make test-web` asserts. */
static mp_obj_t c_amy_pcm_len(mp_obj_t preset_in)
{
    uint32_t len = 0;
    pcm_get_sample_ram_for_preset((uint16_t)mp_obj_get_int(preset_in), &len);
    return mp_obj_new_int_from_uint(len);
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_pcm_len_obj, c_amy_pcm_len);

static mp_obj_t c_amy_limits(void)
{
    mp_obj_t d = mp_obj_new_dict(6);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_oscs),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_oscs));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_buses),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_buses));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_voices),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_voices));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_synths),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_synths));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_slots),
                      MP_OBJ_NEW_SMALL_INT(amy_global.config.max_sequencer_tags));
    /* How many samples are in the ROM bank amy was BAKED with, which is
     * a build-time choice (-DGAMMA9001 picks the TR-808 set over amy's
     * tiny one) and not a config field. It is here because it is the
     * only way to ask, and a build that picked the wrong one plays
     * gamma9001's kit as raw wavetable data -- audible, and invisible to
     * every other check. */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_pcm),
                      MP_OBJ_NEW_SMALL_INT(pcm_samples));
    /* the compiled block, in samples: a build flag (BLOCK_SIZE_BITS), so
     * the one place Python can ASK rather than assume -- amy's own frozen
     * constants.py says 256 whatever the build was given */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_block),
                      MP_OBJ_NEW_SMALL_INT(AMY_BLOCK_SIZE));
    /* ...and the sample rate, for the same reason */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_rate),
                      MP_OBJ_NEW_SMALL_INT(AMY_SAMPLE_RATE));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_limits_obj, c_amy_limits);

static const mp_rom_map_elem_t c_amy_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_amy)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_amy_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_live), MP_ROM_PTR(&c_amy_live_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire), MP_ROM_PTR(&c_amy_send_wire_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire_from_sysex),
     MP_ROM_PTR(&c_amy_send_wire_from_sysex_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_bytes), MP_ROM_PTR(&c_amy_midi_bytes_obj)},
    {MP_ROM_QSTR(MP_QSTR_limits), MP_ROM_PTR(&c_amy_limits_obj)},
    /* the output tap: scope / levels / spectrum / blocks */
    AUDIO_TAP_TABLE_ENTRIES
    PCM_MEM_TABLE_ENTRIES
    {MP_ROM_QSTR(MP_QSTR_pcm_len), MP_ROM_PTR(&c_amy_pcm_len_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_state), MP_ROM_PTR(&c_amy_audio_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_ticks_ms), MP_ROM_PTR(&c_amy_ticks_ms_obj)},
    {MP_ROM_QSTR(MP_QSTR_seq_tick), MP_ROM_PTR(&c_amy_seq_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_resume), MP_ROM_PTR(&c_amy_resume_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_in), MP_ROM_PTR(&c_amy_audio_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_pump), MP_ROM_PTR(&c_amy_pump_obj)},
};
static MP_DEFINE_CONST_DICT(c_amy_globals, c_amy_globals_table);

const mp_obj_module_t c_amy_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_amy_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_amy, c_amy_module);
