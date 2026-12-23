/* AMY on the desktop (MicroPython unix port, the SDL build).
 *
 * The same `c_amy` module drivers/amy_p4.c exposes on the P4, wired to
 * amy's miniaudio backend instead of I2S: amy_start() opens the default
 * output device and runs its own render thread, so from Python this is
 * the device surface exactly — `import amy; amy.send(synth=1, vel=1,
 * note=60)` and you hear it. tulip.py's auto-start needs no target
 * knowledge; it just imports c_amy and calls start().
 *
 * amy's render runs on miniaudio's audio thread and never enters the
 * MicroPython VM — the only crossing is amy_add_message() from the VM
 * thread, which amy's own event queue serializes. That is why this file
 * needs no locking of its own.
 *
 * What is NOT here, because the hardware isn't:
 *   MIDI — the device reads a UART; the mac equivalent is CoreMIDI,
 *          which is an Objective-C TU (amy ships src/macos_midi.m) and
 *          a permission surface. MIDI IN does work: amy's own hook fills
 *          the shared ring in midi_q.h, same as the P4.
 *   CV   — I2C DACs on the AMYboard shell. cv_out/cv_in raise; the
 *          osc->CV routing call no-ops, because the amy package binds it
 *          at import and must not blow up on a board without it.
 */
#include <string.h>

#include "py/obj.h"
#include "midi_q.h"
#include "audio_tap.h"
#include "pcm_mem.h"
#include "py/runtime.h"

#include "amy.h"
#include "amy_midi.h"

static bool amy_running;

#ifdef GAMMA9001
/* The Gamma 9001 drum banks (presets 256+): a raw int16 blob the platform
 * hands amy before it renders. The device mmaps it from a flash
 * partition; here it is linked in as C data (amy/build/drums_bin.c, the
 * same file the web build uses). Until the pointer is set those presets
 * are silently absent — which is exactly how a missing blob presents:
 * gamma9001's UI runs, its baked TR-808 kit sounds, and every gamma-bank
 * pad is quiet. */
extern const int16_t gamma9001_pcm_data[];
#endif

/* ------------------------------------------------------------------ */

static bool desktop_amy_start(void)
{
    if (amy_running)
        return true;

    amy_config_t c = amy_default_config();
    c.audio = AMY_AUDIO_IS_MINIAUDIO;
    /* -1 = let miniaudio pick the system default device, which is what
     * "it should just work" means on a laptop whose output moves between
     * speakers, headphones and whatever HDMI thing got plugged in. */
    c.playback_device_id = -1;
    c.capture_device_id = -1;
    /* Explicitly OFF, and not a default worth inheriting: opening a
     * capture device on macOS raises the microphone permission dialog,
     * and nothing in tulip2 reads audio in on the desktop yet. */
    c.features.audio_in = 0;

    /* Parity with the P4: synth 1 etc. are ready the moment tulip boots.
     * The startup BLEEP is off: tulip.py plays the startup sting
     * (python/stings.py, through synth.py) in its place, which proves the
     * same chain and is a preference somebody can turn off. */
    c.features.default_synths = 1;
    c.features.startup_bleep = 0;

    /* Pool sizes IDENTICAL to the P4 (drivers/amy_p4.c), not amy's own
     * S3-sized defaults (250 oscs / 64 voices). An app that allocates
     * through python/synth.py has to get the same answer on a laptop as
     * on the board, or "it worked on the mac" means nothing — parallax
     * hardcoded raw oscs at 900, which was fine on device and off the
     * end of the pool here.
     *
     * 192 voices is sized to the OSC pool, not to any limit of amy's:
     * at the Juno's 5 oscs a voice, 1024 oscs run dry around 204. See
     * the longer note in drivers/amy_p4.c. */
    c.max_oscs = 1024;
    c.max_voices = 192;

    /* 1024 addressable sequencer tags, four times amy's default of 256.
     *
     * The TABLE is cheap: sequence_info_t is 12 bytes, so this is 3 KB
     * -> 12 KB, and on the P4 it lands in PSRAM with everything else
     * under ram_caps_synth. What is not free is the per-tick scan --
     * sequencer_process_tick sweeps 0..highest_tag, and highest_tag is a
     * HIGH-WATER MARK that never comes down when a sequence is cleared.
     * So the ceiling costs nothing by itself; using a high tag costs for
     * the rest of the session.
     *
     * Two things make 1024 safe anyway. synth.py packs Seq blocks from
     * the BOTTOM, so highest_tag tracks what is actually allocated
     * rather than the ceiling. And the number that bounds the worst case
     * is the catch-up burst: sequencer_check_and_fill drains every
     * elapsed tick in one call inside the render path, skipping ahead
     * only past a full second of backlog, so at 240 BPM that is 192
     * ticks x 1024 entries ~= 2 ms -- inside a 5.8 ms audio block. At
     * 4096 the same burst is ~8 ms, longer than a block, which is where
     * this stops being free and starts clicking.
     *
     * AMY 1.2.111 adds 256 ANONYMOUS slots PAST this number, for the 1-
     * and 2-value ticks= forms that carry no tag, so the table is really
     * 1280 entries.
     *
     * THE SCAN CAVEAT ABOVE IS HISTORY as of 1.2.115: shorepine/amy#1017
     * threads the occupied slots through the table as an ascending list,
     * so a tick costs what is scheduled NOW rather than the high-water
     * mark, and a cleared sequence really goes away. The anonymous pool
     * is what made that urgent -- an untagged event lands at index 1024+
     * and used to pin the sweep at the top of the table for the rest of
     * the session. Kept here because the old shape is a mistake that is
     * easy to reintroduce, not because it still bites. */
    c.max_sequencer_tags = 1024;

    /* 16 FX buses -- bus 0 is the machine's shared default, 1..15 are
     * handed out per app by synth.py so each gets its own volume and
     * effects. Same number on device and web for the pool-size rule:
     * an app allocating through synth.py must get the same answer on a
     * laptop as on the board. A bus costs a few KB of mix buffers even
     * idle; its effects allocate only when switched on. */
    c.max_buses = 16;

    amy_start(c);
    midi_q_install();   /* AFTER start: see midi_q.h */
    audio_tap_install();  /* ...and the output tap, for the same reason */
#ifdef GAMMA9001
    amy_set_gamma9001_pcm(gamma9001_pcm_data);
#endif
    amy_running = true;
    /* Deliberately SILENT on success. The boot banner is one line and a
     * synth that came up says nothing you cannot hear; a failure still
     * gets a line, from the Python side that knows there is a console to
     * put it on. */
    return true;
}

/* ------------------------------------------------------------------ */
/* the c_amy MicroPython module — the same surface amy/__init__.py      */
/* binds in its `import c_amy` branch, plus start() and midi_in()       */

static mp_obj_t c_amy_start(void)
{
    bool ok = desktop_amy_start();
    midi_q_install();   /* see the note in amy_p4.c's c_amy_start */
    return mp_obj_new_bool(ok);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_start_obj, c_amy_start);

/* c_amy.audio_in([on]) -> bool — open the audio device DUPLEX or
 * playback-only. No argument asks.
 *
 * miniaudio decides playback-vs-duplex when the device is CREATED, so
 * this tears the device down and makes it again — amy_web.c's shape,
 * and the reason it cannot be a flag. Off by default everywhere,
 * because opening a capture device is what raises the microphone
 * permission dialog, and a machine that asks for the mic to play a
 * drum machine is a machine people distrust. On iOS the request must
 * additionally happen while the app is FOREGROUND and the Info.plist
 * must carry NSMicrophoneUsageDescription, or the process is killed
 * outright rather than refused.
 *
 * The audio-in oscillator is amy's AUDIO_EXT0 — the same input the NES
 * uses for its own samples — so a Tulip with this on can filter, delay
 * or granulate whatever the mic hears. */
/* amy declares neither in a header — libminiaudio-audio.c defines them
 * and amy's own callers are inside that file. */
void miniaudio_deinit(void);
void miniaudio_start(void);

static bool audio_in_on;

static mp_obj_t c_amy_audio_in(size_t n_args, const mp_obj_t *args)
{
    if (n_args == 0)
        return mp_obj_new_bool(audio_in_on);
    bool want = mp_obj_is_true(args[0]);
    if (want == audio_in_on)
        return mp_obj_new_bool(audio_in_on);
    audio_in_on = want;
    if (amy_running) {
        amy_global.config.features.audio_in = want ? 1 : 0;
        miniaudio_deinit();
        miniaudio_start();
    }
    return mp_obj_new_bool(audio_in_on);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_audio_in_obj, 0, 1,
                                           c_amy_audio_in);

/* ---- WHICH DEVICE, for a host with somewhere to put the question ----
 *
 * amy picks the system default at start (-1), which is what "it should
 * just work" means on a laptop whose output moves between speakers,
 * headphones and whatever HDMI thing got plugged in. These are for the
 * times it is wrong: an interface you want the synth on, a mic that is
 * not the built-in one.
 *
 * The LIST is amy's (amy_audio_device_name, over miniaudio's own
 * enumeration) rather than ours, because the index a caller picks has to
 * be an index into the very list amy will use — one enumeration, one
 * order, no chance of the two disagreeing. Same for the MIDI ports
 * below.
 *
 * Nothing here decides POLICY: what is remembered between boots, and
 * what a name means when the device it named is unplugged, is
 * python/audiodev.py's. This is the wire. */

#define DEV_NAME_MAX 256

static mp_obj_t names_for(uint32_t (*count)(uint8_t),
                          uint32_t (*name)(uint8_t, uint32_t, char *, uint32_t),
                          uint8_t dir)
{
    uint32_t n = count(dir);
    mp_obj_t list = mp_obj_new_list(0, NULL);
    char buf[DEV_NAME_MAX];
    for (uint32_t i = 0; i < n; i++) {
        uint32_t len = name(dir, i, buf, sizeof(buf));
        /* A device with no readable name still occupies its index, so it
         * gets a row rather than being skipped — dropping it would slide
         * every device after it onto the wrong number. */
        mp_obj_list_append(list, mp_obj_new_str(buf, len));
    }
    return list;
}

/* c_amy.audio_devices() -> ([output names], [input names]) */
static mp_obj_t c_amy_audio_devices(void)
{
    mp_obj_t t[2] = {
        names_for(amy_audio_device_count, amy_audio_device_name, AMY_AUDIO_DEVICE_OUT),
        names_for(amy_audio_device_count, amy_audio_device_name, AMY_AUDIO_DEVICE_IN),
    };
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_audio_devices_obj, c_amy_audio_devices);

/* c_amy.audio_device() -> (out_id, in_id, input_on); -1 is the system
 * default. With three arguments, sets all three in ONE device rebuild —
 * which is the reason it is one call and not three: picking an input
 * device is a capture id AND switching input on, and rebuilding the
 * device twice for one menu click is an audible gap for no reason. */
static mp_obj_t c_amy_audio_device(size_t n_args, const mp_obj_t *args)
{
    if (n_args == 3) {
        int p = mp_obj_get_int(args[0]);
        int c = mp_obj_get_int(args[1]);
        bool on = mp_obj_is_true(args[2]);
        /* CLAMP RATHER THAN TRUST. miniaudio_init() calls exit(1) on an
         * id past the end of the list — so a device unplugged between
         * the menu being drawn and this call would take the whole
         * machine down, with no traceback and nothing saved. */
        if (p >= (int)amy_audio_device_count(AMY_AUDIO_DEVICE_OUT)) p = -1;
        if (c >= (int)amy_audio_device_count(AMY_AUDIO_DEVICE_IN)) c = -1;
        if (p < -1) p = -1;
        if (c < -1) c = -1;
        amy_global.config.playback_device_id = (int8_t)p;
        amy_global.config.capture_device_id = (int8_t)c;
        audio_in_on = on;
        if (amy_running) {
            amy_global.config.features.audio_in = on ? 1 : 0;
            miniaudio_deinit();
            miniaudio_start();
        }
    }
    mp_obj_t t[3] = {
        mp_obj_new_int(amy_global.config.playback_device_id),
        mp_obj_new_int(amy_global.config.capture_device_id),
        mp_obj_new_bool(audio_in_on),
    };
    return mp_obj_new_tuple(3, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_audio_device_obj, 0, 3,
                                           c_amy_audio_device);

/* c_amy.midi_ports() -> ([in names], [out names])
 *
 * Empty everywhere but macOS: amy's CoreMIDI layer is the only one with
 * ports to choose between, and the rest answer "no ports" rather than
 * being absent so this needs no target branch. */
static mp_obj_t c_amy_midi_ports(void)
{
    mp_obj_t t[2] = {
        names_for(amy_midi_port_count, amy_midi_port_name, AMY_MIDI_PORT_IN),
        names_for(amy_midi_port_count, amy_midi_port_name, AMY_MIDI_PORT_OUT),
    };
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_ports_obj, c_amy_midi_ports);

/* c_amy.midi_port() -> (in, out), or midi_port(in, out) to choose.
 *
 * -1 is EVERY port, which is amy's default and what a keyboard plugged
 * into a machine nobody has configured depends on. -2 comes back for a
 * port that was chosen and is not on the desk right now — which is not
 * the same as -1, and a caller that flattens the two would report a
 * missing interface as "all of them". */
static mp_obj_t c_amy_midi_port(size_t n_args, const mp_obj_t *args)
{
    if (n_args == 2) {
        amy_midi_port_select(AMY_MIDI_PORT_IN, mp_obj_get_int(args[0]));
        amy_midi_port_select(AMY_MIDI_PORT_OUT, mp_obj_get_int(args[1]));
    }
    mp_obj_t t[2] = {
        mp_obj_new_int(amy_midi_port_selected(AMY_MIDI_PORT_IN)),
        mp_obj_new_int(amy_midi_port_selected(AMY_MIDI_PORT_OUT)),
    };
    return mp_obj_new_tuple(2, t);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_port_obj, 0, 2,
                                           c_amy_midi_port);

static mp_obj_t c_amy_send_wire(mp_obj_t msg_in)
{
    /* amy_add_message takes a mutable char*; MP strings are const, and
     * stored patches can run long — bounce through a static buffer */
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

/* The SYSEX-MARKED wire path — what amy's Python package uses for a
 * transfer's PAYLOAD chunks (load_sample_bytes, transfer_file), so
 * base64 sample data can never be misread as a regular command. Same
 * bounce buffer as send_wire, different entry point on amy's side.
 * Without this binding memory-PCM loading raises NotImplementedError,
 * which is how recycle found it missing. */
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

/* c_amy.midi_bytes(b"...") — feed a MIDI message in as if it had arrived.
 *
 * amy_event_midi_message_received() is amy's own entry point for a
 * received message: the UART path on the P4 and CoreMIDI on the mac both
 * end up here, and it is where the external hook is called from. So this
 * exercises the WHOLE path — amy's note handling, the chained Juno CC
 * handler, and our ring — which is how the hook chain can be tested
 * without a controller plugged in. It is also how a soft keyboard or a
 * pattern generator would play the machine. */
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_bytes_obj, 1, 2, midi_q_py_bytes);
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_midi_queue_obj, midi_q_py_queue);
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_to_synth_obj, 1, 2, midi_q_py_to_synth);

/* c_amy.midi_out(b"...") — send a MIDI message OUT of the machine.
 *
 * The mirror of midi_bytes above, and deliberately a different call: one
 * puts a message into the machine as if it had arrived, the other puts it
 * on the wire. A control surface wants both and wants to choose, which is
 * midicontrol's "send to apps" checkbox.
 *
 * amy owns the port either way — this is its own entry point for exactly
 * this (amy_midi.c, "for external programs to send MIDI data OUT using
 * AMY"), and it lands on whatever midi_out() is for the platform: the
 * UART on the P4, CoreMIDI here, WebMIDI in a browser. */
/* With a port: a desktop has one MIDI out, the one chosen in the Devices
 * menu, and amy counts it as AMY_MIDI_PORT_UART. Any other port sends
 * nothing. */
static mp_obj_t c_amy_midi_out(size_t n, const mp_obj_t *args)
{
    mp_buffer_info_t bi;
    mp_get_buffer_raise(args[0], &bi, MP_BUFFER_READ);
    if (bi.len == 0)
        return mp_const_none;
    if (n < 2 || args[1] == mp_const_none)
        amy_external_midi_output((uint8_t *)bi.buf, (uint32_t)bi.len);
    else
        amy_external_midi_output_port((uint8_t)mp_obj_get_int(args[1]),
                                      (uint8_t *)bi.buf, (uint32_t)bi.len);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_out_obj, 1, 2, c_amy_midi_out);

/* c_amy.midi_hook() — (re)take amy's external MIDI hook and report the
 * ring state. Exposed because the hook is a single slot that anything in
 * amy may claim: this is how a host takes it back without a reboot. */
static mp_obj_t c_amy_midi_hook(void)
{
    midi_q_install();
    return midi_q_debug();
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_hook_obj, c_amy_midi_hook);

static mp_obj_t c_amy_midi_debug(void) { return midi_q_debug(); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_debug_obj, c_amy_midi_debug);
static mp_obj_t c_amy_midi_noteon(void) { return midi_q_noteon(); }
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_midi_noteon_obj, c_amy_midi_noteon);

/* One queued MIDI message, or None. Filled by midi_input_hook from
 * CoreMIDI's thread; drained here from the frame loop. */
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_midi_in_obj, 0, 1, midi_q_py_in);

static mp_obj_t c_amy_set_cv_from_osc(mp_obj_t ch_in, mp_obj_t osc_in)
{
    (void)ch_in;
    (void)osc_in;
    return mp_const_none;              /* no CV hardware: quietly nothing */
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_set_cv_from_osc_obj, c_amy_set_cv_from_osc);

static mp_obj_t c_amy_cv_out(mp_obj_t ch_in, mp_obj_t volts_in)
{
    (void)ch_in;
    (void)volts_in;
    mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("no CV on the desktop"));
}
static MP_DEFINE_CONST_FUN_OBJ_2(c_amy_cv_out_obj, c_amy_cv_out);

static mp_obj_t c_amy_cv_in(mp_obj_t ch_in)
{
    (void)ch_in;
    mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("no CV on the desktop"));
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_cv_in_obj, c_amy_cv_in);

static mp_obj_t c_amy_ticks_ms(void)
{
    return mp_obj_new_int_from_uint(amy_sysclock());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_ticks_ms_obj, c_amy_ticks_ms);

/* current sequencer tick (48 PPQ) — UIs derive their playhead from it */
static mp_obj_t c_amy_seq_tick(void)
{
    return mp_obj_new_int_from_uint(amy_global.sequencer_tick_count);
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_seq_tick_obj, c_amy_seq_tick);

static mp_obj_t c_amy_render_load(void)
{
    return mp_obj_new_float(amy_get_render_load());
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_render_load_obj, c_amy_render_load);

static mp_obj_t c_amy_set_render_load_threshold(mp_obj_t t_in)
{
    amy_set_render_load_threshold((float)mp_obj_get_float(t_in));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(c_amy_set_render_load_threshold_obj,
                                 c_amy_set_render_load_threshold);

static mp_obj_t c_amy_dump_state(void)
{
    show_debug(1);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_dump_state_obj, c_amy_dump_state);

static mp_obj_t c_amy_live(void)
{
    return mp_const_none;              /* audio is already live */
}
static MP_DEFINE_CONST_FUN_OBJ_0(c_amy_live_obj, c_amy_live);

/* Pool sizes, for python/synth.py to allocate against. They are NOT the
 * same on every build — the desktop takes amy's defaults (250 oscs) while
 * the P4 asks for 1024 — so an app that hardcodes "raw oscs live at 900,
 * well above the synths" is out of range here and silently mute. */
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
    /* whether the build has an audio INPUT at all (the ADC on the shell
     * or the PCM1808 rig; the desktop's is the microphone, opened on
     * demand) -- so an app that listens can say "no signal" up front */
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_audio_in),
                      mp_obj_new_bool(amy_global.config.features.audio_in));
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

static mp_obj_t c_amy_get_synth_commands(size_t n_args, const mp_obj_t *args)
{
    /* WHAT AMY ACTUALLY HOLDS for a synth, including its BUS's effects --
     * the only way to answer "is anything adding chorus?" on the machine
     * rather than by reading our own record of what we sent. It was a stub
     * returning [] ("not wired yet"), so `amy.get_synth_commands()` worked
     * under CPython amy and answered '' on every Tulip.
     *
     * yield_synth_commands is an ITERATOR: it fills the buffer with one
     * command and hands back a state to pass in next time, NULL at the end
     * (amy-example.c's own loop). The last line is the bus: `y<bus>` then
     * its rack, with `k<level>` the chorus. */
    uint8_t synth = (uint8_t)mp_obj_get_int(args[0]);
    bool fx = (n_args > 1) ? mp_obj_is_true(args[1]) : true;
    mp_obj_t list = mp_obj_new_list(0, NULL);
    char s[MAX_MESSAGE_LEN];
    void *state = NULL;
    do {
        s[0] = 0;
        state = yield_synth_commands(synth, s, MAX_MESSAGE_LEN, fx, state);
        if (s[0])
            mp_obj_list_append(list, mp_obj_new_str(s, strlen(s)));
    } while (state != NULL);
    return list;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(c_amy_get_synth_commands_obj, 1, 2,
                                           c_amy_get_synth_commands);

static const mp_rom_map_elem_t c_amy_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_c_amy)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&c_amy_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire), MP_ROM_PTR(&c_amy_send_wire_obj)},
    {MP_ROM_QSTR(MP_QSTR_send_wire_from_sysex),
     MP_ROM_PTR(&c_amy_send_wire_from_sysex_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_in), MP_ROM_PTR(&c_amy_audio_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_devices), MP_ROM_PTR(&c_amy_audio_devices_obj)},
    {MP_ROM_QSTR(MP_QSTR_audio_device), MP_ROM_PTR(&c_amy_audio_device_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_ports), MP_ROM_PTR(&c_amy_midi_ports_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_port), MP_ROM_PTR(&c_amy_midi_port_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_in), MP_ROM_PTR(&c_amy_midi_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_bytes), MP_ROM_PTR(&c_amy_midi_bytes_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_queue), MP_ROM_PTR(&c_amy_midi_queue_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_to_synth), MP_ROM_PTR(&c_amy_midi_to_synth_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_out), MP_ROM_PTR(&c_amy_midi_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_debug), MP_ROM_PTR(&c_amy_midi_debug_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_noteon), MP_ROM_PTR(&c_amy_midi_noteon_obj)},
    {MP_ROM_QSTR(MP_QSTR_midi_hook), MP_ROM_PTR(&c_amy_midi_hook_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_cv_from_osc), MP_ROM_PTR(&c_amy_set_cv_from_osc_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_out), MP_ROM_PTR(&c_amy_cv_out_obj)},
    {MP_ROM_QSTR(MP_QSTR_cv_in), MP_ROM_PTR(&c_amy_cv_in_obj)},
    {MP_ROM_QSTR(MP_QSTR_ticks_ms), MP_ROM_PTR(&c_amy_ticks_ms_obj)},
    {MP_ROM_QSTR(MP_QSTR_seq_tick), MP_ROM_PTR(&c_amy_seq_tick_obj)},
    {MP_ROM_QSTR(MP_QSTR_render_load), MP_ROM_PTR(&c_amy_render_load_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_render_load_threshold),
     MP_ROM_PTR(&c_amy_set_render_load_threshold_obj)},
    {MP_ROM_QSTR(MP_QSTR_dump_state), MP_ROM_PTR(&c_amy_dump_state_obj)},
    {MP_ROM_QSTR(MP_QSTR_live), MP_ROM_PTR(&c_amy_live_obj)},
    {MP_ROM_QSTR(MP_QSTR_limits), MP_ROM_PTR(&c_amy_limits_obj)},
    /* the output tap: scope / levels / spectrum / blocks */
    AUDIO_TAP_TABLE_ENTRIES
    PCM_MEM_TABLE_ENTRIES
    {MP_ROM_QSTR(MP_QSTR_pcm_len), MP_ROM_PTR(&c_amy_pcm_len_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_synth_commands),
     MP_ROM_PTR(&c_amy_get_synth_commands_obj)},
};
static MP_DEFINE_CONST_DICT(c_amy_module_globals, c_amy_globals_table);

const mp_obj_module_t c_amy_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&c_amy_module_globals,
};
MP_REGISTER_MODULE(MP_QSTR_c_amy, c_amy_module);
